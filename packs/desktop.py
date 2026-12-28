"""Local creative desktop bridges. Each external process receives only staged data."""

from __future__ import annotations

import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

__all__ = ["SPECS", "run"]


def _num(lo, hi, default=None, kind="number"):
    schema = {"type": kind, "minimum": lo, "maximum": hi}
    if default is not None:
        schema["default"] = default
    return schema


def _enum(*choices):
    return {"type": "string", "enum": list(choices), "default": choices[0]}


def _items(fields, required, count):
    return {
        "type": "array",
        "minItems": 1,
        "maxItems": count,
        "items": {
            "type": "object",
            "properties": fields,
            "required": required,
            "additionalProperties": False,
        },
    }


def _file(desc):
    return {"type": "string", "format": "file", "description": desc, "maxLength": 2048}


def _spec(summary, engine, tags, inputs, required, outputs, requires, example):
    return {
        "summary": summary,
        "engine": engine,
        "tags": tags,
        "inputs": inputs,
        "required": required,
        "outputs": outputs,
        "requires": requires,
        "example": example,
    }


_MIB = 1024 * 1024
_PIXELS = 24_000_000
_SRC = _file("本地单帧 PNG、JPEG、WebP，按 sRGB 处理")
_SVG = _file("静态 SVG，支持本地图形、文字、渐变、裁切和文档内引用")
_EDGE = _num(1, 8192, kind="integer")
_ID = r"[A-Za-z_][A-Za-z0-9_.-]{0,127}"
_INK = ["tool:inkscape", "py:defusedxml"]
_PAINT = ["py:PIL", "py:defusedxml"]
_LAYER = {
    "src": _SRC,
    "name": {"type": "string", "minLength": 1, "maxLength": 120},
    "x": _num(-8192, 8192, 0, "integer"),
    "y": _num(-8192, 8192, 0, "integer"),
    "opacity": _num(0, 1, 1),
    "visible": {"type": "boolean", "default": True},
}
_STACK = {
    "width": _EDGE,
    "height": _EDGE,
    "layers": {
        **_items(_LAYER, ["src"], 48),
        "description": "由底向上排列，支持负偏移、透明度和隐藏图层。使用正常混合模式。",
    },
}
_STACK_EXAMPLE = {
    "width": 1280,
    "height": 720,
    "layers": [{"src": "paper.png", "name": "纸张"}, {"src": "ink.png", "name": "线稿", "opacity": 0.9}],
}
_OPS = (
    "over",
    "atop",
    "under",
    "mask",
    "stencil",
    "screen",
    "multiply",
    "difference",
    "overlay",
    "plus",
    "soft-light",
    "grain-merge",
    "grain-extract",
)
_LABEL = {
    "start": _num(0, 604800),
    "end": _num(0, 604800),
    "text": {"type": "string", "maxLength": 1024},
    "low_hz": _num(-1, 2_000_000),
    "high_hz": _num(-1, 2_000_000),
}

SPECS = {
    "inkscape.objects": _spec(
        "计算 SVG 对象、图层和文字的边界 / query object bounds in CSS pixels",
        "Inkscape CLI",
        ["矢量图", "尺寸", "位置", "对象 ID", "SVG", "bbox", "图层"],
        {"src": _SVG},
        ["src"],
        ["objects", "count"],
        _INK,
        {"src": "art.svg"},
    ),
    "inkscape.export": _spec(
        "SVG 按画布、绘图或对象导出，支持文字转曲 / vector export and text outlines",
        "Inkscape CLI",
        ["矢量图", "图标", "SVG", "印刷", "PDF", "PNG", "文字转路径", "裁切", "导出单个对象"],
        {
            "src": _SVG,
            "format": _enum("png", "pdf", "svg"),
            "area": {
                **_enum("page", "drawing"),
                "description": "page 整页，drawing 收紧到内容。提供 object_id 时仅导出该对象。",
            },
            "object_id": {
                "type": "string",
                "pattern": "^" + _ID + "$",
                "description": "只导出该 ID 的图形，并按其边界裁切",
            },
            "outline_text": {
                "type": "boolean",
                "default": False,
                "description": "仅 PDF、SVG，文字转成路径后无法按文本编辑",
            },
            "width": {**_EDGE, "description": "仅 PNG，指定像素宽度并等比例缩放"},
        },
        ["src"],
        ["file", "format"],
        _INK + ["py:PIL"],
        {"src": "art.svg", "format": "pdf", "outline_text": True},
    ),
    "krita.stack": _spec(
        "将独立图像组装成可编辑分层画稿 / build editable OpenRaster layers",
        "OpenRaster + Pillow",
        ["Krita", "ORA", "透明图层", "画稿", "图层堆栈", "GIMP", "缩略图"],
        _STACK,
        list(_STACK),
        ["ora", "image", "thumbnail", "width", "height"],
        ["py:PIL"],
        _STACK_EXAMPLE,
    ),
    "krita.document": _spec(
        "用 Krita 批量导出接口生成原生分层画稿 / native layered KRA document",
        "Krita CLI + OpenRaster",
        ["绘画", "KRA", "ORA", "分层合成", "画稿", "透明图层"],
        _STACK,
        list(_STACK),
        ["kra", "ora", "image", "thumbnail", "width", "height", "layers"],
        ["tool:krita", *_PAINT],
        _STACK_EXAMPLE,
    ),
    "krita.preview": _spec(
        "读取分层画稿清单、合成图和缩略图 / inspect KRA or ORA and recover embedded preview",
        "Krita archive + OpenRaster + Pillow",
        ["Krita", "KRA", "ORA", "画稿", "预览", "提取", "图层清单", "缩略图"],
        {"src": _file("本地 KRA 或 ORA，读取已保存的合成图或预览图")},
        ["src"],
        ["image", "thumbnail", "width", "height", "image_width", "image_height", "layers", "source"],
        _PAINT,
        {"src": "drawing.kra"},
    ),
    "natron.merge": _spec(
        "Natron 双输入线性光节点合成 / OpenFX merge, matte, blend or difference",
        "NatronRenderer + OpenFX",
        ["Natron", "特效", "合成", "混合", "遮罩", "蒙版", "OFX", "Porter-Duff"],
        {
            "background": _SRC,
            "foreground": _SRC,
            "operation": _enum(*_OPS),
            "mix": {**_num(0, 1, 1), "description": "0 保留底图，1 使用完整合成效果。要求两张图等大。"},
        },
        ["background", "foreground"],
        ["image", "width", "height", "operation"],
        ["tool:natron", "py:PIL"],
        {"background": "paper.png", "foreground": "ink.png", "operation": "over", "mix": 0.9},
    ),
    "natron.key": _spec(
        "Natron 色键抠像、去溢色并导出透明前景和蒙版 / OpenFX chroma key and alpha matte",
        "NatronRenderer + OpenFX",
        ["Natron", "绿幕", "蓝幕", "色键", "抠图", "去绿边", "透明底", "OFX"],
        {
            "src": _SRC,
            "key_color": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$", "default": "#00ff00"},
            "angle": {**_num(1, 179, 120), "description": "接收色相范围，度。压制范围取其三分之一。"},
            "gain": _num(0.01, 4, 1),
            "lift": _num(0, 0.99, 0),
        },
        ["src"],
        ["image", "matte", "width", "height"],
        ["tool:natron", "py:PIL"],
        {"src": "screen.png", "key_color": "#00ff00", "angle": 110},
    ),
    "tahoma.level": _spec(
        "按曝光时长生成四位编号透明 PNG 动画层 / Tahoma2D image sequence with held drawings",
        "Tahoma2D level interchange + Pillow",
        ["OpenToonz", "Tahoma2D", "动画层", "逐帧", "原画", "曝光表", "停格", "PNG序列"],
        {
            "drawings": {
                **_items({"src": _SRC, "hold": _num(1, 240, 1, "integer")}, ["src"], 480),
                "description": "按时间先后，hold 为每张画面连续保留的帧数。所有画面尺寸须相同。",
            },
            "fps": _num(1, 120, 24),
        },
        ["drawings"],
        ["frames", "sheet", "duration", "fps", "width", "height"],
        ["py:PIL"],
        {"drawings": [{"src": "a.png", "hold": 2}, {"src": "b.png", "hold": 3}], "fps": 24},
    ),
    "audacity.labels": _spec(
        "写入时间点、区间和频段标记 / export Audacity label track",
        "Audacity label interchange",
        ["音频标记", "时间戳", "标注", "频谱", "标签轨", "Audacity"],
        {
            "labels": {
                **_items(_LABEL, ["start"], 4096),
                "description": "单位为秒，省略 end 表示点标签。可同时提供 low_hz 和 high_hz，-1 表示未指定该端。",
            }
        },
        ["labels"],
        ["file", "count"],
        [],
        {"labels": [{"start": 0, "text": "开场"}, {"start": 1.5, "end": 4, "text": "旁白"}]},
    ),
    "audacity.read_labels": _spec(
        "读取标准及扩展频段标签轨 / import Audacity text labels",
        "Audacity label interchange",
        ["音频标记", "时间戳", "频段", "标签轨", "Audacity", "TSV"],
        {"src": _file("Audacity 导出的 UTF-8 标签 TXT")},
        ["src"],
        ["labels", "count"],
        [],
        {"src": "labels.txt"},
    ),
}


def _bytes(path, maximum):
    if path.stat().st_size > maximum:
        raise ValueError("文件超过本操作的大小限制")
    with path.open("rb") as f:
        data = f.read(maximum + 1)
    if not data or len(data) > maximum:
        raise ValueError("文件为空或超过限制")
    return data


def _check_size(w, h):
    if not (0 < w <= 8192 and 0 < h <= 8192 and w * h <= _PIXELS):
        raise ValueError("图像每边须在 1–8192 像素内，总量至多 2400 万像素")


def _picture(src, *, png=False):
    from PIL import Image, ImageOps

    if isinstance(src, Path) and src.stat().st_size > 100 * _MIB:
        raise ValueError("单张图片最多 100 MiB")
    try:
        with Image.open(src, formats=["PNG"] if png else ["PNG", "JPEG", "WEBP"]) as img:
            _check_size(*img.size)
            if getattr(img, "n_frames", 1) != 1:
                raise ValueError("请输入单帧图片")
            pic = ImageOps.exif_transpose(img).convert("RGBA")
            pic.info.clear()
            return pic
    except (OSError, Image.DecompressionBombError) as e:
        raise ValueError("无法读取受支持的单帧图片") from e


def _start(exe, args, work, seconds, *, extra=None, query=False):
    # Do not inherit the caller's Python/Qt/OFX search paths, credentials or custom profiles.
    env = {
        k: os.environ[k]
        for k in (
            "SystemRoot",
            "WINDIR",
            "COMSPEC",
            "SystemDrive",
            "ProgramFiles",
            "ProgramFiles(x86)",
            "PROGRAMDATA",
            "CommonProgramFiles",
            "NUMBER_OF_PROCESSORS",
            "PROCESSOR_ARCHITECTURE",
            "LANG",
            "LC_CTYPE",
            "TERM",
        )
        if k in os.environ
    }
    for key in (
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "TEMP",
        "TMP",
        "TMPDIR",
        "XDG_CACHE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "KDEHOME",
        "INKSCAPE_PROFILE_DIR",
    ):
        env[key] = str(work)
    paths = [str(exe.parent)]
    if os.name == "nt":
        windows = Path(os.environ["SystemRoot"])
        paths.extend([str(windows / "System32"), str(windows)])
    else:
        paths.extend(["/usr/bin", "/bin"])
    env.update(
        PATH=os.pathsep.join(paths),
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        OMP_NUM_THREADS="2",
        OPENBLAS_NUM_THREADS="1",
        LC_NUMERIC="C",
    )
    env.update(extra or {})
    startup = None
    if os.name == "nt":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
    with tempfile.TemporaryFile(dir=work) as result:
        cmd = [str(exe), *args]
        r = subprocess.run(
            cmd,
            check=False,
            cwd=work,
            env=env,
            timeout=seconds,
            stdin=subprocess.DEVNULL,
            stdout=result if query else subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            startupinfo=startup,
        )
        if r.returncode:
            raise RuntimeError(f"{exe.stem} 批处理失败，退出码 {r.returncode}")
        if result.tell() > 4 * _MIB:
            raise ValueError("对象清单超过 4 MiB")
        result.seek(0)
        return result.read().decode("utf-8", "replace").strip()


def _png(pic):
    stream = io.BytesIO()
    pic.save(stream, "PNG")
    return stream.getvalue()


def _preview_bytes(pic):
    from PIL import Image

    thumb = pic.copy()
    thumb.thumbnail((256, 256), Image.Resampling.LANCZOS)
    return _png(thumb)


def _make_stack(p, ctx):
    from PIL import Image

    w, h = p["width"], p["height"]
    _check_size(w, h)
    merged = Image.new("RGBA", (w, h))
    doc = ET.Element("image", w=str(w), h=str(h), name="Layers", version="0.0.6")
    stack = ET.SubElement(doc, "stack")
    ora = ctx.out("layers.ora")
    total = 0
    with zipfile.ZipFile(ora, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("mimetype", b"image/openraster")
        for i, spec in enumerate(p["layers"], 1):
            name = spec.get("name", f"Layer {i}")
            if re.search(r"[\x00-\x1f\ufffe\uffff]", name):
                raise ValueError("图层名称不得含控制字符")
            src = _picture(ctx.file(spec["src"]))
            total += src.width * src.height
            if total > 72_000_000:
                raise ValueError("所有图层总计最多 7200 万像素")
            x, y = spec.get("x", 0), spec.get("y", 0)
            opacity = spec.get("opacity", 1)
            visible = spec.get("visible", True)
            path = f"data/layer{i:03}.png"
            z.writestr(path, _png(src))
            stack.insert(
                0,
                ET.Element(
                    "layer",
                    {
                        "src": path,
                        "x": str(x),
                        "y": str(y),
                        "name": name,
                        "opacity": f"{opacity:.8f}",
                        "visibility": "visible" if visible else "hidden",
                        "composite-op": "svg:src-over",
                    },
                ),
            )
            if visible and opacity and -src.width < x < w and -src.height < y < h:
                if opacity < 1:
                    src.putalpha(src.getchannel("A").point([round(v * opacity) for v in range(256)]))
                merged.alpha_composite(src, (x, y))
        z.writestr("stack.xml", ET.tostring(doc, encoding="utf-8", xml_declaration=True))
        image, thumb = ctx.out("merged.png"), ctx.out("thumbnail.png")
        image.write_bytes(_png(merged))
        thumb.write_bytes(_preview_bytes(merged))
        z.write(image, "mergedimage.png")
        z.write(thumb, "Thumbnails/thumbnail.png")
    return {"ora": str(ora), "image": str(image), "thumbnail": str(thumb), "width": w, "height": h}


def _archive_info(file):
    from defusedxml.ElementTree import fromstring

    length = file.stat().st_size
    if not 22 <= length <= 480 * _MIB:
        raise ValueError("分层文件太小或超过 480 MiB")
    # Check the size of the central directory before ZipFile allocates its list of members.
    with file.open("rb") as src:
        src.seek(max(0, length - 65557))
        tail = src.read()
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or len(tail) - end < 22:
        raise ValueError("分层文件的目录不完整")
    entries, central_size = struct.unpack_from("<HI", tail, end + 10)
    if entries > 4096 or central_size > 2 * _MIB or tail[max(0, end - 20) : end - 16] == b"PK\x06\x07":
        raise ValueError("分层文件目录过大或使用了不支持的 ZIP64")
    try:
        with zipfile.ZipFile(file) as z:
            items = z.infolist()
            if len(items) > 4096 or sum(i.file_size for i in items) > 1024 * _MIB:
                raise ValueError("分层文件包含的条目过多或解压后过大")
            names = set()
            for i in items:
                n = i.filename
                if (
                    n in names
                    or n.startswith("/")
                    or "\\" in n
                    or ":" in n
                    or ".." in n.split("/")
                    or i.flag_bits & 1
                    or i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                ):
                    raise ValueError("分层文件内存在重复或不支持的条目")
                names.add(n)

            def member(name, limit):
                if z.getinfo(name).file_size > limit:
                    raise ValueError("分层文件内的预览或清单过大")
                with z.open(name) as stream:
                    return stream.read(limit + 1)

            mime = member("mimetype", 128).strip()
            if mime == b"image/openraster":
                root = fromstring(member("stack.xml", 2 * _MIB), forbid_dtd=True)
                dims = ("w", "h")
            elif mime == b"application/x-krita":
                # Krita emits a fixed DOC doctype. All entities and external references stay disabled.
                root = fromstring(member("maindoc.xml", 2 * _MIB)).find("{*}IMAGE")
                dims = ("width", "height")
            else:
                raise ValueError("需要有效的 KRA 或 ORA 画稿")
            if root is None:
                raise ValueError("缺少画布信息")
            w, h = (int(root.attrib[k]) for k in dims)
            _check_size(w, h)
            layers = []
            for layer in root.iterfind(".//{*}layer"):
                if len(layers) >= 512:
                    raise ValueError("图层清单超过 512 层")
                limit = 255 if mime == b"application/x-krita" else 1
                opacity = float(layer.get("opacity", limit)) / limit
                if not 0 <= opacity <= 1:
                    raise ValueError("画稿包含无效的不透明度")
                layers.append(
                    {
                        "name": layer.get("name", "")[:160],
                        "type": layer.get("nodetype", "paintlayer")[:64],
                        "opacity": opacity,
                        "blend": layer.get("composite-op", layer.get("compositeop", "normal"))[:64],
                        "visible": layer.get("visibility", layer.get("visible", "1"))
                        not in ("hidden", "0", "false"),
                    }
                )
            thumb = "preview.png" if mime == b"application/x-krita" else "Thumbnails/thumbnail.png"
            src = "mergedimage.png" if "mergedimage.png" in names else thumb
            picture = _picture(io.BytesIO(member(src, 100 * _MIB)), png=True)
            if src == "mergedimage.png" and picture.size != (w, h):
                raise ValueError("合成图和画布尺寸不一致")
            return picture, {
                "width": w,
                "height": h,
                "layers": layers,
                "source": src,
                "image_width": picture.width,
                "image_height": picture.height,
            }
    except (ET.ParseError, zipfile.BadZipFile, KeyError, NotImplementedError, EOFError) as e:
        raise ValueError("画稿损坏、缺少预览或不支持该文件格式") from e


def _krita(op, p, ctx):
    if op == "krita.stack":
        return _make_stack(p, ctx)
    if op == "krita.document":
        rows = _make_stack(p, ctx)
        with tempfile.TemporaryDirectory(prefix="aiwb-paint-") as d:
            work = Path(d)
            shutil.copyfile(rows["ora"], work / "input.ora")
            _start(
                ctx.tool("krita"),
                ["--nosplash", "input.ora", "--export", "--export-filename", "layers.kra"],
                work,
                150,
            )
            kra = work / "layers.kra"
            if not kra.is_file():
                raise RuntimeError("Krita 未生成原生画稿")
            pic, info = _archive_info(kra)
            if (
                pic.size != (p["width"], p["height"])
                or len(info["layers"]) != len(p["layers"])
                or info["source"] != "mergedimage.png"
            ):
                raise RuntimeError("Krita 导出的画布或图层数量与输入不符")
            out = ctx.out("layers.kra")
            shutil.copyfile(kra, out)
            rows["kra"] = str(out)
    else:
        pic, info = _archive_info(ctx.file(p["src"]))
        rows = {}
    img, thumb = ctx.out("preview.png"), ctx.out("preview-small.png")
    img.write_bytes(_png(pic))
    thumb.write_bytes(_preview_bytes(pic))
    return {**rows, **info, "image": str(img), "thumbnail": str(thumb)}


_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK = "http://www.w3.org/1999/xlink"
_INK_NS = "http://www.inkscape.org/namespaces/inkscape"
_SODI = "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd"
_DRAW = frozenset(["path", "rect", "circle", "ellipse", "polyline", "polygon", "line", "g", "text", "use"])
_TAGS = _DRAW | frozenset(
    [
        "svg",
        "defs",
        "clipPath",
        "mask",
        "linearGradient",
        "radialGradient",
        "stop",
        "title",
        "desc",
        "tspan",
        "textPath",
        "symbol",
    ]
)
_STYLE = frozenset(
    [
        "fill",
        "stroke",
        "stroke-width",
        "stroke-opacity",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-miterlimit",
        "stroke-dasharray",
        "stroke-dashoffset",
        "opacity",
        "display",
        "visibility",
        "color",
        "fill-opacity",
        "fill-rule",
        "clip-rule",
        "clip-path",
        "mask",
        "font-family",
        "font-style",
        "font-weight",
        "font-size",
        "font-stretch",
        "font-variant",
        "direction",
        "writing-mode",
        "letter-spacing",
        "word-spacing",
        "line-height",
        "text-anchor",
        "dominant-baseline",
        "alignment-baseline",
        "baseline-shift",
        "stop-opacity",
        "stop-color",
        "text-rendering",
        "shape-rendering",
        "vector-effect",
        "paint-order",
        "text-decoration",
        "white-space",
        "color-interpolation",
    ]
)
_ATTR = _STYLE | frozenset(
    [
        "id",
        "x",
        "y",
        "width",
        "height",
        "d",
        "points",
        "x1",
        "x2",
        "y1",
        "y2",
        "dx",
        "dy",
        "viewBox",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "fr",
        "fx",
        "fy",
        "gradientUnits",
        "gradientTransform",
        "offset",
        "spreadMethod",
        "transform",
        "preserveAspectRatio",
        "clipPathUnits",
        "maskUnits",
        "maskContentUnits",
        "rotate",
        "startOffset",
        "textLength",
        "lengthAdjust",
        "pathLength",
        "version",
    ]
)
_REF = re.compile(r"""url\(\s*(['"]?)#(""" + _ID + r""")\1\s*\)""", re.IGNORECASE)
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?"
_UNITS = {"": 1, "px": 1, "in": 96, "mm": 96 / 25.4, "cm": 96 / 2.54, "pt": 96 / 72, "pc": 16}


def _svg_page(root):
    vb = root.get("viewBox", "")
    dims = []
    if vb:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) != 4 or any(not re.fullmatch(_NUMBER, x) for x in parts):
            raise ValueError("SVG viewBox 无效")
        dims = list(map(float, parts[2:]))
        if not all(0.001 <= v <= 1_000_000 for v in dims):
            raise ValueError("SVG viewBox 超出范围")
    bounds = []
    for i, attr in enumerate(("width", "height")):
        raw = root.get(attr, "").strip()
        if raw in ("", "100%") and dims:
            bounds.append(dims[i])
            root.set(attr, str(dims[i]))
        else:
            m = re.fullmatch("(" + _NUMBER + r")\s*(px|in|cm|mm|pc|pt)?", raw)
            if not m:
                raise ValueError("SVG 需提供明确宽高或 viewBox")
            bounds.append(float(m[1]) * _UNITS[m[2] or ""])
    if not all(0.001 <= v <= 100000 for v in bounds):
        raise ValueError("SVG 页面过大或过小")
    return bounds


def _clean_svg(path):
    """Construct new XML from a static allowlist. Never forward the original SVG to a program."""
    from defusedxml.ElementTree import fromstring

    try:
        original = fromstring(_bytes(path, 5 * _MIB), forbid_dtd=True)
    except ET.ParseError as e:
        raise ValueError("无效的 SVG 文件") from e
    if original.tag not in ("svg", "{" + _SVG_NS + "}svg"):
        raise ValueError("需要静态 SVG 文件")
    ids, objects, refs = {}, {}, {}
    unnamed = []
    total = 0

    def visit(src, depth, rendered):
        nonlocal total
        total += 1
        if total > 24000 or depth > 48 or len(src.attrib) > 100:
            raise ValueError("SVG 层级或元素过多")
        tag = src.tag.removeprefix("{" + _SVG_NS + "}")
        if tag == "metadata" or src.tag == "{" + _SODI + "}namedview":
            return None
        if tag not in _TAGS or (depth and tag == "svg"):
            raise ValueError("SVG 仅支持静态矢量图形、文本、裁切和渐变，禁止脚本或外部资源")
        obj = ET.Element(tag)
        refs[obj] = []
        obj.text, obj.tail = src.text, src.tail
        for key, val in src.attrib.items():
            if key.startswith(("{" + _INK_NS + "}", "{" + _SODI + "}", "aria-", "data-")) or key in (
                "role",
                "class",
            ):
                continue
            if key in ("href", "{" + _XLINK + "}href"):
                if (
                    tag not in ("use", "textPath", "linearGradient", "radialGradient")
                    or not re.fullmatch("#" + _ID, val)
                    or "xlink:href" in obj.attrib
                ):
                    raise ValueError("仅允许 SVG 文档内的单一 ID 引用")
                obj.set("xlink:href", val)
                refs[obj].append(val[1:])
                continue
            if key == "{http://www.w3.org/XML/1998/namespace}space" and val in ("preserve", "default"):
                obj.set("xml:space", val)
                continue
            if key == "style":
                declarations = []
                for part in val.split(";"):
                    if not part.strip():
                        continue
                    prop, sep, value = part.partition(":")
                    if prop.strip() in (
                        "-inkscape-font-specification",
                        "-inkscape-stroke",
                        "-inkscape-baseline-spacing",
                    ):
                        continue
                    if not sep or prop.strip() not in _STYLE or ":" in value:
                        raise ValueError("SVG 内联样式中包含不支持的属性")
                    declarations.append(prop.strip() + ":" + value.strip())
                val = ";".join(declarations)
            elif key not in _ATTR:
                raise ValueError("SVG 中存在不支持的属性")
            elif key == "id":
                if not re.fullmatch(_ID, val) or val in ids:
                    raise ValueError("SVG ID 必须唯一且仅含英文字母、数字、连字符、下划线或句点")
                ids[val] = obj
            elif ":" in val:
                raise ValueError("SVG 属性中不得包含外部链接")
            if any(token in val for token in ("\\", "/", "@", "{", "}", "!", "<", ">")):
                raise ValueError("SVG 属性含有不支持的转义、路径或 CSS")
            if key != "id":
                refs[obj].extend(m[2] for m in _REF.finditer(val))
                stripped = _REF.sub("", val)
                if re.search(
                    r"(?i)\b(?:url|var|env|image|expression|src|import|local|element|paint)\s*\(", stripped
                ):
                    raise ValueError("SVG 只允许本文件的 url(#id) 引用")
                if (
                    key not in _STYLE
                    and key != "style"
                    and any(abs(float(m[0])) > 1_000_000 for m in re.finditer(_NUMBER, val))
                ):
                    raise ValueError("SVG 坐标超出范围")
            obj.set(key, val)
        if rendered and tag in _DRAW:
            props = {
                "type": tag,
                "label": src.get("{" + _INK_NS + "}label", "")[:160],
                "generated": "id" not in obj.attrib,
            }
            if props["generated"]:
                unnamed.append((obj, props))
            else:
                objects[obj.get("id")] = props
        show = rendered and tag not in ("defs", "clipPath", "mask", "symbol")
        for child in src:
            item = visit(child, depth + 1, show)
            if item is not None:
                obj.append(item)
        return obj

    root = visit(original, 0, True)
    root.set("xmlns", _SVG_NS)
    root.set("xmlns:xlink", _XLINK)
    # Bound both nested references and geometric fan-out, including child-to-parent cycles.
    costs = {}

    def size(node, depth):
        if depth > 64 or costs.get(node) == -1:
            raise ValueError("SVG 引用过深或存在循环")
        if node in costs:
            return costs[node]
        costs[node] = -1
        # Weight long paths as well as node count so cloning a large path stays bounded.
        count = 1 + (sum(len(v) for v in node.attrib.values()) + len(node.text or "")) // 128
        for child in node:
            count += size(child, depth + 1)
        for name in refs[node]:
            if name not in ids:
                raise ValueError("SVG 引用了不存在的 ID")
            count += size(ids[name], depth + 1)
        if count > 150000:
            raise ValueError("展开的 SVG 内容过多")
        costs[node] = count
        return count

    size(root, 0)
    # IDs are added only to the staged copy, after validating the original reference graph.
    seq = 0
    for obj, props in unnamed:
        while True:
            seq += 1
            name = f"wb_{seq:05d}"
            if name not in ids:
                break
        obj.set("id", name)
        objects[name] = props
    page = _svg_page(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), objects, page


def _inkscape(op, p, ctx):
    svg, objects, page = _clean_svg(ctx.file(p["src"]))
    target = p.get("object_id")
    if target is not None and target not in objects:
        raise ValueError("未找到可独立导出的 SVG 对象 ID")
    with tempfile.TemporaryDirectory(prefix="aiwb-svg-") as d:
        work = Path(d)
        (work / "art.svg").write_bytes(svg)
        exe = ctx.tool("inkscape")
        if op == "inkscape.objects":
            listing = _start(exe, ["art.svg", "--query-all"], work, 45, query=True)
            result = []
            for line in listing.splitlines():
                fields = line.split(",")
                if len(fields) != 5 or fields[0] not in objects:
                    continue
                x, y, w, h = map(float, fields[1:])
                if all(math.isfinite(v) for v in (x, y, w, h)):
                    result.append(
                        {"id": fields[0], **objects[fields[0]], "x": x, "y": y, "width": w, "height": h}
                    )
            return {"objects": result, "count": len(result)}
        fmt = p["format"]
        name = f"export.{fmt}"
        args = ["art.svg", f"--export-type={fmt}", f"--export-filename={name}"]
        if target:
            args.extend(["--export-id=" + target, "--export-id-only"])
        else:
            args.append("--export-area-" + p["area"])
        if p["outline_text"]:
            if fmt == "png":
                raise ValueError("文字转曲仅适用于 PDF 或 SVG")
            args.append("--export-text-to-path")
        if fmt == "svg":
            args.append("--export-plain-svg")
        if fmt == "png":
            w, h = page
            if target or p["area"] == "drawing":
                query = ["art.svg", "--query-width", "--query-height"]
                if target:
                    query.append("--query-id=" + target)
                w, h = map(float, _start(exe, query, work, 45, query=True).splitlines())
            if not all(0 < v <= 1_000_000 for v in (w, h)):
                raise ValueError("SVG 绘图边界为空或过大")
            width = p.get("width", max(1, round(w)))
            height = max(1, round(width * h / w))
            _check_size(width, height)
            args.extend([f"--export-width={width}", f"--export-height={height}"])
        elif "width" in p:
            raise ValueError("指定像素宽度仅适用于 PNG")
        _start(exe, args, work, 75)
        path = work / name
        if not path.is_file():
            raise RuntimeError("Inkscape 没有生成有效输出")
        file = ctx.out(name)
        row = {"file": str(file), "format": fmt}
        if fmt == "png":
            pic = _picture(path, png=True)
            if pic.size != (width, height):
                raise RuntimeError("导出的 PNG 尺寸异常")
            row.update(width=width, height=height)
        elif fmt == "pdf":
            data = _bytes(path, 100 * _MIB)
            if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
                raise RuntimeError("PDF 导出不完整")
        else:
            from defusedxml.ElementTree import fromstring

            root = fromstring(_bytes(path, 48 * _MIB), forbid_dtd=True)
            if p["outline_text"] and root.find(".//{*}text") is not None:
                raise RuntimeError("Inkscape 未完全转换文字")
        shutil.copyfile(path, file)
        return row


def _natron(op, p, ctx):
    with tempfile.TemporaryDirectory(prefix="aiwb-ofx-") as d:
        work = Path(d)
        if op == "natron.merge":
            fore = _picture(ctx.file(p["foreground"]))
            back = _picture(ctx.file(p["background"]))
            if back.size != fore.size:
                raise ValueError("Natron 的前景和背景尺寸须相同")
            back.save(work / "base.png")
            values = {"mode": "merge", "operation": p["operation"], "mix": p["mix"]}
        else:
            fore = _picture(ctx.file(p["src"]))
            rgb = [int(p["key_color"][i : i + 2], 16) / 255 for i in (1, 3, 5)]
            if max(rgb) - min(rgb) < 0.02:
                raise ValueError("色键需要有明确色相的颜色")
            linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb]
            values = {
                "mode": "key",
                "color": linear,
                "angle": p["angle"],
                "gain": p["gain"],
                "lift": p["lift"],
            }
        if fore.width * fore.height > 10_000_000:
            raise ValueError("Natron 单帧限制为 1000 万像素")
        exe = ctx.tool("natron")
        base = exe.parents[1]
        # Natron 2.5 uses an ANSI OCIO loader on Windows. Stage the bundled config and only
        # the sRGB transfer curve in a short temporary path. Nothing is installed or distributed.
        if os.name == "nt" and not str(work).isascii():
            raise RuntimeError("Natron 2.5 的色彩配置需要纯 ASCII 本地临时目录")
        for asset in ("config.ocio", "luts/sRGB_to_linear.spi1d"):
            src = base / "Resources/OpenColorIO-Configs/natron" / asset
            if not src.is_file() or src.stat().st_size > 4 * _MIB:
                raise RuntimeError("缺少 Natron 自带的 sRGB 色彩配置")
            (work / asset).parent.mkdir(exist_ok=True)
            shutil.copyfile(src, work / asset)
        fore.save(work / "plate.png")
        (work / "params.json").write_text(json.dumps(values, allow_nan=False), encoding="ascii")
        shutil.copyfile(ctx.root / "resources/desktop/natron_graph.py", work / "graph.py")
        extra = {"OCIO": (work / "config.ocio").as_posix()}
        if os.name == "nt":
            extra["PYTHONPATH"] = os.pathsep.join(
                str(base / part)
                for part in (
                    "Plugins",
                    "lib/python310.zip",
                    "lib/python3.10",
                    "lib/python3.10/site-packages",
                )
            )
        _start(exe, ["--no-settings", "--opengl", "disabled", "graph.py", "1"], work, 90, extra=extra)
        # Some Natron versions report success even on a failed writer.
        rendered = work / "frame.png"
        if not rendered.is_file():
            raise RuntimeError("Natron 未生成帧，请检查 OpenFX 与 OCIO 配置")
        pic = _picture(rendered, png=True)
        if pic.size != fore.size:
            raise RuntimeError("Natron 输出尺寸与素材不符")
        image = ctx.out("frame.png")
        pic.save(image)
        result = {"image": str(image), "width": pic.width, "height": pic.height}
        if op == "natron.merge":
            result["operation"] = p["operation"]
        else:
            matte = ctx.out("matte.png")
            pic.getchannel("A").save(matte)
            result["matte"] = str(matte)
        return result


def _level(p, ctx):
    count = sum(d.get("hold", 1) for d in p["drawings"])
    if count > 960:
        raise ValueError("动画层最多 960 帧")
    frames = []
    rows = ["drawing,first_frame,last_frame,hold,fps"]
    size = None
    for n, data in enumerate(p["drawings"], 1):
        pic = _picture(ctx.file(data["src"]))
        if size is None:
            size = pic.size
            if count * pic.width * pic.height > 120_000_000:
                raise ValueError("动画层展开后最多 1.2 亿像素")
        elif size != pic.size:
            raise ValueError("同一动画层内的画面尺寸必须相同")
        png = _png(pic)
        hold = data.get("hold", 1)
        rows.append(f"{n},{len(frames) + 1},{len(frames) + hold},{hold},{p['fps']}")
        for _ in range(hold):
            frame = ctx.out(f"Level.{len(frames) + 1:04d}.png")
            frame.write_bytes(png)
            frames.append(str(frame))
    sheet = ctx.out("exposure.csv")
    sheet.write_text("\n".join(rows) + "\n", encoding="utf8", newline="\n")
    return {
        "frames": frames,
        "sheet": str(sheet),
        "duration": count / p["fps"],
        "fps": p["fps"],
        "width": size[0],
        "height": size[1],
    }


def _labels(op, p, ctx):
    if op == "audacity.read_labels":
        labels = []
        data = _bytes(ctx.file(p["src"]), 18 * _MIB).decode("utf-8-sig")
        # splitlines() would silently turn these forbidden label characters into new records.
        if re.search(r"[\x0b\x0c\x1c-\x1e\x85\u2028\u2029]", data):
            raise ValueError("标签文件只接受 CR、LF 或 CRLF 换行")
        for line in data.splitlines():
            if not line:
                continue
            parts = line.split("\t")
            if parts[0] == "\\":
                if len(parts) != 3 or not labels or "low_hz" in labels[-1]:
                    raise ValueError("标签的频段行格式不正确")
                labels[-1].update(low_hz=float(parts[1]), high_hz=float(parts[2]))
            else:
                if len(parts) not in (2, 3) or len(labels) >= 4096:
                    raise ValueError("标签应为两列或三列，最多 4096 条")
                labels.append(
                    {
                        "start": float(parts[0]),
                        "end": float(parts[1]),
                        "text": parts[2] if len(parts) == 3 else "",
                    }
                )
        _validate("audacity.labels", {"labels": labels})
    else:
        labels = p["labels"]
    lines = []
    for label in labels:
        start = label["start"]
        end = label.get("end", start)
        text = label.get("text", "")
        if start > end or re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", text):
            raise ValueError("标签时间倒置或文字包含控制符")
        lines.append(f"{start:.6f}\t{end:.6f}\t{text}")
        if "low_hz" in label or "high_hz" in label:
            lo, hi = label.get("low_hz", -1), label.get("high_hz", -1)
            if -1 < lo < 0 or -1 < hi < 0 or (hi != -1 and lo > hi):
                raise ValueError("标签的频率范围无效")
            lines.append(f"\\\t{lo:.6f}\t{hi:.6f}")
    if op == "audacity.read_labels":
        return {"labels": labels, "count": len(labels)}
    path = ctx.out("labels.txt")
    path.write_text("\n".join(lines) + "\n", encoding="utf8", newline="\n")
    return {"file": str(path), "count": len(labels)}


def _validate(op, p):
    from aiwb.base import WorkError, input_schema, validate

    if op not in SPECS:
        raise ValueError("未知桌面创作操作")
    try:
        validate(p, input_schema(SPECS[op]))
    except WorkError as e:
        raise ValueError(str(e)) from e


def run(op: str, p: dict, ctx) -> dict:
    _validate(op, p)
    defaults = {k: v["default"] for k, v in SPECS[op]["inputs"].items() if "default" in v}
    params = {**defaults, **p}
    if op.startswith("inkscape."):
        return _inkscape(op, params, ctx)
    if op.startswith("krita."):
        return _krita(op, params, ctx)
    if op.startswith("natron."):
        return _natron(op, params, ctx)
    if op == "tahoma.level":
        return _level(params, ctx)
    return _labels(op, params, ctx)
