"""Only synthetic, per-test local files. No external or sample user media."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.support import Sandbox
from packs import visual
from PIL import Image, ImageCms, ImageDraw


class VisualTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="visual-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ctx = Sandbox(self.root)
        self.frame = Image.new("RGBA", (80, 40), "#ff0000")
        ImageDraw.Draw(self.frame).rectangle((40, 0, 79, 39), fill="#0000ff")
        self.frame.save(self.root / "input.png")
        Image.new("RGBA", (80, 40), "#0012ff").save(self.root / "reference.png")
        Image.new("RGBA", (20, 20), "#00ff0080").save(self.root / "layer.png")

    def call(self, name, **params):
        op = "visual." + name
        result = visual.run(op, params, self.ctx)
        self.assertTrue(set(visual.SPECS[op]["outputs"]) <= set(result))
        json.dumps(result, allow_nan=False)
        for key in ("image", "preview", "difference", "matte", "swatches"):
            if key in result:
                path = Path(result[key])
                self.assertEqual(self.ctx.output, path.parent)
                with Image.open(path) as im:
                    im.verify()
        return result

    @staticmethod
    def load(result, key="image"):
        with Image.open(result[key]) as im:
            return im.convert("RGBA")

    def test_catalog_examples(self):
        self.assertGreaterEqual(len(visual.SPECS), 12)
        for op, spec in visual.SPECS.items():
            if "tool:magick" in spec["requires"]:
                continue
            with self.subTest(op=op):
                self.assertFalse(set(spec["required"]) - set(spec["example"]))
                self.assertFalse(set(spec["example"]) - set(spec["inputs"]))
                self.call(op.split(".", 1)[1], **spec["example"])

    def test_fit_fill_crop_and_pad(self):
        args = dict(src="input.png", width=30, height=30)
        self.assertEqual(self.load(self.call("resize", **args)).size, (30, 15))
        right = self.call("resize", **args, mode="fill", anchor_x=1)
        self.assertEqual(self.load(right).getextrema()[0], (0, 0))
        crop = dict(x=0, y=4, width=20, height=10)
        result = self.call("resize", **args, crop=crop, mode="pad", background="#12233480")
        self.assertEqual(self.load(result).getpixel((1, 1)), (18, 35, 52, 128))
        self.assertEqual(self.load(result).getpixel((12, 15)), (255, 0, 0, 255))
        with self.assertRaises(ValueError):
            self.call("resize", **args, crop=dict(crop, x=72))

    def test_linear_light_and_hidden_color_do_not_bleed(self):
        im = Image.new("RGBA", (2, 1), "#000000")
        im.putpixel((1, 0), (255, 255, 255, 255))
        im.save(self.root / "pair.png")
        args = dict(src="pair.png", width=1, height=1)
        out = self.load(self.call("resize", **args))
        self.assertAlmostEqual(out.getpixel((0, 0))[0], 188, delta=1)
        im.putdata([(255, 0, 0, 0), (0, 0, 255, 255)])
        im.save(self.root / "pair.png")
        self.assertEqual(self.load(self.call("resize", **args)).getpixel((0, 0)), (0, 0, 255, 128))

    def test_auto_orientation_and_no_metadata(self):
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = "private"
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        self.frame.convert("RGB").save(self.root / "camera.jpg", exif=exif, icc_profile=profile)
        result = self.call("resize", src="camera.jpg", width=80, height=80)
        with Image.open(result["image"]) as im:
            self.assertEqual(im.size, (40, 80))
            self.assertFalse(im.getexif())
            self.assertNotIn("icc_profile", im.info)

    def test_magick_requires_configured_tool(self):
        with self.assertRaises(RuntimeError):
            self.call("resize_magick", src="input.png", width=12, height=10)

    @unittest.skipUnless(shutil.which("magick"), "ImageMagick 7 unavailable")
    def test_real_magick_and_pillow_equivalence(self):
        self.ctx.tools["magick"] = shutil.which("magick")
        self.frame.save(self.root / "@a [0] %d.png")
        for mode in ("fit", "fill", "pad"):
            with self.subTest(mode=mode):
                args = dict(src="@a [0] %d.png", width=31, height=31, mode=mode)
                pil = self.call("resize", **args)
                magick = self.call("resize_magick", **args)
                self.assertNotEqual(pil["image"], magick["image"])
                report = self.call("compare", src=pil["image"], reference=magick["image"])
                self.assertLess(report["metrics"]["mae"], 1.5)

    def test_extend_preserves_center_and_reflects(self):
        im = Image.new("RGBA", (2, 1), "red")
        im.putpixel((1, 0), (0, 0, 255, 100))
        im.save(self.root / "pair.png")
        args = dict(src="pair.png", left=3, top=2, right=1, bottom=0)
        mirrored = self.load(self.call("extend", **args, fill="mirror"))
        self.assertEqual(mirrored.size, (6, 3))
        self.assertEqual(mirrored.crop((3, 2, 5, 3)).tobytes(), im.tobytes())
        self.assertEqual(mirrored.getpixel((2, 2)), (0, 0, 255, 100))
        self.assertEqual(self.load(self.call("extend", **args)).getpixel((0, 0))[3], 0)

    def test_palette_weights_alpha_and_determinism(self):
        im = Image.new("RGBA", (3, 1))
        im.putdata([(255, 0, 0, 255), (0, 0, 255, 128), (0, 255, 0, 0)])
        im.save(self.root / "minimal.png")
        colors = self.call("palette", src="minimal.png", count=4)["colors"]
        self.assertEqual([c["hex"] for c in colors], ["#FF0000", "#0000FF"])
        self.assertAlmostEqual(colors[0]["weight"], 255 / 383, places=5)
        self.assertEqual(colors, self.call("palette", src="minimal.png", count=4)["colors"])
        Image.new("RGBA", (2, 2)).save(self.root / "empty.png")
        with self.assertRaises(ValueError):
            self.call("palette", src="empty.png")

    def test_quantize_respects_palette_alpha_and_indexed_png(self):
        result = self.call("quantize", src="input.png", count=2)
        with Image.open(result["image"]) as im:
            self.assertEqual(im.mode, "P")
            self.assertEqual(im.convert("RGBA").tobytes(), self.frame.tobytes())
        args = dict(src="layer.png", palette=["#000000", "#ffffff"])
        out = self.load(self.call("quantize", **args))
        self.assertEqual(out.getpixel((0, 0)), (255, 255, 255, 128))

    def test_fine_shades_and_exact_palette_entries(self):
        im = Image.new("RGBA", (3, 1))
        im.putdata([(1, 1, 1, 255), (7, 7, 7, 200), (7, 7, 7, 100)])
        im.save(self.root / "dark.png")
        colors = self.call("palette", src="dark.png", count=2)["colors"]
        self.assertEqual([c["hex"] for c in colors], ["#070707", "#010101"])
        for option in [dict(count=2), dict(palette=["#010101", "#070707"])]:
            result = self.call("quantize", src="dark.png", **option)
            self.assertEqual(self.load(result).tobytes(), im.tobytes())

    def test_full_scale_review_of_one_level_difference(self):
        im = self.frame.copy()
        im.putpixel((0, 0), (254, 0, 0, 255))
        im.save(self.root / "slightly.png")
        self.assertEqual(visual.SPECS["visual.compare"]["inputs"]["gain"]["maximum"], 255)
        result = self.call("compare", src="input.png", reference="slightly.png", gain=255)
        self.assertEqual(self.load(result, "difference").getpixel((0, 0))[0], 255)
        self.assertEqual(result["metrics"]["max_error"], 1)

    def test_masked_tone_and_transfer(self):
        im = Image.new("RGBA", (80, 40), (100, 100, 100, 100))
        im.save(self.root / "grey.png")
        mask = Image.new("L", im.size)
        ImageDraw.Draw(mask).rectangle((40, 0, 79, 39), fill=255)
        mask.save(self.root / "mask.png")
        args = dict(src="grey.png", mask="mask.png", exposure=1)
        out = self.load(self.call("tone", **args))
        self.assertEqual(out.getpixel((0, 0)), (100, 100, 100, 100))
        self.assertAlmostEqual(out.getpixel((60, 0))[0], 138, delta=2)
        self.assertEqual(out.getchannel("A").getextrema(), (100, 100))
        transfer = self.call("color_transfer", src="grey.png", reference="reference.png",
                             strength=1, lightness=1)
        self.assertEqual(self.load(transfer).getpixel((0, 0)), (0, 18, 255, 100))
        with self.assertRaises(ValueError):
            self.call("tone", src="input.png", mask="layer.png")

    def test_clone_and_heal(self):
        stroke = dict(from_x=12, from_y=10, to_x=64, to_y=12, radius=6)
        out = self.load(self.call("retouch", src="input.png", strokes=[stroke], mode="clone"))
        self.assertEqual(out.getpixel((64, 12)), (255, 0, 0, 255))
        self.assertEqual(out.getpixel((74, 12)), (0, 0, 255, 255))
        self.frame.putpixel((64, 12), (0, 0, 0, 255))
        self.frame.save(self.root / "spot.png")
        out = self.load(self.call("retouch", src="spot.png", strokes=[stroke], mode="heal"))
        self.assertEqual(out.getpixel((64, 12)), (0, 0, 255, 255))
        with self.assertRaises(ValueError):
            self.call("retouch", src="input.png", strokes=[dict(stroke, to_x=100)])

    def test_key_returns_soft_matte_multiplying_alpha(self):
        im = Image.new("RGBA", (3, 1))
        im.putdata([(0, 255, 0, 255), (0, 205, 0, 128), (255, 0, 0, 125)])
        im.save(self.root / "edge.png")
        result = self.call("key", src="edge.png", color="#00ff00", tolerance=0, softness=100)
        out = self.load(result)
        self.assertEqual(list(out.getchannel("A").tobytes()), [0, 64, 125])
        with Image.open(result["matte"]) as matte:
            self.assertEqual(matte.mode, "L")
            self.assertEqual(matte.tobytes(), out.getchannel("A").tobytes())

    def test_composite_clips_offsets_and_applies_mask(self):
        Image.new("L", (20, 20), 128).save(self.root / "half.png")
        layer = dict(src="layer.png", x=-5, y=10, mask="half.png")
        result = self.call("composite", src="input.png", layers=[layer])
        out = self.load(result)
        self.assertEqual(out.getpixel((0, 15)), (191, 64, 0, 255))
        self.assertEqual(out.getpixel((15, 15)), (255, 0, 0, 255))
        Image.new("RGBA", (80, 40), "#0000ff00").save(self.root / "blank.png")
        for mode in ("multiply", "screen", "overlay"):
            layer = dict(src="layer.png", blend=mode)
            out = self.load(self.call("composite", src="blank.png", layers=[layer]))
            self.assertEqual(out.getpixel((0, 0)), (0, 255, 0, 128))

    def test_contact_sheet_placement(self):
        args = dict(sources=["input.png", "reference.png", "layer.png"], columns=2,
                    cell_width=80, cell_height=60, gap=5, labels=False)
        result = self.call("contact_sheet", **args)
        self.assertEqual(self.load(result).size, (175, 135))
        self.assertEqual(len(result["placements"]), 3)
        self.assertEqual(self.load(result).getpixel((130, 35)), (0, 18, 255, 255))

    def test_compare_visible_error_and_perfect_match(self):
        first = Image.new("RGBA", (9, 5), "#ff000000")
        second = Image.new("RGBA", (9, 5), "#00ff0000")
        first.save(self.root / "a.png")
        second.save(self.root / "b.png")
        args = dict(src="a.png", reference="b.png")
        metrics = self.call("compare", **args)["metrics"]
        self.assertEqual(metrics["rmse"], 0)
        self.assertIsNone(metrics["psnr_db"])
        second.putpixel((2, 1), (0, 0, 0, 255))
        second.save(self.root / "b.png")
        metrics = self.call("compare", **args)["metrics"]
        self.assertAlmostEqual(metrics["rmse"], 255 / (90 ** 0.5), places=4)
        self.assertEqual(metrics["changed_pixels"], 1)
        self.assertEqual(metrics["peak_xy"], [2, 1])
        with self.assertRaises(ValueError):
            self.call("compare", src="input.png", reference="layer.png")

    def test_limits_multiframe_invalid_and_external_files(self):
        (self.root / "bad.png").write_bytes(b"invalid")
        self.frame.save(self.root / "animation.png", save_all=True,
                        append_images=[Image.new("RGBA", self.frame.size, "green")])
        for name in ("bad.png", "animation.png", "../other.png"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.call("palette", src=name)
        with self.assertRaises(ValueError):
            self.call("extend", src="input.png", right=8000, bottom=8000)
        with self.assertRaises(ValueError):
            self.call("contact_sheet", sources=["input.png"] * 48, columns=8,
                      cell_width=2048, cell_height=2048)
        with patch.object(visual, "_MAX_PIXELS", 1), self.assertRaises(ValueError):
            self.call("palette", src="input.png")
        with self.assertRaises(ValueError):
            visual.run("visual.unregistered", {}, self.ctx)

    def test_webp_preflight_and_png_depth_before_decode(self):
        for lossless in (False, True):
            name = f"small-{lossless}.webp"
            self.frame.convert("RGB").save(self.root / name, lossless=lossless)
            self.assertEqual(self.load(self.call("resize", src=name, width=80, height=40)).size,
                             self.frame.size)
            with patch.object(visual, "_MAX_PIXELS", 10), patch.object(Image, "open") as decoder:
                with self.assertRaises(ValueError):
                    self.call("palette", src=name)
                decoder.assert_not_called()
        Image.new("I;16", (4, 4), 42000).save(self.root / "depth.png")
        with patch.object(Image, "open") as decoder:
            with self.assertRaises(ValueError):
                self.call("palette", src="depth.png")
            decoder.assert_not_called()

    def test_budget_and_outside_rejection(self):
        with patch.object(visual, "_MAX_TOTAL", 5000), self.assertRaises(ValueError):
            self.call("contact_sheet", sources=["input.png", "input.png"])
        with self.assertRaises(ValueError):
            self.call("composite", src="input.png", layers=[dict(src="layer.png", x=-20)])
        with self.assertRaises(ValueError):
            self.call("extend", src="input.png")

    def test_mixed_alpha_random_tiles_and_roundtrip(self):
        import numpy as np
        rng = np.random.default_rng(1234)
        pixels = rng.integers(0, 256, size=(51, 79, 4), dtype=np.uint8)
        Image.fromarray(pixels).save(self.root / "noise.png")
        with patch.object(visual, "_TILE", 400):
            # Neutral processing must not alter 8-bit values, including hidden RGB.
            tone = self.call("tone", src="noise.png")
            self.assertEqual(self.load(tone).tobytes(), pixels.tobytes())
            quant = self.call("quantize", src="noise.png", count=9)
            output = np.asarray(self.load(quant))
            self.assertTrue(np.array_equal(pixels[..., 3], output[..., 3]))
            self.assertLessEqual(len(set(map(tuple, output[..., :3].reshape(-1, 3)))), 9)
            quality = self.call("compare", src="noise.png", reference=quant["image"])
            self.assertEqual(quality["metrics"]["alpha_rmse"], 0)
            self.assertGreater(quality["metrics"]["psnr_db"], 15)
            palette = self.call("palette", src="noise.png", count=7)["colors"]
            self.assertAlmostEqual(sum(item["weight"] for item in palette), 1.0, places=6)
        self.assertEqual(palette, self.call("palette", src="noise.png", count=7)["colors"])

    @unittest.skipUnless(shutil.which("magick"), "ImageMagick 7 unavailable")
    def test_magick_actual_linear_light_and_alpha(self):
        self.ctx.tools["magick"] = shutil.which("magick")
        pair = Image.new("RGBA", (2, 1))
        args = dict(src="pair.png", width=1, height=1)
        pair.putdata([(0, 0, 0, 255), (255, 255, 255, 255)])
        pair.save(self.root / "pair.png")
        self.assertAlmostEqual(self.load(self.call("resize_magick", **args)).getpixel((0, 0))[0],
                               188, delta=1)
        pair.putdata([(0, 0, 255, 255), (255, 0, 0, 0)])
        pair.save(self.root / "pair.png")
        actual = self.load(self.call("resize_magick", **args)).getpixel((0, 0))
        self.assertEqual(actual[:3], (0, 0, 255))
        self.assertAlmostEqual(actual[3], 128, delta=1)


if __name__ == "__main__":
    unittest.main()
