import unittest, tempfile, hashlib
from pathlib import Path
from tests.support import ROOT
from aiwb.state import Store
from aiwb.base import WorkError
from aiwb.engine import Runner


class Optimization(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "aiwb/optimize.py").is_file(), "missing adaptive benchmark")
        from aiwb import optimize

        self.impl = optimize
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.ws = Path(d.name)
        self.store = Store(self.ws / "state")

    def test_gate_rejects_bad_output_timing_and_noise(self):
        self.assertEqual(
            self.impl.decide(
                {"old": [100, 100, 106], "bad": [10, 11, 13], "new": [89, 89, 89]},
                {"old": True, "bad": False, "new": True},
                "old",
            ),
            "new",
        )
        self.assertEqual(
            self.impl.decide(
                {"old": [100, 101, 98], "new": [100, 98, 90]}, {"old": True, "new": True}, "old"
            ),
            "old",
        )
        with self.assertRaises(WorkError):
            self.impl.decide({"broken": [10]}, {"broken": False}, "broken")

    def test_binary_outputs_and_machine_scoped_benchmark(self):
        data = bytes(range(256)) * 13111
        src = self.ws / "large.dat"
        src.write_bytes(data)
        benchmark = self.impl.calibrate(self.store)
        self.assertTrue(all(benchmark["correct"].values()))
        self.assertIn(benchmark["selected"], benchmark["medians_ns"])
        self.assertEqual(benchmark, self.impl.calibrate(self.store))
        runner = Runner(self.ws, store=self.store)
        for algo in ("sha256", "sha384", "sha512"):
            output = runner.run(
                "defense.checksum", {"src": "large.dat", "expected": hashlib.new(algo, data).hexdigest()}
            )["result"]
            self.assertTrue(output["matched"])
            self.assertEqual(output["bytes"], len(data))
        self.assertFalse(self.store.choices())
        self.assertTrue(self.store.recall("defense.checksum"))

    def test_changed_engine_is_not_a_confirmed_winner(self):
        from aiwb.review import preferred

        self.store.choose(
            "flower", ["flower.paint"], "test", "human", {"fingerprints": {"flower.paint": "old"}}
        )
        self.assertEqual(preferred(self.store, "flower")[1], "needs_recheck")

    def test_media_review_can_detect_changed_separate_preview(self):
        from aiwb.review import compare, select
        from PIL import Image

        Image.new("RGB", (32, 32), (100, 80, 110)).save(self.ws / "small.png")
        r = compare(
            Runner(self.ws, store=self.store), "resize", {"src": "small.png", "width": 20, "height": 20}
        )
        p = Path(r["preview_directory"]) / "A.png"
        p.write_bytes(b"tampered")
        with self.assertRaises(WorkError) as e:
            select(self.store, r["review_id"], ["A"], True)
        self.assertEqual(e.exception.code, "review_changed")
