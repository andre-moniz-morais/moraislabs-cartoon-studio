import os
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

DEFAULT_STYLE = (
    "2D cartoon animation, flat vibrant colors, clean bold outlines, "
    "expressive characters, smooth motion"
)


def character_image_path(instance, filename):
    ext = os.path.splitext(filename)[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".png"
    return f"characters/{uuid.uuid4().hex}{ext}"


def scene_video_path(instance, filename):
    return f"scenes/{uuid.uuid4().hex}.mp4"


def final_video_path(instance, filename):
    return f"finals/{uuid.uuid4().hex}.mp4"


class CharacterQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self.filter(Q(owner=user) | Q(is_global=True))


class Character(models.Model):
    """Personagem fixa: descrição textual + imagens de referência."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="characters")
    name = models.CharField(max_length=80)
    description = models.TextField(
        help_text="Aspeto fixo da personagem: cores, roupa, traços, proporções."
    )
    is_global = models.BooleanField(default=False, help_text="Visível para todos os utilizadores.")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = CharacterQuerySet.as_manager()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CharacterImage(models.Model):
    character = models.ForeignKey(Character, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to=character_image_path)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]


class Project(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Rascunho"
        PLANNING = "planning", "A planear cenas"
        PLANNED = "planned", "Cenas prontas"
        GENERATING = "generating", "A gerar vídeos"
        DONE = "done", "Concluído"

    class FinalStatus(models.TextChoices):
        IDLE = "idle", "Por compilar"
        RUNNING = "running", "A compilar"
        DONE = "done", "Compilado"
        FAILED = "failed", "Falhou"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="projects")
    title = models.CharField(max_length=200)
    brief = models.TextField(blank=True)
    style = models.TextField(blank=True, default=DEFAULT_STYLE)
    prompt_language = models.CharField(max_length=2, choices=[("en", "English"), ("pt", "Português")], default="en")
    characters = models.ManyToManyField(Character, blank=True, related_name="projects")

    text_model = models.CharField(max_length=200, blank=True)
    video_model = models.CharField(max_length=200, blank=True)
    aspect_ratio = models.CharField(max_length=10, default="16:9")
    resolution = models.CharField(max_length=20, blank=True)
    generate_audio = models.BooleanField(default=False)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    error = models.TextField(blank=True)

    final_video = models.FileField(upload_to=final_video_path, null=True, blank=True)
    final_status = models.CharField(max_length=8, choices=FinalStatus.choices, default=FinalStatus.IDLE)
    final_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title

    @property
    def is_busy(self):
        return self.status in (self.Status.PLANNING, self.Status.GENERATING)


class Scene(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Por gerar"
        QUEUED = "queued", "Em fila"
        GENERATING = "generating", "A gerar"
        COMPLETED = "completed", "Pronta"
        FAILED = "failed", "Falhou"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="scenes")
    order = models.PositiveIntegerField(default=0)
    title = models.CharField(max_length=200, blank=True)
    prompt = models.TextField(blank=True)
    characters = models.ManyToManyField(Character, blank=True, related_name="scenes")
    duration = models.PositiveSmallIntegerField(default=5)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IDLE)
    progress = models.PositiveSmallIntegerField(default=0)
    job_id = models.CharField(max_length=200, blank=True)
    polling_url = models.CharField(max_length=500, blank=True)
    video = models.FileField(upload_to=scene_video_path, null=True, blank=True)
    error = models.TextField(blank=True)
    notice = models.TextField(blank=True)
    cost = models.DecimalField(max_digits=10, decimal_places=4, null=True, blank=True)
    sent_prompt = models.TextField(blank=True)
    poll_errors = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["order", "id"]

    @property
    def in_flight(self):
        return self.status in (self.Status.QUEUED, self.Status.GENERATING)
