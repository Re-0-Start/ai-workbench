"""Offline directed-graph checks, layered flowcharts and balanced outline maps."""
from __future__ import annotations

from collections import defaultdict, deque
from itertools import combinations, pairwise
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET

__all__ = ["SPECS", "run"]


# Paths are authored on a 24-unit grid. Inputs only select a key, never supply markup.
_ICONS = {
    "file": "M6 3H14L19 8V21H5V3Z M14 3V8H19 M9 12H15 M9 16H14",
    "search": "M17 10A7 7 0 1 1 3 10A7 7 0 1 1 17 10 M15 15L21 21",
    "layers": "M2 7L12 2L22 7L12 12Z M2 12L12 17L22 12 M2 17L12 22L22 17",
    "edit": "M4 16L16 4Q18 2 20 4T20 8L8 20L3 21Z M14 6L18 10 M13 21H21",
    "box": "M3 7L12 2L21 7V17L12 22L3 17Z M3 7L12 12L21 7 M12 12V22 M8 4.5L17 9.5",
    "eye": "M2 12Q12 -3 22 12Q12 27 2 12Z M15 12A3 3 0 1 1 9 12A3 3 0 1 1 15 12",
    "chart": "M3 3V21H22 M7 16V12 M13 16V6 M19 16V9",
    "check": "M3 12L9 18L21 5",
    "play": "M6 3L21 12L6 21Z",
    "folder": "M2 5H10L12 8H22V20H2Z M2 11H22",
    "spark": "M11 3Q11 12 2 12Q11 12 11 21Q11 12 20 12Q11 12 11 3Z M19 2V8 M16 5H22",
    "code": "M7 6L2 12L7 18 M17 6L22 12L17 18 M14 3L10 21",
}

_ID = {"type": "string", "minLength": 1, "maxLength": 48,
       "pattern": r"^[a-zA-Z0-9_\u3400-\u9fff][a-zA-Z0-9_.\u3400-\u9fff-]*$",
       "description": "节点标识，可用中文、英文字母、数字和下划线，首位之外也可用点或短横线"}
_TONES = ["ink", "teal", "blue", "amber", "plum", "coral", "green"]
_GRAPH = {
    "nodes": {"type": "array", "minItems": 1, "maxItems": 96, "items": {
        "type": "object", "required": ["id", "label"], "additionalProperties": False,
        "properties": {
            "id": _ID, "label": {"type": "string", "minLength": 1, "maxLength": 96},
            "detail": {"type": "string", "maxLength": 144, "description": "节点下方的补充文字"},
            "shape": {"type": "string", "enum": ["process", "start", "end", "decision"]},
            "tone": {"type": "string", "enum": _TONES},
            "icon": {"type": "string", "enum": list(_ICONS), "description": "SVG 与 PNG 中的线条图标"},
        }}},
    "edges": {"type": "array", "maxItems": 180, "default": [], "items": {
        "type": "object", "required": ["from", "to"], "additionalProperties": False,
        "properties": {
            "from": _ID, "to": _ID, "label": {"type": "string", "maxLength": 36},
            "dashed": {"type": "boolean", "description": "回边默认用虚线，其余用实线"},
        }}},
    "entry": {**_ID, "description": "起点 ID。默认选第一个 start、入度为零的节点或首节点"},
    "goal": {**_ID, "description": "目标 ID。省略时优先使用全部 end，未标注 end 时使用全部出度为零的节点"},
}
_DRAW = {
    "title": {"type": "string", "maxLength": 96},
    "subtitle": {"type": "string", "maxLength": 180},
    "kicker": {"type": "string", "maxLength": 60, "description": "可选标题上方的栏目名"},
    "theme": {"type": "string", "enum": ["paper", "midnight", "mono"], "default": "paper"},
    "png": {"type": "boolean", "default": False,
            "description": "同时用本机 Inkscape 输出 PNG。其余格式仅需 Python"},
    "long_edge": {"type": "integer", "minimum": 320, "maximum": 4096, "default": 2048,
                  "description": "PNG 的长边像素数，SVG 保持矢量"},
}
_FILES = ["svg", "mermaid", "excalidraw", "layout", "width", "height", "analysis", "quality", "png", "png_size"]
_EXAMPLE = {
    "title": "AI 工作台交付流程", "nodes": [
        {"id": "brief", "label": "明确需求", "shape": "start"},
        {"id": "draft", "label": "制作初稿", "icon": "edit", "detail": "保留可编辑源文件"},
        {"id": "review", "label": "通过复核？", "shape": "decision"},
        {"id": "ship", "label": "打包交付", "shape": "end", "icon": "check"}],
    "edges": [{"from": "brief", "to": "draft"}, {"from": "draft", "to": "review"},
              {"from": "review", "to": "ship", "label": "通过"},
              {"from": "review", "to": "draft", "label": "修改"}],
}
SPECS = {
    "diagram.analyze": {
        "summary": "检查流程图的回路、不可达节点、死路与最短路径 / directed graph analysis",
        "engine": "Python · SCC + BFS + topological sort",
        "tags": ["流程检查", "状态机", "工作流", "拓扑排序", "循环依赖", "可达性", "DAG", "cycles"],
        "inputs": _GRAPH, "required": ["nodes"], "requires": [],
        "outputs": ["report", "entry", "goals", "sources", "sinks", "isolated", "unreachable", "cannot_finish",
                    "shortest_path", "cycle_groups", "topological_order", "node_count", "edge_count"],
        "example": {k: _EXAMPLE[k] for k in ("nodes", "edges")},
    },
    "diagram.flowchart": {
        "summary": "自动排版流程图、分支与反馈连线，导出可编辑源文件 / editable flowchart",
        "engine": "Python · SVG + Excalidraw + Mermaid · optional Inkscape",
        "tags": ["画流程图", "架构图", "有向图", "工作流", "矢量图", "流程设计", "流程图制作", "自动布线",
                 "SVG", "PNG", "Excalidraw", "Mermaid", "diagram", "workflow"],
        "inputs": {**_GRAPH, **_DRAW, "direction": {"type": "string", "enum": ["LR", "TB"], "default": "LR",
                                                   "description": "从左到右 LR 或从上到下 TB"}},
        "required": ["nodes"], "requires": [], "outputs": _FILES, "example": _EXAMPLE,
    },
    "diagram.mindmap": {
        "summary": "缩进大纲转双侧或单侧思维导图，可编辑分支 / outline to mind map",
        "engine": "Python · SVG + Excalidraw + Mermaid · optional Inkscape",
        "tags": ["思维导图", "脑图", "树状图", "知识梳理", "组织结构", "大纲", "SVG", "PNG", "Excalidraw",
                 "Mermaid", "mindmap", "mind map", "tree"],
        "inputs": {**_DRAW,
                   "outline": {"type": "string", "minLength": 1, "maxLength": 16384,
                               "description": "一行一个主题，单一根节点，每层缩进两个空格或一个制表符。最多 96 个节点"},
                   "direction": {"type": "string", "enum": ["balanced", "left", "right"], "default": "balanced"}},
        "required": ["outline"], "requires": [], "outputs": _FILES,
        "example": {"outline": "AI 工作台\n  设计\n    矢量图\n    动画\n  开发\n    代码\n    测试\n  交付\n    归档\n    预览"},
    },
}


def _text(value):
    # Exclude invalid XML characters, bidi overrides and non-printable line separators.
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff\u202a-\u202e\u2066-\u2069]", value):
        raise ValueError("图中文字含不可显示的控制字符。")
    return "\n".join(" ".join(s.split()) for s in value.splitlines() if s.strip())


def _outline(value):
    _text(value)
    nodes, edges, stack = [], [], []
    for number, line in enumerate(value.splitlines(), 1):
        if not line.strip():
            continue
        line = line.expandtabs(2)
        indent = len(line) - len(line.lstrip(" "))
        depth = indent // 2
        if indent % 2 or depth > len(stack) or (nodes and not depth) or depth > 24:
            raise ValueError(f"大纲第 {number} 行缩进无效。仅允许一个根，每层两个空格，最多 24 层子主题。")
        label = _text(line)
        if len(label) > 96 or len(nodes) >= 96:
            raise ValueError("最多 96 个主题，每个主题最多 96 字。")
        key = f"n{len(nodes)}"
        nodes.append({"id": key, "label": label, "rank": depth})
        del stack[depth:]
        if depth:
            edges.append({"from": stack[-1], "to": key})
        stack.append(key)
    if not nodes:
        raise ValueError("请填写大纲。")
    return nodes, edges


def _graph(p, mind):
    if mind:
        nodes, edges = _outline(p["outline"])
    else:
        nodes, edges = p["nodes"], p.get("edges", [])
    items, links, seen = {}, [], set()
    for n in nodes:
        name, label = n["id"], _text(n["label"])
        if name in items or not label or name != _text(name):
            raise ValueError("节点 ID 必须唯一，标签不能为空。")
        shape = n.get("shape", "process")
        default = {"start": "ink", "end": "teal", "decision": "amber"}.get(shape, "blue")
        items[name] = {**n, "label": label, "detail": _text(n.get("detail", "")), "shape": shape,
                       "tone": n.get("tone", default)}
    for field in ("entry", "goal"):
        if field in p and p[field] not in items:
            raise ValueError(f"{field} 必须对应已有节点。")
    for i, e in enumerate(edges):
        label = _text(e.get("label", ""))
        a, b = e["from"], e["to"]
        if a not in items or b not in items:
            raise ValueError(f"第 {i+1} 条边引用了不存在的节点。")
        if (a, b, label) in seen:
            raise ValueError("同一对节点之间的平行边需使用不同标签。")
        seen.add((a, b, label))
        links.append({**e, "label": label})
    return items, links


def _walk(graph, starts):
    previous = {s: None for s in starts}
    queue = deque(previous)
    while queue:
        node = queue.popleft()
        for child in graph[node]:
            if child not in previous:
                previous[child] = node
                queue.append(child)
    return previous


def _analysis(nodes, edges, p):
    # The same DFS provides feedback edges for layout and finish times for SCCs.
    forward, reverse = ({k: [] for k in nodes} for _ in range(2))
    for e in edges:
        a, b = e["from"], e["to"]
        forward[a].append(b)
        reverse[b].append(a)
    sources = [n for n in nodes if not reverse[n]]
    sinks = [n for n in nodes if not forward[n]]
    starts = [n for n in nodes if nodes[n]["shape"] == "start"]
    ends = [n for n in nodes if nodes[n]["shape"] == "end"]
    entry = p.get("entry", (starts or sources or list(nodes))[0])
    goals = [p["goal"]] if "goal" in p else (ends or sinks)
    reached = _walk(forward, [entry])
    finishable = _walk(reverse, goals)
    target = next((n for n in reached if n in goals), None)
    path = []
    while target is not None:
        path.append(target)
        target = reached[target]

    state, order, back = {}, [], set()

    def visit(n):
        state[n] = 1
        for child in forward[n]:
            if child not in state:
                visit(child)
            elif state[child] == 1:
                back.add((n, child))
        state[n] = 2
        order.append(n)

    for n in [entry, *sources, *nodes]:
        if n not in state:
            visit(n)
    order.reverse()
    assigned, cycles = set(), []
    index = {v: i for i, v in enumerate(nodes)}
    for n in order:
        if n in assigned:
            continue
        group, stack = [], [n]
        assigned.add(n)
        while stack:
            v = stack.pop()
            group.append(v)
            for parent in reverse[v]:
                if parent not in assigned:
                    assigned.add(parent)
                    stack.append(parent)
        if len(group) > 1 or n in forward[n]:
            cycles.append(sorted(group, key=index.get))
    cycles.sort(key=lambda g: index[g[0]])
    report = {"node_count": len(nodes), "edge_count": len(edges), "entry": entry, "goals": goals,
              "sources": sources, "sinks": sinks, "isolated": [n for n in sources if n in sinks],
              "unreachable": [n for n in nodes if n not in reached],
              "cannot_finish": [n for n in nodes if n not in finishable],
              "cycle_groups": cycles, "shortest_path": path[::-1], "topological_order": [] if cycles else order}
    return report, order, back, forward


def _em(c):
    # Conservative deterministic advance estimates, including full-width CJK.
    if unicodedata.combining(c):
        return 0
    if unicodedata.east_asian_width(c) in ("W", "F") or c in "MW@%&":
        return 1.04
    if c in " ilI|:;.,'!":
        return .36
    if c in "frtj-()[]":
        return .48
    if c in "mw" or c.isupper() or ord(c) > 127:
        return .86
    return .65


def _measure(text, size):
    return math.ceil(sum(_em(c) for c in text) * size)


def _wrap(text, size, limit):
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for token in re.findall(r"[A-Za-z0-9_.-]+|.", paragraph):
            if line and _measure(line + token, size) > limit and token not in "，。？！、；）】":
                lines.append(line.rstrip())
                line = ""
            for c in token:
                if line and _measure(line + c, size) > limit and c not in "，。？！、；）】":
                    lines.append(line.rstrip())
                    line = ""
                if line or c != " ":
                    line += c
        if line:
            lines.append(line.rstrip())
    return lines


def _size_nodes(nodes, mind):
    for n in nodes.values():
        rank = n.get("rank", 0)
        diamond = n["shape"] == "decision"
        icon = 44 if "icon" in n else 0
        size = (23 if rank == 0 else 19 if rank == 1 else 17) if mind else 19
        lines = _wrap(n["label"], size, 170 if diamond else 218)
        notes = _wrap(n["detail"], 14, 160 if diamond else 218)
        width = max([_measure(line, size) for line in lines] + [_measure(line, 14) for line in notes]) + icon
        height = len(lines) * (size + 7) + (len(notes) * 20 + 5 if notes else 0)
        if diamond:
            w, h = max(160, 2*width + 38), max(108, 2*height + 34)
        elif mind:
            w, h = max(110, width + (60 if not rank else 40)), height + (42 if not rank else 28)
        else:
            pad = 56 if n["shape"] != "process" else 44
            w, h = max(144, width + pad), max(72, height + 32)
        n.update(width=math.ceil(w / 4)*4, height=math.ceil(h / 4)*4, lines=lines, notes=notes, size=size)


def _box(cx, cy, w, h):
    return {"x": cx-w/2, "y": cy-h/2, "width": w, "height": h}


def _tree(nodes, edges, children, direction):
    root = next(iter(nodes))
    gap = 22
    span = {}
    for k in reversed(nodes):
        group = children[k]
        span[k] = max(nodes[k]["height"], sum(span[c] for c in group) + gap*(len(group)-1))
    limbs = children[root]
    cut = len(limbs) if direction == "left" else 0
    if direction == "balanced" and len(limbs) > 1:
        # Consecutive branches stay in outline order on each side of the root.
        weights = [span[k]+gap for k in limbs]
        cut = min(range(1, len(limbs)), key=lambda i: abs(2*sum(weights[:i])-sum(weights)))
    tones = ["teal", "blue", "plum", "coral", "green", "amber"]
    nodes[root].update(x=-nodes[root]["width"]/2, y=-nodes[root]["height"]/2, tone="ink")
    paths = {}

    def place(parent, group, side):
        u = nodes[parent]
        y = u["y"] + u["height"]/2
        x = u["x"] + (u["width"] if side > 0 else 0)
        cursor = y - (sum(span[k] for k in group) + gap*(len(group)-1))/2
        for k in group:
            child = nodes[k]
            cy = cursor + span[k]/2
            left = x + side*(96 if parent == root else 68)
            child.update(x=left - (child["width"] if side < 0 else 0), y=cy-child["height"]/2,
                         tone=tones[limbs.index(k) % len(tones)] if parent == root else u["tone"])
            mid = (x+left)/2
            paths[k] = [[x, y], [mid, y], [mid, cy], [left, cy]]
            place(k, children[k], side)
            cursor += span[k] + gap

    place(root, limbs[:cut], -1)
    place(root, limbs[cut:], 1)
    for e in edges:
        e.update(kind="branch", tone=nodes[e["to"]]["tone"], points=paths[e["to"]], dashed=False)


def _layers(nodes, edges, order, back, across):
    predecessors, successors = defaultdict(list), defaultdict(list)
    degree = defaultdict(int)
    for e in edges:
        a, b = e["from"], e["to"]
        degree[a, 1] += 1
        degree[b, -1] += 1
        if (a, b) not in back:
            predecessors[b].append(a)
            successors[a].append(b)
    for k in order:
        nodes[k]["rank"] = max((nodes[v]["rank"] + 1 for v in predecessors[k]), default=0)
    layers = [[] for _ in range(max(n["rank"] for n in nodes.values())+1)]
    for k, n in nodes.items():
        layers[n["rank"]].append(k)
        n[across] = max(n[across], 36 + 10*max(degree[k, 1], degree[k, -1]))
    for group in layers:
        peers = [nodes[k] for k in group if nodes[k]["shape"] == "process"]
        for dim in ("width", "height"):
            longest = max((n[dim] for n in peers), default=0)
            if all(longest <= n[dim]*1.25 for n in peers):
                for n in peers:
                    n[dim] = longest
    positions = {}

    def align(group, neighbors):
        # Stable barycentric ordering followed by minimum-separation projection.
        targets = {}
        for k in group:
            prior = [positions[v] for v in neighbors.get(k, []) if v in positions]
            targets[k] = sum(prior)/len(prior) if prior else positions.get(k, 0)
        group.sort(key=targets.get)
        offsets, blocks, cursor = {}, [], 0
        for k in group:
            offsets[k] = cursor + nodes[k][across]/2
            cursor += nodes[k][across] + 38
            blocks.append((targets[k]-offsets[k], 1))
            while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
                (right, nr), (left, nl) = blocks.pop(), blocks.pop()
                blocks.append(((right*nr + left*nl)/(nr+nl), nr+nl))
        shifts = (v for v, count in blocks for _ in range(count))
        for k, shift in zip(group, shifts):
            positions[k] = round(shift + offsets[k])

    for group in layers:
        align(group, {})
    for _ in range(3):
        for group in layers[1:]:
            align(group, predecessors)
        for group in layers[-2::-1]:
            align(group, successors)
    return layers, positions


def _channel_layout(requests, interior):
    """Fit non-overlapping transverse intervals on a shared track in a layer gap."""
    tracks = []
    for priority, key, lo, hi, width in sorted(requests):
        for track in tracks:
            if all(hi+9 < start or end+9 < lo for start, end in track["ranges"]):
                break
        else:
            track = {"width": 0, "ranges": [], "keys": []}
            tracks.append(track)
        track["width"] = max(width, track["width"])
        track["ranges"].append((lo, hi))
        track["keys"].append(key)
    total = sum(t["width"] for t in tracks)
    gap = max(88 if interior else 0, total + 44 if tracks else 0)
    cursor, offsets = (gap-total)/2, {}
    for t in tracks:
        for key in t["keys"]:
            offsets[key] = cursor + t["width"]/2
        cursor += t["width"]
    return gap, offsets


def _clean_path(points):
    result = []
    for p in points:
        if result and result[-1] == p:
            continue
        if len(result) > 1 and any(result[-2][i] == result[-1][i] == p[i] for i in (0, 1)):
            result.pop()
        result.append(p)
    return result


def _flow(nodes, edges, order, back, direction):
    # Work in local coordinates (u along flow, v across) for both orientations.
    horizontal = direction == "LR"
    along, across = ("width", "height") if horizontal else ("height", "width")

    def xy(u, v):
        return [u, v] if horizontal else [v, u]

    layers, v = _layers(nodes, edges, order, back, across)
    borders = {s: max(s*v[k]+n[across]/2 for k, n in nodes.items()) for s in (-1, 1)}
    outside = dict(borders)
    slots, direct, outer, seen, taken = defaultdict(list), {}, {}, set(), set()
    for i, e in enumerate(edges):
        a, b = e["from"], e["to"]
        diff = nodes[b]["rank"] - nodes[a]["rank"]
        if e["label"]:
            lines = _wrap(e["label"], 14, 144)
            e["label_box"] = {"lines": lines, "width": max(_measure(line, 14) for line in lines)+24,
                              "height": 18*len(lines)+12}
        e.setdefault("dashed", (a, b) in back)
        if diff == 1 and (a, b) not in seen:
            e.update(kind="forward", tone="ink")
            slots[a, 1].append((v[b], i))
            slots[b, -1].append((v[a], i))
            seen.add((a, b))
            continue
        e.update(kind="return" if diff <= 0 else "skip", tone="coral" if diff <= 0 else "ink")
        # Skip, feedback and parallel edges travel beyond the outermost node extent.
        def visible(k, s):
            group = layers[nodes[k]["rank"]]
            return group[-1 if s > 0 else 0] == k and (k, s) not in taken and a != b

        def cost(s):
            return 2*outside[s] - s*(v[a]+v[b]) - 60*(visible(a, s)+visible(b, s))

        side = min((1, -1), key=cost)
        reserve = e.get("label_box", {}).get(across, 8)
        outer[i] = side*(outside[side] + 34 + reserve/2)
        outside[side] += reserve + 34
        for k, end in ((a, 1), (b, -1)):
            if visible(k, side):
                direct[i, end] = side
                taken.add((k, side))
            else:
                slots[k, end].append((outer[i], i))

    # Fan ports out across a face. Diamond ports intersect the sloping boundary.
    ports = {}
    for (k, end), group in slots.items():
        n = nodes[k]
        pitch = min(20, (n[across]-34)/max(1, len(group)-1))
        for j, (_, i) in enumerate(sorted(group)):
            dv = round(pitch*(j-(len(group)-1)/2), 2)
            radius = n[along]/2
            if n["shape"] == "decision":
                radius *= 1-2*abs(dv)/n[across]
            elif n["shape"] in ("start", "end"):
                r = min(34, n["height"]/2, n["width"]/2)
                cut = max(0, abs(dv) - n[across]/2 + r)
                radius -= r - math.sqrt(max(0, r*r - cut*cut))
            ports[i, end] = end*(radius + (2 if end == 1 else 5)), v[k]+dv
    requests = defaultdict(list)
    for i, e in enumerate(edges):
        a, b = e["from"], e["to"]
        if i in outer:
            for k, end in ((a, 1), (b, -1)):
                if (i, end) not in direct:
                    gap = nodes[k]["rank"] - (end == -1)
                    lo, hi = sorted((outer[i], ports[i, end][1]))
                    requests[gap].append((-end*1e6, (i, end), lo, hi, 16))
            continue
        lo, hi = sorted((ports[i, 1][1], ports[i, -1][1]))
        center = (lo+hi)/2
        label = e.get("label_box", {})
        half = label.get(across, 0)/2
        priority = (hi-lo) * (1 if len(slots[b, -1]) > len(slots[a, 1]) else -1)
        requests[nodes[a]["rank"]].append((priority, (i, 0), min(lo, center-half),
                                           max(hi, center+half), 16 + label.get(along, 0)))
    tracks, u, cursor = {}, {}, 0
    for rank in range(-1, len(layers)):
        if rank >= 0:
            layer = layers[rank]
            extent = max(nodes[k][along] for k in layer)
            for k in layer:
                u[k] = cursor + extent/2
                n = nodes[k]
                n.update(_box(*xy(u[k], v[k]), n["width"], n["height"]))
            cursor += extent
        gap, offsets = _channel_layout(requests[rank], 0 <= rank < len(layers)-1)
        tracks.update({key: cursor+pos for key, pos in offsets.items()})
        cursor += gap

    for i, e in enumerate(edges):
        a, b = e["from"], e["to"]
        if i in outer:
            stems = []
            for k, end in ((a, 1), (b, -1)):
                if (i, end) in direct:
                    side = direct[i, end]
                    start = v[k] + side*(nodes[k][across]/2 + (2 if end == 1 else 5))
                    stems.append([xy(u[k], start), xy(u[k], outer[i])])
                else:
                    du, height = ports[i, end]
                    channel = tracks[i, end]
                    stems.append([xy(u[k]+du, height), xy(channel, height), xy(channel, outer[i])])
            points = stems[0] + stems[1][::-1]
            cx, cy = [(x+y)/2 for x, y in zip(stems[0][-1], stems[1][-1])]
        else:
            (au, av), (bu, bv) = ports[i, 1], ports[i, -1]
            col = tracks[i, 0]
            points = [xy(u[a]+au, av), xy(col, av), xy(col, bv), xy(u[b]+bu, bv)]
            cx, cy = xy(col, (av+bv)/2)
        e["points"] = _clean_path(points)
        if label := e.get("label_box"):
            label.update(_box(cx, cy, label["width"], label["height"]))
    _settle_labels(nodes, edges)


def _intersects(a, b):
    return all(a[k] < b[k] + b[d] and b[k] < a[k] + a[d]
               for k, d in (("x", "width"), ("y", "height")))


def _segment(a, b):
    return dict(x=min(a[0], b[0]), y=min(a[1], b[1]), width=abs(a[0]-b[0]), height=abs(a[1]-b[1]))


def _settle_labels(nodes, edges):
    """Move an obstructing label to the nearest free interval on its own wire."""
    wires = [(i, _segment(a, b)) for i, e in enumerate(edges) for a, b in pairwise(e["points"])]
    labels = [(i, e["label_box"]) for i, e in enumerate(edges) if "label_box" in e]
    for i, label in labels:
        if not any(i != j and _intersects(label, box) for j, box in wires):
            continue
        static = [*nodes.values(), *(b for j, b in labels if j != i), *(b for j, b in wires if j != i)]
        best = math.inf
        for a, b in pairwise(edges[i]["points"]):
            axis, dim, normal, depth = ("x", "width", "y", "height") if a[1] == b[1] else ("y", "height", "x", "width")
            segment = _segment(a, b)
            radius, half = label[dim]/2, label[depth]/2
            start, stop = segment[axis]+radius+11, segment[axis]+segment[dim]-radius-11
            if stop < start:
                continue
            target = label[axis]+radius
            line = segment[normal]
            blocked = sorted((s[axis]-radius-5, s[axis]+s[dim]+radius+5) for s in static
                             if line+half+5 > s[normal] and line-half-5 < s[normal]+s[depth])
            for left, right in [*blocked, (stop, stop)]:
                if start <= min(left, stop):
                    center = max(start, min(left, stop, target))
                    cost = (center-target)**2 + (line-label[normal]-half)**2
                    if cost < best:
                        best = cost
                        position = {axis: center-radius, normal: line-half}
                start = max(start, right)
                if start > stop:
                    break
        if math.isfinite(best):
            label.update(position)


def _quality(nodes, edges):
    labels = [(i, e["label_box"]) for i, e in enumerate(edges) if "label_box" in e]
    counts = {
        "node_overlaps": sum(_intersects(a, b) for a, b in combinations(nodes, 2)),
        "label_overlaps": (sum(_intersects(a, b) for (_, a), (_, b) in combinations(labels, 2))
                           + sum(_intersects(a, n) for _, a in labels for n in nodes)),
        "route_node_hits": 0, "label_route_hits": 0, "crossings": 0,
    }
    segments = []
    for i, e in enumerate(edges):
        # The cubic lies inside its four-point hull, contained in an empty branch gap.
        pairs = [(e["points"][0], e["points"][-1])] if e["kind"] == "branch" else pairwise(e["points"])
        for a, b in pairs:
            box = _segment(a, b)
            counts["route_node_hits"] += sum(_intersects(n, box) for n in nodes if n["id"] not in (e["from"], e["to"]))
            counts["label_route_hits"] += sum(_intersects(label, box) for j, label in labels if j != i)
            if e["kind"] != "branch":
                segments.append((i, box))
    counts["crossings"] = sum(_intersects(a, b) for (i, a), (j, b) in combinations(segments, 2)
                              if i != j and bool(a["width"]) != bool(b["width"]))
    return counts


def _frame(nodes, edges, p, mind, direction):
    boxes = list(nodes.values()) + [e["label_box"] for e in edges if "label_box" in e]
    points = [pt for e in edges for pt in e["points"]]
    xs = [k for b in boxes for k in (b["x"], b["x"]+b["width"])] + [x for x, y in points]
    ys = [k for b in boxes for k in (b["y"], b["y"]+b["height"])] + [y for x, y in points]
    span = max(xs)-min(xs)
    margin, header = 48, []
    y = margin-4
    required = span
    for role, size in (("kicker", 14), ("title", 34), ("subtitle", 17)):
        text = _text(p.get(role, ""))
        if not text:
            continue
        if header:
            y += 7
        for line in _wrap(text, size, max(520, span-48)):
            width = _measure(line, size)
            x = margin + (32 if role == "kicker" else 0)
            header.append({"role": role, "text": line, "size": size, "width": width, "x": x, "y": y})
            y += size+9
            required = max(required, width+x-margin)
    offset = y + 62 if header else margin
    width = math.ceil(required+2*margin)
    height = math.ceil(max(ys)-min(ys)+offset+margin)
    dx, dy = (width-span)/2-min(xs), offset-min(ys)
    for b in boxes:
        b.update(x=b["x"]+dx, y=b["y"]+dy)
    for pt in points:
        pt[0], pt[1] = round(pt[0]+dx, 3), round(pt[1]+dy, 3)
    return {"version": 1, "kind": "mindmap" if mind else "flowchart", "direction": direction,
            "theme": p.get("theme", "paper"), "width": width, "height": height, "header": header,
            "nodes": list(nodes.values()), "edges": edges, "quality": _quality(list(nodes.values()), edges)}


_PALETTES = {
    "paper": ["#F7F9FC", "#FFFFFF", "#162E46", "#50647B", "#63788B",
              "#173652", "#00786D", "#205ABC", "#985607", "#7445A8", "#B73C46", "#397331"],
    "midnight": ["#0E1928", "#192A3E", "#F0F7FF", "#B4C7DA", "#93A9C3",
                 "#DDEAF7", "#56DBCB", "#84B6FF", "#FFBC6A", "#C5A4FF", "#FF9496", "#9EDC8B"],
    "mono": ["#FFFFFF", "#FFFFFF", "#171717", "#404040", "#3D3D3D"] + ["#1E1E1E"]*7,
}


def _mix(a, b, ratio):
    return "#" + "".join(f"{round(int(a[i:i+2], 16)*(1-ratio)+int(b[i:i+2], 16)*ratio):02X}" for i in (1, 3, 5))


def _paint(n, theme, colors, mind):
    accent = colors[n["tone"]]
    strong = (mind and not n["rank"]) or n["shape"] in ("start", "end")
    if strong:
        return accent, accent, colors["base"] if theme == "midnight" else "#FFFFFF"
    filled = n["shape"] == "decision" or (mind and n["rank"] == 1)
    fill = _mix(colors["surface"], accent, .10 if filled else 0)
    edge = _mix(colors["surface"], accent, .8 if filled or theme == "mono" else .36)
    return fill, edge, colors["text"]


def _wire(e, colors):
    return colors["line"] if e["kind"] in ("forward", "skip") else colors[e["tone"]]


def _element(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(v) for key, v in attrs.items()})


def _type(parent, x, cy, text, size, color, weight=400, anchor="middle"):
    el = _element(parent, "text", x=x, y=round(cy + size*.345, 2), fill=color, text_anchor=anchor,
                  font_size=size, font_weight=weight)
    el.text = text


def _near(a, b, length):
    d = max(.001, math.dist(a, b))
    return [round(t+(s-t)*length/d, 3) for t, s in zip(a, b)]


def _draw_wire(parent, e, colors, major):
    pts = e["points"]
    color = _wire(e, colors)
    width = (3.6 if major else 2.5) if e["kind"] == "branch" else 2.35

    def pair(pt):
        return f"{pt[0]},{pt[1]}"

    path = ["M" + pair(pts[0])]
    if e["kind"] == "branch":
        path.append("C" + " ".join(pair(pt) for pt in pts[1:]))
    else:
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            r = min(12, math.dist(a, b)/2, math.dist(b, c)/2)
            path.append(f"L{pair(_near(b, a, r))} Q{pair(b)} {pair(_near(b, c, r))}")
        x, y = pts[-1]
        bx, by = _near(pts[-1], pts[-2], 10)
        sx, sy = (y-by)*.51, (bx-x)*.51
        _element(parent, "polygon", fill=color, points=f"{x},{y} {bx+sx},{by+sy} {bx-sx},{by-sy}")
        path.append("L" + pair(_near(pts[-1], pts[-2], 7)))
    attrs = {"stroke_dasharray": "7 6"} if e["dashed"] else {}
    _element(parent, "path", d=" ".join(path), fill="none", stroke=color, stroke_width=width, **attrs)


def _draw_node(parent, n, theme, colors, mind):
    x, y, w, h = (n[k] for k in ("x", "y", "width", "height"))
    cx, cy = x+w/2, y+h/2
    fill, edge, ink = _paint(n, theme, colors, mind)
    accent = colors[n["tone"]]
    dark = n["shape"] in ("start", "end")
    if n["shape"] == "decision":
        _element(parent, "polygon", points=f"{cx},{y} {x+w},{cy} {cx},{y+h} {x},{cy}",
                 fill=fill, stroke=edge, stroke_width=2)
    else:
        r = min(34, w/2, h/2) if dark else 14
        _element(parent, "rect", x=x, y=y, width=w, height=h, rx=r, stroke=edge,
                 stroke_width=1.6, fill=fill)
    size, lines, notes = n["size"], n["lines"], n["notes"]
    step = size+7
    height = step*len(lines) + (20*len(notes)+5 if notes else 0)
    pos = cy - height/2
    align = "middle"
    if "icon" in n:
        text_width = max([_measure(line, size) for line in lines] + [_measure(line, 14) for line in notes])
        ix = x+38 if n["shape"] == "process" else cx - (44+text_width)/2 + 16
        if not dark:
            _element(parent, "rect", x=ix-17, y=cy-17, width=34, height=34, rx=10,
                     fill=_mix(colors["surface"], accent, .12))
        _element(parent, "path", d=_ICONS[n["icon"]], transform=f"translate({ix-12} {cy-12})",
                 stroke=ink if dark else accent, stroke_width=1.9, fill="none")
        cx, align = ix+28, "start"
    for line in lines:
        _type(parent, cx, pos+step/2, line, size, ink, 700 if not mind or n["rank"] < 2 else 500, align)
        pos += step
    for line in notes:
        _type(parent, cx, pos+15, line, 14, ink if dark else colors["muted"], 400, align)
        pos += 20


def _svg(doc, colors):
    w, h, head = doc["width"], doc["height"], doc["header"]
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(w), "height": str(h),
                             "viewBox": f"0 0 {w} {h}", "role": "img", "aria-labelledby": "name description",
                             "font-family": "Segoe UI, Microsoft YaHei, Noto Sans SC, sans-serif",
                             "stroke-linecap": "round", "stroke-linejoin": "round"})
    _element(root, "title", id="name").text = " ".join(b["text"] for b in head) or doc["nodes"][0]["label"]
    names = {n["id"]: n["label"] for n in doc["nodes"]}
    _element(root, "desc", id="description").text = "\n".join(
        f"{names[e['from']]} → {names[e['to']]} {e['label']}" for e in doc["edges"])
    _element(root, "rect", width=w, height=h, fill=colors["base"])
    if head:
        group = _element(root, "g", id="heading")
        for row in head:
            role, x, size = row["role"], row["x"], row["size"]
            y = row["y"] + (size+9)/2
            if role == "kicker":
                _element(group, "rect", x=x-32, y=y-2, rx=2, width=22, height=4, fill=colors["teal"])
            color = {"kicker": "teal", "title": "text", "subtitle": "muted"}[role]
            _type(group, x, y, row["text"], size, colors[color], 400 if role == "subtitle" else 700, "start")
        bottom = head[-1]["y"] + head[-1]["size"] + 29
        _element(group, "line", x1=48, x2=w-48, y1=bottom, y2=bottom,
                 stroke=_mix(colors["base"], colors["muted"], .30), stroke_width=1)
    wires = _element(root, "g", id="connectors")
    labels = _element(root, "g", id="annotations")
    for i, e in enumerate(doc["edges"]):
        _draw_wire(_element(wires, "g", id=f"wire-{i}"), e, colors, e["from"] == doc["nodes"][0]["id"])
        if b := e.get("label_box"):
            x, y, bw, bh = (b[k] for k in ("x", "y", "width", "height"))
            color = colors["coral"] if e["kind"] == "return" else colors["muted"]
            _element(labels, "rect", x=x, y=y, width=bw, height=bh, rx=10, fill=colors["surface"],
                     stroke=_mix(colors["surface"], color, .35))
            for j, line in enumerate(b["lines"]):
                _type(labels, x+bw/2, y+15+18*j, line, 14, color, 600)
    shapes = _element(root, "g", id="topics")
    for i, n in enumerate(doc["nodes"]):
        _draw_node(_element(shapes, "g", id=f"node-{i}"), n, doc["theme"], colors, doc["kind"] == "mindmap")
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode") + "\n"


def _literal(label):
    # Numeric entities keep delimiters, directives, HTML and Markdown out of the grammar.
    return "".join(c if c.isalnum() or c in " ，。！？、·" else f"#{ord(c)};"
                   for c in " ".join(label.split()))


def _mermaid(doc):
    mind = doc["kind"] == "mindmap"
    lines = ["mindmap" if mind else "flowchart " + doc["direction"]]
    names = {n["id"]: f"n{i}" for i, n in enumerate(doc["nodes"])}
    for n in doc["nodes"]:
        key = names[n["id"]]
        label = _literal(n["label"] + (" · "+n["detail"] if n["detail"] else ""))
        if mind:
            wrapped = f"(({label}))" if n["rank"] == 0 else f"({label})"
            lines.append("  "*(n["rank"]+1) + key + wrapped)
        else:
            left, right = {"start": ("([", "])"), "end": ("([", "])"), "decision": ("{", "}")}.get(
                n["shape"], ("[", "]"))
            lines.append(f'  {key}{left}"{label}"{right}')
    if not mind:
        for e in doc["edges"]:
            op = "-.->" if e["dashed"] else "-->"
            label = f'|"{_literal(e["label"])}"|' if e["label"] else ""
            lines.append(f'  {names[e["from"]]} {op}{label} {names[e["to"]]}')
    return "\n".join(lines) + "\n"


def _curve_sample(pts):
    # Native line segments remain individually editable without an embedded SVG.
    path = []
    for i in range(9):
        t = i/8
        weights = [(1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t*t, t**3]
        path.append([round(sum(w*c for w, c in zip(weights, dim)), 3) for dim in zip(*pts)])
    return path


def _scene(doc, colors):
    elements = []
    ids = {n["id"]: f"node{i}" for i, n in enumerate(doc["nodes"])}
    nodes = {n["id"]: n for n in doc["nodes"]}
    bound = defaultdict(list)
    mind = doc["kind"] == "mindmap"

    def add(key, kind, x, y, width, height, color, **props):
        seq = len(elements)+1
        elements.append({"id": key, "type": kind, "x": x, "y": y, "width": width, "height": height,
                         "angle": 0, "strokeColor": color, "backgroundColor": "transparent", "fillStyle": "solid",
                         "strokeWidth": 2, "strokeStyle": "solid", "roughness": 0, "opacity": 100,
                         "groupIds": [], "frameId": None, "roundness": None, "seed": seq*673,
                         "version": 1, "versionNonce": seq*1249, "isDeleted": False, "boundElements": [],
                         "updated": 0, "created": None, "link": None, "locked": False, **props})

    def text(key, lines, cx, cy, size, color, parent=None, original=None):
        width = max(_measure(s, size) for s in lines)
        height = len(lines)*size*1.25
        label = "\n".join(lines)
        add(key, "text", cx-width/2, cy-height/2, width, height, color, strokeWidth=1,
            text=label, originalText=original or label, fontSize=size, fontFamily=2, textAlign="center",
            verticalAlign="middle", lineHeight=1.25, autoResize=True, containerId=parent)

    def binding(key, pt):
        n = nodes[key]
        ratio = [round(min(1, max(0, (val - n[axis])/n[dim])), 5)
                 for val, axis, dim in zip(pt, ("x", "y"), ("width", "height"))]
        return {"elementId": ids[key], "fixedPoint": ratio, "mode": "orbit", "focus": 0, "gap": 4}

    for i, row in enumerate(doc["header"]):
        color = {"kicker": "teal", "title": "text", "subtitle": "muted"}[row["role"]]
        text(f"head{i}", [row["text"]], row["x"] + row["width"]/2,
             row["y"] + (row["size"]+9)/2, row["size"], colors[color])
    for i, e in enumerate(doc["edges"]):
        key, tag = f"edge{i}", f"tag{i}"
        pts = _curve_sample(e["points"]) if mind else e["points"]
        x, y = pts[0]
        w, h = [max(dim)-min(dim) for dim in zip(*pts)]
        a, b = e["from"], e["to"]
        for k in dict.fromkeys((a, b)):
            bound[k].append({"type": "arrow", "id": key})
        label = e.get("label_box")
        add(key, "arrow", x, y, w, h, _wire(e, colors), points=[[px-x, py-y] for px, py in pts],
            startArrowhead=None, endArrowhead=None if mind else "triangle", elbowed=False,
            startBinding=binding(a, pts[0]), endBinding=binding(b, pts[-1]),
            strokeStyle="dashed" if e["dashed"] else "solid",
            boundElements=[{"type": "text", "id": tag}] if label else [])
        if label:
            text(tag, label["lines"], label["x"]+label["width"]/2, label["y"]+label["height"]/2,
                 14, colors["text"], key, e["label"])
    for i, n in enumerate(doc["nodes"]):
        key, label = ids[n["id"]], f"label{i}"
        fill, edge, ink = _paint(n, doc["theme"], colors, mind)
        kind = "diamond" if n["shape"] == "decision" else "rectangle"
        x, y, w, h = (n[k] for k in ("x", "y", "width", "height"))
        add(key, kind, x, y, w, h, edge, backgroundColor=fill,
            roundness={"type": 3} if kind == "rectangle" else None,
            boundElements=[{"type": "text", "id": label}, *bound[n["id"]]],
            customData={"nodeId": n["id"], "shape": n["shape"]})
        original = "\n".join(s for s in (n["label"], n["detail"]) if s)
        text(label, n["lines"]+n["notes"], x+w/2, y+h/2, 15 if n["notes"] else n["size"], ink, key, original)
    return {"type": "excalidraw", "version": 2, "source": "https://excalidraw.com", "elements": elements,
            "appState": {"viewBackgroundColor": colors["base"], "gridSize": 20}, "files": {}}


def _png(ctx, svg, doc, long_edge):
    exe = ctx.tool("inkscape")
    png = ctx.out("diagram.png")
    dimension = "width" if doc["width"] >= doc["height"] else "height"
    # No caller-supplied files, XML fragments, output names, selectors or CLI options.
    with tempfile.TemporaryDirectory(dir=ctx.output) as profile:
        # A stale export must not satisfy this request. Publish only after validation.
        staged = Path(profile) / "diagram.png"
        cmd = [str(exe), str(svg), "--export-type=png", "--export-area-page",
               f"--export-{dimension}={long_edge}", "--export-filename="+str(staged)]
        proc = subprocess.run(cmd, cwd=profile, env={**os.environ, "INKSCAPE_PROFILE_DIR": profile},
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=60, check=False)
        if proc.returncode or not staged.is_file():
            raise RuntimeError("Inkscape 未能导出 PNG。")
        from aiwb.png_output import png_size
        try:
            size = png_size(staged)
        except ValueError as exc:
            raise RuntimeError("Inkscape 输出的 PNG 文件损坏。") from exc
        if max(size) != long_edge:
            raise RuntimeError("PNG 像素尺寸与请求不符。")
        staged.replace(png)
    return {"png": str(png), "png_size": list(size)}


def _save(path, data):
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


def run(op: str, p: dict, ctx) -> dict:
    from aiwb.base import WorkError, input_schema, validate

    if op not in SPECS:
        raise ValueError("未知的图表操作。")
    try:
        validate(p, input_schema(SPECS[op]))
    except WorkError as exc:
        raise ValueError(str(exc)) from None
    mind = op == "diagram.mindmap"
    nodes, edges = _graph(p, mind)
    analysis, order, back, forward = _analysis(nodes, edges, p)
    if op == "diagram.analyze":
        return {**analysis, "report": _save(ctx.out("graph.json"), analysis)}
    _size_nodes(nodes, mind)
    direction = p.get("direction", "balanced" if mind else "LR")
    if mind:
        _tree(nodes, edges, forward, direction)
    else:
        _flow(nodes, edges, order, back, direction)
    doc = _frame(nodes, edges, p, mind, direction)
    colors = dict(zip(["base", "surface", "text", "muted", "line", *_TONES], _PALETTES[doc["theme"]]))
    svg = ctx.out("diagram.svg")
    result = {"svg": _save(svg, _svg(doc, colors)), "mermaid": _save(ctx.out("diagram.mmd"), _mermaid(doc)),
              "excalidraw": _save(ctx.out("diagram.excalidraw"), _scene(doc, colors)),
              "layout": _save(ctx.out("layout.json"), doc), "width": doc["width"], "height": doc["height"],
              "analysis": analysis, "quality": doc["quality"]}
    if p.get("png"):
        result.update(_png(ctx, svg, doc, p.get("long_edge", 2048)))
    return result
