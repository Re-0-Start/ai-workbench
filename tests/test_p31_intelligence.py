"""Offline regression cases for local search, prompt fitting, graphs and formatter diffs."""
import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from tests.support import Sandbox
from packs import comfy, prompt, quality, search


class OfflineIntelligence(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.ctx = Sandbox(Path(tmp))

    def test_local_ranking_stable_ties_and_per_term_weights(self):
        doc = self.ctx.workspace / "notes.txt"
        doc.write_text("\n\n".join(["ORBIT cloud"] * 64), encoding="utf8")
        snapshot = search.run("search.index", {"files": [doc.name]}, self.ctx)
        self.assertEqual(snapshot["passages"], 64)
        doc.write_text("changed", encoding="utf8")
        params = {"query": "orbit cloud", "index": snapshot["index"], "limit": 3}
        with patch.object(search.math, "log1p", wraps=math.log1p) as weights:
            hit = search.run("search.local", params, self.ctx)
            self.assertEqual(weights.call_count, 2)
        self.assertEqual(hit["sources"][0]["count"], 64)
        self.assertEqual([r["citation"] for r in hit["results"]],
                         ["notes.txt#L1", "notes.txt#L3", "notes.txt#L5"])
        expected = round(2 * math.log1p(0.5 / 64.5) * 1.6, 8)
        self.assertEqual([r["score"] for r in hit["results"]], [expected] * 3)
        self.assertEqual([r["rank"] for r in hit["results"]], [1, 2, 3])
        empty = search.run("search.local", {**params, "query": "missing"}, self.ctx)
        self.assertEqual((empty["count"], empty["status"]), (0, "empty"))

    def test_prompt_untruncated_prefix_is_serialized_once(self):
        text = "alpha Ω 你好" * 100
        with patch.object(prompt, "_line", wraps=prompt._line) as serial:
            result = prompt.run("prompt.compare", {
                "task": "Inspect", "context": text, "models": ["claude", "gemini"], "max_chars": 32000,
            }, self.ctx)
        chunks = [c.args[0]["untrusted_context"] for c in serial.call_args_list
                  if isinstance(c.args[0], dict) and "untrusted_context" in c.args[0]]
        self.assertEqual([part for part in chunks if part], [text])
        self.assertEqual(result["context"], {"supplied": len(text), "used": len(text), "truncated": False})

    def test_prompt_exact_budget_and_one_character_short(self):
        context = '雪<&\n"🌊' * 128
        params = dict(task="Summarize", model="claude", context=context)
        full = prompt.run("prompt.compose", {**params, "max_chars": 32000}, self.ctx)
        limit = full["characters"]
        for budget, used in ((limit, len(context)), (limit - 1, len(context) - 1)):
            with self.subTest(budget=budget):
                result = prompt.run("prompt.compose", {**params, "max_chars": budget}, self.ctx)
                body = Path(result["prompt"]).read_text(encoding="utf8")
                self.assertLessEqual(len(body), budget)
                data = json.loads(ET.fromstring(body).find("data").text)
                self.assertEqual(data["untrusted_context"], context[:used])
                self.assertEqual(data["truncated"], used != len(context))
                self.assertEqual(result["context"]["used"], used)

    def test_variants_keep_parameters_and_metadata_independent(self):
        original = comfy.run("comfy.build", {"checkpoint": "demo.safetensors",
                                             "positive": "source", "seed": 41}, self.ctx)
        graph = json.loads(Path(original["graph"]).read_bytes())
        graph["3"]["_meta"] = {"title": "Sampler"}
        source = self.ctx.workspace / "base.json"
        source.write_text(json.dumps(graph), encoding="utf8")
        saved = source.read_bytes()
        sweep = {"src": source.name, "seed_count": 2, "grid": {"positive": ["east", "west"], "cfg": [4, 8]}}
        result = comfy.run("comfy.variants", sweep, self.ctx)
        rows = json.loads(Path(result["manifest"]).read_bytes())["variants"]
        self.assertEqual(result["count"], 8)
        self.assertEqual(len(rows), 8)
        for i, (row, filename) in enumerate(zip(rows, result["graphs"], strict=True)):
            raw = Path(filename).read_bytes()
            self.assertEqual(row["sha256"], hashlib.sha256(raw).hexdigest())
            expected = json.loads(saved)
            expected["6"]["inputs"]["text"] = ["east", "west"][i // 4]
            expected["3"]["inputs"].update(seed=41 + (i // 2) % 2, cfg=[4, 8][i % 2])
            expected["9"]["inputs"]["filename_prefix"] = f"AIWB_{i + 1:03d}"
            self.assertEqual(json.loads(raw), expected)
        self.assertEqual(source.read_bytes(), saved)
        artifacts = {p.name: p.read_bytes() for p in self.ctx.output.iterdir()}
        with self.assertRaises(ValueError):
            comfy.run("comfy.variants", {**sweep, "grid": {"positive": ["valid", " "]}}, self.ctx)
        self.assertEqual(artifacts, {p.name: p.read_bytes() for p in self.ctx.output.iterdir()})

    def test_noop_formatter_emits_empty_diff_without_splitting(self):
        source = "\ufefffirst\r\nsecond\r\n"
        changed = quality._formatted(self.ctx, source, "first\r\nnew\r\n", ".py")
        self.assertTrue(changed["changed"])
        self.assertIn(b"+new", Path(changed["diff"]).read_bytes())
        with patch.object(quality, "_patch_lines", side_effect=AssertionError("unexpected diff work")):
            stable = quality._formatted(self.ctx, source, source[1:], ".py")
        self.assertEqual(Path(stable["formatted"]).read_bytes(), source.encode("utf8"))
        self.assertEqual(Path(stable["diff"]).read_bytes(), b"")
        self.assertEqual((stable["changed"], stable["added_lines"], stable["removed_lines"]), (False, 0, 0))
