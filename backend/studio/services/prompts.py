"""Prompts do planeador (LLM de texto) e composição do prompt final de cada cena."""
import json
import re

MAX_CHARACTER_DESC = 600


class PlanError(Exception):
    pass


STORYBOARD_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "prompt": {"type": "string"},
                    "characters": {"type": "array", "items": {"type": "string"}},
                    "duration": {"type": "integer"},
                },
                "required": ["title", "prompt", "characters", "duration"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scenes"],
    "additionalProperties": False,
}

_SYSTEM = """You are a storyboard director for short 2D cartoon videos. The user describes a video step by step. \
Break it into a sequence of short clips (scenes). Each clip is generated independently by an AI video model that \
has no memory of the other clips.

Rules:
- Reply with JSON only, matching the requested schema.
- Follow the user's steps in the given order; cover every step (a step may become more than one clip). \
Use at most {max_scenes} clips.
- Every clip prompt must be self-contained: setting, action, camera movement, lighting and mood. When the setting \
continues from the previous clip, repeat its details so the look stays consistent.
- Refer to characters ONLY by their exact names from the cast list. Do NOT describe their appearance; the system \
adds each character's fixed design automatically.
- Never ask for text, subtitles or logos inside the video.
- "characters" lists the names of the cast members that appear in that clip.
- "duration" must be one of these values (seconds): {durations}.
- Write "prompt" in {prompt_language}. Write "title" in European Portuguese."""


def planner_messages(project, characters, durations, max_scenes):
    cast = "\n".join(
        f"- {c.name}: {c.description.strip()[:MAX_CHARACTER_DESC]}" for c in characters
    ) or "(no named characters)"
    system = _SYSTEM.format(
        max_scenes=max_scenes,
        durations=", ".join(str(d) for d in durations) if durations else "between 3 and 10",
        prompt_language="English" if project.prompt_language == "en" else "European Portuguese",
    )
    user = (
        f"Visual style: {project.style.strip()}\n"
        f"Aspect ratio: {project.aspect_ratio}\n\n"
        f"Cast (for context only; do not copy their descriptions into prompts):\n{cast}\n\n"
        f"Video, step by step:\n{project.brief.strip()}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def parse_storyboard(text):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise PlanError("O modelo não devolveu JSON válido. Tenta outro modelo de texto.")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise PlanError("O modelo devolveu JSON inválido. Tenta outro modelo de texto.") from exc
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list) or not scenes:
        raise PlanError("O modelo não devolveu nenhuma cena.")
    result = []
    for item in scenes:
        if not isinstance(item, dict) or not str(item.get("prompt", "")).strip():
            continue
        names = item.get("characters") or []
        result.append(
            {
                "title": str(item.get("title", "")).strip()[:200],
                "prompt": str(item["prompt"]).strip(),
                "characters": [str(n) for n in names if isinstance(n, str)],
                "duration": item.get("duration"),
            }
        )
    if not result:
        raise PlanError("O modelo não devolveu cenas utilizáveis.")
    return result


def compose_scene_prompt(project, scene):
    """Prompt final enviado ao modelo de vídeo: estilo + design fixo das personagens + cena."""
    parts = []
    style = project.style.strip()
    if style:
        parts.append(style.rstrip(".") + ".")
    chars = list(scene.characters.all())
    if chars:
        lines = "\n".join(f"- {c.name}: {c.description.strip()[:MAX_CHARACTER_DESC]}" for c in chars)
        parts.append(
            "Characters (identical design in every shot; keep them exactly consistent with any "
            f"reference images):\n{lines}"
        )
    parts.append(f"Scene: {scene.prompt.strip()}")
    return "\n\n".join(parts)
