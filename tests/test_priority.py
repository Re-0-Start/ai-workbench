"""Behavioral contract for quality-led choices shared by every entry point."""

import unittest
import importlib
from tests.support import ROOT


class Priority(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "aiwb/policy.py").exists(), "No common decision policy")
        self.p = importlib.import_module("aiwb.policy")

    def test_self_applies_and_leaves_unmetered_cost_unknown(self):
        for kind in [
            "planning",
            "general",
            "automation",
            "new",
            "media",
            "workflow",
            "skill",
            "api",
            "cad",
            "review",
            "setup",
            "research",
            "coding",
            "validation",
        ]:
            p = self.p.brief(kind, 3, 2)
            self.assertEqual(p["priority"], ["quality", "quota", "elapsed_ms", "tools", "complexity"])
            self.assertTrue(p["forecast"] and p["improve"] and p["check"])
            self.assertIsNone(p["cost"]["host_tokens"])
            self.assertEqual(p["cost"]["steps"], 3)
            self.assertEqual(p["cost"]["tools"], 2)

    def test_one_point_of_quality_overrides_all_cost_fields(self):
        rows = [self.row("cheaper", 98, 0, 1, 1, 0), self.row("better", 99, 50000, 600000, 20, 50)]
        chosen = self.p.select(rows)
        self.assertEqual(chosen["selected"], "better")
        self.assertEqual(chosen["basis"], "quality")
        self.assertEqual(self.p.select(rows, minimum_quality=100)["selected"], None)

    def row(self, name, q, quota, t, k, c):
        return dict(id=name, quality=q, quota=quota, elapsed_ms=t, tools=k, complexity=c, meets=True)

    def test_true_ties_use_quota_time_tool_count_then_complexity(self):
        cases = [
            ("quota", [0, 999, 20, 10], [1, 1, 1, 1]),
            ("elapsed_ms", [3, 20, 9, 9], [3, 21, 1, 1]),
            ("tools", [3, 20, 4, 9], [3, 20, 6, 1]),
            ("complexity", [3, 20, 4, 2], [3, 20, 4, 5]),
        ]
        for field, v1, v2 in cases:
            for rows in (
                [self.row("a", 94, *v1), self.row("b", 94, *v2)],
                [self.row("b", 94, *v2), self.row("a", 94, *v1)],
            ):
                d = self.p.select(rows)
                self.assertEqual(d["selected"], "a")
                self.assertEqual(d["basis"], field)

    def test_unverified_estimates_do_not_grant_permission_or_overrule_evidence(self):
        r = self.row("no", 100, 0, 1, 1, 0)
        r["meets"] = False
        self.assertEqual(self.p.select([r, self.row("yes", 81, 50, 40, 3, 1)])["selected"], "yes")
        a = self.row("unknown", None, 0, 0, 0, 0)
        self.assertIsNone(self.p.select([a])["selected"])
        d = self.p.select([self.row("a", 97, None, 100, 2, 2), self.row("b", 97, 100, 1, 1, 1)])
        self.assertIsNone(d["selected"])
        self.assertEqual(d["basis"], "unknown_quota")
        d = self.p.select([self.row("a", 98, None, 4, 2, 1), self.row("b", 98, None, 9, 1, 1)])
        self.assertEqual(d["basis"], "elapsed_ms")
        self.assertIn("quota", d["unknown"])

    def test_only_short_labels_finite_estimates_and_boolean_gates(self):
        for value in (float("nan"), -1, 101, True, "90"):
            with self.assertRaises(ValueError):
                self.p.select([self.row("x", value, 0, 1, 1, 1)])
        for value in (1, "true", None):
            with self.assertRaises(ValueError):
                self.p.select([dict(self.row("x", 92, 1, 1, 1, 1), meets=value)])
        with self.assertRaises(ValueError):
            self.p.select([self.row("a", 1, 0, 0, 1, 0)] * 2)
        with self.assertRaises(ValueError):
            self.p.select([self.row("../x", 1, 0, 0, 0, 0)])
        self.assertFalse(self.p.select([self.row("x", 100, 0, 1, 1, 1)])["executed"])
