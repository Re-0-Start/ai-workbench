"""Offline, bounded OCR. Only normalized image bytes enter the local Wasm engine."""
import hashlib
import io
import json
import math
import os
import re
import subprocess


_FILE = {"type": "string", "format": "file",
         "description": "工作区内的单帧 PNG、JPEG、BMP、TIFF 或 WebP 图片"}
_PREPARE = {
    "crop": {"type": "array", "minItems": 4, "maxItems": 4,
             "items": {"type": "integer", "minimum": 0, "maximum": 16000},
             "description": "按 EXIF 校正后的原图像素 [左, 上, 宽, 高] 裁剪"},
    "rotate": {"type": "integer", "enum": [0, 90, 180, 270], "default": 0,
               "description": "裁剪后顺时针旋转的角度"},
    "scale": {"type": "number", "minimum": 0.25, "maximum": 4, "default": 1,
              "description": "缩放倍数。小字可试 2，超大扫描页可试 0.5"},
    "filter": {"type": "string", "enum": ["color", "gray", "contrast", "otsu"],
               "default": "color", "description": "保留颜色、灰度、灰度拉伸或 Otsu 二值化"},
    "invert": {"type": "boolean", "default": False, "description": "反色，适合深色背景浅色字"},
    "padding": {"type": "integer", "minimum": 0, "maximum": 256, "default": 0,
                "description": "缩放后四周增加的白边像素数"},
    "dpi": {"type": "integer", "minimum": 70, "maximum": 600, "default": 300,
            "description": "处理后图像的分辨率，决定 PDF 纸张尺寸"},
}
_LANGUAGES = ("chi_sim+eng", "chi_sim", "eng", "eng+chi_sim")
_PSM = {"auto": 3, "block": 6, "line": 7, "word": 8, "sparse": 11}
_OCR = {
    "language": {"type": "string", "enum": list(_LANGUAGES), "default": "chi_sim+eng",
                 "description": "简中为主的混排、简中、英语或英语为主的混排"},
    "layout": {"type": "string", "enum": list(_PSM), "default": "auto",
               "description": "自动分栏、单个文本块、单行、单词或稀疏文字"},
}
_RESULTS = ["text", "txt", "json", "tsv", "confidence", "word_count", "page_count"]
_ENGINE = "Tesseract.js Core 7.0.0 (Wasm LSTM) + Pillow"
_HASHES = {
    "recognize.cjs": "6b83f3a498904db8c5110dacb7f48549de7cab1e16b760abdcc3eb3e5f9437b5",
    "tesseract-core-simd-lstm.js": "e48e2f02ddae3716c8dd24bf41cd290d4efa96892d689cdc4013c2545d63f469",
    "tesseract-core-simd-lstm.wasm": "34e8d50cac216427d86bf397d610fdd9f49492539bbcdfbfccc4eda20c810bea",
    "eng.traineddata.gz": "45b4cb346724ac1774f1c36f42f182b887bcdb28ebe63e6fff90ac41f3fcff91",
    "chi_sim.traineddata.gz": "b8a23f10c7de500891eb458a8adc9cc58ab7f242f08b7d149f5e9aea4ad5db7c",
}
_RUNTIME = ["py:PIL", "tool:node", *("resource:ocr/" + name for name in _HASHES)]
SPECS = {
    "ocr.prepare": {
        "summary": "扫描件与截图预处理，旋转、反色、放大小字、二值化 / OCR preprocessing",
        "engine": "Pillow", "tags": ["图像增强", "裁剪", "扫描件", "二值化", "灰度", "Otsu"],
        "inputs": {"src": _FILE, **_PREPARE}, "required": ["src"],
        "outputs": ["image", "source_size", "width", "height"],
        "requires": ["py:PIL"],
        "example": {"src": "input.png", "scale": 2, "filter": "contrast", "padding": 10},
    },
    "ocr.image": {
        "summary": "离线提取图片中的简体中文和英文，返回文字、坐标、置信度 / image to text OCR",
        "engine": _ENGINE,
        "tags": ["图片转文字", "截图识字", "识别文字", "中英混排", "光学字符识别", "扫描件",
                 "文字提取", "识别框", "版面", "TSV", "Tesseract", "offline"],
        "inputs": {"src": _FILE, **_PREPARE, **_OCR}, "required": ["src"],
        "outputs": [*_RESULTS, "image", "preview"],
        "requires": _RUNTIME,
        "example": {"src": "input.png", "language": "chi_sim+eng", "layout": "block"},
    },
    "ocr.searchable_pdf": {
        "summary": "多张扫描图片按顺序生成含隐藏文字层的可搜索 PDF / searchable PDF from images",
        "engine": _ENGINE + " + pypdf",
        "tags": ["双层PDF", "可检索PDF", "图片转PDF", "扫描件", "复制文字", "文字层", "Tesseract"],
        "inputs": {"sources": {"type": "array", "items": _FILE, "minItems": 1, "maxItems": 12,
                               "description": "按页序传入 1–12 张单帧图片，各页共用预处理参数"},
                   **_PREPARE, **_OCR},
        "required": ["sources"], "outputs": [*_RESULTS, "pdf"],
        "requires": [*_RUNTIME, "py:pypdf"],
        "example": {"sources": ["input.png"], "language": "chi_sim+eng", "dpi": 300},
    },
}
_TSV_HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"


def _check_params(op, p):
    if op not in SPECS:
        raise ValueError("未知 OCR 操作")
    spec = SPECS[op]
    if set(p) - spec["inputs"].keys() or set(spec["required"]) - p.keys():
        raise ValueError("请核对 OCR 所需参数")
    values = {k: s["default"] for k, s in spec["inputs"].items() if "default" in s}
    values.update(p)
    for key, val in values.items():
        s = spec["inputs"][key]
        valid = {"number": type(val) in (int, float), "integer": type(val) is int,
                 "boolean": type(val) is bool, "array": type(val) is list,
                 "string": type(val) is str}[s["type"]]
        if not valid or ("enum" in s and val not in s["enum"]) or (
                "minimum" in s and not s["minimum"] <= val <= s["maximum"]):
            raise ValueError(f"OCR 参数无效 {key}")
    if "crop" in values:
        crop = values["crop"]
        if len(crop) != 4 or any(type(n) is not int or not 0 <= n <= 16000 for n in crop):
            raise ValueError("请用 [左, 上, 宽, 高] 指定裁剪范围")
    if "sources" in values and (not 1 <= len(values["sources"]) <= 12 or
                                any(not isinstance(x, str) for x in values["sources"])):
        raise ValueError("PDF 需 1–12 张本地图片")
    return values


def _otsu(gray):
    """Find the split with maximum between-class variance in an 8-bit histogram."""
    counts = gray.histogram()
    total = sum(counts)
    mean_sum = sum(i * n for i, n in enumerate(counts))
    count = value_sum = best = 0
    threshold = 127
    for i, n in enumerate(counts):
        count += n
        value_sum += i * n
        if 0 < count < total:
            score = (value_sum * total - mean_sum * count) ** 2 / (count * (total - count))
            if score > best:
                threshold, best = i, score
    return gray.point([0 if v <= threshold else 255 for v in range(256)])


def _open(path):
    from PIL import Image, ImageOps

    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("单个 OCR 文件不能超过 32 MiB")
    try:
        with Image.open(path, formats=["PNG", "JPEG", "BMP", "TIFF", "WEBP"]) as src:
            if max(src.size) > 16000 or src.width * src.height > 32_000_000:
                raise ValueError("原图限 3200 万像素，单边最多 16000 像素")
            if getattr(src, "is_animated", False):
                raise ValueError("每个输入文件只允许一张图片，请先拆分多页或多帧图像")
            im = ImageOps.exif_transpose(src)
            if "A" in im.getbands() or "transparency" in im.info:
                rgba = im if im.mode == "RGBA" else im.convert("RGBA")
                im = Image.new("RGB", rgba.size, "white")
                im.paste(rgba, mask=rgba.getchannel("A"))
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im.info.clear()
            return im
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("图片过大、损坏或格式不支持。请使用单帧 PNG、JPEG、BMP、TIFF 或 WebP") from exc


def _prepare(original, p):
    from PIL import Image, ImageOps

    crop = p.get("crop", [0, 0, original.width, original.height])
    x, y, width, height = crop
    if width < 1 or height < 1 or x + width > original.width or y + height > original.height:
        raise ValueError("OCR 裁剪框超出图片或面积为零")
    rotate, scale, pad = p["rotate"], p["scale"], p["padding"]
    w, h = (height, width) if rotate in (90, 270) else (width, height)
    dest = round(w * scale), round(h * scale)
    out_w, out_h = dest[0] + 2 * pad, dest[1] + 2 * pad
    if min(dest) < 1 or max(out_w, out_h) > 12000 or out_w * out_h > 16_000_000:
        raise ValueError("处理后图像应在 1600 万像素内，每边 1–12000 像素，请调整裁剪或 scale")
    im = original.crop((x, y, x + width, y + height)) if "crop" in p else original
    if rotate:
        im = im.rotate(-rotate, expand=True)
    if p["filter"] != "color":
        im = im.convert("L")
    if p["invert"]:
        im = ImageOps.invert(im)
    if dest != im.size:
        im = im.resize(dest, Image.Resampling.LANCZOS)
    if p["filter"] == "contrast":
        im = ImageOps.autocontrast(im)
    elif p["filter"] == "otsu":
        im = _otsu(im)
    if pad:
        im = ImageOps.expand(im, border=pad, fill="white")
    page = {"source_size": list(original.size), "width": im.width, "height": im.height,
            "crop": crop, **{key: p[key] for key in _PREPARE if key != "crop"}}
    return im, page


def _recognize(ctx, p, payload, pdf):
    assets = ctx.root / "resources" / "ocr"
    for name, digest in _HASHES.items():
        if name.endswith(".gz") and name.split(".")[0] not in p["language"].split("+"):
            continue
        path = assets / name
        try:
            if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
                raise OSError
            with path.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                    raise OSError
        except OSError:
            raise RuntimeError(f"OCR 离线资源缺失或 SHA-256 校验失败，请恢复 resources/ocr/{name}") from None
    command = [str(ctx.tool("node")), "--no-addons", "--max-old-space-size=256",
               str(assets / "recognize.cjs"), p["language"], str(_PSM[p["layout"]]),
               str(p["dpi"]), "pdf" if pdf else "image"]
    # No inherited Node preload hooks, module lookup paths, proxies or credentials.
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    proc = subprocess.run(command, input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=240 if pdf else 90, env=env, cwd=assets,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    raw, sep, data = proc.stdout.partition(b"\n")
    if proc.returncode or not sep or (pdf and not data.startswith(b"%PDF-")):
        raise RuntimeError("本地 OCR 引擎未能完成识别。请检查 Node.js 的 WebAssembly SIMD 支持或缩小输入")
    return json.loads(raw), data


def _source_box(box, page):
    """Map both opposite corners back through padding, resize, rotation and crop."""
    x, y, w, h = page["crop"]
    r, pad = page["rotate"], page["padding"]
    rw, rh = (h, w) if r in (90, 270) else (w, h)

    def invert(u, v):
        a = (u - pad) * rw / (page["width"] - 2 * pad)
        b = (v - pad) * rh / (page["height"] - 2 * pad)
        left, top = {0: (a, b), 90: (b, h - a), 180: (w - a, h - b), 270: (w - b, a)}[r]
        return x + min(w, max(0, left)), y + min(h, max(0, top))

    x1, y1 = invert(*box[:2])
    x2, y2 = invert(*box[2:])
    return [math.floor(min(x1, x2)), math.floor(min(y1, y2)),
            math.ceil(max(x1, x2)), math.ceil(max(y1, y2))]


def _confidence(value):
    # Test before rounding. The closed range also excludes NaN and infinities.
    if type(value) not in (int, float) or not 0 <= value <= 100:
        raise RuntimeError("OCR 引擎返回的置信度无效")
    return value


def _read_page(page, output, tsv):
    words = []
    for line in output["tsv"].split("\n"):
        if not line:
            continue
        fields = line.split("\t", 11)
        if len(fields) != 12:
            raise RuntimeError("OCR 版面数据不完整")
        fields[1] = str(page["page"])
        text = fields[11]
        if fields[0] == "5" and text.strip():
            block, para, row, word, left, top, width, height = map(int, fields[2:10])
            box = [left, top, left + width, top + height]
            words.append({"text": text, "confidence": round(_confidence(float(fields[10])), 3), "box": box,
                          "source_box": _source_box(box, page), "block": block,
                          "paragraph": para, "line": row, "word": word})
        # Preserve exact tokens in JSON. Prefix possible spreadsheet formulas only in TSV.
        safe = text.replace("\t", " ").replace("\r", " ")
        fields[11] = "'" + safe if safe.lstrip().startswith(("=", "+", "-", "@")) else safe
        tsv.write("\t".join(fields) + "\n")
    raw = output["text"]
    text = re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", raw)
    page.update(words=words, text=text, raw_text=raw,
                confidence=_confidence(output["confidence"]) if words else 0)


def _phrase_layer(page):
    """Tesseract's word renderer inserts literal spaces inside Chinese search terms."""
    groups = []
    for word in page["words"]:
        row = (word["block"], word["paragraph"], word["line"])
        text, box = word["text"], word["box"]
        if groups and groups[-1][0] == row and re.fullmatch(
                r"[\u3400-\u9fff]{2}", groups[-1][1][-1] + text[0]):
            _, prev, (x1, y1, x2, y2) = groups[-1]
            groups[-1] = (row, prev + text, [min(x1, box[0]), min(y1, box[1]),
                                             max(x2, box[2]), max(y2, box[3])])
        else:
            groups.append((row, text, box))
    # Reuse the pinned renderer's embedded GlyphLessFont (fixed 500/1000 advance).
    # Only the invisible text stream is replaced. Tokens are UTF-16BE hex strings.
    scale = 72 / page["dpi"]
    layer = bytearray(b"BT\n3 Tr\n")
    for i, (row, text, (x1, y1, x2, y2)) in enumerate(groups):
        if i + 1 < len(groups) and groups[i + 1][0] == row:
            text += " "
        encoded = text.encode("utf-16-be")
        size = max(1, y2 - y1) * scale
        stretch = 400 * max(1, x2 - x1) * scale / (size * len(encoded))
        layer += b"1 0 0 1 %.4f %.4f Tm /f-0-0 %.4f Tf %.4f Tz [ <%s> ] TJ\n" % (
            x1 * scale, (page["height"] - y2) * scale, size, stretch, encoded.hex().encode("ascii"))
    return bytes(layer) + b"ET\n"


def _save_pdf(document, pages, path):
    if not any(page["raw_text"] != page["text"] for page in pages):
        path.write_bytes(document)
        return
    from pypdf import PdfWriter

    writer = PdfWriter(clone_from=io.BytesIO(document))
    for pdf_page, page in zip(writer.pages, pages, strict=True):
        if page["raw_text"] == page["text"]:
            continue
        stream = pdf_page.get_contents()
        # This PDF was produced entirely by the local pinned renderer, never read from a project.
        image, split, body = stream.get_data().partition(b"BT\n")
        font = pdf_page["/Resources"]["/Font"]["/f-0-0"]["/DescendantFonts"][0].get_object()
        if not split or not body.startswith(b"3 Tr") or font["/DW"] != 500:
            raise RuntimeError("OCR 文字层结构异常，请检查本地引擎版本")
        stream.set_data(image + _phrase_layer(page))
        pdf_page.replace_contents(stream)
        pdf_page.compress_content_streams()
    writer.write(path)


def run(op: str, p: dict, ctx) -> dict:
    p = _check_params(op, p)
    pdf = op == "ocr.searchable_pdf"
    paths = [ctx.file(name) for name in (p["sources"] if pdf else [p["src"]])]
    if sum(path.stat().st_size for path in paths) > 96 * 1024 * 1024:
        raise ValueError("OCR 输入文件合计不能超过 96 MiB")
    pages, payload, total_pixels = [], bytearray(), 0
    for index, path in enumerate(paths, 1):
        original = _open(path)
        prepared, page = _prepare(original, p)
        page["page"] = index
        pages.append(page)
        total_pixels += prepared.width * prepared.height
        if total_pixels > 40_000_000:
            raise ValueError("处理后图像合计限 4000 万像素，请分批或减小 scale")
        buffer = io.BytesIO()
        prepared.save(buffer, "PNG", dpi=(p["dpi"], p["dpi"]))
        if op == "ocr.prepare":
            image = ctx.out("prepared.png")
            image.write_bytes(buffer.getbuffer())
            return {"image": str(image), "source_size": page["source_size"],
                    "width": prepared.width, "height": prepared.height}
        if len(payload) + buffer.tell() + 4 > 96 * 1024 * 1024:
            raise ValueError("预处理后 PNG 总大小超过 96 MiB，请分批或减小 scale")
        payload += buffer.tell().to_bytes(4, "big")
        payload += buffer.getbuffer()
        del prepared
        if pdf:
            del original, buffer
    output, document = _recognize(ctx, p, payload, pdf)
    del payload
    tsv = io.StringIO()
    tsv.write(_TSV_HEADER)
    for page, raw in zip(pages, output["pages"], strict=True):
        _read_page(page, raw, tsv)
    text = "\f\n".join(page["text"] for page in pages)
    count = sum(len(page["words"]) for page in pages)
    confidence = sum(len(page["words"]) * page["confidence"] for page in pages) / max(1, count)
    result = {"text": text, "confidence": round(confidence, 2),
              "word_count": count, "page_count": len(pages)}
    layout = {**result, "engine": SPECS[op]["engine"], "tesseract_version": output["version"],
              "language": p["language"], "layout": p["layout"], "pages": pages}
    for ext, string in (("txt", text), ("tsv", tsv.getvalue()),
                        ("json", json.dumps(layout, ensure_ascii=False, allow_nan=False))):
        file = ctx.out("ocr." + ext)
        file.write_text(string, encoding="utf-8", newline="\n")
        result[ext] = str(file)
    if pdf:
        file = ctx.out("searchable.pdf")
        _save_pdf(document, pages, file)
        result["pdf"] = str(file)
    else:
        from PIL import ImageDraw
        image, preview = ctx.out("prepared.png"), ctx.out("boxes.png")
        image.write_bytes(buffer.getbuffer())
        draw = ImageDraw.Draw(original)
        for word in pages[0]["words"]:
            x1, y1, x2, y2 = word["source_box"]
            if x2 > x1 and y2 > y1:
                color = "#0074d9" if word["confidence"] >= 70 else "#e07400"
                draw.rectangle((x1, y1, x2 - 1, y2 - 1), outline=color, width=2)
        original.save(preview, "PNG")
        result.update(image=str(image), preview=str(preview))
    return result
