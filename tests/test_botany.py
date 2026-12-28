"""Offline checks for the three independent botanical render paths."""

import importlib.util
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from tests.support import Sandbox
from packs import botany

INKSCAPE = shutil.which("inkscape")
PILLOW = importlib.util.find_spec("PIL")
NUMPY = importlib.util.find_spec("numpy")
SVG = "{http://www.w3.org/2000/svg}"


class BotanyTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="botanical 样张 ")
        self.addCleanup(folder.cleanup)
        self.ctx = Sandbox(Path(folder.name), {"inkscape": INKSCAPE or "inkscape"})

    def test_portraits_share_a_bounded_contract(self):
        inputs = botany.SPECS["flower.paint"]["inputs"]
        self.assertEqual(inputs, botany.SPECS["flower.vector"]["inputs"])
        self.assertEqual({name: tuple(spec[k] for k in ("type", "default", "minimum", "maximum"))
                          for name, spec in inputs.items()}, {
            "size": ("integer", 768, 256, 1600),
            "petals": ("integer", 8, 5, 16),
            "seed": ("integer", 42, 0, 100000),
        })
        for name, spec in inputs.items():
            for invalid in (True, "7", spec["minimum"] - 1, spec["maximum"] + 1):
                with self.subTest(name=name, invalid=invalid), self.assertRaises(ValueError):
                    botany.run("flower.vector", {name: invalid}, self.ctx)
        with self.assertRaises(ValueError):
            botany.run("flower.unknown", {}, self.ctx)

    def test_editable_flower_is_seeded_and_self_contained(self):
        for petals in (5, 8, 16):
            raw = botany._portrait_svg(1600, petals, 42)
            self.assertEqual(raw, botany._portrait_svg(1600, petals, 42))
            self.assertNotEqual(raw, botany._portrait_svg(1600, petals, 43))
            svg = ElementTree.fromstring(raw)
            self.assertEqual(svg.get("width"), "1600")
            groups = list(svg.iter(SVG + "g"))
            self.assertEqual(sum(group.get("id", "").startswith("petal-") for group in groups), petals)
            self.assertGreaterEqual(sum(group.get("{http://www.inkscape.org/namespaces/inkscape}groupmode")
                                        == "layer" for group in groups), 4)
            self.assertFalse(list(svg.iter(SVG + "image")))
            self.assertFalse(list(svg.iter(SVG + "script")))
            self.assertNotIn("<!DOCTYPE", raw)

    def test_failed_export_never_reports_success(self):
        with patch("packs.botany.subprocess.run") as runner:
            runner.return_value.returncode = 0
            with self.assertRaises(RuntimeError):
                botany.run("flower.vector", {"size": 256}, self.ctx)
            args, kwargs = runner.call_args
            self.assertIsInstance(args[0], list)
            self.assertFalse(kwargs.get("shell", False))
            self.assertGreater(kwargs["timeout"], 0)
            self.assertIn("--export-area-page", args[0])

    @unittest.skipUnless(PILLOW and NUMPY, "Requires Pillow and NumPy")
    def test_watercolour_has_real_pigment_and_reproducible_seeds(self):
        from PIL import Image
        def render(seed):
            result = botany.run("flower.paint", {"size": 256, "petals": 5, "seed": seed}, self.ctx)
            self.assertEqual(set(result), {"image"})
            with Image.open(result["image"]) as im:
                self.assertEqual((im.format, im.size), ("PNG", (256, 256)))
                small = im.convert("RGB").resize((128, 128))
                pixels = small.load()
                samples = [pixels[x,y] for x in range(128) for y in range(128)]
                self.assertGreater(sum(r > g + 40 and r > b + 15 for r, g, b in samples), 700)
                self.assertGreater(sum(g > b + 18 and r < g + 20 for r, g, b in samples), 100)
                return im.tobytes()
        self.assertEqual(render(0), render(0))
        self.assertNotEqual(render(100000), render(0))

    def test_tile_has_repeated_instances(self):
        raw = botany._tile_svg(512, 42, "midnight")
        self.assertEqual(raw, botany._tile_svg(512, 42, "midnight"))
        svg = ElementTree.fromstring(raw)
        references = [el.get("{http://www.w3.org/1999/xlink}href") for el in svg.iter(SVG + "use")]
        self.assertGreater(len(references), len(set(references)))
        ids = {element.get("id") for element in svg.iter()}
        self.assertTrue(all(value.startswith("#") and value[1:] in ids for value in references))
        # One blossom spans all four corners. Each copy must be a translation
        # of exactly one tile, with matching angle, scale and shape.
        corners = [el.get("transform") for el in svg.iter(SVG + "use")
                   if el.get("{http://www.w3.org/1999/xlink}href") == "#motif3"]
        self.assertEqual(len(corners), 4)
        self.assertEqual(len({v.split(")", 1)[1] for v in corners}), 1)
        points = [tuple(map(int, re.search(r"translate\((-?\d+) (-?\d+)\)", v).groups()))
                  for v in corners]
        x, y = min(points)
        self.assertEqual(set(points), {(x+i,y+j) for i in (0,1000) for j in (0,1000)})

    @unittest.skipUnless(INKSCAPE and PILLOW, "Place Inkscape on PATH for live PNG export checks")
    def test_live_inkscape(self):
        from PIL import Image
        for op in ("flower.vector", "pattern.botanical"):
            with self.subTest(op=op):
                result = botany.run(op, {"size": 333}, self.ctx)
                self.assertEqual(set(result), {"image", "vector"})
                self.assertEqual(ElementTree.parse(result["vector"]).getroot().tag, SVG + "svg")
                with Image.open(result["image"]) as im:
                    self.assertEqual(im.size, (333, 333))
                    self.assertGreater(max(high - low for low, high in im.convert("RGB").getextrema()), 100)


if __name__ == "__main__":
    unittest.main()
