import json
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import os
from typing import Any, List, Optional

STATE_PATH = Path(__file__).resolve().parent.parent / "ui_state.json"

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
STATE_PATH = Path(__file__).resolve().parent.parent / "ui_state.json"

app = FastAPI(title="Video Slice Assembler")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Missing config.json at {CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_timestamp_from_name(filename: str) -> str:
    """
    Attempts to extract a sortable timestamp from common filename patterns:
    - 2026-12-24_20-53-00 / 20261224_205300 / 2026-12-24 20.53.00
    - Unix epoch (10 digits)
    Falls back to the filename itself for deterministic sorting.
    """
    stem = Path(filename).stem

    # YYYY-MM-DD HH:MM:SS or YYYYMMDD_HHMMSS
    m = re.search(
        r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[-_ T.]?(\d{2})[-_.]?(\d{2})[-_.]?(\d{2})",
        stem,
    )
    if m:
        y, mo, d, h, mi, s = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s))
            return dt.isoformat()
        except ValueError:
            pass

    # YYYY-MM-DD only
    m_date = re.search(r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})", stem)
    if m_date:
        y, mo, d = m_date.groups()
        try:
            return datetime(int(y), int(mo), int(d)).isoformat()
        except ValueError:
            pass

    # 10-digit unix timestamp
    m_epoch = re.search(r"\b(1[5-9]\d{8})\b", stem)
    if m_epoch:
        return datetime.fromtimestamp(int(m_epoch.group(1))).isoformat()

    return stem.lower()


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", "\\n")
    )

def get_position_expr(
    position: str,
    margin_left: int = 30,
    margin_right: int = 30,
    margin_top: int = 30,
    margin_bottom: int = 50,
) -> tuple[str, str]:
    positions = {
        "bottom-left": (f"{margin_left}", f"h-th-{margin_bottom}"),
        "bottom-center": ("(w-text_w)/2", f"h-th-{margin_bottom}"),
        "bottom-right": (f"w-tw-{margin_right}", f"h-th-{margin_bottom}"),
        "top-left": (f"{margin_left}", f"{margin_top}"),
        "top-center": ("(w-text_w)/2", f"{margin_top}"),
        "top-right": (f"w-tw-{margin_right}", f"{margin_top}"),
        "center": ("(w-text_w)/2", "(h-text_h)/2"),
    }
    return positions.get(position, positions["bottom-center"])

def has_audio_stream(video_path: Path) -> bool:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "csv=p=0",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return bool(res.stdout.strip())


def get_video_duration(video_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return float(res.stdout.strip())
    except ValueError:
        return 0.0

@app.get("/api/state")
def get_ui_state():
    if not STATE_PATH.is_file():
        return {}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}

@app.post("/api/state")
def save_ui_state(state: dict[str, Any]):
    tmp_path = STATE_PATH.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp_path, STATE_PATH)
    return {"status": "ok"}

@app.get("/api/config")
def get_config():
    cfg = load_config()
    return {
        "output_filename": cfg.get("output_filename", "assembled_output.mp4"),
        "server_port": int(cfg.get("server_port", 8000)),
        "default_font": cfg.get("default_font", "Sans"),
        "default_font_size": cfg.get("default_font_size", 36),
        "production_dir": cfg["production_dir"],
    }


@app.get("/api/videos")
def list_videos():
    cfg = load_config()
    video_dir = Path(cfg["video_dir"])
    if not video_dir.is_dir():
        raise HTTPException(status_code=400, detail=f"Invalid video_dir: {video_dir}")

    items = []
    for p in video_dir.iterdir():
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in VIDEO_EXTS:
            items.append(
                {
                    "filename": p.name,
                    "timestamp": parse_timestamp_from_name(p.name),
                    "duration": get_video_duration(p),
                    "url": f"/api/media/video/{p.name}",
                }
            )
    items.sort(key=lambda x: x["timestamp"])
    return items


@app.get("/api/music")
def list_music():
    cfg = load_config()
    music_dir = Path(cfg["music_theme_dir"])
    if not music_dir.is_dir():
        return []

    items = [
        p.name
        for p in sorted(music_dir.iterdir())
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in AUDIO_EXTS
    ]
    return items


@app.get("/api/media/video/{filename}")
def serve_video(filename: str):
    cfg = load_config()
    path = (Path(cfg["video_dir"]) / filename).resolve()
    if not path.is_file() or path.parent != Path(cfg["video_dir"]).resolve():
        raise HTTPException(status_code=404, detail="Video not found")
    return FileResponse(path)


@app.get("/api/media/music/{filename}")
def serve_music(filename: str):
    cfg = load_config()
    path = (Path(cfg["music_theme_dir"]) / filename).resolve()
    if not path.is_file() or path.parent != Path(cfg["music_theme_dir"]).resolve():
        raise HTTPException(status_code=404, detail="Music file not found")
    return FileResponse(path)

class ClipSpec(BaseModel):
    filename: str
    start: float
    end: float
    text: str = ""
    position: str = "bottom-center"
    font: str = "Sans"
    font_size: int = 60
    rotation: int = 0  # 0, 90, 180, 270
    music_theme: Optional[str] = None
    music_volume: float = 0.3  # 0.0 to 2.0
    disable_original_audio: bool = False


class AssembleRequest(BaseModel):
    clips: List[ClipSpec]
    output_filename: Optional[str] = None

@app.get("/api/productions")
def list_productions():
    cfg = load_config()
    prod_dir = Path(cfg["production_dir"])
    if not prod_dir.is_dir():
        return []

    items = []
    for p in prod_dir.iterdir():
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in VIDEO_EXTS:
            stat = p.stat()
            items.append(
                {
                    "filename": p.name,
                    "size_bytes": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                    "url": f"/api/media/production/{p.name}",
                }
            )
    items.sort(key=lambda x: x["modified"], reverse=True)
    return items

@app.get("/api/media/production/{filename}")
def serve_production(filename: str):
    cfg = load_config()
    prod_dir = Path(cfg["production_dir"]).resolve()
    path = (prod_dir / filename).resolve()
    if not path.is_file() or path.parent != prod_dir:
        raise HTTPException(status_code=404, detail="Output video not found")
    return FileResponse(path)

@app.post("/api/assemble")
def assemble_video(req: AssembleRequest):
    if not req.clips:
        raise HTTPException(status_code=400, detail="No videos selected for assembly")

    cfg = load_config()
    video_dir = Path(cfg["video_dir"]).resolve()
    music_dir = Path(cfg["music_theme_dir"]).resolve()
    prod_dir = Path(cfg["production_dir"]).resolve()
    prod_dir.mkdir(parents=True, exist_ok=True)

    output_name = req.output_filename or cfg.get("output_filename", "assembled_output.mp4")
    output_path = prod_dir / output_name

    # Ensure clips are always spliced in chronological order
    sorted_clips = sorted(
        req.clips, key=lambda c: parse_timestamp_from_name(c.filename)
    )

    # Track cumulative playback position (in seconds) per music theme file
    music_offsets: dict[str, float] = {}
    music_durations: dict[str, float] = {}

    with tempfile.TemporaryDirectory() as tmpdir:
        segment_paths = []
        tmp_path = Path(tmpdir)

        for idx, clip in enumerate(sorted_clips):
            src = (video_dir / clip.filename).resolve()
            if not src.is_file():
                raise HTTPException(status_code=404, detail=f"Missing video: {clip.filename}")

            duration = clip.end - clip.start
            if duration <= 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid slice range for {clip.filename}: {clip.start} to {clip.end}",
                )

            seg_out = tmp_path / f"seg_{idx:03d}.mp4"
            cmd = [
                "ffmpeg",
                "-y",
                "-ss",
                f"{clip.start:.3f}",
                "-to",
                f"{clip.end:.3f}",
                "-i",
                str(src),
            ]

            use_music = False
            music_start = 0.0
            if clip.music_theme:
                music_file = (music_dir / clip.music_theme).resolve()
                if music_file.is_file():
                    use_music = True
                    if clip.music_theme not in music_durations:
                        music_durations[clip.music_theme] = get_video_duration(music_file)
                    track_dur = music_durations[clip.music_theme]

                    raw_offset = music_offsets.get(clip.music_theme, 0.0)
                    music_start = (raw_offset % track_dur) if track_dur > 0 else raw_offset
                    music_offsets[clip.music_theme] = raw_offset + duration

                    cmd.extend(["-stream_loop", "-1", "-i", str(music_file)])

            # Video filter (rotation -> scale/pad -> text overlay)
            vf_parts = []
            if clip.rotation == 90:
                vf_parts.append("transpose=1")
            elif clip.rotation == 180:
                vf_parts.append("transpose=1,transpose=1")
            elif clip.rotation == 270:
                vf_parts.append("transpose=2")

            vf_parts.extend([
                "scale=1920:1080:force_original_aspect_ratio=decrease",
                "pad=1920:1080:(ow-iw)/2:(oh-ih)/2",
                "fps=30",
            ])
            if clip.text.strip():
                escaped = escape_drawtext(clip.text.strip())
                x_expr, y_expr = get_position_expr(clip.position)
                vf_parts.append(
                    f"drawtext=text='{escaped}':font='{clip.font}':fontsize={clip.font_size}"
                    f":fontcolor=white:borderw=2:bordercolor=black:x={x_expr}:y={y_expr}"
                )
            vf = ",".join(vf_parts)

            use_orig_audio = has_audio_stream(src) and not clip.disable_original_audio

            if use_music:
                music_end = music_start + duration
                if use_orig_audio:
                    filter_complex = (
                        f"[0:v]{vf}[v];"
                        f"[1:a]atrim=start={music_start:.3f}:end={music_end:.3f},"
                        f"asetpts=PTS-STARTPTS,volume={clip.music_volume:.2f}[m];"
                        f"[0:a]aresample=48000[oa];"
                        f"[oa][m]amix=inputs=2:duration=first:dropout_transition=2[a]"
                    )
                else:
                    filter_complex = (
                        f"[0:v]{vf}[v];"
                        f"[1:a]atrim=start={music_start:.3f}:end={music_end:.3f},"
                        f"asetpts=PTS-STARTPTS,volume={clip.music_volume:.2f},aresample=48000[a]"
                    )
                cmd.extend(["-filter_complex", filter_complex, "-map", "[v]", "-map", "[a]"])
            else:
                if use_orig_audio:
                    cmd.extend(["-vf", vf, "-map", "0:v:0", "-map", "0:a:0"])
                else:
                    cmd.extend(
                        [
                            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                            "-vf", vf,
                            "-map", "0:v:0",
                            "-map", "1:a:0",
                            "-shortest",
                        ]
                    )

            cmd.extend(
                [
                    "-c:v", "libx264",
                    "-preset", "fast",
                    "-crf", "20",
                    "-pix_fmt", "yuv420p",
                    "-c:a", "aac",
                    "-ar", "48000",
                    "-ac", "2",
                    "-b:a", "192k",
                    str(seg_out),
                ]
            )

            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise HTTPException(
                    status_code=500,
                    detail=f"ffmpeg failed on {clip.filename}:\n{proc.stderr[-1000:]}",
                )
            segment_paths.append(seg_out)

        concat_list = tmp_path / "concat.txt"
        with open(concat_list, "w", encoding="utf-8") as f:
            for seg in segment_paths:
                f.write(f"file '{seg}'\n")

        concat_cmd = [
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy",
            str(output_path),
        ]
        proc = subprocess.run(concat_cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise HTTPException(
                status_code=500,
                detail=f"ffmpeg concat failed:\n{proc.stderr[-1000:]}",
            )

    return {
        "status": "ok",
        "output_path": str(output_path),
        "clips_count": len(sorted_clips),
    }

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    port = int(cfg.get("server_port", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=True)
