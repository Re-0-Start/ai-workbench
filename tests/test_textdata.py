"""Offline test cases require separately provided Python dependencies and the included font fixture."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.support import ROOT, Sandbox
from aiwb.base import input_schema, validate
from aiwb.engine import effective
from packs import textdata as pack


class TextData(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ctx = Sandbox(Path(folder.name))

    def make(self, name, body):
        path = self.ctx.workspace / name
        path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        return name

    def call(self, op, **params):
        spec = pack.SPECS[op]
        p = effective(spec, params)
        validate(p, input_schema(spec), ctx=self.ctx)
        result = pack.run(op, p, self.ctx)
        self.assertEqual(set(spec["outputs"]), set(result))
        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return result

    def test_all_examples_well_typed(self):
        for op, spec in pack.SPECS.items():
            with self.subTest(op=op):
                self.assertFalse(spec.get("network"))
                self.assertFalse(spec.get("trusted_input"))
                validate(effective(spec, spec["example"]), input_schema(spec))

    def test_same_qr_spec_dimensions_and_exact_utf8(self):
        import zxingcpp
        from PIL import Image
        for name in ("inputs", "required", "outputs", "example"):
            self.assertEqual(pack.SPECS["qr.segno"][name], pack.SPECS["qr.qrcode"][name])
        for level, text in [("M", "a"), ("L", "0123" * 33), ("Q", "AI 工作台 · 离线作品 2026 / A-008"),
                            ("H", "👋\n中国 🌏 / café 恭喜 " * 8)]:
            sizes = []
            files = set()
            for op in ("qr.segno", "qr.qrcode"):
                with self.subTest(op=op, level=level):
                    out = self.call(op, text=text, error=level, border=5, scale=5,
                                    dark="#15364a", light="#fdfbf4")
                    self.assertTrue(out["verified"])
                    files.add(out["image"])
                    n = 17 + 4 * out["version"]
                    dim = 5 * (n + 10)
                    with Image.open(out["image"]) as png:
                        self.assertEqual(png.format, "PNG")
                        self.assertEqual(png.size, (dim, dim))
                        sizes.append(png.size)
                        rgb = png.convert("RGB")
                        for box in [(0, 0, dim, 25), (0, 0, 25, dim), (dim-25, 0, dim, dim),
                                    (0, dim-25, dim, dim)]:
                            self.assertEqual(rgb.crop(box).getcolors()[0], (25*dim, (253, 251, 244)))
                        self.assertEqual(rgb.getpixel((25, 25)), (21, 54, 74))
                        read = zxingcpp.read_barcode(rgb)
                        self.assertEqual(read.bytes, text.encode("utf-8"))
                        self.assertEqual(read.ec_level, level)
                    decoded = self.call("barcode.decode", src=out["image"])
                    self.assertEqual(decoded["count"], 1)
                    self.assertEqual(decoded["codes"][0]["text"], text)
                    self.assertEqual(decoded["codes"][0]["format"], "qr")
            self.assertEqual(sizes[0], sizes[1])
            self.assertEqual(len(files), 2)

    def test_qr_capacity_and_readback_fail_closed(self):
        for op in ("qr.segno", "qr.qrcode"):
            for params in ({"text": "爱"*500, "error": "H"}, {"text": "x", "dark": "#eeeeee"}):
                with self.subTest(op=op, params=list(params)), self.assertRaises(ValueError):
                    self.call(op, **params)
            with patch("zxingcpp.read_barcodes", return_value=[]), self.assertRaises(ValueError):
                self.call(op, text="UNVERIFIED")
        self.assertFalse(list(self.ctx.output.iterdir()))

    def test_qr_size_boundaries_are_byte_based(self):
        for op in ("qr.segno", "qr.qrcode"):
            for sample, version in [("01234567890123", 1), ("012345678901234", 2),
                                    ("茶"*4 + "12", 1), ("茶"*5, 2)]:
                with self.subTest(op=op, sample=sample):
                    self.assertEqual(self.call(op, text=sample)["version"], version)
            with self.assertRaises(ValueError):
                self.call(op, text="X"*2332)

    def test_barcode_check_digits_and_rotation(self):
        from PIL import Image
        for kind, value, full in (("ean13", "400638133393", "4006381333931"),
                                  ("ean13", "0000000000000", "0000000000000"),
                                  ("ean8", "9638507", "96385074"),
                                  ("code128", "Label-0012/A", "Label-0012/A")):
            with self.subTest(kind=kind, value=value):
                out = self.call("barcode.create", format=kind, text=value)
                self.assertEqual(out["text"], full)
                self.assertTrue(out["verified"])
                rotated = self.ctx.workspace / "rot.png"
                with Image.open(out["image"]) as png:
                    png.rotate(90, expand=True).save(rotated)
                scan = self.call("barcode.decode", src=str(rotated))
                self.assertEqual(scan["count"], 1)
                self.assertEqual(scan["codes"][0]["text"], full)
                self.assertEqual(scan["codes"][0]["format"], kind)
                self.assertEqual(len(scan["codes"][0]["corners"]), 4)
                self.assertTrue(Path(scan["report"]).exists())

    def test_barcode_wrong_or_truncated_input(self):
        for kind, value in [("ean13", "4006381333932"), ("ean13", "40063813339311"),
                            ("ean8", "01234"), ("ean8", "１２３４５６７"), ("code128", "测试")]:
            with self.subTest(kind=kind, text=value), self.assertRaises(ValueError):
                self.call("barcode.create", format=kind, text=value)
        with self.assertRaises(ValueError):
            self.call("barcode.decode", src=self.make("not.png", b"not an image"))

    def test_blank_and_multiple_codes(self):
        from PIL import Image
        canvas = Image.new("RGB", (700, 340), "white")
        path = self.ctx.workspace / "sheet.png"
        canvas.save(path)
        self.assertEqual(self.call("barcode.decode", src=str(path))["count"], 0)
        for i, text in enumerate(("left", "right")):
            out = self.call("qr.segno", text=text)
            with Image.open(out["image"]) as png:
                canvas.paste(png, (15 + i * 350, 20))
        canvas.save(path)
        scan = self.call("barcode.decode", src=str(path))
        self.assertEqual([e["text"] for e in scan["codes"]], ["left", "right"])

    def test_static_raster_formats_and_animation(self):
        from PIL import Image
        qr = self.call("qr.segno", text="sample")
        with Image.open(qr["image"]) as image:
            img = image.convert("RGB")
        for ext in ("jpg", "bmp", "webp"):
            path = self.ctx.workspace / ("test." + ext)
            img.save(path)
            self.assertEqual(self.call("barcode.decode", src=str(path))["codes"][0]["text"], "sample")
        path = self.ctx.workspace / "animation.png"
        img.save(path, save_all=True, append_images=[Image.new("RGB", img.size, "white")])
        with self.assertRaises(ValueError):
            self.call("barcode.decode", src=str(path))

    def test_markdown_is_self_contained(self):
        from bs4 import BeautifulSoup
        md = ('# 离线文档\n\n## 一\n\n[说明](https://example.invalid/evil) '
              '![插图](https://example.invalid/pixel)\n\n'
              '![<img onerror=x>](data:image/png;base64,AAAA)\n\n'
              '<script>alert(1)</script>\n\n## 二\n\n'
              '| 名字 | 数量 |\n| --- | ---: |\n| **茶** | 2 |\n\n'
              '~~旧内容~~\n\n~~~html\n<script>ignored</script>\n~~~\n')
        out = self.call("markdown.html", src=self.make("doc.md", md), title="</title><script>x</script>")
        doc = BeautifulSoup(Path(out["html"]).read_text("utf-8"), "html.parser")
        self.assertEqual(doc.title.get_text(), "</title><script>x</script>")
        self.assertTrue(doc.find("meta", attrs={"http-equiv": "Content-Security-Policy"}))
        self.assertFalse(doc.select("script, iframe, img, link, base, object, embed, [src], [onerror]"))
        self.assertTrue(all(a["href"].startswith("#") for a in doc.select("[href]")))
        self.assertIn("插图", doc.get_text())
        self.assertIn("茶", doc.select_one("table strong").get_text())
        self.assertEqual(doc.select_one("s").get_text(), "旧内容")
        self.assertIn("<script>ignored</script>", doc.select_one("pre").get_text())
        self.assertNotIn("example.invalid", str(doc))
        self.assertEqual(out["images_omitted"], 2)
        extracted = self.call("html.text", src=out["html"])
        self.assertIn("茶", Path(extracted["text"]).read_text("utf-8"))

    def test_markdown_sparse_table_is_bounded_before_expansion(self):
        table = "|a"*200 + "|\n" + "|---"*200 + "|\n" + "|x|\n"*100
        with self.assertRaises(ValueError):
            self.call("markdown.html", src=self.make("table.md", table))

    def test_html_preserves_inline_and_block_boundaries(self):
        html = ('<head><title>测试 &amp; 页面</title><style>NO_STYLE</style></head><body>'
                '<p>你<b>好</b> &amp; café<br>第二行</p><script>NO_SCRIPT</script>'
                '<p hidden>NO_HIDDEN</p><p aria-hidden="true">NO_HIDDEN2</p>'
                '<div style="display: none">NO_HIDDEN3</div><template>NO_TEMPLATE</template>'
                '<div><img src="https://example.invalid/pixel" alt="猫"></div>'
                '<table><tr><th>类型</th><th>值</th></tr><tr><td>茶</td><td>2</td></tr></table>'
                '<pre>  if a:\n    b()</pre></body>')
        out = self.call("html.text", src=self.make("doc.html", html))
        text = Path(out["text"]).read_text("utf-8")
        self.assertEqual(out["title"], "测试 & 页面")
        self.assertIn("你好 & café\n第二行", text)
        self.assertIn("类型\t值\n茶\t2", text)
        self.assertIn("猫", text)
        self.assertIn("  if a:\n    b()", text)
        self.assertNotIn("NO_", text)
        self.assertNotIn("example.invalid", text)

    def test_html_table_indentation_and_numbering(self):
        html = ('<ol start="3">\n<li>甲</li>\n<li>乙</li></ol>'
                '<table>\n<tr>\n<td> 茶 </td>\n <td> 2 </td>\n</tr>\n</table>'
                '<pre>x<span hidden>hidden</span><b> y</b>\n  z</pre>')
        out = self.call("html.text", src=self.make("doc.html", html))
        self.assertEqual(Path(out["text"]).read_text("utf-8"), "3. 甲\n4. 乙\n茶\t2\nx y\n  z")

    def test_json_yaml_roundtrip_and_yaml_semantics(self):
        obj = {"name": "工作台", "ID": "000012", "values": [True, None, 3.5, "1e4", "no", "2026-06-02"],
               "null": "null", "multi": "a\nb\n", "meta": {"$literal": "1e+10"}}
        y = self.call("data.convert", src=self.make("x.json", "\ufeff" + json.dumps(obj)))
        self.assertEqual(y["format"], "yaml")
        j = self.call("data.convert", src=y["data"])
        self.assertEqual(j["format"], "json")
        self.assertEqual(json.loads(Path(j["data"]).read_text("utf-8")), obj)
        src = self.make("source.yml", "id: 0012\nday: 2026-12-03\non: yes\ncount: 1e3\nactive: true\n")
        out = self.call("data.convert", src=src)
        self.assertEqual(json.loads(Path(out["data"]).read_text("utf-8")),
                         {"id": "0012", "day": "2026-12-03", "on": "yes", "count": 1e3, "active": True})

    def test_bounded_parser_without_aliases_or_tags(self):
        for ext, data in (("json", '{"x":1,"x":2}'), ("json", '{"x":1e999999}'), ("json", '["\\ud800"]'),
                          ("yml", "x: .nan"), ("yml", "x: &a [1]\ny: *a"), ("yaml", "!!str 12"),
                          ("yaml", "x: 1\nx: 2"), ("yaml", "[a,b]: c"), ("yaml", "1: abc"),
                          ("yaml", "a\n---\nb\n"), ("yaml", "[ " * 64 + "1" + "]" * 64),
                          ("json", "[" * 64 + "0" + "]" * 64), ("json", " " * (1024**2) + "{}")):
            with self.subTest(ext=ext, head=data[:24]), self.assertRaises(ValueError):
                self.call("data.convert", src=self.make("bad." + ext, data))

    def test_validation_is_local_and_does_not_echo_input_values(self):
        schema = {"type": "object", "properties": {"a/b~c": {"type": "array", "items": {"type": "integer",
                   "minimum": 1}}}, "additionalProperties": False, "required": ["a/b~c"]}
        rules = self.make("schema.json", json.dumps(schema))
        good = self.make("good.yaml", "a/b~c: [1, 2, 3]")
        bad = self.make("bad.json", '{"a/b~c": ["private-value", -3, 0]}')
        self.assertTrue(self.call("data.validate", src=good, schema=rules)["valid"])
        out = self.call("data.validate", src=bad, schema=rules, max_errors=2)
        self.assertFalse(out["valid"])
        self.assertTrue(out["truncated"])
        self.assertEqual([row["path"] for row in out["errors"]], ["/a~1b~0c/0", "/a~1b~0c/1"])
        self.assertNotIn("private-value", Path(out["report"]).read_text("utf-8"))
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            for policy in ({"$ref": "https://example.invalid/schema"}, {"items": {"$ref": "#"}},
                           {"properties": {"x": {"$dynamicRef": "file:///a"}}},
                           {"$schema": "https://example.invalid"}, {"type": "nonsense"},
                           {"pattern": "(a+)+$"}, {"unknown": 1}):
                with self.subTest(policy=policy), self.assertRaises(ValueError):
                    self.call("data.validate", src=good, schema=self.make("invalid.json", json.dumps(policy)))

    def test_match_respects_normalization_original_order_and_cutoff(self):
        out = self.call("text.match", queries=["ＡＢＣ  123", "苹果", "lemon"], limit=1, threshold=90,
                        choices=["abc 123", "ABC 123", "甲乙", "苹果"])
        rows = out["results"]
        self.assertEqual(rows[0]["hits"][0], {"text": "abc 123", "line": 1, "score": 100.0})
        self.assertTrue(rows[0]["tied"])
        self.assertEqual(rows[1]["hits"][0]["line"], 4)
        self.assertEqual(rows[2]["hits"], [])
        path = self.make("choices.txt", "\n苹果\nAPPLE\n")
        out = self.call("text.match", queries=["Apple"], src=path)
        self.assertEqual(out["results"][0]["hits"][0]["line"], 3)
        with self.assertRaises(ValueError):
            self.call("text.match", queries=["x"], src=path, choices=["x"])

    def test_css_palette_skips_selectors_urls_and_unrelated_identifiers(self):
        css = ('@import "https://example.invalid/a.css";\n'
               '#abc { color: red; font-family: blue; background: url(https://example.invalid/#fff); }\n'
               ':root { --red: #f00; --shade: rgb(12 34 56 / 50%); }\n'
               '@media screen { a { background: linear-gradient(#00f, hsl(0,100%,50%)); '
               'border: 1px solid var(--x, #ff00ff); color: currentColor } }\n')
        out = self.call("css.palette", src=self.make("colors.css", css))
        self.assertEqual({c["hex"]: c["count"] for c in out["colors"]},
                         {"#FF0000": 3, "#0C223880": 1, "#0000FF": 1, "#FF00FF": 1})
        self.assertTrue(Path(out["image"]).is_file())
        self.assertNotIn("example.invalid", Path(out["report"]).read_text("utf-8"))

    def test_font_coverage_does_not_render_or_install_fonts(self):
        bundled = ROOT / "examples/textdata/fonts/DejaVuSansMono.ttf"
        src = self.make("sample.ttf", bundled.read_bytes())
        out = self.call("font.coverage", src=src, text="ABC 你好你\n")
        self.assertEqual(out["checked"], 5)
        self.assertEqual(out["covered"], 3)
        self.assertEqual([m["character"] for m in out["missing"]], ["你", "好"])
        self.assertEqual(out["missing"][0]["count"], 2)
        with self.assertRaises(ValueError):
            self.call("font.coverage", src=self.make("bad.ttf", b"wOF2" + b"\0"*64), text="ABC")


if __name__ == "__main__":
    unittest.main()
