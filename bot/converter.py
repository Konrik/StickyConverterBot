from __future__ import annotations

import asyncio
import io
import math
import logging
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image, ImageSequence, ImageOps

from .i18n import tr

AnimMode = Literal["speedup", "trim"]

MAX_STATIC_BYTES = 500 * 1024  # Telegram limit is 512 KB
MAX_VIDEO_BYTES = 255 * 1024   # Telegram limit is 256 KB
MAX_VIDEO_DURATION = 2.98      # Telegram hard limit is 3.0 s
TARGET_VIDEO_DURATION = 2.92   # Safe margin under 3.0 s


class ConversionError(Exception):
    """Raised when media conversion fails or cannot fit Telegram constraints."""


@dataclass(frozen=True)
class ConvertedSticker:
    data: bytes
    format: Literal["static", "video"]
    filename: str
    was_long: bool
    original_duration: float
    final_duration: float
    anim_mode: AnimMode


def _compute_static_size(width: int, height: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        return (512, 512)
    if width >= height:
        new_w = 512
        new_h = max(1, min(512, round(height * 512 / width)))
    else:
        new_h = 512
        new_w = max(1, min(512, round(width * 512 / height)))
    return (new_w, new_h)


def _compute_video_size(width: int, height: int) -> tuple[int, int]:
    """One side must be exactly 512px, the other <= 512px and even for yuva420p."""
    if width <= 0 or height <= 0:
        return (512, 512)
    if width >= height:
        new_w = 512
        raw_h = height * 512 / width
        new_h = max(2, min(512, int(round(raw_h / 2.0) * 2)))
    else:
        new_h = 512
        raw_w = width * 512 / height
        new_w = max(2, min(512, int(round(raw_w / 2.0) * 2)))
    return (new_w, new_h)


def _convert_static_sync(raw_bytes: bytes) -> ConvertedSticker:
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        if img.width * img.height > 32_000_000:
            raise ConversionError(tr("image_large"))
        img = ImageOps.exif_transpose(img).convert("RGBA")
    except ConversionError:
        raise
    except Exception as exc:
        raise ConversionError(tr("image_invalid")) from exc

    target_size = _compute_static_size(img.width, img.height)
    resized = img.resize(target_size, Image.Resampling.LANCZOS)

    # Try lossless WebP first for crisp edges and transparency
    buf = io.BytesIO()
    resized.save(buf, format="WEBP", lossless=True, method=6)
    data = buf.getvalue()

    if len(data) > MAX_STATIC_BYTES:
        for quality in (92, 85, 75, 65, 50):
            buf = io.BytesIO()
            resized.save(buf, format="WEBP", lossless=False, quality=quality, method=6)
            data = buf.getvalue()
            if len(data) <= MAX_STATIC_BYTES:
                break

    if len(data) > MAX_STATIC_BYTES:
        raise ConversionError(tr("image_size"))

    return ConvertedSticker(
        data=data,
        format="static",
        filename="sticker.webp",
        was_long=False,
        original_duration=0.0,
        final_duration=0.0,
        anim_mode="speedup",
    )


def _extract_frames(raw_bytes: bytes) -> tuple[list[tuple[Image.Image, float]], tuple[int, int]]:
    try:
        img = Image.open(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise ConversionError(tr("video_invalid")) from exc

    frames: list[tuple[Image.Image, float]] = []
    canvas_size = (img.width, img.height)

    for frame in ImageSequence.Iterator(img):
        if len(frames) >= 1500 or img.width * img.height * (1 + len(frames)) > 40_000_000:
            raise ConversionError(tr("video_large"))
        # Animated WebP populates the frame duration only after decoding.
        frame.load()
        duration_ms = frame.info.get("duration", img.info.get("duration", 40))
        try:
            duration_ms = float(duration_ms)
        except (TypeError, ValueError):
            duration_ms = 40.0
        if duration_ms < 10.0:
            duration_ms = 40.0
        rgba = frame.convert("RGBA")
        frames.append((rgba, duration_ms / 1000.0))

    return frames, canvas_size


def _apply_duration_policy(
    frames: list[tuple[Image.Image, float]],
    mode: AnimMode,
) -> tuple[list[tuple[Image.Image, float]], bool, float, float]:
    original_duration = sum(d for _, d in frames)
    if original_duration <= MAX_VIDEO_DURATION:
        return frames, False, original_duration, original_duration

    if mode == "trim":
        trimmed: list[tuple[Image.Image, float]] = []
        elapsed = 0.0
        for img, dur in frames:
            if elapsed + dur > TARGET_VIDEO_DURATION:
                remaining = TARGET_VIDEO_DURATION - elapsed
                if remaining >= 0.02:
                    trimmed.append((img, remaining))
                    elapsed += remaining
                break
            trimmed.append((img, dur))
            elapsed += dur
        return trimmed, True, original_duration, elapsed

    # Default: speedup to fit the whole animation cleanly into <= 2.92s
    scale = TARGET_VIDEO_DURATION / original_duration
    sped_up = [(img, dur * scale) for img, dur in frames]
    return sped_up, True, original_duration, TARGET_VIDEO_DURATION


def _run_ffmpeg_encode(
    ffmpeg_path: str,
    concat_file: Path,
    output_file: Path,
    fps: int,
    bitrate: str,
    crf: int,
    duration: float,
) -> bytes:
    cmd = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-filter_threads",
        "2",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-an",
        "-sn",
        "-dn",
        "-vf",
        f"fps={fps}",
        "-frames:v",
        str(max(1, math.ceil(duration * fps - 1e-8))),
        "-c:v",
        "libvpx-vp9",
        "-threads",
        "2",
        "-pix_fmt",
        "yuva420p",
        "-auto-alt-ref",
        "0",
        "-b:v",
        bitrate,
        "-crf",
        str(crf),
        "-deadline",
        "good",
        "-cpu-used",
        "3",
        "-row-mt",
        "1",
        str(output_file),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ConversionError(tr("ffmpeg")) from exc
    if proc.returncode != 0:
        logging.getLogger(__name__).error("FFmpeg: %s", proc.stderr.decode(errors="replace")[-800:])
        raise ConversionError(tr("vp9"))
    return output_file.read_bytes()


def _convert_animated_sync(
    raw_bytes: bytes,
    ffmpeg_path: str,
    mode: AnimMode = "speedup",
    start: float = 0,
) -> ConvertedSticker:
    frames, (orig_w, orig_h) = _extract_frames(raw_bytes)
    if not frames:
        raise ConversionError(tr("no_frames"))
    if len(frames) == 1:
        # Sometimes emotes flagged animated only have 1 frame
        return _convert_static_sync(raw_bytes)

    orig_dur = sum(d for _, d in frames)
    if start:
        if not 0 <= start < orig_dur:
            raise ConversionError(tr("bad_time"))
        for i, (frame, duration) in enumerate(frames):
            if start < duration:
                frames = [(frame, duration-start)] + frames[i+1:]
                break
            start -= duration
    processed_frames, _, _, final_dur = _apply_duration_policy(frames, mode)
    was_long = orig_dur > MAX_VIDEO_DURATION
    target_size = _compute_video_size(orig_w, orig_h)

    # Quality ladder to guarantee output <= 255 KB
    presets = (
        (30, "400k", 24),
        (30, "260k", 30),
        (24, "180k", 35),
        (20, "120k", 40),
        (15, "80k", 46),
        (12, "50k", 52),
        (10, "32k", 58),
    )

    with tempfile.TemporaryDirectory(prefix="stv_conv_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        concat_lines: list[str] = ["ffconcat version 1.0"]
        last_frame_name = ""

        # Sample the entire timeline at most 30 times per second before resizing.
        elapsed = 0.0
        tick = 0
        for idx, (frame_img, dur) in enumerate(processed_frames):
            elapsed += dur
            start = tick
            while tick / 30 < elapsed - 1e-8:
                tick += 1
            if tick == start:
                continue
            resized = frame_img.resize(target_size, Image.Resampling.LANCZOS)
            frame_name = f"f_{idx:04d}.png"
            resized.save(tmp_dir / frame_name, format="PNG", compress_level=1)
            concat_lines.append(f"file '{frame_name}'")
            concat_lines.append("option framerate 30")
            concat_lines.append(f"duration {(tick - start) / 30:.6f}")
            last_frame_name = frame_name

        # Repeat final frame per ffmpeg concat demuxer spec so its duration is honoured
        concat_lines.append(f"file '{last_frame_name}'")
        concat_lines.append("option framerate 30")
        concat_file = tmp_dir / "frames.txt"
        concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        output_file = tmp_dir / "sticker.webm"
        best_data: bytes | None = None

        for fps, bitrate, crf in presets:
            data = _run_ffmpeg_encode(
                ffmpeg_path=ffmpeg_path,
                concat_file=concat_file,
                output_file=output_file,
                fps=fps,
                bitrate=bitrate,
                crf=crf,
                duration=final_dur,
            )
            best_data = data
            if 0 < len(data) <= MAX_VIDEO_BYTES:
                return ConvertedSticker(
                    data=data,
                    format="video",
                    filename="sticker.webm",
                    was_long=was_long,
                    original_duration=orig_dur,
                    final_duration=final_dur,
                    anim_mode=mode,
                )

    size_kb = (len(best_data) / 1024) if best_data else 0
    raise ConversionError(
        tr("video_size", size_kb)
    )


async def convert_emote(
    raw_bytes: bytes,
    *,
    animated: bool,
    ffmpeg_path: str = "ffmpeg",
    anim_mode: AnimMode = "speedup",
) -> ConvertedSticker:
    if not animated:
        return await asyncio.to_thread(_convert_static_sync, raw_bytes)
    return await asyncio.to_thread(_convert_animated_sync, raw_bytes, ffmpeg_path, anim_mode)
