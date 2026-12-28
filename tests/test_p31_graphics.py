"""Small in-memory and local PNG cases for graphics, design and botanical tools."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.support import Sandbox
from packs import botany, design, visual


class GraphicsChecks(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.ctx = Sandbox(self.root)

    def test_tone_skips_zero_coverage_tiles_and_keeps_partial_alpha(self):
        from PIL import Image

        original = Image.new("RGBA", (5, 4), (70, 80, 90, 140))
        original.save(self.root / "input.png")
        mask = Image.new("L", original.size, 0)
        mask.putpixel((2, 3), 255)
        mask.save(self.root / "mask.png")
        with patch.object(visual, "_TILE", 10), patch.object(visual, "_lab", wraps=visual._lab) as lab:
            result = visual.run("visual.tone", dict(src="input.png", mask="mask.png", exposure=1), self.ctx)
        self.assertEqual(lab.call_count, 1)
        with Image.open(result["image"]) as rendered:
            self.assertEqual(rendered.crop((0, 0, 5, 2)).tobytes(), original.crop((0, 0, 5, 2)).tobytes())
            self.assertEqual(rendered.getpixel((0, 3)), original.getpixel((0, 3)))
            self.assertGreater(rendered.getpixel((2, 3))[0], 70)
            self.assertEqual(rendered.getchannel("A").getextrema(), (140, 140))

    def test_blank_mask_still_validates_transfer_reference(self):
        from PIL import Image

        Image.new("RGB", (8, 8), "white").save(self.root / "source.png")
        Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(self.root / "empty.png")
        with self.assertRaisesRegex(ValueError, "visible pixels"):
            visual.run("visual.color_transfer",
                       dict(src="source.png", reference="empty.png", mask="empty.png"), self.ctx)

    def test_contrast_suggestions_are_the_first_passing_quantized_mix(self):
        colors = ["#777777", "#FFFFFF", "#000000", "#008580", "#BC8C41", "#398C99"]
        for target in (3, 4.5, 7):
            data = design.run("design.contrast",
                              dict(colors=colors, backgrounds=colors, target=target), self.ctx)
            self.assertEqual(len(data["pairs"]), len(colors) ** 2)
            for row in data["pairs"]:
                with self.subTest(target=target, fg=row["color"], bg=row["background"]):
                    if row["passes"]:
                        self.assertIsNone(row["suggestion"])
                        continue
                    rgb = bytes.fromhex(row["color"][1:])
                    bg = design._luminance(bytes.fromhex(row["background"][1:]))
                    expected = None
                    for step in range(1, 256):
                        for endpoint in (0, 255):
                            mix = bytes(round((x * (255 - step) + endpoint * step) / 255) for x in rgb)
                            ratio = design._ratio(design._luminance(mix), bg)
                            if ratio >= target:
                                expected = {"color": "#" + mix.hex().upper(), "ratio": ratio}
                                break
                        if expected:
                            break
                    self.assertEqual(row["suggestion"], expected)

    def test_unattainable_contrast_has_bounded_search(self):
        with patch.object(design, "_luminance", wraps=design._luminance) as luminance:
            data = design.run("design.contrast",
                              dict(colors=["#777777"], backgrounds=["#777777"], target=7), self.ctx)
        self.assertIsNone(data["pairs"][0]["suggestion"])
        self.assertLessEqual(luminance.call_count, 18)

    def test_watercolour_uses_native_scale_grain_directly(self):
        import numpy as np
        from PIL import Image

        grain = botany._noise(np, Image, np.random.default_rng(17), 16, 16)
        expected = np.random.default_rng(17).standard_normal((16, 16), dtype=np.float32)
        np.testing.assert_array_equal(grain, expected)
        self.assertEqual(grain.dtype, np.float32)
        resized = []
        resize = Image.Image.resize

        def record(im, size, *args, **kwargs):
            if im.mode == "F":
                resized.append((im.size, size))
            return resize(im, size, *args, **kwargs)

        with patch.object(Image.Image, "resize", record):
            result = botany.run("flower.paint", {"size": 256, "petals": 5, "seed": 17}, self.ctx)
        self.assertTrue(resized)
        self.assertTrue(all(source != dest for source, dest in resized))
        with Image.open(result["image"]) as image:
            self.assertEqual((image.format, image.size, image.mode), ("PNG", (256, 256), "RGB"))
            self.assertTrue(all(low < high for low, high in image.getextrema()))
