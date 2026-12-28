import json, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from aiwb import learning, local_session, assist, mcp
from aiwb.engine import Runner
from aiwb.state import Store
from aiwb.base import WorkError


class EdgeCases(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.ws = Path(t.name)
        self.store = Store(self.ws / "private")
        self.r = Runner(self.ws, store=self.store)
        (self.ws / "abc.txt").write_bytes(b"abc")
        self.p = {"src": "abc.txt", "expected": "0" * 64}

    def test_feedback_in_interactive_console(self):
        d = self.r.run("defense.checksum", self.p)
        rid = d["run_id"]
        note = json.dumps(dict(run_id=rid, rating=2, category="wrong", reason="核对方向错误"))
        v = local_session.interact(self.r, "feedback " + note)
        self.assertEqual(v["feedback"]["rating"], 2)
        self.assertIn("核对方向错误", str(local_session.interact(self.r, "feedback-history " + rid)))
        self.assertIn("checksum_mismatch", str(local_session.interact(self.r, "recall defense.checksum")))

    def test_telemetry_outage_does_not_lose_actual_result_receipt_or_fail_status(self):
        with patch.object(learning, "record", side_effect=sqlite3.OperationalError("locked")):
            d = self.r.run("defense.checksum", self.p)
        self.assertFalse(d["diagnostics_saved"])
        self.assertEqual(d["quality_status"], "fail")
        self.assertFalse(d["result"]["matched"])
        self.assertTrue(Path(d["receipt"]).is_file())
        with patch.object(learning, "experience", side_effect=sqlite3.OperationalError("locked")):
            q = self.r.run("defense.checksum", self.p)
        self.assertFalse(q["diagnostics_saved"])
        with patch.object(self.store, "event", side_effect=sqlite3.OperationalError("locked")):
            q = self.r.run("defense.checksum", self.p)
        self.assertFalse(q["diagnostics_saved"])
        self.assertTrue(Path(q["receipt"]).is_file())

    def test_trial_artifact_check_failure_is_attached_to_original_run(self):
        with patch.object(assist, "hashfile", side_effect=OSError("private-path-xyz")):
            with self.assertRaises(WorkError) as ctx:
                assist.trial(self.r)
        last = learning.recent(self.store, limit=1)[0]
        self.assertEqual(last["run_id"], ctx.exception.context["run_id"])
        self.assertEqual(last["failed_checks"], 1)
        issue = learning.history(self.store, rid=last["run_id"])[0]
        self.assertEqual(issue["phase"], "trial_check")
        self.assertNotIn("private-path-xyz", str(issue))

    def test_mcp_large_payload_retains_summary(self):
        proto = mcp.Session(self.r)
        proto.legacy = "2025-11-25"
        fake = {
            "quality_status": "fail",
            "quality_findings": 1,
            "receipt": str(self.ws / "receipt.json"),
            "output": str(self.ws),
            "run_id": "test",
            "result": {"huge": "x" * 160000},
        }
        with patch.object(mcp, "execute", return_value=fake):
            result = proto.handle(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "workbench_status"}}
            )
        out = result["result"]["structuredContent"]
        self.assertEqual(out["quality_status"], "fail")
        self.assertEqual(out["receipt"], fake["receipt"])
        self.assertEqual(out["quality_findings"], 1)

    def test_real_mcp_feedback_issue_recall(self):
        proto = mcp.Session(Runner(self.ws, store=self.store, origin="mcp"))
        proto.legacy = "2025-11-25"

        def call(name, **args):
            r = proto.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "workbench_" + name, "arguments": args},
                }
            )
            return json.loads(r["result"]["content"][0]["text"])

        result = call("run", op="defense.checksum", params=self.p)
        self.assertEqual(result["quality_status"], "fail")
        rid = result["run_id"]
        self.assertEqual(call("issues", run_id=rid)["items"][0]["origin"], "mcp")
        f = call("feedback", run_id=rid, category="quality", rating=2, reason="内容过少")
        self.assertEqual(f["feedback"]["reviewer"], "ai")
        self.assertIn("checksum_mismatch", str(call("recall", query="defense.checksum")["experience"]))
        detailed = call("feedback_history", run_id=rid)
        self.assertEqual(detailed["items"][0]["reason"], "内容过少")
        self.assertFalse(call("feedback_history")["ok"])
        self.assertTrue(detailed["untrusted_text"])
        self.assertTrue(call("insights", op="defense.checksum")["patterns"])
        self.assertFalse(call("feedback", run_id=rid, category="quality", rating=1, human=True)["ok"])
        self.assertEqual(len(learning.history(self.store, rid=rid, feedback_only=True)), 1)

    def test_invalid_child_stops_before_workspace_or_state_creation(self):
        p = self.ws / "not-created"
        with (
            patch.object(local_session, "terminal", return_value=True),
            patch.object(local_session, "console_workspace", return_value=p),
        ):
            with self.assertRaises(WorkError):
                local_session.session(child=True)
        self.assertFalse(p.exists())
