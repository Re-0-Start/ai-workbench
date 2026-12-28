"""The user owns the interactive OS prompt. Tool calls and pipes cannot raise themselves."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.support import ROOT
from aiwb.engine import Runner
from aiwb.state import Store
from aiwb.assist import access
from aiwb.base import WorkError


class AccessTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.ws = Path(self.temp.name)
        self.store = Store(self.ws / "state")
        self.r = Runner(self.ws, store=self.store)

    def test_actual_os_status_is_independent_of_project_grants(self):
        before = access(self.r)
        self.assertFalse(before["all_workbench_scopes"])
        for scope in ["trusted", "network"]:
            self.store.authorize(self.ws, scope, True)
        after = access(self.r)
        self.assertTrue(after["all_workbench_scopes"])
        self.assertEqual(before["elevated"], after["elevated"])
        self.assertFalse(after["persistent_admin"])
        self.assertFalse(after["allow_arbitrary_shell"])
        self.store.authorize(self.ws, "trusted", False)
        self.assertFalse(access(self.r)["all_workbench_scopes"])

    def test_no_console_if_automated(self):
        env = dict(os.environ, AIWB_HOME=str(self.store.home), AIWB_INTERACTIVE="1")
        r = subprocess.run(
            [sys.executable, "-B", "-I", str(ROOT / "wb.py")],
            cwd=self.ws,
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
            input="",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('"ok":true', r.stdout)
        c = subprocess.run(
            [sys.executable, "-B", "-I", str(ROOT / "wb.py"), "session"],
            cwd=self.ws,
            env=env,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
            input="exit\n",
        )
        self.assertEqual(c.returncode, 2)
        self.assertIn("interactive_required", c.stdout)

    def test_no_automatic_elevation_for_mcp_or_project_data(self):
        from aiwb.mcp import definitions

        names = [d["name"] for d in definitions()]
        for dangerous in [
            "workbench_allow",
            "workbench_shell",
            "workbench_session",
            "workbench_elevate",
            "workbench_disable_uac",
        ]:
            self.assertNotIn(dangerous, names)

    def test_console_dispatch_cannot_run_arbitrary_shell_or_change_grants(self):
        self.assertTrue((ROOT / "aiwb/local_session.py").exists())
        from aiwb.local_session import interact

        for raw in [
            "cmd /c ping",
            "powershell",
            "allow trusted",
            "mcp",
            "session",
            "run abc.unknown {}",
            "flow ..\\outside.json",
        ]:
            with self.subTest(raw=raw), self.assertRaises(WorkError):
                interact(self.r, raw)
        self.assertFalse(self.store.grants(self.ws))
        result = interact(self.r, "describe flower.paint")
        self.assertEqual(result["id"], "flower.paint")
        self.assertFalse(interact(self.r, "permissions")["persistent_admin"])

    def test_declining_never_reopens_prompt(self):
        self.assertTrue((ROOT / "aiwb/local_session.py").exists())
        from aiwb.local_session import decide

        self.assertEqual(decide("nt", True, False, False), "request")
        self.assertEqual(decide("nt", True, True, False), "inherit")
        self.assertEqual(decide("nt", True, False, True), "inherit")
        self.assertEqual(decide("nt", False, False, False), "deny")
        self.assertEqual(decide("posix", True, False, False), "inherit")
