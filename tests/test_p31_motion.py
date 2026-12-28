"""Offline checks for cel reuse, inactive LUT regions and PCM frame boundaries."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.support import Sandbox
from packs import animation, music, vfx, visual
from PIL import Image


class MotionChecks(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ctx = Sandbox(self.root)

    def test_exposure_reuses_size_probe_only_within_the_call(self):
        src = self.root / "cel.png"
        params = {"fps": 10, "layers": [{"cels": [{"src": src.name, "hold": 2}]}]}
        with patch.object(animation, "_still", wraps=animation._still) as decode:
            for index, color in enumerate(((10, 50, 80, 255), (70, 30, 20, 255)), 1):
                Image.new("RGBA", (16, 10), color).save(src)
                result = animation.run("animation.exposure", params, self.ctx)
                self.assertEqual(decode.call_count, index)
                self.assertEqual((result["width"], result["height"], result["duration_ms"]), (16, 10, 200))
                with Image.open(result["animation"]) as reel:
                    self.assertEqual(reel.n_frames, 2)
                    for frame in range(2):
                        reel.seek(frame)
                        self.assertEqual(reel.convert("RGBA").getpixel((4, 6)), color)
        self.assertNotIn("width", params)

    def test_inactive_lut_regions_skip_lookup_and_keep_alpha(self):
        color = (40, 90, 120, 123)
        Image.new("RGBA", (4, 2), color).save(self.root / "source.png")
        mask = Image.new("L", (4, 2), 0)
        mask.paste(255, (0, 1, 4, 2))
        mask.save(self.root / "mask.png")
        lut = self.root / "red.cube"
        lut.write_text("LUT_3D_SIZE 2\n" + "1 0 0\n" * 8, encoding="ascii")
        params = {"src": "source.png", "lut": lut.name}
        with patch.object(visual, "_TILE", 4), patch.object(vfx, "_lookup", wraps=vfx._lookup) as lookup:
            plain = vfx.run("vfx.lut_apply", dict(params, mix=0), self.ctx)
            lookup.assert_not_called()
            with Image.open(plain["image"]) as image:
                self.assertEqual(image.tobytes(), bytes(color) * 8)
            graded = vfx.run("vfx.lut_apply", dict(params, mask="mask.png"), self.ctx)
            self.assertEqual(lookup.call_count, 1)
            with Image.open(graded["image"]) as image:
                self.assertEqual(image.tobytes(), bytes(color) * 4 + bytes((255, 0, 0, 123)) * 4)
        Image.new("L", (3, 2), 0).save(self.root / "mask.png")
        with self.assertRaises(ValueError):
            vfx.run("vfx.lut_apply", dict(params, mix=0, mask="mask.png"), self.ctx)
        lut.write_text("LUT_3D_SIZE 2\n", encoding="ascii")
        with self.assertRaises(ValueError):
            vfx.run("vfx.lut_apply", dict(params, mix=0), self.ctx)

    def wav(self, width, channels, trailing):
        size = width * channels
        pcm = bytes(801 * size + trailing)
        fmt = struct.pack("<HHIIHH", 1, channels, 8000, 8000 * size, size, width * 8)
        data = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt
        data += b"data" + struct.pack("<I", len(pcm)) + pcm + bytes(len(pcm) % 2)
        path = self.root / "silence.wav"
        path.write_bytes(b"RIFF" + struct.pack("<I", len(data)) + data)
        return {"src": path.name}

    def test_partial_pcm_frame_is_rejected_before_reporting(self):
        for width, channels, trailing in ((2, 1, 1), (3, 2, 3), (4, 2, 7)):
            with self.subTest(width=width, channels=channels):
                with self.assertRaisesRegex(ValueError, "不完整的采样帧"):
                    music.run("music.analyze", self.wav(width, channels, trailing), self.ctx)
                self.assertEqual(list(self.ctx.output.iterdir()), [])

    def test_odd_pcm_chunk_with_riff_padding_is_valid(self):
        result = music.run("music.analyze", self.wav(3, 1, 0), self.ctx)
        self.assertEqual(result["duration_s"], 801 / 8000)
        self.assertEqual(result["beat_count"], 0)
        report = json.loads(Path(result["report"]).read_text(encoding="utf8"))
        self.assertEqual(report["sample_rate"], 8000)
