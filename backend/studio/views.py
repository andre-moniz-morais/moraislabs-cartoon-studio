import logging

from django.conf import settings
from django.contrib.auth import authenticate
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Character, CharacterImage, Project, Scene
from .serializers import (
    CharacterSerializer,
    ProjectListSerializer,
    ProjectSerializer,
    RegisterSerializer,
    SceneSerializer,
    UserSerializer,
)
from .services import catalog
from .services.images import InvalidImage, validate_upload
from .services.openrouter import OpenRouterClient, OpenRouterError, OpenRouterNotConfigured
from .tasks import generate_scene, plan_project, stitch_project

log = logging.getLogger(__name__)


class Conflict(APIException):
    status_code = 409
    default_detail = "Operação em curso. Aguarda que termine."
    default_code = "conflict"


class ServiceUnavailable(APIException):
    status_code = 503
    default_detail = "Serviço indisponível."
    default_code = "unavailable"


def dispatch(task, *args):
    try:
        task.delay(*args)
    except Exception as exc:  # noqa: BLE001 - broker em baixo
        log.exception("Não foi possível enfileirar %s", task.name)
        raise ServiceUnavailable("Não foi possível enfileirar a tarefa (Redis/Celery indisponível).") from exc


# ------------------------------------------------------------------------- auth
def _auth_payload(user):
    token, _ = Token.objects.get_or_create(user=user)
    return {"token": token.key, "user": UserSerializer(user).data}


class RegisterView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "auth"

    def post(self, request):
        if not settings.ALLOW_REGISTRATION:
            raise PermissionDenied("O registo está desativado.")
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(_auth_payload(user), status=status.HTTP_201_CREATED)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "auth"

    def post(self, request):
        user = authenticate(
            request, username=request.data.get("username", ""), password=request.data.get("password", "")
        )
        if not user:
            raise ValidationError({"detail": "Credenciais inválidas."})
        return Response(_auth_payload(user))


class LogoutView(APIView):
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return Response({"ok": True})


# ------------------------------------------------------------------- modelos IA
class ModelCatalogView(APIView):
    kind = "text"

    def get(self, request):
        refresh = request.query_params.get("refresh") == "1"
        try:
            client = OpenRouterClient()
            if self.kind == "text":
                models = catalog.get_text_models(client, refresh)
            else:
                models = catalog.get_video_models(client, refresh)
        except OpenRouterNotConfigured as exc:
            raise ServiceUnavailable(str(exc)) from exc
        except OpenRouterError as exc:
            raise APIException(f"Não foi possível obter os modelos do OpenRouter: {exc}") from exc
        return Response({"models": models, "ranking": catalog.RANKING_NOTES[self.kind]})


# ------------------------------------------------------------------ personagens
class CharacterViewSet(viewsets.ModelViewSet):
    serializer_class = CharacterSerializer
    parser_classes = [JSONParser, FormParser, MultiPartParser]

    def get_queryset(self):
        return Character.objects.visible_to(self.request.user).prefetch_related("images")

    def _check_editable(self, character):
        user = self.request.user
        if character.owner_id != user.id and not user.is_staff:
            raise PermissionDenied("Só o dono pode alterar esta personagem.")

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def perform_update(self, serializer):
        self._check_editable(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._check_editable(instance)
        instance.delete()

    @action(detail=True, methods=["post"], url_path="images", parser_classes=[MultiPartParser])
    def add_image(self, request, pk=None):
        character = self.get_object()
        self._check_editable(character)
        upload = request.FILES.get("image")
        if not upload:
            raise ValidationError({"image": "Envia um ficheiro no campo «image»."})
        if character.images.count() >= settings.MAX_IMAGES_PER_CHARACTER:
            raise ValidationError({"image": f"Máximo de {settings.MAX_IMAGES_PER_CHARACTER} imagens por personagem."})
        try:
            validate_upload(upload)
        except InvalidImage as exc:
            raise ValidationError({"image": str(exc)}) from exc
        CharacterImage.objects.create(character=character, image=upload)
        character = self.get_queryset().get(pk=character.pk)
        return Response(self.get_serializer(character).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path=r"images/(?P<image_id>\d+)")
    def remove_image(self, request, pk=None, image_id=None):
        character = self.get_object()
        self._check_editable(character)
        image = character.images.filter(id=image_id).first()
        if not image:
            raise NotFound()
        image.delete()
        character = self.get_queryset().get(pk=character.pk)
        return Response(self.get_serializer(character).data)


# --------------------------------------------------------------------- projetos
class ProjectViewSet(viewsets.ModelViewSet):
    def get_queryset(self):
        return (
            Project.objects.filter(owner=self.request.user)
            .prefetch_related("scenes__characters", "characters")
        )

    def get_serializer_class(self):
        return ProjectListSerializer if self.action == "list" else ProjectSerializer

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.is_busy:
            raise Conflict("O vídeo está a ser processado; aguarda que termine.")
        serializer.save()

    def _detail(self, project, code=status.HTTP_200_OK):
        project = self.get_queryset().get(pk=project.pk)
        return Response(ProjectSerializer(project, context=self.get_serializer_context()).data, status=code)

    @action(detail=True, methods=["post"])
    def plan(self, request, pk=None):
        project = self.get_object()
        if project.is_busy:
            raise Conflict()
        if not project.brief.strip():
            raise ValidationError({"detail": "Descreve primeiro o vídeo, passo a passo."})
        if not project.text_model:
            raise ValidationError({"detail": "Escolhe um modelo de texto."})
        previous = project.status
        project.status = Project.Status.PLANNING
        project.error = ""
        project.save(update_fields=["status", "error", "updated_at"])
        try:
            dispatch(plan_project, project.id)
        except APIException:
            Project.objects.filter(id=project.id).update(status=previous)
            raise
        return self._detail(project, status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"])
    def generate(self, request, pk=None):
        project = self.get_object()
        if project.is_busy:
            raise Conflict()
        if not project.video_model:
            raise ValidationError({"detail": "Escolhe um modelo de vídeo."})
        scenes = project.scenes.exclude(status__in=[Scene.Status.QUEUED, Scene.Status.GENERATING])
        ids = request.data.get("scene_ids")
        if ids:
            scenes = scenes.filter(id__in=ids)
        else:
            scenes = scenes.filter(status__in=[Scene.Status.IDLE, Scene.Status.FAILED])
        scenes = list(scenes)
        if not scenes:
            raise ValidationError({"detail": "Não há cenas para gerar."})
        if any(not s.prompt.strip() for s in scenes):
            raise ValidationError({"detail": "Há cenas com o prompt vazio."})

        with transaction.atomic():
            Scene.objects.filter(id__in=[s.id for s in scenes]).update(
                status=Scene.Status.QUEUED, error="", notice="", progress=0, job_id="",
                polling_url="", poll_errors=0, cost=None,
            )
            project.status = Project.Status.GENERATING
            project.error = ""
            project.final_status = Project.FinalStatus.IDLE
            project.final_error = ""
            project.save()
        for scene in scenes:
            dispatch(generate_scene, scene.id)
        return self._detail(project, status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"])
    def stitch(self, request, pk=None):
        """Compila os clipes num único MP4 (também corre sozinho quando todas as cenas ficam prontas)."""
        project = self.get_object()
        if project.is_busy or project.final_status == Project.FinalStatus.RUNNING:
            raise Conflict()
        scenes = list(project.scenes.all())
        if not scenes or any(s.status != Scene.Status.COMPLETED for s in scenes):
            raise ValidationError({"detail": "Todas as cenas têm de estar geradas antes de compilar."})
        project.final_status = Project.FinalStatus.RUNNING
        project.final_error = ""
        project.save(update_fields=["final_status", "final_error", "updated_at"])
        dispatch(stitch_project, project.id)
        return self._detail(project, status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="scenes")
    def add_scene(self, request, pk=None):
        project = self.get_object()
        if project.is_busy:
            raise Conflict()
        if project.scenes.count() >= settings.MAX_SCENES:
            raise ValidationError({"detail": f"Máximo de {settings.MAX_SCENES} cenas."})
        last = project.scenes.order_by("-order").first()
        Scene.objects.create(
            project=project,
            order=(last.order + 1) if last else 0,
            title=str(request.data.get("title", ""))[:200],
            prompt=str(request.data.get("prompt", "")),
            duration=5,
        )
        project.status = Project.Status.PLANNED if project.status == Project.Status.DRAFT else project.status
        project.final_status = Project.FinalStatus.IDLE
        project.save()
        return self._detail(project, status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="scenes/reorder")
    def reorder(self, request, pk=None):
        project = self.get_object()
        if project.is_busy:
            raise Conflict()
        ids = request.data.get("order")
        current = set(project.scenes.values_list("id", flat=True))
        if not isinstance(ids, list) or set(ids) != current or len(ids) != len(current):
            raise ValidationError({"detail": "Lista de cenas inválida."})
        with transaction.atomic():
            for position, scene_id in enumerate(ids):
                Scene.objects.filter(id=scene_id, project=project).update(order=position)
            project.final_status = Project.FinalStatus.IDLE
            project.save()
        return self._detail(project)


class SceneViewSet(viewsets.GenericViewSet):
    """Edição de uma cena (prompt, duração, personagens) e remoção."""

    serializer_class = SceneSerializer

    def get_queryset(self):
        return Scene.objects.filter(project__owner=self.request.user).select_related("project")

    def _guard(self, scene):
        if scene.project.status == Project.Status.PLANNING or scene.in_flight:
            raise Conflict("Esta cena está a ser processada.")

    def partial_update(self, request, pk=None):
        scene = self.get_object()
        self._guard(scene)
        serializer = self.get_serializer(scene, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if scene.project.final_status == Project.FinalStatus.DONE:
            Project.objects.filter(id=scene.project_id).update(final_status=Project.FinalStatus.IDLE)
        scene = self.get_queryset().get(pk=scene.pk)
        return Response(self.get_serializer(scene).data)

    def destroy(self, request, pk=None):
        scene = self.get_object()
        self._guard(scene)
        project = scene.project
        scene.delete()
        for position, sid in enumerate(project.scenes.values_list("id", flat=True)):
            Scene.objects.filter(id=sid).update(order=position)
        Project.objects.filter(id=project.id).update(final_status=Project.FinalStatus.IDLE)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def generate(self, request, pk=None):
        """(Re)gera apenas esta cena."""
        scene = self.get_object()
        project = scene.project
        if project.status == Project.Status.PLANNING:
            raise Conflict()
        self._guard(scene)
        if not project.video_model:
            raise ValidationError({"detail": "Escolhe um modelo de vídeo."})
        if not scene.prompt.strip():
            raise ValidationError({"detail": "A cena não tem prompt."})
        with transaction.atomic():
            Scene.objects.filter(id=scene.id).update(
                status=Scene.Status.QUEUED, error="", notice="", progress=0, job_id="",
                polling_url="", poll_errors=0, cost=None,
            )
            project.status = Project.Status.GENERATING
            project.final_status = Project.FinalStatus.IDLE
            project.final_error = ""
            project.save()
        dispatch(generate_scene, scene.id)
        scene = self.get_queryset().get(pk=scene.pk)
        return Response(self.get_serializer(scene).data, status=status.HTTP_202_ACCEPTED)
