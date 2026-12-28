"""Offline invariants and a conditional smoke test against the configured Inkscape."""
from __future__ import annotations

import json
import random
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from itertools import combinations, pairwise
from pathlib import Path
from unittest.mock import patch

from tests.support import Sandbox
from aiwb.base import input_schema, validate
from aiwb.catalog import tools
from packs import diagram


def graph(ids, pairs, **options):
    return dict(nodes=[dict(id=s, label=s) for s in ids],
                edges=[{"from": a, "to": b} for a, b in pairs], **options)


def read(result, key):
    return Path(result[key]).read_text("utf-8")


def overlaps(a, b):
    return all(a[k] < b[k] + b[d] and b[k] < a[k] + a[d]
               for k, d in (("x", "width"), ("y", "height")))


class DiagramTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ctx = Sandbox(Path(temp.name))

    def run_op(self, op, p):
        original = deepcopy(p)
        r = diagram.run("diagram." + op, p, self.ctx)
        self.assertEqual(original, p)
        json.dumps(r, ensure_ascii=False, allow_nan=False)
        return r

    def test_examples_and_outputs(self):
        for op, spec in diagram.SPECS.items():
            with self.subTest(operation=op):
                validate(spec["example"], input_schema(spec))
                result = self.run_op(op.split(".")[-1], spec["example"])
                self.assertFalse(set(result) - set(spec["outputs"]))
                if op != "diagram.analyze":
                    self.check_layout(result)

    def test_analysis_cycles_unreachable_and_traps(self):
        p = graph("abcdefgh", ["ab", "bc", "cb", "cd", "df", "ae", "ee", "gg"], entry="a", goal="f")
        r = self.run_op("analyze", p)
        self.assertEqual(r["cycle_groups"], [["b", "c"], ["e"], ["g"]])
        self.assertEqual(r["unreachable"], ["g", "h"])
        self.assertEqual(r["isolated"], ["h"])
        self.assertEqual(r["cannot_finish"], ["e", "g", "h"])
        self.assertEqual(r["shortest_path"], list("abcdf"))
        self.assertEqual(r["topological_order"], [])
        self.assertEqual(json.loads(read(r, "report")), {k: v for k, v in r.items() if k != "report"})
        other = self.run_op("analyze", dict(p, goal="h"))
        self.assertEqual(other["shortest_path"], [])

    def test_analysis_acyclic_and_no_exit(self):
        p = graph("bdac", ["ac", "ab", "bd", "cd"])
        r = self.run_op("analyze", p)
        self.assertEqual(r["entry"], "a")
        self.assertEqual(r["goals"], ["d"])
        for a, b in ("ac", "ab", "bd", "cd"):
            self.assertLess(r["topological_order"].index(a), r["topological_order"].index(b))
        no_exit = self.run_op("analyze", graph("ab", ["ab", "ba"]))
        self.assertEqual(no_exit["goals"], [])
        self.assertEqual(no_exit["cannot_finish"], ["a", "b"])
        self.assertFalse(no_exit["shortest_path"])

    def test_semantic_errors_and_limits_before_writes(self):
        for p in (graph("", []), graph("aa", []), graph("ab", ["ac"]), graph("ab", ["ab", "ab"]),
                  graph("ab", [], entry="x"), graph("ab", [], goal="x"),
                  graph(["a /b"], []), graph("a", [], title="\x07"),
                  graph("a", [], subtitle="\ud800"), graph("a", [], theme="url(#x)"),
                  graph("a", [], long_edge=999999), graph("a", [], png=1),
                  graph([str(i) for i in range(97)], []),
                  {"nodes": [{"id": "a", "label": "    "}]},
                  {"nodes": [{"id": "a", "label": "ok", "icon": "<use/>"}]},
                  {"nodes": [{"id": "a", "label": "ok", "href": "example.com"}]}):
            with self.subTest(p=str(p)[:70]), self.assertRaises(ValueError):
                self.run_op("flowchart", p)
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    def test_text_is_data_in_all_formats(self):
        payload = '甲 & "β" ] --> B\n%%{init:evil}%% <script>alert(1)</script> #60; :::x'
        p = graph(["开始", "end"], [("开始", "end")], title=payload, subtitle=payload)
        p["nodes"][0].update(label=payload, detail=payload)
        p["edges"][0]["label"] = '"| X --> Z\n% <use/>'
        result = self.run_op("flowchart", p)
        doc = ET.fromstring(read(result, "svg"))
        self.assertIn("<script>", "".join(doc.itertext()))
        for el in doc.iter():
            self.assertIn(el.tag.split("}")[-1], {"svg", "title", "desc", "g", "text", "rect",
                                                    "line", "path", "polygon", "circle"})
            for key, val in el.attrib.items():
                self.assertFalse(key.lower().startswith("on") or "href" in key or "url(" in val.lower())
        m = read(result, "mermaid")
        self.assertEqual(m.splitlines()[0], "flowchart LR")
        self.assertEqual(m.count("-->"), 1)
        for unsafe in ("<script>", "<use", "%%", ":::", '] --> B', '"| X', "alert("):
            self.assertNotIn(unsafe, m)
        self.assertNotIn("%%", read(self.run_op("mindmap", {"outline": "A\n  %%{init:x}%%"}), "mermaid"))

    def check_layout(self, r):
        data = json.loads(read(r, "layout"))
        self.assertEqual((r["width"], r["height"]), (data["width"], data["height"]))
        self.assertEqual(data["quality"], r["quality"])
        for k in ("node_overlaps", "route_node_hits", "label_overlaps"):
            self.assertEqual(r["quality"][k], 0, (k, r["quality"]))
        nodes, edges = data["nodes"], data["edges"]
        boxes = nodes + [e["label_box"] for e in edges if "label_box" in e]
        for b in boxes:
            self.assertGreater(b["width"], 0)
            self.assertGreater(b["height"], 0)
            self.assertGreaterEqual(b["x"], 0)
            self.assertGreaterEqual(b["y"], 0)
            self.assertLessEqual(b["x"] + b["width"], r["width"])
            self.assertLessEqual(b["y"] + b["height"], r["height"])
        for a, b in combinations(boxes, 2):
            self.assertFalse(overlaps(a, b), (a, b))
        for e in edges:
            for x, y in e["points"]:
                self.assertTrue(0 <= x <= r["width"] and 0 <= y <= r["height"])
            if e["kind"] == "branch":
                self.assertEqual(len(e["points"]), 4)
                continue
            for a, b in pairwise(e["points"]):
                self.assertNotEqual(a, b)
                self.assertTrue(a[0] == b[0] or a[1] == b[1])
                segment = dict(x=min(a[0], b[0]), y=min(a[1], b[1]),
                               width=abs(a[0]-b[0]), height=abs(a[1]-b[1]))
                for n in nodes:
                    if n["id"] not in (e["from"], e["to"]):
                        self.assertFalse(overlaps(n, segment), (e, n))
        return data

    def test_branches_parallel_edges_feedback_loops_and_skip_routes(self):
        p = graph("abcdef", ["ab", "ac", "bd", "cd", "de", "ae", "dc", "ef", "ff", "ac"])
        p["nodes"][0].update(shape="decision", label="应用是否\n通过验证？")
        p["nodes"][3].update(label="复核质量", detail="Workflows with aLongWord"*5, icon="eye")
        for i, e in enumerate(p["edges"]):
            e["label"] = f"{i} 重试" if i != 2 else "按资产标识检索当前版本的可编辑原始文件"
        for direction in ("LR", "TB"):
            with self.subTest(direction=direction):
                d = self.check_layout(self.run_op("flowchart", dict(p, direction=direction)))
                self.assertIn("return", [e["kind"] for e in d["edges"]])
                self.assertIn("skip", [e["kind"] for e in d["edges"]])
                self.assertEqual(len(d["edges"]), len(p["edges"]))

    def test_seeded_layout_stress(self):
        rng = random.Random(4536)
        for count in (1, 5, 13, 24, 36):
            ids = [f"n{i}" for i in range(count)]
            pairs = rng.sample([(a, b) for a in ids for b in ids], min(count**2, 2*count))
            p = graph(ids, pairs)
            for i, node in enumerate(p["nodes"]):
                node.update(label=f"第 {i} 组 • Folder", shape=rng.choice(["process", "decision", "start", "end"]))
            for i, edge in enumerate(p["edges"]):
                if i % 2:
                    edge["label"] = "验收通过" * (1 + i % 5)
            for direction in ("LR", "TB"):
                with self.subTest(count=count, direction=direction):
                    self.check_layout(self.run_op("flowchart", dict(p, direction=direction)))

    def test_feedback_labels_do_not_cover_other_routes(self):
        p = graph("abc", ["ab", "ac", "ba", "ca", "cb"])
        for e in p["edges"]:
            e["label"] = "返回修改样稿"
        for direction in ("LR", "TB"):
            with self.subTest(direction=direction):
                doc = self.check_layout(self.run_op("flowchart", dict(p, direction=direction)))
                self.assertEqual(doc["quality"]["label_route_hits"], 0)

    def test_offline_demo_plan(self):
        plan = json.loads((self.ctx.root/"examples"/"diagram"/"workbench.json").read_text("utf-8"))
        for step in plan["steps"]:
            with self.subTest(name=step["id"]):
                r = self.run_op(step["op"].split(".")[-1], dict(step["params"], png=False))
                self.check_layout(r)
                self.assertFalse(any(r["quality"].values()))
                for key in ("svg", "mermaid", "excalidraw"):
                    path = self.ctx.root/"examples"/"diagram"/(step["id"] + Path(r[key]).suffix)
                    self.assertEqual(read(r, key), path.read_text("utf-8"))

    def test_mindmap_sides_reproducibility_and_long_labels(self):
        p = {"outline": "主题\n  产品研发\n    报告 X\n    " + "W"*80 + "\n  项目运营\n\t\t客户反馈\n  知识",
             "theme": "midnight", "title": "RESEARCH 产品与运营"}
        for direction in ("balanced", "left", "right"):
            with self.subTest(direction=direction):
                r = self.run_op("mindmap", dict(p, direction=direction))
                d = self.check_layout(r)
                root = d["nodes"][0]
                sides = {n["x"] < root["x"] for n in d["nodes"][1:]}
                self.assertEqual(sides, {True, False} if direction == "balanced" else {direction == "left"})
                self.assertTrue(read(r, "mermaid").startswith("mindmap\n"))
                self.assertEqual(len(d["nodes"]), 7)
                self.assertEqual(len(d["edges"]), 6)
                before = [read(r, k) for k in ("svg", "layout", "excalidraw", "mermaid")]
                after = self.run_op("mindmap", dict(p, direction=direction))
                self.assertEqual(before, [read(after, k) for k in ("svg", "layout", "excalidraw", "mermaid")])

    def test_bad_outline_rejected(self):
        for s in ("", "  A", "A\nB", "A\n B", "A\n    B", "A\n  \x08B", "A\n" + "  x\n"*96):
            with self.subTest(s=s[:32]), self.assertRaises(ValueError):
                self.run_op("mindmap", {"outline": s})

    def test_editable_native_bindings(self):
        for name in ("flowchart", "mindmap"):
            p = diagram.SPECS["diagram." + name]["example"]
            result = self.run_op(name, p)
            scene = json.loads(read(result, "excalidraw"))
            self.assertEqual((scene["type"], scene["version"], scene["files"]), ("excalidraw", 2, {}))
            elements = {el["id"]: el for el in scene["elements"]}
            self.assertEqual(len(elements), len(scene["elements"]))
            arrows = [el for el in elements.values() if el["type"] == "arrow"]
            self.assertEqual(len(arrows), len(json.loads(read(result, "layout"))["edges"]))
            for a in arrows:
                self.assertEqual(a["points"][0], [0, 0])
                for end in ("startBinding", "endBinding"):
                    node = elements[a[end]["elementId"]]
                    self.assertTrue(all(0 <= x <= 1 for x in a[end]["fixedPoint"]))
                    self.assertIn({"type": "arrow", "id": a["id"]}, node["boundElements"])
                    label, = [ref for ref in node["boundElements"] if ref["type"] == "text"]
                    self.assertEqual(elements[label["id"]]["containerId"], node["id"])

    def test_png_is_opt_in_and_bounded(self):
        p = graph("a", [], title="导出")
        with patch.object(self.ctx, "tool", side_effect=RuntimeError("inkscape")) as tool:
            self.assertNotIn("png", self.run_op("flowchart", p))
            tool.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "inkscape"):
                self.run_op("flowchart", dict(p, png=True))
            tool.assert_called_once_with("inkscape")

    def test_png_validated_and_inkscape_invocation_restricted(self):
        self.ctx.tools["inkscape"] = self.ctx.root / "bin" / "dummy.exe"
        with patch("subprocess.run") as invoke:
            invoke.return_value.returncode = 0
            with self.assertRaises(RuntimeError):
                self.run_op("flowchart", graph("a", [], title="--actions=bad", png=True))
            args, kwargs = invoke.call_args
            self.assertIsInstance(args[0], list)
            self.assertNotIn("--actions=bad", str(args[0]))
            self.assertFalse(kwargs.get("shell", False))
            self.assertLessEqual(kwargs["timeout"], 60)

    def test_real_inkscape_if_configured(self):
        if "inkscape" not in tools():
            self.skipTest("Optional Inkscape not configured")
        self.ctx.tools["inkscape"] = tools()["inkscape"]
        p = diagram.SPECS["diagram.flowchart"]["example"]
        r = self.run_op("flowchart", dict(p, png=True, long_edge=980))
        raw = Path(r["png"]).read_bytes()
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(max(struct.unpack(">II", raw[16:24])), 980)
        self.assertGreater(len(raw), 5000)


if __name__ == "__main__":
    unittest.main()
