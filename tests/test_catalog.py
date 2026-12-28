import unittest
from pathlib import Path
from tests.support import ROOT
from aiwb import catalog
from aiwb.base import read_json, validate, input_schema
from aiwb.engine import effective


class Catalog(unittest.TestCase):
    def test_short_product_aliases_and_natural_tasks(self):
        cases = [
            ("剪映", "speech.transcribe", 8),
            ("AE", "vfx.bloom", 6),
            ("PR", "video.trim", 8),
            ("PS 修图", "visual.retouch", 5),
            ("帮我把照片变成矢量图", "design.trace", 1),
            ("视频配乐", "video.soundtrack", 3),
            ("生成二维码", "qr.segno", 4),
            ("自动语音转字幕", "speech.transcribe", 2),
            ("做个小游戏", "game.export_web", 4),
        ]
        for query, expected, k in cases:
            with self.subTest(query=query):
                result = catalog.find(query, k)
                self.assertIn(expected, [r["id"] for r in result])

    def test_product_mapping_must_cover_all_current_candidates(self):
        data = read_json(ROOT / "catalog/products.json")
        records, fail = catalog.registry()
        self.assertFalse(fail)
        mapped = {op for product in data["products"] for task in product["features"] for op in task["ops"]}
        self.assertEqual(set(records), mapped)
        for op, (spec, mod) in records.items():
            with self.subTest(op=op):
                validate(effective(spec, spec["example"]), input_schema(spec))
                self.assertTrue(spec["summary"].strip())
                self.assertTrue(callable(mod.run))
                self.assertGreater(len(spec["outputs"]), 0)

    def test_product_native_and_alternative_are_distinct(self):
        self.assertTrue(hasattr(catalog, "products"))
        rows = catalog.products("剪映")["matches"]
        self.assertEqual(len(rows), 1)
        self.assertIn("speech.transcribe", rows[0]["ops"])
        self.assertIn("research_only", {r["mode"] for r in rows[0]["features"]})
        self.assertNotIn("native_cli", {r["mode"] for r in rows[0]["features"]})
        self.assertEqual(catalog.products("no such product qwerty")["matches"], [])
