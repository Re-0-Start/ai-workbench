import unittest, tempfile, subprocess, json, os, sys
from pathlib import Path
from tests.support import ROOT
from aiwb.state import Store


def request(i, method, **kwargs):
    return {"jsonrpc": "2.0", "method": method, "id": i, "params": kwargs}


class MCP(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / "aiwb/mcp.py").is_file(), "MCP transport not implemented")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.db = Store(self.work / "state")
        (self.work / "one.txt").write_bytes(b"abc")
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-I", str(ROOT / "wb.py"), "mcp", "--workspace", str(self.work)],
            cwd=self.work,
            env=dict(os.environ, AIWB_HOME=str(self.db.home)),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.proc.stdin.close()
        self.proc.wait(timeout=4)
        self.proc.stdout.close()
        self.proc.stderr.close()

    def send(self, payload, wait=True):
        b = (
            payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        ) + b"\n"
        self.proc.stdin.write(b)
        self.proc.stdin.flush()
        if wait:
            line = self.proc.stdout.readline()
            self.assertTrue(line, "server exited before returning JSON")
            return json.loads(line)

    def init(self):
        response = self.send(
            request(
                1,
                "initialize",
                protocolVersion="2025-11-25",
                capabilities={},
                clientInfo={"name": "local", "version": "1"},
            )
        )
        self.assertEqual(response["result"]["protocolVersion"], "2025-11-25")
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"}, False)

    def tool(self, idx, name, **kwargs):
        return self.send(request(idx, "tools/call", name="workbench_" + name, arguments=kwargs))["result"]

    def test_legacy_interop_find_describe_execute(self):
        self.init()
        tools = self.send(request(2, "tools/list"))["result"]["tools"]
        labels = [x["name"] for x in tools]
        compact = {t["name"]: t["inputSchema"]["properties"]["compact"]["description"] for t in tools if "compact" in t["inputSchema"]["properties"]}
        self.assertTrue({"workbench_run", "workbench_flow", "workbench_best"} <= set(compact))
        self.assertTrue(all("may return the full result" in d and "not a privacy filter" in d for d in compact.values()))
        self.assertTrue(all("full local JSON" in d for d in compact.values()))
        self.assertIn("workbench_find", labels)
        self.assertIn("workbench_run", labels)
        self.assertNotIn("workbench_allow", labels)
        self.assertNotIn("workbench_choose", labels)
        self.assertLess(len(tools), 20)
        find = self.tool(3, "find", query="画朵花", limit=3)
        self.assertFalse(find["isError"])
        self.assertIn("flower.paint", find["content"][0]["text"])
        d = self.tool(4, "describe", op="defense.checksum")
        self.assertIn("inputSchema", json.loads(d["content"][0]["text"]))
        v = self.tool(
            5,
            "run",
            op="defense.checksum",
            params={
                "src": "one.txt",
                "expected": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            },
        )
        self.assertTrue(json.loads(v["content"][0]["text"])["result"]["matched"])
        denied = self.tool(6, "run", op="search.web", params={"query": "test", "network": True})
        self.assertTrue(denied["isError"])
        self.assertIn("consent_required", denied["content"][0]["text"])
        untrusted = self.tool(7, "run", op="webqa.browser", params={}, trusted=True)
        self.assertTrue(untrusted["isError"])

    def test_compact_flow_over_mcp(self):
        self.init()
        steps = [dict(id=s, op="prompt.compose", params={"model": "local", "task": "private idea"}) for s in ("a", "b")]
        response = self.tool(2, "flow", steps=steps, compact=True)
        self.assertFalse(response["isError"])
        raw = response["content"][0]["text"]
        short = json.loads(raw)
        self.assertTrue(short["compact"])
        self.assertNotIn("private idea", raw)
        self.assertLess(len(raw.encode("utf-8")), short["full_bytes"])
        full = json.loads(Path(short["result_file"]).read_text(encoding="utf-8"))
        self.assertEqual(full["run_id"], short["run_id"])
        self.assertEqual(len(full["steps"]), 2)
        self.assertEqual(full["steps"][0]["op"], "prompt.compose")

    def test_modern_and_invalid_protocol_version(self):
        meta = {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        result = self.send(request(1, "server/discover", _meta=meta))["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertIn("2026-07-28", result["supportedVersions"])
        self.assertIn("tools", result["capabilities"])
        resp = self.send(
            request(2, "tools/call", _meta=meta, name="workbench_recall", arguments={"query": "abc"})
        )
        self.assertEqual(resp["result"]["resultType"], "complete")
        self.assertFalse(resp["result"]["isError"])
        meta["io.modelcontextprotocol/protocolVersion"] = "1900-01-01"
        self.assertEqual(self.send(request(3, "tools/list", _meta=meta))["error"]["code"], -32022)

    def test_bad_json_notification_and_bad_method_do_not_poison_stream(self):
        self.assertEqual(self.send(b"{bad")["error"]["code"], -32700)
        self.assertEqual(self.send([])["error"]["code"], -32600)
        self.init()
        self.send({"jsonrpc": "2.0", "method": "notifications/cancelled"}, False)
        self.assertEqual(self.send(request(3, "cannot_run"))["error"]["code"], -32601)
        self.assertEqual(self.send(request(4, "ping"))["id"], 4)
        self.assertEqual(
            self.send(request(5, "tools/call", name="workbench_unknown", arguments={}))["error"]["code"],
            -32602,
        )

    def test_revoke_during_session(self):
        self.db.authorize(self.work, "trusted", True)
        self.init()
        self.assertIn("trusted", self.tool(2, "status")["content"][0]["text"])
        self.db.authorize(self.work, "trusted", False)
        self.assertIn(
            "consent_required", self.tool(3, "run", op="webqa.browser", params={})["content"][0]["text"]
        )
