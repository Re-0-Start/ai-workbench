"""Local vector tracing, spot separations, icon delivery and color checks."""
from __future__ import annotations

import csv
import json
import math
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path


_COLOR = {"type": "string", "pattern": "^#[a-fA-F0-9]{6}$", "maxLength": 7,
          "description": "不透明 sRGB 颜色，#RRGGBB"}
_SRC = {"type": "string", "format": "file", "description": "单帧 PNG、JPEG、WebP 或 BMP"}
_MODE = {"type": "string", "enum": ["spline", "polygon", "pixel"], "default": "spline",
         "description": "平滑贝塞尔曲线、折线或像素边界"}
_ALPHA = {"type": "integer", "minimum": 1, "maximum": 255, "default": 128,
          "description": "透明度低于此值的像素作为空白"}
_EDGE = {"type": "integer", "minimum": 32, "maximum": 1280, "default": 1024,
         "description": "描摹工作图最长边，SVG 保留原画布尺寸"}
_TRACE_DEPS = ["py:PIL", "os:win32", "resource:design/vtracer.pyd", "resource:design/trace_worker.py"]
_INKS = ["#123D44", "#EC6443", "#F0B842", "#F7EDDB"]
_NS = "http://www.w3.org/2000/svg"
_MIB = 1024 * 1024


def _colors(limit, minimum=1):
    return {"type": "array", "items": _COLOR, "minItems": minimum,
            "maxItems": limit, "uniqueItems": True}


def _int(lo, hi, default):
    return {"type": "integer", "minimum": lo, "maximum": hi, "default": default}


SPECS = {
    "design.trace": {
        "summary": "彩色位图、像素画或黑白线稿转可编辑 SVG / bitmap to vector tracing",
        "engine": "visioncortex/VTracer 1.0.0 + Pillow",
        "tags": ["图片转矢量", "矢量化", "描摹", "转曲", "扫描线稿", "图像描边", "标志", "logo",
                 "PNG 转 SVG", "vectorize", "stencil", "vtracer"],
        "inputs": {
            "src": _SRC, "mode": _MODE, "max_edge": _EDGE, "alpha": _ALPHA,
            "kind": {"type": "string", "enum": ["color", "stencil"], "default": "color"},
            "layers": {"type": "string", "enum": ["stacked", "cutout"], "default": "stacked",
                       "description": "彩色叠放图层或挖孔拼接"},
            "palette": {**_colors(32, 2), "description": "彩色模式指定色板，有效时覆盖 max_colors"},
            "max_colors": {**_int(2, 64, 16), "description": "彩色模式自动归并的目标色数"},
            "speckle": {**_int(0, 32, 3), "description": "去除小色块的强度。保留单像素细节时设 0"},
            "simplify": {"type": "number", "minimum": 0, "maximum": 5, "default": 0,
                         "description": "路径简化容差，按工作图像素计，0 关闭"},
            "threshold": {**_int(1, 255, 128), "description": "线稿灰度阈值，低于阈值为墨色"},
            "adaptive": {"type": "boolean", "default": False,
                         "description": "线稿采用局部自适应阈值，覆盖 threshold"},
            "ink": {**_COLOR, "default": "#000000", "description": "线稿墨色"},
        },
        "required": ["src"],
        "outputs": ["vector", "path_count", "colors", "work_size", "source_size", "engine"],
        "requires": _TRACE_DEPS, "example": {"src": "mark.png", "palette": _INKS, "speckle": 1},
    },
    "design.separate": {
        "summary": "标志按专色分版，导出单色 SVG 印版和可编辑图层 / spot color separations",
        "engine": "visioncortex/VTracer 1.0.0 + NumPy + Pillow",
        "tags": ["矢量", "丝网印刷", "专色", "分色", "套色", "切割", "图层", "logo", "plate", "SVG"],
        "inputs": {
            "src": _SRC, "mode": {**_MODE, "default": "pixel"}, "alpha": _ALPHA,
            "max_edge": _EDGE, "palette": {**_colors(8), "description": "1 至 8 种专色，按顺序分版"},
            "paper": {**_COLOR, "description": "可选纸色，落入此色的像素不出墨"},
        },
        "required": ["src", "palette"],
        "outputs": ["vector", "proof", "plates", "unused", "manifest", "work_size", "source_size"],
        "requires": [*_TRACE_DEPS, "py:numpy"],
        "example": {"src": "mark.png", "palette": _INKS[:3], "paper": _INKS[-1]},
    },
    "design.recolor": {
        "summary": "静态 SVG 精确替换填色、描边与渐变色标 / recolor vector paints",
        "engine": "defusedxml + AI Workbench static SVG filter",
        "tags": ["SVG 换色", "标志", "配色替换", "渐变色", "色板", "批量换色", "stroke", "fill", "logo"],
        "inputs": {
            "src": {**_SRC, "description": "静态 SVG，支持十六进制纯色和内联样式"},
            "changes": {"type": "array", "minItems": 1, "maxItems": 64,
                        "items": {"type": "object", "properties": {"from": _COLOR, "to": _COLOR},
                                  "required": ["from", "to"], "additionalProperties": False}},
        },
        "required": ["src", "changes"], "outputs": ["vector", "changed", "colors", "unmatched"],
        "requires": ["py:defusedxml"],
        "example": {"src": "mark.svg", "changes": [{"from": _INKS[1], "to": "#B64037"}]},
    },
    "design.split_sheet": {
        "summary": "按透明间隙或规则网格拆分标志与图标表 / slice logo or sprite sheets",
        "engine": "Pillow",
        "tags": ["拆图", "切图", "图标拆分", "雪碧图", "精灵图", "logo", "透明背景", "grid", "sprite"],
        "inputs": {
            "src": _SRC, "rows": {"type": "integer", "minimum": 1, "maximum": 64},
            "columns": {"type": "integer", "minimum": 1, "maximum": 64},
            "gap": {**_int(1, 2048, 8), "description": "自动模式下用于分隔素材的最小空白行列数"},
            "paper": {**_COLOR, "description": "设为透明的纯色底"},
            "tolerance": {**_int(0, 128, 0), "description": "去底色的逐通道最大距离"},
            "padding": _int(0, 128, 0), "trim": {"type": "boolean", "default": True},
        },
        "required": ["src"], "outputs": ["assets", "count", "first", "manifest"],
        "requires": ["py:PIL"], "example": {"src": "sheet.png", "gap": 8, "padding": 4},
    },
    "design.icon_set": {
        "summary": "应用图标一键导出 ICO、ICNS、多尺寸 PNG 与网站清单 / app icon set",
        "engine": "Pillow + Inkscape for SVG input",
        "tags": ["网站图标", "应用图标", "favicon", "ICO", "ICNS", "PNG", "SVG", "PWA",
                 "Apple Touch Icon", "Windows", "macOS", "多尺寸", "icon"],
        "inputs": {
            "src": {**_SRC, "description": "单帧位图或静态 .svg 文件。SVG 另需 Inkscape 和 defusedxml"},
            "padding": {"type": "number", "minimum": 0, "maximum": 0.4, "default": 0.06,
                        "description": "每侧留白占输出边长的比例"},
            "sizes": {"type": "array", "items": {"type": "integer", "minimum": 8, "maximum": 1024},
                      "minItems": 1, "maxItems": 20, "uniqueItems": True,
                      "default": [16, 32, 48, 64, 128, 180, 192, 256, 512, 1024],
                      "description": "独立 PNG 的尺寸列表。ICO 和 ICNS 始终含多种标准尺寸"},
            "trim": {"type": "boolean", "default": True, "description": "先裁去透明外边距"},
            "background": {**_COLOR, "description": "可选实色背景，省略保留透明"},
        },
        "required": ["src"], "outputs": ["ico", "icns", "png", "manifest", "upscaled", "largest"],
        "requires": ["py:PIL"], "example": {"src": "mark.svg", "padding": 0.08},
    },
    "design.contrast": {
        "summary": "WCAG 2.2 对比度矩阵、可读性阈值与前景色修正建议 / accessible color contrast",
        "engine": "WCAG 2.2 sRGB + Python",
        "tags": ["无障碍", "色彩对比度", "可读性", "色板", "配色检查", "WCAG", "AA", "AAA", "a11y"],
        "inputs": {
            "colors": {**_colors(16), "description": "候选文字或图形颜色"},
            "backgrounds": {**_colors(8), "default": ["#FFFFFF", "#101820"]},
            "target": {"type": "number", "enum": [3, 4.5, 7], "default": 4.5,
                       "description": "对比度目标，修正建议保持背景色不变"},
        },
        "required": ["colors"], "outputs": ["vector", "csv", "pairs", "passes", "target"],
        "requires": [], "example": {"colors": _INKS, "backgrounds": ["#FFFFFF", "#123D44"]},
    },
}


def _rgb(color):
    return tuple(bytes.fromhex(color[1:]))


def _normalize(values):
    result = [s.upper() for s in values]
    if len(set(result)) != len(result):
        raise ValueError("颜色不可重复，忽略大小写。")
    return result


def _json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return str(path)


def _read(path):
    from PIL import Image, ImageOps
    if path.stat().st_size > 48 * _MIB:
        raise ValueError("请使用 48 MiB 以内的单帧位图。")
    try:
        with Image.open(path, formats=["PNG", "JPEG", "WEBP", "BMP"]) as im:
            if (im.width * im.height > 20_000_000 or max(im.size) > 16384
                    or getattr(im, "n_frames", 1) != 1):
                raise ValueError("请提供单帧、最多 2000 万像素、单边不超过 16384 的位图。")
            rgba = ImageOps.exif_transpose(im).convert("RGBA")
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取单帧 PNG、JPEG、WebP 或 BMP 文件。") from exc
    if not rgba.getbbox():
        raise ValueError("图片完全透明。")
    rgba.info.clear()
    return rgba


def _work_image(ctx, p):
    from PIL import Image
    img = _read(ctx.file(p["src"]))
    original = list(img.size)
    edge = p["max_edge"]
    if max(img.size) > edge:
        method = Image.Resampling.NEAREST if p["mode"] == "pixel" else Image.Resampling.LANCZOS
        img.thumbnail((edge, edge), method)
    if min(img.size) < 2:
        raise ValueError("工作图过窄，请调整纵横比或增大 max_edge。")
    img.putalpha(img.getchannel("A").point(lambda v: 255 if v >= p["alpha"] else 0))
    if not img.getbbox():
        raise ValueError("透明度阈值滤除了全部内容，请降低 alpha。")
    return img, original


def _native(ctx, img, options, timeout=45):
    """Only our adapter, fixed library and decoded pixels enter this subprocess."""
    work = ctx.root / "resources" / "design"
    data = (json.dumps([*img.size, options], separators=(",", ":")) + "\n").encode("ascii")
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(work / "trace_worker.py")],
        cwd=work, input=data + img.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=timeout, check=False)
    if proc.returncode == 10:
        raise RuntimeError("VTracer 原生文件缺失或 SHA-256 校验未通过。")
    if proc.returncode == 12:
        raise ValueError("路径过多，请减小 max_edge、提高 speckle 或减少颜色。")
    if proc.returncode or not proc.stdout.startswith(b"<?xml"):
        raise RuntimeError("VTracer 描摹失败，请检查 Windows x64 运行环境及图片复杂度。")
    # The adapter emits only VTracer-generated XML. Rebuild its paths from two fields.
    root = ET.fromstring(proc.stdout)
    paths = []
    for element in root:
        color, d = element.get("fill", ""), element.get("d", "")
        if (element.tag != f"{{{_NS}}}path" or set(element.attrib) != {"fill", "d"}
                or not re.fullmatch(_COLOR["pattern"], color)
                or not re.fullmatch(r"[MmLlHhVvCcSsQqTtAaZz0-9., +Ee\-]+", d)):
            raise RuntimeError("VTracer 返回了无法验证的路径。")
        paths.append((d, color.upper()))
    if not paths:
        raise ValueError("未检测到可描摹的图形，请调整线稿阈值或降噪强度。")
    return paths


def _svg(width, height, view, title):
    elem = ET.Element("svg", xmlns=_NS, width=str(width), height=str(height),
                      viewBox=f"0 0 {view[0]} {view[1]}")
    ET.SubElement(elem, "title").text = title
    return elem


def _draw_paths(elem, paths, prefix, override=None):
    for i, (d, color) in enumerate(paths, 1):
        ET.SubElement(elem, "path", id=f"{prefix}-{i:04d}", d=d, fill=override or color)


def _save_svg(path, elem):
    ET.indent(elem)
    data = ET.tostring(elem, encoding="utf-8", xml_declaration=True)
    if len(data) > 5 * _MIB:
        raise ValueError("SVG 超过 5 MiB，请降低分辨率或色数。")
    path.write_bytes(data)
    return str(path)


def _trace(p, ctx):
    from PIL import Image, ImageOps
    is_ink = p["kind"] == "stencil"
    if is_ink and "palette" in p:
        raise ValueError("线稿模式只接受单一 ink 墨色。")
    img, original = _work_image(ctx, p)
    config = {"mode": p["mode"], "filter_speckle": p["speckle"], "path_precision": 2}
    if p["simplify"]:
        config["simplify"] = p["simplify"]
    if is_ink:
        paper = Image.new("RGB", img.size, "white")
        paper.paste(img, mask=img.getchannel("A"))
        img = ImageOps.grayscale(paper).convert("RGBA")
        config.update(clustering="bw", binary_threshold=p["threshold"], adaptive=p["adaptive"])
    else:
        config["hierarchical"] = p["layers"]
        if "palette" in p:
            config["palette"] = _normalize(p["palette"])
        else:
            config["max_colors"] = p["max_colors"]
    paths = _native(ctx, img, config)
    root = _svg(*original, img.size, "VTracer · Stencil" if is_ink else "VTracer · Artwork")
    ink = p["ink"].upper() if is_ink else None
    _draw_paths(root, paths, "shape", ink)
    colors = [ink] if is_ink else list(dict.fromkeys(color for _, color in paths))
    return {"vector": _save_svg(ctx.out("trace.svg"), root), "path_count": len(paths),
            "colors": colors, "work_size": list(img.size), "source_size": original,
            "engine": "visioncortex/VTracer 1.0.0"}


def _separate(p, ctx):
    import numpy as np
    from PIL import Image
    palette = _normalize(p["palette"])
    choices = _normalize(palette + ([p["paper"]] if "paper" in p else []))
    img, original = _work_image(ctx, p)
    rgba = np.asarray(img)
    rgb = rgba[:, :, :3].astype(np.int32)
    best = np.full(rgba.shape[:2], 3 * 255**2 + 1, dtype=np.int32)
    labels = np.zeros(best.shape, dtype=np.uint8)
    for i, color in enumerate(choices):
        delta = rgb - np.array(_rgb(color), dtype=np.int32)
        distance = np.sum(delta * delta, axis=2, dtype=np.int32)
        closer = distance < best
        labels[closer] = i
        np.minimum(best, distance, out=best)
    labels[rgba[:, :, 3] == 0] = len(palette)
    transitions = (np.count_nonzero(labels[1:] != labels[:-1])
                   + np.count_nonzero(labels[:, 1:] != labels[:, :-1]))
    if transitions > 350_000:
        raise ValueError("专色边界过于密集，请先去噪或减小 max_edge。")
    paints = np.array([(*_rgb(s), 255) for s in palette] + [(0, 0, 0, 0)], dtype=np.uint8)
    proof = Image.fromarray(paints[labels])
    if not proof.getbbox():
        raise ValueError("纸色覆盖了全部图形，请检查纸色与油墨颜色。")
    root = _svg(*original, img.size, "Spot colors")
    root.set("xmlns:inkscape", "http://www.inkscape.org/namespaces/inkscape")
    plates, unused = [], []
    path_count = data_size = 0
    deadline = time.monotonic() + 60
    for i, color in enumerate(palette):
        mask = labels == i
        pixels = int(np.count_nonzero(mask))
        if not pixels:
            unused.append(color)
            continue
        # Independently trace binary masks. A color hidden by a stacked path
        # in the original logo cannot leak into an underlying print plate.
        bitmap = Image.fromarray(np.where(mask, np.uint8(0), np.uint8(255))).convert("RGBA")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("专色分版超时，请减小 max_edge。")
        paths = _native(ctx, bitmap, {"clustering": "bw", "mode": p["mode"],
                                     "filter_speckle": 0}, timeout=min(45, remaining))
        data_size += sum(len(d) for d, _ in paths)
        path_count += len(paths)
        if path_count > 18000 or data_size > 4 * _MIB:
            raise ValueError("专色分版过于复杂，请降低分辨率或色数。")
        key = f"ink-{i + 1:02d}"
        plate = _svg(*original, img.size, f"Spot {i + 1:02d} · {color}")
        _draw_paths(plate, paths, key, "#000000")
        group = ET.SubElement(root, "g", id=key)
        group.set("inkscape:groupmode", "layer")
        group.set("inkscape:label", f"{i + 1:02d}  {color}")
        _draw_paths(group, paths, key, color)
        plates.append({"color": color, "pixels": pixels, "path_count": len(paths),
                       "id": key, "file": _save_svg(ctx.out(f"{key}.svg"), plate)})
    proof_file = ctx.out("ink-assignment.png")
    proof.save(proof_file)
    vector = _save_svg(ctx.out("separations.svg"), root)
    manifest = {"work_size": list(img.size), "source_size": original, "unused": unused,
                "plates": [dict(row, file=Path(row["file"]).name) for row in plates],
                "mode": p["mode"], "proof": proof_file.name, "vector": Path(vector).name}
    return {"vector": vector, "proof": str(proof_file), "plates": plates, "unused": unused,
            "manifest": _json(ctx.out("plates.json"), manifest),
            "work_size": list(img.size), "source_size": original}


def _recolor(p, ctx):
    # Reuse the same static SVG allowlist as inkscape.export. Never forward unfiltered XML.
    from packs.desktop import _clean_svg
    keys = _normalize([item["from"] for item in p["changes"]])
    replacements = {key: row["to"].upper() for key, row in zip(keys, p["changes"])}
    safe, _, _ = _clean_svg(ctx.file(p["src"]))
    root = ET.fromstring(safe)
    root.set("xmlns", _NS)
    found, colors = set(), {}
    changed = 0

    def replace(key, val):
        nonlocal changed
        if key not in ("fill", "stroke", "color", "stop-color"):
            return val
        if not re.fullmatch(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", val.strip()):
            return val
        original = val.strip().upper()
        if len(original) == 4:
            original = "#" + "".join(ch * 2 for ch in original[1:])
        found.add(original)
        result = replacements.get(original, original)
        colors[result] = None
        changed += result != original
        return result

    for node in root.iter():
        node.tag = node.tag.removeprefix(f"{{{_NS}}}")
        for attr, val in node.items():
            if attr == "style":
                declarations = []
                for part in val.split(";"):
                    key, sep, text = part.partition(":")
                    if sep:
                        declarations.append(key + ":" + replace(key, text))
                node.set(attr, ";".join(declarations))
            else:
                node.set(attr, replace(attr, val))
    if not changed:
        raise ValueError("没有匹配可替换的十六进制色值。")
    if len(colors) > 4096:
        raise ValueError("SVG 含有过多独立颜色。")
    # Preserve text whitespace, including that of adjacent tspans.
    dest = ctx.out("recolored.svg")
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if len(data) > 5 * _MIB:
        raise ValueError("换色后 SVG 超过 5 MiB，请先简化文档。")
    dest.write_bytes(data)
    return {"vector": str(dest), "changed": changed, "colors": list(colors),
            "unmatched": [k for k in keys if k not in found]}


def _bands(mask, axis, gap):
    """Find occupied half-open runs, joining gaps smaller than the requested gutter."""
    # getprojection retains even one barely visible pixel in a long row.
    occupied = mask.getprojection()[axis]
    start = last = None
    for pos, filled in enumerate(occupied):
        if filled:
            if last is not None and pos - last - 1 >= gap:
                yield start, last + 1
                start = None
            if start is None:
                start = pos
            last = pos
    if last is not None:
        yield start, last + 1


def _boxes(img, p):
    w, h = img.size
    if "rows" in p:
        rows, cols = p["rows"], p["columns"]
        if w < cols or h < rows or rows * cols > 64:
            raise ValueError("网格最多 64 格，每格至少一像素。")
        for row in range(rows):
            for col in range(cols):
                yield (col * w // cols, row * h // rows,
                       (col + 1) * w // cols, (row + 1) * h // rows)
    else:
        alpha = img.getchannel("A")
        for top, bottom in _bands(alpha, 1, p["gap"]):
            band = alpha.crop((0, top, w, bottom))
            for left, right in _bands(band, 0, p["gap"]):
                yield left, top, right, bottom


def _split(p, ctx):
    from PIL import Image, ImageChops, ImageOps
    if ("rows" in p) != ("columns" in p):
        raise ValueError("请同时给出 rows 与 columns 或省略两者。")
    if p["tolerance"] and "paper" not in p:
        raise ValueError("指定 tolerance 时需给出 paper 颜色。")
    img = _read(ctx.file(p["src"]))
    if "paper" in p:
        match = Image.new("L", img.size, 255)
        for channel, level in zip("RGB", _rgb(p["paper"])):
            band = img.getchannel(channel).point(lambda v: 255 if abs(v - level) <= p["tolerance"] else 0)
            match = ImageChops.darker(match, band)
        img.putalpha(ImageChops.subtract(img.getchannel("A"), match))
    padding = p["padding"]
    regions = []
    area = 0
    for box in _boxes(img, p):
        content = img.crop(box).getbbox()
        if not content:
            continue
        if p["trim"]:
            box = tuple(x + box[i % 2] for i, x in enumerate(content))
        area += (box[2] - box[0] + padding * 2) * (box[3] - box[1] + padding * 2)
        regions.append(box)
        if len(regions) > 64 or area > 32_000_000:
            raise ValueError("分图结果过多或过大，请增大 gap 或减少 padding。")
    if not regions:
        raise ValueError("没有检测到图标，请检查底色和容差。")
    assets = []
    for i, box in enumerate(regions, 1):
        tile = img.crop(box)
        if padding:
            tile = ImageOps.expand(tile, border=padding, fill=(0, 0, 0, 0))
        file = ctx.out(f"asset-{i:02d}.png")
        tile.save(file)
        assets.append({"box": list(box), "size": list(tile.size), "file": str(file)})
    manifest = {"source_size": list(img.size), "padding": padding,
                "assets": [dict(item, file=Path(item["file"]).name) for item in assets]}
    return {"assets": assets, "count": len(assets), "first": assets[0]["file"],
            "manifest": _json(ctx.out("slices.json"), manifest)}


def _icons(p, ctx):
    from PIL import Image
    path = ctx.file(p["src"])
    if path.suffix.casefold() == ".svg":
        from packs import desktop
        result = desktop.run("inkscape.export", {"src": p["src"], "format": "png",
                                                 "width": 1536}, ctx)
        path = Path(result["file"])
    img = _read(path)
    if p["trim"]:
        img = img.crop(img.getbbox())
    bg = (*_rgb(p["background"]), 255) if "background" in p else (0, 0, 0, 0)
    sizes = sorted(p["sizes"])
    ico_sizes = (16, 24, 32, 48, 64, 128, 256)
    all_sizes = sorted({*ico_sizes, *sizes, 512, 1024})
    frames = {}
    upscaled = False
    for size in all_sizes:
        side = max(1, size - 2 * round(size * p["padding"]))
        factor = side / max(img.size)
        upscaled |= factor > 1
        dims = tuple(max(1, round(d * factor)) for d in img.size)
        art = img.resize(dims, Image.Resampling.LANCZOS)
        frame = Image.new("RGBA", (size, size), bg)
        frame.alpha_composite(art, dest=((size - art.width) // 2, (size - art.height) // 2))
        frames[size] = frame
    ico = ctx.out("favicon.ico")
    icns = ctx.out("application.icns")
    frames[256].save(ico, format="ICO", sizes=[(s, s) for s in ico_sizes],
                     append_images=[frames[s] for s in ico_sizes[:-1]])
    frames[1024].save(icns, format="ICNS", append_images=[frames[s] for s in (32, 64, 128, 256, 512)])
    png, icons = [], []
    for size in sizes:
        output = ctx.out(f"icon-{size}.png")
        frames[size].save(output)
        png.append({"size": size, "file": str(output)})
        icons.append({"src": output.name, "sizes": f"{size}x{size}", "type": "image/png"})
    return {"ico": str(ico), "icns": str(icns), "png": png, "largest": png[-1]["file"],
            "manifest": _json(ctx.out("icons.webmanifest"), {"icons": icons}), "upscaled": upscaled}


def _luminance(rgb):
    def linear(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    return sum(w * linear(t) for w, t in zip((0.2126, 0.7152, 0.0722), rgb))


def _ratio(fg, bg):
    return (max(fg, bg) + 0.05) / (min(fg, bg) + 0.05)


def _suggest(rgb, background, target):
    # The caller supplies a failing foreground. Moving toward black or white
    # changes luminance monotonically, so once either mix passes it stays valid.
    low, high = 1, 255
    best = None
    while low <= high:
        step = (low + high) // 2
        for aim in (0, 255):
            test = tuple(round((v * (255 - step) + aim * step) / 255) for v in rgb)
            ratio = _ratio(_luminance(test), background)
            if ratio >= target:
                best = {"color": "#%02X%02X%02X" % test, "ratio": ratio}
                high = step - 1
                break
        else:
            low = step + 1
    return best


def _matrix(ctx, colors, backgrounds, pairs, target):
    width = max(670, 200 + 186 * len(backgrounds))
    height = 174 + 86 * len(colors)
    root = _svg(width, height, [width, height], "WCAG 2.2 · Color contrast")

    def rect(x, y, w, h, fill, radius=0):
        ET.SubElement(root, "rect", x=str(x), y=str(y), width=str(w), height=str(h),
                      rx=str(radius), fill=fill)

    def text(x, y, content, size=14, color="#16333C", weight=500):
        el = ET.SubElement(root, "text", x=str(x), y=str(y), fill=color, **{
            "font-size": str(size), "font-family": "Segoe UI, Arial, sans-serif",
            "font-weight": str(weight)})
        el.text = content

    rect(0, 0, width, height, "#F6F6F0")
    text(30, 45, "Color contrast", 30, weight=700)
    text(31, 73, f"WCAG 2.2     /     sRGB     /     Target {target:g} to 1", 15)
    text(31, 119, "Foreground", weight=700)
    for col, bg in enumerate(backgrounds):
        x = 176 + 186 * col
        rect(x, 101, 20, 20, bg, 5)
        text(x + 30, 117, bg, weight=700)
    for row, color in enumerate(colors):
        y = 137 + 86 * row
        rect(31, y + 20, 26, 26, color, 6)
        text(66, y + 39, color, weight=700)
        for col, bg in enumerate(backgrounds):
            pair = pairs[row * len(backgrounds) + col]
            x = 176 + 186 * col
            rect(x, y, 174, 74, "#FFFFFF", 8)
            rect(x + 6, y + 6, 57, 62, bg, 5)
            text(x + 15, y + 46, "Aa", 28, color, 700)
            visible = math.floor(pair["ratio"] * 1000) / 1000
            text(x + 75, y + 31, f"{visible:.3f}", 18, weight=700)
            if pair["passes"]:
                text(x + 75, y + 55, "PASS", 13, "#126342", 700)
            else:
                text(x + 75, y + 55, "FAIL", 13, "#A23223", 700)
    return _save_svg(ctx.out("contrast.svg"), root)


def _contrast(p, ctx):
    colors = _normalize(p["colors"])
    backgrounds = _normalize(p["backgrounds"])
    target = p["target"]
    pairs = []
    for color in colors:
        rgb = _rgb(color)
        fg = _luminance(rgb)
        for background in backgrounds:
            bg = _luminance(_rgb(background))
            ratio = _ratio(fg, bg)
            pairs.append({"color": color, "background": background, "ratio": ratio,
                          "aa": ratio >= 4.5, "aaa": ratio >= 7, "large_aa": ratio >= 3,
                          "large_aaa": ratio >= 4.5, "non_text": ratio >= 3,
                          "passes": ratio >= target,
                          "suggestion": None if ratio >= target else _suggest(rgb, bg, target)})
    csv_file = ctx.out("contrast.csv")
    fields = [k for k in pairs[0] if k != "suggestion"]
    with csv_file.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([*fields, "target", "suggested_color", "suggested_ratio"])
        for pair in pairs:
            fix = pair["suggestion"] or {}
            writer.writerow([*(pair[k] for k in fields), target, fix.get("color"), fix.get("ratio")])
    return {"vector": _matrix(ctx, colors, backgrounds, pairs, target), "csv": str(csv_file),
            "pairs": pairs, "passes": sum(row["passes"] for row in pairs), "target": target}


_OPS = {
    "design.trace": _trace,
    "design.separate": _separate,
    "design.recolor": _recolor,
    "design.split_sheet": _split,
    "design.icon_set": _icons,
    "design.contrast": _contrast,
}


def run(op: str, p: dict, ctx) -> dict:
    from aiwb.base import WorkError, input_schema, validate
    if op not in _OPS:
        raise ValueError("未知设计操作。")
    spec = SPECS[op]
    try:
        validate(p, input_schema(spec))
    except WorkError as exc:
        raise ValueError(str(exc)) from exc
    defaults = {k: v["default"] for k, v in spec["inputs"].items() if "default" in v}
    return _OPS[op]({**defaults, **p}, ctx)
