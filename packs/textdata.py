"""Offline QR, barcode, structured data, text and design utilities."""
from __future__ import annotations

import base64
from collections import Counter
from html import escape
from io import BytesIO
import json
import math
import re
import struct
import unicodedata

__all__ = ["SPECS", "run"]

_MIB = 1024 * 1024
_FILE = {"type": "string", "format": "file"}
_DATA = {**_FILE, "description": "本地 UTF-8 的 .json、.yaml 或 .yml 文件，最多 1 MiB"}
_COLOR = {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$", "maxLength": 7}
_QR_LIMITS = {"L": 2953, "M": 2331, "Q": 1663, "H": 1273}
_QR_INPUT = {
    "text": {"type": "string", "minLength": 1, "maxLength": 2953,
             "description": "保留空白的 UTF-8 文本。L/M/Q/H 分别最多 2953/2331/1663/1273 字节"},
    "error": {"type": "string", "enum": ["L", "M", "Q", "H"], "default": "M",
              "description": "纠错级别，H 最高"},
    "scale": {"type": "integer", "minimum": 3, "maximum": 16, "default": 10,
              "description": "一个模块的像素边长"},
    "border": {"type": "integer", "minimum": 4, "maximum": 16, "default": 4,
               "description": "四周留白宽度，以模块计"},
    "dark": {**_COLOR, "default": "#000000", "description": "前景色，深色 #RRGGBB"},
    "light": {**_COLOR, "default": "#FFFFFF", "description": "背景色，浅色 #RRGGBB"},
}
_QR_OUTPUT = ["image", "version", "width", "height", "error", "verified"]
_QR_EXAMPLE = {"text": "AI 工作台 · 离线作品 2026 / A-008", "error": "Q", "scale": 10,
               "border": 4, "dark": "#15364A"}
_LINE = {"type": "string", "minLength": 1, "maxLength": 256}
_SCAN_REQ = ["py:PIL", "py:zxingcpp"]


def _spec(summary, engine, tags, inputs, required, outputs, requires, example):
    return {"summary": summary, "engine": engine, "tags": tags, "inputs": inputs,
            "required": required, "outputs": outputs, "requires": requires, "example": example}


SPECS = {
    "qr.segno": _spec(
        "生成二维码 PNG 并独立回读 / create and verify QR code with Segno",
        "Segno + ZXing-C++", ["生成二维码", "制作二维码", "彩色二维码", "验码", "QR", "Segno"],
        _QR_INPUT, ["text"], _QR_OUTPUT, ["py:segno", *_SCAN_REQ], _QR_EXAMPLE),
    "qr.qrcode": _spec(
        "生成二维码 PNG 并独立回读 / create and verify QR code with python-qrcode",
        "python-qrcode + ZXing-C++", ["生成二维码", "制作二维码", "彩色二维码", "验码", "QR", "qrcode"],
        _QR_INPUT, ["text"], _QR_OUTPUT, ["py:qrcode", *_SCAN_REQ], _QR_EXAMPLE),
    "barcode.create": _spec(
        "生成并回读商品条码或库存标签 / EAN-8, EAN-13 and Code 128 barcode PNG",
        "python-barcode + Pillow + ZXing-C++", ["生成条形码", "EAN13", "EAN8", "Code128", "校验位", "标签"],
        {"text": {"type": "string", "minLength": 1, "maxLength": 64,
                  "description": "EAN-8 输入 7 或 8 位，EAN-13 输入 12 或 13 位，Code 128 使用可打印 ASCII"},
         "format": {"type": "string", "enum": ["ean8", "ean13", "code128"], "default": "code128"},
         "scale": {"type": "integer", "minimum": 2, "maximum": 6, "default": 3,
                   "description": "最窄条纹的像素宽度"},
         "label": {"type": "boolean", "default": True, "description": "在条纹下方标注完整内容"}},
        ["text"], ["image", "format", "text", "width", "height", "verified"], ["py:barcode", *_SCAN_REQ],
        {"format": "ean13", "text": "400638133393"}),
    "barcode.decode": _spec(
        "读取图中多个二维码与条形码 / decode QR, EAN and Code 128 with positions",
        "ZXing-C++ + Pillow", ["扫码", "识别二维码", "条码识别", "扫描条形码", "解码", "EAN", "Code128", "QR"],
        {"src": {**_FILE, "description": "单帧 PNG、JPEG、WebP 或 BMP 图片"}},
        ["src"], ["report", "codes", "count", "width", "height"], _SCAN_REQ, {"src": "labels.png"}),
    "html.text": _spec(
        "提取本地网页正文、标题与表格文本 / extract readable text from HTML",
        "Beautiful Soup + html.parser", ["网页转文字", "HTML 转 TXT", "去标签", "抽取正文", "网页提取"],
        {"src": {**_FILE, "description": "UTF-8 的 HTML 或 HTM 文件，最多 512 KiB"}},
        ["src"], ["text", "characters", "title"], ["py:bs4"], {"src": "article.html"}),
    "markdown.html": _spec(
        "将 Markdown 排版成独立离线阅读页 / render Markdown to self-contained HTML",
        "markdown-it-py", ["Markdown 转 HTML", "MD 转网页", "打印", "离线阅读", "排版", "目录"],
        {"src": {**_FILE, "description": "UTF-8 的 MD、Markdown 或 TXT 文件，最多 256 KiB"},
         "title": {"type": "string", "minLength": 1, "maxLength": 160, "description": "浏览器标题，默认取首个一级标题"},
         "toc": {"type": "boolean", "default": True, "description": "有多个二级标题时加入本页目录"}},
        ["src"], ["html", "title", "headings", "images_omitted", "links_removed"], ["py:markdown_it"],
        {"src": "article.md", "toc": True}),
    "data.convert": _spec(
        "JSON 与 YAML 互转、缩进与键排序 / convert or format JSON and YAML",
        "PyYAML SafeLoader + json", ["YAML 转 JSON", "JSON 转 YAML", "YML", "格式化", "配置文件", "排序"],
        {"src": _DATA, "to": {"type": "string", "enum": ["auto", "json", "yaml"], "default": "auto",
                              "description": "auto 将 JSON 转为 YAML，将 YAML 转为 JSON"},
         "sort_keys": {"type": "boolean", "default": False}},
        ["src"], ["data", "format", "nodes"], ["py:yaml"], {"src": "items.yaml", "to": "json"}),
    "data.validate": _spec(
        "按本地 JSON Schema 子集检查 JSON 或 YAML / validate data with offline schema",
        "jsonschema Draft 2020-12 + PyYAML", ["校验", "JSON Schema", "字段检查", "配置检查", "YAML", "JSON"],
        {"src": _DATA, "schema": {**_FILE, "description": "本地 .json 规则，最多 64 KiB，无引用、正则或外部模式"},
         "max_errors": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}},
        ["src", "schema"], ["report", "valid", "errors", "truncated"],
        ["py:yaml", "py:jsonschema", "py:referencing"], {"src": "items.yaml", "schema": "items.schema.json"}),
    "text.match": _spec(
        "按相似度查找候选名称，标注并列项 / fuzzy match names against a local list",
        "RapidFuzz + Unicode NFKC", ["模糊匹配", "名称对齐", "相似文本", "近似查找", "fuzzy", "RapidFuzz"],
        {"queries": {"type": "array", "minItems": 1, "maxItems": 100, "items": _LINE},
         "choices": {"type": "array", "minItems": 1, "maxItems": 5000, "items": _LINE,
                     "description": "候选名单。与 src 二选一"},
         "src": {**_FILE, "description": "UTF-8 文本名单，每行一个候选项。与 choices 二选一"},
         "threshold": {"type": "number", "minimum": 0, "maximum": 100, "default": 70},
         "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 3},
         "method": {"type": "string", "enum": ["ratio", "token_sort"], "default": "ratio",
                    "description": "ratio 保留顺序，token_sort 按空白分词并排序后比对"}},
        ["queries"], ["report", "results", "matched"], ["py:rapidfuzz"],
        {"queries": ["ＡＢＣ 123", "富士苹果"], "choices": ["abc 123", "富士苹果礼盒", "青苹果"]}),
    "css.palette": _spec(
        "从 CSS 声明提取并汇总色板 / extract CSS color palette and swatch sheet",
        "tinycss2 + Pillow", ["CSS 提取颜色", "配色", "色板", "样式表", "调色板", "颜色统计", "swatches"],
        {"src": {**_FILE, "description": "UTF-8 的 .css 文件，最多 256 KiB"},
         "limit": {"type": "integer", "minimum": 1, "maximum": 128, "default": 32,
                   "description": "色卡收录的高频颜色数，JSON 报告保留所有识别结果"}},
        ["src"], ["report", "image", "colors", "total", "parse_errors"], ["py:tinycss2", "py:PIL"],
        {"src": "theme.css"}),
    "font.coverage": _spec(
        "检查字体能否覆盖指定文案，列出缺字 / audit Unicode font coverage",
        "fontTools", ["字体缺字", "方框字", "字库检查", "字体覆盖", "中文字体", "TTF", "OTF", "cmap"],
        {"src": {**_FILE, "description": "单个未压缩的 TTF 或 OTF 文件，最多 32 MiB"},
         "text": {"type": "string", "minLength": 1, "maxLength": 16384,
                  "description": "按原文 Unicode 码位逐个检查，跳过空白、控制符及变体选择符"}},
        ["src", "text"], ["report", "checked", "covered", "missing"], ["py:fontTools"],
        {"src": "poster.ttf", "text": "春日集市 · Spring 2026"}),
}


def _read(path, suffixes, limit):
    if path.suffix.casefold() not in suffixes:
        raise ValueError("请选择以下格式的本地文件 " + "、".join(sorted(suffixes)))
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"文件超过 {limit // 1024} KiB 上限。")
    return raw


def _text(path, suffixes, limit):
    try:
        text = _read(path, suffixes, limit).decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("请输入 UTF-8 文本。") from None
    if "\0" in text or not text.strip():
        raise ValueError("文本为空或包含 NUL 字符。")
    return text


def _save(ctx, name, text):
    out = ctx.out(name)
    out.write_text(text, encoding="utf-8", newline="\n")
    return str(out)


def _json(obj, sort=False):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=sort) + "\n"


def _report(ctx, name, payload):
    return _save(ctx, name + ".json", _json(payload))


# Generated codes are checked on their encoded PNG bytes, before any file is committed.
def _scan(img):
    import zxingcpp as zx
    kinds = (zx.BarcodeFormat.QRCode, zx.BarcodeFormat.Code128,
             zx.BarcodeFormat.EAN13, zx.BarcodeFormat.EAN8)
    return [c for c in zx.read_barcodes(img, formats=kinds, text_mode=zx.TextMode.Plain) if c.valid]


def _kind(code):
    return {"QRCode": "qr", "EAN13": "ean13", "EAN8": "ean8", "Code128": "code128"}[code.format.name]


def _checked(ctx, png, kind, raw, error=None, *, name=None):
    from PIL import Image
    with Image.open(BytesIO(png), formats=["PNG"]) as image:
        codes = _scan(image.convert("L"))
        if not any(_kind(c) == kind and c.bytes == raw and (not error or c.ec_level == error)
                   for c in codes):
            raise ValueError("ZXing-C++ 未能从生成的 PNG 回读相同内容，请调整颜色或放大比例。")
        width, height = image.size
    dest = ctx.out((name or kind) + ".png")
    dest.write_bytes(png)
    return {"image": str(dest), "width": width, "height": height, "verified": True}


def validate_qr(p):
    from PIL import ImageColor
    raw = p["text"].encode("utf-8")
    error = p["error"]
    if not 1 <= len(raw) <= _QR_LIMITS[error]:
        raise ValueError(f"{error} 级二维码最多可写 {_QR_LIMITS[error]} 个 UTF-8 字节。")
    dark, light = p["dark"], p["light"]
    if ImageColor.getcolor(light, "L") - ImageColor.getcolor(dark, "L") < 110:
        raise ValueError("请用深色前景、浅色背景，两个颜色的灰度差至少为 110。")
    return raw

def _qr(op, p, ctx):
    raw=validate_qr(p)
    error, scale, border = p["error"], p["scale"], p["border"]
    dark, light = p["dark"], p["light"]
    buf = BytesIO()
    if op == "qr.segno":
        import segno
        # One byte segment, regular QR, no implicit error-level upgrade in either engine.
        symbol = segno.make_qr(raw, mode="byte", encoding="utf-8", error=error, boost_error=False)
        symbol.save(buf, kind="png", scale=scale, border=border, dark=dark, light=light)
    else:
        import qrcode
        symbol = qrcode.QRCode(box_size=scale, border=border,
                               error_correction=getattr(qrcode.constants, "ERROR_CORRECT_" + error))
        symbol.add_data(qrcode.util.QRData(raw, mode=qrcode.util.MODE_8BIT_BYTE), optimize=0)
        symbol.make(fit=True)
        symbol.make_image(fill_color=dark, back_color=light).save(buf, format="PNG")
    image = _checked(ctx, buf.getvalue(), "qr", raw, error, name=op.split(".")[1])
    return {**image, "version": symbol.version, "error": error}


def _barcode(p, ctx):
    import barcode
    from PIL import Image, ImageDraw, ImageFont
    kind, text, scale = p["format"], p["text"], p["scale"]
    if kind == "code128":
        if not re.fullmatch(r"[ -~]{1,64}", text):
            raise ValueError("Code 128 请使用 1 至 64 个可打印 ASCII 字符。")
        obj = barcode.get(kind, text)
    else:
        digits = 12 if kind == "ean13" else 7
        if len(text) not in (digits, digits+1) or not re.fullmatch(r"[0-9]+", text):
            raise ValueError(f"请提供 {digits} 位数字，或含校验位的 {digits+1} 位数字。")
        obj = barcode.get(kind, text[:digits])
        if len(text) > digits and obj.get_fullcode() != text:
            raise ValueError("EAN 校验位有误，请核对原始号码。")
    full = obj.get_fullcode()
    pattern = obj.build()[0]
    # Integer-pixel bars prevent interpolation artifacts. Leave twelve modules on each side.
    width = (24 + len(pattern)) * scale
    height = (86 if p["label"] else 72) * scale
    img = Image.new("L", (width, height), "white")
    draw = ImageDraw.Draw(img)
    for i, bit in enumerate(pattern):
        if bit == "1":
            guard = kind != "code128" and (i < 3 or i >= len(pattern)-3 or abs(i - len(pattern)//2) <= 2)
            x = (i+12) * scale
            draw.rectangle((x, 6*scale, x+scale-1, (69 if guard else 66)*scale-1), fill=0)
    if p["label"]:
        font = ImageFont.truetype(obj.writer.font_path, 9*scale)
        groups = {"ean8": " ".join([full[:4], full[4:]]),
                  "ean13": " ".join([full[:1], full[1:7], full[7:]])}
        draw.text((width//2, 76*scale), groups.get(kind, full), fill=0, font=font, anchor="mm")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return {**_checked(ctx, buf.getvalue(), kind, full.encode("ascii")), "format": kind, "text": full}


def _decode(p, ctx):
    from PIL import Image, ImageOps
    raw = _read(ctx.file(p["src"]), {".png", ".jpg", ".jpeg", ".webp", ".bmp"}, 24*_MIB)
    try:
        with Image.open(BytesIO(raw), formats=["PNG", "JPEG", "WEBP", "BMP"]) as pic:
            if pic.width*pic.height > 16_000_000 or max(pic.size) > 12000 or getattr(pic, "n_frames", 1) != 1:
                raise ValueError("请使用单帧图片，至多 1600 万像素，任一边至多 12000 像素。")
            upright = ImageOps.exif_transpose(pic)
            if "A" in upright.getbands() or "transparency" in upright.info:
                rgba = upright.convert("RGBA")
                im = Image.new("L", upright.size, 255)
                im.paste(rgba.convert("L"), mask=rgba.getchannel("A"))
            else:
                im = upright.convert("L")
    except (Image.DecompressionBombError, OSError, SyntaxError):
        raise ValueError("图片格式无效、损坏或过大。") from None
    codes = []
    for c in _scan(im):
        points = c.position
        raw_bytes = c.bytes
        try:
            value = raw_bytes.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            value, encoding = c.text, "ZXing"
        codes.append({"format": _kind(c), "text": value, "encoding": encoding,
                      "bytes_base64": base64.b64encode(raw_bytes).decode("ascii"),
                      "rotation": c.rotation,
                      "corners": [[a.x, a.y] for a in (points.top_left, points.top_right,
                                                      points.bottom_right, points.bottom_left)]})
    codes.sort(key=lambda code: (min(y for x, y in code["corners"]), min(x for x, y in code["corners"])))
    result = {"codes": codes, "count": len(codes), "width": im.width, "height": im.height}
    return {**result, "report": _report(ctx, "barcodes", result)}


# Local article conversion. All user markup is escaped or reduced to plain text.
_STYLE = """
*{box-sizing:border-box}
html{background:#f3f5f6;color:#1a2c37;font:17px/1.8 system-ui,"Microsoft YaHei",sans-serif}
body{margin:0}main{background:white;margin:3rem auto;width:min(52rem,96%);padding:clamp(1rem,6vw,4.5rem);
box-shadow:0 3px 28px #1833440d;border-radius:.65rem;overflow-wrap:anywhere}
h1,h2,h3,h4,h5,h6{line-height:1.35;break-after:avoid}h1{font-size:2.15rem;margin:0 0 1em}
h2{font-size:1.55rem;margin-top:2em;border-bottom:1px solid #d6e0e5;padding-bottom:.35em}
h3{font-size:1.25rem;margin:1.8em 0 .5em}
p,ul,ol,pre,table{margin:1.1em 0}li>ul,li>ol{margin:.2em 0}
nav,blockquote{background:#f4f8f8;border-inline-start:3px solid #18716d;padding:.6rem 1.25rem;margin:1.5em 0}
nav ol{margin:.4em 0;padding-left:1.4em}nav a{color:#135e5e;text-underline-offset:.22em}
nav a:focus,nav a:hover{text-decoration-thickness:.15em}.alt{color:#445f6b;font-style:italic}
hr{border:0;border-top:1px solid #d6e0e5;margin:2.5em 0}
code{font: .91em/1.6 Consolas,monospace;background:#eff4f6;padding:.1em .3em;border-radius:.22em}
pre{background:#172d3c;color:#f6fafb;padding:1em 1.25em;border-radius:.4em;white-space:pre-wrap;tab-size:4}
pre code{background:transparent;padding:0}table{width:100%;border-collapse:collapse;font-size:.94em}
th,td{padding:.45em .8em;border:1px solid #d8e1e5}th{background:#eef5f5;text-align:left}
tr:nth-child(even){background:#f9fbfb}tr{break-inside:avoid}li::marker{color:#18716d}
@media print{html{background:#fff;font-size:11pt}main{padding:0;margin:0;width:100%;box-shadow:none}
nav{display:none}pre{background:white;color:#14232b;border:1px solid #cdd9de}}
"""


def _markdown(p, ctx):
    from markdown_it import MarkdownIt
    source = ctx.file(p["src"])
    raw = _text(source, {".md", ".markdown", ".txt"}, 256*1024)
    lines = raw.splitlines()
    if len(lines) > 10000 or any(len(line) > 8192 for line in lines):
        raise ValueError("Markdown 最多 10000 行，每行最多 8192 字符。")
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "maxNesting": 24})
    md.enable(["table", "strikethrough"])
    env = {"images": 0, "links": 0}

    # Sparse tables can expand a short input to millions of tokens across many tables.
    class BlockTokens(list):
        def append(self, token):
            if len(self) >= 50000:
                raise ValueError("Markdown 块级标记超过 50000 个，请拆分表格或文稿。")
            super().append(token)

    def bound_blocks(state):
        state.tokens = BlockTokens(state.tokens)

    md.core.ruler.before("block", "bound_blocks", bound_blocks)

    def image(tokens, idx, opts, env):
        env["images"] += 1
        alt = md.renderer.renderInlineAsText(tokens[idx].children, opts, env)
        return '<span class="alt">' + escape(alt) + "</span>"

    def link(tokens, idx, opts, env):
        env["links"] += 1
        return ""

    md.renderer.rules.update(image=image, link_open=link, link_close=lambda *_: "")
    tokens = md.parse(raw, env)
    title = p.get("title")
    headings, sections = 0, []
    first = 0
    for i, token in enumerate(tokens):
        if token.type == "fence":
            token.info = ""
        if token.type != "heading_open":
            continue
        headings += 1
        label = md.renderer.renderInlineAsText(tokens[i+1].children, md.options, env).strip()
        if token.tag == "h1" and not title:
            title = label[:160]
        if token.tag == "h2":
            if not sections:
                first = i
            key = f"sec-{len(sections)+1}"
            token.attrSet("id", key)
            sections.append(f'<li><a href="#{key}">{escape(label)}</a></li>')
    title = title or source.stem[:160]
    if p["toc"] and len(sections) > 1:
        nav = '<nav role="doc-toc"><strong>目录</strong><ol>' + "".join(sections) + "</ol></nav>"
        # Insert a known HTML token only at the first top-level section.
        from markdown_it.token import Token
        if tokens[first].level == 0:
            tokens.insert(first, Token("html_block", "", 0, content=nav))
    body = md.renderer.render(tokens, md.options, env)
    page = (
        '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">\n'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        'style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{escape(title)}</title><style>{_STYLE}</style></head>\n'
        f'<body><main>{body}</main></body></html>\n')
    if len(page.encode("utf-8")) > 4*_MIB:
        raise ValueError("展开后的阅读页超过 4 MiB，请分篇处理。")
    return {"html": _save(ctx, "article.html", page), "title": title, "headings": headings,
            "images_omitted": env["images"], "links_removed": env["links"]}


def _html_text(p, ctx):
    from bs4 import BeautifulSoup, NavigableString, Tag
    raw = _text(ctx.file(p["src"]), {".html", ".htm", ".xhtml"}, 512*1024)
    soup = BeautifulSoup(raw, "html.parser")
    title = " ".join(soup.title.get_text().split())[:160] if soup.title else ""
    skip = {"head", "title", "script", "style", "noscript", "template", "svg", "math", "iframe",
            "object", "embed", "canvas", "audio", "video", "textarea", "select", "button"}
    blocks = {"p", "main", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "article", "address",
              "blockquote", "dd", "dt", "dl", "ul", "ol", "li", "tr", "table", "figure", "figcaption",
              "header", "footer", "form", "aside", "br", "hr", "summary", "details", "nav"}
    out, buf, counters = [], [], []
    pre_depth = 0
    marker = ""

    def flush():
        nonlocal marker
        line = re.sub(" +", " ", "".join(buf)).strip(" \t").replace(" \t", "\t").replace("\t ", "\t")
        if line:
            out.append(marker + line)
            marker = ""
        buf.clear()

    # Walk explicitly rather than recursing on arbitrarily nested markup.
    stack = [(soup.body or soup, False)]
    while stack:
        node, closing = stack.pop()
        if type(node) is NavigableString:
            buf.append(str(node) if pre_depth else re.sub(r"\s+", " ", str(node)))
            continue
        if not isinstance(node, Tag):
            continue
        tag = node.name
        if closing:
            if tag == "pre":
                pre_depth -= 1
                if not pre_depth:
                    out.append("".join(buf).strip("\r\n"))
                    buf.clear()
            elif pre_depth:
                continue
            elif tag in blocks:
                flush()
                if tag in ("ol", "ul"):
                    counters.pop()
                if tag == "li":
                    marker = ""
            elif tag in ("th", "td"):
                buf.append("\t")
            continue
        if (tag in skip or node.has_attr("hidden") or node.get("aria-hidden", "").casefold() == "true"
                or node.get("role") == "doc-toc"
                or re.search(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
                             node.get("style", ""), flags=re.I)):
            continue
        if not pre_depth and (tag in blocks or tag == "pre"):
            flush()
        if tag == "pre":
            pre_depth += 1
        elif pre_depth:
            if tag == "br":
                buf.append("\n")
        elif tag in ("ol", "ul"):
            start = node.get("start", "1")
            number = int(start) if re.fullmatch(r"-?[0-9]{1,9}", start) else 1
            counters.append(number if tag == "ol" else None)
        elif tag == "li":
            if counters and counters[-1] is not None:
                marker = f"{counters[-1]}. "
                counters[-1] += 1
            else:
                marker = "• "
        if tag == "img":
            buf.append(re.sub(r"\s+", " ", node.get("alt", "")))
        stack.append((node, True))
        stack.extend((child, False) for child in reversed(node.contents))
    flush()
    text = "\n".join(out)
    return {"text": _save(ctx, "article.txt", text), "characters": len(text), "title": title}


# JSON-compatible YAML only. Avoid implicit timestamps, octal numbers, and yes/no coercions.
def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if not isinstance(k, str) or len(k) > 1024:
            raise ValueError("对象键必须是最多 1024 字符的字符串。")
        if k in out:
            raise ValueError("发现重复键，已停止以免覆盖原值。")
        k.encode("utf-8")
        out[k] = v
    return out


def _yaml(text):
    import yaml

    class Loader(yaml.SafeLoader):
        yaml_implicit_resolvers = {}
        count = depth = 0

        def compose_node(self, parent, index):
            event = self.peek_event()
            if getattr(event, "anchor", None) is not None or getattr(event, "tag", None) is not None:
                raise ValueError("YAML 不接受锚点、别名或显式标签。")
            self.count += 1
            self.depth += 1
            if self.count > 50000 or self.depth > 32:
                raise ValueError("YAML 最多 50000 个节点、32 层。")
            result = super().compose_node(parent, index)
            self.depth -= 1
            return result

        def construct_scalar(self, node):
            value = super().construct_scalar(node)
            if node.style is not None:
                return value
            lower = value.casefold()
            if lower in ("", "~", "null"):
                return None
            if lower in ("true", "false"):
                return lower == "true"
            if lower.lstrip("+-") in (".nan", ".inf"):
                raise ValueError("不接受非有限数值。")
            if re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", value):
                return json.loads(value)
            return value

        def construct_mapping(self, node, deep=False):
            if any(k.style is None and k.value == "<<" for k, _ in node.value if isinstance(k, yaml.ScalarNode)):
                raise ValueError("YAML 不接受合并键。")
            return _pairs((self.construct_object(k, deep=True), self.construct_object(v, deep=True))
                          for k, v in node.value)

    try:
        loader = Loader(text)
        try:
            node = loader.get_single_node()
            if node is None:
                raise ValueError("YAML 文档为空。")
            return loader.construct_document(node)
        finally:
            loader.dispose()
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f"（第 {mark.line+1} 行，第 {mark.column+1} 列）" if mark else ""
        raise ValueError(f"请检查 YAML 格式并仅保留一个文档{where}。") from None


def _dump_yaml(value, sort):
    import yaml

    class Dumper(yaml.SafeDumper):
        pass

    # Quote strings explicitly so values such as "1e3", "0012" and "on" survive a second read.
    Dumper.add_representer(str, lambda writer, s: writer.represent_scalar("tag:yaml.org,2002:str", s, style='"'))
    return yaml.dump(value, Dumper=Dumper, sort_keys=sort, allow_unicode=True, default_flow_style=False,
                     line_break="\n", width=100)


def _document(path, schema=False):
    raw = _text(path, {".json"} if schema else {".json", ".yaml", ".yml"}, 64*1024 if schema else _MIB)
    try:
        value = json.loads(raw, object_pairs_hook=_pairs) if path.suffix.casefold() == ".json" else _yaml(raw)
        nodes = 0
        todo = [(value, 1)]
        while todo:
            item, level = todo.pop()
            nodes += 1
            if nodes > (1536 if schema else 50000) or level > (16 if schema else 32):
                raise ValueError("规则超过 1536 个节点或 16 层。" if schema else "数据超过 50000 个节点或 32 层。")
            if isinstance(item, dict):
                todo.extend((k, level+1) for k in item)
                todo.extend((v, level+1) for v in item.values())
            elif isinstance(item, list):
                todo.extend((v, level+1) for v in item)
            elif isinstance(item, float) and not math.isfinite(item):
                raise ValueError("数值须为有限值。")
            elif isinstance(item, str):
                item.encode("utf-8")
        return value, nodes
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式错误（第 {exc.lineno} 行，第 {exc.colno} 列）。") from None
    except (UnicodeError, RecursionError, OverflowError):
        raise ValueError("数据嵌套过深、数值过大或含无效 Unicode 字符。") from None


def _convert(p, ctx):
    source = ctx.file(p["src"])
    value, nodes = _document(source)
    target = p["to"]
    if target == "auto":
        target = "yaml" if source.suffix.casefold() == ".json" else "json"
    body = (_json if target == "json" else _dump_yaml)(value, p["sort_keys"])
    if len(body.encode("utf-8")) > 4*_MIB:
        raise ValueError("展开后的数据超过 4 MiB，请分批处理。")
    return {"data": _save(ctx, "converted." + target, body), "format": target, "nodes": nodes}


def _check_rules(schema):
    # The subset excludes references, recursive/branching evaluation and untrusted regular expressions.
    allowed = {"title", "description", "type", "properties", "additionalProperties", "required", "items",
               "prefixItems", "minItems", "maxItems", "minLength", "maxLength", "minProperties", "maxProperties",
               "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "enum", "const"}
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict) or set(schema) - allowed:
        raise ValueError("规则包含不支持的关键词或格式。请使用本地 JSON Schema 子集，移除引用、正则和外部模式。")
    props = schema.get("properties", {})
    prefix = schema.get("prefixItems", [])
    if not isinstance(props, dict) or not isinstance(prefix, list) or len(props) > 128 or len(prefix) > 128:
        raise ValueError("请检查 properties 和 prefixItems，分别最多 128 项。")
    for child in [*props.values(), *prefix, schema.get("items", True), schema.get("additionalProperties", True)]:
        _check_rules(child)
    enum = schema.get("enum", [])
    if not isinstance(enum, list) or len(enum) > 64 or any(isinstance(v, (list, dict))
                                                           for v in [*enum, schema.get("const")]):
        raise ValueError("enum 最多 64 项，enum 和 const 只支持标量。")


def _pointer(parts):
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def _validate(p, ctx):
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError
    from referencing import Registry
    rules, _ = _document(ctx.file(p["schema"]), schema=True)
    _check_rules(rules)
    try:
        Draft202012Validator.check_schema(rules)
    except SchemaError:
        raise ValueError("JSON Schema 规则不符合 Draft 2020-12，请检查字段类型与范围。") from None
    checker = Draft202012Validator(rules, registry=Registry())
    value, _ = _document(ctx.file(p["src"]))
    errors, truncated = [], False
    for err in checker.iter_errors(value):
        if len(errors) >= p["max_errors"]:
            truncated = True
            break
        issue = {"path": _pointer(err.absolute_path), "rule": _pointer(err.absolute_schema_path),
                 "keyword": err.validator or "false"}
        if err.validator == "required":
            # Do not expose the validator's raw message, which can include arbitrary data values.
            for field in err.validator_value:
                if field not in err.instance and err.message.startswith(repr(field) + " "):
                    issue["missing"] = field
                    break
        errors.append(issue)
    result = {"valid": not errors, "errors": errors, "truncated": truncated}
    return {**result, "report": _report(ctx, "validation", result)}


def _normal(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _match(p, ctx):
    from rapidfuzz import fuzz, process
    if ("src" in p) == ("choices" in p):
        raise ValueError("请提供 choices 数组或 src 文本名单，二选一。")
    candidates = p.get("choices")
    if candidates is None:
        candidates = _text(ctx.file(p["src"]), {".txt", ".list"}, _MIB).splitlines()
    if len(candidates) > 5000 or any(len(v) > 256 for v in candidates):
        raise ValueError("候选名单最多 5000 行，每行最多 256 字符。")
    options = {n: _normal(s) for n, s in enumerate(candidates, 1) if s.strip()}
    if not options or any(not _normal(q) for q in p["queries"]):
        raise ValueError("请提供非空查询与候选名单。")
    if len(options)*len(p["queries"]) > 100000:
        raise ValueError("相似度计算最多 100000 对，请分批处理。")
    scorer = fuzz.ratio if p["method"] == "ratio" else fuzz.token_sort_ratio
    rows = []
    for q in p["queries"]:
        matches = process.extract(_normal(q), options, scorer=scorer, limit=p["limit"]+1,
                                  score_cutoff=p["threshold"])
        hits = [{"text": candidates[line-1], "line": line, "score": round(score, 3)}
                for _, score, line in matches[:p["limit"]]]
        tied = len(matches) > 1 and math.isclose(matches[0][1], matches[1][1])
        rows.append({"query": q, "hits": hits, "tied": tied})
    result = {"results": rows, "matched": sum(bool(row["hits"]) for row in rows)}
    return {**result, "report": _report(ctx, "matches", result)}


# Static design checks. Neither the stylesheet nor the font is installed or executed.
def _swatches(ctx, colors):
    from PIL import Image, ImageDraw, ImageFont
    cols = min(4, len(colors))
    rows = (len(colors)+cols-1)//cols
    sheet = Image.new("RGB", (cols*240+24, rows*156+24), "#f3f5f6")
    draw = ImageDraw.Draw(sheet)
    label, small = ImageFont.load_default(size=20), ImageFont.load_default(size=15)
    for index, item in enumerate(colors):
        x, y = index % cols * 240+20, index // cols * 156+20
        draw.rounded_rectangle((x, y, x+223, y+139), radius=9, fill="#ffffff")
        rgb = bytes.fromhex(item["hex"][1:])
        alpha = rgb[3]/255 if len(rgb) == 4 else 1
        for dx in range(0, 200, 10):
            for dy in range(0, 80, 10):
                base = 225 if (dx+dy) % 20 else 255
                color = tuple(round(ch*alpha + base*(1-alpha)) for ch in rgb[:3])
                draw.rectangle((x+12+dx, y+12+dy, x+21+dx, y+21+dy), fill=color)
        draw.rectangle((x+11, y+11, x+212, y+92), outline="#e1e8e9")
        draw.text((x+12, y+115), item["hex"], fill="#142838", font=label, anchor="lm")
        draw.text((x+210, y+115), f'x{item["count"]}', fill="#45565e", font=small, anchor="rm")
    file = ctx.out("palette.png")
    sheet.save(file, format="PNG")
    return str(file)


def _palette(p, ctx):
    import tinycss2
    from tinycss2.color4 import Color, parse_color
    css = _text(ctx.file(p["src"]), {".css"}, 256*1024)
    props = {"color", "background", "fill", "stroke", "box-shadow", "text-shadow", "filter",
             "outline", "text-decoration", "text-emphasis", "column-rule", "scrollbar-color"}
    found, errors = {}, 0

    def visit_values(tokens, depth):
        nonlocal errors
        if depth > 32:
            raise ValueError("CSS 函数嵌套过深。")
        for t in tokens:
            if t.type == "error":
                errors += 1
                continue
            if t.type == "function" and t.lower_name in (
                    "var", "linear-gradient", "radial-gradient", "conic-gradient", "drop-shadow",
                    "repeating-linear-gradient", "repeating-radial-gradient", "repeating-conic-gradient",
                    "color-mix", "light-dark"):
                visit_values(t.arguments, depth + 1)
                continue
            if t.type not in ("ident", "hash", "function"):
                continue
            try:
                color = parse_color(t)
                if not isinstance(color, Color) or color.space not in ("srgb", "hsl", "hwb"):
                    continue
                rgba = color.to("srgb")
                values = [*rgba.coordinates, rgba.alpha]
                if not all(v is not None and math.isfinite(v) for v in values):
                    continue
                channels = [int(min(1, max(0, x))*255 + 0.5) for x in values]
            except (ArithmeticError, TypeError, ValueError):
                errors += 1
                continue
            if channels[-1] == 255:
                channels.pop()
            key = "#" + bytes(channels).hex().upper()
            entry = found.setdefault(key, {"hex": key, "count": 0, "first_line": t.source_line})
            entry["count"] += 1

    def visit_rules(rules, depth):
        nonlocal errors
        if depth > 32:
            raise ValueError("CSS 规则嵌套过深。")
        for item in rules:
            if item.type == "error":
                errors += 1
            elif item.type == "declaration":
                name = item.lower_name
                if name in props or name.endswith("-color") or name.startswith(("--", "border")):
                    visit_values(item.value, 0)
            elif item.type in ("qualified-rule", "at-rule") and item.content:
                nested = tinycss2.parse_blocks_contents(item.content, skip_comments=True, skip_whitespace=True)
                visit_rules(nested, depth+1)

    try:
        visit_rules(tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True), 0)
    except (RecursionError, ArithmeticError):
        raise ValueError("CSS 格式无效或嵌套过深。") from None
    if not found:
        raise ValueError("未找到可静态识别的 CSS 颜色。")
    ordered = sorted(found.values(), key=lambda c: -c["count"])
    shown = ordered[:p["limit"]]
    report = {"colors": ordered, "total": len(ordered), "parse_errors": errors}
    return {**report, "colors": shown, "image": _swatches(ctx, shown), "report": _report(ctx, "palette", report)}


def _font_map(raw):
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    if raw[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true") or int.from_bytes(raw[4:6], "big") > 256:
        raise ValueError
    with TTFont(BytesIO(raw), lazy=True) as font:
        cmap = font.getTableData("cmap")
        _, count = struct.unpack_from(">HH", cmap)
        if count > 64 or len(cmap) > 2*_MIB:
            raise ValueError
        choices = {}
        for i in range(count):
            platform, encoding, offset = struct.unpack_from(">HHI", cmap, 4 + i*8)
            fmt, size = struct.unpack_from(">HH", cmap, offset)
            if fmt in (12, 13):
                size = struct.unpack_from(">I", cmap, offset+4)[0]
            if fmt in (0, 4, 6, 12, 13):
                choices.setdefault((platform, encoding), (fmt, offset, size))
        # Match fontTools' Unicode preference. Decode only one subtable and bound its expanded ranges.
        order = ((3, 10), (0, 6), (0, 4), (3, 1), (0, 3), (0, 2), (0, 1), (0, 0))
        fmt, offset, size = next(choices[key] for key in order if key in choices)
        data = cmap[offset:offset+size]
        if fmt in (4, 12, 13):
            if fmt == 4:
                n = struct.unpack_from(">H", data, 6)[0] // 2
                ends = struct.unpack_from(f">{n}H", data, 14)
                starts = struct.unpack_from(f">{n}H", data, 16 + n*2)
                pairs = zip(starts, ends)
            else:
                pairs = ((a, b) for a, b, _ in struct.iter_unpack(">III", data[16:]))
            last, total = -1, 0
            for a, b in pairs:
                total += b-a+1
                if not last < a <= b <= 0x10FFFF or total > 200000:
                    raise ValueError
                last = b
        # Glyph ids suffice for coverage. Do not decompile outlines, names or layout programs.
        glyph_count = struct.unpack_from(">H", font.getTableData("maxp"), 4)[0]
        font.setGlyphOrder([str(n) for n in range(glyph_count)])
        subtable = CmapSubtable.newSubtable(fmt)
        subtable.decompile(data, font)
        return {cp for cp, name in subtable.cmap.items() if name.isdigit() and 0 < int(name) < glyph_count}


def _coverage(p, ctx):
    from fontTools.ttLib import TTLibError
    raw = _read(ctx.file(p["src"]), {".ttf", ".otf"}, 32*_MIB)
    try:
        glyphs = _font_map(raw)
    except (TTLibError, ValueError, KeyError, IndexError, StopIteration, struct.error,
            AssertionError, OSError, OverflowError, TypeError):
        raise ValueError("字体无效或缺少可读取的常用 Unicode cmap 子表。") from None
    counts = Counter(c for c in p["text"] if not c.isspace() and unicodedata.category(c) not in ("Cc", "Cf")
                     and not (0xFE00 <= ord(c) <= 0xFE0F or 0xE0100 <= ord(c) <= 0xE01EF))
    missing = [{"character": c, "codepoint": f"U+{ord(c):04X}", "count": n}
               for c, n in counts.items() if ord(c) not in glyphs]
    result = {"checked": len(counts), "covered": len(counts)-len(missing), "missing": missing}
    return {**result, "report": _report(ctx, "coverage", result)}


_HANDLERS = {
    "barcode.create": _barcode, "barcode.decode": _decode,
    "html.text": _html_text, "markdown.html": _markdown,
    "data.convert": _convert, "data.validate": _validate,
    "text.match": _match, "css.palette": _palette, "font.coverage": _coverage,
}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS:
        raise ValueError("未知文本或数据操作。")
    defaults = {k: v["default"] for k, v in SPECS[op]["inputs"].items() if "default" in v}
    args = {**defaults, **p}
    if op in ("qr.segno", "qr.qrcode"):
        return _qr(op, args, ctx)
    return _HANDLERS[op](args, ctx)

