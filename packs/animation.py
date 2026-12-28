"""Offline 2-D motion, ink and paint, exposure sheets, animatics and dailies."""
from contextlib import ExitStack
import csv
import io
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zipfile

__all__ = ["SPECS", "run"]


def _num(low, high, default=None, *, real=False, desc=""):
    field = {"type": "number" if real else "integer", "minimum": low, "maximum": high}
    if default is not None:
        field["default"] = default
    if desc:
        field["description"] = desc
    return field


def _choice(*values):
    return {"type": "string", "enum": list(values)}


def _array(item, maximum, minimum=1, desc=""):
    return {"type": "array", "minItems": minimum, "maxItems": maximum, "items": item,
            "description": desc}


def _obj(properties, *required):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


def _label(length):
    return {"type": "string", "minLength": 1, "maxLength": length, "pattern": r"^[^\x00-\x1f]+$"}


def _spec(summary, tags, inputs, required, outputs, example, extra=""):
    return {"summary": summary, "tags": ["动画", "2D", "animation", *tags],
            "engine": "Pillow" + {"py:numpy": " + NumPy", "tool:ffmpeg": " + FFmpeg", "": ""}[extra],
            "inputs": inputs, "required": required, "outputs": outputs,
            "requires": ["py:PIL"] + ([extra] if extra else []), "example": example}


_STILL = {"type": "string", "format": "file", "description": "工作区内的静态 PNG、JPEG 或 WebP"}
_MOVIE = {**_STILL, "description": "工作区内的动态 WebP、GIF 或 APNG，读取一次循环"}
_RGB = {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"}
_COLOR = {**_RGB, "pattern": "^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$"}
_UNIT = _num(0, 1, real=True)
_OFFSET = _num(-65536, 65536, real=True)
_FPS = _num(1, 60, 24, desc="每秒帧数，逐帧累计后舍入至毫秒")
_FRAME = _num(0, 600)
_COUNT = _num(2, 600, desc="总帧数，帧号从 0 开始，最多 5.2 亿输出像素")
_SIZE = {"width": _num(1, 4096), "height": _num(1, 4096)}
_TIMELINE = {
    **_SIZE, "fps": _FPS, "background": {**_COLOR, "default": "#00000000"},
    "loop": _num(0, 65535, 0, desc="WebP 播放次数，0 为无限循环"),
    "png_zip": {"type": "boolean", "default": False, "description": "同时导出含重复帧的 RGBA PNG 序列包"},
}
_PLAYBACK = ["frame_count", "fps", "duration_ms", "width", "height"]
_RENDER = ["animation", "preview", "xsheet", *_PLAYBACK]
_TRANSFORM = {
    "x": _OFFSET, "y": _OFFSET, "rotation": _num(-36000, 36000, real=True, desc="顺时针度数"),
    "scale": _num(0, 32, real=True), "scale_x": _num(-32, 32, real=True),
    "scale_y": _num(-32, 32, real=True), "opacity": _UNIT, "fill": _COLOR,
    "reveal": {**_UNIT, "description": "折线或贝塞尔曲线按弧长显现的比例"},
}
_KEY = _obj({"frame": _FRAME, **_TRANSFORM,
             "ease": {**_choice("linear", "hold", "ease_in", "ease_out", "ease_in_out", "back_out", "spline"),
                      "description": "到达该关键帧的缓动，默认 linear"}}, "frame")
_LAYER = _obj({
    "kind": _choice("group", "rect", "ellipse", "polygon", "line", "bezier", "text", "image"),
    "id": _label(48), "parent": {**_label(48), "description": "已声明的父层 id，继承变换和透明度"},
    "start": _FRAME, "end": {**_FRAME, "description": "不含结束帧"}, **_TRANSFORM,
    "keyframes": _array(_KEY, 96, desc="按帧号递增。允许在总帧数处定义循环终点"),
    "width": _num(0.01, 16384, real=True), "height": _num(0.01, 16384, real=True),
    "radius": _num(0, 8192, real=True, desc="矩形圆角半径"),
    "points": _array(_array(_OFFSET, 2, 2), 512, 2, "局部 [x,y] 点列。三次曲线为起点后每段三个点"),
    "stroke_width": _num(0.1, 512, real=True), "text": _label(160),
    "font_size": _num(4, 512), "font": _choice("sans", "bold", "serif", "mono"), "src": _STILL,
}, "kind")
_SHAPE_FIELDS = {
    "group": set(), "image": {"src", "width", "height"},
    "rect": {"width", "height", "radius", "fill"}, "ellipse": {"width", "height", "fill"},
    "polygon": {"points", "fill"}, "line": {"points", "stroke_width", "fill", "reveal"},
    "bezier": {"points", "stroke_width", "fill", "reveal"}, "text": {"text", "font", "font_size", "fill"},
}
_SHAPE_ONLY = set().union(*_SHAPE_FIELDS.values())
_CEL = _obj({"src": {**_STILL, "description": "省略 src 表示空白曝光"}, "hold": _num(1, 600),
             "x": _num(-16384, 16384), "y": _num(-16384, 16384), "opacity": _UNIT})
_TRACK = _obj({
    "name": _label(48), "start": _FRAME, "x": _num(-16384, 16384), "y": _num(-16384, 16384),
    "opacity": _UNIT, "tail": {**_choice("clear", "hold", "loop"), "description": "轨尾清空、保持或循环"},
    "cels": _array(_CEL, 600, desc="原画顺序，每张 hold 帧，默认一帧"),
}, "cels")
_PAINT = _obj({"x": _num(0, 8191), "y": _num(0, 8191), "color": _RGB}, "x", "y", "color")
_SHOT = _obj({"src": _STILL, "hold": _num(1, 600), "note": _label(120)}, "src", "hold")


SPECS = {
    "animation.motion": _spec(
        "二维矢量、标题与图层父子关键帧动画 / motion graphics and keyframe rigging",
        ["二维动画", "制作动画", "电影片头", "片头动画", "片尾", "动效", "补间", "缓动", "曲线",
         "WebP", "透明序列帧", "PNG 序列", "motion design", "animated title"],
        {**_TIMELINE, "frame_count": _COUNT, "supersample": _num(1, 4, 2, desc="抗锯齿采样倍率"),
         "background_end": {**_COLOR, "description": "填入时由背景色向下渐变至此颜色"},
         "layers": _array(_LAYER, 384, desc="从底到顶。形状、图片与单行标题以中心为原点，坐标单位为像素")},
        ["width", "height", "frame_count", "layers"], _RENDER,
        {"width": 320, "height": 180, "frame_count": 24, "background": "#102837",
         "layers": [{"kind": "ellipse", "x": 60, "y": 90, "width": 44, "height": 44,
                     "fill": "#ffd486", "keyframes": [{"frame": 12, "x": 260, "ease": "ease_in_out"},
                                                      {"frame": 24, "x": 60, "ease": "ease_in_out"}]}]}),
    "animation.exposure": _spec(
        "合成分层原画、停格与循环，导出逐帧摄影表 / cel exposure and X-sheet",
        ["逐帧动画", "手绘动画", "原画合成", "赛璐璐", "一拍二", "律表", "摄影表", "曝光表", "停格", "holds", "WebP"],
        {**_TIMELINE, "frame_count": _COUNT,
         "layers": _array(_TRACK, 16, desc="按底到顶叠加。画幅默认首张原画尺寸，时长默认最长轨道")},
        ["layers"], _RENDER,
        {"fps": 12, "layers": [{"name": "海面", "tail": "hold", "cels": [{"src": "sea.png"}]},
                               {"name": "帆", "cels": [{"src": "sail01.png", "hold": 2},
                                                       {"src": "sail02.png", "hold": 3}]}]}),
    "animation.ink": _spec(
        "清理纸上线稿、提取透明墨线并用色点分区上色 / cel ink and paint",
        ["线稿", "原画上色", "手绘线稿", "赛璐璐上色", "去白底", "清线", "平涂", "闭合区域", "flood fill"],
        {"src": _STILL, "ink_color": {**_RGB, "default": "#172235"},
         "black": _num(0, 254, 35, desc="低于此亮度为实线"), "paper": _num(1, 255, 238, desc="高于此亮度透明"),
         "noise_filter": {"type": "boolean", "default": False, "description": "先应用 3×3 中值去孤点"},
         "edge_alpha": _num(1, 255, 128, desc="墨线阻隔填色的最低不透明度"),
         "allow_open": {"type": "boolean", "default": False, "description": "允许色块接触画幅边界"},
         "fills": _array(_PAINT, 128, desc="每个连通区域一个种子点，左上角为 (0,0)")},
        ["src"], ["image", "lines", "flats", "regions", "width", "height"],
        {"src": "drawing.png", "fills": [{"x": 60, "y": 40, "color": "#ffb95e"}]}, "py:numpy"),
    "animation.onion_skin": _spec(
        "套准前后原画并按距离淡化洋葱皮 / onion skin lightbox",
        ["透写台", "动作检查", "前后帧", "描线", "ghost"],
        {"current": _STILL, "before": _array(_STILL, 6, desc="由近到远的前帧"),
         "after": _array(_STILL, 6, desc="由近到远的后帧"),
         "mode": {**_choice("ink", "alpha"), "default": "ink", "description": "白纸深线用 ink，透明彩稿用 alpha"},
         "opacity": {**_UNIT, "default": 0.55}, "falloff": {**_UNIT, "default": 0.6},
         "before_color": {**_RGB, "default": "#dc514c"}, "after_color": {**_RGB, "default": "#1676ce"},
         "background": {**_COLOR, "default": "#fffef8"}},
        ["current"], ["image", "ghosts", "width", "height"],
        {"current": "key02.png", "before": ["key01.png"], "after": ["key03.png"]}),
    "animation.animatic": _spec(
        "分镜图生成定时动态故事板、分镜总览与镜头表 / storyboard animatic and cut list",
        ["动态分镜", "故事板", "电影分镜", "样片", "镜头时长", "节奏", "分镜预演", "story reel"],
        {**_TIMELINE, "width": {**_SIZE["width"], "default": 960},
         "height": {**_SIZE["height"], "default": 540}, "background": {**_COLOR, "default": "#000000"},
         "title": {**_label(60), "default": "分镜预演"}, "columns": _num(1, 4, 3),
         "shots": _array(_SHOT, 36, desc="各镜头按原比例完整入画，hold 为帧数，合计 2—600 帧")},
        ["shots"], [*_RENDER, "board", "cutlist"],
        {"title": "归航", "shots": [{"src": "shore.png", "hold": 36, "note": "定场"},
                                    {"src": "sail.png", "hold": 24, "note": "切近景"}]}),
    "animation.breakdown": _spec(
        "拆解动图为可编辑原画与停格清单，检查循环接缝 / animation breakdown and timing",
        ["WebP", "GIF", "APNG", "动图拆帧", "提帧", "重复帧", "时长", "循环检查"],
        {"src": _MOVIE, "fps": _FPS}, ["src"], ["cels", "report", "source_ms", "dropped", *_PLAYBACK],
        {"src": "reel.webp", "fps": 24}),
    "animation.to_video": _spec(
        "按曝光时长将动画合成 H.264 样片 / animation to MP4 dailies",
        ["影片", "动画转视频", "动图", "MP4", "WebP", "GIF", "APNG", "H.264"],
        {"src": _MOVIE, "fps": _FPS, "matte": {**_RGB, "default": "#000000",
                                              "description": "透明处与奇数边长补边使用的背景色"},
         "crf": _num(0, 40, 16)}, ["src"], ["video", "source_ms", "dropped", *_PLAYBACK],
        {"src": "reel.webp", "fps": 24, "matte": "#152134"}, "tool:ffmpeg"),
}


def _color(value):
    rgb = bytes.fromhex(value[1:])
    return tuple(rgb) if len(rgb) == 4 else (*rgb, 255)


def _json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    return str(path)


def _save(ctx, image, name):
    path = ctx.out(name)
    image.save(path, format="PNG")
    return str(path)


def _ms(frame, fps):
    return round(frame * 1000 / fps)


def _metrics(size, count, fps):
    return {"width": size[0], "height": size[1], "frame_count": count, "fps": fps, "duration_ms": _ms(count, fps)}


def _limits(size, count, png_zip=False, aa=1):
    area = size[0] * size[1]
    if (not 2 <= count <= 600 or max(size) > 4096 or area > 8_400_000 or area * aa**2 > 18_000_000
            or area * count > 520_000_000 or area * count * aa**2 > 2_100_000_000
            or png_zip and area * count > 150_000_000):
        raise ValueError("Reduce canvas, frame count (2–600), supersampling or PNG sequence size.")


def _open(ctx, src, *, movie=False):
    from PIL import Image

    path = ctx.file(src)
    if path.stat().st_size > (256 if movie else 48) * 1024**2:
        raise ValueError("Input file too large.")
    formats = ["WEBP", "PNG", "GIF" if movie else "JPEG"]
    try:
        im = Image.open(path, formats=formats)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid or unsupported image.") from exc
    if im.width * im.height > 16_000_000 or max(im.size) > 8192 or (not movie and getattr(im, "is_animated", False)):
        im.close()
        raise ValueError("Expected a bounded image in the specified format.")
    return im


def _still(ctx, src):
    from PIL import ImageOps

    with _open(ctx, src) as raw:
        result = ImageOps.exif_transpose(raw).convert("RGBA")
    result.info.clear()
    return result


def _u24(n):
    return n.to_bytes(3, "little")


def _webp_frame(stream, frame, previous, duration):
    """Mux a lossless frame rectangle, overwriting old alpha and retaining exact holds."""
    from PIL import ImageChops

    if previous is None:
        x, y, x2, y2 = 0, 0, *frame.size
    else:
        rect = None if frame is previous else ImageChops.difference(frame, previous).getbbox(alpha_only=False)
        x, y, x2, y2 = rect or (0, 0, 1, 1)
        x, y = x & ~1, y & ~1
    tile = frame if (x, y, x2, y2) == (0, 0, *frame.size) else frame.crop((x, y, x2, y2))
    buf = io.BytesIO()
    tile.save(buf, format="WEBP", lossless=True, method=0, exact=True)
    payload = buf.getbuffer()[12:]
    if payload[:4] != b"VP8L" or len(payload) != 8 + ((struct.unpack_from("<I", payload, 4)[0] + 1) & ~1):
        raise RuntimeError("Pillow did not produce a simple lossless WebP.")
    stream.write(b"ANMF" + struct.pack("<I", 16 + len(payload)))
    stream.write(b"".join(_u24(n) for n in (x//2, y//2, tile.width-1, tile.height-1, duration)) + b"\x02")
    stream.write(payload)


def _render(p, ctx, frames, columns):
    """Keep at most two output frames resident, including for long holds at 1080p."""
    w, h, count, fps = (p[k] for k in ("width", "height", "frame_count", "fps"))
    _limits((w, h), count, p["png_zip"], p.get("supersample", 1))
    out = _metrics((w, h), count, fps)
    movie, sheet = ctx.out("reel.webp"), ctx.out("xsheet.csv")
    with ExitStack() as stack:
        out.update(animation=str(movie), xsheet=str(sheet))
        f = stack.enter_context(movie.open("wb"))
        writer = csv.writer(stack.enter_context(sheet.open("w", newline="", encoding="utf-8-sig")))
        writer.writerow(["frame", "start_ms", "duration_ms", *columns])
        archive = None
        if p["png_zip"]:
            path = ctx.out("frames.zip")
            out["frames_zip"] = str(path)
            archive = stack.enter_context(zipfile.ZipFile(path, "w"))
        f.write(b"RIFF\0\0\0\0WEBPVP8X" + struct.pack("<II", 10, 2) + _u24(w-1) + _u24(h-1))
        f.write(b"ANIM" + struct.pack("<IIH", 6, 0, p["loop"]))
        prev, alpha, printed = None, False, 0
        for i, (im, labels) in enumerate(frames):
            start = _ms(i, fps)
            duration = _ms(i+1, fps) - start
            if i == count // 2:
                out["preview"] = _save(ctx, im, "preview.png")
            if not alpha and im is not prev:
                alpha = im.getchannel("A").getextrema()[0] < 255
            _webp_frame(f, im, prev if i % 48 else None, duration)
            if f.tell() > 256 * 1024**2:
                raise ValueError("WebP output exceeds 256 MiB. Reduce dimensions or duration.")
            writer.writerow([i, start, duration, *labels])
            if archive:
                if im is not prev:
                    png = io.BytesIO()
                    im.save(png, format="PNG", compress_level=3)
                archive.writestr(zipfile.ZipInfo(f"frame_{i:04d}.png"), png.getvalue())
            prev, printed = im, i + 1
        if printed != count:
            raise RuntimeError("Incomplete timeline.")
        length = f.tell()
        f.seek(4)
        f.write(struct.pack("<I", length-8))
        if alpha:
            f.seek(20)
            f.write(b"\x12")
    return out


def _font(text, size, style="sans"):
    from PIL import ImageFont

    cjk = any(ord(c) >= 0x2E80 for c in text)
    fonts = ("segoeui.ttf", "segoeuib.ttf", "georgia.ttf", "consola.ttf")
    if cjk:
        fonts = ("msyh.ttc", "msyhbd.ttc", "simsun.ttc", "msyh.ttc")
    index = ("sans", "bold", "serif", "mono").index(style)
    paths = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / fonts[index]]
    if cjk:
        paths.append(Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"))
    paths.append(Path("/usr/share/fonts/truetype/dejavu") /
                 ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSerif.ttf", "DejaVuSansMono.ttf")[index])
    for path in paths:
        if path.is_absolute() and not str(path).startswith(("\\\\", "//")) and path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


def _text_mask(layer, aa):
    from PIL import Image, ImageDraw

    text = layer.get("text", "")
    if not text.strip():
        raise ValueError("A title needs nonempty text.")
    font = _font(text, layer.get("font_size", 42)*aa, layer.get("font", "sans"))
    x, y, x2, y2 = font.getbbox(text)
    w, h = x2-x+4, y2-y+4
    if w*h > 12_000_000 or w > 32768:
        raise ValueError("Reduce the title size or split it into shorter lines.")
    mask = Image.new("L", (w, h))
    ImageDraw.Draw(mask).text((2-x, 2-y), text, font=font, fill=255)
    return mask


def _ease(t, mode):
    if mode == "hold":
        return 0
    if mode == "ease_in":
        return t*t
    if mode == "ease_out":
        return t*(2-t)
    if mode == "ease_in_out":
        return t*t*(3-2*t)
    if mode == "back_out":
        return 1 + (t-1)**2 * (2.70158*(t-1) + 1.70158)
    return t


def _mix_color(a, b, t):
    return tuple(max(0, min(255, round(x + (y-x)*t))) for x, y in zip(a, b))


def _tracks(layer, count):
    base = {"x": 0, "y": 0, "rotation": 0, "scale": 1, "scale_x": 1, "scale_y": 1,
            "opacity": 1, "fill": "#ffffff", "reveal": 1}
    tracks = {k: [(0, layer.get(k, v), "linear")] for k, v in base.items()}
    last = -1
    for key in layer.get("keyframes", []):
        frame = key["frame"]
        if not last < frame <= count or not tracks.keys() & key.keys():
            raise ValueError("Supply changing properties with increasing frame numbers, up to frame_count.")
        last = frame
        for name in tracks.keys() & key.keys():
            if not frame:
                tracks[name].clear()
            tracks[name].append((frame, key[name], key.get("ease", "linear")))
    tracks["fill"] = [(f, _color(v), ease) for f, v, ease in tracks["fill"]]
    return tracks


def _spline(keys, i, t):
    """Time-weighted Hermite tangents, wrapping around coincident endpoints."""
    t0, a, _ = keys[i-1]
    t1, b, _ = keys[i]
    period = keys[-1][0]
    loop = keys[0][1] == keys[-1][1] and len(keys) > 2
    if i > 1:
        left, prev, _ = keys[i-2]
    elif loop:
        left, prev = keys[-2][0]-period, keys[-2][1]
    else:
        left, prev = t0, a
    if i+1 < len(keys):
        right, following, _ = keys[i+1]
    elif loop:
        right, following = keys[1][0]+period, keys[1][1]
    else:
        right, following = t1, b

    def component(v0, v1, before, after):
        m0 = (v1-before)*(t1-t0)/(t1-left)
        m1 = (after-v0)*(t1-t0)/(right-t0)
        return v0 + (v1-v0)*t*t*(3-2*t) + t*(1-t)*((1-t)*m0-t*m1)

    if isinstance(a, tuple):
        return tuple(max(0, min(255, round(component(*v)))) for v in zip(a, b, prev, following))
    return component(a, b, prev, following)


def _state(tracks, frame):
    result = {}
    for name, keys in tracks.items():
        start, value, _ = keys[0]
        for i, (end, target, ease) in enumerate(keys[1:], 1):
            if frame < end:
                t = _ease((frame-start)/(end-start), ease)
                if ease == "spline":
                    value = _spline(keys, i, t)
                else:
                    value = _mix_color(value, target, t) if name == "fill" else value + (target-value)*t
                break
            start, value = end, target
        result[name] = value
    return result


def _transform(parent, state):
    a, b, x, c, d, y = parent
    u, v = state["x"], state["y"]
    rad = math.radians(state["rotation"])
    co, si = math.cos(rad), math.sin(rad)
    sx = state["scale"] * state["scale_x"]
    sy = state["scale"] * state["scale_y"]
    matrix = ((a*co+b*si)*sx, (b*co-a*si)*sy, a*u+b*v+x,
              (c*co+d*si)*sx, (d*co-c*si)*sy, c*u+d*v+y)
    if max(map(abs, matrix)) > 4_000_000 or max(abs(matrix[j]) for j in (0, 1, 3, 4)) > 512:
        raise ValueError("Nested transforms exceed the supported range.")
    return matrix


def _map(matrix, points):
    a, b, x, c, d, y = matrix
    return [(a*u+b*v+x, c*u+d*v+y) for u, v in points]


def _points(layer):
    """Generate local geometry once, before evaluating the transforms."""
    kind = layer["kind"]
    if kind in ("rect", "ellipse"):
        if not {"width", "height"} <= layer.keys():
            raise ValueError("Rectangle and ellipse require width and height.")
        x, y = layer["width"]/2, layer["height"]/2
        if kind == "ellipse":
            steps = max(40, min(256, round(math.sqrt(max(x, y))*12)))
            return [(x*math.cos(i*math.tau/steps), y*math.sin(i*math.tau/steps)) for i in range(steps)]
        r = min(x, y, layer.get("radius", 0))
        if not r:
            return [(-x, -y), (x, -y), (x, y), (-x, y)]
        pts = []
        for j, (u, v) in enumerate(((x-r, y-r), (r-x, y-r), (r-x, r-y), (x-r, r-y))):
            for i in range(13):
                t = (j+i/12)*math.pi/2
                pts.append((u+r*math.cos(t), v+r*math.sin(t)))
        return pts
    points = layer.get("points", [])
    if len(points) < (2 if kind == "line" else 3):
        raise ValueError(f"{kind} needs more points.")
    if kind != "bezier":
        return points
    if (len(points)-1) % 3 or len(points) > 193:
        raise ValueError("Cubic bezier requires one start point and 1–64 groups of three points.")
    path = [points[0]]
    for i in range(0, len(points)-1, 3):
        for j in range(1, 33):
            t = j / 32
            s = 1-t
            path.append(tuple(s**3*a + 3*s*s*t*b + 3*s*t*t*c + t**3*d
                              for a, b, c, d in zip(*points[i:i+4])))
    return path


def _reveal(points, amount):
    if amount >= 1:
        return points
    if amount <= 0:
        return []
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    remain = amount * sum(lengths)
    result = [points[0]]
    for a, b, length in zip(points, points[1:], lengths):
        if length > remain:
            result.append(tuple(u + (v-u)*remain/length for u, v in zip(a, b)))
            break
        result.append(b)
        remain -= length
    return result


def _clip(canvas, points, pad=0):
    xs, ys = zip(*points)
    x, y = max(0, math.floor(min(xs))-pad), max(0, math.floor(min(ys))-pad)
    r, b = min(canvas.width, math.ceil(max(xs))+pad), min(canvas.height, math.ceil(max(ys))+pad)
    return x, y, max(0, r-x), max(0, b-y)


def _vector(canvas, matrix, shape, layer, state, rgba):
    from PIL import Image, ImageDraw

    path = _map(matrix, shape)
    line = layer["kind"] in ("line", "bezier")
    width = 0
    if line:
        path = _reveal(path, state["reveal"])
        if not path:
            return 0
        scale = math.sqrt(abs(matrix[0]*matrix[4] - matrix[1]*matrix[3]))
        width = max(1, round(layer.get("stroke_width", 2)*scale))
        length = sum(math.dist(u, v) for u, v in zip(path, path[1:]))
        if width > 2048 or length > 262144 or length*width > 32_000_000:
            raise ValueError("Reduce transformed stroke length or width.")
    x, y, w, h = _clip(canvas, path, width+1)
    if not w or not h or not rgba[3]:
        return 0
    if rgba[3] < 255:
        surface = Image.new("RGBA", (w, h))
        path = [(u-x, v-y) for u, v in path]
    else:
        surface = canvas
    draw = ImageDraw.Draw(surface)
    if line:
        draw.line(path, fill=rgba, width=width, joint="curve")
    elif layer["kind"] == "rect" and not layer.get("radius") and matrix[1] == matrix[3] == 0:
        x0, y0 = path[0]
        x1, y1 = path[2]
        l, r = sorted((round(x0), round(x1)))
        t, b = sorted((round(y0), round(y1)))
        if r > l and b > t:
            draw.rectangle((l, t, r-1, b-1), fill=rgba)
    else:
        draw.polygon(path, fill=rgba)
    if surface is not canvas:
        canvas.alpha_composite(surface, (x, y))
    return w*h


def _raster(canvas, matrix, source, layer, state, opacity, aa):
    """Invert the composed transform over its visible rectangle only."""
    from PIL import Image

    is_text = layer["kind"] == "text"
    sx = sy = (1/aa if is_text else 1)
    if not is_text:
        sx = layer.get("width", source.width)/source.width
        sy = layer.get("height", source.height)/source.height
        if "width" not in layer:
            sx = sy
        if "height" not in layer:
            sy = sx
    hx, hy = source.width/2, source.height/2
    a, b, u, c, d, v = matrix
    a, c, b, d = a*sx, c*sx, b*sy, d*sy
    determinant = a*d-b*c
    corners = _map((a, b, u, c, d, v), [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)])
    x, y, w, h = _clip(canvas, corners, 2)
    if abs(determinant) < 1e-12 or not w or not h:
        return 0
    a, b, c, d = d/determinant, -b/determinant, -c/determinant, a/determinant
    inv = (a, b, hx+a*(x-u)+b*(y-v), c, d, hy+c*(x-u)+d*(y-v))
    tile = source.transform((w, h), Image.Transform.AFFINE, inv, Image.Resampling.BICUBIC)
    if is_text:
        r, g, b, alpha = state["fill"]
        mask = tile
        tile = Image.new("RGBA", tile.size, (r, g, b, 0))
        tile.putalpha(mask)
        opacity *= alpha/255
    if opacity < 1:
        tile.putalpha(tile.getchannel("A").point(lambda n: round(n*opacity)))
    canvas.alpha_composite(tile, (x, y))
    return source.width*source.height + w*h


def _prepare_scene(p, ctx):
    count, aa = p["frame_count"], p["supersample"]
    plan, names = [], set()
    pixels = vertices = 0
    for layer in p["layers"]:
        kind = layer["kind"]
        used = _SHAPE_ONLY & layer.keys()
        for key in layer.get("keyframes", []):
            used.update(_SHAPE_ONLY & key.keys())
        unexpected = used - _SHAPE_FIELDS[kind]
        if unexpected:
            raise ValueError(f"{kind} does not accept " + ", ".join(sorted(unexpected)))
        if "parent" in layer and layer["parent"] not in names:
            raise ValueError("A parent must be declared earlier in the layer list.")
        if "id" in layer:
            if layer["id"] in names:
                raise ValueError("Layer ids must be unique.")
            names.add(layer["id"])
        if not layer.get("start", 0) < layer.get("end", count) <= count:
            raise ValueError("Layer visibility must satisfy 0 <= start < end <= frame_count.")
        geometry = None
        if kind in ("text", "image"):
            if kind == "image" and "src" not in layer:
                raise ValueError("Image layer needs src.")
            geometry = _text_mask(layer, aa) if kind == "text" else _still(ctx, layer["src"])
            pixels += geometry.width * geometry.height
        elif kind != "group":
            geometry = _points(layer)
            vertices += len(geometry)
        if pixels > 40_000_000 or vertices*count > 12_000_000:
            raise ValueError("Scene too complex. Reduce raster layer sizes, point counts or duration.")
        plan.append((layer, _tracks(layer, count), geometry))
    return plan


def _motion(p, ctx):
    from PIL import Image

    aa, count = p["supersample"], p["frame_count"]
    w, h = p["width"], p["height"]
    _limits((w, h), count, p["png_zip"], aa)
    plan = _prepare_scene(p, ctx)
    color = _color(p["background"])
    if "background_end" in p:
        end = _color(p["background_end"])
        ramp = Image.new("RGBA", (1, h*aa))
        ramp.putdata([_mix_color(color, end, i/max(h*aa-1, 1)) for i in range(h*aa)])
        backdrop = ramp.resize((w*aa, h*aa), Image.Resampling.NEAREST)
    else:
        backdrop = Image.new("RGBA", (w*aa, h*aa), color)
    root = ((aa, 0, 0, 0, aa, 0), 1)

    def frames():
        work = 0
        for frame in range(count):
            im = backdrop.copy()
            groups, visible, keyed = {}, 0, []
            for index, (layer, tracks, geometry) in enumerate(plan, 1):
                parent, opacity = groups.get(layer.get("parent"), root)
                state = _state(tracks, frame)
                matrix = _transform(parent, state)
                opacity *= min(1, max(0, state["opacity"])) if layer.get("start", 0) <= frame < layer.get("end", count) else 0
                if "id" in layer:
                    groups[layer["id"]] = matrix, opacity
                if any(k["frame"] == frame for k in layer.get("keyframes", [])):
                    keyed.append(f"L{index} " + layer.get("id", layer["kind"]))
                if geometry is None or opacity <= 0 or abs(matrix[0]*matrix[4]-matrix[1]*matrix[3]) < 1e-12:
                    continue
                visible += 1
                if layer["kind"] in ("text", "image"):
                    work += _raster(im, matrix, geometry, layer, state, opacity, aa)
                else:
                    r, g, b, a = state["fill"]
                    work += _vector(im, matrix, geometry, layer, state, (r, g, b, round(a*opacity)))
                if work > 8_000_000_000:
                    raise ValueError("Reduce overlapping layers, sampling or duration.")
            if aa > 1:
                im = im.resize((w, h), Image.Resampling.LANCZOS)
            yield im, [visible, " | ".join(keyed)]

    return _render(p, ctx, frames(), ["active_layers", "keys"])


def _exposure(p, ctx):
    from PIL import Image

    tracks, columns = [], []
    first = None
    total = 0
    for index, layer in enumerate(p["layers"], 1):
        sequence = []
        for j, cel in enumerate(layer["cels"], 1):
            if "src" in cel and first is None:
                first = cel["src"]
            sequence.extend([(j, cel)] * cel.get("hold", 1))
            if len(sequence) > 600:
                raise ValueError("A track cannot exceed 600 frames.")
        total = max(total, layer.get("start", 0) + len(sequence))
        tracks.append((layer, sequence))
        columns.append(f"L{index} " + layer.get("name", "cel"))
    if first is None:
        raise ValueError("At least one drawing is required.")
    cache = {}
    if "width" not in p or "height" not in p:
        # Reuse the size probe in the same bounded cel cache as rendering.
        cache[first] = _still(ctx, first)
        p.setdefault("width", cache[first].width)
        p.setdefault("height", cache[first].height)
    count = p.setdefault("frame_count", total)
    size = p["width"], p["height"]
    _limits(size, count, p["png_zip"])

    def frames():
        prev, im, work = None, None, 0
        for frame in range(count):
            stack, labels = [], []
            for layer, sequence in tracks:
                i = frame - layer.get("start", 0)
                if i >= len(sequence):
                    tail = layer.get("tail", "clear")
                    i = i % len(sequence) if tail == "loop" else len(sequence)-1 if tail == "hold" else -1
                number, cel = sequence[i] if i >= 0 else (0, {})
                if "src" not in cel:
                    labels.append("")
                    continue
                labels.append(f"{number:03d} " + Path(cel["src"]).name)
                stack.append((cel["src"], layer.get("x", 0)+cel.get("x", 0), layer.get("y", 0)+cel.get("y", 0),
                              layer.get("opacity", 1)*cel.get("opacity", 1)))
            if stack != prev:
                im = Image.new("RGBA", size, _color(p["background"]))
                for src, x, y, opacity in stack:
                    if src not in cache:
                        pic = _still(ctx, src)
                        if sum(o.width*o.height for o in cache.values()) + pic.width*pic.height > 24_000_000:
                            cache.clear()
                        cache[src] = pic
                    pic = cache[src]
                    work += pic.width*pic.height
                    if work > 1_600_000_000:
                        raise ValueError("Reduce cel dimensions, changes or number of layers.")
                    if opacity < 1:
                        pic = pic.copy()
                        pic.putalpha(pic.getchannel("A").point(lambda n: round(n*opacity)))
                    im.alpha_composite(pic, (x, y))
                prev = stack
            yield im, labels

    return _render(p, ctx, frames(), columns)


def _flats(mask, p):
    """Four-connected scanline fill on a padded mask. Only the selected regions receive color."""
    import numpy as np
    from PIL import Image, ImageFilter, ImageOps

    w, h = mask.size
    if not p.get("fills"):
        return Image.new("RGBA", mask.size), []
    if w*h > 8_400_000:
        raise ValueError("Reduce the scan to 8.4 megapixels for seeded coloring.")
    stride = w+2
    barrier = mask.point(lambda n: 255 if n >= p["edge_alpha"] else 0)
    cells = bytearray(ImageOps.expand(barrier, 1, fill=255).tobytes())
    palette = np.zeros((256, 4), dtype=np.uint8)
    regions = []
    for label, seed in enumerate(p["fills"], 1):
        x, y = seed["x"], seed["y"]
        if x >= w or y >= h:
            raise ValueError("Fill seed outside drawing.")
        pos = (y+1)*stride+x+1
        if cells[pos]:
            raise ValueError("Fill seed lies on ink or in an already painted region.")
        palette[label] = _color(seed["color"])
        area, mark, todo = 0, bytes([label]), [pos]
        while todo:
            pos = todo.pop()
            if cells[pos]:
                continue
            left = cells.rfind(b"\xff", 0, pos)+1
            right = cells.find(b"\xff", pos)
            if not p["allow_open"] and (left % stride == 1 or right % stride == w+1 or pos // stride in (1, h)):
                raise ValueError("Fill touches the frame edge. Close gaps or set allow_open=true.")
            cells[left:right] = mark*(right-left)
            area += right-left
            for step in (-stride, stride):
                end = right+step
                i = cells.find(b"\0", left+step, end)
                while i >= 0:
                    todo.append(i)
                    stop = cells.find(b"\xff", i, end)
                    if stop < 0:
                        break
                    i = cells.find(b"\0", stop+1, end)
        regions.append({**seed, "pixels": area})
    labels = Image.frombytes("L", (stride, h+2), bytes(cells)).crop((1, 1, w+1, h+1))
    # Underpaint a one-pixel strip beneath the ink to avoid white fringes.
    labels = labels.point(lambda n: 0 if n == 255 else n)
    spread = labels.filter(ImageFilter.MaxFilter(3))
    labels.paste(spread, mask=barrier)
    return Image.fromarray(palette[np.asarray(labels)]), regions


def _ink(p, ctx):
    from PIL import Image, ImageFilter

    if p["black"] >= p["paper"]:
        raise ValueError("black must be lower than paper.")
    source = _still(ctx, p["src"])
    paper = Image.new("L", source.size, 255)
    paper.paste(source.convert("L"), mask=source.getchannel("A"))
    if p["noise_filter"]:
        paper = paper.filter(ImageFilter.MedianFilter(3))
    delta = p["paper"]-p["black"]
    mask = paper.point(lambda n: round((p["paper"]-n)*255/delta))
    flats, regions = _flats(mask, p)
    lines = Image.new("RGBA", mask.size, _color(p["ink_color"]))
    lines.putalpha(mask)
    return {"image": _save(ctx, Image.alpha_composite(flats, lines), "paint.png"),
            "lines": _save(ctx, lines, "lines.png"), "flats": _save(ctx, flats, "flats.png"),
            "regions": regions, "width": mask.width, "height": mask.height}


def _onion(p, ctx):
    from PIL import Image, ImageOps, ImageChops

    if not (p.get("before") or p.get("after")):
        raise ValueError("Provide at least one neighboring cel.")
    current = _still(ctx, p["current"])
    ghosts = Image.new("RGBA", current.size)

    def mask(pic):
        alpha = pic.getchannel("A")
        if p["mode"] == "ink":
            alpha = ImageChops.multiply(alpha, ImageOps.invert(pic.convert("L")))
        return alpha

    for side in ("before", "after"):
        for distance, src in reversed(list(enumerate(p.get(side, [])))):
            pic = _still(ctx, src)
            if pic.size != current.size:
                raise ValueError("Onion-skin drawings must have matching dimensions.")
            fade = p["opacity"]*p["falloff"]**distance
            color = Image.new("RGBA", current.size, _color(p[side+"_color"]))
            color.putalpha(mask(pic).point(lambda n: round(n*fade)))
            ghosts.alpha_composite(color)
    if p["mode"] == "ink":
        line = Image.new("RGBA", current.size, "#172235")
        line.putalpha(mask(current))
        current = line
    view = Image.new("RGBA", current.size, _color(p["background"]))
    view.alpha_composite(ghosts)
    view.alpha_composite(current)
    return {"image": _save(ctx, view, "onion.png"), "ghosts": _save(ctx, ghosts, "ghosts.png"),
            "width": view.width, "height": view.height}


def _fit_text(draw, xy, text, font, width, fill):
    if font.getlength(text) > width:
        while text and font.getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    draw.text(xy, text, font=font, fill=fill, anchor="lt")


def _fit_frame(image, size, background):
    from PIL import Image

    ratio = min(size[0]/image.width, size[1]/image.height)
    dims = tuple(max(1, round(length*ratio)) for length in image.size)
    fit = image.resize(dims, Image.Resampling.LANCZOS)
    surface = Image.new("RGBA", size, background)
    surface.alpha_composite(fit, ((size[0]-fit.width)//2, (size[1]-fit.height)//2))
    return surface


def _animatic(p, ctx):
    from PIL import Image, ImageDraw

    size = p["width"], p["height"]
    fps, shots = p["fps"], p["shots"]
    count = p["frame_count"] = sum(item["hold"] for item in shots)
    _limits(size, count, p["png_zip"])
    cols = min(p["columns"], len(shots))
    rows = (len(shots)+cols-1)//cols
    board = Image.new("RGB", (432*cols+32, 338*rows+116), "#f6f4ec")
    draw = ImageDraw.Draw(board)
    ink, accent = "#183737", "#b4472f"
    mono = _font("00", 16, "mono")
    draw.text((32, 24), f"STORYBOARD     /     {fps} FPS     /     {count:04d} FR     /     {count/fps:.2f} S",
              font=mono, fill=accent, anchor="lt")
    _fit_text(draw, (32, 53), p["title"], _font(p["title"], 30, "bold"), board.width-64, ink)
    cuts = []

    def frames():
        start = 0
        for i, shot in enumerate(shots):
            end = start+shot["hold"]
            frame = _fit_frame(_still(ctx, shot["src"]), size, _color(p["background"]))
            x, y = 32 + 432*(i % cols), 110 + 338*(i // cols)
            note = shot.get("note", "")
            code = f"S{i+1:02d}"
            draw.line((x, y, x+400, y), fill=ink, width=2)
            draw.text((x, y+11), code, font=mono, fill=accent, anchor="lt")
            draw.text((x+400, y+11), f"{start:04d}–{end-1:04d}   /   {shot['hold']/fps:.2f} s",
                      font=mono, fill=ink, anchor="rt")
            thumb = _fit_frame(frame, (400, 225), ink)
            board.paste(thumb, (x, y+40))
            if note:
                _fit_text(draw, (x, y+282), note, _font(note, 19), 400, ink)
            cuts.append({"id": code, "src": Path(shot["src"]).name, "start": start, "end": end,
                         "in_ms": _ms(start, fps), "out_ms": _ms(end, fps), "note": note})
            for _ in range(shot["hold"]):
                yield frame, [code]
            start = end

    result = _render(p, ctx, frames(), ["shot"])
    result["cutlist"] = _json(ctx.out("cuts.json"), {"title": p["title"], "fps": fps, "shots": cuts})
    result["board"] = _save(ctx, board, "storyboard.png")
    return result


def _samples(p, ctx, stats):
    """Convert cumulative presentation times to integer exposures without per-frame drift."""
    with _open(ctx, p["src"], movie=True) as film:
        if not getattr(film, "is_animated", False):
            raise ValueError("A timed animation with multiple frames is required.")
        count, elapsed, dropped = 0, 0, 0
        size = film.size
        _limits(size, 2)
        base = 1 if film.info.get("default_image") else 0
        for index in range(base, base+1201):
            try:
                film.seek(index)
            except EOFError:
                break
            if max(film.size) > 4096 or film.size != size or (index-base+1)*film.width*film.height > 520_000_000:
                raise ValueError("Source dimensions change or exceed decode budget.")
            frame = film.convert("RGBA")
            frame.info.clear()
            duration = float(film.info.get("duration", 0))
            if not math.isfinite(duration) or duration < 0:
                raise ValueError("Invalid frame duration.")
            elapsed += duration if duration > 0 else 100
            target = round(elapsed*p["fps"]/1000)
            if target > 600 or target*frame.width*frame.height > 520_000_000:
                raise ValueError("Reduce output FPS to fit 600 frames and 520 megapixels.")
            if target > count:
                yield frame, target-count
                count = target
            else:
                dropped += 1
        else:
            raise ValueError("Too many source frames (maximum 1200).")
        _limits(size, count)
        stats.update(source_ms=round(elapsed, 3), dropped=dropped, **_metrics(size, count, p["fps"]))


def _change(a, b):
    from PIL import ImageChops, ImageStat

    delta = ImageChops.difference(a.convert("RGBa"), b.convert("RGBa"))
    return round(sum(ImageStat.Stat(delta).mean)/(4*255), 8)


def _breakdown(p, ctx):
    from PIL import ImageChops

    stats, cels, changes = {}, [], []
    first = prev = None
    position = 0
    for im, hold in _samples(p, ctx, stats):
        if prev is not None and ImageChops.difference(im, prev).getbbox(alpha_only=False) is None:
            cels[-1]["hold"] += hold
        else:
            if first is None:
                first = im
            filename = f"cel_{len(cels):04d}.png"
            changes.append({"start": position, "file": filename, "change": _change(prev, im) if prev else 0})
            cels.append({"src": _save(ctx, im, filename), "hold": hold})
        prev = im
        position += hold
    for cel, change in zip(cels, changes):
        change["hold"] = cel["hold"]
    report = {**stats, "cels": changes, "seam_change": _change(first, prev)}
    return {**stats, "cels": cels, "report": _json(ctx.out("timing.json"), report)}


def _to_video(p, ctx):
    from PIL import Image

    exe = ctx.tool("ffmpeg")
    target = ctx.out("dailies.mp4")
    stats = {}
    with tempfile.TemporaryFile(dir=ctx.output) as raw:
        for source, hold in _samples(p, ctx, stats):
            w, h = source.width + source.width % 2, source.height + source.height % 2
            image = Image.new("RGB", (w, h), _color(p["matte"])[:3])
            image.paste(source, mask=source.getchannel("A"))
            data = image.tobytes()
            for _ in range(hold):
                raw.write(data)
        raw.seek(0)
        args = [str(exe), "-nostdin", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                "-video_size", f"{w}x{h}", "-framerate", str(p["fps"]), "-i", "pipe:0", "-an",
                "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", str(p["crf"]),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-n", str(target)]
        proc = subprocess.run(args, stdin=raw, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=240,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode or not target.is_file() or not target.stat().st_size:
            raise RuntimeError("H.264 encode failed. A local FFmpeg with libx264 is required.")
    return {**stats, "width": w, "height": h, "video": str(target)}


def run(op: str, p: dict, ctx) -> dict:
    from aiwb.base import WorkError, input_schema, validate

    actions = {"animation.motion": _motion, "animation.exposure": _exposure, "animation.ink": _ink,
               "animation.onion_skin": _onion, "animation.animatic": _animatic,
               "animation.breakdown": _breakdown, "animation.to_video": _to_video}
    if op not in actions:
        raise ValueError("Unknown animation operation.")
    spec = SPECS[op]
    try:
        validate(p, input_schema(spec))
    except WorkError as exc:
        raise ValueError(str(exc)) from exc
    defaults = {name: field["default"] for name, field in spec["inputs"].items() if "default" in field}
    return actions[op]({**defaults, **p}, ctx)
