"""ffmpeg: normalise every clip of a chapter (1920x1080, 30 fps, H.264), burn in the terminal and card text, hold the
last frame for a moment, and join the clips into .local/demo/chapters/<NN-name>.mp4. Waits were never recorded."""
import json
import subprocess
from pathlib import Path

from scripts.demo import config

MAX_CAPTION = 100
FFMPEG = str(config.BIN / "ffmpeg")
BAR = f"drawbox=x=0:y=ih-110:w=iw:h=110:color=0x111111@1:t=fill,drawbox=x=0:y=ih-116:w=iw:h=6:color=0xffd400@1:t=fill"


def ffmpeg(*args):
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", *[str(a) for a in args]], check=True)


def text_filter(text_file: Path, size: int, x: str, y: str, color: str = "white") -> str:
    return (
        f"drawtext=fontfile={config.FONT}:textfile={text_file}:fontsize={size}:fontcolor={color}:x={x}:y={y}"
    )


def write_text(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


def normalise(clip: dict, work: Path) -> Path:
    out = work / f"{clip['id']}.mp4"
    scale = (
        f"fps={config.FPS},scale={config.WIDTH}:{config.HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={config.WIDTH}:{config.HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
    )
    hold = f"tpad=stop_mode=clone:stop_duration={config.HOLD_SECONDS},format=yuv420p"
    encode = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", config.FPS, "-an", out]
    if clip["kind"] == "card":
        return card(clip, out, scale, encode, work)
    filters = [scale]
    if clip["kind"] == "term":
        assert len(clip["caption"]) <= MAX_CAPTION, f"caption too long: {clip['caption']}"
        text = write_text(work / f"{clip['id']}.txt", clip["caption"])
        size = min(34, int(1800 / (len(clip["caption"]) * 0.66)))  # long captions shrink to stay on one line
        filters += [BAR, text_filter(text, size, "48", "h-85")]
    filters.append(hold)
    ffmpeg("-ss", clip["trim"], "-i", clip["file"], "-vf", ",".join(filters), *encode)
    return out


def card(clip: dict, out: Path, scale: str, encode: list, work: Path) -> Path:
    seconds = clip["seconds"] + config.HOLD_SECONDS
    if clip["image"]:
        filters = [scale]
        if clip["subtitle"]:
            # the picture sits above the caption bar, not under it
            fit = (
                f"fps={config.FPS},scale={config.WIDTH}:{config.HEIGHT - 120}:force_original_aspect_ratio=decrease,"
                f"pad={config.WIDTH}:{config.HEIGHT}:(ow-iw)/2:0:color=0x1e1e2e,setsar=1"
            )
            filters = [fit, BAR, text_filter(write_text(work / f"{clip['id']}.sub.txt", clip["subtitle"]), 34, "48", "h-85")]
        ffmpeg("-loop", 1, "-t", seconds, "-i", clip["image"], "-vf", ",".join(filters + ["format=yuv420p"]), *encode)
        return out
    title = write_text(work / f"{clip['id']}.title.txt", clip["title"])
    subtitle = write_text(work / f"{clip['id']}.sub.txt", clip["subtitle"])
    filters = f"{text_filter(title, 72, '(w-text_w)/2', 'h/2-90')},{text_filter(subtitle, 38, '(w-text_w)/2', 'h/2+40', '0xffd400')}"
    ffmpeg(
        "-f", "lavfi", "-i", f"color=c=0x1c2fd6:s={config.WIDTH}x{config.HEIGHT}:r={config.FPS}:d={seconds}",
        "-vf", f"{filters},format=yuv420p", *encode,
    )
    return out


def stitch(chapter: str, filename: str) -> Path:
    manifest = json.loads((config.CLIPS / chapter / "manifest.json").read_text())
    work = config.CLIPS / chapter / "norm"
    work.mkdir(parents=True, exist_ok=True)
    parts = [normalise(clip, work) for clip in manifest["clips"]]
    listing = work / "list.txt"
    listing.write_text("".join(f"file '{part}'\n" for part in parts))
    config.CHAPTERS.mkdir(parents=True, exist_ok=True)
    out = config.CHAPTERS / f"{filename}.mp4"
    ffmpeg("-f", "concat", "-safe", 0, "-i", listing, "-c", "copy", "-movflags", "+faststart", out)
    return out
