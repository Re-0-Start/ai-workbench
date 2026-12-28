"""Headless native FreeCAD designs and constrained STEP solid exchange."""
from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile


_ENGINE = "FreeCAD / Part + Open CASCADE"
_SIZE = {"type": "number", "minimum": 8, "maximum": 1000}
_WALL = {"type": "number", "minimum": .3, "maximum": 200}
_LENGTH = {"type": "number", "minimum": .2, "maximum": 1000}
_DIMS = {"width_mm": {**_SIZE, "description": "X 外宽"},
         "depth_mm": {**_SIZE, "description": "Y 外深"},
         "height_mm": {**_SIZE, "description": "Z 外高"}}
_STEP = {"type": "string", "format": "file",
         "description": "自包含的单实体、毫米制、文本 AP214 STEP 子集，扩展名 .step 或 .stp，最多 4 MiB"}
_MEASURES = ["report", "valid", "solids", "size_mm", "bounds_mm", "volume_mm3", "area_mm2",
             "center_mm", "faces", "edges", "freecad_version", "parametric", "checks"]
_ARTIFACTS = ["fcstd", "stl", "mesh_triangles", "mesh_volume_relative_error"]

SPECS = {
    "freecad.enclosure": {
        "summary": "可编辑电子设备开口盒体、板柱和前窗 / parametric electronics enclosure",
        "tags": ["工业设计", "外壳", "建模", "电子盒", "PCB", "FreeCAD", "STEP", "STL", "FCStd"],
        "engine": _ENGINE, "requires": ["tool:freecad"],
        "inputs": {**_DIMS, "wall_mm": {**_WALL, "description": "四侧壁厚"},
                   "floor_mm": {**_WALL, "description": "底板厚度"},
                   "posts": {"type": "object", "additionalProperties": False,
                             "description": "四根对称空心板柱。inset 为中心至对应外边距离，高度从底板内表面起算",
                             "properties": {"inset_x_mm": _LENGTH, "inset_y_mm": _LENGTH,
                                            "outer_mm": _LENGTH, "bore_mm": _LENGTH, "height_mm": _LENGTH},
                             "required": ["inset_x_mm", "inset_y_mm", "outer_mm", "bore_mm", "height_mm"]},
                   "opening": {"type": "object", "additionalProperties": False,
                               "description": "前侧居中矩形窗，sill 为窗口下缘距底板内表面的高度",
                               "properties": {"width_mm": _LENGTH, "height_mm": _LENGTH, "sill_mm": _LENGTH},
                               "required": ["width_mm", "height_mm", "sill_mm"]}},
        "required": ["width_mm", "depth_mm", "height_mm", "wall_mm", "floor_mm"],
        "outputs": [*_MEASURES, *_ARTIFACTS, "step", "analytic_volume_mm3"],
        "example": {"width_mm": 110, "depth_mm": 72, "height_mm": 30, "wall_mm": 2, "floor_mm": 3,
                    "posts": {"inset_x_mm": 10, "inset_y_mm": 10, "outer_mm": 7, "bore_mm": 3, "height_mm": 6},
                    "opening": {"width_mm": 24, "height_mm": 10, "sill_mm": 5}},
    },
    "freecad.angle_support": {
        "summary": "可编辑显示器件直角支架和对称圆孔 / parametric L-shaped display support",
        "tags": ["三维建模", "支架", "角架", "工业设计", "实体", "FreeCAD", "STEP", "FCStd", "STL"],
        "engine": _ENGINE, "requires": ["tool:freecad"],
        "inputs": {**_DIMS, "thickness_mm": {**_WALL, "description": "水平板和竖直板的统一厚度"},
                   "holes": {"type": "object", "additionalProperties": False,
                             "description": "水平板和竖直板各两个孔，沿 X 对称排列，给出直径和孔心距",
                             "properties": {"diameter_mm": _LENGTH, "spacing_mm": _LENGTH},
                             "required": ["diameter_mm", "spacing_mm"]}},
        "required": ["width_mm", "depth_mm", "height_mm", "thickness_mm"],
        "outputs": [*_MEASURES, *_ARTIFACTS, "step", "analytic_volume_mm3"],
        "example": {"width_mm": 72, "depth_mm": 36, "height_mm": 48, "thickness_mm": 4,
                    "holes": {"diameter_mm": 5, "spacing_mm": 54}},
    },
    "freecad.step_inspect": {
        "summary": "读取 STEP 单实体尺寸、重心、表面积与体积 / inspect STEP solid geometry",
        "tags": ["STEP", "STP", "三维模型", "实体检查", "体积", "几何中心", "包围盒"],
        "engine": _ENGINE, "requires": ["tool:freecad"],
        "inputs": {"src": _STEP}, "required": ["src"], "outputs": [*_MEASURES, "source"],
        "example": {"src": "enclosure.step"},
    },
    "freecad.step_convert": {
        "summary": "STEP 静态实体转 FreeCAD 文档与 STL 网格 / convert STEP to FCStd and STL",
        "tags": ["格式转换", "实体", "STEP", "STP", "FreeCAD", "FCStd", "STL"],
        "engine": _ENGINE, "requires": ["tool:freecad"],
        "inputs": {"src": _STEP}, "required": ["src"], "outputs": [*_MEASURES, *_ARTIFACTS, "source"],
        "example": {"src": "support.step"},
    },
}


def _validate(values, fields, required):
    if not isinstance(values, dict) or not set(required) <= values.keys() <= fields.keys():
        raise ValueError("FreeCAD 参数缺失或含有未知字段")
    for key, value in values.items():
        spec = fields[key]
        if spec["type"] == "object":
            _validate(value, spec["properties"], spec["required"])
        elif spec["type"] == "number":
            if type(value) not in (int, float) or not spec["minimum"] <= value <= spec["maximum"]:
                raise ValueError(f"{key} 的尺寸超出范围")
        elif not isinstance(value, str) or not value:
            raise ValueError("需要工作区中的 STEP 文件")


def _volume(op, p):
    """Independent analytic check before launching any modeling process."""
    w, d, h = p["width_mm"], p["depth_mm"], p["height_mm"]
    if op == "freecad.angle_support":
        s = p["thickness_mm"]
        if min(d, h) - s < 1:
            raise ValueError("支架伸出部分的尺寸过小")
        volume = w*s*(d+h-s)
        if "holes" in p:
            diameter, spacing = p["holes"]["diameter_mm"], p["holes"]["spacing_mm"]
            if min(spacing-diameter, w-spacing-diameter, d-s-diameter, h-s-diameter) < .01:
                raise ValueError("支架圆孔相交、越界或侵入另一侧板")
            volume -= math.pi*diameter**2*s
        return volume
    s, floor = p["wall_mm"], p["floor_mm"]
    if min(w-2*s, d-2*s, h-floor) < 2:
        raise ValueError("盒体内腔每个方向至少需 2 mm")
    volume = w*d*h-(w-2*s)*(d-2*s)*(h-floor)
    if "opening" in p:
        q = p["opening"]
        if min(w-2*s-q["width_mm"], h-floor-q["height_mm"]-q["sill_mm"]) < .01:
            raise ValueError("前窗越过侧壁或上缘")
        volume -= s*q["width_mm"]*q["height_mm"]
    if "posts" in p:
        q = p["posts"]
        x, y, outer, bore = q["inset_x_mm"], q["inset_y_mm"], q["outer_mm"], q["bore_mm"]
        if min(outer-bore, x-s-outer/2, y-s-outer/2, w-2*x-outer, d-2*y-outer,
               h-floor-q["height_mm"]) < .01:
            raise ValueError("板柱的内外径、间距、距壁尺寸或高度无效")
        volume += math.pi*(outer**2-bore**2)*q["height_mm"]
    return volume


# Single, self-contained AP214 analytic solid only. Rebuild from a small vocabulary
# of neutral Part 21 tokens. Do not pass input names, free text, paths or headers
# to FreeCAD. Assemblies, document links, scripting formats and external geometry
# are outside this subset.
_STEP_NAMES = {
    "ADVANCED_BREP_SHAPE_REPRESENTATION", "ADVANCED_FACE", "APPLICATION_CONTEXT",
    "APPLICATION_PROTOCOL_DEFINITION", "AXIS2_PLACEMENT_3D", "AXIS2_PLACEMENT_2D",
    "CARTESIAN_POINT", "CIRCLE", "CLOSED_SHELL", "CYLINDRICAL_SURFACE", "DIRECTION",
    "EDGE_CURVE", "EDGE_LOOP", "FACE_BOUND", "FACE_OUTER_BOUND",
    "GEOMETRIC_REPRESENTATION_CONTEXT", "GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT",
    "GLOBAL_UNIT_ASSIGNED_CONTEXT", "LENGTH_MEASURE", "LENGTH_UNIT", "LINE",
    "MANIFOLD_SOLID_BREP", "NAMED_UNIT", "ORIENTED_EDGE", "PLANE", "PLANE_ANGLE_UNIT",
    "PRODUCT", "PRODUCT_CONTEXT", "PRODUCT_DEFINITION", "PRODUCT_DEFINITION_CONTEXT",
    "PRODUCT_DEFINITION_FORMATION", "PRODUCT_DEFINITION_SHAPE", "PRODUCT_RELATED_PRODUCT_CATEGORY",
    "REPRESENTATION_CONTEXT", "SHAPE_DEFINITION_REPRESENTATION", "SI_UNIT", "SOLID_ANGLE_UNIT",
    "UNCERTAINTY_MEASURE_WITH_UNIT", "VECTOR", "VERTEX_POINT", "ELLIPSE", "SPHERICAL_SURFACE",
    "TOROIDAL_SURFACE", "CONICAL_SURFACE", "PCURVE", "SURFACE_CURVE", "SEAM_CURVE",
    "PARAMETRIC_REPRESENTATION_CONTEXT", "DEFINITIONAL_REPRESENTATION", "REPRESENTATION_ITEM",
}
_TOKEN = (r"(?P<name>[A-Z][A-Z0-9_]*)(?=\()|(?P<ref>#[1-9][0-9]{0,5})|"
          r"(?P<number>[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:E[+-]?[0-9]+)?)|"
          r"\.(?:T|F|MILLI|METRE|RADIAN|STERADIAN|PCURVE_S1|PCURVE_S2|CURVE_3D)\.|''|[(),$*]")
_NEUTRAL_HEADER = (
    "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('Geometric solid'),'2;1');\n"
    "FILE_NAME('','',(''),(''),'','','');\n"
    "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n"
)


def _safe_step(path):
    limit = 4*1024**2
    if path.suffix.lower() not in {".step", ".stp"} or not 0 < path.stat().st_size <= limit:
        raise ValueError("仅接受 4 MiB 以内的 .step 或 .stp 文件")
    with path.open("rb") as stream:
        data = stream.read(limit+1)
    if (len(data) > limit or re.search(rb"[^\x20-\x7E\t\r\n]", data) or b"/*" in data
            or b"\\" in data or data.count(b"ENDSEC;") != 2):
        raise ValueError("仅支持可独立读取且不含转义、注释或外部引用的文本 STEP")
    header, section, end = data.decode("ascii").split("ENDSEC;")
    if (len(header) > 16_384 or not re.match(r"^\s*ISO-10303-21;\s*HEADER;", header)
            or not re.search(r"\bFILE_SCHEMA\s*\(\s*\(\s*'AUTOMOTIVE_DESIGN(?:\s*\{[ 0-9]+\})?'\s*\)\s*\);\s*$", header)
            or end.strip() != "END-ISO-10303-21;" or not section.strip().startswith("DATA;")):
        raise ValueError("需要文本 AP214 AUTOMOTIVE_DESIGN 单实体文件")
    # Strip all string content, including product names, before parsing entities.
    section = re.sub(r"'[^']*'", "''", section.strip()[5:])
    items = re.sub(r"[\t\r\n ]+", "", section).split(";")
    if not 1 < len(items) <= 25_001 or items[-1]:
        raise ValueError("STEP 实体记录异常或超过 25000 条")
    tokens = re.compile(_TOKEN)
    graph, normalized = {}, []
    budget = 350_000
    for row in items[:-1]:
        match = re.fullmatch(r"(#[1-9][0-9]{0,5})=(.{1,16384})", row)
        if not match or match[1] in graph:
            raise ValueError("STEP 记录无效、过长或编号重复")
        key, entity = match.groups()
        graph[key] = set()
        pos = depth = 0
        while pos < len(entity):
            token = tokens.match(entity, pos)
            budget -= 1
            if not token or budget < 0:
                raise ValueError("STEP 中存在未支持的标记或记录过多")
            value = token[0]
            if token.lastgroup == "name" and value not in _STEP_NAMES:
                raise ValueError("存在未支持的 STEP 类型，仅接受简单单实体几何")
            if token.lastgroup == "number" and (len(value) > 40 or abs(float(value)) > 1e8):
                raise ValueError("STEP 数值越界")
            if token.lastgroup == "ref":
                graph[key].add(value)
            depth += (value == "(") - (value == ")")
            if not 0 <= depth <= 12:
                raise ValueError("STEP 括号嵌套异常")
            pos = token.end()
        if depth or not entity.endswith(")"):
            raise ValueError("STEP 记录未闭合")
        normalized.append(row+";")
    if any(not refs <= graph.keys() for refs in graph.values()):
        raise ValueError("STEP 存在缺失的引用")
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError("STEP 不允许循环引用") from exc
    body = "\n".join(normalized)
    if (body.count("MANIFOLD_SOLID_BREP(") != 1 or body.count("CLOSED_SHELL(") != 1
            or body.count("LENGTH_UNIT(") != 1 or body.count("SI_UNIT(.MILLI.,.METRE.)") != 1
            or body.count(".METRE.") != 1 or body.count("ADVANCED_FACE(") > 2048):
        raise ValueError("仅支持一个闭合壳体的毫米制实体，最多 2048 个面")
    clean = _NEUTRAL_HEADER + body + "\nENDSEC;\nEND-ISO-10303-21;\n"
    return clean.encode("ascii"), {"schema": "AUTOMOTIVE_DESIGN", "unit": "mm",
                                   "entities": len(normalized), "bytes": len(data)}


def _environment(work, executable):
    keep = {"SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT", "PROCESSOR_ARCHITECTURE",
            "NUMBER_OF_PROCESSORS", "SYSTEMDRIVE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    paths = [str(executable.parent)]
    if os.name == "nt":
        paths += [str(Path(env["SYSTEMROOT"])/"System32"), env["SYSTEMROOT"]]
    else:
        paths += ["/usr/bin", "/bin"]
    env.update(PATH=os.pathsep.join(paths), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
               QT_QPA_PLATFORM="offscreen", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
    for key in ("FREECAD_USER_HOME", "FREECAD_USER_TEMP", "FREECAD_USER_DATA", "APPDATA", "LOCALAPPDATA",
                "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                "XDG_DATA_HOME"):
        folder = work/"profile"/key
        folder.mkdir(parents=True)
        env[key] = str(folder)
    return env


def _execute(work, executable):
    env = _environment(work, executable)
    # The Windows distribution ships its own Python API. The embedded CLI
    # interpreter may ignore PYTHONDONTWRITEBYTECODE during application startup.
    # Use the isolated bundled interpreter when available, never a PATH Python.
    python = executable.parent/"python.exe"
    module = executable.parent/"FreeCAD.pyd"
    if (os.name == "nt" and all(f.is_file() and not f.is_symlink()
                               and f.resolve().parent == executable.parent for f in (python, module))):
        cmd = [str(python), "-I", "-B", "worker.py"]
        runner = "FreeCAD Python API"
    else:
        # Relative ASCII arguments also work under non-ASCII Windows folders.
        cmd = [str(executable), "--user-cfg", "profile/user.cfg", "--system-cfg", "profile/system.cfg",
               "worker.py"]
        runner = "FreeCADCmd"
    try:
        child = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FreeCAD 后台任务超时，已终止") from exc
    response = work/"response.json"
    if child.returncode or not response.is_file() or response.stat().st_size > 65536:
        raise RuntimeError(f"{runner} 未生成有效结果，退出码 {child.returncode}")
    message = json.loads(response.read_text(encoding="utf-8"))
    if not message["ok"]:
        raise RuntimeError("FreeCAD 几何处理失败，阶段 {stage}，{kind}，行 {line}".format(**message))
    return {**message["stats"], "runner": runner}


def _check_files(work, files, stats):
    for name in files.values():
        target = work/name
        if not target.is_file() or not 0 < target.stat().st_size <= 32*1024**2:
            raise RuntimeError("FreeCAD 输出缺失或超过 32 MiB")
    if "stl" in files:
        # Keep the handoff consistent with the worker's mesh quality limits.
        triangles = stats.get("mesh_triangles")
        error = stats.get("mesh_volume_relative_error")
        if (type(triangles) is not int or not 4 <= triangles <= 200_000
                or type(error) not in (int, float) or not 0 <= error <= .003):
            raise RuntimeError("FreeCAD 网格面数或体积偏差超出允许范围")
        stl = work/files["stl"]
        with stl.open("rb") as stream:
            header = stream.read(84)
        if (len(header) != 84 or struct.unpack_from("<I", header, 80)[0] != triangles
                or stl.stat().st_size != 84+50*triangles):
            raise RuntimeError("STL 记录长度校验失败")
        with zipfile.ZipFile(work/files["fcstd"]) as doc:
            if (doc.namelist().count("Document.xml") != 1 or not doc.getinfo("Document.xml").file_size
                    or doc.testzip() is not None):
                raise RuntimeError("FCStd 文档结构校验失败")


def run(op: str, p: dict, ctx) -> dict:
    spec = SPECS.get(op)
    if not spec:
        raise ValueError("未知的 FreeCAD 操作")
    _validate(p, spec["inputs"], spec["required"])
    files, job = {}, {"op": op, "params": {}}
    step = None
    if "src" in p:
        step, source = _safe_step(ctx.file(p["src"]))
    else:
        expected = _volume(op, p)
        job["params"] = p
        files["step"] = "model.step"
    if op != "freecad.step_inspect":
        files.update(stl="model.stl", fcstd="model.FCStd")
    exe = Path(ctx.tool("freecad")).resolve()
    with tempfile.TemporaryDirectory(dir=ctx.output, prefix="fc_") as temporary:
        work = Path(temporary).resolve()
        shutil.copyfile(ctx.root/"resources/freecad/worker.py", work/"worker.py")
        (work/"job.json").write_text(json.dumps(job, allow_nan=False), encoding="utf-8")
        if step is not None:
            (work/"source.step").write_bytes(step)
        stats = _execute(work, exe)
        if step is None:
            target = [p["width_mm"], p["depth_mm"], p["height_mm"]]
            if (math.dist(target, stats["size_mm"]) > 1e-5
                    or not math.isclose(stats["volume_mm3"], expected, rel_tol=1e-7, abs_tol=1e-5)):
                raise RuntimeError("解析几何与导出实体的体积或外形尺寸不一致")
            stats.update(analytic_volume_mm3=expected, parameters=p)
        else:
            stats["source"] = source
        _check_files(work, files, stats)
        report = ctx.out("solid.json")
        report.write_text(json.dumps(stats, ensure_ascii=False, allow_nan=False, indent=2)+"\n",
                          encoding="utf-8")
        outputs = {key: ctx.out(filename) for key, filename in files.items()}
        for key, target in outputs.items():
            shutil.copyfile(work/files[key], target)
    return {**stats, "report": str(report), **{k: str(v) for k, v in outputs.items()}}
