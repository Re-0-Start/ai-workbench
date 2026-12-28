"""Offline pack-entry regressions. No OCR or SVG renderer process is started."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.support import Sandbox
from packs import diagram, ocr, office


class OfficePackRegression(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = Sandbox(tmp.name)

    def test_profile_preserves_scalar_keys_without_building_rows_per_cell(self):
        values = [False, 0, 0.0, 1, True, "001", "1", None, "A", "a"]
        records = [{"v": v, "label": "x"} for v in values]
        src = self.ctx.workspace / "columns.json"
        src.write_text(json.dumps(records), encoding="utf-8")
        with patch.object(office, "_key", wraps=office._key) as row_key:
            result = office.run("table.profile", {"src": src.name}, self.ctx)
        self.assertEqual(row_key.call_count, len(records))
        data = json.loads(Path(result["data"]).read_text(encoding="utf-8"))
        self.assertEqual((data["rows"], data["duplicates"]), (10, 1))
        self.assertEqual(data["columns"]["v"], {
            "count": 9, "missing": 1, "distinct": 8, "missing_ratio": 0.1, "numeric_count": 5})
        self.assertEqual(data["columns"]["label"]["distinct"], 1)
        self.assertEqual(office._key({"v": "A"}, ["v"], True), ("a",))

    @staticmethod
    def _image(color):
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", (320, 120), color).save(buf, "PNG")
        return buf.getvalue()

    def _flowchart(self, payload):
        self.ctx.tools["inkscape"] = self.ctx.workspace / "fixture.exe"

        def render(cmd, **kwargs):
            filename = next(arg.split("=", 1)[1] for arg in cmd if arg.startswith("--export-filename="))
            if payload is not None:
                Path(filename).write_bytes(payload)
            return SimpleNamespace(returncode=0)

        params = {"nodes": [{"id": "a", "label": "A"}], "png": True, "long_edge": 320}
        with patch.object(diagram.subprocess, "run", side_effect=render) as invoke:
            try:
                return diagram.run("diagram.flowchart", params, self.ctx)
            finally:
                invoke.assert_called_once()
                self.assertFalse(Path(invoke.call_args.kwargs["cwd"]).exists())

    def test_flowchart_rejects_stale_and_incomplete_exports(self):
        old, new = self._image("red"), self._image("blue")
        target = self.ctx.out("diagram.png")
        target.write_bytes(old)
        broken_header = new[:29] + bytes([new[29] ^ 1]) + new[30:]
        broken_data = new[:-13] + bytes([new[-13] ^ 1]) + new[-12:]
        for payload in (None, new[:24], new[:-12], new[:33] + new[-12:], new[:-1] + b"!",
                        broken_header, broken_data, new + b"junk"):
            with self.subTest(size=len(payload) if payload else None):
                with self.assertRaisesRegex(RuntimeError, "PNG"):
                    self._flowchart(payload)
                self.assertEqual(target.read_bytes(), old)
        result = self._flowchart(new)
        self.assertEqual(Path(result["png"]), target)
        self.assertEqual(result["png_size"], [320, 120])
        self.assertEqual(target.read_bytes(), new)

    def _ocr(self, word_conf, page_conf):
        src = self.ctx.workspace / "input.png"
        src.write_bytes(self._image("white"))
        tsv = "1\t1\t0\t0\t0\t0\t0\t0\t320\t120\t-1\t\n"
        if word_conf is not None:
            tsv += f"5\t1\t1\t1\t1\t1\t2\t3\t40\t16\t{word_conf}\ttoken\n"
        page = {"text": "token" if word_conf is not None else "", "tsv": tsv, "confidence": page_conf}
        fixture = {"version": "synthetic", "pages": [page]}
        with patch.object(ocr, "_recognize", return_value=(fixture, b"")):
            return ocr.run("ocr.image", {"src": src.name}, self.ctx)

    def test_ocr_rejects_invalid_confidence_before_rounding_or_publication(self):
        for word, page in [(-0.0001, 90), (100.0001, 90), ("nan", 90), ("inf", 90),
                           (90, True), (90, 101), (90, -1), (90, float("nan"))]:
            with self.subTest(word=word, page=page):
                with self.assertRaisesRegex(RuntimeError, "置信度"):
                    self._ocr(word, page)
                self.assertEqual(list(self.ctx.output.iterdir()), [])

    def test_ocr_accepts_bounds_and_ignores_nonword_sentinels(self):
        for score in (0, 100):
            with self.subTest(score=score):
                result = self._ocr(score, score)
                self.assertEqual((result["word_count"], result["confidence"]), (1, score))
                page = json.loads(Path(result["json"]).read_text(encoding="utf-8"))["pages"][0]
                self.assertEqual(page["words"][0]["confidence"], score)
        empty = self._ocr(None, -1)
        self.assertEqual((empty["word_count"], empty["confidence"]), (0, 0))
