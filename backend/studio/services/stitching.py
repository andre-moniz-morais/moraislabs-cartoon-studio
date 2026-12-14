"""Junta os clipes gerados num único MP4 com ffmpeg."""
import json
import subprocess


class StitchError(Exception):
    pass


def _probe(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "json", path],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        streams = json.loads(out).get("streams", [])
    except FileNotFoundError as exc:
        raise StitchError("ffmpeg/ffprobe não está instalado no servidor.") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError) as exc:
        raise StitchError("Não foi possível ler um dos clipes (ficheiro inválido).") from exc
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video:
        raise StitchError("Um dos clipes não tem vídeo.")
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def stitch(paths, output_path, fps=24):
    """Concatena `paths` (ordem dada) em `output_path` (MP4 H.264). Funciona com 1 ou mais clipes.

    Todos os clipes são normalizados para a resolução do primeiro; o áudio só é mantido
    se todos os clipes o tiverem."""
    if not paths:
        raise StitchError("Não há clipes para compilar.")
    infos = [_probe(p) for p in paths]
    width = infos[0]["width"] - infos[0]["width"] % 2 or 1280
    height = infos[0]["height"] - infos[0]["height"] % 2 or 720
    with_audio = all(i["audio"] for i in infos)

    cmd = ["ffmpeg", "-y", "-v", "error"]
    for p in paths:
        cmd += ["-i", p]

    chains, concat_inputs = [], ""
    for idx in range(len(paths)):
        chains.append(
            f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[v{idx}]"
        )
        concat_inputs += f"[v{idx}]"
        if with_audio:
            chains.append(f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo[a{idx}]")
            concat_inputs += f"[a{idx}]"
    concat = f"{concat_inputs}concat=n={len(paths)}:v=1:a={1 if with_audio else 0}[v]" + ("[a]" if with_audio else "")
    chains.append(concat)

    cmd += ["-filter_complex", ";".join(chains), "-map", "[v]"]
    if with_audio:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", output_path]

    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=1200, check=True)
    except FileNotFoundError as exc:
        raise StitchError("ffmpeg não está instalado no servidor.") from exc
    except subprocess.TimeoutExpired as exc:
        raise StitchError("A compilação demorou demasiado tempo.") from exc
    except subprocess.CalledProcessError as exc:
        raise StitchError(f"Falha do ffmpeg: {(exc.stderr or '').strip()[-300:]}") from exc
