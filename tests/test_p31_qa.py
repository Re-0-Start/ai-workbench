"""Small synthetic fixtures for pixel differences, recorded UI trees and local links."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests.support import Sandbox
from packs import appqa, nativeqa, webqa


class OfflineQA(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ctx = Sandbox(self.root)

    def test_visual_full_frame_and_overlapping_masks(self):
        from PIL import Image, ImageDraw

        a = Image.new("RGBA", (4, 3), (20, 20, 20, 255))
        b = a.copy()
        b.putpixel((0, 0), (25, 20, 20, 255))
        b.putpixel((2, 1), (37, 20, 20, 255))
        a.save(self.root / "left.png")
        b.save(self.root / "right.png")
        params = dict(baseline="left.png", candidate="right.png", threshold=5)
        with patch.object(ImageDraw, "Draw", wraps=ImageDraw.Draw) as draw:
            plain = appqa.run("appqa.visual_diff", params, self.ctx)
            draw.assert_not_called()
        self.assertEqual(plain["verdict"], "fail")
        self.assertEqual((plain["compared_pixels"], plain["ignored_pixels"]), (12, 0))
        self.assertEqual((plain["changed_pixels"], plain["max_delta"]), (1, 17))
        self.assertEqual(plain["bounds"], [2, 1, 3, 2])
        with Image.open(plain["diff"]) as diff:
            self.assertEqual(diff.getpixel((2, 1)), (255, 85, 73))
        box = dict(x=2, y=1, width=2, height=1)
        masked = appqa.run("appqa.visual_diff", dict(params, ignore=[box, box]), self.ctx)
        self.assertEqual(masked["verdict"], "pass")
        self.assertEqual((masked["compared_pixels"], masked["ignored_pixels"]), (10, 2))
        self.assertEqual((masked["changed_pixels"], masked["max_delta"]), (0, 5))
        self.assertIsNone(masked["bounds"])

    def test_hidden_ancestor_crosses_unclassified_wrappers_only_in_its_subtree(self):
        xml = """<Window>
          <Pane IsOffscreen="true"><Wrap><Group>
            <Button AutomationId="hidden" Name="One" IsOffscreen="false" Width="60" Height="45"/>
          </Group></Wrap></Pane>
          <Button AutomationId="shown" Name="Two" IsOffscreen="false" Width="60" Height="45"/>
        </Window>"""
        (self.root / "screen.xml").write_text(xml, encoding="utf8")
        audit = nativeqa.run("nativeqa.audit", dict(platform="windows", src="screen.xml", scale=1), self.ctx)
        self.assertEqual(audit["counts"]["controls"], 1)
        self.assertEqual(audit["counts"]["sized"], 1)
        replay = nativeqa.run("nativeqa.replay", dict(platform="windows", snapshots=["screen.xml"], steps=[
            {"id": "hidden", "action": "present"},
            {"id": "hidden", "action": "visible"},
            {"id": "shown", "action": "visible"},
        ]), self.ctx)
        self.assertFalse(replay["executed"])
        self.assertEqual([s["code"] for s in replay["results"]], ["ok", "state_mismatch", "ok"])
        self.assertEqual(replay["verdict"], "fail")
        junit = appqa.run("appqa.test_report", {"src": replay["junit"]}, self.ctx)
        self.assertEqual((junit["counts"]["total"], junit["counts"]["failed"]), (3, 1))

    def test_static_submit_overrides_and_local_fragments(self):
        site = self.root / "site"
        site.mkdir()
        html = """<html lang="en"><head><title>Forms</title></head><body>
          <h1 id="here">Forms</h1><form action="#here">
            <button formaction="missing.html?q=OMIT_ME">Submit</button>
            <button type="button" formaction="ignored.html">Cancel</button>
            <input type="SUBMIT" formaction="#absent">
            <input type="image" formaction="#here">
            <input type="text" formaction="unused.html">
          </form></body></html>"""
        (site / "index.html").write_text(html, encoding="utf8")
        result = webqa.run("webqa.static", {"src": "site"}, self.ctx)
        report = json.loads(Path(result["report"]).read_text(encoding="utf8"))
        self.assertFalse(result["passed"])
        self.assertEqual(report["local_checked"], 4)
        self.assertEqual([(i["code"], i["target"]) for i in report["issues"]],
                         [("missing-file", "missing.html"), ("missing-fragment", "index.html#absent")])
        self.assertNotIn("OMIT_ME", str(report))
        self.assertNotIn("OMIT_ME", Path(result["summary"]).read_text(encoding="utf8"))
