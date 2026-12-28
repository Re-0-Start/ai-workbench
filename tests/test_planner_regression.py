"""Evidence is checked at the boundary, including planning under partial information."""

import unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from aiwb import planning, measurement, learning, policy
from aiwb.catalog import registry
from aiwb.engine import Runner
from aiwb.state import Store
from aiwb.base import read_json, hashfile, WorkError


class PlanningRegression(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.db = Store(self.d / "s")
        self.r = Runner(self.d, store=self.db)

    def test_dry_run_preserves_numeric_repairs_and_annotation(self):
        check = planning.preview(self.r, op="flower.paint", params={"size": "768", "seed": 21})
        self.assertTrue(check["ready"])
        self.assertEqual(check["steps"][0]["normalize_fields"], ["size"])
        actual = self.r.run("flower.paint", {"size": "256"})
        before = read_json(actual["plan_file"])
        self.assertEqual(before["steps"][0]["normalize_fields"], ["size"])
        self.assertEqual(before["scope"], "before_dispatch")
        self.assertTrue(actual["planning"]["target"])
        self.assertTrue(actual["planning"]["improve"])
        self.assertTrue(actual["planning"]["check"])
        self.assertEqual(actual["resources"]["steps"], 1)

    def test_family_with_highest_score_but_no_matching_input_is_not_recommended(self):
        result = planning.preview(
            self.r, family="resize", params={"src": "not_here.png", "width": 12, "height": 12}
        )
        self.assertFalse(result["ready"])
        self.assertEqual(result["selection"]["op"], None)
        with self.assertRaises(WorkError):
            planning.preview(self.r, op="qr.segno", params={"text": "hello"}, minimum_quality=90)
        with self.assertRaises(WorkError):
            planning.preview(self.r, kind="bad")

    def test_single_verified_visual_result_cannot_change_a_human_choice_or_rank_different_tasks(self):
        d = planning.preview(self.r, family="flower", params={"size": 512})
        self.assertEqual(d["selection"]["source"], "provisional")
        self.assertEqual(d["estimate_scope"], "parallel_comparison")
        self.assertFalse(self.db.choices())
        x = self.r.run("flower.paint", {"size": 256})
        self.assertEqual(x["evidence"], "unassessed")
        self.assertTrue(x["planning"]["human_review"])
        # No higher rating may be synthesized merely from a successful run.
        d = planning.preview(self.r, op="flower.paint", params={"size": 512})
        self.assertEqual(d["steps"][0]["history"]["checked"], 0)
        self.assertNotEqual(d["state"], "supported")

    def test_quality_default_overrides_speed_on_unknown_readiness(self):
        a = dict(id="no_measure", quality=None, quota=0, elapsed_ms=1, tools=1, complexity=1, meets=True)
        b = dict(a, id="eligible", quality=93, quota=1)
        z = policy.select([a, b])
        self.assertEqual(z["selected"], "eligible")
        self.assertEqual(z["rejected"]["no_measure"], "unknown_quality")
        self.assertEqual(policy.select([dict(b, meets=False)])["basis"], "no_qualified_route")

    def test_quality_plans_history_has_recent_feedback_and_never_repeats_note_text(self):
        rid = self.r.run("game.level_generate", {"seed": 722})["run_id"]
        learning.feedback(self.db, rid, 1, "slow", "不要进行文本回显")
        d = planning.preview(self.r, op="game.level_generate", params={"seed": 722})
        self.assertEqual(d["steps"][0]["history"]["low_feedback"], 1)
        self.assertNotIn("不要进行文本回显", str(d))
        self.assertIn("slow", str(d))
        self.assertEqual(d["state"], "review")

    def test_workflow_wont_reuse_unchecked_extra_outputs_or_confuse_counts(self):
        from packs import botany

        real = botany.run

        def with_aux(op, p, ctx):
            out = real(op, p, ctx)
            ctx.out("private.tmp").write_bytes(b"additional output")
            return out

        data = {"steps": [{"id": i, "op": "flower.paint", "params": {"size": 256}} for i in ("a", "b")]}
        with patch.object(botany, "run", side_effect=with_aux):
            out = self.r.flow(data)
        self.assertEqual(out["resources"]["reused"], 0)
        self.assertEqual(out["resources"]["module_calls"], 2)

    def test_prior_checked_data_never_trains_from_legacy_success(self):
        op = "defense.checksum"
        module = registry()[0][op][1]
        build = hashfile(module.__file__)[:16]
        for n in range(3):
            self.db.event("older" + str(n), op, "ok", 80 + n, {}, build)
        d = planning.describe_plan(self.db, op)
        self.assertEqual(d["history"]["source"], "legacy_timing")
        self.assertEqual(d["history"]["median_ms"], 81)
        self.assertEqual(d["history"]["checked"], 0)
        self.assertNotEqual(d["forecast"], "supported")

    def test_coalescing_never_skips_readback_or_creates_cross_run_dependencies(self):
        rows = [
            {"id": "a", "op": "qr.segno", "params": {"text": "offline test"}},
            {"id": "b", "op": "qr.segno", "params": {"text": "offline test"}},
            {"id": "c", "op": "barcode.decode", "params": {"src": "$b.image"}},
        ]
        result = self.r.flow({"steps": rows})
        self.assertEqual(result["resources"]["module_calls"], 2)
        self.assertEqual(result["steps"][1]["reused_from"], 1)
        self.assertEqual(result["steps"][2]["result"]["count"], 1)
        self.assertFalse(self.r.run("qr.segno", {"text": "offline test"})["reused_from"])

    def test_query_only_estimate_has_no_routing_side_effects_or_new_files(self):
        for kind in policy.KINDS:
            plan = planning.preview(self.r, kind=kind)
            self.assertFalse(plan["executed"])
            self.assertIsNone(plan["quality_plan"]["cost"]["host_tokens"])
        self.assertFalse(self.r.out_root.exists())
        self.assertEqual(self.db.stats(), {})

    def test_plan_refresh_after_recipe_failure(self):
        from aiwb.recipes import try_recipe

        doc = {
            "inputs": {"value": "integer"},
            "steps": [{"op": "game.level_generate", "id": "a", "params": {"seed": {"$input": "value"}}}],
            "checks": ["$a.shortest_steps"],
        }
        with self.assertRaises(WorkError):
            try_recipe(self.r, doc, {"value": 181})
        self.assertEqual(measurement.summary(self.db, "game.level_generate")["observed"]["failed"], 1)

    def test_existing_highest_quality_wins_even_at_tiny_performance_gain(self):
        r = policy.select(
            [
                dict(
                    id="x", quality=99.1, meets=True, quota=100, elapsed_ms=12345, tools=10, complexity=100
                ),
                dict(id="y", quality=99, meets=True, quota=0, elapsed_ms=1, tools=1, complexity=1),
            ]
        )
        self.assertEqual(r["selected"], "x")

    def test_malformed_pack_input_cannot_leak_through_receipt(self):
        result = self.r.run("qr.segno", {"text": "DO-NOT-PERSIST-BODY"})
        self.assertNotIn(b"DO-NOT-PERSIST-BODY", self.db.db.read_bytes())
        self.assertNotIn("DO-NOT-PERSIST-BODY", Path(result["plan_file"]).read_text("utf8"))
        self.assertNotIn("DO-NOT-PERSIST-BODY", Path(result["receipt"]).read_text("utf8"))
