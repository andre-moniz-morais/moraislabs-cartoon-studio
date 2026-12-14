"""Catálogo de modelos com cache (e cópia antiga como rede de segurança)."""
import logging

from django.conf import settings
from django.core.cache import cache

from .openrouter import OpenRouterError
from .ranking import rank_text_models, rank_video_models

log = logging.getLogger(__name__)

STALE_TTL = 7 * 24 * 3600

RANKING_NOTES = {
    "text": (
        "Ordenados pelo índice de inteligência (Artificial Analysis) fornecido pelo OpenRouter. "
        "Os modelos sem avaliação ficam no fim."
    ),
    "video": (
        "O OpenRouter não publica um ranking de qualidade para vídeo. A ordem é: lista curada "
        "(VIDEO_MODEL_PRIORITY), depois resolução máxima e preço (proxy de qualidade) e, por fim, popularidade."
    ),
}


def _cached(kind, loader, refresh):
    key = f"or:models:{kind}:v1"
    if not refresh:
        data = cache.get(key)
        if data is not None:
            return data
    try:
        data = loader()
    except OpenRouterError:
        stale = cache.get(key + ":stale")
        if stale is not None:
            log.warning("Catálogo %s indisponível; a usar cópia antiga.", kind)
            return stale
        raise
    cache.set(key, data, settings.MODEL_CACHE_SECONDS)
    cache.set(key + ":stale", data, STALE_TTL)
    return data


def get_text_models(client, refresh=False):
    return _cached("text", lambda: rank_text_models(client.list_text_models()), refresh)


def get_video_models(client, refresh=False):
    def load():
        raw = client.list_video_models()
        try:
            popularity = client.video_popularity()
        except OpenRouterError:
            popularity = []
        return rank_video_models(raw, popularity, settings.VIDEO_MODEL_PRIORITY)

    return _cached("video", load, refresh)


def find_video_model(client, model_id):
    """Metadados do modelo de vídeo, ou None se o catálogo não estiver acessível."""
    try:
        for model in get_video_models(client):
            if model["id"] == model_id:
                return model
    except OpenRouterError:
        log.warning("Sem catálogo de vídeo para %s.", model_id)
    return None
