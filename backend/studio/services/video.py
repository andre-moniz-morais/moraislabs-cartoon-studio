"""Construção do pedido de geração de vídeo para uma cena."""
from .images import collect_reference_urls
from .prompts import compose_scene_prompt
from .ranking import snap_duration


class VideoRequestError(Exception):
    pass


def build_video_payload(project, scene, model):
    """Devolve (payload, aviso). `model` são os metadados normalizados (ou None)."""
    notice = ""
    payload = {
        "model": project.video_model,
        "prompt": compose_scene_prompt(project, scene),
        "duration": snap_duration(model, scene.duration),
    }

    aspect = project.aspect_ratio
    if aspect and (not model or not model["supported_aspect_ratios"] or aspect in model["supported_aspect_ratios"]):
        payload["aspect_ratio"] = aspect
    elif aspect and model:
        notice += f"Formato {aspect} não suportado por este modelo; usado o predefinido. "

    resolution = project.resolution
    if resolution and (not model or not model["supported_resolutions"] or resolution in model["supported_resolutions"]):
        payload["resolution"] = resolution

    if model and model["audio_supported"]:
        payload["generate_audio"] = bool(project.generate_audio)

    characters = list(scene.characters.prefetch_related("images"))
    if characters:
        if model and model["supports_references"] is False:
            notice += (
                "Este modelo não aceita imagens de referência; a identidade das personagens "
                "depende apenas da descrição."
            )
        else:
            refs = collect_reference_urls(characters)
            if refs:
                payload["input_references"] = [
                    {"type": "image_url", "image_url": {"url": url}} for url in refs
                ]
    if model and model["requires_image"] and "input_references" not in payload:
        raise VideoRequestError(
            "Este modelo exige uma imagem de referência: adiciona personagens com imagens à cena."
        )
    return payload, notice.strip()
