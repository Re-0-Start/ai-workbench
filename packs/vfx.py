"""Optical light passes, periodic particle volumes and tetrahedral .cube transforms."""
import io
import math
import re
import tempfile
import zipfile
from pathlib import Path

__all__ = ["SPECS", "run"]


def _n(lo, hi, default=None, note="", kind="number"):
    result = {"type": kind, "minimum": lo, "maximum": hi}
    if default is not None:
        result["default"] = default
    if note:
        result["description"] = note
    return result


def _i(lo, hi, default=None, note=""):
    return _n(lo, hi, default, note, "integer")


def _file(note):
    return {"type": "string", "format": "file", "minLength": 1, "maxLength": 2048, "description": note}


def _object(fields, *required):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def _color(default):
    return {"type": "string", "pattern": r"^#[0-9A-Fa-f]{6}$", "default": default}


def _spec(summary, tags, fields, required, outputs, example, movie=False):
    return {"summary": summary, "tags": ["影视特效", "VFX", *tags], "inputs": fields,
            "engine": "NumPy + Pillow" + (" + FFmpeg" if movie else ""),
            "requires": ["py:numpy", "py:PIL"] + (["tool:ffmpeg"] if movie else []),
            "required": list(required), "outputs": outputs, "example": example}


_IMAGE = _file("静态 PNG、JPEG、WebP，按 sRGB 解码")
_MASK = _file("与成片同尺寸的灰度蒙版，乘自身透明度，黑色保护，白色生效")
_SIZE = {"width": _i(64, 4096, note="默认 960，提供底图时沿用原尺寸"),
         "height": _i(64, 4096, note="默认 540，提供底图时沿用原尺寸")}
_FPS = _i(1, 60, 24)
_SRC = {"src": _IMAGE, "mask": _MASK}
_OUTPUT = ["image", "width", "height"]
_LIGHT = [*_OUTPUT, "light", "overlay"]
_MOVIE = ["video", "preview", "width", "height", "frame_count", "duration", "fps", "has_audio", "frames_zip"]
_ZIP = {"type": "boolean", "default": False, "description": "同时保存合成后逐帧无损 RGB PNG 压缩包"}
_BLOOM = {
    "threshold": _n(0, 1, .75, "选取高光的 sRGB 最大通道阈值"),
    "knee": _n(0, .5, .14, "阈值两侧的柔化范围"),
    "strength": _n(0, 6, .85), "radius": _n(.002, .24, .045, "最宽散射层半径占画面短边的比例"),
    "halation": _n(0, 3, .35, "高光边缘的暖色光晕"),
    "streak": _n(0, 3, 0, "水平方向拉丝"),
}
_ORIGIN = {"x": _n(-1, 2, .27, "光源横坐标，0 到 1 为画面左至右"),
           "y": _n(-1, 2, .25, "光源纵坐标，0 到 1 为画面上至下")}
_RAYS = {
    **_ORIGIN, "strength": _n(0, 6, 1.1), "color": _color("#FFE2A8"),
    "reach": _n(.05, 1, .88, "沿像素到光源的连线取样的相对长度"),
    "threshold": _n(0, .99, .65, "从底图提取亮部的 sRGB 阈值，提供 gobo 时忽略"),
    "gobo": _file("同尺寸透光图，白色区域投射光束，黑色区域遮光"),
}
_FLARE = {
    **_ORIGIN, "color": _color("#FFDBA2"), "strength": _n(0, 6, 1),
    "scale": _n(.25, 3, 1), "ghosts": _n(0, 3, .8, "沿光轴排列的彩色鬼影"),
    "streak": _n(0, 3, .65, "横向镜头光条"), "blades": _i(3, 12, 7, "光圈叶片数"),
}
_FIELD = {
    "seed": _i(0, 2**31-1, 25), "phase": _n(0, 1, 0, "一个循环的起始相位，0 与 1 重合"),
    "hot": _color("#FFA65A"), "cool": _color("#409FEA"),
    "trails": _n(0, 3, 1, "带景深与拖尾的双股粒子流"),
    "dust": _n(0, 3, .7, "浮尘"), "bokeh": _n(0, 3, .45, "失焦光斑"),
    "mist": _n(0, 3, .75, "多尺度流雾"), "strength": _n(0, 5, 1.6, "总曝光倍率"),
    "center": _n(0, 1, .52, "粒子流中心高度"), "slope": _n(-1, 1, -.2, "从左至右的相对高差"),
    "blades": _i(3, 12, 7, "失焦光斑的光圈叶片数"),
}
_LOOK = {"lut": _file("UTF-8 的 3D .cube 文件，单边 2 到 65 个采样点"), "mix": _n(0, 1, 1)}
_SHOT = {
    "src": _file("工作区内的短视频，支持 MP4、M4V、MOV、MKV、WebM 和 AVI"),
    "start": _n(0, 14400, 0, "入点，秒"), "end": _n(.001, 14400, note="出点，秒，不含此时刻"),
    "fps": _FPS, "png_zip": _ZIP, "bloom": _object(_BLOOM), "rays": _object(_RAYS),
    "flare": _object(_FLARE), "field": _object(_FIELD), "look": _object(_LOOK, "lut"),
    "mask": _MASK, "mute": {"type": "boolean", "default": False},
}
SPECS = {
    "vfx.bloom": _spec(
        "线性光高光扩散、暖色光晕与横向拉丝 / bloom and halation",
        ["辉光", "泛光", "柔光", "胶片", "高光溢出"], {**_SRC, **_BLOOM}, ["src"], _LIGHT,
        {"src": "night.png", "threshold": .76, "radius": .055, "halation": .6}),
    "vfx.rays": _spec(
        "从亮部或遮光图投射体积光束 / crepuscular light rays",
        ["丁达尔", "耶稣光", "放射光", "体积光", "god rays", "gobo"],
        {**_SRC, **_RAYS}, ["src"], _LIGHT, {"src": "trees.png", "x": .38, "y": -.2}),
    "vfx.flare": _spec(
        "模拟镜头星芒、彩色鬼影和横向光条 / lens flare and ghosts",
        ["眩光", "光斑", "光晕", "变形宽银幕", "anamorphic"],
        {**_SRC, **_FLARE}, ["src"], _LIGHT, {"src": "sky.png", "x": .72, "y": .3, "blades": 6}),
    "vfx.field": _spec(
        "生成或叠加失焦光斑、雾气、浮尘和粒子拖尾 / procedural light field",
        ["散景", "粒子", "烟雾", "光轨", "bokeh", "mist", "粒子特效"],
        {**_SRC, **_SIZE, **_FIELD}, [], _LIGHT, {"width": 960, "height": 540, "seed": 25}),
    "vfx.loop": _spec(
        "渲染可循环的粒子光轨、焦外光斑和雾气动画 / particle overlay loop",
        ["动态光效", "特效素材", "光带", "动画", "循环视频", "trails", "bokeh", "mp4"],
        {**_SRC, **_SIZE, **_FIELD, "fps": _FPS, "frame_count": _i(2, 360, 96), "png_zip": _ZIP,
         "transparent": {"type": "boolean", "default": False,
                         "description": "无底图时另存透明 RGBA PNG 逐帧包，MP4 仍为黑底"}},
        [], _MOVIE, {"width": 640, "height": 360, "frame_count": 72, "fps": 24, "seed": 25}, True),
    "vfx.lut_create": _spec(
        "生成三维调色查找表及色阶对照图 / create 3D .cube LUT",
        ["电影调色", "调色预设", "色彩查找表", "cube", "LUT"],
        {"size": _i(2, 65, 33, "立方体单边的采样数"),
         "look": {"type": "string", "enum": ["copper", "moonlight", "silver", "identity"],
                  "default": "copper"},
         "contrast": _n(.25, 2, 1), "saturation": _n(0, 2, 1),
         "temperature": _n(-1, 1, 0, "负值偏冷，正值偏暖"), "mix": _n(0, 1, 1)},
        [], ["lut", "preview", "size", "look"], {"size": 33, "look": "copper", "saturation": .92}),
    "vfx.lut_apply": _spec(
        "用四面体插值应用三维调色查找表 / tetrahedral 3D LUT",
        ["调色", "套用LUT", "色彩映射", "cube"], {**_SRC, **_LOOK}, ["src", "lut"],
        [*_OUTPUT, "size"], {"src": "plate.png", "lut": "look.cube", "mix": .8}),
    "vfx.shot": _spec(
        "逐帧合成短镜头的光学特效、粒子和调色表 / composite VFX shot",
        ["视频特效", "视频加光", "电影合成", "视频套LUT", "动画后期", "clip"],
        _SHOT, ["src"], _MOVIE, {"src": "clip.mp4", "start": 0, "end": 3,
                                "bloom": {"halation": .45}, "field": {"trails": 0, "mist": .4}}, True),
}

_MAX_IMAGE = 8_400_000
_MAX_FRAME = 2_100_000
_MAX_VIDEO = 210_000_000
_MAX_ARCHIVE = 96_000_000


def _defaults(fields, values):
    return {**{k: v["default"] for k, v in fields.items() if "default" in v}, **values}


def _check_size(size, frames=0, archive=False):
    w, h = size
    if max(size) > 8192 or w*h > _MAX_IMAGE:
        raise ValueError("静帧最大 840 万像素，长边上限 8192 像素")
    if frames:
        if min(size) < 16 or max(size) > 4096 or w % 2 or h % 2 or w*h > _MAX_FRAME:
            raise ValueError("视频画幅需为 16 到 4096 的偶数，单帧最多 210 万像素")
        if frames > 360 or w*h*frames > _MAX_VIDEO or (archive and w*h*frames > _MAX_ARCHIVE):
            raise ValueError("最多 360 帧、2.1 亿视频像素，PNG 包限制 9600 万像素")


def _plate(p, ctx):
    from .visual import _read
    if "src" in p:
        im = _read(ctx, p["src"])
        size = im.size
        if (p.get("width", im.width), p.get("height", im.height)) != size:
            raise ValueError("画幅应与底图相同，或省略宽高")
    else:
        im = None
        size = (p.get("width", 960), p.get("height", 540))
    _check_size(size)
    return im, size


def _matte(p, key, size, ctx):
    import numpy as np
    from .visual import _mask
    if key in p:
        return np.asarray(_mask(ctx, p[key], size, [24_000_000]), np.float32) / 255
    return None


def _tint(value):
    import numpy as np
    from .visual import _linear
    return _linear(np.array(list(bytes.fromhex(value[1:])), np.float32) / 255)


def _ramp(x):
    import numpy as np
    t = np.clip(x, 0, 1)
    return t*t*(3-2*t)


def _resize(plane, size):
    import numpy as np
    from PIL import Image
    if plane.shape == size[::-1]:
        return plane
    return np.asarray(Image.fromarray(plane).resize(size, Image.Resampling.BILINEAR))


def _scatter(plane, sigma, vertical=None):
    """A float Gaussian on a reduced grid. Keep dim emitters through all scales."""
    import numpy as np
    h, w = plane.shape
    sy = sigma if vertical is None else vertical
    sw = max(1, min(w, math.ceil(w*1.25/max(sigma, .1))))
    sh = max(1, min(h, math.ceil(h*1.25/max(sy, .1))))
    field = _resize(plane, (sw, sh))
    for axis, radius in [(0, sy*sh/h), (1, sigma*sw/w)]:
        if radius < .3 or field.shape[axis] == 1:
            continue
        # Bilinear reduction and reconstruction already widen the footprint.
        radius = math.sqrt(max(.2, radius**2 - (.32 if field.shape[axis] < (h, w)[axis] else 0)))
        n = math.ceil(radius*3)
        weights = np.exp(-.5 * (np.arange(-n, n+1, dtype=np.float32)/radius)**2)
        weights /= weights.sum()
        buf = np.pad(field, ((n, n), (0, 0)) if axis == 0 else ((0, 0), (n, n)), mode="edge")
        field = np.zeros_like(field)
        for j, factor in enumerate(weights):
            patch = buf[j:j+sh] if axis == 0 else buf[:, j:j+sw]
            field += patch*factor
    return _resize(field, (w, h))


def _bloom(rgb, alpha, p):
    import numpy as np
    from .visual import _linear
    h, w = rgb.shape[:2]
    radius = max(1.0, min(h, w)*p["radius"])
    peak = rgb.max(axis=2)
    low = max(0., p["threshold"]-p["knee"])
    high = min(1., p["threshold"]+p["knee"])
    low, high = _linear(np.array([low, high], np.float32))
    gate = _ramp((peak-low)/(high-low)) if high > low else (peak >= low).astype(np.float32)
    if alpha is not None:
        gate *= alpha
    emission = peak*gate
    result = np.empty_like(rgb)
    for c in range(3):
        source = rgb[..., c]*gate
        layer = _scatter(source, max(.65, .12*radius))*.45
        layer += _scatter(source, max(.8, radius*.37))*.33
        layer += _scatter(source, radius)*.22
        if p["streak"]:
            layer += _scatter(source, radius*3, max(.58, radius*.05))*p["streak"]
        result[..., c] = layer
    if p["halation"]:
        red = _scatter(emission, max(.8, radius*.21)) + .45*_scatter(emission, max(1, radius*.54))
        red *= p["halation"]*(1-gate)
        result[..., 0] += red
        result[..., 1] += red*.16
        result[..., 2] += red*.035
    return result*p["strength"]


def _rays(rgb, alpha, p, gobo):
    """Integrate towards the emitter in screen space. The gobo is transmittance."""
    import numpy as np
    from PIL import Image
    from .visual import _linear
    h, w = rgb.shape[:2]
    if gobo is None:
        low = float(_linear(np.float32(p["threshold"])))
        luma = rgb[..., 0]*.2126 + rgb[..., 1]*.7152 + rgb[..., 2]*.0722
        gobo = _ramp((luma-low)/(1-low))
        if alpha is not None:
            gobo *= alpha
    scale = min(1, 960/max(w, h))
    sw, sh = max(1, round(w*scale)), max(1, round(h*scale))
    plane = Image.fromarray(_scatter(_resize(gobo, (sw, sh)), max(.65, sw/550)))
    rays = np.zeros((sh, sw), np.float32)
    total = 0.
    for i in range(72):
        t = (i+.5)/72
        weight = math.exp(-1.8*t)
        s = p["reach"]*t
        matrix = (1-s, 0, s*sw*p["x"], 0, 1-s, s*sh*p["y"])
        sample = plane.transform(plane.size, Image.Transform.AFFINE, matrix, Image.Resampling.BILINEAR)
        rays += np.asarray(sample)*weight
        total += weight
    rays = _resize(_scatter(rays, max(.5, sw/750)), (w, h))
    return rays[..., None]*(_tint(p["color"])*(p["strength"]/total))


def _iris(x, y, blades):
    """Rounded polygonal pupil with a softened rim."""
    import numpy as np
    sector = math.tau/blades
    angle = (np.arctan2(y, x) + sector*.45) % sector - sector*.5
    return np.sqrt(x*x+y*y)*(.32+.68*np.cos(angle)/math.cos(sector*.5))


def _flare(size, p):
    import numpy as np
    w, h = size
    unit = min(w, h)*p["scale"]
    sx, sy = p["x"]*w, p["y"]*h
    tint = _tint(p["color"])
    result = np.empty((h, w, 3), np.float32)
    u = (np.arange(w, dtype=np.float32)[None, :]+.5-sx)/unit
    for row in range(0, h, 256):
        v = (np.arange(row, min(h, row+256), dtype=np.float32)[:, None]+.5-sy)/unit
        r2 = u*u+v*v
        dist = np.sqrt(r2)
        angle = np.arctan2(v, u)
        blades = p["blades"]
        stars = blades if blades % 2 else blades//2
        d = dist*np.sin(stars*angle+.46)/stars
        spikes = np.exp(-(d/(.001+dist*.017))**2 - dist*13)
        streak = np.exp(-np.abs(u)*3.7)*(np.exp(-np.abs(v)*210) + .4*np.exp(-np.abs(v)*630))
        core = 7*np.exp(-r2/.00015) + .84/(1+r2/.00066) + .082*np.exp(-r2/.064)
        patch = (core + .67*spikes)[..., None]*tint
        patch += (streak*p["streak"])[..., None]*np.array([.59, .72, 1.0], np.float32)
        result[row:row+len(v)] = patch
    # Each reflection is at a signed distance along the source-to-centre axis.
    if p["ghosts"]:
        for f, extent, gain, hue in [
            (.31, .029, .08, "#FE9653"), (.57, .074, .035, "#8EECC8"),
            (.66, .021, .072, "#6BCCFF"), (.90, .011, .1, "#FFFABA"),
            (1.15, .033, .033, "#92FFE5"), (1.48, .053, .055, "#FF9F5D"),
            (1.59, .021, .068, "#91D4FF"), (1.84, .128, .035, "#67C7FF"),
            (2.07, .17, .026, "#F6AB6F"),
        ]:
            cx, cy = sx+f*(w*.5-sx), sy+f*(h*.5-sy)
            radius = max(.8, extent*unit)
            left, right = max(0, int(cx-radius*1.3)), min(w, math.ceil(cx+radius*1.3))
            top, bottom = max(0, int(cy-radius*1.3)), min(h, math.ceil(cy+radius*1.3))
            if left >= right or top >= bottom:
                continue
            x = (np.arange(left, right, dtype=np.float32)[None, :]+.5-cx)/radius
            y = (np.arange(top, bottom, dtype=np.float32)[:, None]+.5-cy)/radius
            iris = _iris(x, y, p["blades"])
            color = _tint(hue)
            edge = max(.035, .7/radius)
            for c in range(3):
                r = iris + (c-1)*.022
                glint = .9*np.exp(-((r-.96)/edge)**2)
                disc = _ramp((1.04-r)/max(.15, edge))*(.43+.46*r**2)
                result[top:bottom, left:right, c] += gain*color[c]*p["ghosts"]*(disc+glint)
    return result*p["strength"]


def _splat(shape, x, y, intensity):
    """Subpixel deposition of projected point energy. Inputs in pixel space."""
    import numpy as np
    h, w = shape
    plane = np.zeros(shape, np.float32)
    xx, yy, power = np.broadcast_arrays(x, y, intensity)
    chosen = (xx > -1) & (xx < w) & (yy > -1) & (yy < h)
    xx, yy, power = xx[chosen], yy[chosen], power[chosen]
    u, v = np.floor(xx).astype(np.int32), np.floor(yy).astype(np.int32)
    xfrac, yfrac = xx-u, yy-v
    for dx, dy, weight in [(0, 0, (1-xfrac)*(1-yfrac)), (1, 0, xfrac*(1-yfrac)),
                           (0, 1, (1-xfrac)*yfrac), (1, 1, xfrac*yfrac)]:
        valid = (u+dx >= 0) & (u+dx < w) & (v+dy >= 0) & (v+dy < h)
        np.add.at(plane, (v[valid]+dy, u[valid]+dx), (weight*power)[valid])
    return plane


def _mist(shape, rng, angle, p, warm, cold):
    import numpy as np
    from PIL import Image
    h, w = shape
    s = min(1, 480/max(w, h))
    a, b = max(1, int(w*s)), max(1, int(h*s))
    field = np.zeros((b, a), np.float32)
    for i, level in enumerate([4, 9, 18, 34, 66, 132]):
        n = max(2, round(level*a/max(a, b)))
        m = max(2, round(1.7*level*b/max(a, b)))
        phase = angle+rng.uniform(0, math.tau)
        u = 3+math.cos(phase)*(1+.15*i)
        v = 3+math.sin(phase)*(.7+.12*i)
        grid = rng.standard_normal((m+6, n+6), np.float32)
        view = Image.fromarray(grid).resize((a, b), Image.Resampling.BICUBIC, box=(u, v, u+n, v+m))
        field += np.asarray(view)*(.62**i)
    x = (np.arange(a, dtype=np.float32)[None, :]+.5)/a-.5
    y = (np.arange(b, dtype=np.float32)[:, None]+.5)/b-p["center"]-p["slope"]*x
    y += field*.028 + .11*np.sin(angle-5*x)
    density = np.exp(-2.6*y*y - 1.6*x*x + .48*field - 4.46)
    blend = _ramp(.41-.82*x + .12*np.cos(angle+6*y))
    hot = _resize(density*blend, (w, h))
    cool = _resize(density*(1-blend), (w, h))
    return hot[..., None]*warm + cool[..., None]*cold


def _bokeh(scene, rng, angle, p, warm, cold):
    """Seeded defocused emitters with pupil clipping near the image corners."""
    import numpy as np
    h, w = scene.shape[:2]
    for i in range(46):
        offset = rng.uniform(0, math.tau)
        t = angle + offset
        depth = .5+.5*math.sin(t+rng.uniform(0, math.tau))
        x = rng.uniform(-.05, 1.05)+.046*math.cos(t)
        y = rng.uniform(-.06, 1.06)+.078*math.sin(t) + .012*math.cos(t*2)
        size = rng.uniform(.011, .062)*min(w, h)*(.65+.7*depth)
        tint = warm if rng.random() < .56 else cold
        intensity = rng.uniform(.0025, .045)*(.34+.66*math.cos(1.5*t)**2)*p["bokeh"]
        radius = max(1.2, size)
        cx, cy = w*x, h*y
        left, right = max(0, int(cx-radius*1.5)), min(w, math.ceil(cx+radius*1.5))
        top, bottom = max(0, int(cy-radius*1.5)), min(h, math.ceil(cy+radius*1.5))
        if left >= right or top >= bottom:
            continue
        u = (np.arange(left, right, dtype=np.float32)[None, :]+.5-cx)/radius
        v = (np.arange(top, bottom, dtype=np.float32)[:, None]+.5-cy)/radius
        iris = _iris(u*1.06, v, p["blades"])
        falloff = np.sqrt((u+.78*(x-.5))**2 + (v+.78*(y-.5))**2)
        r = np.maximum(iris, falloff-.13)
        soft = .09+1/radius + .11*depth
        light = _ramp((1+soft*.5-r)/soft)*(.64+.23*r*r)
        light += .37*np.exp(-((r-.91)/soft)**2)
        scene[top:bottom, left:right] += light[..., None]*(tint*intensity)


def _dust(shape, rng, angle):
    import numpy as np
    h, w = shape
    z = max(.45, min(h, w)/540)
    count = 560
    phi = rng.uniform(0, math.tau, count)
    depth = rng.uniform(.2, 1, count)
    dx = .041*np.cos(angle+phi) + .008*np.sin(angle*2+phi)
    dy = .055*np.sin(angle+phi) + .018*np.cos(angle*2-phi)
    x = (rng.uniform(-.075, 1.075, count)+dx*depth)*w
    y = (rng.uniform(-.075, 1.075, count)+dy*depth)*h
    sparkle = (.85+.15*np.sin(angle*2+phi))**8
    value = np.exp(rng.uniform(-3.2, 1.65, count))*sparkle*(z**1.45)
    focus = _ramp((depth-.32+.07*np.sin(angle+phi))*2.2)
    sharp = _splat((h, w), x, y, value*focus)
    soft = _splat((h, w), x, y, value*(1-focus))
    return _scatter(sharp, max(.44, .62*z)) + _scatter(soft, max(.95, 2.35*z))


def _trails(shape, rng, turn, stream, p):
    """A moving braid in depth, plus particles sampled along their past trajectories."""
    import numpy as np
    h, w = shape
    angle = turn*math.tau
    unit = max(.42, min(w, h)/540)
    direction = stream*math.pi

    def project(u, t, radius, phase):
        # Flow along the long axis with a slower precessing cross section.
        a = u*6.8-t+direction
        bend = .39*np.sin(4.5*u+t+phase*.7)
        twist = a+phase+bend
        z = radius*np.cos(twist)
        perspective = 1/(1+.19*z)
        centerline = p["center"] + p["slope"]*u + .055*np.sin(5.7*u+t)
        y = centerline + (.195+.033*np.cos(8*u-t))*radius*np.sin(twist)*perspective
        x = u+.5+.032*z
        return x*w, y*h, z

    # A fan of fine luminous filaments. Vary speed along the length of each.
    n = 27
    u = np.linspace(-.56, .56, math.ceil(w*2.5), dtype=np.float32)[None, :]
    v = np.linspace(-1, 1, n, dtype=np.float32)[:, None]
    phase = .48*v + rng.normal(0, .055, (n, 1)).astype(np.float32)
    phase = phase + .14*np.sin(11*u-angle+v*3.2) + .06*np.sin(v*6.7+angle+18*u)
    radius = .94+.15*v + .1*np.sin(angle+8*u-4*v)
    x, y, depth = project(u, angle, radius, phase)
    pulse = .53+.47*np.sin(10*u-2*angle+rng.uniform(0, math.tau, (n, 1)))
    burst = np.exp(15*(np.cos(6.9*u-angle+.87+direction)-1))
    power = rng.uniform(.008, .063, (n, 1))*(.16+pulse**1.8)*unit*(1-.31*depth)
    power *= .86+2.5*burst
    path = _splat(shape, x-.5, y-.5, power)

    count = 1450
    origin = rng.random((count, 1))
    phase = rng.normal(0, .37, (count, 1))
    radius = .91 + rng.normal(0, .21, (count, 1))
    phi = rng.uniform(0, math.tau, (count, 1))
    # Constant shutter length in cycle units. Integer turns keep every
    # particle's path periodic. Wrap points are beyond the projected frame.
    lag = np.linspace(0, 1, 17, dtype=np.float32)[None, :]
    past = turn-lag*rng.uniform(.0007, .014, (count, 1))
    t = past*math.tau
    u = ((origin + past + .034*np.sin(t+phi)) % 1 - .5)*1.42
    x, y, depth = project(u, t, radius, phase+.07*np.cos(phi+2*t))
    pulse = (.63+.37*np.cos(phi+t*3))**4
    weight = np.exp(rng.uniform(-3, 2.8, (count, 1)))*pulse*(.85-.35*depth)
    weight *= (.14+.86*(1-lag)**2)*(unit**1.4)/6
    weight *= .9+1.9*np.exp(15*(np.cos(6.9*u-t+.87+direction)-1))
    dots = _splat(shape, x-.5, y-.5, weight)
    energy = path+dots
    fine = _scatter(energy, max(.39, unit*.61))
    glow = _scatter(energy, max(1.1, unit*2.8))
    bloom = _scatter(energy, max(3, unit*17))
    return fine*2.4 + glow*.86 + bloom*1.12


def _field(size, p, offset=0):
    import numpy as np
    turn = (p["phase"]+offset) % 1
    angle = math.tau*turn
    warm, cold = _tint(p["hot"]), _tint(p["cool"])
    w, h = size
    scene = np.zeros((h, w, 3), np.float32)
    if not p["strength"]:
        return scene
    # Isolate the random streams so enabling dust never relocates the bokeh.
    seeds = np.random.SeedSequence(p["seed"]).spawn(6)
    if p["mist"]:
        scene += _mist((h, w), np.random.default_rng(seeds[0]), angle, p, warm, cold)*p["mist"]
    if p["bokeh"]:
        _bokeh(scene, np.random.default_rng(seeds[1]), angle, p, warm, cold)
    for channel, color in enumerate((warm, cold)):
        if p["dust"]:
            specks = _dust((h, w), np.random.default_rng(seeds[2+channel]), angle)
            scene += specks[..., None]*(color*p["dust"])
        if p["trails"]:
            lights = _trails((h, w), np.random.default_rng(seeds[4+channel]), turn, channel, p)
            scene += lights[..., None]*(color*p["trails"])
    return scene*p["strength"]


def _linear_rgb(im):
    import numpy as np
    from .visual import _linear
    lookup = _linear(np.arange(256, dtype=np.float32)/255)
    return lookup[np.asarray(im)[..., :3]]


def _render_light(kind, size, p, rgb, alpha, gobo=None, offset=0):
    import numpy as np
    if kind == "bloom":
        glow = _bloom(rgb, alpha, p)
    elif kind == "rays":
        glow = _rays(rgb, alpha, p, gobo)
    elif kind == "flare":
        glow = _flare(size, p)
    else:
        glow = _field(size, p, offset)
    # Compress only generated energy. Black is an exact identity on the plate.
    np.negative(glow, out=glow)
    np.expm1(glow, out=glow)
    np.negative(glow, out=glow)
    return glow


def _encode_rgb(rgb):
    import numpy as np
    from PIL import Image
    from .visual import _srgb, _u8
    out = np.empty(rgb.shape, np.uint8)
    for channel in range(3):
        out[..., channel] = _u8(_srgb(rgb[..., channel])*255)
    return Image.fromarray(out)


def _overlay(im):
    """Straight alpha for conventional sRGB compositors, preserving RGB over black."""
    import numpy as np
    from PIL import Image
    from .visual import _tiles, _u8
    out = Image.new("RGBA", im.size)
    for box in _tiles(im.size):
        colors = np.asarray(im.crop(box))
        a = colors.max(axis=-1, keepdims=True)
        normalized = _u8(colors.astype(np.float32)*255/np.maximum(1, a))
        out.paste(Image.fromarray(np.concatenate([normalized, a], axis=2)), box)
    return out


def _light_image(kind, p, ctx):
    import numpy as np
    from PIL import Image
    from .visual import _save, _u8
    im, size = _plate(p, ctx)
    mask = _matte(p, "mask", size, ctx)
    gobo = _matte(p, "gobo", size, ctx)
    alpha = rgb = None
    if im is not None:
        rgb = _linear_rgb(im)
        alpha = np.asarray(im.getchannel("A"), np.float32)/255
    light = _render_light(kind, size, p, rgb, alpha, gobo)
    if mask is not None:
        light *= mask[..., None]
    encoded = _encode_rgb(light)
    path = _save(ctx, encoded, "light.png")
    overlay = _save(ctx, _overlay(encoded), "overlay.png")
    image = path
    if im is not None:
        # Screen in premultiplied linear RGB. Extend coverage only under light,
        # leaving hidden colour bytes untouched where there is no emission.
        m = light.max(axis=2)
        a = alpha+(1-alpha)*m
        for c in range(3):
            layer = rgb[..., c]*alpha
            layer += (1-layer)*light[..., c]
            np.divide(layer, a, out=rgb[..., c], where=a > 0)
        composited = _encode_rgb(rgb)
        composited.putalpha(Image.fromarray(_u8(a*255)))
        image = _save(ctx, composited, "composite.png")
    return {"image": image, "light": path, "overlay": overlay, "width": size[0], "height": size[1]}


def _look_curve(rgb, p):
    import numpy as np
    luma = (rgb*np.array([.2126, .7152, .0722], np.float32)).sum(axis=-1, keepdims=True)
    sat, toe, slope = {
        "identity": (1, (0, 0, 0), 0),
        "copper": (.94, (.016, .042, .057), .39),
        "moonlight": (.82, (.009, .025, .072), .29),
        "silver": (0, (.014, .014, .014), .53),
    }[p["look"]]
    value = luma + (rgb-luma)*(sat*p["saturation"])
    value = np.clip((value-.5)*p["contrast"]+.5, 0, 1)
    value += slope*value*(.5-value)*(value-1)*2
    value += np.array(toe, np.float32)*(1-luma)**2
    amt = 4*luma*(1-luma)
    if p["look"] == "copper":
        shadow = np.array([-.061, .017, .051], np.float32)
        warm = np.array([.098, .007, -.115], np.float32)
        value += (shadow+(warm-shadow)*_ramp((luma-.2)/.58))*amt
    elif p["look"] == "moonlight":
        value += (np.array([-.086, .004, .094], np.float32)
                  + luma*np.array([.055, .034, -.065], np.float32))*amt
    value += amt*np.array([.11, .009, -.13], np.float32)*p["temperature"]
    return rgb+(np.clip(value, 0, 1)-rgb)*p["mix"]


def _create_lut(p, ctx):
    import numpy as np
    from PIL import Image
    from .visual import _save, _u8
    size, look = p["size"], p["look"]
    axis = np.linspace(0, 1, size, dtype=np.float32)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    table = _look_curve(np.column_stack([r.ravel(), g.ravel(), b.ravel()]), p)
    target = ctx.out("look.cube")
    with target.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(f'TITLE "AIWB {look}"\nLUT_3D_SIZE {size}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        np.savetxt(stream, table, fmt="%.8f")
    # Original gradients directly above the corresponding transformed ones.
    colors = np.array([[1, 1, 1], [1, .67, .47], [.29, .83, .68], [.4, .59, 1],
                       [.85, .49, .76], [1, .9, .34]], np.float32)
    strip = np.linspace(0, 2, 736, dtype=np.float32)[None, :, None]
    gradients = colors[:, None, :]*np.minimum(strip, 1)
    gradients += (1-colors[:, None, :])*np.maximum(strip-1, 0)
    pair = np.stack([gradients, _lookup(gradients, (size, table, np.zeros(3, np.float32),
                                                   np.ones(3, np.float32)))], axis=1)
    chart = Image.new("RGB", (768, 16+len(colors)*54), "#10151D")
    for j, rows in enumerate(pair):
        chart.paste(Image.fromarray(_u8(np.repeat(rows, 21, axis=0)*255)), (16, 16+j*54))
    preview = _save(ctx, chart, "swatches.png")
    return {"lut": str(target), "preview": preview, "size": size, "look": look}


def _read_lut(ctx, filename):
    """Strict, bounded 3D-only Cube reader. Ignore metadata and comments."""
    import numpy as np
    path = ctx.file(filename)
    if path.suffix.lower() != ".cube" or path.stat().st_size > 16*1024**2:
        raise ValueError("只接受至多 16 MiB 的 .cube 文件")
    size, count = 0, 0
    header = set()
    lo, hi = [0.]*3, [1.]*3

    def triple(parts):
        if len(parts) != 3 or any(len(s) > 40 or not re.fullmatch(
                r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", s) for s in parts):
            raise ValueError("LUT 表格每行应为三个十进制数")
        seq = list(map(float, parts))
        if not all(-16 <= v <= 16 for v in seq):
            raise ValueError("LUT 数值须在 -16 到 16 之间且有限")
        return seq

    with path.open("r", encoding="utf-8-sig") as reader:
        for raw in reader:
            if len(raw) > 1024:
                raise ValueError("LUT 单行超过 1024 字符")
            line = raw.strip()
            if line.startswith("TITLE"):
                line = re.sub(r'("\s*)#.*$', r'\1', line).strip()
            else:
                line = line.partition("#")[0].strip()
            if not line:
                continue
            key, *rest = line.split()
            if key in ("TITLE", "DOMAIN_MIN", "DOMAIN_MAX", "LUT_3D_SIZE"):
                if count or key in header:
                    raise ValueError("LUT 头字段重复或位置错误")
                header.add(key)
                if key == "TITLE":
                    if not re.fullmatch(r'TITLE\s+"[^"]*"', line):
                        raise ValueError("LUT 标题应使用双引号")
                elif key == "DOMAIN_MIN":
                    lo = triple(rest)
                elif key == "DOMAIN_MAX":
                    hi = triple(rest)
                else:
                    if len(rest) != 1 or not re.fullmatch("[0-9]{1,2}", rest[0]) or not 2 <= int(rest[0]) <= 65:
                        raise ValueError("LUT_3D_SIZE 须为 2 到 65")
                    size = int(rest[0])
                    table = np.empty((size**3, 3), np.float32)
                continue
            if not size or count >= size**3:
                raise ValueError("请提供单个 3D LUT，且采样行数应为边长的三次方")
            table[count] = triple([key, *rest])
            count += 1
    low = np.array(lo, np.float32)
    high = np.array(hi, np.float32)
    if not size or count != size**3 or np.any(high-low < 1e-6):
        raise ValueError("LUT 采样数不足或输入范围无效")
    return size, table, low, high


def _lookup(rgb, cube):
    """Tetrahedral interpolation, red fastest. Four barycentric weights per pixel."""
    import numpy as np
    size, table, lo, hi = cube
    q = np.clip((rgb-lo)/(hi-lo), 0, 1)*(size-1)
    base = np.minimum(q.astype(np.int32), size-2)
    frac = q-base.astype(np.float32)
    low = base[..., 0]+size*(base[..., 1]+size*base[..., 2])
    high = low + (size*size + size + 1)
    strides = np.array([1, size, size*size], np.int32)
    up = low + strides[frac.argmax(axis=-1)]
    down = high - strides[frac.argmin(axis=-1)]
    a = frac.max(axis=-1, keepdims=True)
    c = frac.min(axis=-1, keepdims=True)
    b = frac.sum(axis=-1, keepdims=True)-a-c
    return table[low]*(1-a)+table[up]*(a-b)+table[down]*(b-c)+table[high]*c


def _grade(im, cube, mix, mask):
    import numpy as np
    from PIL import Image
    from .visual import _tiles, _u8
    if mix == 0:
        return im.copy()
    output = Image.new(im.mode, im.size)
    for box in _tiles(im.size):
        if mask is not None and not np.any(mask[box[1]:box[3]]):
            output.paste(im.crop(box), box)
            continue
        patch = np.array(im.crop(box))
        rgb = patch[..., :3].astype(np.float32)/255
        amount = mix if mask is None else mask[box[1]:box[3], :, None]*mix
        rgb += (_lookup(rgb, cube)-rgb)*amount
        patch[..., :3] = _u8(rgb*255)
        output.paste(Image.fromarray(patch), box)
    return output


def _apply_lut(p, ctx):
    from .visual import _result
    cube = _read_lut(ctx, p["lut"])
    im, size = _plate(p, ctx)
    image = _grade(im, cube, p["mix"], _matte(p, "mask", size, ctx))
    return _result(ctx, image, "graded.png", size=cube[0])


def _frames(ctx, p, size, count, raw, *, plate=None, shot=False):
    import numpy as np
    from PIL import Image
    from .visual import _save
    w, h = size
    mask = _matte(p, "mask", size, ctx)
    look = p.get("look")
    cube = _read_lut(ctx, look["lut"]) if look else None
    layers = [(key, p[key]) for key in ("bloom", "rays", "flare", "field") if key in p]
    gobo = _matte(p.get("rays", {}), "gobo", size, ctx)
    if not shot:
        layers = [("field", p)]
    # The movie is opaque. Flatten a transparent plate against linear black.
    background = None
    if plate is not None:
        background = _linear_rgb(plate)
        background *= np.asarray(plate.getchannel("A"), np.float32)[..., None]/255
    archive_path = ctx.out("frames.zip") if p["png_zip"] else None
    archive = zipfile.ZipFile(archive_path, "x") if archive_path else None
    try:
        for i in range(count):
            pos = i*3*w*h
            if shot:
                raw.seek(pos)
                source = Image.frombytes("RGB", size, raw.read(3*w*h))
                rgb = _linear_rgb(source) if layers else None
            else:
                rgb = background.copy() if background is not None else None
            for key, config in layers:
                light = _render_light(key, size, config, rgb, None, gobo, i/count)
                if mask is not None:
                    light *= mask[..., None]
                if rgb is None:
                    rgb = light
                else:
                    rgb += (1-rgb)*light
            image = _encode_rgb(rgb) if layers else source
            if cube is not None:
                image = _grade(image, cube, look["mix"], mask)
            if i == 0:
                preview = _save(ctx, image, "preview.png")
            if archive:
                buffer = io.BytesIO()
                frame = _overlay(image) if p.get("transparent") else image
                frame.save(buffer, "PNG", compress_level=2)
                archive.writestr(f"frame_{i:04d}.png", buffer.getvalue())
            raw.seek(pos)
            raw.write(image.tobytes())
    finally:
        if archive:
            archive.close()
    return preview, str(archive_path) if archive_path else ""


def _movie(p, ctx, shot):
    from . import video
    plate = None
    audio = False
    fps = p["fps"]
    if shot:
        if not any(k in p for k in ("bloom", "rays", "flare", "field", "look")):
            raise ValueError("短镜头至少指定一组光效或调色参数")
        src = video._local(ctx, p["src"])
        info = video._probe(ctx, src)
        start, end = video._span(p, info)
        size = info["display_width"], info["display_height"]
        count = max(1, round((end-start)*fps))
        if end-start > 12 or count < 2:
            raise ValueError("镜头时长上限 12 秒，所选帧率下至少要有两帧")
        audio = info["has_audio"] and not p["mute"]
    else:
        if p["transparent"]:
            if "src" in p:
                raise ValueError("透明光效序列应省略底图")
            p["png_zip"] = True
        plate, size = _plate(p, ctx)
        count = p["frame_count"]
    _check_size(size, count, p["png_zip"])
    w, h = size
    with tempfile.TemporaryDirectory(dir=ctx.output) as scratch:
        raw = Path(scratch)/"frames.raw"
        if shot:
            # A single bounded buffer of decoded RGB. Read and replace one frame
            # at a time. No user-supplied text is accepted as a filter or command.
            filters = [f"scale={w}:{h}:flags=lanczos", "setsar=1", f"fps={fps}"]
            video._call(ctx, ["-xerror", *video._input(src, start, end-start),
                              "-map", "0:V:0", "-an", "-vf", ",".join(filters),
                              "-frames:v", str(count), "-pix_fmt", "rgb24", "-threads:v", "2",
                              "-fs", str(3*w*h*count+1), "-f", "rawvideo", str(raw)], timeout=240)
            actual, extra = divmod(raw.stat().st_size, 3*w*h)
            if extra or not 2 <= actual <= count:
                raise ValueError("无法按选定帧率解码出完整镜头")
            count = actual
        with raw.open("r+b" if shot else "x+b") as stream:
            preview, archive = _frames(ctx, p, size, count, stream, plate=plate, shot=shot)
        args = ["-protocol_whitelist", "file", "-f", "rawvideo", "-pixel_format", "rgb24",
                "-video_size", f"{w}x{h}", "-framerate", str(fps), "-i", str(raw)]
        if audio:
            args += [*video._input(src, start, count/fps), "-map", "0:v:0", "-map", "1:a:0"]
        else:
            args += ["-map", "0:v:0"]
        rendered = video._encode(ctx, args, audio, duration=count/fps)
    if (rendered["width"], rendered["height"]) != size or abs(rendered["duration"]-count/fps) > .06:
        raise RuntimeError("输出画幅或时长与渲染请求不符")
    return {**rendered, "frame_count": count, "preview": preview, "frames_zip": archive}


def run(op: str, p: dict, ctx) -> dict:
    from aiwb.base import WorkError, input_schema, validate
    if op not in SPECS:
        raise ValueError("未知的特效操作")
    spec = SPECS[op]
    try:
        validate(p, input_schema(spec))
    except WorkError as exc:
        raise ValueError(str(exc)) from exc
    p = _defaults(spec["inputs"], p)
    if op == "vfx.lut_create":
        return _create_lut(p, ctx)
    if op == "vfx.lut_apply":
        return _apply_lut(p, ctx)
    if op in ("vfx.shot", "vfx.loop"):
        for key, schema in spec["inputs"].items():
            if key in p and schema["type"] == "object":
                p[key] = _defaults(schema["properties"], p[key])
        return _movie(p, ctx, op == "vfx.shot")
    return _light_image(op.split(".")[1], p, ctx)
