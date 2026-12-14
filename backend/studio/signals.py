"""Remove ficheiros do disco quando as linhas da BD são apagadas."""
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import CharacterImage, Project, Scene


def _delete_file(field):
    if field and field.name:
        try:
            field.storage.delete(field.name)
        except Exception:  # noqa: BLE001 - limpeza best-effort
            pass


@receiver(post_delete, sender=CharacterImage)
def _character_image_deleted(sender, instance, **kwargs):
    _delete_file(instance.image)


@receiver(post_delete, sender=Scene)
def _scene_deleted(sender, instance, **kwargs):
    _delete_file(instance.video)


@receiver(post_delete, sender=Project)
def _project_deleted(sender, instance, **kwargs):
    _delete_file(instance.final_video)
