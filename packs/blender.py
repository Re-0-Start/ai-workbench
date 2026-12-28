"""Local Blender jobs. Only fixed, bundled code crosses the process boundary."""
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile


_COLOR = {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$", "description": "sRGB #RRGGBB"}
_VIEW = {
    "size": {"type": "integer", "minimum": 128, "maximum": 2048, "default": 768},
    "azimuth": {"type": "number", "minimum": -360, "maximum": 360, "default": 32,
                "description": "从 -Y 轴向 +X 旋转的角度（度）"},
    "elevation": {"type": "number", "minimum": -89, "maximum": 89, "default": 22,
                  "description": "镜头仰角（度）"},
    "background": {"type": "string", "enum": ["ivory", "slate", "white", "transparent"],
                   "default": "ivory"},
}
_FILE = {"type": "string", "format": "file", "description": "静态内嵌 GLB 2.0、几何 OBJ 或 STL"}
_PRIMITIVE = {
    "type": "object", "required": ["shape"], "additionalProperties": False,
    "properties": {
        "shape": {"type": "string", "enum": ["box", "sphere", "ico", "torus", "cylinder", "cone"]},
        "position": {"type": "array", "minItems": 3, "maxItems": 3,
                     "items": {"type": "number", "minimum": -100, "maximum": 100}},
        "scale": {"type": "array", "minItems": 3, "maxItems": 3,
                  "items": {"type": "number", "minimum": 0.01, "maximum": 100}},
        "rotate": {"type": "array", "minItems": 3, "maxItems": 3,
                   "items": {"type": "number", "minimum": -360, "maximum": 360},
                   "description": "XYZ 欧拉角（度）"},
        "color": _COLOR,
        "metallic": {"type": "number", "minimum": 0, "maximum": 1},
        "roughness": {"type": "number", "minimum": 0.05, "maximum": 1},
    },
}
_ENGINE = "Blender Cycles CPU"
_REQUIRES = ["tool:blender", "py:PIL"]
SPECS = {
    "flower.blender": {
        "summary": "参数化粉珊瑚色波斯菊，生成立体花卉肖像和可旋转模型 / cosmos flower PNG + GLB",
        "engine": _ENGINE, "tags": ["花", "植物", "花瓣", "三维", "Blender", "cosmos", "flower"],
        "inputs": {
            "size": {"type": "integer", "default": 768, "minimum": 256, "maximum": 1600},
            "petals": {"type": "integer", "default": 8, "minimum": 5, "maximum": 16},
            "seed": {"type": "integer", "default": 42, "minimum": 0, "maximum": 100000},
        },
        "required": [], "outputs": ["image", "model"], "requires": _REQUIRES,
        "example": {"size": 768, "petals": 8, "seed": 42},
    },
    "blender.scene": {
        "summary": "按几何体、位置、材质和相机参数建模并渲染 / compose a 3D scene and export GLB",
        "engine": _ENGINE, "tags": ["建模", "材质", "三维", "组合", "3D", "GLB", "Blender"],
        "inputs": {**_VIEW, "objects": {"type": "array", "items": _PRIMITIVE,
                                        "minItems": 1, "maxItems": 48}},
        "required": ["objects"], "outputs": ["image", "model"], "requires": _REQUIRES,
        "example": {"objects": [
            {"shape": "cylinder", "color": "#255254", "scale": [1.7, 1.7, 0.2]},
            {"shape": "torus", "color": "#CB9354", "position": [0, 0, 0.85],
             "metallic": 0.85, "rotate": [90, 0, 20], "scale": [1.5, 1.5, 1.5]},
            {"shape": "sphere", "color": "#F29A7C", "position": [0, 0, 0.85],
             "scale": [0.65, 0.65, 0.65]}]},
    },
    "blender.render": {
        "summary": "自动取景渲染静态模型，可导出透明背景 PNG / studio render GLB, OBJ or STL",
        "engine": _ENGINE, "tags": ["渲染", "模型", "透明", "GLB", "OBJ", "STL", "Blender"],
        "inputs": {"src": _FILE, **_VIEW}, "required": ["src"],
        "outputs": ["image"], "requires": _REQUIRES,
        "example": {"src": "gem.obj", "background": "transparent", "azimuth": -35},
    },
    "blender.turntable": {
        "summary": "绕静态模型一周渲染，输出循环 WebP 和拼图 / 360° turntable and contact sheet",
        "engine": _ENGINE, "tags": ["转台", "模型", "动画", "全角度", "WebP", "Blender"],
        "inputs": {"src": _FILE, **_VIEW,
                   "size": {"type": "integer", "minimum": 128, "maximum": 640, "default": 320},
                   "frames": {"type": "integer", "minimum": 4, "maximum": 24, "default": 12},
                   "fps": {"type": "integer", "minimum": 1, "maximum": 24, "default": 6}},
        "required": ["src"], "outputs": ["animation", "sheet"], "requires": _REQUIRES,
        "example": {"src": "gem.obj", "frames": 12, "size": 320},
    },
    "blender.convert": {
        "summary": "转换静态三维网格格式，OBJ 和 STL 仅导出几何 / convert GLB, OBJ and STL",
        "engine": "Blender", "tags": ["转换", "网格", "导出", "GLB", "OBJ", "STL", "Blender"],
        "inputs": {"src": _FILE, "format": {"type": "string", "enum": ["glb", "obj", "stl"]}},
        "required": ["src", "format"], "outputs": ["model"], "requires": _REQUIRES,
        "example": {"src": "gem.obj", "format": "glb"},
    },
}


def _validate(value, spec):
    """Keep the direct Python entry point as bounded as the workbench API."""
    kind = spec["type"]
    if kind == "object":
        props = spec["properties"]
        if (not isinstance(value, dict) or set(value) - props.keys() or
                set(spec["required"]) - value.keys()):
            raise ValueError("Missing or unexpected Blender parameter")
        for key, item in value.items():
            _validate(item, props[key])
    elif kind == "array":
        if not isinstance(value, list) or not spec["minItems"] <= len(value) <= spec["maxItems"]:
            raise ValueError("Invalid Blender array length")
        for item in value:
            _validate(item, spec["items"])
    elif kind in {"integer", "number"}:
        allowed = (int,) if kind == "integer" else (int, float)
        if type(value) not in allowed or not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError("Invalid numeric Blender parameter")
    elif (not isinstance(value, str) or not value or
          ("enum" in spec and value not in spec["enum"]) or
          ("pattern" in spec and re.fullmatch(spec["pattern"], value) is None)):
        raise ValueError("Invalid Blender string parameter")


def _copy_obj(data, target):
    # Re-emit only geometry. Blender receives no names, material references or paths.
    nv = nf = corners = 0
    with target.open("w", encoding="ascii") as out:
        for line in io.BytesIO(data):
            if len(line) > 8192:
                raise ValueError("OBJ line too long")
            fields = line.partition(b"#")[0].split()
            if not fields:
                continue
            token, rest = fields[0], fields[1:]
            if token == b"v":
                if len(rest) not in (3, 4, 6, 7):
                    raise ValueError("Expected OBJ vertex coordinates")
                coords = [float(f) for f in rest[:3]]
                if not all(abs(x) < 1e8 for x in coords):
                    raise ValueError("Invalid OBJ position")
                nv += 1
                out.write("v " + " ".join(map(str, coords)) + "\n")
            elif token == b"f":
                if not 3 <= len(rest) <= 128:
                    raise ValueError("Invalid OBJ face")
                indices = [int(f.split(b"/", 1)[0]) for f in rest]
                indices = [i if i >= 0 else nv + i + 1 for i in indices]
                if min(indices) < 1 or max(indices) > nv or len(set(indices)) < 3:
                    raise ValueError("Invalid OBJ vertex index")
                nf += 1
                corners += len(indices)
                out.write("f " + " ".join(map(str, indices)) + "\n")
            elif token not in (b"vt", b"vn", b"o", b"g", b"s", b"usemtl"):
                raise ValueError("Geometry-only OBJ required. Remove material libraries and directives")
            if nv > 500_000 or corners > 3_000_000:
                raise ValueError("OBJ geometry exceeds limits")
    if not nf:
        raise ValueError("OBJ has no faces")


def _copy_stl(data, target):
    """Normalize both STL variants into a bounded, binary triangle stream."""
    record = struct.Struct("<12fH")
    count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    with target.open("wb") as out:
        out.write(bytes(84))
        if 0 < count <= 500_000 and len(data) == 84 + count * record.size:
            for item in record.iter_unpack(memoryview(data)[84:]):
                if not all(abs(x) < 1e8 for x in item[:-1]):
                    raise ValueError("Invalid STL coordinates")
                out.write(record.pack(*item[:-1], 0))
        else:
            # Keep vertices only. Normals are recomputed by Blender from winding.
            count = 0
            vertices = []
            for line in io.BytesIO(data):
                if len(line) > 1024:
                    raise ValueError("Invalid STL line")
                fields = line.split()
                if not fields:
                    continue
                token = fields[0].lower()
                if token == b"vertex" and len(fields) == 4:
                    coords = list(map(float, fields[1:]))
                    if len(vertices) >= 9 or not all(abs(x) < 1e8 for x in coords):
                        raise ValueError("Invalid STL vertex")
                    vertices.extend(coords)
                elif token == b"endfacet":
                    if len(vertices) != 9 or count >= 500_000:
                        raise ValueError("Invalid or excessive STL facets")
                    out.write(record.pack(0, 0, 0, *vertices, 0))
                    count += 1
                    vertices.clear()
                elif token not in (b"solid", b"endsolid", b"facet", b"outer", b"endloop"):
                    raise ValueError("Unsupported STL data")
            if not count or vertices:
                raise ValueError("Empty or incomplete STL")
        out.seek(80)
        out.write(struct.pack("<I", count))


def _check_glb(data):
    """Preflight embedded static glTF, rejecting URIs, huge accessors and node cycles."""
    from PIL import Image
    if len(data) < 32:
        raise ValueError("Truncated GLB")
    magic, version, total, length, kind = struct.unpack_from("<4sIIII", data)
    end = length + 20
    if (magic != b"glTF" or version != 2 or total != len(data) or kind != 0x4E4F534A
            or end + 8 > total or length > 4_194_304 or length % 4):
        raise ValueError("Expected GLB 2.0 with a bounded JSON chunk")
    binary_size, chunk = struct.unpack_from("<II", data, end)
    if chunk != 0x004E4942 or binary_size + end + 8 != total or binary_size % 4:
        raise ValueError("Expected one embedded binary buffer")
    doc = json.loads(data[20:end].decode("utf8"))
    binary = memoryview(data)[end + 8:]

    def inspect(value, depth=0):
        if depth > 32 or (type(value) is float and not math.isfinite(value)):
            raise ValueError("Invalid GLB metadata")
        if isinstance(value, dict):
            if {"uri", "sparse"}.intersection(value):
                raise ValueError("GLB must use embedded buffers without URIs or sparse accessors")
            if set(value.get("extensions", {})) - {
                    "KHR_materials_specular", "KHR_materials_ior", "KHR_materials_unlit",
                    "KHR_materials_emissive_strength", "KHR_texture_transform"}:
                raise ValueError("Unsupported GLB extension")
            for child in value.values():
                inspect(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                inspect(child, depth + 1)

    inspect(doc)

    def lookup(table, index):
        if type(index) is not int or not 0 <= index < len(table):
            raise ValueError("Invalid GLB index")
        return table[index]

    if (doc["asset"]["version"] != "2.0" or len(doc["buffers"]) != 1
            or not 0 <= binary_size - doc["buffers"][0]["byteLength"] <= 3
            or any(doc.get(k) for k in ("animations", "skins", "cameras"))
            or len(doc.get("scenes", [])) > 1):
        raise ValueError("Only single-scene static GLB 2.0 meshes are supported")
    nodes = doc["nodes"]
    if not (0 < len(nodes) <= 512 and 0 < len(doc["meshes"]) <= 512):
        raise ValueError("Expected 1–512 nodes and meshes")
    # The BIN chunk may end in padding outside the declared buffer.
    capacity = doc["buffers"][0]["byteLength"]
    if type(capacity) is not int:
        raise ValueError("Invalid GLB buffer length")
    views = doc["bufferViews"]
    for view in views:
        start = view.get("byteOffset", 0)
        if (type(view["buffer"]) is not int or view["buffer"] != 0 or type(start) is not int
                or start < 0 or type(view["byteLength"]) is not int
                or not 1 <= view["byteLength"] <= capacity - start):
            raise ValueError("Invalid GLB buffer view")
    pixels = 0
    for item in doc.get("images", []):
        view = lookup(views, item["bufferView"])
        start = view.get("byteOffset", 0)
        with Image.open(io.BytesIO(binary[start:start + view["byteLength"]]),
                        formats=["PNG", "JPEG"]) as image:
            pixels += image.width * image.height
            if pixels > 16_777_216 or max(image.size) > 8192 or getattr(image, "is_animated", False):
                raise ValueError("GLB textures exceed limits")
    accessors = doc["accessors"]
    count = 0
    for acc in accessors:
        if type(acc["count"]) is not int or not 1 <= acc["count"] <= 3_000_000:
            raise ValueError("Invalid GLB element count")
        count += acc["count"]
        if count > 6_000_000:
            raise ValueError("Too many GLB elements")
        view = lookup(views, acc["bufferView"])
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
        unit = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}[acc["componentType"]]
        stride = view.get("byteStride", width * unit)
        first = acc.get("byteOffset", 0)
        if type(stride) is not int or type(first) is not int:
            raise ValueError("Invalid GLB accessor offset or stride")
        size = first + (acc["count"] - 1) * stride + width * unit
        if not width * unit <= stride <= 252 or first < 0 or size > view["byteLength"]:
            raise ValueError("Invalid GLB accessor size")
    costs = []
    maxima = {}
    for mesh in doc["meshes"]:
        cost = 0
        for part in mesh["primitives"]:
            if part.get("targets") or part.get("mode", 4) != 4:
                raise ValueError("Expected static triangle meshes")
            pos = lookup(accessors, part["attributes"]["POSITION"])
            if pos["type"] != "VEC3" or pos["componentType"] != 5126:
                raise ValueError("GLB positions must be floating-point vectors")
            if len(part["attributes"]) > 16 or any(
                    lookup(accessors, index)["count"] != pos["count"]
                    for index in part["attributes"].values()):
                raise ValueError("Invalid GLB attributes")
            elements = pos["count"]
            if "indices" in part:
                indices = lookup(accessors, part["indices"])
                elements = indices["count"]
                if (indices["type"] != "SCALAR" or indices["componentType"] not in (5121, 5123, 5125)
                        or indices.get("max", [0])[0] >= pos["count"]):
                    raise ValueError("Invalid GLB triangle indices")
                # The optional max may be absent or stale. Scan each accessor once,
                # then check it against every primitive's own position count.
                index = part["indices"]
                if index not in maxima:
                    view = views[indices["bufferView"]]
                    item = struct.Struct({5121: "<B", 5123: "<H", 5125: "<I"}[indices["componentType"]])
                    first = view.get("byteOffset", 0) + indices.get("byteOffset", 0)
                    step = view.get("byteStride", item.size)
                    maxima[index] = max(item.unpack_from(binary, first + i * step)[0] for i in range(elements))
                if maxima[index] >= pos["count"]:
                    raise ValueError("Invalid GLB triangle indices")
            if elements % 3:
                raise ValueError("Incomplete GLB triangle list")
            cost += pos["count"] + elements
        costs.append(cost)
    parents = {}
    for index, node in enumerate(nodes):
        for child in node.get("children", []):
            lookup(nodes, child)
            if child in parents:
                raise ValueError("Invalid GLB node hierarchy")
            parents[child] = index
    for scene in doc.get("scenes", []):
        roots = scene["nodes"]
        if not roots or len(set(roots)) != len(roots) or set(roots).intersection(parents):
            raise ValueError("Invalid GLB root nodes")
        for root in roots:
            lookup(nodes, root)
    for i in range(len(nodes)):
        for _ in range(64):
            if i not in parents:
                break
            i = parents[i]
        else:
            raise ValueError("Cyclic or too deep GLB node hierarchy")
    total_cost = sum(lookup(costs, node["mesh"]) for node in nodes if "mesh" in node)
    if not 1 <= total_cost <= 4_000_000 or sum(costs) > 4_000_000:
        raise ValueError("GLB scene is empty or exceeds geometry limits")


def _stage(src, folder):
    ext = src.suffix.lower()
    if ext not in {".glb", ".obj", ".stl"}:
        raise ValueError("Expected a static GLB, geometry-only OBJ or STL")
    with src.open("rb") as handle:
        data = handle.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024:
        raise ValueError("3D model exceeds 32 MiB")
    dest = folder / ("input" + ext)
    if ext == ".obj":
        _copy_obj(data, dest)
    elif ext == ".stl":
        _copy_stl(data, dest)
    else:
        try:
            _check_glb(data)
        except (AttributeError, KeyError, IndexError, TypeError, RecursionError, OSError, OverflowError) as error:
            raise ValueError("Invalid GLB structure or unsupported image") from error
        dest.write_bytes(data)
    return dest.name


def _turntable(folder, options):
    from PIL import Image
    images = []
    n = options["frames"]
    size = options["size"]
    columns = math.ceil(math.sqrt(n))
    if n % columns and n % (columns + 1) == 0:
        columns += 1
    rows = math.ceil(n / columns)
    for index in range(n):
        with Image.open(folder / f"view{index:02}.png") as image:
            if image.size != (size, size):
                raise RuntimeError("Blender returned incorrect frame dimensions")
            images.append(image.convert("RGBA"))
    sheet = Image.new("RGBA", (size * columns, size * rows), images[0].getpixel((0, 0)))
    for i, img in enumerate(images):
        sheet.paste(img, (size * (i % columns), size * (i // columns)))
    sheet.save(folder / "sheet.png")
    images[0].save(folder / "turntable.webp", save_all=True, append_images=images[1:],
                   duration=round(1000 / options["fps"]), loop=0, quality=92, method=4)
    return {"animation": "turntable.webp", "sheet": "sheet.png"}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("Unknown Blender operation")
    spec = SPECS[op]
    _validate(p, {"type": "object", "required": spec["required"], "properties": spec["inputs"]})
    options = {k: rule["default"] for k, rule in spec["inputs"].items() if "default" in rule}
    options.update(p)
    worker = ctx.root / "resources" / "blender" / "worker.py"
    with tempfile.TemporaryDirectory(prefix="blender_", dir=ctx.output) as tmp:
        folder = Path(tmp)
        if "src" in options:
            source = ctx.file(options["src"])
            if op == "blender.convert" and source.suffix.lower() == "." + options["format"]:
                raise ValueError("Choose a different output format")
            options["src"] = _stage(source, folder)
        job = folder / "job.json"
        job.write_text(json.dumps({"op": op, "options": options}, allow_nan=False), encoding="utf8")
        cmd = [str(ctx.tool("blender")), "--background", "--factory-startup", "--disable-autoexec",
               "--offline-mode", "--threads", "2", "--python-exit-code", "7",
               "--python", str(worker), "--", str(job)]
        allowed_env = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS",
                       "PROGRAMFILES", "PROGRAMDATA", "LOCALAPPDATA", "APPDATA",
                       "USERPROFILE", "HOME", "LANG", "LC_ALL", "PATH"}
        env = {key: value for key, value in os.environ.items() if key.upper() in allowed_env}
        env.update(BLENDER_USER_RESOURCES=tmp, BLENDER_USER_SCRIPTS=tmp, BLENDER_USER_CONFIG=tmp,
                   TMP=tmp, TEMP=tmp, TMPDIR=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
        try:
            proc = subprocess.run(cmd, cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=480, env=env,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("Blender exceeded its 480-second time budget") from error
        if proc.returncode:
            detail = proc.stdout[-1600:].decode("utf8", errors="replace").strip()
            raise RuntimeError(f"Blender failed ({proc.returncode}): {detail}")
        try:
            if op == "blender.turntable":
                outputs = _turntable(folder, options)
            elif op == "blender.convert":
                filename = "converted." + options["format"]
                converted = folder / filename
                if not 0 < converted.stat().st_size <= 32 * 1024 * 1024:
                    raise RuntimeError("Exported model is empty or exceeds 32 MiB")
                if options["format"] == "glb":
                    _check_glb(converted.read_bytes())
                outputs = {"model": filename}
            else:
                from PIL import Image
                outputs = {"image": "render.png"}
                with Image.open(folder / "render.png", formats=["PNG"]) as image:
                    if image.size != (options["size"], options["size"]):
                        raise RuntimeError("Unexpected Blender output dimensions")
                    image.verify()
                if "model" in spec["outputs"]:
                    outputs["model"] = "scene.glb"
                    _check_glb((folder / "scene.glb").read_bytes())
        except OSError as error:
            raise RuntimeError("Missing or unreadable Blender output") from error
        result = {}
        for key, name in outputs.items():
            path = ctx.out(name)
            (folder / name).replace(path)
            result[key] = str(path)
        return result
