import tempfile, unittest
from pathlib import Path
from tests.support import ROOT
from aiwb import planning, policy, measurement
from aiwb.engine import Runner
from aiwb.state import Store
from aiwb.catalog import registry
from aiwb.base import read_json, hashfile


class CostContract(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.ws = Path(d.name)
        self.db = Store(self.ws / "state")
        self.r = Runner(self.ws, store=self.db)

    def test_every_generated_contract_matches_the_registry(self):
        records = registry()[0]
        spec = read_json(ROOT / "catalog/operations.json")
        self.assertIn("quality_policy", spec)
        self.assertEqual(spec["quality_policy"]["priority"], list(policy.PRIORITY))
        self.assertEqual(set(spec["registry"]), set(records))
        for op, row in spec["registry"].items():
            self.assertEqual(row["quality"], planning.criteria(op, records[op][0], {}))
        data = read_json(ROOT / "catalog/quality-policy.json")
        self.assertEqual(data["plans"], {k: policy.brief(k) for k in policy.KINDS})

    def test_single_call_query_plans_avoid_referencing_private_query_content(self):
        d = planning.preview(self.r, query="给视频配乐 Q_PRIVATE_226")
        self.assertIn("video.soundtrack", [r["op"] for r in d["matches"]])
        self.assertNotIn("Q_PRIVATE_226", str(d))
        self.assertFalse(d["executed"])
        self.assertEqual(self.db.stats(), {})
        self.assertLessEqual(len(d["matches"]), 5)
        self.assertTrue(all(r["target"] and r["improve"] and r["check"] for r in d["matches"]))
        self.assertTrue(all("required" in r for r in d["matches"]))
        self.assertNotIn("selected", d)

    def test_no_disclosure_and_bounded_output_for_batch_compaction(self):
        r = self.r.flow(
            {
                "steps": [
                    {"id": s, "op": "prompt.compose", "params": {"model": "local", "task": "user idea"}}
                    for s in ("a", "b")
                ]
            }
        )
        short = planning.compact(r)
        self.assertTrue(short["compact"])
        self.assertNotIn("user idea", str(short))
        self.assertEqual(short["full_bytes"], len(planning.encode(r).encode("utf-8")))
        self.assertLess(len(planning.encode(short).encode("utf-8")), short["full_bytes"])
        self.assertEqual(short["steps"], len(r["steps"]))
        original = read_json(short["result_file"])
        self.assertEqual(original, r)
        self.assertEqual(original["steps"][1]["result"], r["steps"][1]["result"])
        self.assertEqual(original["steps"][0]["result"], r["steps"][0]["result"])
        self.assertTrue(Path(original["plan_file"]).exists())

    def test_compact_retains_quality_signals_and_full_result(self):
        signals = [{"code": "A"}, {"code": "B"}]
        first = {"quality": {"signals": signals}, "payload": "x" * 2000}
        second = {"quality": {"signals": signals[:1]}, "payload": "y" * 2000}
        data = dict(ok=True, run_id="test", output=str(self.ws), quality_findings=["review"], steps=[first, second])
        short = planning.compact(data)
        self.assertTrue(short["compact"])
        self.assertEqual(short["signals"], ["A", "B"])
        self.assertEqual(short["quality_findings"], data["quality_findings"])
        self.assertEqual(read_json(short["result_file"]), data)

    def test_compact_propagates_full_result_write_failure(self):
        from unittest.mock import patch
        data = dict(ok=True, run_id="test", output=str(self.ws), steps=[{"payload": "x" * 2000}])
        with patch("aiwb.base.os.replace", side_effect=OSError("disk error")):
            with self.assertRaisesRegex(OSError, "disk error"):
                planning.compact(data)
        self.assertFalse((self.ws / "full-result.json").exists())
        self.assertEqual(list(self.ws.glob(".writing-*")), [])

    def test_all_reuse_members_produce_independent_checked_outputs(self):
        from PIL import Image

        Image.new("RGB", (80, 100), "#326481").save(self.ws / "sample.png")
        for op, params, field in [
            ("qr.qrcode", {"text": "sample"}, "image"),
            ("qr.segno", {"text": "sample"}, "image"),
            ("visual.resize", {"src": "sample.png", "width": 50, "height": 25}, "image"),
            ("visual.palette", {"src": "sample.png"}, "swatches"),
            ("game.level_generate", {"seed": 92}, "level"),
            ("flower.paint", {"size": 256}, "image"),
        ]:
            with self.subTest(operation=op):
                r = self.r.flow(
                    {"steps": [dict(id=k, op=op, params=params) for k in ("original", "repeat")]}
                )
                self.assertEqual(r["resources"]["module_calls"], 1)
                self.assertEqual(r["resources"]["reused"], 1)
                x, y = [Path(step["result"][field]) for step in r["steps"]]
                self.assertEqual(hashfile(x), hashfile(y))
                self.assertNotEqual(x, y)

    def test_actuals_do_not_count_twice_when_user_reports_a_whole_workflow(self):
        r = self.r.flow(
            {"steps": [dict(id=k, op="qr.segno", params={"text": "billable"}) for k in ("a", "b")]}
        )
        measurement.report_usage(self.db, r["run_id"], 820)
        d = measurement.summary(self.db)["observed"]
        self.assertEqual(d["reported_runs"], 1)
        self.assertEqual(d["reported_host_tokens"], 820)
        self.assertEqual(d["executions"], 1)
        self.assertEqual(d["reused"], 1)
        same = planning.preview(
            self.r, steps=[dict(id=k, op="qr.segno", params={"text": "billable"}) for k in ("a", "b")]
        )
        self.assertEqual(same["cost"]["median_reported_tokens"], 820)
        self.assertIsNone(same["cost"]["host_tokens"])

    def test_invalid_quality_before_overclaim_for_conflicting_constraints(self):
        p = planning.preview(self.r, op="video.trim", params={"src": "unknown.mp4", "start": 5, "end": 3})
        self.assertEqual(p["state"], "blocked")
        self.assertFalse(p["ready"])
        self.assertIsNone(p["cost"]["elapsed_ms"])
        self.assertFalse(self.r.out_root.is_dir())

    def test_no_ready_plan_if_shortlist_insufficient(self):
        rows = [dict(id="a", quality=65, meets=True), dict(id="b", quality=40, meets=False)]
        q = planning.preview(self.r, candidates=rows, minimum_quality=90)
        self.assertFalse(q.get("ready", True))
        self.assertIsNone(q["comparison"]["selected"])
        self.assertFalse(q["executed"])

    def test_reuse_never_treats_different_prompts_as_equivalent(self):
        p = [
            dict(id="first", op="qr.qrcode", params={"text": "one"}),
            dict(id="second", op="qr.qrcode", params={"text": "two"}),
        ]
        self.assertEqual(planning.preview(self.r, steps=p)["cost"]["possible_reuse"], 0)
        self.assertEqual(self.r.flow({"steps": p})["resources"]["module_calls"], 2)
