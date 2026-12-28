"""Offline sprite, level, Tiled map and playable game tools."""
import base64
from collections import deque
import hashlib
import io
import json
import math
import random
import re
import zipfile


def _number(low, high, default=None, description="", kind="integer"):
    spec = {"type": kind, "minimum": low, "maximum": high}
    if default is not None:
        spec["default"] = default
    if description:
        spec["description"] = description
    return spec


def _file(description):
    return {"type": "string", "format": "file", "description": description}


def _frames(low, high, description):
    return {"type": "array", "items": _file("单帧 PNG"), "minItems": low, "maxItems": high,
            "description": description}


def _color(value):
    return {"type": "string", "pattern": "^#[a-fA-F0-9]{6}$", "default": value,
            "description": "十六进制 RGB，例如 #ffb24d"}


def _spec(summary, tags, inputs, required, outputs, example, engine="Pillow"):
    return {"summary": summary, "engine": engine, "tags": ["游戏", "game", *tags],
            "inputs": inputs, "required": required, "outputs": outputs, "example": example,
            "requires": ["py:PIL"] if "Pillow" in engine else []}


_LEVEL = _file("关卡 JSON 或 UTF-8 文本。# 墙，. 通路，S 起点，* 信标，E 终点")
_SPLIT = ["frames", "count", "index"]
SPECS = {
    "game.sprite_create": _spec(
        "绘制原创潮灯潜航器的透明循环帧 / animated pixel sprite",
        ["像素画", "精灵", "角色", "逐帧", "pixel art"],
        {"primary": _color("#5cedcd"), "accent": _color("#ffc665"),
         "scale": _number(1, 8, 2, "24×24 像素原稿的整数放大倍数")},
        [], ["frames", "count", "size"], {"primary": "#75e5ff", "scale": 2}),
    "game.atlas_pack": _spec(
        "紧凑打包透明精灵，导出带帧坐标的 PNG 与 JSON / texture atlas pack",
        ["图集", "挤出", "精灵", "spritesheet", "UV"],
        {"sprites": _frames(1, 128, "不同文件名的 PNG，保持清单顺序"),
         "padding": _number(0, 16, 2, "每幅图每侧的边距，单位像素"),
         "extrude": {"type": "boolean", "default": True, "description": "用边缘像素填充边距"},
         "max_size": _number(16, 4096, 2048, "图集宽高上限"),
         "power_of_two": {"type": "boolean", "default": True, "description": "宽高分别取二的幂"}},
        ["sprites"], ["atlas", "manifest", "count", "size", "occupancy"],
        {"sprites": ["swim_01.png", "swim_02.png"], "padding": 2}),
    "game.atlas_unpack": _spec(
        "按 JSON 矩形拆分精灵图集 / unpack PNG atlas",
        ["图集", "切图", "精灵", "spritesheet"],
        {"atlas": _file("PNG 图集"), "manifest": _file("frames 按名称索引且未旋转、未裁边的 JSON")},
        ["atlas", "manifest"], _SPLIT, {"atlas": "atlas.png", "manifest": "atlas.json"}),
    "game.sprite_slice": _spec(
        "按尺寸、间距、外边距切分规则序列帧 / slice sprite grid",
        ["切图", "网格", "动画", "spritesheet"],
        {"sheet": _file("规则网格 PNG"), "width": _number(1, 4096, description="单帧宽度"),
         "height": _number(1, 4096, description="单帧高度"),
         "spacing": _number(0, 128, 0, "帧间隔"), "margin": _number(0, 128, 0, "整张图的外边距"),
         "count": _number(1, 128, description="按行读取前几帧，省略时读取全部，最多 128 帧")},
        ["sheet", "width", "height"], _SPLIT, {"sheet": "swim.png", "width": 24, "height": 24}),
    "game.sprite_preview": _spec(
        "序列帧合成循环 GIF、透明精灵表与动画时序 / sprite animation preview",
        ["动画", "精灵", "往返", "GIF", "spritesheet"],
        {"frames": _frames(2, 128, "按顺序提供相同尺寸的透明 PNG"),
         "fps": _number(1, 50, 10, "帧率，GIF 以 10 毫秒为单位分配时长", "number"),
         "scale": _number(1, 8, 2, "仅放大 GIF，使用最近邻采样"),
         "background": _color("#091b31"), "ping_pong": {"type": "boolean", "default": False}},
        ["frames"], ["animation", "sheet", "manifest", "count", "duration_ms"],
        {"frames": ["swim_01.png", "swim_02.png"], "fps": 12}),
    "game.level_generate": _spec(
        "种子生成连通迷宫，按最短收集路线设定步数 / seeded level generation",
        ["关卡", "地图", "程序化", "迷宫", "procedural", "maze"],
        {"width": _number(7, 49, 17), "height": _number(7, 35, 13),
         "seed": _number(0, 2147483647, 42), "beacons": _number(0, 8, 3, "沿途必须收集的信标数量"),
         "loops": _number(0, 1, 0.2, "增开相邻通道的概率", "number"),
         "slack": _number(0, 1, 0.35, "在最短路线基础上增加的步数比例", "number")},
        [], ["level", "text", "preview", "seed", "shortest_steps", "budget"],
        {"width": 17, "height": 13, "seed": 42, "beacons": 3}, "Python + Pillow"),
    "game.level_check": _spec(
        "验证连通性、求最短收集路线并模拟通关 / solve and replay a grid level",
        ["关卡", "寻路", "路径", "可解性", "模拟", "BFS", "playtest"],
        {"level": _LEVEL, "moves": {"type": "string", "pattern": "^[UDLRudlr]*$", "maxLength": 65536,
                                    "description": "按顺序给出上下左右指令，例如 UURDL", "default": ""}},
        ["level"], ["report", "connected", "solvable", "shortest_steps", "solution", "budget", "simulation"],
        {"level": "level.json", "moves": "RRDD"}, "Python"),
    "game.tilemap_export": _spec(
        "四向邻接自动铺砖并导出 Tiled 地图、对象与瓦片图 / autotile and export Tiled JSON",
        ["瓦片", "地形", "地图", "TMJ", "tilemap", "autotiling"],
        {"level": _LEVEL, "tile_size": _number(16, 64, 32, "方形瓦片边长，单位像素"),
         "tileset": _file("可选，横排 17 格 PNG。前 16 格为上下左右连接墙，末格为通路")},
        ["level"], ["map", "tileset", "preview", "bundle", "width", "height"],
        {"level": "level.json", "tile_size": 32}, "Python + Pillow"),
    "game.export_web": _spec(
        "导出原创离线网页解谜游戏《潮灯航线》 / playable offline HTML5 game",
        ["网页游戏", "关卡", "可玩", "触控", "HTML", "Canvas", "puzzle"],
        {"level": {**_LEVEL, "description": _LEVEL["description"] + "。省略则使用内置教学关"},
         "title": {"type": "string", "minLength": 1, "maxLength": 48, "default": "潮灯航线"},
         "frames": _frames(1, 16, "可选，玩家角色的等尺寸 PNG 动画帧，最多 512×512"),
         "hints": {"type": "boolean", "default": True, "description": "允许请求下一步最优方向"}},
        [], ["html", "level", "preview", "shortest_steps", "budget", "beacons"],
        {"title": "潮灯航线"}, "Python + Pillow + HTML5 Canvas"),
}


def _write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return str(path)


def _read_text(path):
    if path.stat().st_size > 512 * 1024:
        raise ValueError("清单或关卡超过 512 KiB")
    return path.read_text(encoding="utf-8-sig")


def _parse_json(text):
    def unique(pairs):
        value = dict(pairs)
        if len(pairs) != len(value):
            raise ValueError("JSON 存在重复字段")
        return value

    try:
        data = json.loads(text, object_pairs_hook=unique)
    except (RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("无效的 JSON 文件") from exc
    if not isinstance(data, dict):
        raise ValueError("需要 JSON 对象")
    return data


def _pngs(ctx, values, *, same_size=False, max_side=4096):
    from PIL import Image, UnidentifiedImageError
    images = []
    pixels = total_bytes = 0
    if not 1 <= len(values) <= 128:
        raise ValueError("需要 1 到 128 张 PNG")
    for value in values:
        path = ctx.file(value)
        total_bytes += path.stat().st_size
        if total_bytes > 96 * 1024 * 1024:
            raise ValueError("PNG 文件总大小超过 96 MiB")
        try:
            with Image.open(path, formats=["PNG"]) as im:
                pixels += im.width * im.height
                if max(im.size) > max_side or pixels > 4096 ** 2:
                    raise ValueError(f"每边最多 {max_side} 像素，总像素数最多 4096²")
                if getattr(im, "is_animated", False):
                    raise ValueError("请先将 APNG 拆分为单帧 PNG")
                if same_size and images and im.size != images[0].size:
                    raise ValueError("动画帧尺寸须一致")
                # Rebuild from raw pixels to remove ancillary metadata from exports.
                images.append(Image.frombytes("RGBA", im.size, im.convert("RGBA").tobytes()))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
            raise ValueError("无法解码 PNG") from exc
    return images


def _ship(primary, accent, scale):
    """Original small survey drone. Each frame is drawn at native pixel resolution."""
    from PIL import Image, ImageDraw
    ink, dark, white = "#07152a", "#164361", "#fffbe5"
    frames = []
    for k in range(8):
        im = Image.new("RGBA", (24, 24))
        d = ImageDraw.Draw(im)
        bob = (0, -1, -1, -1, 0, 1, 1, 1)[k]
        fin = (0, 1, 2, 1, 0, -1, -2, -1)[k]

        def polygon(points, color):
            d.polygon([(x, y + bob) for x, y in points], color)

        def rect(x, y, right, bottom, color):
            d.rectangle((x, y + bob, right, bottom + bob), color)

        for flip in (False, True):
            for points, color in (
                    ([(6, 10), (1, 10 + fin), (0, 14 + fin), (3, 17 + fin), (8, 16)], ink),
                    ([(5, 11), (2, 11 + fin), (2, 14 + fin), (6, 15)], accent)):
                polygon([(23 - x if flip else x, y) for x, y in points], color)
        rect(10, 2, 13, 6, ink)
        rect(10, 2, 13, 4, accent)
        rect(11, 2, 12, 3, white)
        polygon([(4, 9), (8, 5), (15, 5), (19, 9), (19, 16), (15, 20),
                 (8, 20), (4, 16)], ink)
        polygon([(5, 9), (8, 6), (15, 6), (18, 9), (18, 16), (15, 19),
                 (8, 19), (5, 16)], primary)
        rect(8, 7, 13, 7, white)
        rect(6, 10, 17, 15, dark)
        rect(7, 9, 16, 14, ink)
        for x in (9, 13):
            rect(x, 11 if k != 6 else 13, x + 1, 13, white)
        rect(10, 17, 13, 18, dark)
        rect(11, 17, 12, 17, accent)
        d.point((8 + k % 3, 21 + k % 2), primary)
        d.point((14 - k % 3, 22 - k % 2), white)
        frames.append(im.resize((24 * scale, 24 * scale), Image.Resampling.NEAREST))
    return frames


def _create(p, ctx):
    frames = _ship(p.get("primary", "#5cedcd"), p.get("accent", "#ffc665"), p.get("scale", 2))
    names = []
    for index, frame in enumerate(frames):
        path = ctx.out(f"swim_{index + 1:02d}.png")
        frame.save(path)
        names.append(str(path))
    return {"frames": names, "count": len(names), "size": list(frames[0].size)}


def _frame(x, y, w, h):
    return {"frame": {"x": x, "y": y, "w": w, "h": h}, "rotated": False, "trimmed": False,
            "spriteSourceSize": {"x": 0, "y": 0, "w": w, "h": h}, "sourceSize": {"w": w, "h": h}}


def _metadata(name, size, padding=0, extrude=False):
    return {"image": name, "size": {"w": size[0], "h": size[1]}, "format": "RGBA8888", "scale": "1",
            "padding": padding, "extrude": extrude}


def _layout(order, dims, width, height):
    """Place each unrotated cell in a free rectangle with the tightest short side."""
    free = [(0, 0, width, height)]
    positions = {}
    used_w = used_h = 0
    for index in order:
        w, h = dims[index]
        choices = [(min(r-x-w, b-y-h), max(r-x-w, b-y-h), y, x)
                   for x, y, r, b in free if x + w <= r and y + h <= b]
        if not choices:
            return None
        _, _, top, left = min(choices)
        right, bottom = left + w, top + h
        positions[index] = (left, top)
        used_w, used_h = max(used_w, right), max(used_h, bottom)
        # Overlapping free rectangles are valid. Cut the new cell out of every one.
        parts = set()
        for x, y, r, b in free:
            if right <= x or left >= r or bottom <= y or top >= b:
                parts.add((x, y, r, b))
                continue
            if x < left:
                parts.add((x, y, left, b))
            if right < r:
                parts.add((right, y, r, b))
            if y < top:
                parts.add((x, y, r, top))
            if bottom < b:
                parts.add((x, bottom, r, b))
        free = [(x, y, r, b) for x, y, r, b in parts
                if not any(a <= x and c <= y and u >= r and v >= b and (a, c, u, v) != (x, y, r, b)
                           for a, c, u, v in parts)]
    return used_w, used_h, positions


def _pack_rectangles(dims, limit, pot):
    def rounded(n):
        return 1 << (n - 1).bit_length() if pot else n

    if pot:
        limit = 1 << (limit.bit_length() - 1)
    area = sum(w * h for w, h in dims)
    min_width = max(w for w, h in dims)
    if max(max(d) for d in dims) > limit or area > limit * limit:
        raise ValueError("图集超出尺寸，请增加 max_size、减少精灵或缩小边距")
    widths = {limit, rounded(min_width), rounded(math.ceil(math.sqrt(area)))}
    widths.update(1 << k for k in range(13) if min_width <= 1 << k <= limit)
    orders = [sorted(range(len(dims)), key=lambda i: (-max(dims[i]), -min(dims[i]), i)),
              sorted(range(len(dims)), key=lambda i: (-dims[i][1], -dims[i][0], i))]
    best = None
    for order in orders:
        for width in sorted(widths):
            if width < min_width or area > width * limit:
                continue
            result = _layout(order, dims, width, limit)
            if result:
                used_w, used_h, positions = result
                w, h = rounded(used_w), rounded(used_h)
                score = (w * h, max(w, h), abs(w - h))
                if not best or score < best[0]:
                    best = score, (w, h), positions
    if best is None:
        raise ValueError("未找到可用布局，请增大 max_size 或拆分图集")
    return best[1], best[2]


def _place(sheet, image, left, top, pad, extrude):
    from PIL import Image
    w, h = image.size
    sheet.paste(image, (left, top))
    if pad and extrude:
        # The horizontal copies include the new vertical strips, so corners match too.
        for x, dest in ((0, left-pad), (w-1, left+w)):
            edge = image.crop((x, 0, x+1, h)).resize((pad, h), Image.Resampling.NEAREST)
            sheet.paste(edge, (dest, top))
        for y, dest in ((top, top-pad), (top+h-1, top+h)):
            edge = sheet.crop((left-pad, y, left+w+pad, y+1))
            sheet.paste(edge.resize((edge.width, pad), Image.Resampling.NEAREST), (left-pad, dest))


def _pack(p, ctx):
    from PIL import Image
    names = [ctx.file(v).name for v in p["sprites"]]
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError("精灵文件名不可重复，忽略大小写")
    images = _pngs(ctx, p["sprites"])
    pad, extrude = p.get("padding", 2), p.get("extrude", True)
    dims = [(im.width + 2 * pad, im.height + 2 * pad) for im in images]
    size, positions = _pack_rectangles(dims, p.get("max_size", 2048), p.get("power_of_two", True))
    sheet = Image.new("RGBA", size)
    frames = {}
    for index, (image, name) in enumerate(zip(images, names)):
        x, y = positions[index]
        _place(sheet, image, x + pad, y + pad, pad, extrude)
        frames[name] = _frame(x + pad, y + pad, *image.size)
    path = ctx.out("atlas.png")
    sheet.save(path)
    data = {"frames": frames, "meta": _metadata(path.name, size, pad, extrude)}
    return {"atlas": str(path), "manifest": _write_json(ctx.out("atlas.json"), data),
            "count": len(names), "size": list(size),
            "occupancy": round(sum(im.width * im.height for im in images) / math.prod(size), 6)}


def _cut(ctx, sheet, frames):
    if not isinstance(frames, dict) or not 1 <= len(frames) <= 128:
        raise ValueError("清单应包含 1 到 128 个按名称索引的 frames")
    entries = []
    area = 0
    for name, record in frames.items():
        if (not name or len(name) > 512 or not isinstance(record, dict) or record.get("rotated")
                or record.get("trimmed") or not isinstance(record.get("frame"), dict)):
            raise ValueError("仅支持未旋转、未裁边的矩形帧")
        # The label must survive UTF-8 index serialization before any PNG is written.
        if re.search(r"[\ud800-\udfff]", name):
            raise ValueError("清单帧名包含无效的 Unicode 字符")
        coords = [record["frame"].get(key) for key in ("x", "y", "w", "h")]
        x, y, w, h = coords
        if (not all(type(v) is int for v in coords) or min(x, y) < 0 or min(w, h) < 1
                or x + w > sheet.width or y + h > sheet.height):
            raise ValueError("帧坐标无效或越界")
        area += w * h
        if area > 4096 ** 2:
            raise ValueError("拆分后的总像素数超过 4096²")
        entries.append({"name": name, "frame": dict(zip(("x", "y", "w", "h"), coords)),
                        "file": f"frame_{len(entries) + 1:03d}.png"})
    paths = []
    for entry in entries:
        # Manifest names are labels, never paths to read or write.
        path = ctx.out(entry["file"])
        x, y, w, h = entry["frame"].values()
        sheet.crop((x, y, x + w, y + h)).save(path)
        paths.append(str(path))
    return {"frames": paths, "count": len(paths), "index": _write_json(ctx.out("index.json"), entries)}


def _unpack(p, ctx):
    data = _parse_json(_read_text(ctx.file(p["manifest"])))
    sheet, = _pngs(ctx, [p["atlas"]])
    return _cut(ctx, sheet, data.get("frames"))


def _slice(p, ctx):
    sheet, = _pngs(ctx, [p["sheet"]])
    margin, gap = p.get("margin", 0), p.get("spacing", 0)
    w, h = p["width"], p["height"]
    columns, rx = divmod(sheet.width - 2 * margin + gap, w + gap)
    rows, ry = divmod(sheet.height - 2 * margin + gap, h + gap)
    count = p.get("count", rows * columns)
    if rx or ry or min(rows, columns) <= 0:
        raise ValueError("图像尺寸与帧尺寸、间距、外边距不匹配")
    if not 1 <= count <= min(128, rows * columns):
        raise ValueError("帧数超出网格容量或 128 帧上限")
    frames = {str(i): _frame(margin + i % columns * (w + gap), margin + i // columns * (h + gap), w, h)
              for i in range(count)}
    return _cut(ctx, sheet, frames)


def _preview(p, ctx):
    from PIL import Image
    images = _pngs(ctx, p["frames"], same_size=True)
    n = len(images)
    if n < 2:
        raise ValueError("至少需要两帧")
    fps, scale = p.get("fps", 10), p.get("scale", 2)
    order = list(range(n))
    if p.get("ping_pong", False):
        order.extend(range(n - 2, 0, -1))
    w, h = images[0].size
    if max(w, h) * scale > 4096 or len(order) * w * h * scale ** 2 > 4096 ** 2:
        raise ValueError("GIF 过大，请缩小帧尺寸、scale 或帧数")
    choices = [(max(c*w, math.ceil(n/c)*h), c) for c in range(1, n + 1)
               if c * w <= 4096 and math.ceil(n / c) * h <= 4096]
    if not choices:
        raise ValueError("无法将序列放入 4096×4096 精灵表")
    columns = min(choices)[1]
    sheet = Image.new("RGBA", (columns * w, math.ceil(n / columns) * h))
    names, frames, preview = [], {}, []
    for i, image in enumerate(images):
        x, y = i % columns * w, i // columns * h
        sheet.paste(image, (x, y))
        names.append(f"frame_{i + 1:03d}.png")
        frames[names[-1]] = _frame(x, y, w, h)
        matte = Image.new("RGB", (w, h), p.get("background", "#091b31"))
        matte.paste(image, mask=image.getchannel("A"))
        preview.append(matte.resize((w * scale, h * scale), Image.Resampling.NEAREST))
    timings = [10 * (round((i + 1) * 100 / fps) - round(i * 100 / fps)) for i in range(len(order))]
    gif, png = ctx.out("animation.gif"), ctx.out("sheet.png")
    sheet.save(png)
    preview[0].save(gif, save_all=True, append_images=[preview[i] for i in order[1:]],
                    duration=timings, loop=0, optimize=False)
    data = {"meta": _metadata(png.name, sheet.size), "frames": frames,
            "animation": [{"frame": names[i], "duration_ms": t} for i, t in zip(order, timings)]}
    return {"animation": str(gif), "sheet": str(png),
            "manifest": _write_json(ctx.out("sheet.json"), data),
            "count": len(order), "duration_ms": sum(timings)}


# Level coordinates have their origin at the top left. This order also fixes tie
# breaking in the route solver and the bit order of the four-way wall tiles.
_DIRS = {"U": (0, -1), "R": (1, 0), "D": (0, 1), "L": (-1, 0)}
_DEMO = [
    "###############",
    "#S....#....*..#",
    "#.###.#.###.#.#",
    "#...#...#...#.#",
    "###.#####.###.#",
    "#...#.*...#...#",
    "#.#.#.###.#.#.#",
    "#.#...#...#.#.#",
    "#.#####.###.#.#",
    "#..*........#E#",
    "###############",
]


def _level(ctx, value):
    text = _read_text(ctx.file(value))
    data = _parse_json(text) if text.lstrip().startswith("{") else {"rows": text.splitlines()}
    rows = data.get("rows")
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 35
            or not all(isinstance(row, str) and re.fullmatch(r"[#.SE*]{1,49}", row) for row in rows)
            or len(set(map(len, rows))) != 1):
        raise ValueError("关卡必须是最大 49×35 的矩形，只能包含 # . S E *")
    cells = "".join(rows)
    if cells.count("S") != 1 or cells.count("E") != 1 or cells.count("*") > 8:
        raise ValueError("关卡应有一个 S、一个 E 和最多八个 *")
    result = {"rows": list(rows)}
    for key, low, high in (("budget", 1, 65535), ("seed", 0, 2147483647)):
        if key in data:
            if type(data[key]) is not int or not low <= data[key] <= high:
                raise ValueError(f"{key} 应为 {low} 至 {high} 的整数")
            result[key] = data[key]
    return result


def _markers(rows):
    return [((x, y), ch) for y, row in enumerate(rows) for x, ch in enumerate(row) if ch in "S*E"]


def _cell(rows, x, y):
    return rows[y][x] if 0 <= y < len(rows) and 0 <= x < len(rows[0]) else None


def _distances(rows, origin):
    queue = deque([origin])
    distance = {origin: 0}
    back = {}
    while queue:
        x, y = queue.popleft()
        for move, (dx, dy) in _DIRS.items():
            nxt = x + dx, y + dy
            if nxt not in distance and _cell(rows, *nxt) not in (None, "#"):
                distance[nxt] = distance[x, y] + 1
                back[nxt] = ((x, y), move)
                queue.append(nxt)
    return distance, back


def _solve(rows):
    """Shortest walk through all beacons, with revisits allowed and a fixed exit."""
    markers = _markers(rows)
    start = next(pos for pos, ch in markers if ch == "S")
    end = next(pos for pos, ch in markers if ch == "E")
    stars = [pos for pos, ch in markers if ch == "*"]
    first = _distances(rows, start)
    reach = len(first[0])
    floor = sum(len(row) - row.count("#") for row in rows)
    missing = [list(pos) for pos in stars + [end] if pos not in first[0]]
    report = {"connected": reach == floor, "reachable": reach, "open_cells": floor,
              "unreachable_targets": missing, "beacons": len(stars)}
    if missing:
        return {**report, "solution": "", "shortest_steps": -1}

    # Any walk induces a first-visit order. Between consecutive visits it cannot
    # beat a shortest path, so minimizing over orders gives the global optimum.
    nodes = [start, *stars, end]
    searches = [first] + [_distances(rows, pos) for pos in stars]
    full = (1 << len(stars)) - 1
    best = {(0, 0): (0, (0,))}
    for mask in range(full + 1):
        for here in range(len(searches)):
            if (mask, here) not in best:
                continue
            cost, tour = best[mask, here]
            for i, pos in enumerate(stars):
                bit = 1 << i
                if mask & bit:
                    continue
                candidate = cost + searches[here][0][pos], tour + (i + 1,)
                key = (mask | bit, i + 1)
                if key not in best or candidate < best[key]:
                    best[key] = candidate
    steps, tour = min((cost + searches[here][0][end], tour + (len(nodes) - 1,))
                      for (mask, here), (cost, tour) in best.items() if mask == full)
    actions = []
    for here, there in zip(tour, tour[1:]):
        pos = nodes[there]
        path = []
        while pos != nodes[here]:
            pos, move = searches[here][1][pos]
            path.append(move)
        actions.extend(reversed(path))
    return {**report, "shortest_steps": steps, "solution": "".join(actions)}


def _maze(width, height, seed, loops, beacons):
    rng = random.Random(seed)
    board = [["#"] * width for _ in range(height)]
    origin = 1, 1
    board[1][1] = "."
    stack = [origin]
    while stack:
        x, y = stack[-1]
        choices = [(x + dx * 2, y + dy * 2) for dx, dy in _DIRS.values()
                   if 0 < x + dx * 2 < width - 1 and 0 < y + dy * 2 < height - 1
                   and board[y + dy * 2][x + dx * 2] == "#"]
        if not choices:
            stack.pop()
            continue
        nx, ny = rng.choice(choices)
        board[(y + ny) // 2][(x + nx) // 2] = board[ny][nx] = "."
        stack.append((nx, ny))
    # Even dimensions have an extra strip beyond the last cell center.
    if width % 2 == 0:
        for y in range(1, height - 1, 2):
            board[y][-2] = "."
    if height % 2 == 0:
        for x in range(1, width - 1, 2):
            board[-2][x] = "."
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if board[y][x] == "#" and (board[y-1][x] == board[y+1][x] == "."
                                       or board[y][x-1] == board[y][x+1] == "."):
                if rng.random() < loops:
                    board[y][x] = "."
    nearest, _ = _distances(board, origin)
    board[1][1] = "S"
    for marker in "E" + "*" * beacons:
        # Maximize distance to the nearest already placed marker.
        loc = max(nearest, key=nearest.get)
        x, y = loc
        board[y][x] = marker
        distances, _ = _distances(board, loc)
        nearest = {pos: min(d, distances[pos]) for pos, d in nearest.items()}
    return ["".join(row) for row in board]


def _budget(steps, slack=0.35):
    return max(0, steps + math.ceil(steps * slack))


def _generate(p, ctx):
    seed = p.get("seed", 42)
    rows = _maze(p.get("width", 17), p.get("height", 13), seed, p.get("loops", .2), p.get("beacons", 3))
    cost = _solve(rows)["shortest_steps"]
    budget = _budget(cost, p.get("slack", .35))
    data = {"rows": rows, "seed": seed, "budget": budget}
    text, preview = ctx.out("level.txt"), ctx.out("preview.png")
    text.write_text("\n".join(rows) + "\n", encoding="utf-8")
    _poster(rows, _terrain(rows, _tiles(32))).save(preview)
    return {"level": _write_json(ctx.out("level.json"), data), "text": str(text), "preview": str(preview),
            "seed": seed, "budget": budget, "shortest_steps": cost}


def _simulate(rows, budget, moves):
    markers = _markers(rows)
    pos = next(pos for pos, ch in markers if ch == "S")
    left = {pos for pos, ch in markers if ch == "*"}
    total = len(left)
    steps = blocked = 0
    state = "playing" if budget else "lost"
    for move in moves.upper():
        if state != "playing":
            break
        dx, dy = _DIRS[move]
        nxt = pos[0] + dx, pos[1] + dy
        if _cell(rows, *nxt) in (None, "#"):
            blocked += 1
            continue
        pos = nxt
        steps += 1
        left.discard(pos)
        if not left and rows[pos[1]][pos[0]] == "E":
            state = "won"
        elif steps >= budget:
            state = "lost"
    return {"state": state, "position": list(pos), "collected": total - len(left),
            "remaining": budget - steps, "steps": steps, "blocked": blocked}


def _check(p, ctx):
    course = _level(ctx, p["level"])
    rows, moves = course["rows"], p.get("moves", "")
    if len(moves) > 65536 or not re.fullmatch("[udlrUDLR]*", moves):
        raise ValueError("moves 请使用 U、D、L、R，最多 65536 个字符")
    report = _solve(rows)
    cost = report["shortest_steps"]
    budget = course.get("budget", _budget(cost))
    report.update({"budget": budget, "solvable": 0 <= cost <= budget,
                   "simulation": _simulate(rows, budget, moves)})
    return {**report, "report": _write_json(ctx.out("replay.json"), report)}


def _tiles(size):
    """Generate all sixteen cardinal wall variants and an open water tile."""
    from PIL import Image, ImageDraw
    tiles = []
    for mask in range(17):
        cell = Image.new("RGBA", (32, 32), "#091a30")
        d = ImageDraw.Draw(cell)
        if mask == 16:
            d.line((10, 16, 15, 16), "#19344b")
            d.line((17, 15, 20, 15), "#19344b")
            d.point((23, 8), "#234159")
            d.line((0, 0, 31, 0), "#0c2037")
            d.line((0, 0, 0, 31), "#0c2037")
        else:
            # The arms meet edge-to-edge. A narrow shadow makes the reef sit above water.
            for inset, offset, color in ((2, 3, "#040e1d"), (2, 1, "#27536a"),
                                          (2, -1, "#4e8793"), (3, 0, "#235068")):
                a, b = inset, 31 - inset
                c, e = a + offset, b + offset
                d.rounded_rectangle((a, c, b, e), 5, fill=color)
                if mask & 1:
                    d.rectangle((a, 0, b, 16), color)
                if mask & 2:
                    d.rectangle((16, c, 31, e), color)
                if mask & 4:
                    d.rectangle((a, 16, b, 31), color)
                if mask & 8:
                    d.rectangle((0, c, 16, e), color)
            d.line((8, 9, 11, 9), "#34647a")
            d.line((12, 8, 14, 8), "#34647a")
            d.line((20, 20, 23, 20), "#1e445d")
            d.point((21, 22), "#1c435a")
        tiles.append(cell.resize((size, size), Image.Resampling.NEAREST))
    return tiles


def _indices(rows):
    result = []
    for y, row in enumerate(rows):
        for x, token in enumerate(row):
            if token != "#":
                result.append(16)
                continue
            result.append(sum(1 << i for i, (dx, dy) in enumerate(_DIRS.values())
                              if _cell(rows, x + dx, y + dy) == "#"))
    return result


def _strip(images):
    from PIL import Image
    w, h = images[0].size
    strip = Image.new("RGBA", (w * len(images), h))
    for i, tile in enumerate(images):
        strip.paste(tile, (i * w, 0))
    return strip


def _terrain(rows, tiles):
    from PIL import Image
    size = tiles[0].width
    width = len(rows[0])
    result = Image.new("RGBA", (size * width, size * len(rows)))
    for index, tile in enumerate(_indices(rows)):
        result.paste(tiles[tile], (index % width * size, index // width * size))
    return result


def _poster(rows, terrain, avatar=None):
    from PIL import Image, ImageDraw
    size = terrain.width // len(rows[0])
    result = terrain.copy()
    d = ImageDraw.Draw(result)
    if avatar is None:
        avatar = _ship("#5cedcd", "#ffc665", 1)[0]
    for (x, y), token in _markers(rows):
        left, top = x * size, y * size
        cx, cy, r = left + size // 2, top + size // 2, size // 3
        if token == "S":
            result.alpha_composite(avatar.resize((size, size), Image.Resampling.NEAREST), (left, top))
        elif token == "*":
            for radius, color in ((r, "#754b26"), (r-2, "#ffb448"), (r//3, "#fff9d4")):
                d.polygon([(cx, cy-radius), (cx+radius, cy), (cx, cy+radius), (cx-radius, cy)], color)
        else:
            d.ellipse((cx-r, cy-r, cx+r, cy+r), fill="#144844", outline="#75f1ce", width=max(2, r//4))
            d.line((cx-r//4, cy-r//2, cx+r//3, cy, cx-r//4, cy+r//2), fill="#d9fff3", width=max(1, r//5))
    return result


def _tilemap(p, ctx):
    rows = _level(ctx, p["level"])["rows"]
    w, h, size = len(rows[0]), len(rows), p.get("tile_size", 32)
    if "tileset" in p:
        strip, = _pngs(ctx, [p["tileset"]])
        if strip.size != (17 * size, size):
            raise ValueError("自定义瓦片图应为横排 17 格，单格边长等于 tile_size")
        tiles = [strip.crop((i * size, 0, (i + 1) * size, size)) for i in range(17)]
    else:
        tiles = _tiles(size)
        strip = _strip(tiles)
    image, tilemap, bundle = ctx.out("reef.png"), ctx.out("course.tmj"), ctx.out("tiled.zip")
    preview = ctx.out("preview.png")
    strip.save(image)
    _poster(rows, _terrain(rows, tiles)).save(preview)
    kinds = {"S": "spawn", "E": "exit", "*": "beacon"}
    objects = [{"id": i, "name": f"{kinds[ch]}_{i}", "type": kinds[ch], "point": True, "rotation": 0,
                "visible": True, "width": 0, "height": 0, "x": (x + 0.5) * size, "y": (y + 0.5) * size}
               for i, ((x, y), ch) in enumerate(_markers(rows), 1)]
    common = {"x": 0, "y": 0, "opacity": 1, "visible": True}
    layers = [
        {**common, "type": "tilelayer", "name": "Terrain", "id": 1, "width": w, "height": h,
         "data": [tile + 1 for tile in _indices(rows)]},
        {**common, "type": "objectgroup", "name": "Markers", "id": 2, "draworder": "topdown", "objects": objects},
    ]
    tileset = {"firstgid": 1, "name": "Reef", "image": image.name, "imagewidth": strip.width,
               "imageheight": strip.height, "tilewidth": size, "tileheight": size, "spacing": 0, "margin": 0,
               "columns": 17, "tilecount": 17,
               "tiles": [{"id": i, "properties": [{"name": "solid", "type": "bool", "value": i < 16}]}
                         for i in range(17)]}
    data = {"type": "map", "version": "1.10", "orientation": "orthogonal", "renderorder": "right-down",
            "infinite": False, "tilewidth": size, "tileheight": size, "width": w, "height": h,
            "layers": layers, "tilesets": [tileset], "nextlayerid": 3, "nextobjectid": len(objects) + 1}
    _write_json(tilemap, data)
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in (tilemap, image):
            archive.write(item, item.name)
    return {"map": str(tilemap), "tileset": str(image), "preview": str(preview), "bundle": str(bundle),
            "width": w, "height": h}


def _uri(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode("ascii")


def _export(p, ctx):
    from PIL import Image
    course = _level(ctx, p["level"]) if "level" in p else {"rows": _DEMO}
    rows = course["rows"]
    answer = _solve(rows)
    steps = answer["shortest_steps"]
    budget = course.setdefault("budget", _budget(steps))
    if steps < 0 or steps > budget:
        raise ValueError("信标或终点不可达，或步数不足。请先用 game.level_check 检查关卡")
    if "frames" in p:
        raw = _pngs(ctx, p["frames"], same_size=True, max_side=512)
        frames = []
        for frame in raw:
            tile = Image.new("RGBA", (64, 64))
            ratio = 64 / max(frame.size)
            frame = frame.resize((max(1, round(frame.width * ratio)), max(1, round(frame.height * ratio))),
                                 Image.Resampling.NEAREST)
            tile.paste(frame, ((64 - frame.width) // 2, (64 - frame.height) // 2))
            frames.append(tile)
    else:
        frames = _ship("#5cedcd", "#ffc665", 2)
    terrain = _terrain(rows, _tiles(32))
    preview = ctx.out("preview.png")
    _poster(rows, terrain, frames[0]).save(preview)
    data = {**course, "title": p.get("title", "潮灯航线"), "hints": p.get("hints", True),
            "terrain": _uri(terrain), "avatar": _uri(_strip(frames)), "frameCount": len(frames), "best": steps}
    # The course is data only. No user input is interpolated into executable code.
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    assets = ctx.root / "resources" / "game"
    script = "\n".join((assets / name).read_text(encoding="utf-8") for name in ("engine.js", "view.js"))
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    template = (assets / "index.html").read_text(encoding="utf-8")
    html = template.replace("@@HASH@@", digest).replace("@@SCRIPT@@", script).replace("@@DATA@@", payload)
    path = ctx.out("tidelight.html")
    path.write_text(html, encoding="utf-8", newline="\n")
    return {"html": str(path), "level": _write_json(ctx.out("level.json"), course), "preview": str(preview),
            "shortest_steps": steps, "budget": budget, "beacons": answer["beacons"]}


def run(op: str, p: dict, ctx) -> dict:
    actions = {"game.sprite_create": _create, "game.atlas_pack": _pack, "game.atlas_unpack": _unpack,
               "game.sprite_slice": _slice, "game.sprite_preview": _preview, "game.level_generate": _generate,
               "game.level_check": _check, "game.tilemap_export": _tilemap, "game.export_web": _export}
    if op not in actions:
        raise ValueError("Unknown game operation")
    return actions[op](p, ctx)
