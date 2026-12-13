"""Local image and video preparation for Telegram uploads."""

from __future__ import annotations

import io
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .converter import (
    ConversionError,
    ConvertedSticker,
    MAX_VIDEO_BYTES,
    _convert_static_sync,
    _convert_animated_sync,
)
from .i18n import tr

FILE_LIMIT = 20 * 1024 * 1024


def run(args):
    try:
        return subprocess.run(args, timeout=65, capture_output=True, check=True).stdout
    except FileNotFoundError as exc:
        raise ConversionError(tr("ffmpeg")) from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConversionError(tr("video_invalid")) from exc


def convert_file(data: bytes, ffmpeg: str, mode: str, start: float = 0) -> ConvertedSticker:
    if len(data) > FILE_LIMIT:
        raise ConversionError(tr("large_upload"))
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"avif", b"avis"):
        with tempfile.TemporaryDirectory(prefix="stv_photo_") as folder:
            src = Path(folder) / "photo.heic"
            src.write_bytes(data)
            png = run([ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file",
                       "-threads", "2", "-f", "mov", "-i", str(src), "-frames:v", "1",
                       "-vf", "scale=512:512:force_original_aspect_ratio=decrease:flags=lanczos",
                       "-c:v", "png", "-f", "image2pipe", "pipe:1"])
            return _convert_static_sync(png)
    if data.startswith((b"GIF87a", b"GIF89a")):
        demux = "gif"
    elif data[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free"):
        demux = "mov"
    elif data.startswith(b"\x1a\x45\xdf\xa3"):
        demux = "matroska"
    else:
        try:
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as img:
                animated = getattr(img, "is_animated", False)
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            raise ConversionError(tr("bad_upload")) from exc
        if animated:
            return _convert_animated_sync(data, ffmpeg, mode, start)
        return _convert_static_sync(data)

    path = Path(shutil.which(ffmpeg) or ffmpeg)
    sibling = path.with_name("ffprobe" + path.suffix)
    probe = str(sibling) if sibling.is_file() else "ffprobe"
    with tempfile.TemporaryDirectory(prefix="stv_media_") as folder:
        src = Path(folder) / "input.bin"
        dst = Path(folder) / "sticker.webm"
        src.write_bytes(data)
        # Force the detected container. Never let a document act as a playlist.
        opts = ["-v", "error", "-protocol_whitelist", "file", "-threads", "2"]
        meta = json.loads(
            run(
                [
                    probe,
                    *opts,
                    "-f",
                    demux,
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height,duration,codec_name:format=duration",
                    "-of",
                    "json",
                    str(src),
                ]
            )
        )
        try:
            stream = meta["streams"][0]
            duration = float(stream.get("duration") or meta["format"]["duration"])
            pixels = int(stream["width"]) * int(stream["height"])
        except (KeyError, ValueError, IndexError, TypeError) as exc:
            raise ConversionError(tr("video_invalid")) from exc
        if not math.isfinite(duration) or not 0 < duration <= 600 or not 0 < pixels <= 16_777_216:
            raise ConversionError(tr("video_large"))
        if not 0 <= start < duration:
            raise ConversionError(tr("bad_time"))
        long = duration > 3
        seconds = min(duration - start, 3.0)
        factor = 2.95 / duration if long and mode == "speedup" else 1.0
        if factor != 1:
            seconds = 2.95
        for fps, quality, rate in (
            (30, 26, 420),
            (24, 35, 285),
            (18, 42, 170),
            (12, 52, 85),
            (10, 60, 42),
        ):
            vf = (
                f"setpts=(PTS-STARTPTS)*{factor:.10f},fps={fps}:round=up,"
                "scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
                "setsar=1,format=yuva420p"
            )
            before = ["-ss", str(start)] if start and demux != "gif" else []
            if start and demux == "gif":
                vf = f"trim=start={start}," + vf
            if demux == "matroska" and stream.get("codec_name") == "vp9":
                before += ["-c:v", "libvpx-vp9"]
            run(
                [
                    ffmpeg,
                    *opts,
                    "-nostdin",
                    "-y",
                    "-filter_threads",
                    "2",
                    *before,
                    "-f",
                    demux,
                    "-i",
                    str(src),
                    "-map",
                    "0:v:0",
                    "-map_metadata",
                    "-1",
                    "-an",
                    "-sn",
                    "-dn",
                    "-vf",
                    vf,
                    "-frames:v",
                    str(min(3 * fps, math.ceil(seconds * fps))),
                    "-c:v",
                    "libvpx-vp9",
                    "-threads",
                    "2",
                    "-auto-alt-ref",
                    "0",
                    "-b:v",
                    f"{rate}k",
                    "-crf",
                    str(quality),
                    "-cpu-used",
                    "4",
                    str(dst),
                ]
            )
            if not 0 < dst.stat().st_size <= MAX_VIDEO_BYTES:
                continue
            check = json.loads(
                run(
                    [
                        probe,
                        "-v",
                        "error",
                        "-show_entries",
                        "stream=width,height,codec_name:format=duration",
                        "-of",
                        "json",
                        str(dst),
                    ]
                )
            )
            (video,) = check["streams"]
            actual = float(check["format"]["duration"])
            if (
                video["codec_name"] != "vp9"
                or max(video["width"], video["height"]) != 512
                or not 0 < actual <= 3.0
            ):
                continue
            return ConvertedSticker(
                dst.read_bytes(), "video", "sticker.webm", long, duration, actual, mode
            )
        raise ConversionError(tr("video_size", dst.stat().st_size / 1024))
