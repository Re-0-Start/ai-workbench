"""Bounded, offline still-image operations. Third-party modules load on demand."""

from __future__ import annotations

import io
import math
import re
import subprocess

__all__ = ["SPECS", "run"]

_MAX_PIXELS = 24_000_000
_MAX_EDGE = 16_384
_MAX_TOTAL = 72_000_000
_MAX_BYTES = 64 * 1024 * 1024
_TILE = 196_608


def _n(low, high, default=None, *, integer=False, description=""):
    schema = {"type": "integer" if integer else "number", "minimum": low, "maximum": high}
    if default is not None:
        schema["default"] = default
    if description:
        schema["description"] = description
    return schema


def _choice(*values):
    return {"type": "string", "enum": list(values), "default": values[0]}


def _array(item, maximum, minimum=1):
    return {"type": "array", "items": item, "minItems": minimum, "maxItems": maximum}


def _obj(properties, required):
    return {"type": "object", "properties": properties, "required": required,
            "additionalProperties": False}


def _spec(summary, tags, inputs, required, outputs, example,
          engine="Pillow + NumPy", requires=("py:PIL", "py:numpy")):
    return {"summary": summary, "tags": tags, "engine": engine, "inputs": inputs,
            "required": required, "outputs": outputs, "example": example, "requires": list(requires)}


_FILE = {"type": "string", "format": "file", "description": "静态 PNG、JPEG 或 WebP"}
_MASK = {**_FILE, "description": "与原图等大，白色生效、黑色保护，乘以蒙版自身透明度"}
_SIZE = _n(1, _MAX_EDGE, integer=True)
_POS = _n(0, _MAX_EDGE - 1, integer=True)
_OFFSET = _n(-_MAX_EDGE, _MAX_EDGE, 0, integer=True)
_RGB = {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"}
_BG = {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$",
       "default": "#00000000"}
_OPACITY = _n(0, 1, 1)
_RESIZE = {
    "src": _FILE, "width": _SIZE, "height": _SIZE,
    "mode": {**_choice("fit", "fill", "pad"),
             "description": "fit 等比放入，fill 裁满，pad 留边到指定大小"},
    "crop": _obj({"x": _POS, "y": _POS, "width": _SIZE, "height": _SIZE},
                 ["x", "y", "width", "height"]),
    "anchor_x": _n(0, 1, 0.5, description="水平对齐，0 靠左，1 靠右"),
    "anchor_y": _n(0, 1, 0.5, description="垂直对齐，0 靠上，1 靠下"),
    "background": {**_BG, "description": "pad 模式的 #RRGGBB 或 #RRGGBBAA 底色"},
}
_RESIZE_EXAMPLE = {"src": "input.png", "width": 320, "height": 240, "mode": "pad"}
_RESIZE_OUTPUTS = ["image", "width", "height", "source_box", "content_box"]
_LAYER = _obj({
    "src": _FILE, "x": _OFFSET, "y": _OFFSET, "width": _SIZE, "mask": _MASK,
    "opacity": _OPACITY, "blend": _choice("normal", "multiply", "screen", "overlay"),
}, ["src"])
_STROKE = _obj({
    "from_x": _POS, "from_y": _POS, "to_x": _POS, "to_y": _POS,
    "radius": _n(1, 256, integer=True),
}, ["from_x", "from_y", "to_x", "to_y", "radius"])


SPECS = {
    "visual.resize": _spec(
        "线性光缩放、精确裁切与留边 / linear-light Lanczos resize and crop",
        ["图片", "尺寸", "缩略图", "透明", "thumbnail", "Pillow"],
        _RESIZE, ["src", "width", "height"], _RESIZE_OUTPUTS, _RESIZE_EXAMPLE),
    "visual.resize_magick": _spec(
        "ImageMagick 线性光缩放与裁切 / ImageMagick Lanczos resize and crop",
        ["图片", "缩放", "替代引擎", "对照", "thumbnail", "magick"],
        _RESIZE, ["src", "width", "height"], _RESIZE_OUTPUTS, _RESIZE_EXAMPLE,
        engine="ImageMagick 7 + Pillow", requires=("py:PIL", "tool:magick")),
    "visual.extend": _spec(
        "原像素扩边，支持镜像与边缘复制 / extend canvas with reflected or solid margins",
        ["图片", "扩画布", "补边", "镜像", "pad", "border"],
        {"src": _FILE, "fill": _choice("solid", "mirror", "edge"), "background": _BG,
         **{side: _n(0, 8192, 0, integer=True) for side in ("left", "right", "top", "bottom")}},
        ["src"], ["image", "width", "height", "content_box"],
        {"src": "input.png", "left": 12, "right": 12, "fill": "mirror"}),
    "visual.palette": _spec(
        "按不透明度提取主色、占比与色卡 / opacity-weighted Oklab color palette",
        ["图片", "配色", "主色板", "取色", "swatches", "hex"],
        {"src": _FILE, "count": _n(1, 32, 6, integer=True)},
        ["src"], ["colors", "swatches"], {"src": "input.png", "count": 5}),
    "visual.quantize": _spec(
        "自动或指定色板限色，保留透明度 / color quantization with optional custom palette",
        ["图片", "减色", "色彩量化", "索引色", "PNG8", "posterize"],
        {"src": _FILE, "count": _n(2, 32, 12, integer=True),
         "palette": {**_array(_RGB, 32, 2), "description": "提供十六进制色板时忽略 count"}},
        ["src"], ["image", "palette", "indexed"],
        {"src": "input.png", "palette": ["#172D3A", "#ED7D55", "#F9E9CE"]}),
    "visual.tone": _spec(
        "蒙版局部调光、明暗与饱和度控制 / masked exposure, shadows, highlights and chroma",
        ["图片", "调色", "曝光", "阴影", "高光", "修图", "contrast"],
        {"src": _FILE, "mask": _MASK, "exposure": _n(-4, 4, 0, description="曝光补偿 EV"),
         "contrast": _n(0, 3, 1), "shadows": _n(-1, 1, 0), "highlights": _n(-1, 1, 0),
         "saturation": _n(0, 3, 1)},
        ["src"], ["image", "width", "height"],
        {"src": "input.png", "exposure": 0.25, "shadows": 0.2, "saturation": 0.9}),
    "visual.color_transfer": _spec(
        "借用参考图色调，可独立控制亮度 / statistical Oklab color transfer",
        ["图片", "调色", "色彩迁移", "色调匹配", "reference", "match"],
        {"src": _FILE, "reference": _FILE, "mask": _MASK, "strength": _n(0, 1, 0.8),
         "lightness": _n(0, 1, 0.25, description="亮度匹配比例，0 保留原亮度")},
        ["src", "reference"], ["image", "source_mean", "reference_mean"],
        {"src": "input.png", "reference": "reference.png", "strength": 0.7}),
    "visual.retouch": _spec(
        "局部克隆或环形取样修补 / feathered clone stamp and local spot healing",
        ["图片", "仿制图章", "修图", "修复", "瑕疵", "patch"],
        {"src": _FILE, "strokes": _array(_STROKE, 64), "mode": _choice("heal", "clone"),
         "feather": _n(0, 1, 0.35), "opacity": _OPACITY},
        ["src", "strokes"], ["image", "strokes"],
        {"src": "input.png", "mode": "heal", "strokes": [
            {"from_x": 14, "from_y": 10, "to_x": 62, "to_y": 15, "radius": 6}]}),
    "visual.key": _spec(
        "指定背景色软抠图与边缘去色，输出灰度蒙版 / chroma key, soft matte and despill",
        ["图片", "透明", "绿幕", "抠图", "去背景", "cutout", "matte"],
        {"src": _FILE, "color": _RGB,
         "tolerance": _n(0, 442, 24, description="sRGB 8 位三通道欧氏距离，阈值内透明"),
         "softness": _n(0, 442, 48, description="阈值外软过渡宽度"),
         "despill": _n(0, 1, 0.65, description="半透明边缘去底色强度")},
        ["src", "color"], ["image", "matte", "coverage"],
        {"src": "input.png", "color": "#0000FF", "softness": 32}),
    "visual.composite": _spec(
        "支持遮罩、缩放、负偏移和混合模式的透明合成 / masked layer compositing",
        ["图片", "叠图", "图层", "混合", "正片叠底", "贴图", "alpha", "blend"],
        {"src": _FILE, "layers": _array(_LAYER, 24)}, ["src", "layers"],
        ["image", "placements"], {"src": "input.png", "layers": [
            {"src": "layer.png", "x": 10, "y": 8, "width": 16, "opacity": 0.85}]}),
    "visual.contact_sheet": _spec(
        "多图等比排版与编号索引 / numbered image contact sheet",
        ["图片", "样片", "拼图", "缩略图", "网格", "审阅", "montage"],
        {"sources": _array(_FILE, 48), "columns": _n(1, 8, 3, integer=True),
         "cell_width": _n(32, 2048, 320, integer=True),
         "cell_height": _n(32, 2048, 240, integer=True), "gap": _n(0, 96, 12, integer=True),
         "background": {**_BG, "default": "#F3F4F5"}, "labels": {"type": "boolean", "default": True}},
        ["sources"], ["image", "width", "height", "placements"],
        {"sources": ["input.png", "reference.png", "layer.png"], "columns": 3}),
    "visual.compare": _spec(
        "透明图像可见误差、峰值位置及放大对照 / black and white matte PSNR, MAE and visual review",
        ["图片", "画质", "差异图", "人工对照", "误差", "RMSE", "PSNR", "diff"],
        {"src": _FILE, "reference": _FILE, "gain": _n(1, 255, 4, integer=True,
         description="差异图亮度倍数，不影响数值")}, ["src", "reference"],
        ["metrics", "difference", "preview"], {"src": "input.png", "reference": "reference.png"}),
}


def _check_size(width, height):
    if (min(width, height) < 1 or max(width, height) > _MAX_EDGE
            or width * height > _MAX_PIXELS):
        raise ValueError("Image must be 1–16384 pixels per side and at most 24 megapixels.")


def _preflight(stream):
    """Check depth and WebP canvas dimensions before the decoder allocates pixels."""
    if stream.seek(0, 2) > _MAX_BYTES:
        raise ValueError("Image exceeds the 64 MiB file limit.")
    stream.seek(0)
    header = stream.read(30)
    stream.seek(0)
    if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) > 24:
        if header[24] > 8:
            raise ValueError("Convert high-depth PNG input to 8-bit sRGB first.")
        _check_size(int.from_bytes(header[16:20]), int.from_bytes(header[20:24]))
    elif header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        chunk = header[12:16]
        if chunk == b"VP8L" and len(header) >= 25:
            bits = int.from_bytes(header[21:25], "little")
            _check_size((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
        elif chunk == b"VP8X" and len(header) == 30:
            _check_size(int.from_bytes(header[24:27], "little") + 1,
                        int.from_bytes(header[27:30], "little") + 1)
        elif chunk == b"VP8 " and len(header) == 30:
            _check_size(int.from_bytes(header[26:28], "little") & 0x3FFF,
                        int.from_bytes(header[28:30], "little") & 0x3FFF)
        else:
            raise ValueError("Unsupported WebP header.")
    return stream


def _read(ctx, name, budget=None):
    """Authorize the path first. Decode only supported static raster formats."""
    from PIL import Image, ImageCms, ImageOps

    path = ctx.file(name)
    try:
        with path.open("rb") as file, Image.open(_preflight(file), formats=("PNG", "JPEG", "WEBP")) as im:
            _check_size(*im.size)
            if getattr(im, "n_frames", 1) != 1:
                raise ValueError("Use a single still image.")
            if budget is not None:
                budget[0] -= im.width * im.height
                if budget[0] < 0:
                    raise ValueError("Combined image inputs exceed 72 megapixels.")
            if im.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "CMYK"}:
                raise ValueError("Convert input to 8-bit sRGB before processing.")
            ImageOps.exif_transpose(im, in_place=True)
            rgba = im.convert("RGBA")
            profile = im.info.get("icc_profile")
            if profile:
                if len(profile) > 1024 * 1024:
                    raise ValueError("ICC profile exceeds 1 MiB.")
                src = ImageCms.ImageCmsProfile(io.BytesIO(profile))
                mode = {"CMYK": "CMYK", "LA": "L", "L": "L"}.get(im.mode, "RGB")
                colors = im if im.mode == mode else im.convert(mode)
                rgb = ImageCms.profileToProfile(colors, src, ImageCms.createProfile("sRGB"),
                                                outputMode="RGB")
                rgb.putalpha(rgba.getchannel("A"))
                rgba = rgb
            rgba.info.clear()
            return rgba
    except (Image.DecompressionBombError, ImageCms.PyCMSError, OSError, SyntaxError) as exc:
        raise ValueError("Cannot decode a supported still image or its color profile.") from exc


def _save(ctx, image, name):
    path = ctx.out(name)
    image.info.clear()
    image.save(path, "PNG")
    return str(path)


def _result(ctx, image, name, **fields):
    return {"image": _save(ctx, image, name), "width": image.width, "height": image.height,
            **fields}


def _color(value, alpha=False):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?" if alpha else r"#[0-9a-fA-F]{6}", value):
        raise ValueError("Expected a hexadecimal color.")
    channels = tuple(bytes.fromhex(value[1:]))
    return channels + (255,) if alpha and len(channels) == 3 else channels


def _tiles(size):
    width, height = size
    rows = max(1, _TILE // width)
    for y in range(0, height, rows):
        yield 0, y, width, min(height, y + rows)


def _u8(value):
    import numpy as np
    return np.rint(np.clip(value, 0, 255)).astype(np.uint8)


def _linear(rgb):
    import numpy as np
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def _srgb(rgb):
    import numpy as np
    rgb = np.clip(rgb, 0, 1)
    return np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - 0.055)


def _linear_resize(image, size):
    """Resample each floating channel separately, premultiplying alpha in linear light."""
    import numpy as np
    from PIL import Image

    if image.size == size:
        return image
    lookup = _linear(np.arange(256, dtype=np.float32) / 255)

    def resize_plane(values):
        plane = Image.fromarray(values).resize(size, Image.Resampling.LANCZOS)
        return np.asarray(plane)

    alpha = image.getchannel("A")
    weights = scaled = None
    if alpha.getextrema()[0] < 255:
        weights = np.asarray(alpha, dtype=np.float32) / 255
        scaled = resize_plane(weights)
        alpha = Image.fromarray(_u8(scaled * 255))
    else:
        alpha = Image.new("L", size, 255)
    channels = []
    for band in "RGB":
        source = lookup[np.asarray(image.getchannel(band))]
        if weights is not None:
            source *= weights
        values = resize_plane(source)
        del source
        out = np.empty((size[1], size[0]), np.uint8)
        for _, y, _, end in _tiles(size):
            tile = values[y:end]
            if scaled is not None:
                a = scaled[y:end]
                tile = np.divide(tile, a, out=np.zeros_like(tile), where=a > 0.5 / 255)
            out[y:end] = _u8(_srgb(tile) * 255)
        channels.append(Image.fromarray(out))
        del values
    return Image.merge("RGBA", (*channels, alpha))


def _magick_resize(ctx, image, size):
    """Only raw RGBA pixels cross the process boundary, never a file name or metadata."""
    from PIL import Image

    cmd = [
        str(ctx.tool("magick")), "-limit", "thread", "2", "-limit", "time", "45",
        "-limit", "memory", "512MiB", "-limit", "map", "128MiB", "-limit", "disk", "512MiB",
        "-size", f"{image.width}x{image.height}", "-depth", "8", "RGBA:-",
        "-set", "colorspace", "sRGB", "-colorspace", "RGB", "-filter", "Lanczos",
        "-resize", f"{size[0]}x{size[1]}!", "-colorspace", "sRGB", "-depth", "8", "RGBA:-",
    ]
    try:
        proc = subprocess.run(cmd, input=image.tobytes(), cwd=ctx.output, capture_output=True,
                              timeout=50, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ImageMagick exceeded the resize time limit.") from exc
    if proc.returncode or len(proc.stdout) != size[0] * size[1] * 4:
        raise RuntimeError("ImageMagick resize failed. Check resource limits and ImageMagick 7.")
    return Image.frombytes("RGBA", size, proc.stdout)


def _fit(source, target):
    w, h = source
    scale = min(target[0] / w, target[1] / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _resize(p, ctx, magick=False):
    from PIL import Image

    w, h = p["width"], p["height"]
    _check_size(w, h)
    image = _read(ctx, p["src"])
    x = y = 0
    sw, sh = image.size
    if "crop" in p:
        c = p["crop"]
        x, y, sw, sh = c["x"], c["y"], c["width"], c["height"]
        if min(x, y) < 0 or min(sw, sh) < 1 or x + sw > image.width or y + sh > image.height:
            raise ValueError("Crop rectangle must fit the oriented source image.")
    ax, ay = p["anchor_x"], p["anchor_y"]
    if p["mode"] == "fill":
        cw, ch = _fit((w, h), (sw, sh))
        x += round((sw - cw) * ax)
        y += round((sh - ch) * ay)
        sw, sh = cw, ch
        size = (w, h)
    else:
        size = _fit((sw, sh), (w, h))
    box = [x, y, x + sw, y + sh]
    if (sw, sh) != image.size:
        image = image.crop(box)
    image = _magick_resize(ctx, image, size) if magick else _linear_resize(image, size)
    dx = dy = 0
    if p["mode"] == "pad":
        dx, dy = round((w - size[0]) * ax), round((h - size[1]) * ay)
        canvas = Image.new("RGBA", (w, h), _color(p["background"], alpha=True))
        canvas.alpha_composite(image, (dx, dy))
        image = canvas
    return _result(ctx, image, "resize-magick.png" if magick else "resize.png",
                   source_box=box, content_box=[dx, dy, dx + size[0], dy + size[1]])


def _extend(p, ctx):
    import numpy as np
    from PIL import Image

    src = _read(ctx, p["src"])
    left, top, right, bottom = (p[k] for k in ("left", "top", "right", "bottom"))
    if min(left, top, right, bottom) < 0 or not any((left, top, right, bottom)):
        raise ValueError("Choose at least one positive margin.")
    size = src.width + left + right, src.height + top + bottom
    _check_size(*size)
    canvas = Image.new("RGBA", size, _color(p["background"], alpha=True))
    if p["fill"] == "solid":
        canvas.paste(src, (left, top))
    else:
        mode = {"mirror": "reflect", "edge": "edge"}[p["fill"]]
        xs = np.pad(np.arange(src.width), (left, right), mode=mode)
        ys = np.pad(np.arange(src.height), (top, bottom), mode=mode)
        pixels = np.asarray(src)
        for box in _tiles(size):
            rows = ys[box[1]:box[3], None]
            canvas.paste(Image.fromarray(pixels[rows, xs]), box)
    return _result(ctx, canvas, "extended.png",
                   content_box=[left, top, left + src.width, top + src.height])


# Linear sRGB ↔ Oklab matrices from Björn Ottosson (see docs/visual.md).
def _mat(data, matrix):
    import numpy as np
    return np.einsum("...j,ij->...i", data, np.asarray(matrix, dtype=np.float32))


def _lab(rgb):
    import numpy as np
    lms = _mat(_linear(rgb), (
        (0.4122214708, 0.5363325363, 0.0514459929),
        (0.2119034982, 0.6806995451, 0.1073969566),
        (0.0883024619, 0.2817188376, 0.6299787005),
    ))
    return _mat(np.cbrt(lms), (
        (0.2104542553, 0.7936177850, -0.0040720468),
        (1.9779984951, -2.4285922050, 0.4505937099),
        (0.0259040371, 0.7827717662, -0.8086757660),
    ))


def _rgb(lab):
    lms = _mat(lab, (
        (1.0, 0.3963377774, 0.2158037573),
        (1.0, -0.1055613458, -0.0638541728),
        (1.0, -0.0894841775, -1.2914855480),
    ))
    return _srgb(_mat(lms ** 3, (
        (4.0767416621, -3.3077115913, 0.2309699292),
        (-1.2684380046, 2.6097574011, -0.3413193965),
        (-0.0041960863, -0.7034186147, 1.7076147010),
    )))


def _bins(pixels):
    import numpy as np
    rgb = (pixels[..., :3] >> 3).astype(np.uint16)
    return (rgb[..., 0] << 10) | (rgb[..., 1] << 5) | rgb[..., 2]


def _histogram(image):
    """Use exact colors for small palettes, then bound clustering to 32³ bins."""
    import numpy as np
    entries = image.getcolors(4096)
    if entries is not None:
        weighted = {}
        for count, (r, g, b, a) in entries:
            if a:
                weighted[r, g, b] = weighted.get((r, g, b), 0) + count * a
        if not weighted:
            raise ValueError("A fully transparent image has no visible palette.")
        keys = sorted(weighted)
        colors = np.asarray(keys, dtype=np.float32) / 255
        return _lab(colors), np.asarray([weighted[k] for k in keys], dtype=np.float64)
    sums = np.zeros((4, 32768), dtype=np.float64)
    for box in _tiles(image.size):
        pixels = np.asarray(image.crop(box)).reshape(-1, 4)
        ids = _bins(pixels)
        w = pixels[:, 3].astype(np.float64)
        sums[3] += np.bincount(ids, w, minlength=32768)
        for channel in range(3):
            sums[channel] += np.bincount(ids, w * pixels[:, channel], minlength=32768)
    used = np.flatnonzero(sums[3])
    if not len(used):
        raise ValueError("A fully transparent image has no visible palette.")
    weights = sums[3, used]
    colors = (sums[:3, used].T / (weights[:, None] * 255)).astype(np.float32)
    return _lab(colors), weights


def _nearest(points, centers):
    import numpy as np
    best = np.full(len(points), np.inf, dtype=np.float32)
    labels = np.zeros(len(points), dtype=np.uint8)
    for i, center in enumerate(centers):
        delta = points - center
        dist = np.einsum("ij,ij->i", delta, delta)
        labels[dist < best] = i
        np.minimum(best, dist, out=best)
    return labels, best


def _learn(points, weights, count):
    """Deterministic weighted Lloyd iterations, seeded by largest remaining weighted error."""
    import numpy as np
    centers = [points[int(weights.argmax())]]
    error = np.full(len(points), np.inf, dtype=np.float32)
    for _ in range(1, min(count, len(points))):
        _, d = _nearest(points, [centers[-1]])
        np.minimum(error, d, out=error)
        index = int((error * weights).argmax())
        if error[index] <= 1e-12:
            break
        centers.append(points[index])
    centers = np.asarray(centers, dtype=np.float32)
    previous = None
    for _ in range(12):
        labels, _ = _nearest(points, centers)
        if previous is not None and np.array_equal(previous, labels):
            break
        previous = labels
        counts = np.bincount(labels, weights, minlength=len(centers))
        totals = np.stack([np.bincount(labels, weights * ch, minlength=len(centers))
                           for ch in points.T], axis=1)
        centers = (totals[counts > 0] / counts[counts > 0, None]).astype(np.float32)
    colors = _u8(_rgb(centers) * 255)
    # Sort by the final rounded palette's actual visible share.
    labels, _ = _nearest(points, _lab(colors.astype(np.float32) / 255))
    share = np.bincount(labels, weights, minlength=len(colors)) / weights.sum()
    order = np.argsort(-share, kind="stable")
    order = order[share[order] > 0]
    return colors[order], share[order]


def _hex(rgb):
    return "#" + bytes(rgb).hex().upper()


def _palette(p, ctx):
    from PIL import Image, ImageDraw, ImageFont
    points, weights = _histogram(_read(ctx, p["src"]))
    colors, shares = _learn(points, weights, p["count"])
    entries = [{"hex": _hex(rgb), "weight": round(float(share), 8)}
               for rgb, share in zip(colors, shares)]
    cols = min(6, len(entries))
    sheet = Image.new("RGB", (cols * 140 + 12, math.ceil(len(entries) / cols) * 124 + 12), "#FAFAFA")
    draw = ImageDraw.Draw(sheet)
    large, small = (ImageFont.load_default(size=size) for size in (16, 13))
    for i, entry in enumerate(entries):
        x, y = 12 + 140 * (i % cols), 12 + 124 * (i // cols)
        draw.rounded_rectangle((x, y, x + 127, y + 66), radius=6, fill=entry["hex"],
                               outline="#DDDDDD")
        draw.text((x, y + 72), entry["hex"], font=large, fill="#171A1D")
        draw.text((x, y + 94), f"{entry['weight']:.1%}", font=small, fill="#454E56")
    return {"colors": entries, "swatches": _save(ctx, sheet, "swatches.png")}


def _quantize(p, ctx):
    import numpy as np
    from PIL import Image

    image = _read(ctx, p["src"])
    if "palette" in p:
        colors = np.asarray([_color(value) for value in p["palette"]], dtype=np.uint8)
    else:
        points, weights = _histogram(image)
        colors, _ = _learn(points, weights, p["count"])
    centers = _lab(colors.astype(np.float32) / 255)
    indexed = image.getchannel("A").getextrema()[0] == 255
    output = Image.new("P" if indexed else "RGBA", image.size)
    if indexed:
        output.putpalette(colors.tobytes())
    for box in _tiles(image.size):
        tile = np.asarray(image.crop(box))
        # Keep the actual mapping at full precision, even for nearly identical swatches.
        points = _lab(tile.reshape(-1, 4)[:, :3].astype(np.float32) / 255)
        labels, _ = _nearest(points, centers)
        indices = labels.reshape(tile.shape[:2])
        if indexed:
            patch = Image.frombytes("P", (tile.shape[1], tile.shape[0]), indices.tobytes())
        else:
            patch = Image.fromarray(np.dstack((colors[indices], tile[..., 3])))
        output.paste(patch, box)
    return _result(ctx, output, "quantized.png", indexed=indexed,
                   palette=[_hex(c) for c in colors])


def _mask(ctx, name, size, budget):
    from PIL import ImageChops
    mask = _read(ctx, name, budget)
    if mask.size != size:
        raise ValueError("A mask must match its unscaled source dimensions.")
    return ImageChops.multiply(mask.convert("L"), mask.getchannel("A"))


def _moments(image):
    import numpy as np
    total = 0.0
    mean = np.zeros(3)
    second = np.zeros(3)
    for box in _tiles(image.size):
        rgba = np.asarray(image.crop(box), dtype=np.float32).reshape(-1, 4) / 255
        lab = _lab(rgba[:, :3])
        w = rgba[:, 3:]
        total += float(w.sum(dtype=np.float64))
        mean += (w * lab).sum(axis=0, dtype=np.float64)
        second += (w * lab ** 2).sum(axis=0, dtype=np.float64)
    if not total:
        raise ValueError("Color transfer requires visible pixels in both images.")
    mean /= total
    std = np.sqrt(np.maximum(0, second / total - mean ** 2))
    return mean.astype(np.float32), std.astype(np.float32)


def _adjust(p, ctx, transfer=False):
    import numpy as np
    from PIL import Image

    budget = [_MAX_TOTAL]
    image = _read(ctx, p["src"], budget)
    mask = _mask(ctx, p["mask"], image.size, budget) if "mask" in p else None
    details = {}
    if transfer:
        mean, std = _moments(image)
        target, target_std = _moments(_read(ctx, p["reference"], budget))
        ratio = np.clip(target_std / np.maximum(std, 0.001), 0.25, 4)
        mix = np.array([p["lightness"], 1, 1], dtype=np.float32) * p["strength"]
        details = {"source_mean": mean.tolist(), "reference_mean": target.tolist()}
    for box in _tiles(image.size):
        coverage = mask.crop(box) if mask is not None else None
        if coverage is not None and coverage.getbbox() is None:
            continue
        pixels = np.array(image.crop(box))
        rgb = pixels[..., :3].astype(np.float32) / 255
        lab = _lab(rgb)
        if transfer:
            matched = target + (lab - mean) * ratio
            lab += mix * (matched - lab)
        else:
            # Oklab scales with the cube root of linear exposure.
            lab *= 2 ** (p["exposure"] / 3)
            light = np.clip(lab[..., 0], 0, 1)
            curve = (light - 0.5) * p["contrast"] + 0.5
            curve += (light * (1 - light) * 1.5
                      * (p["shadows"] * (1 - light) + p["highlights"] * light))
            lab[..., 0] = np.clip(curve, 0, 1)
            lab[..., 1:] *= p["saturation"]
        adjusted = _rgb(lab)
        if coverage is not None:
            strength = np.asarray(coverage, dtype=np.float32)[..., None] / 255
            adjusted = rgb + strength * (adjusted - rgb)
        pixels[..., :3] = np.where(pixels[..., 3:] > 0, _u8(adjusted * 255), pixels[..., :3])
        image.paste(Image.fromarray(pixels), box)
    return _result(ctx, image, "transfer.png" if transfer else "tone.png", **details)


def _smooth(x):
    import numpy as np
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def _retouch(p, ctx):
    import numpy as np
    from PIL import Image

    original = _read(ctx, p["src"])
    result = original.copy()
    for stroke in p["strokes"]:
        sx, sy, tx, ty, r = (stroke[k] for k in ("from_x", "from_y", "to_x", "to_y", "radius"))
        if not (0 <= sx < original.width and 0 <= tx < original.width
                and 0 <= sy < original.height and 0 <= ty < original.height and 1 <= r <= 256):
            raise ValueError("Stroke centers must lie on the image and radius must be 1–256.")
        x0, x1 = max(-r, -sx, -tx), min(r + 1, original.width - max(sx, tx))
        y0, y1 = max(-r, -sy, -ty), min(r + 1, original.height - max(sy, ty))
        dest_box = (tx + x0, ty + y0, tx + x1, ty + y1)
        source = np.asarray(original.crop((sx + x0, sy + y0, sx + x1, sy + y1)), dtype=np.float32)
        dest = np.array(result.crop(dest_box))
        yy, xx = np.ogrid[y0:y1, x0:x1]
        dist = np.hypot(xx, yy) / r
        weight = (_smooth((1 - dist) / p["feather"]) if p["feather"] else (dist <= 1))
        weight = weight * p["opacity"] * (source[..., 3] / 255) * (dest[..., 3] > 0)
        patch = source[..., :3]
        base = dest[..., :3]
        if p["mode"] == "heal":
            # Match the surrounding ring, excluding the blemish at the center.
            ring = (dist >= 0.7) & (dist <= 1) & (dest[..., 3] > 0) & (source[..., 3] > 0)
            if ring.any():
                patch = np.clip(patch + (base[ring] - patch[ring]).mean(axis=0), 0, 255)
        dest[..., :3] = _u8(base + weight[..., None] * (patch - base))
        result.paste(Image.fromarray(dest), dest_box)
    return _result(ctx, result, "retouch.png", strokes=len(p["strokes"]))


def _key(p, ctx):
    import numpy as np
    from PIL import Image

    image = _read(ctx, p["src"])
    color = np.asarray(_color(p["color"]), dtype=np.float32)
    total = 0
    for box in _tiles(image.size):
        tile = np.array(image.crop(box))
        rgb = tile[..., :3].astype(np.float32)
        distance = np.linalg.norm(rgb - color, axis=-1) - p["tolerance"]
        coverage = (_smooth(distance / p["softness"]) if p["softness"]
                    else (distance > 0).astype(np.float32))
        if p["despill"]:
            corrected = color + (rgb - color) / np.maximum(coverage[..., None], 1 / 255)
            rgb += p["despill"] * (np.clip(corrected, 0, 255) - rgb)
        tile[..., 3] = _u8(tile[..., 3] * coverage)
        tile[..., :3] = np.where(tile[..., 3:] == 0, 0, _u8(rgb))
        total += int(tile[..., 3].sum())
        image.paste(Image.fromarray(tile), box)
    return _result(ctx, image, "cutout.png", matte=_save(ctx, image.getchannel("A"), "matte.png"),
                   coverage=total / (255 * image.width * image.height))


def _blend(dst, src, blend, opacity):
    """Porter–Duff source-over after a separable blend in sRGB."""
    import numpy as np
    from PIL import Image

    base = np.asarray(dst, dtype=np.float32) / 255
    layer = np.asarray(src, dtype=np.float32) / 255
    cb, ab = base[..., :3], base[..., 3:]
    cs, a = layer[..., :3], layer[..., 3:] * opacity
    if blend == "multiply":
        mixed = cb * cs
    elif blend == "screen":
        mixed = cb + cs - cb * cs
    elif blend == "overlay":
        mixed = np.where(cb < 0.5, 2 * cb * cs, 1 - 2 * (1 - cb) * (1 - cs))
    else:
        mixed = cs
    alpha = a + ab * (1 - a)
    rgb = a * ((1 - ab) * cs + ab * mixed) + ab * (1 - a) * cb
    rgb = np.divide(rgb, alpha, out=cb.copy(), where=alpha > 0)
    return Image.fromarray(_u8(np.concatenate((rgb, alpha), axis=-1) * 255))


def _composite(p, ctx):
    from PIL import ImageChops

    budget = [_MAX_TOTAL]
    image = _read(ctx, p["src"], budget)
    placements = []
    scaled_pixels = 0
    for index, layer in enumerate(p["layers"], 1):
        src = _read(ctx, layer["src"], budget)
        if "mask" in layer:
            mask = _mask(ctx, layer["mask"], src.size, budget)
            src.putalpha(ImageChops.multiply(src.getchannel("A"), mask))
        w = layer.get("width", src.width)
        h = max(1, round(src.height * w / src.width))
        _check_size(w, h)
        scaled_pixels += w * h
        if scaled_pixels > _MAX_TOTAL:
            raise ValueError("Scaled layers exceed 72 megapixels.")
        x, y = layer.get("x", 0), layer.get("y", 0)
        x0, y0, x1, y1 = max(x, 0), max(y, 0), min(x + w, image.width), min(y + h, image.height)
        if x0 >= x1 or y0 >= y1:
            raise ValueError(f"Layer {index} falls completely outside the canvas.")
        src = _linear_resize(src, (w, h))
        for _, start, _, end in _tiles((x1 - x0, y1 - y0)):
            box = (x0, y0 + start, x1, y0 + end)
            region = src.crop((x0 - x, y0 + start - y, x1 - x, y0 + end - y))
            image.paste(_blend(image.crop(box), region, layer.get("blend", "normal"),
                               layer.get("opacity", 1)), box)
        placements.append({"index": index, "visible_box": [x0, y0, x1, y1], "size": [w, h]})
    return _result(ctx, image, "composite.png", placements=placements)


def _sheet(p, ctx):
    from PIL import Image, ImageDraw, ImageFont

    sources, gap = p["sources"], p["gap"]
    columns = min(p["columns"], len(sources))
    rows = math.ceil(len(sources) / columns)
    cw, ch = p["cell_width"], p["cell_height"]
    label_height = 24 if p["labels"] else 0
    size = (gap + columns * (cw + gap), gap + rows * (ch + label_height + gap))
    _check_size(*size)
    sheet = Image.new("RGBA", size, _color(p["background"], alpha=True))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=13)
    budget = [_MAX_TOTAL]
    placements = []
    for index, name in enumerate(sources):
        image = _read(ctx, name, budget)
        w, h = _fit(image.size, (cw, ch))
        x = gap + (index % columns) * (cw + gap)
        y = gap + (index // columns) * (ch + label_height + gap)
        left, top = x + (cw - w) // 2, y + (ch - h) // 2
        sheet.alpha_composite(_linear_resize(image, (w, h)), (left, top))
        if p["labels"]:
            draw.rounded_rectangle((x, y + ch + 3, x + 29, y + ch + 21), radius=4, fill="#242A32")
            draw.text((x + 15, y + ch + 12), f"{index + 1:02d}", fill="white", font=font, anchor="mm")
        placements.append({"index": index + 1, "size": list(image.size),
                           "box": [left, top, left + w, top + h]})
    return _result(ctx, sheet, "contact-sheet.png", placements=placements)


def _preview(images, metrics, gain):
    """Show the full views and the same neighborhood at integer pixel magnification."""
    from PIL import Image, ImageDraw, ImageFont

    peak = metrics["peak_xy"]
    w, h = images[0].size
    px, py = peak or (w // 2, h // 2)
    cw, ch = min(108, w), min(60, h)
    x = min(max(px - cw // 2, 0), w - cw)
    y = min(max(py - ch // 2, 0), h - ch)
    scale = min(432 // cw, 240 // ch, 16)
    sheet = Image.new("RGB", (1360, 654), "#F3F4F5")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=18)
    small = ImageFont.load_default(size=15)
    labels = ["A    SOURCE", "B    REFERENCE", f"VISIBLE ERROR    x{gain}"]
    for index, (image, title) in enumerate(zip(images, labels)):
        left = 16 + index * 448
        draw.text((left, 13), title, fill="#232934", font=font)
        crop = image.crop((x, y, x + cw, y + ch))
        for detail, tile in enumerate((image, crop)):
            top, height = ((44, 300), (392, 240))[detail]
            if detail:
                tile = tile.resize((cw * scale, ch * scale), Image.Resampling.NEAREST)
            else:
                size = _fit(tile.size, (432, 300))
                tile = tile.resize(size, Image.Resampling.LANCZOS)
            pad = Image.new("RGB", (432, height), "#D9DFE4")
            if tile.mode == "RGBA":
                grid = ImageDraw.Draw(pad)
                for yy in range(0, height, 12):
                    for xx in range((yy // 12 % 2) * 12, 432, 24):
                        grid.rectangle((xx, yy, xx + 11, yy + 11), fill="#FAFAFA")
            pad.paste(tile, ((432 - tile.width) // 2, (height - tile.height) // 2),
                      tile.getchannel("A") if tile.mode == "RGBA" else None)
            sheet.paste(pad, (left, top))
    note = f"DETAIL    {scale}x    /    crop ({x}, {y}) to ({x + cw}, {y + ch})"
    note += f"    /    peak ({px}, {py})" if peak else "    /    no visible difference"
    draw.text((16, 358), note, fill="#404D58", font=small)
    stats = (f"{metrics['changed_pixels']:,} px changed    /    max {metrics['max_error']:.3g}"
             f"    /    RMSE {metrics['rmse']:.4f}")
    if metrics["psnr_db"] is not None:
        stats += f"    /    PSNR {metrics['psnr_db']:.2f} dB"
    draw.text((1344, 358), stats, fill="#404D58", font=small, anchor="ra")
    return sheet


def _compare(p, ctx):
    import numpy as np
    from PIL import Image

    first, second = _read(ctx, p["src"]), _read(ctx, p["reference"])
    if first.size != second.size:
        raise ValueError("Comparison requires identical oriented pixel dimensions.")
    difference = Image.new("L", first.size)
    n = first.width * first.height
    absolute = squared = alpha_squared = count = maximum = 0
    peak = None
    for box in _tiles(first.size):
        a = np.asarray(first.crop(box), dtype=np.int32)
        b = np.asarray(second.crop(box), dtype=np.int32)
        da = a[..., 3] - b[..., 3]
        alpha_squared += int((da * da).sum(dtype=np.int64))
        # Retain the common denominator 255 until reducing the errors. This makes
        # invisible RGB changes exact zeros and still catches alpha-only changes.
        black = a[..., :3] * a[..., 3:] - b[..., :3] * b[..., 3:]
        white = black - 255 * da[..., None]
        for delta in (black, white):
            absolute += int(np.abs(delta).sum(dtype=np.int64))
            squared += int(np.square(delta, dtype=np.int64).sum())
        error = np.maximum(np.abs(black), np.abs(white)).max(axis=-1)
        count += int(np.count_nonzero(error))
        local_max = int(error.max())
        if local_max > maximum:
            maximum = local_max
            y, x = np.unravel_index(error.argmax(), error.shape)
            peak = [int(x), box[1] + int(y)]
        difference.paste(Image.fromarray(_u8(error * (p["gain"] / 255))), box)
    rmse = math.sqrt(squared / (6 * n)) / 255
    metrics = {
        "width": first.width, "height": first.height, "changed_pixels": count,
        "peak_xy": peak, "max_error": maximum / 255, "mae": absolute / (6 * n * 255),
        "alpha_rmse": math.sqrt(alpha_squared / n), "rmse": rmse,
        "psnr_db": 20 * math.log10(255 / rmse) if squared else None,
    }
    preview = _preview((first, second, difference), metrics, p["gain"])
    return {"metrics": metrics, "difference": _save(ctx, difference, "difference.png"),
            "preview": _save(ctx, preview, "comparison.png")}


_HANDLERS = {
    "visual.resize": _resize,
    "visual.resize_magick": lambda p, ctx: _resize(p, ctx, magick=True),
    "visual.extend": _extend,
    "visual.palette": _palette,
    "visual.quantize": _quantize,
    "visual.tone": _adjust,
    "visual.color_transfer": lambda p, ctx: _adjust(p, ctx, transfer=True),
    "visual.retouch": _retouch,
    "visual.key": _key,
    "visual.composite": _composite,
    "visual.contact_sheet": _sheet,
    "visual.compare": _compare,
}


def run(op: str, p: dict, ctx) -> dict:
    """Use the workbench-validated arguments, also supplying defaults for direct tests."""
    if op not in _HANDLERS:
        raise ValueError("Unknown visual operation.")
    schema = SPECS[op]["inputs"]
    defaults = {key: field["default"] for key, field in schema.items() if "default" in field}
    return _HANDLERS[op]({**defaults, **p}, ctx)

