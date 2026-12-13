import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from bot.media import convert_file
from bot.ai_emoji import preview
from bot.converter import ConversionError


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg suite missing")
class MediaTests(unittest.TestCase):
    def assert_video(self, result, duration):
        with Image.open(io.BytesIO(preview(result.data, True, "ffmpeg"))) as frame:
            self.assertEqual(frame.size, (480, 160))
        self.assertEqual(result.format, "video")
        self.assertLessEqual(len(result.data), 256 * 1024)
        self.assertAlmostEqual(result.final_duration, duration, delta=0.1)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "output.webm"
            path.write_bytes(result.data)
            raw = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries",
                "stream=codec_name,width,height,r_frame_rate:format=duration",
                "-of", "json", str(path),
            ], timeout=30)
        info = json.loads(raw)
        video, = info["streams"]  # no sound or other streams
        self.assertEqual(video["codec_name"], "vp9")
        self.assertEqual(max(video["width"], video["height"]), 512)
        n, d = map(int, video["r_frame_rate"].split("/"))
        self.assertLessEqual(n / d, 30)
        self.assertLessEqual(float(info["format"]["duration"]), 3)

    def test_mp4_with_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "portrait.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=128x192:rate=12",
                "-f", "lavfi", "-i", "sine=frequency=1100", "-t", "5", "-threads", "2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
            ], check=True, timeout=60)
            raw = path.read_bytes()
        self.assert_video(convert_file(raw, "ffmpeg", "speedup"), 2.95)
        self.assert_video(convert_file(raw, "ffmpeg", "trim", 3.5), 1.5)
        with self.assertRaises(ConversionError):
            convert_file(raw, "ffmpeg", "trim", 8)

    def test_gif(self):
        frames = [Image.new("RGBA", (60, 36), c) for c in ("orange", "green", "blue", "pink")]
        buf = io.BytesIO()
        frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=1000, loop=0)
        self.assert_video(convert_file(buf.getvalue(), "ffmpeg", "trim", 1), 3)
