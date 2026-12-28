"""Regression checks for repair, scope and long-lived client behavior."""

import unittest, tempfile
from pathlib import Path
from unittest.mock import patch
from tests.support import ROOT
from aiwb import updates
from aiwb.base import WorkError, clock
from aiwb.engine import Runner
from aiwb.state import Store


class ReleaseGates(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.store = Store(self.d / "memory")

    def test_changed_unpacked_code_is_not_mountable(self):
        lock = updates.pins()["segno"]
        dest = self.d / lock["sha256"]
        dest.mkdir()
        (dest / "segno.py").write_text("x = 0")
        self.assertEqual(updates.mounts(self.d), [])
        self.assertIn("tree_sha256", lock)

    def test_bad_requests_do_not_fetch_pinned_components(self):
        r = Runner(self.d, store=self.store, grants=["network"])
        with patch("aiwb.engine.missing", return_value=["py:PIL"]), patch("aiwb.updates.restore") as repair:
            with self.assertRaises(WorkError) as raised:
                r.run("flower.paint", {"size": "bad"})
            self.assertEqual(raised.exception.code, "invalid_params")
            repair.assert_not_called()

    def test_public_search_terms_exclude_credential_shaped_data(self):
        r = Runner(self.d, store=self.store, grants=["network"])
        with patch("packs.search.run", return_value={}) as dispatch:
            with self.assertRaises(WorkError) as raised:
                r.run("search.web", {"network": True, "query": "服务密钥：synthetic000555"})
            self.assertEqual(raised.exception.code, "invalid_query")
            dispatch.assert_not_called()

    def test_cached_update_review_does_not_send_second_request(self):
        self.assertTrue(hasattr(updates, "stage_updates"))
        self.store.check(
            "dependencies",
            {"at": clock(), "items": [{"name": "pillow", "status": "no_newer_compatible_wheel"}]},
        )
        with patch("aiwb.updates.fetch", side_effect=AssertionError("No network expected")):
            out = updates.stage_updates(self.store, ["pillow"])
        self.assertEqual(out["items"][0]["status"], "no_newer_compatible_wheel")
        self.assertFalse(out["active_changed"])
        self.assertTrue(out["cached"])
