import base64
import io

from django.conf import settings
from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
Image.MAX_IMAGE_PIXELS = 50_000_000


class InvalidImage(ValueError):
    pass


def validate_upload(upload):
    if upload.size > MAX_UPLOAD_BYTES:
        raise InvalidImage("A imagem excede 10 MB.")
    try:
        upload.seek(0)
        img = Image.open(upload)
        img.verify()
        fmt = img.format
        upload.seek(0)
        width, height = Image.open(upload).size
    except Exception as exc:  # noqa: BLE001
        raise InvalidImage("Ficheiro de imagem inválido.") from exc
    finally:
        upload.seek(0)
    if fmt not in ALLOWED_FORMATS:
        raise InvalidImage("Formato não suportado. Usa JPG, PNG ou WebP.")
    if min(width, height) < 64:
        raise InvalidImage("A imagem é demasiado pequena (mínimo 64 px).")


def reference_data_url(image_field, max_side=1024):
    """Imagem reduzida em JPEG como data URL base64 (aceite pelo OpenRouter para referências)."""
    with image_field.open("rb") as fh:
        img = Image.open(fh)
        img = ImageOps.exif_transpose(img)
        img.thumbnail((max_side, max_side))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            background = Image.new("RGB", img.size, (255, 255, 255))
            background.paste(img, mask=img.split()[-1])
            img = background
        else:
            img = img.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def collect_reference_urls(characters, limit=None):
    """Até `limit` imagens, em rodízio entre as personagens (todas ficam representadas)."""
    limit = limit or settings.MAX_REFERENCE_IMAGES
    queues = [list(c.images.all()) for c in characters]
    urls = []
    while len(urls) < limit and any(queues):
        for queue in queues:
            if queue and len(urls) < limit:
                urls.append(reference_data_url(queue.pop(0).image))
    return urls
