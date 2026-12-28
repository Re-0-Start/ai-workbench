"""Quality is a prerequisite. Lower resource use must never silently weaken a deliverable."""

import json, sys, os, hashlib, tempfile, unittest, subprocess, importlib
from pathlib import Path
from unittest.mock import patch
from tests.support import ROOT
from aiwb.state import Store
from aiwb.engine import Runner
from aiwb.catalog import registry
from aiwb.base import WorkError, read_json, hashfile
from aiwb import mcp, recipes, review

ORDER = ["quality", "quota", "elapsed_ms", "tools", "complexity"]


class PolicyCoverage(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ws = Path(td.name) / "task"
        self.ws.mkdir()
        self.store = Store(self.ws.parent / "records")
        self.r = Runner(self.ws, store=self.store)
        self.asset = self.ws / "private-quotation-718.txt"
        self.asset.write_bytes(b"abc")
        self.sha = hashlib.sha256(b"abc").hexdigest()
        self.check = {"src": self.asset.name, "expected": self.sha}
        self.assertTrue((ROOT / "aiwb/planning.py").is_file(), "preflight quality layer missing")
        self.pl = importlib.import_module("aiwb.planning")

    def cmd(self, *args, ok=True, stdin=None):
        result = subprocess.run(
            [sys.executable, "-B", "-I", str(ROOT / "wb.py"), *args],
            input=stdin,
            cwd=self.ws,
            capture_output=True,
            encoding="utf-8",
            env=dict(os.environ, AIWB_HOME=str(self.store.home)),
            timeout=35,
        )
        self.assertEqual(result.returncode, 0 if ok else 2, (result.stdout + result.stderr)[:800])
        return json.loads(result.stdout)

    def test_registry_preflight_does_not_invoke_tool_or_contact_sources(self):
        ops = registry()[0]
        for op, (spec, mod) in ops.items():
            with self.subTest(op=op), patch.object(mod, "run", side_effect=AssertionError("executed")):
                report = self.pl.preview(self.r, op=op, params=spec["example"])
                self.assertEqual(report["priority"], ORDER)
                self.assertFalse(report["executed"])
                goal = report["steps"][0]
                self.assertTrue(goal["target"] and goal["check"] and goal["improve"])
                self.assertIn("forecast", goal)
                self.assertIsNone(report["cost"]["host_tokens"])
                if spec.get("network") or spec.get("trusted_input"):
                    self.assertFalse(report["ready"])
        self.assertFalse(self.r.out_root.exists())
        self.assertFalse(self.store.stats())

    def test_preflight_is_persisted_earlier_than_pack_execution(self):
        op = "defense.checksum"
        spec, module = registry()[0][op]
        execute = module.run
        observed = []

        def inspect(name, p, ctx):
            doc = read_json(ctx.output.parent / "quality-plan.json")
            self.assertEqual(doc["priority"], ORDER)
            self.assertFalse(doc["executed"])
            self.assertEqual(doc["steps"][0]["op"], op)
            self.assertFalse((ctx.output.parent / "receipt.json").exists())
            observed.append(doc)
            return execute(name, p, ctx)

        with patch.object(module, "run", side_effect=inspect):
            actual = self.r.run(op, self.check)
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0]["steps"][0]["history"]["samples"], 0)
        self.assertNotIn(self.asset.name, json.dumps(observed))
        self.assertNotIn(self.sha, json.dumps(observed))
        receipt = read_json(actual["receipt"])
        self.assertEqual(receipt["resources"]["module_calls"], 1)
        self.assertEqual(receipt["steps"][0]["evidence"], "checked")
        self.assertEqual(actual["resources"]["module_calls"], 1)
        self.assertTrue(Path(actual["plan_file"]).is_file())

    def test_observations_are_quality_evidence_not_just_command_success(self):
        op = "defense.checksum"
        a = self.r.run(op, self.check)
        b = self.r.run(op, {**self.check, "expected": "0" * 64})
        self.assertTrue(b["ok"])
        self.assertEqual(b["quality_status"], "fail")
        out = self.cmd("plan", op, "--json", json.dumps(self.check))
        sample = out["steps"][0]["history"]
        self.assertEqual((sample["samples"], sample["checked"], sample["failed"]), (2, 1, 1))
        self.assertIsNotNone(sample["median_ms"])
        self.assertEqual(out["steps"][0]["forecast"], "review")
        self.assertIn("checksum_mismatch", str(out["steps"]))
        self.assertNotIn(self.asset.name, str(out))
        self.assertNotIn(self.sha, str(out))
        self.assertNotIn(self.asset.name.encode(), self.store.db.read_bytes())
        self.assertNotIn(self.sha.encode(), self.store.db.read_bytes())
        self.assertIn("quality_plan", self.cmd("describe", op))
        self.assertIsNone(out["cost"]["host_tokens"])
        self.cmd("usage", a["run_id"], "--host-tokens", "750")
        self.cmd("usage", a["run_id"], "--host-tokens", "750")
        measured = self.cmd("efficiency", op)["observed"]
        self.assertEqual(measured["reported_runs"], 1)
        self.assertEqual(measured["reported_host_tokens"], 750)
        self.assertEqual(measured["unmetered_runs"], 1)
        self.cmd("usage", "fake", "--host-tokens", "1", ok=False)
        self.cmd("usage", a["run_id"], "--host-tokens", "-1", ok=False)

    def test_static_workflow_reuses_exact_duplicates_not_quality_checks(self):
        params = {"size": 256, "petals": 8, "seed": 42}
        steps = [{"op": "flower.paint", "id": i, "params": params} for i in ["a", "b"]]
        steps.extend([{"op": "defense.checksum", "id": i, "params": self.check} for i in ["c", "d"]])
        forecast = self.pl.preview(self.r, steps=steps)
        self.assertEqual(forecast["cost"]["steps"], 4)
        self.assertEqual(forecast["cost"]["tools"], 2)
        self.assertEqual(forecast["cost"]["possible_reuse"], 1)
        flow = self.r.flow({"steps": steps})
        self.assertEqual(flow["resources"]["module_calls"], 3)
        self.assertEqual(flow["resources"]["reused"], 1)
        a, b, c, d = flow["steps"]
        p1, p2 = Path(a["result"]["image"]), Path(b["result"]["image"])
        self.assertNotEqual(p1, p2)
        self.assertEqual(hashfile(p1), hashfile(p2))
        self.assertNotEqual(p1.stat().st_ino, p2.stat().st_ino)
        self.assertEqual(b["reused_from"], 1)
        stats = self.cmd("efficiency", "flower.paint")["observed"]
        self.assertEqual((stats["executions"], stats["reused"]), (1, 1))
        strict = Runner(self.ws, store=self.store, adaptive=False)
        result = strict.flow({"steps": steps[:2]})
        self.assertEqual(result["resources"]["module_calls"], 2)
        self.assertEqual(result["resources"]["reused"], 0)
        steps[1]["params"] = {**params, "seed": 43}
        self.assertEqual(self.r.flow({"steps": steps[:2]})["resources"]["reused"], 0)

    def test_output_change_prevents_reuse_and_failed_plan_preserves_existing_errors(self):
        rows = [{"op": "flower.paint", "id": s, "params": {"size": 256}} for s in ("a", "b")]
        rows.insert(1, {"op": "defense.checksum", "id": "x", "params": self.check})
        module = registry()[0]["defense.checksum"][1]
        original = module.run

        def alter(op, p, ctx):
            png = next(ctx.output.parent.glob("01-a/*.png"))
            png.write_bytes(b"changed")
            return original(op, p, ctx)

        with patch.object(module, "run", side_effect=alter):
            out = self.r.flow({"steps": rows})
        self.assertEqual(out["resources"]["reused"], 0)
        self.assertTrue(Path(out["steps"][2]["result"]["image"]).read_bytes().startswith(b"\x89PNG"))
        with self.assertRaises(WorkError) as denied:
            self.r.run("search.web", {"query": "abc", "network": True})
        self.assertEqual(denied.exception.code, "consent_required")
        self.assertEqual(denied.exception.context["planning"]["state"], "blocked")
        self.assertNotIn("abc", json.dumps(denied.exception.context["planning"]))

    def test_no_repeated_network_or_quality_weakening_on_compare(self):
        with patch(
            "packs.search.run", return_value={"status": "partial", "results": [], "count": 0, "sources": []}
        ) as external:
            run = Runner(self.ws, store=self.store, grants=["network"])
            args = {"query": "private never persist phrase", "network": True}
            out = run.flow({"steps": [{"id": s, "op": "search.web", "params": args} for s in ("a", "b")]})
            self.assertEqual(external.call_count, 2)
            self.assertNotIn("private never persist phrase", Path(out["plan_file"]).read_text("utf8"))
            self.assertEqual(out["resources"]["reused"], 0)
        result = review.compare(self.r, "qr", {"text": "PRIVATE QR CONTENT 129"}, timeout=25)
        self.assertTrue(Path(result["plan_file"]).is_file())
        self.assertNotIn("PRIVATE QR CONTENT", Path(result["plan_file"]).read_text("utf8"))
        self.assertEqual(result["status"], "awaiting_human")
        self.assertFalse(self.store.choices())

    def test_preflight_handles_unknowns_instead_of_making_a_silent_tradeoff(self):
        plan = self.cmd("plan", "search.web", "--json", json.dumps({"query": "question", "network": True}))
        self.assertFalse(plan["ready"])
        self.assertIn("network", plan["steps"][0]["scopes"])
        self.assertEqual(plan["cost"]["network_steps"], 1)
        self.assertIsNone(plan["cost"]["elapsed_ms"])
        self.assertFalse(self.r.out_root.exists())
        invalid = self.cmd("plan", "flower.paint", "--json", '{"size":42}')
        self.assertFalse(invalid["ready"])
        self.assertIn("param_range", str(invalid["steps"][0]["blockers"]))
        self.assertEqual(self.cmd("issues")["items"], [])

    def test_compact_mode_keeps_full_results_and_quality_signals_addressable(self):
        params = {"task": "做一份精简计划", "model": "unknown", "max_chars": 4096}
        result = self.cmd("run", "prompt.compose", "--json", json.dumps(params), "--compact")
        self.assertTrue(result["compact"])
        self.assertTrue(result["quality_status"] in ("warn", "info"))
        full = read_json(result["result_file"])
        self.assertIn("result", full)
        self.assertEqual(result["run_id"], full["run_id"])
        self.assertLess(
            len(json.dumps(result, ensure_ascii=False)), len(json.dumps(full, ensure_ascii=False))
        )
        self.assertIn("generic_profile", json.dumps(result))
        self.assertTrue(Path(full["receipt"]).is_file())

    def test_cli_mcp_and_recipe_preview(self):
        definition = read_json(ROOT / "examples/recipes/checksum.json")
        values = read_json(ROOT / "examples/recipes/checksum.values.json")
        (self.ws / "abc.txt").write_bytes(b"abc")
        recipes.save_recipe(self.r, "proof", definition, values)
        before = self.store.stats()
        out = self.cmd("plan", "--recipe", "proof", "--json", json.dumps(values))
        self.assertEqual(out["steps"][0]["op"], "defense.checksum")
        self.assertEqual(self.store.stats(), before)
        self.assertIn("plan_file", recipes.run_recipe(self.r, "proof", values))
        client = mcp.Session(self.r)
        client.legacy = "2025-11-25"

        def invoke(name, **args):
            data = client.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "workbench_" + name, "arguments": args},
                }
            )
            self.assertIn("result", data, str(data)[:300])
            return data["result"]["structuredContent"]

        self.assertEqual(invoke("plan", op="game.level_generate")["priority"], ORDER)
        self.assertIn("quality_plan", invoke("describe", op="game.level_check"))
        self.assertTrue(invoke("run", op="defense.checksum", params=self.check)["result"]["matched"])
        candidate = [
            dict(id="safe", quality=98, quota=50, elapsed_ms=80, tools=2, complexity=3, meets=True),
            dict(id="cheap", quality=96, quota=1, elapsed_ms=2, tools=1, complexity=1, meets=True),
        ]
        out = invoke("plan", candidates=candidate)
        self.assertEqual(out["comparison"]["selected"], "safe")
        self.assertFalse(out["executed"])
        self.assertFalse(invoke("plan", op="unknown.fake")["ok"])
        self.assertNotIn("workbench_execute_shell", [t["name"] for t in mcp.definitions()])
