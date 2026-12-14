from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Character, CharacterImage, Project, Scene
from .services.prompts import compose_scene_prompt

User = get_user_model()

ASPECT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    email = serializers.EmailField(required=False, allow_blank=True)

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Este nome de utilizador já existe.")
        return value

    def validate(self, attrs):
        try:
            validate_password(attrs["password"], user=User(username=attrs["username"]))
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs

    def create(self, validated):
        return User.objects.create_user(
            username=validated["username"],
            password=validated["password"],
            email=validated.get("email", ""),
        )


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "is_staff"]


# ------------------------------------------------------------------ personagens
class CharacterImageSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = CharacterImage
        fields = ["id", "url"]

    def get_url(self, obj):
        return obj.image.url


class CharacterSerializer(serializers.ModelSerializer):
    images = CharacterImageSerializer(many=True, read_only=True)
    is_mine = serializers.SerializerMethodField()

    class Meta:
        model = Character
        fields = ["id", "name", "description", "is_global", "is_mine", "images", "created_at"]
        read_only_fields = ["created_at"]

    def get_is_mine(self, obj):
        return obj.owner_id == self.context["request"].user.id

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Indica um nome.")
        user = self.context["request"].user
        clash = Character.objects.visible_to(user).filter(name__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError("Já existe uma personagem com este nome.")
        return value

    def validate_description(self, value):
        if not value.strip():
            raise serializers.ValidationError("Descreve o aspeto da personagem.")
        return value.strip()

    def validate_is_global(self, value):
        if value and not self.context["request"].user.is_staff:
            raise serializers.ValidationError("Só administradores podem criar personagens globais.")
        return value


# ------------------------------------------------------------------------ cenas
class SceneSerializer(serializers.ModelSerializer):
    characters = serializers.PrimaryKeyRelatedField(many=True, required=False, queryset=Character.objects.all())
    video_url = serializers.SerializerMethodField()
    final_prompt = serializers.SerializerMethodField()

    class Meta:
        model = Scene
        fields = [
            "id", "order", "title", "prompt", "characters", "duration", "status", "progress",
            "video_url", "error", "notice", "cost", "final_prompt",
        ]
        read_only_fields = ["id", "order", "status", "progress", "error", "notice", "cost"]

    def get_video_url(self, obj):
        return obj.video.url if obj.video else None

    def get_final_prompt(self, obj):
        return compose_scene_prompt(obj.project, obj)

    def validate_prompt(self, value):
        if len(value) > 4000:
            raise serializers.ValidationError("O prompt é demasiado longo (máx. 4000 caracteres).")
        return value

    def validate_duration(self, value):
        if not 1 <= value <= 60:
            raise serializers.ValidationError("A duração deve estar entre 1 e 60 segundos.")
        return value

    def validate_characters(self, value):
        project = self.instance.project if self.instance else self.context.get("project")
        if project is not None:
            allowed = set(project.characters.values_list("id", flat=True))
            if any(c.id not in allowed for c in value):
                raise serializers.ValidationError("Só podes usar personagens que fazem parte do elenco do vídeo.")
        return value


# ---------------------------------------------------------------------- projetos
class ProjectListSerializer(serializers.ModelSerializer):
    scene_count = serializers.SerializerMethodField()
    completed_count = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = ["id", "title", "status", "final_status", "updated_at", "scene_count", "completed_count"]

    def get_scene_count(self, obj):
        return len(obj.scenes.all())

    def get_completed_count(self, obj):
        return sum(1 for s in obj.scenes.all() if s.status == Scene.Status.COMPLETED)


class ProjectSerializer(serializers.ModelSerializer):
    characters = serializers.PrimaryKeyRelatedField(many=True, required=False, queryset=Character.objects.all())
    scenes = SceneSerializer(many=True, read_only=True)
    final_video_url = serializers.SerializerMethodField()
    total_cost = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            "id", "title", "brief", "style", "prompt_language", "characters", "text_model",
            "video_model", "aspect_ratio", "resolution", "generate_audio", "status", "error",
            "final_status", "final_error", "final_video_url", "total_cost", "scenes",
            "created_at", "updated_at",
        ]
        read_only_fields = ["status", "error", "final_status", "final_error", "created_at", "updated_at"]

    def get_final_video_url(self, obj):
        if obj.final_status == Project.FinalStatus.DONE and obj.final_video:
            return obj.final_video.url
        return None

    def get_total_cost(self, obj):
        costs = [s.cost for s in obj.scenes.all() if s.cost is not None]
        return str(sum(costs, Decimal("0"))) if costs else None

    def validate_title(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Indica um título.")
        return value

    def validate_aspect_ratio(self, value):
        if value not in ASPECT_RATIOS:
            raise serializers.ValidationError("Formato inválido.")
        return value

    def validate_brief(self, value):
        if len(value) > 8000:
            raise serializers.ValidationError("A descrição é demasiado longa (máx. 8000 caracteres).")
        return value

    def validate_characters(self, value):
        visible = set(Character.objects.visible_to(self.context["request"].user).values_list("id", flat=True))
        if any(c.id not in visible for c in value):
            raise serializers.ValidationError("Personagem inválida.")
        return value
