"""Local panel design, model diagnostics and passive path review. No device I/O."""
from __future__ import annotations

from collections import Counter
import io
import json
import math
import re
import struct


_COORD = {"type": "number", "minimum": -1e7, "maximum": 1e7}
_POINT = {"type": "array", "minItems": 3, "maxItems": 3, "items": _COORD,
          "description": "XYZ 坐标，单位 mm"}
_HOLE = {"type": "object", "additionalProperties": False,
         "properties": {"x_mm": {"type": "number", "minimum": 0, "maximum": 5000},
                        "y_mm": {"type": "number", "minimum": 0, "maximum": 5000},
                        "diameter_mm": {"type": "number", "minimum": 0.1, "maximum": 5000}},
         "required": ["x_mm", "y_mm", "diameter_mm"]}
_PANEL = {"width_mm": 116, "height_mm": 72, "thickness_mm": 2, "radius_mm": 8,
          "holes": [{"x_mm": 10, "y_mm": 10, "diameter_mm": 4},
                    {"x_mm": 106, "y_mm": 10, "diameter_mm": 4},
                    {"x_mm": 10, "y_mm": 62, "diameter_mm": 4},
                    {"x_mm": 106, "y_mm": 62, "diameter_mm": 4},
                    {"x_mm": 58, "y_mm": 36, "diameter_mm": 26}]}
_DXF_DEPS = ["py:ezdxf", "py:numpy"]
_FACE_LIMIT = 200_000

SPECS = {
    "cad.panel": {
        "summary": "电子设备面板参数化设计与尺寸图 / parametric panel DXF, SVG and STL",
        "engine": "ezdxf + Python", "tags": ["机械制图", "面板", "通孔", "圆角", "CAD", "实体", "DXF", "STL"],
        "inputs": {
            "width_mm": {"type": "number", "minimum": 1, "maximum": 5000},
            "height_mm": {"type": "number", "minimum": 1, "maximum": 5000},
            "thickness_mm": {"type": "number", "minimum": 0.1, "maximum": 500},
            "radius_mm": {"type": "number", "minimum": 0, "maximum": 2500, "default": 0,
                          "description": "四个外角的统一半径，最大为短边的一半"},
            "holes": {"type": "array", "items": _HOLE, "maxItems": 20, "default": [],
                      "description": "圆形通孔，孔心位置以左下角为原点，X 向右、Y 向上，单位 mm"}
        },
        "required": ["width_mm", "height_mm", "thickness_mm"],
        "outputs": ["dxf", "svg", "stl", "report", "area_mm2", "volume_mm3", "perimeter_mm", "mesh"],
        "requires": _DXF_DEPS, "example": _PANEL,
    },
    "cad.stl_inspect": {
        "summary": "STL 三角网格体积、开边与绕向检查 / STL mesh inspection",
        "engine": "Python", "tags": ["3D", "三角面", "体积", "拓扑", "STL", "网格", "包围盒"],
        "inputs": {"src": {"type": "string", "format": "file",
                           "description": "ASCII 或二进制 STL，最多 20 万面，按毫米解读坐标"}},
        "required": ["src"], "requires": [], "example": {"src": "out/panel.stl"},
        "outputs": ["report", "format", "triangles", "bounds_mm", "area_mm2", "volume_mm3",
                    "boundary_edges", "nonmanifold_edges", "orientation_conflicts", "closed_oriented"],
    },
    "cad.dxf_inspect": {
        "summary": "DXF 模型空间图层、几何长度与范围 / inspect DXF layers and bounds",
        "engine": "ezdxf + Python", "tags": ["二维图纸", "CAD", "DXF", "轮廓", "图元", "尺寸", "图层"],
        "inputs": {"src": {"type": "string", "format": "file",
                           "description": "文本 DXF，最多 8 MiB。几何统计使用原图单位"}},
        "required": ["src"], "requires": _DXF_DEPS, "example": {"src": "out/panel.dxf"},
        "outputs": ["report", "unit", "entities", "layers", "geometry_complete", "skipped", "length", "bounds"],
    },
    "cam.path_report": {
        "summary": "离线折线路径模拟、范围和匀速耗时 / offline XYZ polyline simulation",
        "engine": "Python", "tags": ["CNC", "CAM", "轨迹", "路径长度", "几何", "仿真", "时间估算"],
        "inputs": {
            "points_mm": {"type": "array", "items": _POINT, "minItems": 2, "maxItems": 5000},
            "closed": {"type": "boolean", "default": False, "description": "将末点连回起点"},
            "speed_mm_min": {"type": "number", "minimum": 0.001, "maximum": 1e8,
                             "description": "仅用于理论匀速耗时，缺省时不计算"},
            "envelope_mm": {"type": "object", "properties": {"min": _POINT, "max": _POINT},
                            "required": ["min", "max"], "additionalProperties": False,
                            "description": "可选的 XYZ 参考范围，包含边界，越界点以零起始索引返回"}
        },
        "required": ["points_mm"], "requires": [],
        "outputs": ["report", "svg", "length_mm", "bounds_mm", "duration_s", "segments",
                    "outside_indices", "outside_length_mm", "outside_duration_s", "ascent_mm", "descent_mm"],
        "example": {"points_mm": [[0, 0, 0], [24, 0, 0], [32, 6, 0], [32, 18, 5],
                                  [24, 24, 5], [0, 24, 5], [-8, 18, 5], [-8, 6, 0]],
                    "closed": True, "speed_mm_min": 114,
                    "envelope_mm": {"min": [-10, -2, 0], "max": [34, 26, 3]}},
    },
    "cam.gcode_lint": {
        "summary": "只读 G 代码语法与路径前缀诊断 / read-only G-code lint",
        "engine": "Python", "tags": ["CNC", "CAM", "G-code", "静态检查", "离线", "轨迹", "诊断"],
        "inputs": {
            "src": {"type": "string", "format": "file",
                    "description": "本地 UTF-8 文本 .nc/.ngc/.tap/.gcode/.txt，最多 2 MiB。仅分析明确支持的语法子集"},
            "start_mm": {**_POINT, "default": [0, 0, 0],
                         "description": "离线几何计算的起点 XYZ，单位 mm"}
        },
        "required": ["src"], "requires": [], "example": {"src": "review.txt"},
        "outputs": ["report", "complete", "diagnostics", "segments", "prefix_bounds_mm", "prefix_length_mm",
                    "rapid_length_mm", "known_feed_time_s", "duration_s"],
    },
}


def _number(value, minimum, maximum, field):
    if (type(value) not in (int, float) or not minimum <= value <= maximum
            or not math.isfinite(value)):
        raise ValueError(f"{field} 必须是 {minimum} 至 {maximum} 范围内的有限数字")
    return float(value)


def _point(value):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError("需要 [X, Y, Z] 三维坐标")
    return tuple(_number(v, -1e7, 1e7, "XYZ") for v in value)


def _input(ctx, src, suffixes, mib):
    path = ctx.file(src)
    if path.suffix.lower() not in suffixes or not 0 < path.stat().st_size <= mib * 1024**2:
        raise ValueError(f"文件应为 {', '.join(suffixes)} 格式且大小不超过 {mib} MiB")
    with path.open("rb") as stream:
        data = stream.read(mib * 1024**2 + 1)
    if len(data) > mib * 1024**2:
        raise ValueError("读取时文件超出大小限制")
    return data


def _report(ctx, name, info, **files):
    path = ctx.out(name)
    path.write_text(json.dumps(info, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8")
    return {**info, "report": str(path), **{k: str(v) for k, v in files.items()}}


def _extend(bounds, point):
    for i, coordinate in enumerate(point):
        bounds[0][i] = min(bounds[0][i], coordinate)
        bounds[1][i] = max(bounds[1][i], coordinate)


def _bounds(points):
    box = [list(points[0]), list(points[0])]
    for point in points[1:]:
        _extend(box, point)
    return box


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1], a[2]-b[2]


def _cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])


# STL uses little-endian float32 vertices. Strict record sizing takes precedence
# over a "solid" prefix, since binary STL headers can contain arbitrary text.
def _ascii_faces(data):
    def nonblank():
        for line in io.BytesIO(data):
            if len(line) > 4096:
                raise ValueError("ASCII STL 行过长")
            if line.strip():
                yield line.strip()

    records = nonblank()

    def take(expected):
        value = next(records, b"").lower().split()
        if value[:len(expected)] != expected:
            raise ValueError("ASCII STL 结构异常或内容截断")
        return value

    take([b"solid"])
    for line in records:
        parts = line.lower().split()
        if parts[:1] == [b"endsolid"]:
            if next(records, None) is not None:
                raise ValueError("仅支持单个 ASCII STL solid")
            return
        if (parts[:2] != [b"facet", b"normal"] or len(parts) != 5
                or not all(math.isfinite(float(x)) for x in parts[2:])):
            raise ValueError("ASCII STL 面法向量格式异常")
        if take([b"outer", b"loop"]) != [b"outer", b"loop"]:
            raise ValueError("ASCII STL outer loop 格式异常")
        triangle = []
        for _ in range(3):
            vertex = take([b"vertex"])
            if len(vertex) != 4:
                raise ValueError("ASCII STL 顶点坐标格式异常")
            triangle.append(tuple(float(x) for x in vertex[1:]))
        if take([b"endloop"]) != [b"endloop"] or take([b"endfacet"]) != [b"endfacet"]:
            raise ValueError("ASCII STL 面结束符异常")
        yield triangle
    raise ValueError("ASCII STL 缺少 endsolid")


def _binary_faces(data):
    for record in struct.iter_unpack("<12fH", memoryview(data)[84:]):
        if not all(math.isfinite(v) for v in record[:3]):
            raise ValueError("STL 法向量含非有限值")
        yield record[3:6], record[6:9], record[9:12]


def _stl_stats(data):
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else -1
    if n >= 0 and len(data) == 84 + 50*n:
        if n > _FACE_LIMIT:
            raise ValueError("STL 超出 20 万三角面限制")
        fmt, faces = "binary", _binary_faces(data)
    elif data.lstrip()[:5].lower() == b"solid" and b"\0" not in data:
        fmt, faces = "ascii", _ascii_faces(data)
    else:
        raise ValueError("STL 头或记录长度异常")

    vertices, edges = {}, {}
    area = volume6 = 0.0
    count = degenerate = 0
    for count, (a, b, c) in enumerate(faces, 1):
        if count > _FACE_LIMIT:
            raise ValueError("STL 超出 20 万三角面限制")
        if count == 1:
            origin = a
            bounds = [list(a), list(a)]
        for v in (a, b, c):
            if not all(abs(x) <= 1e12 for x in v):
                raise ValueError("STL 顶点坐标非有限或超出范围")
            _extend(bounds, v)
        cross = _cross(_sub(b, a), _sub(c, a))
        twice_area = math.hypot(*cross)
        if not twice_area:
            degenerate += 1
            continue
        area += twice_area/2
        volume6 += sum(x*y for x, y in zip(_sub(a, origin), cross))
        i, j, k = (vertices.setdefault(v, len(vertices)) for v in (a, b, c))
        for u, v in ((i, j), (j, k), (k, i)):
            key = (u, v) if u < v else (v, u)
            incidence, winding = edges.get(key, (0, 0))
            edges[key] = incidence+1, winding+(1 if u < v else -1)
    if not count:
        raise ValueError("STL 不含三角面")
    boundary = sum(n == 1 for n, _ in edges.values())
    nonmanifold = sum(n > 2 for n, _ in edges.values())
    conflict = sum(n == 2 and w != 0 for n, w in edges.values())
    closed = not (boundary or nonmanifold or conflict or degenerate) and volume6 != 0
    return {"format": fmt, "triangles": count, "vertices": len(vertices), "bounds_mm": bounds,
            "area_mm2": area, "volume_mm3": abs(volume6)/6 if closed else None,
            "signed_volume_mm3": volume6/6 if closed else None,
            "boundary_edges": boundary, "nonmanifold_edges": nonmanifold,
            "orientation_conflicts": conflict, "degenerate_faces": degenerate,
            "euler_characteristic": len(vertices) - len(edges) + count - degenerate,
            "closed_oriented": closed,
            "scope": "坐标按毫米解读，边以顶点坐标完全相同判定。体积为有向四面体求和的绝对值，未检测自交或嵌套壳体。"}


def _f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def _panel_mesh(w, h, r, thickness, holes, subdivisions=24):
    """Sweep a common X grid and triangulate the material between adjacent holes.

    At a hole's left/right tip the neighboring strip can have fewer boundaries.
    Splitting that side at every tip prevents T-junctions in both surface caps.
    """
    t = _f32(thickness)
    blob = bytearray(b"AIWB / electronics panel / coordinates in mm".ljust(84, b"\0"))

    def triangle(a, b, c):
        if len(blob) >= 84 + _FACE_LIMIT*50:
            raise ValueError("面板所需网格超出 20 万三角面限制")
        n = _cross(_sub(b, a), _sub(c, a))
        norm = math.hypot(*n)
        if not norm:
            raise ValueError("面板细节超出 STL 的单精度坐标分辨率")
        blob.extend(struct.pack("<12fH", *(v/norm for v in n), *a, *b, *c, 0))

    def cap(a, b, c):
        triangle((*a, t), (*b, t), (*c, t))
        triangle((*a, 0), (*c, 0), (*b, 0))

    def wall(a, b):
        if a != b:
            triangle((*a, 0), (*b, 0), (*b, t))
            triangle((*a, 0), (*b, t), (*a, t))

    # Grid coordinates are quantized before triangulation so that each shared
    # vertex has exactly one representation in the final binary file.
    xs = {0., _f32(w)}
    for i in range(subdivisions+1):
        cosine = 0.0 if i == subdivisions else math.cos(i*math.pi/(2*subdivisions))
        dx = r*(1-cosine)
        xs.update((_f32(dx), _f32(w-dx)))
        for x, _, radius in holes:
            xs.update((_f32(x-radius*cosine), _f32(x+radius*cosine)))
    holes = sorted(holes, key=lambda p: p[1])

    def section(x):
        dx = max(0., r-x, x-(w-r))
        margin = r if x in (0., _f32(w)) else r-math.sqrt(max(0., r*r-dx*dx))
        outside = _f32(margin), _f32(h-margin)
        inner, tips = {}, []
        for index, (cx, cy, radius) in enumerate(holes):
            left, right = _f32(cx-radius), _f32(cx+radius)
            if left <= x <= right:
                if x == left or x == right:
                    dy = 0.
                    tips.append(_f32(cy))
                else:
                    dy = math.sqrt(max(0., radius**2-(x-cx)**2))
                inner[index] = _f32(cy-dy), _f32(cy+dy)
        return x, outside, inner, tips

    sections = iter(section(x) for x in sorted(xs))
    x0, outer0, holes0, tips0 = next(sections)
    wall((x0, outer0[1]), (x0, outer0[0]))
    for x1, outer1, holes1, tips1 in sections:
        low0, low1 = outer0[0], outer1[0]
        common = sorted(holes0.keys() & holes1.keys())
        for index in [*common, None]:
            if index is None:
                high0, high1 = outer0[1], outer1[1]
            else:
                high0, high1 = holes0[index][0], holes1[index][0]
            if low0 > high0 or low1 > high1:
                raise ValueError("STL 截面重叠或超出单精度坐标分辨率")
            a, b, c, d = (x0, low0), (x1, low1), (x1, high1), (x0, high0)
            wall(a, b)
            wall(c, d)
            ys0 = [low0, *(y for y in tips0 if low0 < y < high0), high0]
            ys1 = [low1, *(y for y in tips1 if low1 < y < high1), high1]
            for bot, top in zip(ys1, ys1[1:]):
                if bot < top:
                    cap(a, (x1, bot), (x1, top))
            for bot, top in zip(ys0, ys0[1:]):
                if bot < top:
                    cap(c, (x0, top), (x0, bot))
            if index is not None:
                low0, low1 = holes0[index][1], holes1[index][1]
        x0, outer0, holes0, tips0 = x1, outer1, holes1, tips1
    wall((x0, outer0[0]), (x0, outer0[1]))
    struct.pack_into("<I", blob, 80, (len(blob)-84)//50)
    return blob


def _panel_dxf(path, w, h, r, holes):
    import ezdxf
    doc = ezdxf.new("R2010", units=4)
    doc.layers.add("OUTLINE", color=7)
    doc.layers.add("HOLES", color=4)
    model = doc.modelspace()
    outline = {"layer": "OUTLINE"}
    for a, b in (((r, 0), (w-r, 0)), ((w, r), (w, h-r)),
                 ((w-r, h), (r, h)), ((0, h-r), (0, r))):
        if a != b:
            model.add_line(a, b, dxfattribs=outline)
    if r:
        for center, angle in (((w-r, r), 270), ((w-r, h-r), 0),
                              ((r, h-r), 90), ((r, r), 180)):
            model.add_arc(center, r, angle, angle+90, dxfattribs=outline)
    for x, y, radius in holes:
        model.add_circle((x, y), radius, dxfattribs={"layer": "HOLES"})
    doc.set_modelspace_vport(height=max(h, w)*1.3, center=(w/2, h/2))
    doc.saveas(path)


def _quadrants(cx, cy, radius, start, sweep):
    """XY extrema of a signed circular arc in radians, endpoints handled separately."""
    for index, (u, v) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
        angle = index*math.pi/2
        progress = ((angle-start) if sweep > 0 else (start-angle)) % math.tau
        if progress <= abs(sweep) + 1e-12:
            yield cx+radius*u, cy+radius*v


def _dxf_primitive(entity):
    kind = entity.dxftype()
    dxf = entity.dxf
    if kind == "LINE":
        a, b = tuple(dxf.start), tuple(dxf.end)
        return math.dist(a, b), [a, b]
    cx, cy, cz = dxf.center
    r = dxf.radius
    if not 0 < r <= 1e12:
        raise ValueError("圆或圆弧半径无效")
    if kind == "CIRCLE":
        return math.tau*r, [(cx-r, cy-r, cz), (cx+r, cy+r, cz)]
    if kind != "ARC":
        raise ValueError("多段线包含未知几何图元")
    start = math.radians(dxf.start_angle)
    delta = dxf.end_angle - dxf.start_angle
    sweep = math.radians(delta % 360) or (math.tau if delta else 0.)
    pts = [tuple(entity.start_point), tuple(entity.end_point)]
    pts.extend((x, y, cz) for x, y in _quadrants(cx, cy, r, start, sweep))
    return r*sweep, pts


def _drawing_stats(data):
    import ezdxf
    from ezdxf.filemanagement import dxf_stream_info
    data = data.removeprefix(b"\xef\xbb\xbf")
    if (b"\0" in data or b"SECTION" not in data or not data.rstrip().endswith(b"EOF")
            or data.count(b"\n") > 400_000 or any(len(line) > 16_384 for line in io.BytesIO(data))):
        raise ValueError("需要有效且完整的文本 DXF，最多 40 万行，每行不超过 16 KiB")
    try:
        info = dxf_stream_info(io.StringIO(data.decode("latin-1"), newline=None))
        doc = ezdxf.read(io.StringIO(data.decode(info.encoding), newline=None))
        entities, layers, skipped = Counter(), Counter(), Counter()
        length = 0.
        bounds = None
        primitives = 0
        for i, entity in enumerate(doc.modelspace(), 1):
            if i > 50_000 or len(layers) > 1024:
                raise ValueError("模型空间超过图元或图层统计限额")
            kind = entity.dxftype()
            entities[kind] += 1
            layers[entity.dxf.layer] += 1
            if kind not in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE"):
                skipped[kind] += 1
                continue
            if kind != "LINE" and tuple(entity.dxf.extrusion) != (0, 0, 1):
                skipped[kind] += 1
                continue
            if kind == "LWPOLYLINE":
                if len(entity) < 2:
                    skipped[kind] += 1
                    continue
                pieces = entity.virtual_entities()
            else:
                pieces = (entity,)
            for piece in pieces:
                primitives += 1
                if primitives > 100_000:
                    raise ValueError("分解后超过 10 万个几何图元")
                segment_length, pts = _dxf_primitive(piece)
                if not math.isfinite(segment_length) or not all(abs(x) <= 1e12 for p in pts for x in p):
                    raise ValueError("DXF 坐标或尺寸无效")
                length += segment_length
                if bounds is None:
                    bounds = [list(pts[0]), list(pts[0])]
                for point in pts:
                    _extend(bounds, point)
        # ezdxf synthesizes a default meter header for some headerless DXFs.
        declared = re.search(rb"(?m)^[ \t]*9[ \t]*\r?\n[ \t]*\$INSUNITS[ \t]*\r?$", data)
        code = int(doc.header.get("$INSUNITS", 0)) if declared else 0
    except (ezdxf.DXFError, UnicodeError, LookupError, AttributeError, TypeError, ArithmeticError) as exc:
        raise ValueError("无法解析 DXF 文件或几何数据") from exc
    unit = {0: "unitless", 1: "in", 2: "ft", 3: "mi", 4: "mm", 5: "cm", 6: "m", 7: "km",
            8: "microinch", 9: "mil", 10: "yd", 13: "um", 14: "dm"}.get(code, f"INSUNITS_{code}")
    return {"unit": unit, "insunits": code, "version": doc.dxfversion, "entities": dict(entities),
            "layers": dict(layers), "geometry_complete": not skipped, "skipped": dict(skipped),
            "bounds": bounds, "length": length,
            "scope": "仅读取模型空间的线段及法向为 +Z 的圆、弧、轻量多段线中心线。忽略宽度，不展开图块与外部参照。长度和范围沿用原图单位。"}


def _fmt(n):
    return f"{n:.4f}".rstrip("0").rstrip(".")


def _label(x, y, value, *, size=15, color="#213D5D", anchor="start", bold=False, transform=""):
    # All text is generated from constants and validated numbers.
    return (f'<text x="{x:g}" y="{y:g}" text-anchor="{anchor}" fill="{color}" '
            f'font-size="{size}" font-weight="{700 if bold else 400}" {transform}>{value}</text>')


def _svg_frame(width, height, heading, tag):
    return [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" font-family="Arial, sans-serif">',
            f'<title>{heading}</title>',
            '<rect width="100%" height="100%" fill="#F7FAFC"/>',
            f'<rect width="{width}" height="82" fill="#16314D"/>',
            _label(44, 51, heading, color="#FFFFFF", size=26, bold=True),
            _label(width-44, 49, tag, color="#95DFDB", size=15, anchor="end", bold=True)]


def _panel_svg(w, h, r, thickness, holes):
    height = max(700, 335+len(holes)*27)
    scale = min(676/w, 425/h)
    a, b = w*scale, h*scale
    x0, y0 = 446-a/2, 358-b/2
    x1, y1 = x0+a, y0+b
    rows = _svg_frame(1210, height, "Electronics panel", "FRONT VIEW    /    mm")
    rows.extend([
        '<rect x="32" y="106" width="798" height="535" rx="10" fill="#FFFFFF" stroke="#D6E1EB"/>',
        f'<rect x="{x0}" y="{y0}" width="{a}" height="{b}" rx="{r*scale}" '
        'fill="#DDEDF5" stroke="#174E77" stroke-width="2"/>',
        f'<path d="M{x0} {y1+6}v36 M{x1} {y1+6}v36 M{x0} {y1+34}H{x1} '
        f'M{x0-6} {y0}h-36 M{x0-6} {y1}h-36 M{x0-34} {y0}V{y1} '
        f'M{x0-4} {y1+38}l8 -8 M{x1-4} {y1+38}l8 -8 '
        f'M{x0-38} {y0+4}l8 -8 M{x0-38} {y1+4}l8 -8" '
        'stroke="#597A93" stroke-width="1.25" fill="none"/>',
        _label(446, y1+56, _fmt(w), size=16, anchor="middle", bold=True),
        _label(0, 0, _fmt(h), size=16, anchor="middle", bold=True,
               transform=f'transform="translate({x0-44} 358) rotate(-90)"'),
        _label(40, 673, "Origin at lower left    /    +X right    /    +Y up", color="#516C86"),
        _label(865, 140, "Corner radius", color="#516C86"),
        _label(1160, 140, "R " + _fmt(r), anchor="end", bold=True),
        _label(865, 174, "Thickness", color="#516C86"),
        _label(1160, 174, _fmt(thickness), anchor="end", bold=True),
        '<path d="M865 194H1160" stroke="#B9C8D6"/>',
        _label(865, 230, f"Through holes   /   {len(holes)}", size=19, bold=True),
    ])
    columns = (865, 972, 1060, 1160)
    for i, name in enumerate(("ID", "X", "Y", "DIA")):
        rows.append(_label(columns[i], 267, name, color="#137B76", size=13, bold=True,
                           anchor="end" if i else "start"))
    for i, (x, y, radius) in enumerate(holes, 1):
        cx, cy, rad = x0+x*scale, y1-y*scale, radius*scale
        rows.append(f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="#FFFFFF" stroke="#12776F" stroke-width="1.6"/>')
        if rad >= 10:
            rows.append(_label(cx, cy+4, str(i), anchor="middle", size=12, color="#12776F", bold=True))
        else:
            rows.append(f'<path d="M{cx-3} {cy}h6 M{cx} {cy-3}v6" stroke="#12776F"/>')
        row_y = 269+27*i
        for col, value in enumerate((i, x, y, 2*radius)):
            rows.append(_label(columns[col], row_y, _fmt(value), size=14,
                               anchor="end" if col else "start", bold=(col == 0)))
    rows.append("</svg>")
    return "\n".join(rows)


def _panel(p, ctx):
    w = _number(p["width_mm"], 1, 5000, "width_mm")
    h = _number(p["height_mm"], 1, 5000, "height_mm")
    thickness = _number(p["thickness_mm"], .1, 500, "thickness_mm")
    r = _number(p.get("radius_mm", 0), 0, min(w, h)/2, "radius_mm")
    if r and r < max(w, h)*1e-6:
        raise ValueError("圆角半径低于当前 STL 网格分辨率")
    source = p.get("holes", [])
    if not isinstance(source, list) or len(source) > 20:
        raise ValueError("最多支持 20 个圆形通孔")
    holes = []
    clearance = []
    for i, item in enumerate(source, 1):
        x = _number(item["x_mm"], 0, w, "x_mm")
        y = _number(item["y_mm"], 0, h, "y_mm")
        radius = _number(item["diameter_mm"], .1, 5000, "diameter_mm")/2
        # Signed distance to the exact rounded rectangle, including the corners.
        dx, dy = abs(x-w/2)-(w/2-r), abs(y-h/2)-(h/2-r)
        distance = r - math.hypot(max(dx, 0), max(dy, 0)) - min(max(dx, dy), 0)
        if distance-radius <= max(w, h)*3e-7:
            raise ValueError(f"孔 {i} 超出外轮廓、相切或间距低于 STL 分辨率")
        clearance.append(distance-radius)
        for j, (cx, cy, other) in enumerate(holes, 1):
            gap = math.hypot(x-cx, y-cy) - radius - other
            if gap <= max(w, h)*3e-7:
                raise ValueError(f"孔 {i} 与孔 {j} 重叠、相切或间距低于 STL 分辨率")
            clearance.append(gap)
        holes.append((x, y, radius))
    area = w*h - (4-math.pi)*r*r - math.pi*sum(rad**2 for _, _, rad in holes)
    perimeter = 2*(w+h-4*r) + math.tau*(r+sum(rad for _, _, rad in holes))
    # Narrow areas between curved boundaries magnify tessellation error.
    # Re-read actual float32 records and refine until the analytic volume agrees.
    for subdivisions in (24, 48, 96, 192, 384, 768):
        blob = _panel_mesh(w, h, r, thickness, holes, subdivisions)
        mesh = _stl_stats(blob)
        if (not mesh["closed_oriented"] or mesh["signed_volume_mm3"] <= 0
                or mesh["euler_characteristic"] != 2-2*len(holes)):
            raise ValueError("STL 拓扑检查未通过，可能有尺寸低于单精度分辨率")
        error = abs(mesh["volume_mm3"]/(area*thickness)-1)
        if error <= .002:
            break
    else:
        raise ValueError("在网格精度限制内，无法将 STL 与解析体积之差控制在 0.2% 以内")
    mesh["segments_per_quadrant"] = subdivisions
    dxf, stl, svg = ctx.out("panel.dxf"), ctx.out("panel.stl"), ctx.out("panel.svg")
    _panel_dxf(dxf, w, h, r, holes)
    stl.write_bytes(blob)
    svg.write_text(_panel_svg(w, h, r, thickness, holes), encoding="utf-8")
    summary = {"parameters": {"width_mm": w, "height_mm": h, "thickness_mm": thickness,
                              "radius_mm": r, "holes": source},
               "area_mm2": area, "volume_mm3": area*thickness, "perimeter_mm": perimeter,
               "surface_mm2": 2*area + perimeter*thickness,
               "minimum_gap_mm": min(clearance) if clearance else None,
               "mesh": mesh, "mesh_volume_relative_error": error,
               "scope": "面板净面积和含孔轮廓长度按解析几何计算。SVG 用于标注预览，DXF 保留圆弧，STL 为近似网格。"}
    return _report(ctx, "panel.json", summary, dxf=dxf, stl=stl, svg=svg)


def _outside_fraction(a, b, envelope):
    """Intersect each axis's parametric interval with the segment's 0..1 interval."""
    start, end = 0., 1.
    for x, y, low, high in zip(a, b, *envelope):
        if x == y:
            if not low <= x <= high:
                return 1.
            continue
        near, far = sorted(((low-x)/(y-x), (high-x)/(y-x)))
        start, end = max(start, near), min(end, far)
        if start >= end:
            return 1.
    return 1 - (end-start)


def _path_svg(points, bounds, envelope, outside, duration, length, distances, outside_length):
    lo, hi = bounds
    if envelope:
        lo, hi = _bounds([*bounds, *envelope])
    scale = min(890/max(hi[0]-lo[0], .001), 310/max(hi[1]-lo[1], .001))

    def xy(p):
        return 520+(p[0]-(lo[0]+hi[0])/2)*scale, 287-(p[1]-(lo[1]+hi[1])/2)*scale

    parts = _svg_frame(1040, 804, "Path review", "XY PROJECTION    /    mm")
    parts.append('<rect x="32" y="103" width="976" height="370" rx="8" fill="#FFFFFF" stroke="#D6E1EB"/>')
    if envelope:
        a, b = xy(envelope[0]), xy(envelope[1])
        parts.append(f'<rect x="{a[0]}" y="{b[1]}" width="{b[0]-a[0]}" height="{a[1]-b[1]}" '
                     'fill="#E6F5F3" stroke="#27867C" stroke-dasharray="5 5"/>')
    trace = " ".join(f"{x:.3f},{y:.3f}" for x, y in map(xy, points))
    parts.append(f'<polyline points="{trace}" fill="none" stroke="#215884" stroke-width="2.8" '
                 'stroke-linecap="round" stroke-linejoin="round"/>')
    for i in outside:
        x, y = xy(points[i])
        parts.append(f'<circle cx="{x}" cy="{y}" r="8" fill="none" stroke="#C4472A" stroke-width="2"/>')
    for point, radius, color in ((points[-1], 6, "#16314D"), (points[0], 4, "#07A59C")):
        x, y = xy(point)
        parts.append(f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}"/>')

    def elevation(z):
        if hi[2] == lo[2]:
            return 601.
        return 648.-94.*(z-lo[2])/(hi[2]-lo[2])

    parts.extend([
        '<rect x="32" y="490" width="976" height="212" rx="8" fill="#FFFFFF" stroke="#D6E1EB"/>',
        _label(58, 524, "Elevation    /    Z by cumulative distance", size=17, bold=True),
        _label(982, 524, _fmt(bounds[0][2]) + " to " + _fmt(bounds[1][2]) + " mm",
               color="#516C86", anchor="end"),
        '<path d="M65 550V655H976" fill="none" stroke="#B9C8D6"/>',
        _label(65, 679, "0", color="#516C86"),
        _label(976, 679, _fmt(length)+" mm", anchor="end", color="#516C86"),
    ])
    if envelope:
        top, bottom = elevation(envelope[1][2]), elevation(envelope[0][2])
        parts.append(f'<rect x="66" y="{top}" width="910" height="{bottom-top}" fill="#E6F5F3"/>')
    projections = [(66., elevation(points[0][2]))]
    cumulative = 0.
    for dist, point in zip(distances, points[1:]):
        cumulative += dist
        projections.append((66.+910.*cumulative/(length or 1.), elevation(point[2])))
    profile = " ".join(f"{x:.3f},{y:.3f}" for x, y in projections)
    parts.append(f'<polyline points="{profile}" fill="none" stroke="#215884" stroke-width="2.8" '
                 'stroke-linecap="round" stroke-linejoin="round"/>')
    for i in outside:
        x, y = projections[i]
        parts.append(f'<circle cx="{x}" cy="{y}" r="5" fill="none" stroke="#C4472A" stroke-width="2"/>')
    parts.extend([
        _label(42, 741, "3D length   " + _fmt(length) + " mm", size=17, bold=True),
        _label(400, 741, "Duration   " + ("n/a" if duration is None else _fmt(duration)+" s"),
               size=17, bold=True),
        _label(996, 741, "Outside   " + (_fmt(outside_length)+" mm" if envelope else "n/a"),
               size=17, anchor="end", bold=True, color="#C4472A" if outside else "#213D5D"),
        _label(42, 775, "Teal start    /    Navy end    /    Red rings mark points outside the XYZ envelope",
               color="#516C86"),
        _label(996, 775, f"{len(points)-1} segments",
               color="#516C86", anchor="end"), "</svg>"])
    return "\n".join(parts)


def _path(p, ctx):
    if not isinstance(p["points_mm"], list) or not 2 <= len(p["points_mm"]) <= 5000:
        raise ValueError("路径需要 2 至 5000 个点")
    points = [_point(v) for v in p["points_mm"]]
    bounds = _bounds(points)
    envelope, outside = None, []
    if "envelope_mm" in p:
        ref = p["envelope_mm"]
        lo, hi = _point(ref["min"]), _point(ref["max"])
        if any(a > b for a, b in zip(lo, hi)):
            raise ValueError("参考范围最小值不得大于最大值")
        envelope = [lo, hi]
        outside = [i for i, xyz in enumerate(points)
                   if any(x < a or x > b for x, a, b in zip(xyz, lo, hi))]
    if p.get("closed") and points[0] != points[-1]:
        points.append(points[0])
    distances = [math.dist(a, b) for a, b in zip(points, points[1:])]
    length = math.fsum(distances)
    dz = [b[2]-a[2] for a, b in zip(points, points[1:])]
    outside_length = None
    if envelope:
        outside_length = math.fsum(dist*_outside_fraction(a, b, envelope)
                                   for dist, a, b in zip(distances, points, points[1:]))
    duration = outside_duration = None
    if "speed_mm_min" in p:
        speed = _number(p["speed_mm_min"], .001, 1e8, "speed_mm_min")
        duration = 60*length/speed
        if envelope:
            outside_duration = 60*outside_length/speed
    svg = ctx.out("path.svg")
    svg.write_text(_path_svg(points, bounds, envelope, outside, duration, length, distances, outside_length),
                   encoding="utf-8")
    return _report(ctx, "path.json", {
        "length_mm": length, "bounds_mm": bounds, "duration_s": duration, "segments": len(distances),
        "speed_mm_min": p.get("speed_mm_min"), "zero_length_segments": distances.count(0.),
        "closed": points[0] == points[-1], "envelope_mm": envelope,
        "ascent_mm": math.fsum(d for d in dz if d > 0), "descent_mm": -math.fsum(d for d in dz if d < 0),
        "outside_length_mm": outside_length, "outside_duration_s": outside_duration,
        "outside_indices": outside, "scope": "只计算折线的三维几何和理想匀速时间。越界点编号从 0 开始。"
    }, svg=svg)


# Restricted lexical and modal analysis. No evaluation of variables, expressions,
# macros, subprograms or callbacks. An unknown block stops all geometric inference.
_WORD = r"([A-Z])([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))"
_GROUPS = {0: "motion", 1: "motion", 2: "motion", 3: "motion", 17: "plane",
           20: "unit", 21: "unit", 90: "distance", 91: "distance",
           91.1: "center", 94: "feed_mode"}


class _LintIssue(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _strip_comments(text):
    clean = []
    inside = False
    for c in text:
        if c == "(":
            if inside:
                raise _LintIssue("comment", "不支持嵌套括号注释")
            inside = True
            clean.append(" ")
        elif c == ")":
            if not inside:
                raise _LintIssue("comment", "括号注释不匹配")
            inside = False
        elif not inside:
            if c == ";":
                break
            clean.append(c)
    if inside:
        raise _LintIssue("comment", "括号注释未闭合")
    return "".join(clean).strip(" \t")


def _words(line):
    if not line.isascii():
        raise _LintIssue("syntax", "语句包含非 ASCII 字符")
    line = line.upper()
    index, words, changes = 0, {}, {}
    for match in re.finditer(_WORD, line):
        if line[index:match.start()].strip(" \t"):
            raise _LintIssue("syntax", "存在未识别的表达式或字符")
        letter, raw = match.groups()
        if len(raw) > 16 or abs(float(raw)) > 1e8:
            raise _LintIssue("range", "数字超出分析范围")
        value = float(raw)
        if letter == "G":
            group = _GROUPS.get(value)
            if not group:
                raise _LintIssue("unsupported_g", "存在未支持的 G 模态或操作")
            if group in changes:
                raise _LintIssue("modal_conflict", "同一行重复指定同组模态")
            changes[group] = value
        elif letter not in "NXYZIJFM":
            raise _LintIssue("unsupported_word", "存在未支持的地址字")
        elif letter in words:
            raise _LintIssue("duplicate_word", "同一行地址字重复")
        elif letter == "N" and (index or not raw.isdigit()):
            raise _LintIssue("line_number", "行号格式不受支持")
        else:
            words[letter] = value
        index = match.end()
    if not index or line[index:].strip(" \t"):
        raise _LintIssue("syntax", "存在未识别的表达式或字符")
    words.pop("N", None)
    if "M" in words and (words["M"] not in (2, 30) or len(words) != 1 or changes):
        raise _LintIssue("unsupported_m", "仅识别单独的结束标记")
    return changes, words


def _arc_geometry(start, end, mode, words, factor):
    if mode.get("plane") != 17 or not ({"I", "J"} & words.keys()):
        raise _LintIssue("arc_mode", "仅分析明确给出 XY 平面和 I/J 增量圆心的弧")
    cx, cy = start[0]+factor*words.get("I", 0), start[1]+factor*words.get("J", 0)
    r0, r1 = math.hypot(start[0]-cx, start[1]-cy), math.hypot(end[0]-cx, end[1]-cy)
    if min(r0, r1) <= 1e-9 or not math.isclose(r0, r1, rel_tol=1e-8, abs_tol=1e-8):
        raise _LintIssue("arc_radius", "圆弧半径为零或起止半径不一致")
    a0 = math.atan2(start[1]-cy, start[0]-cx)
    a1 = math.atan2(end[1]-cy, end[0]-cx)
    sign = -1 if mode["motion"] == 2 else 1
    arc = math.tau if start[:2] == end[:2] else ((a1-a0)*sign) % math.tau
    if not arc:
        raise _LintIssue("arc_span", "圆弧角度无法确定")
    distance = math.hypot(r0*arc, end[2]-start[2])
    return distance, _quadrants(cx, cy, r0, a0, sign*arc)


def _lint(data, start):
    if b"\0" in data:
        raise ValueError("仅支持 UTF-8 文本")
    lines = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if len(lines) > 30_000 or any(len(line) > 2048 for line in lines):
        raise ValueError("文件最多 3 万行，每行最多 2048 字符")
    state, feed = {}, None
    position = start
    box = [list(start), list(start)]
    rapid = length = known_time = 0.
    diagnostics, segments = [], 0
    wrapped = finished = ended = seen = False
    try:
        for line_number, original in enumerate(lines, 1):
            line = _strip_comments(original)
            if not line:
                continue
            if line == "%" and not seen and not wrapped:
                wrapped = True
                continue
            if line == "%" and wrapped and not finished:
                finished = True
                continue
            if finished or ended:
                raise _LintIssue("after_end", "结束标记之后仍有语句")
            seen = True
            changes, words = _words(line)
            if "M" in words:
                ended = True
                continue
            if "unit" in changes and changes["unit"] != state.get("unit"):
                feed = None
            state.update(changes)
            if not words:
                continue
            if "unit" not in state:
                raise _LintIssue("missing_unit", "无法确定长度单位")
            factor = 25.4 if state["unit"] == 20 else 1.
            if "F" in words:
                feed = factor*words.pop("F")
                if feed <= 0:
                    raise _LintIssue("feed", "匀速估算所需的速率无效")
            if not words:
                continue
            if "distance" not in state or "motion" not in state:
                raise _LintIssue("missing_mode", "无法确定坐标或运动模式")
            motion = state["motion"]
            if motion != 0 and feed is None:
                raise _LintIssue("missing_feed", "没有可用的单位时间速率")
            end = tuple(position[i] if axis not in words else
                        words[axis]*factor + (position[i] if state["distance"] == 91 else 0.)
                        for i, axis in enumerate("XYZ"))
            if any(abs(v) > 1e10 for v in end):
                raise _LintIssue("range", "累计坐标超出分析范围")
            if motion in (2, 3):
                distance, extrema = _arc_geometry(position, end, state, words, factor)
                for xy in extrema:
                    _extend(box, xy)
            else:
                if "I" in words or "J" in words:
                    raise _LintIssue("arc_word", "直线语句含圆心参数")
                distance = math.dist(position, end)
            _extend(box, end)
            length += distance
            if motion == 0:
                rapid += distance
            else:
                known_time += 60*distance/feed
            segments += 1
            position = end
        if wrapped and not finished:
            raise _LintIssue("delimiter", "文件分隔符未闭合")
        if not segments:
            raise _LintIssue("empty", "未读取到可分析的路径段")
    except _LintIssue as issue:
        diagnostics.append({"line": line_number, "code": issue.code, "message": str(issue)})
    return {"complete": not diagnostics, "diagnostics": diagnostics, "segments": segments,
            "start_mm": list(start), "prefix_bounds_mm": box, "prefix_length_mm": length,
            "rapid_length_mm": rapid, "known_feed_time_s": known_time,
            "duration_s": known_time if not diagnostics and rapid == 0 else None,
            "scope": "静态语法子集，遇到首个不支持的语句即停止。仅统计已识别前缀，默认按每分钟速率和增量圆心解释。"
                     "时间仅覆盖已知速率的理想匀速运动。完整标记仅表示此子集解析完毕。"}


def run(op: str, p: dict, ctx) -> dict:
    if op == "cad.panel":
        return _panel(p, ctx)
    if op == "cad.stl_inspect":
        data = _input(ctx, p["src"], (".stl",), 24)
        return _report(ctx, "stl.json", _stl_stats(data))
    if op == "cad.dxf_inspect":
        data = _input(ctx, p["src"], (".dxf",), 8)
        return _report(ctx, "dxf.json", _drawing_stats(data))
    if op == "cam.path_report":
        return _path(p, ctx)
    if op == "cam.gcode_lint":
        data = _input(ctx, p["src"], (".nc", ".ngc", ".tap", ".gcode", ".txt"), 2)
        return _report(ctx, "lint.json", _lint(data, _point(p.get("start_mm", [0, 0, 0]))))
    raise ValueError(f"Unknown CAD/CAM operation {op}")
