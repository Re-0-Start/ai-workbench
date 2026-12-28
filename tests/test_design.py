"""Synthetic graphic fixtures only. All normal tests run offline."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tests.support import Sandbox
from aiwb.base import input_schema, validate
from aiwb.catalog import available, tools
from packs import design


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.ctx = Sandbox(Path(self.directory.name))

    def call(self, op, **params):
        op = "design." + op
        result = design.run(op, params, self.ctx)
        self.assertEqual(set(design.SPECS[op]["outputs"]), set(result))
        json.dumps(result, allow_nan=False)
        return result

    def mark(self, bg="#00000000"):
        from PIL import Image, ImageDraw
        logo = Image.new("RGBA", (120, 80), bg)
        brush = ImageDraw.Draw(logo)
        brush.rectangle((10, 10, 49, 69), "#17395E")
        brush.rectangle((20, 20, 39, 59), bg)
        brush.rectangle((60, 10, 109, 69), "#FC3300")
        logo.save(self.ctx.workspace / "logo.png")
        return logo

    def test_schemas_and_guards(self):
        for name, spec in design.SPECS.items():
            with self.subTest(op=name):
                validate(spec["example"], input_schema(spec))
                self.assertNotIn("network", spec)
        for name, params in [
            ("trace", dict(src="x", mode="command")),
            ("icon_set", dict(src="x", padding=0.6)),
            ("contrast", dict(colors=["#12345/"])),
            ("contrast", dict(colors=["#FFFFFF", "#ffffff"])),
            ("separate", dict(src="x", palette=["#FF0000"] * 2)),
            ("split_sheet", dict(src="x", columns=3)),
            ("split_sheet", dict(src="x", tolerance=2)),
            ("recolor", dict(src="x", changes=[])),
            ("unknown", {}),
        ]:
            with self.subTest(op=name), self.assertRaises(ValueError):
                self.call(name, **params)

    def test_contrast_threshold_and_suggestions(self):
        r = self.call("contrast", colors=["#000000", "#767676", "#777777", "#FFFFFF"],
                      backgrounds=["#ffffff"])
        pairs = r["pairs"]
        self.assertEqual(len(pairs), 4)
        self.assertEqual(r["passes"], 2)
        self.assertEqual(pairs[0]["ratio"], 21)
        self.assertTrue(pairs[0]["aaa"])
        self.assertIsNone(pairs[0]["suggestion"])
        self.assertTrue(pairs[1]["aa"])
        self.assertFalse(pairs[1]["aaa"])
        self.assertFalse(pairs[2]["aa"])
        self.assertTrue(pairs[2]["large_aa"])
        self.assertTrue(pairs[2]["non_text"])
        self.assertAlmostEqual(pairs[2]["ratio"], 4.47809, places=4)
        self.assertEqual(pairs[2]["suggestion"]["color"], "#767676")
        self.assertGreaterEqual(pairs[2]["suggestion"]["ratio"], 4.5)
        self.assertEqual(pairs[3]["ratio"], 1)
        self.assertEqual(ET.parse(r["vector"]).getroot().tag, "{http://www.w3.org/2000/svg}svg")
        with Path(r["csv"]).open(encoding="utf-8-sig", newline="") as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 4)

    def test_contrast_does_not_round_or_invent_a_solution(self):
        r = self.call("contrast", colors=["#777777"], backgrounds=["#777777"], target=7)
        self.assertIsNone(r["pairs"][0]["suggestion"])
        self.assertFalse(r["pairs"][0]["passes"])
        # Very close to 4.5, but the true value is below the requirement.
        r = self.call("contrast", colors=["#008580"], backgrounds=["#FFFFFF"])
        self.assertAlmostEqual(r["pairs"][0]["ratio"], 4.49995427, places=7)
        self.assertFalse(r["pairs"][0]["aa"])
        self.assertIn("4.499", Path(r["vector"]).read_text(encoding="utf-8"))

    def test_recolor_literal_paints_once(self):
        src = self.ctx.workspace / "paths.svg"
        src.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                       '<defs><linearGradient id="shade"><stop offset="0" stop-color="#AABBCC"/>'
                       '</linearGradient></defs><rect width="10" height="10" fill="url(#shade)" '
                       'style="stroke:#abc;stroke-width:2"/><path d="M0 0L4 4" fill="#112233"/></svg>',
                       encoding="utf-8")
        r = self.call("recolor", src=src.name, changes=[
            {"from": "#aabbcc", "to": "#112233"}, {"from": "#112233", "to": "#000000"}])
        self.assertEqual(r["changed"], 3)
        self.assertEqual(r["colors"], ["#112233", "#000000"])
        result = Path(r["vector"]).read_text(encoding="utf-8")
        self.assertIn("url(#shade)", result)
        self.assertIn('stop-color="#112233"', result)
        self.assertIn("stroke:#112233", result)
        self.assertIn("stroke-width:2", result)
        self.assertIn('fill="#000000"', result)
        self.assertIn("#abc", src.read_text(encoding="utf-8"))
        self.assertIn('<svg ', result)

    def test_recolor_rejects_external_active_or_unmatched(self):
        src = self.ctx.workspace / "unsafe.svg"
        for element in ['<script/>', '<image href="file:///local"/>', '<rect onclick="bad"/>',
                        '<path fill="url(https://example.com)"/>', '<path fill="#777777"/>']:
            src.write_text('<svg viewBox="0 0 10 10">' + element + '</svg>', encoding="utf-8")
            with self.subTest(element=element), self.assertRaises(ValueError):
                self.call("recolor", src=src.name, changes=[{"from": "#000000", "to": "#FFFFFF"}])
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    def test_icon_formats_dimensions_and_padding(self):
        from PIL import Image
        self.mark()
        r = self.call("icon_set", src="logo.png", sizes=[17, 64, 512], padding=0.1)
        self.assertTrue(r["upscaled"])
        self.assertEqual([x["size"] for x in r["png"]], [17, 64, 512])
        with Image.open(r["png"][1]["file"]) as im:
            self.assertEqual(im.size, (64, 64))
            self.assertEqual(im.getpixel((0, 0))[3], 0)
            self.assertEqual(im.getpixel((50, 32)), (252, 51, 0, 255))
        with Image.open(r["ico"]) as im:
            self.assertEqual(im.info["sizes"], {(d, d) for d in (16, 24, 32, 48, 64, 128, 256)})
            im.load()
        with Image.open(r["icns"]) as im:
            self.assertIn((512, 512, 2), im.info["sizes"])
            im.load()
            self.assertEqual(im.size, (1024, 1024))
        manifest = json.loads(Path(r["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual([i["sizes"] for i in manifest["icons"]], ["17x17", "64x64", "512x512"])
        self.assertTrue(all((self.ctx.output / x["src"]).is_file() for x in manifest["icons"]))

    @unittest.skipUnless(available("tool:inkscape"), "Inkscape unavailable")
    def test_svg_icon_via_inkscape(self):
        from PIL import Image
        self.ctx.tools["inkscape"] = tools()["inkscape"]
        (self.ctx.workspace / "icon.svg").write_text(
            '<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" fill="#102030"/></svg>',
            encoding="utf-8")
        r = self.call("icon_set", src="icon.svg", sizes=[64], padding=0, background="#F0F0F0")
        self.assertFalse(r["upscaled"])
        with Image.open(r["png"][0]["file"]) as im:
            self.assertEqual(im.getpixel((32, 32)), (16, 32, 48, 255))
            self.assertEqual(im.getpixel((0, 0)), (240, 240, 240, 255))

    def test_split_automatic_gutters_and_grid(self):
        from PIL import Image
        self.mark("#FFFFFF")
        r = self.call("split_sheet", src="logo.png", paper="#FFFFFF", gap=6, padding=2)
        self.assertEqual(r["count"], 2)
        self.assertEqual(r["assets"][0]["box"], [10, 10, 50, 70])
        self.assertEqual(r["assets"][1]["box"], [60, 10, 110, 70])
        with Image.open(r["first"]) as im:
            self.assertEqual(im.size, (44, 64))
            self.assertEqual(im.getpixel((22, 32))[3], 0)
            self.assertEqual(im.getpixel((3, 3))[3], 255)
        self.mark()
        r = self.call("split_sheet", src="logo.png", columns=2, rows=1, trim=False)
        self.assertEqual(r["assets"][1]["box"], [60, 0, 120, 80])
        manifest = json.loads(Path(r["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["assets"][0]["file"], Path(r["first"]).name)

    def test_rejects_invisible_and_animated_input(self):
        from PIL import Image
        empty = Image.new("RGBA", (16, 16))
        empty.save(self.ctx.workspace / "blank.png")
        empty.save(self.ctx.workspace / "animated.png", save_all=True,
                   append_images=[Image.new("RGBA", (16, 16), "red")], duration=100)
        for name in ("blank.png", "animated.png"):
            for op in ("split_sheet", "icon_set", "trace"):
                with self.subTest(name=name, op=op), self.assertRaises(ValueError):
                    self.call(op, src=name)

    def test_grid_overflow_gaps_and_empty_cells(self):
        from PIL import Image, ImageDraw
        sheet = Image.new("RGBA", (103, 73))
        draw = ImageDraw.Draw(sheet)
        draw.rectangle((2, 5, 7, 15), fill="#223344")
        draw.rectangle((11, 5, 19, 15), fill="#223344")
        draw.rectangle((83, 50, 97, 70), fill="#223344")
        sheet.save(self.ctx.workspace / "rows.png")
        merged = self.call("split_sheet", src="rows.png", gap=4)
        self.assertEqual(merged["count"], 2)
        self.assertEqual(merged["assets"][0]["box"], [2, 5, 20, 16])
        divided = self.call("split_sheet", src="rows.png", gap=3)
        self.assertEqual(divided["count"], 3)
        grid = self.call("split_sheet", src="rows.png", rows=2, columns=2, trim=False)
        self.assertEqual(grid["count"], 2)
        self.assertEqual(grid["assets"][1]["box"], [51, 36, 103, 73])
        with self.assertRaises(ValueError):
            self.call("split_sheet", src="rows.png", rows=9, columns=9)

    @unittest.skipUnless(available("py:resources.design.vtracer"), "Windows x64 wheel required")
    def test_vtracer_color_paths_and_native_checksum(self):
        self.mark()
        root = self.ctx.root / "resources" / "design"
        info = json.loads((root / "SOURCES.json").read_text(encoding="utf-8"))
        for asset in (info["native"], info["sbom"], info["license_notice"], *info["notices"]):
            self.assertEqual(hashlib.sha256((root / asset["filename"]).read_bytes()).hexdigest(),
                             asset["sha256"])
        r = self.call("trace", src="logo.png", mode="pixel", palette=["#17395E", "#FC3300"])
        self.assertEqual(set(r["colors"]), {"#17395E", "#FC3300"})
        self.assertEqual(r["path_count"], 2)
        svg = ET.parse(r["vector"]).getroot()
        self.assertEqual(svg.attrib["viewBox"], "0 0 120 80")
        self.assertEqual(svg.attrib["width"], "120")
        self.assertEqual(len(svg.findall(".//{*}path")), 2)
        self.assertFalse(svg.findall(".//{*}image"))
        self.assertTrue(all(el.get("id") for el in svg.findall(".//{*}path")))
        self.assertEqual(r["work_size"], [120, 80])
        self.assertIn("VTracer", r["engine"])

    @unittest.skipUnless(available("py:resources.design.vtracer"), "Windows x64 wheel required")
    def test_stencil_discards_rgb_in_transparent_pixels(self):
        self.mark()
        r = self.call("trace", src="logo.png", kind="stencil", threshold=85,
                      ink="#43776A", mode="pixel")
        paths = ET.parse(r["vector"]).getroot().findall(".//{*}path")
        self.assertEqual(len(paths), 1)
        self.assertEqual(paths[0].get("fill"), "#43776A")
        self.assertIn("M10,10", paths[0].get("d"))
        r = self.call("trace", src="logo.png", max_edge=64, mode="polygon")
        self.assertEqual(r["work_size"], [64, 43])
        self.assertEqual(ET.parse(r["vector"]).getroot().attrib["width"], "120")

    @unittest.skipUnless(available("py:resources.design.vtracer"), "Windows x64 wheel required")
    def test_color_separation_exact_masks_and_plate_registration(self):
        from PIL import Image
        self.mark("#FFFFFF")
        r = self.call("separate", src="logo.png", paper="#FFFFFF",
                      palette=["#17395E", "#FC3300", "#00BB00"])
        self.assertEqual(r["unused"], ["#00BB00"])
        self.assertEqual([x["pixels"] for x in r["plates"]], [1600, 3000])
        svg = ET.parse(r["vector"]).getroot()
        self.assertEqual(len(svg.findall("{*}g")), 2)
        for item in r["plates"]:
            plate = ET.parse(item["file"]).getroot()
            self.assertEqual(plate.get("viewBox"), svg.get("viewBox"))
            self.assertEqual({e.get("fill") for e in plate.findall(".//{*}path")}, {"#000000"})
        with Image.open(r["proof"]) as im:
            self.assertEqual(im.getpixel((30, 30))[3], 0)
            self.assertEqual(im.getpixel((15, 50)), (23, 57, 94, 255))
            self.assertEqual(im.getpixel((100, 40)), (252, 51, 0, 255))

    @unittest.skipUnless(available("py:resources.design.vtracer") and available("tool:inkscape"),
                         "VTracer and Inkscape required")
    def test_spot_plates_round_trip_through_inkscape(self):
        from PIL import Image, ImageChops
        from packs import desktop
        self.ctx.tools["inkscape"] = tools()["inkscape"]
        self.mark("#FFFFFF")
        r = self.call("separate", src="logo.png", paper="#FFFFFF",
                      palette=["#17395E", "#FC3300"])
        out = desktop.run("inkscape.export", {"src": r["vector"], "format": "png"}, self.ctx)
        with Image.open(out["file"]) as rendered, Image.open(r["proof"]) as expected:
            # Inkscape stores white RGB below alpha zero. Compare premultiplied pixels.
            difference = ImageChops.difference(rendered.convert("RGBa"), expected.convert("RGBa"))
            self.assertIsNone(difference.getbbox(alpha_only=False))

    @unittest.skipUnless(available("py:resources.design.vtracer"), "Windows x64 wheel required")
    def test_worker_rejects_wrong_checksum_before_import(self):
        import shutil
        original = self.ctx.root / "resources" / "design"
        self.ctx.root = self.ctx.workspace
        fake = self.ctx.root / "resources" / "design"
        fake.mkdir(parents=True)
        shutil.copyfile(original / "trace_worker.py", fake / "trace_worker.py")
        (fake / "vtracer.pyd").write_bytes(bytes(2292224))
        self.mark()
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            self.call("trace", src="logo.png")

    def test_native_worker_errors_are_explicit(self):
        self.mark()
        with patch("subprocess.run") as worker:
            worker.return_value.returncode = 1
            worker.return_value.stderr = b"internal details"
            with self.assertRaisesRegex(RuntimeError, "VTracer"):
                self.call("trace", src="logo.png")
            self.assertLessEqual(worker.call_args.kwargs["timeout"], 60)
            self.assertNotIn("internal details", str(worker.call_args.args))
