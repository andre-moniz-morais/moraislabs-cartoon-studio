"""Normalização e ordenação (melhor → pior) dos modelos do OpenRouter."""
import re

_RES_RE = re.compile(r"(\d{3,4})\s*p", re.I)
_SIZE_RE = re.compile(r"(\d{3,5})\s*x\s*(\d{3,5})", re.I)


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _per_million(value):
    number = _float(value)
    return None if number is None else round(number * 1_000_000, 4)


# --------------------------------------------------------------------- texto
def normalize_text_model(raw):
    pricing = raw.get("pricing") or {}
    bench = ((raw.get("benchmarks") or {}).get("artificial_analysis")) or {}
    top = raw.get("top_provider") or {}
    supported = raw.get("supported_parameters") or []
    return {
        "id": raw.get("id"),
        "name": raw.get("name") or raw.get("id"),
        "context_length": raw.get("context_length") or top.get("context_length"),
        "price_in": _per_million(pricing.get("prompt")),
        "price_out": _per_million(pricing.get("completion")),
        "intelligence_index": _float(bench.get("intelligence_index")),
        "supports_structured": "structured_outputs" in supported or "response_format" in supported,
    }


def rank_text_models(raw_models):
    """Ordena pelo índice de inteligência (Artificial Analysis); sem score fica no fim,
    mantendo a ordem original da API (estável)."""
    models = [normalize_text_model(m) for m in raw_models if m.get("id")]
    models.sort(key=lambda m: (m["intelligence_index"] is None, -(m["intelligence_index"] or 0)))
    for position, model in enumerate(models, start=1):
        model["rank"] = position
        model["rank_basis"] = "intelligence_index" if model["intelligence_index"] is not None else "sem_benchmark"
    return models


# --------------------------------------------------------------------- vídeo
def _resolution_height(value):
    """'720p' -> 720; '4k' -> 2160; '1280x720' -> 720."""
    text = str(value).lower()
    if "4k" in text:
        return 2160
    match = _RES_RE.search(text)
    if match:
        return int(match.group(1))
    match = _SIZE_RE.search(text)
    if match:
        return min(int(match.group(1)), int(match.group(2)))
    return 0


def _usd_prices(skus):
    prices = []
    for key, value in (skus or {}).items():
        number = _float(value)
        if number is None or number <= 0:
            continue
        prices.append(number / 100 if "cents" in str(key).lower() else number)
    return prices


def normalize_video_model(raw):
    input_modalities = raw.get("input_modalities")
    required = raw.get("required_input_modalities") or []
    prices = _usd_prices(raw.get("pricing_skus"))
    resolutions = raw.get("supported_resolutions") or []
    sizes = raw.get("supported_sizes") or []
    heights = [_resolution_height(r) for r in [*resolutions, *sizes]]
    return {
        "id": raw.get("id"),
        "name": raw.get("name") or raw.get("id"),
        "description": raw.get("description") or "",
        "supported_durations": raw.get("supported_durations") or [],
        "supported_resolutions": resolutions,
        "supported_aspect_ratios": raw.get("supported_aspect_ratios") or [],
        "default_resolution": raw.get("default_resolution"),
        "supports_references": None if input_modalities is None else "image" in input_modalities,
        "requires_image": "image" in required,
        "audio_supported": raw.get("generate_audio") is not None,
        "price_hint": min(prices) if prices else None,
        "price_max": max(prices) if prices else None,
        "pricing_skus": raw.get("pricing_skus") or {},
        "max_height": max(heights) if heights else 0,
    }


def rank_video_models(raw_models, popularity=None, curated=None):
    """O OpenRouter não publica um ranking de qualidade para vídeo. Ordem:
    1) lista curada (VIDEO_MODEL_PRIORITY); 2) resolução máxima e preço máximo como
    proxy de qualidade; 3) popularidade semanal como desempate."""
    popularity = list(popularity or [])
    curated = list(curated or [])
    models = [normalize_video_model(m) for m in raw_models if m.get("id")]

    def key(model):
        curated_pos = curated.index(model["id"]) if model["id"] in curated else len(curated)
        pop_pos = popularity.index(model["id"]) if model["id"] in popularity else len(popularity)
        return (curated_pos, -model["max_height"], -(model["price_max"] or 0), pop_pos, model["id"])

    models.sort(key=key)
    for position, model in enumerate(models, start=1):
        model["rank"] = position
        model["rank_basis"] = "curada" if model["id"] in curated else "estimada"
    return models


def snap_duration(model, wanted, fallback=5):
    """Escolhe a duração suportada mais próxima de `wanted`."""
    options = [int(d) for d in (model or {}).get("supported_durations") or [] if str(d).isdigit() or isinstance(d, int)]
    try:
        wanted = int(wanted)
    except (TypeError, ValueError):
        wanted = fallback
    if not options:
        return wanted
    return min(options, key=lambda d: (abs(d - wanted), d))
