"""Procedural botanical plates. Geometry and palettes are generated locally."""

from math import cos, sin, pi, tau, sqrt
import random
import struct
import subprocess

_FLOWER = {
    "size": {"type": "integer", "default": 768, "minimum": 256, "maximum": 1600,
             "description": "方形画面边长，像素"},
    "petals": {"type": "integer", "default": 8, "minimum": 5, "maximum": 16,
               "description": "一圈花瓣的片数"},
    "seed": {"type": "integer", "default": 42, "minimum": 0, "maximum": 100000,
             "description": "固定构图细节的随机种子"},
}
SPECS = {
    "flower.vector": {
        "summary": "绘制分层矢量波斯菊版画 / layered SVG cosmos flower portrait",
        "engine": "Inkscape",
        "tags": ["画一朵花", "波斯菊", "格桑花", "矢量插画", "植物", "SVG", "花卉", "botanical"],
        "inputs": _FLOWER, "required": [], "outputs": ["image", "vector"],
        "requires": ["tool:inkscape"], "example": {"size": 768, "petals": 8, "seed": 42},
    },
    "flower.paint": {
        "summary": "绘制纸纹水彩波斯菊 / procedural watercolour cosmos flower painting",
        "engine": "Pillow + NumPy",
        "tags": ["画一朵花", "波斯菊", "水彩", "绘画", "花卉", "插图", "watercolor", "botanical"],
        "inputs": _FLOWER, "required": [], "outputs": ["image"],
        "requires": ["py:PIL", "py:numpy"], "example": {"size": 768, "petals": 8, "seed": 42},
    },
    "pattern.botanical": {
        "summary": "生成可无缝平铺的植物印花 / seamless botanical repeat tile in SVG and PNG",
        "engine": "Inkscape",
        "tags": ["无缝纹样", "印花", "连续图案", "花卉", "壁纸", "织物", "pattern", "tile", "SVG"],
        "inputs": {
            "size": _FLOWER["size"], "seed": _FLOWER["seed"],
            "palette": {"type": "string", "default": "midnight",
                        "enum": ["midnight", "linen", "jade"],
                        "description": "底色与印花配色，深蓝、亚麻白或翡翠绿"},
        },
        "required": [], "outputs": ["image", "vector"], "requires": ["tool:inkscape"],
        "example": {"size": 768, "seed": 42, "palette": "midnight"},
    },
}


def run(op: str, p: dict, ctx) -> dict:
    if op not in SPECS or p.keys() - SPECS[op]["inputs"].keys():
        raise ValueError("Unknown botanical operation or input")
    args = {}
    for key, spec in SPECS[op]["inputs"].items():
        value = p.get(key, spec["default"])
        if spec["type"] == "integer":
            if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
                raise ValueError(f"{key} must be an integer in {spec['minimum']}..{spec['maximum']}")
        elif value not in spec["enum"]:
            raise ValueError(f"Unknown {key}")
        args[key] = value
    if op == "flower.paint":
        image = ctx.out("cosmos-paint.png")
        _watercolour(**args).save(image, format="PNG")
        return {"image": str(image)}
    tool = ctx.tool("inkscape")
    stem = "cosmos-vector" if op == "flower.vector" else "botanical-repeat"
    source = _portrait_svg(**args) if op == "flower.vector" else _tile_svg(**args)
    svg, image = ctx.out(stem + ".svg"), ctx.out(stem + ".png")
    svg.write_text(source, encoding="utf-8", newline="\n")
    size = args["size"]
    command = [
        str(tool), str(svg), "--export-area-page", "--export-type=png",
        f"--export-width={size}", f"--export-height={size}", f"--export-filename={image}",
    ]
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, timeout=90,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode:
        info = proc.stderr.decode("utf8", "replace").strip()[-400:]
        raise RuntimeError(f"Inkscape PNG export failed ({proc.returncode}) {info}")
    header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", size, size)
    if not image.is_file() or not 67 <= image.stat().st_size <= 25_000_000:
        raise RuntimeError("Inkscape did not create a valid PNG")
    with image.open("rb") as output:
        if output.read(len(header)) != header:
            raise RuntimeError("Inkscape PNG size or format mismatch")
        output.seek(-12, 2)
        if output.read() != b"\0\0\0\0IEND\xaeB\x60\x82":
            raise RuntimeError("Inkscape PNG export incomplete")
    return {"image": str(image), "vector": str(svg)}


def _svg(size, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            f'width="{size}" height="{size}" viewBox="0 0 1000 1000">\n<title>{title}</title>')


def _layer(name):
    return f'<g inkscape:groupmode="layer" inkscape:label="{name}">'


def _path(d, fill, opacity=1, edge="none", width=1):
    stroke = "" if edge == "none" else f' stroke="{edge}" stroke-width="{width:.2f}"'
    alpha = "" if opacity == 1 else f' opacity="{opacity:.3f}"'
    return f'<path d="{d}" fill="{fill}"{alpha}{stroke}/>'


def _dot(x, y, r, fill, opacity=1):
    return (f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" '
            f'fill="{fill}" opacity="{opacity:.3f}"/>')


def _stops(colours):
    return "".join(f'<stop offset="{p}%" stop-color="{c}"/>' for p, c in colours)


def _gradient(name, colours):
    return (f'<linearGradient id="{name}" x1="0" x2="0.15" y1="0" y2="1">'
            + _stops(colours) + '</linearGradient>')


def _curve(a, b, c, d, t):
    s = 1 - t
    return tuple(s**3 * x + 3 * t * s*s * y + 3 * t*t * s * z + t**3 * w
                 for x, y, z, w in zip(a, b, c, d))


def _xy(p):
    return f"{p[0]:.2f},{p[1]:.2f}"


def _leaf(base, end, bend, width, rng):
    """A curved blade with a lighter half, fine rim and a tapered midrib."""
    x, y = base
    dx, dy = end[0] - x, end[1] - y
    length = max(1, (dx**2 + dy**2)**.5)
    def at(t, n):
        return _xy((x+t*dx-dy*n/length, y+t*dy+dx*n/length))
    b = _xy(base)
    e = _xy(end)
    c1, c2 = bend, bend * rng.uniform(.58, 1.32)
    blade = (f"M{b} C{at(.4, c1+width*.48)} {at(.61, c2+width)} {e}"
             f" C{at(.65, c2-width*.8)} {at(.32, c1-width*.68)} {b}Z")
    light = (f"M{b} C{at(.4, c1+width*.48)} {at(.61, c2+width)} {e}"
             f" C{at(.69, c2)} {at(.34, c1)} {b}Z")
    vein = (f"M{b} C{at(.34, c1+.7)} {at(.69, c2+.2)} {e}"
            f" C{at(.69, c2)} {at(.34, c1-1.8)} {at(0, -1)}Z")
    return (_path(blade, rng.choice(["#425039", "#4d5c36", "#576332", "#66713e"]))
            + _path(light, rng.choice(["#acac5c", "#979b52", "#859453", "#b3af6f"]), .86)
            + _path(vein, "#e2ca7e", .78))


def _spray(points, rng, pairs=5):
    pieces = []
    for i in range(pairs):
        for side in (1, -1):
            t = .1 + .68 * (i + rng.uniform(-.1, .3)) / pairs
            x, y = _curve(*points, t)
            u, v = _curve(*points, t+.06)
            angle = rng.uniform(.42, .90) * side
            length = (1-.5*t) * rng.uniform(92, 172) * (1 if pairs > 3 else .81)
            scale = length / max(1., ((u-x)**2+(v-y)**2)**.5)
            ex = x + scale*((u-x)*cos(angle)-(v-y)*sin(angle))
            ey = y + scale*((v-y)*cos(angle)+(u-x)*sin(angle))
            ex = min(966, max(47, ex))
            ey = min(972, max(190, ey))
            pieces.append(_leaf((x,y), (ex,ey), side * rng.uniform(5, 33), length*.12, rng))
    pieces.append(_leaf(_curve(*points, .68), points[3], -7, 12, rng))
    start, a, b, end = points
    stem = (f"M{_xy(start)} C{_xy(a)} {_xy(b)} {_xy(end)} "
            f"C{_xy((b[0],b[1]+1.6))} {_xy((a[0],a[1]+4))} {_xy((start[0],start[1]+7))}Z")
    pieces.append(_path(stem, "#5d6636", 1, "#68723e", 1.3))
    return "".join(pieces)


def _foliage(rng):
    main = [(476, 395), (455, 586), (643, 754), (520, 1045)]
    pieces = [
        _spray([_curve(*main, .68), (738,676), (826,679), (891,497)], rng),
        _spray([_curve(*main, .81), (394,760), (299,809), (136,660)], rng),
        _spray([_curve(*main, .88), (658,864), (730,900), (870,846)], rng, 3),
    ]
    for left, right, colour in [(-9, 10, "#485531"), (-8, 4, "#839046"),
                                (-7, -4, "#d4c06f"), (6, 8, "#687435")]:
        l = [(x+left, y) for x, y in main]
        r = [(x+right, y) for x, y in main]
        pieces.append(_path(f"M{_xy(l[0])} C{_xy(l[1])} {_xy(l[2])} {_xy(l[3])} "
                            f"L{_xy(r[3])} C{_xy(r[2])} {_xy(r[1])} {_xy(r[0])}Z", colour))
    return "".join(pieces)


def _petal_outline(rng):
    a, b, c, d, e, f = (rng.randint(-9, 9) for _ in range(6))
    return (
        f"M-8 25 C-34 50 -90 126 {-102+a} 195 C-111 238 -152 300 -90 {319+b} "
        f"Q-68 {327+b} -54 {311+c} Q-42 {342+c} -11 {335+c} "
        f"Q-6 {333+c} 1 {319+c} Q13 {348+d} 44 {328+d} "
        f"Q57 {321+d} 67 {307+e} Q75 {324+e} 92 {316+e} "
        f"C131 300 {129+f} 266 {118+f} 215 C110 149 52 83 13 27Z"
    )


def _petal(rng, i, angle, width, length, colour):
    outline = _petal_outline(rng)
    pieces = [
        f'<g id="petal-{i}" transform="rotate({angle:.3f}) scale({width:.4f} {-length:.4f})">',
        f'<defs><clipPath id="cut{i}"><path d="{outline}"/></clipPath></defs>',
        _path(outline, f"url(#pink{colour})", 1, "#a02a3e", 1.3),
        f'<g clip-path="url(#cut{i})">',
        _path("M-8 30 C-88 128 -52 277 -132 335 L-165 307 L-149 127Z", "#8d1239", .24),
        _path("M8 40 C49 130 97 265 62 353 Q109 308 116 224Z", "#ffe4a7", .32),
        _path("M2 26 C23 120 58 211 14 365 Q72 261 41 156Z", "#fff3d7", .16),
        _path("M-5 40 Q-52 137 -52 320 Q-21 198 -5 40Z", "#ba2049", .12),
        _path("M24 80 Q99 197 101 303 Q121 175 24 80Z", "#af244a", .18),
    ]
    # Fine grooves fan out from the throat, then bend with the folds.
    for k in range(50):
        u = (k-24.5)/24.5 + rng.uniform(-.014, .014)
        start = rng.uniform(31, 115) if k % 5 else 52
        end = rng.uniform(227, 363) if k % 5 else 348
        sx = u * start * .46
        ex = u * rng.uniform(118, 131) + 4
        w = rng.uniform(.55, 1.8) if k % 5 else rng.uniform(2.4, 5.4)
        cx = u * rng.uniform(118, 144) + 7
        cy = u * rng.uniform(72, 83) + rng.uniform(-7, 1)
        tone = "#9e123b" if k % 3 == 0 else "#fff7cb"
        d = (f"M{sx:.1f} {start:.1f} C{cy-w:.1f} 148 {cx:.1f} 225 {ex:.1f} {end:.1f} "
             f"C{cx+w*.55:.1f} 225 {cy+w:.1f} 148 {sx:.1f} {start:.1f}Z")
        pieces.append(_path(d, tone, rng.uniform(.17, .5)))
    for k in range(26):
        x = rng.uniform(-.46, .46)
        y = rng.uniform(90, 188)
        d = (f"M0 18 Q{x*y*.85:.1f} 100 {x*y:.1f} {y:.1f} "
             f"Q{x*y*.85+6:.1f} 108 15 13Z")
        pieces.append(_path(d, "#980e39", rng.uniform(.18, .46)))
    for k in range(84):
        h = rng.uniform(73, 173)
        x = rng.uniform(-.44, .44) * h
        pieces.append(_dot(x, h, rng.uniform(.4, 2.25),
                           rng.choice(["#95263a", "#ffbe83", "#ac163e"]), rng.uniform(.2,.62)))
    pieces.extend([
        "</g>",
        _path(outline, "none", .55, "#bf3750", 1.1),
        "</g>",
    ])
    return "".join(pieces)


def _florets(rng):
    pieces = [_dot(0, 1, 77, "#8b1931", .74), _dot(0, -1, 69, "#813720")]
    for i in range(75):
        a = i*tau/75
        r = rng.uniform(70, 85)
        pieces.append(f'<g transform="rotate({a*180/pi:.2f})">'
                      + _path(f"M-5 39 Q-9 66 -4 {r:.1f} Q-2 {r+5:.1f} 4 63 L4 30Z",
                              rng.choice(["#ca6120", "#f8982a", "#fbcd58"]))
                      + _dot(-3, r, rng.uniform(1.6, 3.9), "#ffcf5f") + "</g>")
    pieces.append(_dot(0, -1, 65, "url(#disc)"))
    # The angles step by an irrational fraction of one turn to avoid visible spokes.
    for i in range(264, -1, -1):
        r = 3.92 * sqrt(i)
        a = i*pi*(3-sqrt(5))
        x, y = r*cos(a)+rng.uniform(-.8,.8), r*sin(a)+rng.uniform(-.8,.8)
        rad = rng.uniform(2.5, 4.75)
        tone = rng.choice(["#fcc538", "#f3a41b", "#ffe262", "#e88b1d"])
        if r < 29:
            tone = rng.choice(["#d4791f", "#b65617", "#d48d20"])
        pieces.append(_dot(x+.5, y+1, rad+.95, "#84301c", .77))
        pieces.append(_dot(x, y-.72, rad, tone))
        pieces.append(_dot(x-.85, y-rad*.7, rad*.52, "#fff1a0", .92 if r > 28 else .62))
        if i % 3:
            pieces.append(_dot(x+.4, y+.6, rad*.46, "#9f4220", .89))
    for i in range(82):
        a = rng.random()*tau
        r = rng.uniform(59, 101)
        pieces.append(_dot(r*cos(a), r*sin(a), rng.uniform(.5,2.5), "#ffed9b"))
    return "".join(pieces)


def _portrait_svg(size, petals, seed):
    rng = random.Random(seed)
    parts = [_svg(size, "Cosmos • 珊瑚粉波斯菊"),
             '<defs><radialGradient id="paper" cx=".45" cy=".4" r=".73">'
             + _stops([(0, "#fffdf4"), (74, "#fff7e6"), (100, "#f8ecd4")])
             + '</radialGradient><radialGradient id="disc">'
             + _stops([(0, "#d09028"), (60, "#eeae21"), (97, "#a33719")]) + '</radialGradient>']
    shades = [
        ("#801633", "#be2245", "#eb4652", "#fb7a76", "#ffc59b"),
        ("#961238", "#d72d53", "#f66069", "#ff9887", "#ffd4b7"),
        ("#8c1636", "#c12648", "#e7485b", "#f56376", "#ffaf92"),
        ("#8c1731", "#c92b49", "#f4535c", "#ff867e", "#ffd4aa"),
    ]
    for i, shade in enumerate(shades):
        parts.append(_gradient(f"pink{i}", zip((0, 20, 45, 78, 100), shade)))
    parts.extend([
        "</defs>", _layer("01 · Ivory / 象牙纸"),
        '<rect width="1000" height="1000" fill="url(#paper)"/></g>',
        _layer("02 · Foliage / 茎叶"), _foliage(rng), "</g>",
        _layer("03 · Corolla / 花瓣"), '<g transform="translate(476 391) rotate(-9) scale(1.03 .925)">',
    ])
    angle0 = rng.uniform(-16, 20)
    for i in [*range(0, petals, 2), *range(1, petals, 2)]:
        a = angle0 + (i+rng.uniform(-.04, .04))*360/petals
        width = (8/petals)**.98 * rng.uniform(.83, .92)
        length = rng.uniform(.94, 1.064)
        parts.append(_petal(rng, i, a, width, length, rng.choice([0,2] if not i%2 else [1,3])))
    parts.extend(["</g></g>", _layer("04 · Pollen / 花心"),
                  '<g transform="translate(476 388) rotate(-9) scale(1.03 .925)">',
                  _florets(rng), "</g></g></svg>"])
    return "\n".join(parts)


# The watercolour renderer works on reflectance fields. All masks are drawn
# from coordinates in this module. No files, fonts or sample images are loaded.
def _noise(np, Image, rng, n, cells):
    samples = rng.standard_normal((cells, cells), dtype=np.float32)
    if cells == n:
        return samples
    return np.asarray(Image.fromarray(samples).resize((n, n), Image.Resampling.BICUBIC))


def _wash_leaves(np, Image, ImageDraw, canvas, clouds, grain, rng):
    n = len(canvas)
    scale = n / 1000
    ink = Image.new("L", (n, n))
    pen = ImageDraw.Draw(ink)
    def line(points, width, shade):
        pen.line([(round(x*scale),round(y*scale)) for x,y in points],
                 fill=shade, width=max(1,round(width*scale)), joint="curve")
    def sample(curve):
        return [_curve(*curve, i/48) for i in range(49)]
    def blade(base, angle, length, bend, width, shade):
        tx, ty = cos(angle), sin(angle)
        def pt(t, a):
            a += sin(t*pi) * bend
            return base[0]+t*length*tx-ty*a, base[1]+t*length*ty+tx*a
        curve = [pt(i/35, sign * width * sin(pi*(i/35)**1.21)**.88)
                 for sign in (1,-1) for i in (range(36) if sign>0 else range(35,-1,-1))]
        pen.polygon([(round(x*scale),round(y*scale)) for x,y in curve],fill=shade)
        line([pt(i/32,0) for i in range(29)],rng.uniform(.6,1.8),int(shade*.46))
        line([pt(i/32,width*.59*sin(i*pi/32)) for i in range(4,31)],1.7,int(shade*.76))
    stem = [(520,370), (622,606), (377,723), (438,1025)]
    for start, c1, c2, end, count, flip in (
        (_curve(*stem,.67), (271,696), (251,619), (147,534), 4, -1),
        (_curve(*stem,.79), (585,755), (713,792), (853,646), 4, 1),
        (_curve(*stem,.88), (318,841), (255,915), (149,823), 3, -1),
    ):
        twig = (start, c1, c2, end)
        line(sample(twig), 4, rng.randint(141,202))
        for i in range(count):
            for side in (-1,1):
                t = (i+rng.uniform(.3,.85))/(count+1)
                x,y = _curve(*twig,t)
                target = rng.uniform(-.65,-.18) + side*rng.uniform(.47,.95)
                if flip < 0:
                    target = pi - target
                length = rng.uniform(92,164)*(1-.27*t) * (1 if count == 5 else .74)
                blade((x,y),target,length,flip*side*rng.uniform(5,25),
                      rng.uniform(.065,.126)*length, rng.randint(168,246))
        blade(_curve(*twig,.86),-.98 if flip > 0 else pi+.82,117,14,9,202)
    for offset,width,shade in ((0,16,236),(-1,12,201),(-5,2.4,126),(4,2,232)):
        line([(x+offset,y) for x,y in sample(stem)],width,shade)
    field = np.asarray(ink,dtype="f") / 255
    alpha = (field * (1+.18*clouds+.055*grain)).clip(0,1)
    for k,(dark,light) in enumerate(((44,162),(68,160),(44,60))):
        pigment = dark + (light-dark) * (.56*clouds+.64-field*.25).clip(0,1)
        canvas[...,k] += (pigment-canvas[...,k]) * alpha
    return (alpha*8).clip(0,1)


def _paint_petal(np, canvas, xy, fields, foliage, rng, phase, count, depth):
    """Crop each wash to the petal's bounding box to limit peak memory."""
    x, y = xy
    n = len(canvas)
    cx, cy = 520., 376.
    length = rng.uniform(309, 363)
    width = rng.uniform(94, 110)*(8/count)**.97
    bend = rng.uniform(-32, 30) * min(1, 8/count)
    tilt = .22
    ax, ay = sin(phase), -cos(phase)
    tx, ty = cos(phase), sin(phase)
    # Undo the common flower-plane rotation and foreshortening.
    def limits(a, b, c):
        margin = abs(b)*(width*1.18+abs(bend)) + 28
        return slice(max(0,int((c+min(0,a*length*1.1)-margin)*n/1000)),
                     min(n,int((c+max(0,a*length*1.1)+margin)*n/1000)+1))
    sx = limits(ax*cos(tilt)-.85*ay*sin(tilt), tx*cos(tilt)-.85*ty*sin(tilt), cx)
    sy = limits(ax*sin(tilt)+.85*ay*cos(tilt), tx*sin(tilt)+.85*ty*cos(tilt), cy)
    rect = sy,sx
    px = x[sx][None,:]-cx
    py = y[sy][:,None]-cy
    X = px*cos(tilt)+py*sin(tilt)
    Y = (py*cos(tilt)-px*sin(tilt))/.85
    cloud, blooms, fine, fibre = (f[rect] for f in fields)
    mist = 2.7*cloud + .95*blooms + .44*fine + .28*fibre
    radial = ax*X+ay*Y+mist
    t = (radial/length).clip(0,1.07)
    half = width * (.08 + .95*np.sin(1.93*t)**1.27)
    lateral = tx*X+ty*Y + bend*np.sin(t*2.9) + .7*mist
    u = (lateral / half).clip(-1.65,1.65)
    offset = rng.uniform(-1.8,1.8)
    tip = (.981-.110*u**4+.037*np.sin(10.9*u+offset)
           +.012*np.sin(27*u-offset)+.007*np.sin(42*u+offset))
    distance = np.minimum(np.minimum(half-np.abs(lateral), radial-12), length*tip-radial)
    alpha = ((distance+1.35)/2.3).clip(0,1)
    # Pools along the drying front, creases in the petal and hairline veins.
    edge = np.exp(-np.abs(distance) / (1.56+.56*np.sin(2*cloud)))
    fold = u + .042*np.sin(6*t+u*2.6+offset) + .011*cloud
    veins = np.maximum(np.cos(44*fold+offset),0)**15
    veins += .41*np.maximum(np.sin(117*fold-offset+1.5*cloud),0)**18
    brush = .105*np.sin(13*fold+offset) + .042*np.sin(29*fold)
    brush += .032*np.cos(65*fold+2*cloud)
    pools = .09*cloud + .094*blooms + .054*fine + .034*fibre
    intensity = (.91-.49*t + depth + brush + pools + .31*edge
                 + (.22-.10*t)*veins + .30*np.exp(-4*t)).clip(.06,1.29)
    # Multiply layers near the rim where two translucent petals overlap.
    throat = (1-t*1.69+.12*cloud+.16*veins).clip(0,1)
    warm = rng.uniform(-9,18)
    for k,(outer,inner) in enumerate(((251,129),(42+warm,3),(48+warm,48))):
        colour = outer + (inner-outer)*throat
        wash = (255 - (255-colour)*intensity).clip(6,255)
        channel = canvas[rect][...,k]
        # Reserve the paper under the flower, so its stem cannot bleed
        # through the first petal. Further petals can overprint one another.
        dry = (channel + (252-channel)*foliage[rect]) * wash / 255
        channel += (dry + (wash-dry)*.50-channel)*alpha
    foliage[rect] *= 1-alpha


def _paint_center(np, Image, ImageDraw, canvas, rng):
    n = len(canvas)
    scale = n/1000
    layer = Image.new("RGBA", (n,n))
    pen = ImageDraw.Draw(layer)
    def dab(x,y,r,colour,alpha=255):
        # Each fleck of gouache is a slightly ragged polygon.
        pts = []
        for j in range(8):
            a = tau*j/8
            rr = r*rng.uniform(.74,1.28)
            pts.append(((x+rr*cos(a))*scale,(y+.91*rr*sin(a))*scale))
        pen.polygon(pts, fill=(*colour,alpha))
    def loc(angle,r):
        return 520 + r*cos(angle), 371+ r*(sin(angle)*.84+cos(angle)*.065)
    # A dark washed base, followed by irregular clusters of gold.
    for _ in range(19):
        dab(520+rng.uniform(-8,8),371+rng.uniform(-8,8),
            rng.uniform(47,64),rng.choice([(102,30,29),(121,38,26),(99,31,26)]),238)
    for _ in range(159):
        a = rng.random()*tau
        x,y = loc(a, rng.uniform(62,88))
        pen.line([(520*scale,371*scale),(x*scale,y*scale)],
                 fill=rng.choice(["#8a232c","#913529","#6c1b25"]),width=rng.randint(1,3))
        dab(x,y,rng.uniform(1,4),rng.choice([(122,30,28),(255,174,51),(94,34,25)]))
    for i in range(330,-1,-1):
        a = pi*(3-sqrt(5))*i
        radius = 3.84*sqrt(i)
        x,y = loc(a, radius)
        x += rng.uniform(-2,2)
        y += rng.uniform(-2,2)
        size = rng.uniform(2.3,5.9)
        dark = rng.choice([(166,75,9),(104,34,18),(144,59,9)])
        ochre = rng.choice([(236,143,4),(243,162,31),(255,196,48),(247,186,12)])
        dab(x+1,y+1,size*1.3,dark)
        dab(x,y,size,ochre)
        if rng.random() < .74:
            dab(x-1,y-1.6,size*.56,(255,233,rng.randint(77,162)))
    for _ in range(245):
        x,y = loc(rng.random()*tau,rng.uniform(54,116))
        dab(x,y,rng.uniform(.6,2.6),rng.choice([(255,193,72),(255,231,122),(159,54,24)]),
            rng.randint(110,255))
    # Small peripheral drops are deliberately sparse and have tinted halos.
    for _ in range(70):
        a = rng.random()*tau
        x,y = loc(a,rng.uniform(285,433))
        r = rng.uniform(.28,1.1)**3*3.4+.36
        tone = rng.choice([(216,42,55),(199,84,65),(190,122,34)])
        dab(x,y,r*1.25,tone,64)
        dab(x,y,r*.8,tone,82)
    daubs = np.asarray(layer)
    a = daubs[...,3:4].astype("f")/255
    canvas += (daubs[...,:3]-canvas)*a


def _watercolour(size, petals, seed):
    import numpy as np
    from PIL import Image, ImageDraw
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    n = max(900, min(1800, round(size*1.62)))
    xy = np.arange(n,dtype="f")*(1000/n)
    clouds, blooms, fine, fibre = [_noise(np,Image,nrng,n,min(c,n)) for c in (27,86,275,n)]
    canvas = np.empty((n,n,3), dtype="f")
    canvas[:] = (253,248,235)
    canvas += (clouds*1.4+blooms*1.3+fine*1.6)[...,None]
    foliage = _wash_leaves(np, Image, ImageDraw, canvas, clouds, fine, rng)
    start = rng.uniform(-.31,.3)
    for i in [*range(1,petals,2),*range(0,petals,2)]:
        phase = (i+rng.uniform(-.045,.045))*tau/petals+start
        depth = -.06*cos(phase)+rng.uniform(-.07,.045)
        _paint_petal(np,canvas,(xy,xy),(clouds,blooms,fine,fibre),foliage,rng,phase,petals,depth)
    _paint_center(np,Image,ImageDraw,canvas,rng)
    # Sub-pixel displacement breaks up hard ink boundaries. Fine paper tooth
    # remains visible through both the dark foliage and the warm highlights.
    rows = np.arange(n)
    u = np.rint(rows[None,:]+(fine*.84+fibre*.46+blooms)*n/1000).astype(np.int32)
    v = np.rint(rows[:,None]+(fine*.51-fibre*.46-clouds)*n/1000).astype(np.int32)
    canvas = canvas[v.clip(0,n-1),u.clip(0,n-1)]
    canvas += (fine*2.6+fibre*5.1+blooms*1.1)[...,None]
    np.clip(canvas, 0, 255, out=canvas)
    image = Image.fromarray(canvas.astype("uint8"))
    return image.resize((size,size),Image.Resampling.LANCZOS)


# Each sprig or flower is a local SVG group. Translated instances, including
# the required neighbours, keep all edge-crossing motifs editable and periodic.
_PALETTES = {
    "midnight": ("#122d38","#75a694","#327874","#f18870","#ffc08a","#f8dfae","#d8a340"),
    "linen": ("#fff2d9","#648348","#365745","#ae354b","#ee8954","#196269","#e1af36"),
    "jade": ("#0e544e","#9abb6a","#67a476","#e08b85","#fcb283","#ffebcd","#e7c359"),
}


def _print_flower(rng, palette, colour, count):
    dark, _, _, _, _, white, gold = palette
    accent = white if colour != white else gold
    parts = []
    for i in range(count):
        angle = (i+rng.uniform(-.025,.025))*360/count
        parts.append(f'<g transform="rotate({angle:.1f}) scale({8/count:.2f} {rng.uniform(.91,1.03):.2f})">')
        parts.append(_path("M0 -10 C-15 -22 -48 -95 -13 -97 Q-2 -99 0 -90 "
                           "Q22 -110 26 -80 Q28 -49 0 -10Z", colour))
        parts.append(_path("M0 -8 Q-24 -49 -16 -57 Q-12 -60 -4 -36 Q-12 -76 0 -80 "
                           "Q6 -77 3 -42 Q17 -76 15 -53 Q7 -21 0 -8Z", accent,.72))
        parts.append(_path("M0 -12 Q-7 -50 -1 -58 Q2 -48 0 -12Z",dark,.72))
        parts.append('</g>')
    parts.extend([_dot(0,0,23,dark), _dot(0,0,17,gold), _dot(0,0,8,dark)])
    for i in range(12):
        a = i*tau/12
        parts.append(_dot(25*cos(a),25*sin(a),2.5,white))
    return "".join(parts)


def _print_sprig(rng, palette):
    dark, light, green, _, _, white, gold = palette
    parts = [_path("M1 94 Q-36 -6 2 -99 Q-30 -12 5 94Z",light)]
    for i in range(7):
        side = 1 if i%2 else -1
        y = 65-i*22
        x = -16+.002*y*y
        angle = rng.uniform(35,64)*side
        parts.append(f'<g transform="translate({x:.1f} {y}) rotate({angle:.1f})">')
        parts.append(_path("M0 1 Q-28 -30 0 -72 Q25 -39 0 1Z", light if side==1 else green))
        parts.append(_path("M0 0 Q-4 -23 1 -59 Q2 -25 0 0Z",dark,.83))
        parts.append(_path("M1 -20 L11 -35 L0 -25 M0 -34 L9 -48 L0 -38Z",white,.45))
        parts.append("</g>")
    parts.extend([_dot(3,-93,8,gold),_dot(8,-110,4,white),_dot(-11,-106,5,gold)])
    return "".join(parts)


def _tile_svg(size, seed, palette):
    rng = random.Random(seed)
    colours = _PALETTES[palette]
    bg, _, _, rose, peach, ivory, gold = colours
    defs = []
    uses = []
    def instance(x,y,r,angle,body):
        name = f"motif{len(defs)}"
        defs.append(f'<g id="{name}">{body}</g>')
        for dx in (-1000,0,1000):
            for dy in (-1000,0,1000):
                a,b = x+dx,y+dy
                if -r*1.35 < a < 1000+r*1.35 and -r*1.35 < b < 1000+r*1.35:
                    uses.append(f'<use xlink:href="#{name}" transform="translate({a} {b}) '
                                f'rotate({angle:.2f}) scale({r/100:.3f})"/>')
    # A staggered lattice leaves room for branches to weave through the rows.
    for row in range(4):
        for col in range(2):
            i = row*2+col
            x = (24 + 500*col + 250*(row%2)) % 1000
            y = 36 + 250*row
            alt = 1 if (col+row) % 2 else -1
            instance((x+246)%1000, y, rng.randint(97,111), alt*29+rng.randint(-6,6),
                     _print_sprig(rng,colours))
            instance((x+121)%1000, (y+122)%1000, rng.randint(32,44), rng.uniform(-50,50),
                     _print_flower(rng,colours,peach if alt>0 else ivory,rng.randint(5,7)))
            instance((x+378)%1000, (y+128)%1000, 43, rng.uniform(-180,180),
                     _path("M0 -64 Q8 -8 50 0 Q7 6 0 64 Q-6 8 -50 0 Q-6 -4 0 -64Z",gold)
                     + _dot(-48,-40,9,ivory)+_dot(46,50,9,ivory))
            instance(x+rng.randint(-9,9),y+rng.randint(-9,9),rng.randint(107,126),
                     rng.uniform(0,360),_print_flower(rng,colours,
                     (rose,ivory,peach,rose,ivory,rose,rose,peach)[i],rng.randint(7,10)))
    return "\n".join([
        _svg(size, "Evening garden • 植物连续纹样"),
        "<defs>", *defs, "</defs>", _layer("Ground / 底色"),
        f'<rect width="1000" height="1000" fill="{bg}"/></g>',
        _layer("Block print / 植物印花"), *uses, "</g></svg>",
    ])

