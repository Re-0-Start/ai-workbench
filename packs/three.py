"""Bounded polygon modelling and data-only, offline Three.js asset previews."""
from __future__ import annotations

import base64
from collections import Counter
import gzip
import hashlib
from html import escape
import io
import json
import math
import os
import struct
import subprocess

__all__ = ["SPECS", "run"]


def _number(low, high, **extra):
    return {"type": "number", "minimum": low, "maximum": high, **extra}


def _array(items, low, high, **extra):
    return {"type": "array", "minItems": low, "maxItems": high, "items": items, **extra}


_RING = _array(_array(_number(-10000, 10000), 2, 2), 3, 512,
               description="XY 平面的简单多边形，米。首尾可闭合，顺逆时针均可")
_PART = {
    "type": "object", "required": ["points"], "additionalProperties": False,
    "properties": {
        "points": _RING, "holes": _array(_RING, 0, 16, description="内孔不能交叠、嵌套或碰到外轮廓"),
        "depth": _number(0.0001, 10000, default=0.3, description="沿局部 +Z 挤出，米"),
        "bevel": _number(0, 5000, default=0, description="两端 45° 倒角宽度，需小于深度的一半"),
        "position": _array(_number(-10000, 10000), 3, 3, description="平移 [x,y,z]，单位米"),
        "rotation": _array(_number(-360, 360), 3, 3, description="局部 XYZ 欧拉角，度"),
        "color": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$", "default": "#19a990",
                  "description": "sRGB 颜色 #RRGGBB"},
        "roughness": _number(0, 1, default=0.36), "metallic": _number(0, 1, default=0.18),
    },
}
_GLB = {"type": "string", "format": "file", "minLength": 1, "maxLength": 1024,
        "description": "本地静态 GLB 2.0，单场景、内嵌三角网格、纯色材质，最大 16 MiB"}
_CAMERA = {"azimuth": _number(-360, 360, default=30, description="方位角，从 +Z 转向 +X，度"),
           "elevation": _number(-85, 85, default=17, description="仰角，+Y 朝上，度")}
_STATS = ["meshes", "vertices", "triangles", "bounds"]
SPECS = {
    "three.extrude": {
        "summary": "多轮廓建模、通孔和倒角，导出带 UV 的 GLB / extrude indexed 3D polygon meshes",
        "engine": "Earcut + Python glTF 2.0", "tags": ["建模", "三维", "挤出", "多边形", "游戏", "GLB", "3D"],
        "inputs": {"parts": _array(_PART, 1, 48, description="每个零件对应一个网格，最多共 4096 个轮廓点")},
        "required": ["parts"], "outputs": ["model", *_STATS], "requires": ["tool:node", "js:earcut"],
        "example": {"parts": [{"points": [[-1, -1], [1, -1], [1, 1], [-1, 1]],
                              "holes": [[[0, -.6], [.6, 0], [0, .6], [-.6, 0]]],
                              "bevel": .06, "depth": .35, "color": "#078e83"}]},
    },
    "three.inspect": {
        "summary": "校验 GLB 几何数据并统计世界坐标包围盒和三角面 / inspect static GLB",
        "engine": "Python glTF 2.0", "tags": ["模型检查", "面数", "顶点", "GLB", "glTF", "3D"],
        "inputs": {"src": _GLB}, "required": ["src"], "outputs": ["report", *_STATS],
        "requires": [], "example": {"src": "model.glb"},
    },
    "three.viewer": {
        "summary": "单文件三维展台，可拖转、缩放、切换镜头并保存快照 / offline Three.js viewer",
        "engine": "Three.js + Tween.js + WebGL 2", "tags": ["转台", "产品", "动画", "预览", "网页", "GLB", "3D"],
        "inputs": {"src": _GLB, **_CAMERA,
                   "title": {"type": "string", "minLength": 1, "maxLength": 64, "default": "模型预览"},
                   "theme": {"type": "string", "enum": ["porcelain", "ink"], "default": "porcelain"},
                   "autoplay": {"type": "boolean", "default": False, "description": "启动后自动旋转，尊重系统减弱动态效果设置"},
                   "rpm": _number(0.1, 12, default=2.5, description="每分钟旋转圈数")},
        "required": ["src"], "outputs": ["html", *_STATS], "requires": ["js:three", "js:@tweenjs/tween.js"],
        "example": {"src": "model.glb", "title": "方环", "theme": "ink", "autoplay": True},
    },
    "three.sprites": {
        "summary": "三维模型离线渲染成多方向透明精灵图集与循环 WebP / render a turntable sprite sheet",
        "engine": "Three.js + Playwright Core + Pillow", "tags": ["游戏", "图集", "序列帧", "转台", "GLB", "sprite", "3D"],
        "inputs": {"src": _GLB, **_CAMERA,
                   "size": _number(64, 512, type="integer", default=256, description="正方形单帧边长，像素"),
                   "frames": _number(2, 32, type="integer", default=12, description="均匀覆盖 360°，不重复首帧"),
                   "columns": _number(1, 8, type="integer", default=4, description="图集列数，宽高均不超过 4096"),
                   "fps": _number(1, 30, type="integer", default=12)},
        "required": ["src"], "outputs": ["frames", "sheet", "manifest", "animation", "count"],
        "requires": ["tool:node", "tool:browser", "py:PIL", "js:three", "js:playwright-core"],
        "example": {"src": "model.glb", "size": 192, "frames": 8, "columns": 4},
    },
}


def _require(ok, message="GLB 数据无效或包含不支持的字段，请参阅 docs/three.md"):
    if not ok:
        raise ValueError(message)


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


def _node(ctx, helper, payload, timeout):
    folder = ctx.root / "resources" / "three"
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("NODE_", "PLAYWRIGHT_", "PWDEBUG", "DEBUG"))}
    try:
        process = subprocess.run([str(ctx.tool("node")), "--max-old-space-size=384", str(folder / helper)],
                                 cwd=folder, env=env, input=_json(payload), capture_output=True, timeout=timeout,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise RuntimeError("离线渲染或三角剖分超时，建议降低模型或图集复杂度") from None
    if process.returncode:
        message = ("请检查 Chrome / Edge、Playwright Core 及 WebGL 2 支持" if helper == "render.cjs"
                   else "请检查 Node.js 与 earcut 依赖")
        raise RuntimeError(message)
    return json.loads(process.stdout)


def _f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def _orient(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def _pairs(seq):
    return zip(seq, seq[1:] + seq[:1])


def _area(ring):
    return math.fsum(_orient(ring[0], a, b) for a, b in _pairs(ring)) / 2


def _intersect(a, b, c, d):
    if (max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0])
            or max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1])):
        return False
    return _orient(a, b, c)*_orient(a, b, d) <= 0 and _orient(c, d, a)*_orient(c, d, b) <= 0


def _inside(point, ring):
    x, y = point
    odd = False
    for (ax, ay), (bx, by) in _pairs(ring):
        if (ay > y) != (by > y) and x < ax + (y-ay)*(bx-ax)/(by-ay):
            odd = not odd
    return odd


def _check_rings(rings):
    edges = []
    for i, ring in enumerate(rings):
        _require(len(set(ring)) == len(ring) and len(ring) >= 3 and _area(ring)*(-1 if i else 1) > 1e-12,
                 "轮廓退化或倒角超出可用宽度，请检查轮廓点与倒角")
        for j, (a, b) in enumerate(_pairs(ring)):
            _require(_orient(ring[j-1], a, b) != 0, "请移除折返或共线点")
            for k, c, d in edges:
                if i == k and (c == b or d == a):
                    continue
                _require(not _intersect(a, b, c, d), "轮廓相交或相切，请调整轮廓点或减小倒角")
            edges.append((i, a, b))
    for i, ring in enumerate(rings[1:], 1):
        _require(_inside(ring[0], rings[0]) and
                 not any(_inside(ring[0], r) for j, r in enumerate(rings[1:], 1) if i != j),
                 "内孔必须在外轮廓内且不能嵌套")


def _inset(ring, amount):
    """Intersect consecutive offset lines, keeping the solid on their left."""
    normals = [((a[1]-b[1])/math.dist(a, b), (b[0]-a[0])/math.dist(a, b)) for a, b in _pairs(ring)]
    result = []
    for i, (x, y) in enumerate(ring):
        (ax, ay), (bx, by) = normals[i-1], normals[i]
        denom = 1 + ax*bx + ay*by
        _require(denom > 1e-8, "轮廓夹角过小，请减小倒角或调整尖角")
        scale = amount / denom
        result.append((_f32(x+(ax+bx)*scale), _f32(y+(ay+by)*scale)))
    for (a, b), (c, d) in zip(_pairs(ring), _pairs(result)):
        _require((b[0]-a[0])*(d[0]-c[0]) + (b[1]-a[1])*(d[1]-c[1]) > 0 and a != c,
                 "倒角使边退化，请调整倒角宽度")
    return result


def _profile(part):
    rings = []
    for i, points in enumerate([part["points"], *part.get("holes", [])]):
        ring = [(_f32(x), _f32(y)) for x, y in points]
        if ring[-1] == ring[0]:
            ring.pop()
        if (_area(ring) < 0) != bool(i):
            ring.reverse()
        rings.append(ring)
    _require(sum(map(len, rings)) <= 512, "每个零件最多 512 个轮廓点（含内孔）")
    _check_rings(rings)
    depth, bevel = _f32(part.get("depth", .3)), _f32(part.get("bevel", 0))
    _require(2*bevel < depth, "倒角需小于深度的一半")
    caps = [_inset(ring, bevel) for ring in rings] if bevel else rings
    if bevel:
        _check_rings(caps)
    levels = [(0, caps), (depth, caps)]
    if bevel:
        levels[1:1] = [(bevel, rings), (_f32(depth-bevel), rings)]
    return levels


def _conforming(flat, indices, expected):
    """Split a long edge at collinear vertices when Earcut bridges aligned holes."""
    _require(len(indices) % 3 == 0 and 0 < len(indices) <= 3 * expected,
             "端面三角剖分失败，请检查轮廓")
    source = iter(indices)
    original = list(zip(source, source, source))
    if len(original) == expected:
        return original
    pending, done = original, []
    while pending:
        a, b, c = pending.pop()
        for i, j, k in ((a, b, c), (b, c, a), (c, a, b)):
            p, q = flat[i], flat[j]
            pole = next((l for l, r in enumerate(flat)
                         if _orient(p, q, r) == 0 and
                         (r[0]-p[0])*(r[0]-q[0]) + (r[1]-p[1])*(r[1]-q[1]) < 0), None)
            if pole is not None:
                pending.extend([(i, pole, k), (pole, j, k)])
                _require(len(done)+len(pending) <= expected, "端面边界不一致，请检查轮廓")
                break
        else:
            done.append((a, b, c))
    return done


def _cap_indices(rings, indices):
    """Check winding, total area and edge pairing to catch gaps and T-junctions."""
    flat = [p for ring in rings for p in ring]
    edges, border = Counter(), Counter()
    offset = 0
    for ring in rings:
        border.update(_pairs(list(range(offset, offset+len(ring)))))
        offset += len(ring)
    triangles = []
    total = 0
    for a, b, c in _conforming(flat, indices, len(flat) + 2*len(rings) - 4):
        area = _orient(flat[a], flat[b], flat[c])
        _require(area != 0, "三角剖分出现零面积面片")
        if area < 0:
            b, c = c, b
        total += abs(area)/2
        triangles.extend([a, b, c])
        edges.update([(a, b), (b, c), (c, a)])
    _require(math.isclose(total, sum(map(_area, rings)), rel_tol=1e-6)
             and all(edges[e] == 1 for e in border)
             and all(n == 1 and edges[(b, a)] == 1-border[a, b] for (a, b), n in edges.items()),
             "端面未形成连续网格，请错开共线的孔边或调整轮廓")
    return triangles


def _normal(a, b, c):
    x, y, z = [j-i for i, j in zip(a, b)]
    u, v, w = [j-i for i, j in zip(a, c)]
    cross = [y*w-z*v, z*u-x*w, x*v-y*u]
    length = math.hypot(*cross)
    _require(length > 0, "侧面退化，请调整轮廓与倒角")
    return tuple(v/length for v in cross)


def _geometry(levels, cuts):
    positions, normals, uvs, indices = [], [], [], []
    depth, caps = levels[-1]
    cap = _cap_indices(caps, cuts)
    flat = [p for ring in caps for p in ring]
    xs, ys = zip(*flat)
    x0, y0 = min(xs), min(ys)
    w, h = max(xs)-x0, max(ys)-y0
    for z, sign in ((depth, 1), (0, -1)):
        offset = len(positions)
        indices.extend(i+offset for i in (cap if sign > 0 else reversed(cap)))
        positions.extend((x, y, z) for x, y in flat)
        normals.extend([(0, 0, sign)]*len(flat))
        uvs.extend(((x-x0)/w, (y-y0)/h) for x, y in flat)
    # Keep a hard normal seam at each fold. Each quad shares two vertices across its diagonal.
    for (z, lower), (zz, upper) in zip(levels, levels[1:]):
        for low, high, outline in zip(lower, upper, levels[1][1]):
            lengths = [math.dist(a, b) for a, b in _pairs(outline)]
            perimeter, walked = sum(lengths), 0
            for (a, b), (d, c), length in zip(_pairs(low), _pairs(high), lengths):
                offset = len(positions)
                quad = [(*a, z), (*b, z), (*c, zz), (*d, zz)]
                positions.extend(quad)
                normals.extend([_normal(*quad[:3])]*4)
                u, v = walked/perimeter, (walked+length)/perimeter
                walked += length
                uvs.extend([(u, z/depth), (v, z/depth), (v, zz/depth), (u, zz/depth)])
                indices.extend(offset+i for i in (0, 1, 2, 0, 2, 3))
    return positions, normals, uvs, indices


def _quaternion(angles):
    x, y, z = [math.radians(d)/2 for d in angles]
    a, b, c = map(math.cos, (x, y, z))
    u, v, w = map(math.sin, (x, y, z))
    return [u*b*c + a*v*w, a*v*c - u*b*w, a*b*w + u*v*c, a*b*c - u*v*w]


def _linear(hex_color):
    rgb = (c/255 for c in bytes.fromhex(hex_color[1:]))
    return [c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4 for c in rgb]


def _export(parts, ctx):
    _require(sum(len(p["points"]) + sum(map(len, p.get("holes", []))) for p in parts) <= 4096,
             "轮廓点总数超过 4096")
    profiles = [_profile(part) for part in parts]
    cuts = _node(ctx, "triangulate.mjs", [levels[0][1] for levels in profiles], 15)
    doc = {"asset": {"version": "2.0", "generator": "AI Workbench / three.extrude"},
           "scene": 0, "scenes": [{"nodes": list(range(len(parts)))}], "meshes": [],
           "nodes": [], "materials": [], "bufferViews": [], "accessors": []}
    blob = bytearray()

    def accessor(values, components, bounds=False):
        data = values if components == 1 else [v for row in values for v in row]
        raw = struct.pack("<" + str(len(data)) + ("H" if components == 1 else "f"), *data)
        index = len(doc["accessors"])
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw),
                                   "target": 34963 if components == 1 else 34962})
        blob.extend(raw)
        blob.extend(b"\0"*(-len(blob) % 4))
        item = {"bufferView": index, "componentType": 5123 if components == 1 else 5126,
                "count": len(values), "type": "SCALAR" if components == 1 else "VEC"+str(components)}
        if bounds:
            item.update(min=list(map(min, zip(*values))), max=list(map(max, zip(*values))))
        doc["accessors"].append(item)
        return index

    for i, (part, profile, cut) in enumerate(zip(parts, profiles, cuts, strict=True)):
        pos, nor, uv, idx = _geometry(profile, cut)
        attributes = {"POSITION": accessor(pos, 3, True), "NORMAL": accessor(nor, 3),
                      "TEXCOORD_0": accessor(uv, 2)}
        doc["meshes"].append({"primitives": [{"attributes": attributes, "indices": accessor(idx, 1),
                                             "material": i}]})
        doc["materials"].append({"pbrMetallicRoughness": {
            "baseColorFactor": [*_linear(part.get("color", "#19a990")), 1],
            "metallicFactor": part.get("metallic", .18), "roughnessFactor": part.get("roughness", .36)}})
        doc["nodes"].append({"name": f"Part {i+1:02}", "mesh": i,
                             "translation": part.get("position", [0, 0, 0]),
                             "rotation": _quaternion(part.get("rotation", [0, 0, 0]))})
    doc["buffers"] = [{"byteLength": len(blob)}]
    text = _json(doc)
    text += b" " * (-len(text) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28+len(text)+len(blob), len(text), b"JSON")
            + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


# Decoder for the supported static subset. No imported metadata is treated as a path or executed.
_MAX_BYTES = 16 * 1024 * 1024
_ID = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]


def _keys(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "GLB 元数据包含重复键")
    _require(not obj.keys() & {"uri", "extensionsUsed", "extensionsRequired", "extensions", "sparse",
                              "animations", "images", "textures", "skins", "skin", "targets", "weights"},
             "只支持静态内嵌 GLB，请移除 URI、扩展、动画、蒙皮、形态键、稀疏数据和纹理")
    return obj


def _index(seq, i):
    _require(type(i) is int and 0 <= i < len(seq), "GLB 索引无效")
    return seq[i]


def _int(n, lo, hi):
    _require(type(n) is int and lo <= n <= hi, "GLB 数量或字节范围无效")
    return n


def _vec(values, length, lo=-1e8, hi=1e8):
    _require(type(values) is list and len(values) == length and
             all(type(v) in (int, float) and lo <= v <= hi for v in values), "GLB 向量或材质数值错误")
    return values


def _local(node):
    if "matrix" in node:
        _require(not node.keys() & {"translation", "rotation", "scale"})
        m = _vec(node["matrix"], 16)
        _require(m[3::4] == [0, 0, 0, 1])
        columns = [m[i:i+3] for i in (0, 4, 8)]
        for a, b in _pairs(columns):
            lengths = math.hypot(*a)*math.hypot(*b)
            _require(lengths > 0 and abs(sum(x*y for x, y in zip(a, b))) <= 1e-5 * lengths,
                     "仅支持无剪切且非退化的节点矩阵")
        return m
    tx, ty, tz = _vec(node.get("translation", [0, 0, 0]), 3)
    sx, sy, sz = _vec(node.get("scale", [1, 1, 1]), 3)
    x, y, z, w = _vec(node.get("rotation", [0, 0, 0, 1]), 4)
    _require(min(abs(sx), abs(sy), abs(sz)) > 1e-9 and abs(math.hypot(x, y, z, w)-1) < 1e-4,
             "节点缩放不得为零，四元数必须为单位向量")
    return [sx*(1-2*(y*y+z*z)), sx*2*(x*y+z*w), sx*2*(x*z-y*w), 0,
            sy*2*(x*y-z*w), sy*(1-2*(x*x+z*z)), sy*2*(y*z+x*w), 0,
            sz*2*(x*z+y*w), sz*2*(y*z-x*w), sz*(1-2*(x*x+y*y)), 0, tx, ty, tz, 1]


def _instances(doc):
    nodes = doc["nodes"]
    _require(isinstance(nodes, list) and 0 < len(nodes) <= 512 and len(doc["scenes"]) == 1
             and _int(doc.get("scene", 0), 0, 0) == 0, "仅支持一个场景，最多 512 个节点")
    seen, result = set(), []

    def visit(batch, parent, depth):
        _require(type(batch) is list and len(batch) <= len(nodes) and depth <= 48)
        for i in batch:
            node = _index(nodes, i)
            _require(i not in seen, "节点出现循环或多个父节点")
            seen.add(i)
            local = _local(node)
            matrix = [sum(parent[r+4*k]*local[k+4*c] for k in range(4)) for c in range(4) for r in range(4)]
            _vec(matrix, 16)
            if "mesh" in node:
                result.append((_index(doc["meshes"], node["mesh"]), matrix))
            if "children" in node:
                visit(node["children"], matrix, depth+1)

    visit(doc["scenes"][0]["nodes"], _ID, 0)
    _require(len(seen) == len(nodes) and result, "需要一个有几何数据且无孤立节点的场景")
    return result


def _material(item):
    _require(item.get("alphaMode", "OPAQUE") == "OPAQUE" and type(item.get("doubleSided", False)) is bool
             and not (item.keys() & {"normalTexture", "emissiveTexture", "occlusionTexture"}),
             "仅支持不透明的纯色 PBR 材质")
    pbr = item.get("pbrMetallicRoughness", {})
    _require(not pbr.keys() & {"baseColorTexture", "metallicRoughnessTexture"})
    return {"color": _vec(pbr.get("baseColorFactor", [1, 1, 1, 1]), 4, 0, 1)[:3],
            "emissive": _vec(item.get("emissiveFactor", [0, 0, 0]), 3, 0, 1),
            "mr": _vec([pbr.get("metallicFactor", 1), pbr.get("roughnessFactor", 1)], 2, 0, 1),
            "both": item.get("doubleSided", False)}


def _layout(doc, blob):
    views, accessors = doc["bufferViews"], doc["accessors"]
    _require(type(views) is list and 0 < len(views) <= 2048 and
             type(accessors) is list and 0 < len(accessors) <= 2048)
    for v in views:
        _int(v["buffer"], 0, 0)
        start = _int(v.get("byteOffset", 0), 0, len(blob))
        _int(v["byteLength"], 1, len(blob)-start)
        if "byteStride" in v:
            _require(_int(v["byteStride"], 4, 252) % 4 == 0)
        _require(v.get("target", 34962) in (34962, 34963))
    layout = []
    for a in accessors:
        v = _index(views, a["bufferView"])
        n = _int(a["count"], 1, 600000)
        offset = _int(a.get("byteOffset", 0), 0, v["byteLength"])
        start = v.get("byteOffset", 0) + offset
        kind, dtype = a["type"], a["componentType"]
        _require(type(dtype) is int and a.get("normalized", False) is False)
        if kind == "SCALAR":
            _require(dtype in (5121, 5123, 5125) and "byteStride" not in v and v.get("target", 34963) == 34963)
            fmt = {5121: "B", 5123: "H", 5125: "I"}[dtype]
        else:
            _require(kind in ("VEC2", "VEC3", "VEC4") and dtype == 5126 and v.get("target", 34962) == 34962)
            fmt = kind[-1] + "f"
        size = struct.calcsize("<" + fmt)
        stride = v.get("byteStride", size)
        _require(start % min(4, size) == offset % min(4, size) == 0 and stride >= size
                 and offset + (n-1)*stride + size <= v["byteLength"], "GLB 访问器越界或未按要求对齐")
        layout.append((a, n, start, size, stride, fmt))
    return layout


def _read_primitive(prim, matrix, materials, layout, blob, totals, include_data):
    attrs = prim["attributes"]
    _require(_int(prim.get("mode", 4), 4, 4) == 4 and
             attrs.keys() <= {"POSITION", "NORMAL", "TEXCOORD_0", "TANGENT"},
             "只支持三角网格及 float32 位置、法线、UV 和切线")
    material = _index(materials, prim["material"]) if "material" in prim else _material({})
    count = _index(layout, attrs["POSITION"])[1]
    n = _index(layout, prim["indices"])[1] if "indices" in prim else count
    totals["vertices"] += count
    totals["triangles"] += n//3
    _require(n % 3 == 0 and totals["vertices"] <= 200000 and totals["triangles"] <= 200000,
             "需要三角形索引，实例化后最多 20 万个顶点和 20 万个三角形")
    draw = {"matrix": matrix, "material": material}

    def read(index, kind):
        a, length, start, size, stride, fmt = _index(layout, index)
        _require(a["type"] == kind and (kind == "SCALAR" or count == length))
        if size == stride:
            raw = blob[start:start+length*size]
        else:
            # Copy one byte lane at a time, with no per-vertex buffers.
            raw = bytearray(length * size)
            for i in range(size):
                raw[i::size] = blob[start+i:start+stride*length:stride].tobytes()
        return a, raw, struct.iter_unpack("<" + fmt, raw)

    access, raw, positions = read(attrs["POSITION"], "VEC3")
    if include_data:
        draw["p"] = _b64(raw)
    lower, upper = [math.inf]*3, [-math.inf]*3
    low, high = totals["bounds"]["min"], totals["bounds"]["max"]
    m = matrix
    for pos in positions:
        x, y, z = pos
        for k, value in enumerate(pos):
            _require(-1e8 <= value <= 1e8, "GLB 顶点数值超限")
            lower[k] = min(lower[k], value)
            upper[k] = max(upper[k], value)
            coordinate = m[k]*x + m[k+4]*y + m[k+8]*z + m[k+12]
            _require(-1e8 <= coordinate <= 1e8, "世界坐标超限")
            low[k], high[k] = min(low[k], coordinate), max(high[k], coordinate)
    for key, actual in (("min", lower), ("max", upper)):
        declared = _vec(access[key], 3)
        _require(all(math.isclose(a, b, abs_tol=1e-9, rel_tol=1e-6) for a, b in zip(actual, declared)),
                 "GLB 声明的包围盒与顶点数据不一致")
    for key, kind in (("NORMAL", "VEC3"), ("TEXCOORD_0", "VEC2"), ("TANGENT", "VEC4")):
        if key in attrs:
            _, raw, rows = read(attrs[key], kind)
            if key == "NORMAL":
                _require(all(abs(math.hypot(*row)-1) < .002 for row in rows), "GLB 法线未归一化")
                if include_data:
                    draw["n"] = _b64(raw)
            else:
                _require(all(-1e8 <= c <= 1e8 for row in rows for c in row))
    if "indices" in prim:
        _, raw, indices = read(prim["indices"], "SCALAR")
        size = len(raw)//n
        limit = min(count, (1 << (8*size))-1)
        _require(all(i < limit for i, in indices), "GLB 顶点索引越界")
        if include_data:
            draw.update(i=_b64(raw), bytes=size)
    return draw


def _decode(raw, include_data=False):
    _require(28 <= len(raw) <= _MAX_BYTES, "GLB 长度无效或超过 16 MiB")
    magic, version, total, length, tag = struct.unpack_from("<4sIII4s", raw)
    end = 20 + length
    _require(magic == b"glTF" and version == 2 and total == len(raw) and tag == b"JSON"
             and length % 4 == 0 and length <= 2*1024*1024 and end+8 <= total, "需要 GLB 2.0 与不超过 2 MiB 的 JSON 块")
    n, tag = struct.unpack_from("<I4s", raw, end)
    _require(tag == b"BIN\0" and n % 4 == 0 and n + end + 8 == total, "需要唯一的 GLB 二进制块")
    try:
        doc = json.loads(raw[20:end].decode("utf8"), object_pairs_hook=_keys)
        _json(doc)  # Reject non-finite constants and invalid Unicode even in unused metadata.
        _require(doc["asset"]["version"] == "2.0" and len(doc["buffers"]) == 1)
        size = _int(doc["buffers"][0]["byteLength"], max(1, n-3), n)
        blob = memoryview(raw)[end+8:end+8+size]
        _require(not any(raw[end+8+size:]))
        layout = _layout(doc, blob)
        meshes = doc["meshes"]
        _require(type(meshes) is list and 1 <= len(meshes) <= 256)
        materials = doc.get("materials", [])
        _require(type(materials) is list and len(materials) <= 512)
        materials = [_material(item) for item in materials]
        stats = {"meshes": len(meshes), "vertices": 0, "triangles": 0, "materials": len(materials),
                 "bounds": {"min": [math.inf]*3, "max": [-math.inf]*3}}
        draws = []
        for mesh, matrix in _instances(doc):
            primitives = mesh["primitives"]
            _require(type(primitives) is list and 1 <= len(primitives) <= 512-len(draws))
            for prim in primitives:
                draws.append(_read_primitive(prim, matrix, materials, layout, blob, stats, include_data))
        _require(math.dist(stats["bounds"]["min"], stats["bounds"]["max"]) > 1e-9, "模型尺寸过小")
        stats.update(primitives=len(draws), bytes=total)
        return stats, draws
    except (AttributeError, IndexError, KeyError, TypeError, OverflowError, RecursionError, struct.error):
        raise ValueError("GLB 结构不完整，或超出支持的模型范围") from None


def _html(ctx, stats, draws, p, capture=False):
    """Only known modules run. User fields travel in a compressed, inert JSON packet."""
    root = ctx.root / "resources" / "three"
    js = ctx.root / "vendor_js" / "node_modules"
    sources = {"core": "three/build/three.core.js", "three": "three/build/three.module.js"}
    licenses = ["three"]
    if not capture:
        sources["tween"] = "@tweenjs/tween.js/dist/tween.esm.js"
        licenses.append("@tweenjs/tween.js")
    packet = {"stats": stats, "draws": draws, "capture": capture,
              "options": {k: v for k, v in p.items() if k != "src"}}
    encoded = {name: _b64(gzip.compress((js / filename).read_bytes(), compresslevel=6, mtime=0))
               for name, filename in sources.items()}
    encoded["data"] = _b64(gzip.compress(_json(packet), compresslevel=6, mtime=0))
    notices = "\n\n".join(escape((js / name / "LICENSE").read_text("utf8")) for name in licenses)
    css = (root / "viewer.css").read_text("utf8")
    script = "const bundle=" + _json(encoded).decode("ascii") + ";\n" + (root / "viewer.js").read_text("utf8")
    code_hash, style_hash = (_b64(hashlib.sha256(v.encode()).digest()) for v in (script, css))
    template = (root / "viewer.html").read_text("utf8")
    return (template.replace("@@CODE_HASH@@", code_hash).replace("@@STYLE_HASH@@", style_hash)
            .replace("@@STYLE@@", css).replace("@@CODE@@", script).replace("@@LICENSES@@", notices))


def _sprites(ctx, p, stats, draws):
    from PIL import Image
    n, size, fps = p["frames"], p["size"], p["fps"]
    columns = min(p["columns"], n)
    rows = math.ceil(n/columns)
    _require(size*rows <= 4096, "图集高度超过 4096，请增大列数或减小尺寸")
    _require(stats["triangles"] * n <= 3200000, "渲染负担过高，请减少帧数或面数")
    blobs = _node(ctx, "render.cjs", {"browser": str(ctx.tool("browser")),
                  "html": _html(ctx, stats, draws, p, capture=True), "size": size, "frames": n}, 100)
    _require(len(blobs) == n, "渲染返回帧数错误")
    sheet = Image.new("RGBA", (size*columns, size*rows))
    frames, names, items, durations = [], [], {}, []
    for i, value in enumerate(blobs):
        data = base64.b64decode(value, validate=True)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as frame:
            _require(frame.size == (size, size), "渲染返回帧尺寸错误")
            frames.append(frame.convert("RGBA"))
        name = f"frame_{i+1:03}.png"
        x, y = (i % columns)*size, (i // columns)*size
        sheet.paste(frames[-1], (x, y))
        names.append(name)
        items[name] = {"frame": {"x": x, "y": y, "w": size, "h": size}, "rotated": False,
                       "trimmed": False, "sourceSize": {"w": size, "h": size},
                       "spriteSourceSize": {"x": 0, "y": 0, "w": size, "h": size}}
        durations.append(round((i+1)*1000/fps)-round(i*1000/fps))
    _require(sheet.getbbox() is not None, "所有帧均不可见，请检查法线、模型及镜头角度")
    png, manifest, animation = ctx.out("sheet.png"), ctx.out("sheet.json"), ctx.out("turntable.webp")
    sheet.save(png)
    meta = {"image": png.name, "size": {"w": sheet.width, "h": sheet.height}, "format": "RGBA8888", "scale": "1"}
    timeline = [{"frame": name, "duration_ms": durations[i], "azimuth": (p["azimuth"] + i*360/n) % 360}
                for i, name in enumerate(names)]
    manifest.write_bytes(_json({"meta": meta, "frames": items, "animation": timeline}))
    frames[0].save(animation, save_all=True, append_images=frames[1:], duration=durations,
                   loop=0, lossless=True, method=3)
    paths = []
    for name, frame in zip(names, frames):
        path = ctx.out(name)
        frame.save(path)
        paths.append(str(path))
    return {"frames": paths, "sheet": str(png), "manifest": str(manifest),
            "animation": str(animation), "count": n}


def run(op: str, p: dict, ctx) -> dict:
    from aiwb.base import WorkError, input_schema, validate
    _require(op in SPECS, "未知的 three 操作")
    spec = SPECS[op]
    try:
        validate(p, input_schema(spec))
    except WorkError as exc:
        raise ValueError(str(exc)) from None
    p = {**{k: v["default"] for k, v in spec["inputs"].items() if "default" in v}, **p}
    if op == "three.extrude":
        raw = _export(p["parts"], ctx)
        stats, _ = _decode(raw)
        model = ctx.out("model.glb")
        model.write_bytes(raw)
        return {"model": str(model), **stats}
    src = ctx.file(p["src"])
    _require(src.suffix.lower() == ".glb", "请输入 .glb 文件")
    with src.open("rb") as stream:
        raw = stream.read(_MAX_BYTES+1)
    stats, draws = _decode(raw, include_data=op != "three.inspect")
    if op == "three.inspect":
        report = ctx.out("model.json")
        report.write_bytes(_json({"profile": "static-triangles-glb2", "sha256": hashlib.sha256(raw).hexdigest(),
                                  **stats}))
        return {"report": str(report), **stats}
    if op == "three.viewer":
        html = ctx.out("viewer.html")
        html.write_bytes(_html(ctx, stats, draws, p).encode("utf8"))
        return {"html": str(html), **stats}
    return _sprites(ctx, p, stats, draws)
