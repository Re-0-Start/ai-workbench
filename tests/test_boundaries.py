import unittest, tempfile, os, sys, json
from pathlib import Path
from tests.support import ROOT
from aiwb.base import WorkError
from aiwb.cli import parser
from aiwb.engine import Runner
from aiwb.state import Store
from aiwb.catalog import available
from aiwb.review import rollback


class Boundaries(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.s = Store(self.base / "s")

    def test_persistent_runner_reloads_revocations(self):
        self.s.authorize(self.base, "trusted", True)
        r = Runner(self.base, store=self.s)
        self.s.authorize(self.base, "trusted", False)
        with self.assertRaises(WorkError) as raised:
            r.run("webqa.browser", {})
        self.assertEqual(raised.exception.code, "consent_required")

    def test_secret_detection_in_mixed_chinese(self):
        for val in [
            "工作台登录密码：合成值2222",
            "服务密钥=xxxxxy",
            "令牌是 abc123dummy",
            "API key: abcdefgh",
        ]:
            with self.subTest(val=val), self.assertRaises(WorkError):
                self.s.learn("test", val)

    def test_validate_later_literals_before_side_effects(self):
        r = Runner(self.base, store=self.s)
        task = {
            "steps": [
                {"op": "game.level_generate", "id": "a"},
                {
                    "op": "visual.resize",
                    "id": "b",
                    "params": {"src": "$a.preview", "width": "small", "height": 23},
                },
            ]
        }
        with self.assertRaises(WorkError):
            r.flow(task)
        self.assertFalse(r.out_root.exists())
        self.assertFalse(self.s.stats())

    def test_no_flag_abbreviations(self):
        for args in (["run", "search.news", "--on"], ["choose", "abc", "A", "--hu"], ["mcp", "--tr"]):
            with self.subTest(args=args), self.assertRaises(WorkError):
                parser().parse_args(args)

    def test_rollback_can_walk_back_multiple_selections(self):
        for name in ("paint", "vector", "blender"):
            self.s.choose("flower", ["flower." + name], "demo", "human")
        self.assertEqual(rollback(self.s, "flower")["choice"]["winners"], ["flower.vector"])
        self.assertEqual(rollback(self.s, "flower")["choice"]["winners"], ["flower.paint"])
        with self.assertRaises(WorkError):
            rollback(self.s, "flower")

    def test_scoped_resource_dependencies(self):
        self.assertTrue(available("resource:blender/cosmos.py"))
        self.assertFalse(available("resource:../wb.py"))
        self.assertTrue(available("os:" + sys.platform))
        self.assertFalse(available("os:other-platform"))
