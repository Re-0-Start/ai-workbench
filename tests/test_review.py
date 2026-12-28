import json, os, unittest, tempfile, shutil, sys, subprocess
from pathlib import Path
from tests.support import ROOT
from aiwb.state import Store


class ReviewIntegration(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "aiwb/review.py").is_file(), "blind review not wired")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.project = self.home / "work"
        self.project.mkdir()
        self.store = Store(self.home / "state")
        self.env = dict(os.environ, AIWB_HOME=str(self.store.home))
        from PIL import Image

        img = Image.new("RGB", (127, 57))
        img.putdata([(x % 256, x // 128, (x * 3) % 256) for x in range(127 * 57)])
        img.save(self.project / "image.png")

    def cli(self, *args, ok=True):
        r = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "wb.py"), *args],
            cwd=self.project,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            timeout=80,
        )
        self.assertEqual(r.returncode, 0 if ok else 2, (r.stdout + r.stderr)[:1600])
        return json.loads(r.stdout)

    def make(self):
        return self.cli(
            "compare",
            "resize",
            "--json",
            '{"src":"image.png","width":32,"height":20,"mode":"pad"}',
            "--brief",
            "请把图像缩放到目标尺寸。",
        )

    def test_blindness_ties_explicit_choice_rollback_and_fast_route(self):
        result = self.make()
        self.assertEqual(result["labels"], ["A", "B"])
        html = Path(result["review"]).read_text("utf-8").lower()
        self.assertNotIn("magick", html)
        self.assertNotIn("pillow", html)
        self.assertNotIn("visual.resize", html)
        self.assertIn("data:image/png;base64,", html)
        self.assertFalse(self.store.choices())
        rid = result["review_id"]
        self.assertEqual(self.cli("choose", rid, "A", ok=False)["error"]["code"], "human_required")
        self.assertEqual(
            self.cli("choose", rid, "C", "--human", ok=False)["error"]["code"], "invalid_choice"
        )
        vote = self.cli("choose", rid, "A", "B", "--human")
        self.assertEqual(set(vote["choice"]["winners"]), {"visual.resize_magick", "visual.resize"})
        self.assertEqual(
            self.cli("choose", rid, "A", "--human", ok=False)["error"]["code"], "choice_conflict"
        )
        best = self.cli("best", "resize", "--json", '{"src":"image.png","width":32,"height":20}')
        self.assertIn(best["op"], vote["choice"]["winners"])
        self.assertTrue(Path(best["result"]["image"]).is_file())
        second = self.make()
        self.cli("choose", second["review_id"], "B", "--human")
        self.assertEqual(len(self.store.choices("resize")[0]["winners"]), 1)
        self.cli("rollback", "resize")
        self.assertEqual(set(self.store.choices("resize")[0]["winners"]), set(vote["choice"]["winners"]))

    def test_detect_review_tamper(self):
        result = self.make()
        f = Path(result["review"])
        f.write_text(f.read_text("utf-8") + "<script>bad()</script>", "utf-8")
        self.assertEqual(
            self.cli("choose", result["review_id"], "A", "--human", ok=False)["error"]["code"],
            "review_changed",
        )
        self.assertFalse(self.store.choices())

    def test_no_choice_when_inputs_fail(self):
        r = self.cli("compare", "resize", "--json", '{"src":"notfound","width":32,"height":20}', ok=False)
        self.assertEqual(r["error"]["code"], "input_path")
        self.assertEqual(self.store.choices(), [])

    def test_prevent_fake_or_incompatible_winners(self):
        from aiwb.base import WorkError

        for wrong in [[], ["a", "a"], list(map(str, range(11)))]:
            with self.assertRaises(WorkError):
                self.store.choose("resize", wrong, "test", "bad")
        r = self.cli("compare", "flower", "--ops", "search.web", "flower.paint", ok=False)
        self.assertIn(r["error"]["code"], ("invalid_family", "invalid_choice"))
