"""Tarefas Celery: planeamento (LLM), geração por cena (vídeo) e compilação final."""
import logging
import os
import tempfile
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.utils import timezone

from .models import Project, Scene, final_video_path
from .services import catalog
from .services.openrouter import OpenRouterClient, OpenRouterError
from .services.prompts import STORYBOARD_SCHEMA, PlanError, parse_storyboard, planner_messages
from .services.ranking import snap_duration
from .services.stitching import StitchError, stitch
from .services.video import VideoRequestError, build_video_payload

log = logging.getLogger(__name__)

MAX_POLL_ERRORS = 5


# ------------------------------------------------------------------ planeamento
@shared_task
def plan_project(project_id):
    project = Project.objects.filter(id=project_id).first()
    if not project:
        return
    try:
        client = OpenRouterClient()
        video_model = catalog.find_video_model(client, project.video_model) if project.video_model else None
        durations = [int(d) for d in (video_model or {}).get("supported_durations") or []]
        messages = planner_messages(project, list(project.characters.all()), durations, settings.MAX_SCENES)
        raw = client.chat(project.text_model, messages, json_schema=("storyboard", STORYBOARD_SCHEMA))
        storyboard = parse_storyboard(raw)[: settings.MAX_SCENES]
    except (OpenRouterError, PlanError) as exc:
        log.warning("Planeamento do projeto %s falhou: %s", project_id, exc)
        has_scenes = project.scenes.exists()
        Project.objects.filter(id=project_id).update(
            status=Project.Status.PLANNED if has_scenes else Project.Status.DRAFT,
            error=str(exc),
        )
        return

    cast = {c.name.strip().lower(): c for c in project.characters.all()}
    with transaction.atomic():
        project.scenes.all().delete()  # os sinais apagam os ficheiros antigos
        for index, item in enumerate(storyboard):
            scene = Scene.objects.create(
                project=project,
                order=index,
                title=item["title"],
                prompt=item["prompt"],
                duration=snap_duration(video_model, item["duration"]),
            )
            members = [cast[n.strip().lower()] for n in item["characters"] if n.strip().lower() in cast]
            scene.characters.set(members)
        if project.final_video:
            project.final_video.delete(save=False)
        project.final_video = None
        project.final_status = Project.FinalStatus.IDLE
        project.final_error = ""
        project.status = Project.Status.PLANNED
        project.error = ""
        project.save()


# --------------------------------------------------------------- geração de vídeo
def _fail_scene(scene, message):
    scene.status = Scene.Status.FAILED
    scene.error = message[:1000]
    scene.finished_at = timezone.now()
    scene.save(update_fields=["status", "error", "finished_at"])
    refresh_project_state(scene.project_id)


def _reschedule_poll(scene_id):
    poll_scene.apply_async(args=[scene_id], countdown=settings.VIDEO_POLL_INTERVAL)


@shared_task
def generate_scene(scene_id):
    scene = Scene.objects.select_related("project").filter(id=scene_id).first()
    if not scene or scene.status != Scene.Status.QUEUED:
        return
    project = scene.project
    try:
        client = OpenRouterClient()
        model = catalog.find_video_model(client, project.video_model)
        payload, notice = build_video_payload(project, scene, model)
        job = client.submit_video(payload)
        polling_url = client.polling_url_for(job)
    except (OpenRouterError, VideoRequestError) as exc:
        _fail_scene(scene, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - nunca deixar a cena presa em "em fila"
        log.exception("Erro inesperado ao submeter a cena %s", scene_id)
        _fail_scene(scene, f"Erro inesperado: {exc}")
        return

    scene.job_id = job["id"]
    scene.polling_url = polling_url
    scene.status = Scene.Status.GENERATING
    scene.sent_prompt = payload["prompt"]
    scene.notice = notice
    scene.started_at = timezone.now()
    scene.save(
        update_fields=["job_id", "polling_url", "status", "sent_prompt", "notice", "started_at"]
    )
    _reschedule_poll(scene.id)


@shared_task
def poll_scene(scene_id):
    scene = Scene.objects.select_related("project").filter(id=scene_id).first()
    if not scene or scene.status != Scene.Status.GENERATING:
        return

    deadline = (scene.started_at or timezone.now()) + timedelta(minutes=settings.VIDEO_POLL_TIMEOUT_MIN)
    if timezone.now() > deadline:
        _fail_scene(scene, "Tempo limite excedido à espera do vídeo.")
        return

    try:
        client = OpenRouterClient()
        job = client.get_job(scene.polling_url)
    except OpenRouterError as exc:
        _retry_or_fail(scene, exc)
        return

    status = job.get("status")
    if status == "completed":
        _finish_scene(client, scene, job)
    elif status in ("failed", "cancelled", "expired"):
        _fail_scene(scene, job.get("error") or f"O trabalho de vídeo terminou com estado «{status}».")
    else:
        progress = job.get("progress")
        if isinstance(progress, (int, float)):
            Scene.objects.filter(id=scene.id).update(progress=max(0, min(99, int(progress))))
        _reschedule_poll(scene.id)


def _retry_or_fail(scene, exc):
    if exc.retryable and scene.poll_errors < MAX_POLL_ERRORS:
        Scene.objects.filter(id=scene.id).update(poll_errors=scene.poll_errors + 1)
        _reschedule_poll(scene.id)
    else:
        _fail_scene(scene, str(exc))


def _finish_scene(client, scene, job):
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4") as tmp:
            client.download(job, scene.polling_url, tmp)
            tmp.flush()
            tmp.seek(0)
            old = scene.video.name if scene.video else None
            scene.video.save("clip.mp4", File(tmp), save=False)
            if old:
                scene.video.storage.delete(old)
    except OpenRouterError as exc:
        _retry_or_fail(scene, exc)
        return

    usage = job.get("usage") or {}
    scene.status = Scene.Status.COMPLETED
    scene.progress = 100
    scene.error = ""
    scene.poll_errors = 0
    scene.finished_at = timezone.now()
    try:
        scene.cost = usage.get("cost")
    except Exception:  # noqa: BLE001
        scene.cost = None
    scene.save()
    refresh_project_state(scene.project_id)


def refresh_project_state(project_id):
    """Quando já não há cenas em curso, fecha a geração e (se tudo ficou pronto) compila o vídeo final."""
    should_stitch = False
    with transaction.atomic():
        project = Project.objects.select_for_update().filter(id=project_id).first()
        if not project or project.status != Project.Status.GENERATING:
            return
        statuses = list(project.scenes.values_list("status", flat=True))
        if any(s in (Scene.Status.QUEUED, Scene.Status.GENERATING) for s in statuses):
            return
        all_done = bool(statuses) and all(s == Scene.Status.COMPLETED for s in statuses)
        project.status = Project.Status.DONE if all_done else Project.Status.PLANNED
        if all_done and settings.AUTO_STITCH:
            project.final_status = Project.FinalStatus.RUNNING
            project.final_error = ""
            should_stitch = True
        project.save()
    if should_stitch:
        stitch_project.delay(project_id)


# ------------------------------------------------------------- compilação final
@shared_task
def stitch_project(project_id):
    project = Project.objects.filter(id=project_id).first()
    if not project:
        return
    scenes = list(project.scenes.all())
    try:
        if not scenes or any(s.status != Scene.Status.COMPLETED or not s.video for s in scenes):
            raise StitchError("Todas as cenas têm de estar geradas antes de compilar.")
        paths = [s.video.path for s in scenes]
        relative = final_video_path(None, "final.mp4")
        absolute = os.path.join(settings.MEDIA_ROOT, relative)
        os.makedirs(os.path.dirname(absolute), exist_ok=True)
        stitch(paths, absolute)
    except StitchError as exc:
        log.warning("Compilação do projeto %s falhou: %s", project_id, exc)
        Project.objects.filter(id=project_id).update(
            final_status=Project.FinalStatus.FAILED, final_error=str(exc)[:1000]
        )
        return

    project.refresh_from_db()
    if project.final_video:
        project.final_video.storage.delete(project.final_video.name)
    project.final_video.name = relative
    project.final_status = Project.FinalStatus.DONE
    project.final_error = ""
    project.save()
