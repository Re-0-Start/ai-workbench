"""Offline Godot 4.4 project handoff and sprite interchange for the game pack."""
import base64
import binascii
import json
import math
from pathlib import Path
import re
import struct
import zipfile

from . import game


def _file(description):
    return {"type": "string", "format": "file", "description": description}


_ART = {
    "frames": {"type": "array", "items": _file("单帧 PNG"), "minItems": 1, "maxItems": 128,
               "description": "同尺寸 PNG 序列。也可改传 sheet 和 manifest。省略素材时使用原创潜航器"},
    "sheet": _file("game.atlas_pack 的 atlas 或 game.sprite_preview 的 sheet，需同时提供 manifest"),
    "manifest": _file("同一张图的未旋转、未裁边 frames JSON。若有 animation，保留原始时序"),
    "fps": {"type": "integer", "minimum": 1, "maximum": 60, "default": 8,
            "description": "没有 animation 时的播放帧率。时长按累计时间分配到毫秒"},
    "pixels_per_unit": {"type": "integer", "minimum": 1, "maximum": 4096, "default": 32,
                        "description": "Unity Sprite.Create 对应的每单位像素数"},
}
_ART_OUTPUTS = ["project", "scene", "sprite_frames", "sheet", "manifest", "unity", "bundle",
                "count", "duration_ms"]
_CLIP = r"^[A-Za-z_][A-Za-z0-9_]{0,31}$"
SPECS = {
    "game.export_godot": {
        "summary": "导出可编辑的 Godot 4.4 迷宫游戏工程 / playable Godot game project",
        "engine": "Python + Pillow + Godot 4.4 TSCN/TRES writer",
        "tags": ["游戏", "游戏引擎", "Godot", "关卡", "瓦片地图", "精灵动画", "GDScript", "TileMapLayer"],
        "inputs": {**_ART, "level": _file("game.level_generate 的 level 或 UTF-8 文本，省略时使用教学关"),
                   "tileset": _file("可选，game.tilemap_export 生成的 544×32 横排 17 格 PNG")},
        "required": [],
        "outputs": [*_ART_OUTPUTS, "level", "script", "tiles", "tileset", "preview",
                    "budget", "shortest_steps"],
        "requires": ["py:PIL", "resource:gamebridge/tidelight.gd"],
        "example": {"fps": 8},
    },
    "game.godot_level": {
        "summary": "从导出后重绘的 Godot 场景还原关卡并求解 / recover and solve editable Godot tiles",
        "engine": "Python + Godot TileMapLayer v0 reader",
        "tags": ["游戏", "游戏引擎", "Godot", "关卡", "地图", "回读", "TSCN", "TileMapLayer", "寻路"],
        "inputs": {"scene": _file("game.export_godot 的 main.tscn。仅解析本工具两层地图和步数，不加载脚本")},
        "required": ["scene"],
        "outputs": ["level", "width", "height", "budget", "shortest_steps", "solution", "solvable", "connected"],
        "requires": [],
        "example": {"scene": "main.tscn"},
    },
    "game.sprite_bridge": {
        "summary": "精灵跨引擎交付 / Godot SpriteFrames project, PixiJS spritesheet and Unity Sprite.Create data",
        "engine": "Python + Pillow + Godot 4.4 TRES / PixiJS / Unity JSON",
        "tags": ["游戏", "游戏引擎", "动画", "精灵", "图集", "Godot", "SpriteFrames", "Unity", "PixiJS"],
        "inputs": {**_ART, "clip": {"type": "string", "pattern": _CLIP, "default": "swim",
                                    "description": "动画名，以字母或下划线开头，最多 32 个英文字符、数字或下划线"},
                   "loop": {"type": "boolean", "default": True, "description": "循环播放"}},
        "required": [],
        "outputs": list(_ART_OUTPUTS),
        "requires": ["py:PIL"],
        "example": {"clip": "swim", "fps": 12},
    },
}


def _save(path, text):
    path.write_text(text.rstrip() + "\n", encoding="utf-8", newline="\n")
    return str(path)


def _json(path, value):
    return _save(path, json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2))


def _image(path, image):
    image.save(path, format="PNG")
    return str(path)


def _bundle(ctx, result):
    # Every file here was created in the current step, with a fixed local name.
    paths = sorted((Path(v) for v in result.values() if isinstance(v, str)), key=lambda x: x.name)
    bundle = ctx.out("godot.zip")
    with zipfile.ZipFile(bundle, "w") as archive:
        for path in paths:
            item = zipfile.ZipInfo(path.name, (2000, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    return {**result, "bundle": str(bundle)}


def _project(scene, width, height):
    scale = min(1.5, 1120 / width, 720 / height)
    return f'''config_version=5

[application]
config/name="Tidelight"
run/main_scene="res://{scene}"
config/features=PackedStringArray("4.4", "GL Compatibility")

[display]
window/size/viewport_width={width}
window/size/viewport_height={height}
window/size/window_width_override={round(width * scale)}
window/size/window_height_override={round(height * scale)}
window/stretch/mode="viewport"
window/stretch/aspect="keep"

[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
environment/defaults/default_clear_color=Color(0.016, 0.051, 0.102, 1)
'''


def _grid(images):
    from PIL import Image

    w, h = images[0].size
    count = len(images)
    choices = [(max(c * w, math.ceil(count / c) * h), c)
               for c in range(1, count + 1) if c * w <= 4096 and math.ceil(count / c) * h <= 4096]
    if not choices:
        raise ValueError("无法将这些帧放入 4096×4096 的图集，请缩小单帧尺寸")
    cols = min(choices)[1]
    sheet = Image.new("RGBA", (cols * w, math.ceil(count / cols) * h))
    rects = []
    for i, im in enumerate(images):
        x, y = i % cols * w, i // cols * h
        sheet.paste(im, (x, y))
        rects.append((x, y, w, h))
    return sheet, rects


def _read_atlas(ctx, p):
    data = game._parse_json(game._read_text(ctx.file(p["manifest"])))
    entries = data.get("frames")
    if not isinstance(entries, dict) or not 1 <= len(entries) <= 128:
        raise ValueError("清单应含 1 到 128 帧，frames 必须按名称索引")
    sheet, = game._pngs(ctx, [p["sheet"]])
    meta = data.get("meta", {})
    if not isinstance(meta, dict) or ("size" in meta and meta["size"] != {"w": sheet.width, "h": sheet.height}):
        raise ValueError("清单中的图集尺寸与 PNG 不匹配")
    rects, indices = [], {}
    area = 0
    # Resolve labels to numbers immediately. Never open meta.image or embed a label in a scene.
    for name, frame in entries.items():
        if (not name or len(name) > 512 or not isinstance(frame, dict)
                or frame.get("rotated", False) is not False or frame.get("trimmed", False) is not False
                or not isinstance(frame.get("frame"), dict)):
            raise ValueError("需要未旋转且未裁边的矩形帧")
        x, y, w, h = (frame["frame"].get(k) for k in ("x", "y", "w", "h"))
        if (not all(type(n) is int for n in (x, y, w, h)) or min(x, y) < 0 or min(w, h) <= 0
                or x + w > sheet.width or y + h > sheet.height):
            raise ValueError("清单中的帧坐标无效或越界")
        area += w * h
        if area > 4096 ** 2:
            raise ValueError("全部帧的总面积超过 4096²")
        indices[name] = len(rects)
        rects.append((x, y, w, h))
    timeline = []
    if "animation" in data:
        events = data["animation"]
        if not isinstance(events, list) or not 1 <= len(events) <= 256:
            raise ValueError("animation 应含 1 至 256 个事件")
        for item in events:
            if (not isinstance(item, dict) or not isinstance(item.get("frame"), str)
                    or item["frame"] not in indices or type(item.get("duration_ms")) is not int
                    or not 10 <= item["duration_ms"] <= 60000):
                raise ValueError("动画需引用已有帧，duration_ms 应为 10 至 60000 的整数")
            timeline.append((indices[item["frame"]], item["duration_ms"]))
    return sheet, rects, timeline


def _sprites(p, ctx):
    fps = p.get("fps", 8)
    if type(fps) is not int or not 1 <= fps <= 60:
        raise ValueError("fps 应在 1 至 60 之间")
    if "sheet" in p or "manifest" in p:
        if "sheet" not in p or "manifest" not in p or "frames" in p:
            raise ValueError("请提供 frames 或一组 sheet 和 manifest")
        sheet, rects, timeline = _read_atlas(ctx, p)
    else:
        images = (game._pngs(ctx, p["frames"], same_size=True) if "frames" in p
                  else game._ship("#5cedcd", "#ffc665", 2))
        sheet, rects = _grid(images)
        timeline = []
    if not timeline:
        timeline = [(i, round((i + 1) * 1000 / fps) - round(i * 1000 / fps)) for i in range(len(rects))]
    return sheet, rects, timeline


def _sprite_resource(rects, timeline, clip, loop, fps):
    lines = [f'[gd_resource type="SpriteFrames" load_steps={len(rects) + 2} format=3]', "",
             '[ext_resource type="Texture2D" path="res://atlas.png" id="1_sheet"]', ""]
    for i, (x, y, w, h) in enumerate(rects):
        lines.extend([f'[sub_resource type="AtlasTexture" id="AtlasTexture_{i}"]',
                      'atlas = ExtResource("1_sheet")', f"region = Rect2({x}, {y}, {w}, {h})",
                      "filter_clip = true", ""])
    # Godot duration is a multiplier of 1/speed, not an absolute time.
    frames = ['{"duration": ' + str(ms * fps / 1000) + f', "texture": SubResource("AtlasTexture_{i}")' + '}'
              for i, ms in timeline]
    lines.extend(["[resource]", 'animations = [{', '"frames": [', ",\n".join(frames), '],',
                  f'"loop": {json.dumps(loop)},', f'"name": &"{clip}",', f'"speed": {fps}.0', '}]'])
    return "\n".join(lines)


def _write_sprites(p, ctx):
    clip, loop = p.get("clip", "swim"), p.get("loop", True)
    if not isinstance(clip, str) or not re.fullmatch(_CLIP, clip) or type(loop) is not bool:
        raise ValueError("动画名称或循环设置无效")
    sheet, rects, timeline = _sprites(p, ctx)
    names = [f"frame_{i + 1:03d}.png" for i in range(len(rects))]
    events = [{"frame": names[i], "duration_ms": ms} for i, ms in timeline]
    atlas = {"frames": {names[i]: game._frame(*rect) for i, rect in enumerate(rects)},
             "meta": game._metadata("atlas.png", sheet.size),
             "animations": {clip: [e["frame"] for e in events]}, "animation": events, "loop": loop}
    unity = {"schema": "aiwb.unity.sprite-create.v1", "texture": "atlas.png", "origin": "bottom-left",
             "width": sheet.width, "height": sheet.height, "pixelsPerUnit": p.get("pixels_per_unit", 32),
             "sprites": [{"name": names[i], "pivot": {"x": 0.5, "y": 0.5},
                          "rect": {"x": x, "y": sheet.height - y - h, "width": w, "height": h}}
                         for i, (x, y, w, h) in enumerate(rects)],
             "clip": clip, "loop": loop, "animation": events}
    resource = _sprite_resource(rects, timeline, clip, loop, p.get("fps", 8))
    result = {"sheet": _image(ctx.out("atlas.png"), sheet),
              "manifest": _json(ctx.out("atlas.json"), atlas),
              "unity": _json(ctx.out("unity.json"), unity),
              "sprite_frames": _save(ctx.out("sprite_frames.tres"), resource),
              "count": len(timeline), "duration_ms": sum(ms for _, ms in timeline)}
    x, y, w, h = rects[timeline[0][0]]
    extent = max(max(rects[i][2:]) for i, _ in timeline)
    return result, sheet.crop((x, y, x + w, y + h)), extent


def _actor(clip, x, y, scale):
    return f'''texture_filter = 1
position = Vector2({x}, {y})
scale = Vector2({scale:.9f}, {scale:.9f})
sprite_frames = ExtResource("1_sprite")
animation = &"{clip}"
autoplay = "{clip}"
'''


def _sprite_bridge(p, ctx):
    out, _, extent = _write_sprites(p, ctx)
    scene = '''[gd_scene load_steps=2 format=3]

[ext_resource type="SpriteFrames" path="res://sprite_frames.tres" id="1_sprite"]

[node name="Player" type="AnimatedSprite2D"]
''' + _actor(p.get("clip", "swim"), 320, 180, 288 / extent)
    out["scene"] = _save(ctx.out("sprite.tscn"), scene)
    out["project"] = _save(ctx.out("project.godot"), _project("sprite.tscn", 640, 360))
    return _bundle(ctx, out)


_CELL = struct.Struct("<hhHHHH")
_MARKERS = {"S": 17, "*": 18, "E": 19}


def _layer(name, cells):
    # TileMapLayer binary layout v0. Map XY, source ID, atlas XY, alternative.
    payload = bytes(2) + b"".join(_CELL.pack(x, y, 0, column, 0, 0) for x, y, column in cells)
    blob = base64.b64encode(payload).decode("ascii")
    return f'''[node name="{name}" type="TileMapLayer" parent="Board"]
tile_map_data = PackedByteArray("{blob}")
tile_set = ExtResource("2_tiles")
'''


def _tile_resource():
    definitions = "\n".join(f"{i}:0/0 = 0" for i in range(20))
    return f'''[gd_resource type="TileSet" load_steps=3 format=3]

[ext_resource type="Texture2D" path="res://tiles.png" id="1_tiles"]

[sub_resource type="TileSetAtlasSource" id="TileSetAtlasSource_0"]
texture = ExtResource("1_tiles")
texture_region_size = Vector2i(32, 32)
{definitions}

[resource]
tile_size = Vector2i(32, 32)
sources/0 = SubResource("TileSetAtlasSource_0")
'''


def _label(name, text, top, width, size, color):
    return f'''[node name="{name}" type="Label" parent="."]
offset_top = {top}.0
offset_right = {width}.0
offset_bottom = {top + size + 8}.0
theme_override_colors/font_color = Color({color}, 1)
theme_override_font_sizes/font_size = {size}
text = "{text}"
horizontal_alignment = 1
'''


def _main_scene(course, extent, width, height):
    rows = course["rows"]
    cols = len(rows[0])
    left, top = (width - cols * 32) // 2, (height - len(rows) * 32) // 2 + 12
    terrain = _layer("Terrain", ((i % cols, i // cols, tile) for i, tile in enumerate(game._indices(rows))))
    markers = _layer("Markers", ((x, y, _MARKERS[ch]) for (x, y), ch in game._markers(rows)))
    actor = _actor("swim", 0, 0, 32 / extent)
    title = _label("Title", "T I D E L I G H T", 14, width, 24, "0.376, 0.929, 0.841")
    status = _label("Status", "Collect the beacons, then reach the gate", 48, width, 18, "1, 0.825, 0.52")
    help_line = _label("Help", "WASD / Arrows  ·  Click a neighbor  ·  Z Undo  ·  R Restart",
                       height - 41, width, 16, "0.67, 0.803, 0.91")
    seed = f'metadata/seed = {course["seed"]}\n' if "seed" in course else ""
    return f'''[gd_scene load_steps=4 format=3]

[ext_resource type="SpriteFrames" path="res://sprite_frames.tres" id="1_sprite"]
[ext_resource type="TileSet" path="res://tiles.tres" id="2_tiles"]
[ext_resource type="Script" path="res://tidelight.gd" id="3_game"]

[node name="Tidelight" type="Node2D"]
texture_filter = 1
script = ExtResource("3_game")
move_budget = {course["budget"]}
{seed}
[node name="Board" type="Node2D" parent="."]
position = Vector2({left}, {top})

{terrain}
{markers}
[node name="Player" type="AnimatedSprite2D" parent="Board"]
visible = false
{actor}
{title}
{status}
{help_line}'''


def _export(p, ctx):
    from PIL import Image

    course = game._level(ctx, p["level"]) if "level" in p else {"rows": game._DEMO}
    rows = course["rows"]
    steps = game._solve(rows)["shortest_steps"]
    budget = course.setdefault("budget", game._budget(steps))
    if steps < 0 or steps > budget:
        raise ValueError("目标不可达或步数不足，请先用 game.level_check 核对关卡")
    if "tileset" in p:
        source, = game._pngs(ctx, [p["tileset"]])
        if source.size != (544, 32):
            raise ValueError("tileset 应为 17 格横排的 544×32 PNG")
        terrain = [source.crop((i * 32, 0, (i + 1) * 32, 32)) for i in range(17)]
    else:
        terrain = game._tiles(32)
    result, avatar, extent = _write_sprites(p, ctx)
    avatar_tile = Image.new("RGBA", (extent, extent))
    avatar_tile.paste(avatar, ((extent - avatar.width) // 2, (extent - avatar.height) // 2))
    avatar_tile = avatar_tile.resize((32, 32), Image.Resampling.NEAREST)
    icons = game._poster(["S*E"], Image.new("RGBA", (96, 32)), avatar_tile)
    tiles = game._strip(terrain + [icons.crop((i * 32, 0, (i + 1) * 32, 32)) for i in range(3)])
    preview = game._poster(rows, game._terrain(rows, terrain), avatar_tile)
    width, height = max(640, 32 * len(rows[0]) + 48), max(360, 32 * len(rows) + 152)
    script = (ctx.root / "resources/gamebridge/tidelight.gd").read_text(encoding="utf-8")
    result.update(project=_save(ctx.out("project.godot"), _project("main.tscn", width, height)),
                  scene=_save(ctx.out("main.tscn"), _main_scene(course, extent, width, height)),
                  script=_save(ctx.out("tidelight.gd"), script), tileset=_save(ctx.out("tiles.tres"), _tile_resource()),
                  tiles=_image(ctx.out("tiles.png"), tiles), preview=_image(ctx.out("preview.png"), preview),
                  level=_json(ctx.out("level.json"), course), budget=budget, shortest_steps=steps)
    return _bundle(ctx, result)


def _scene_fields(text):
    """Read only the fields our game uses. Never resolve any project resource references."""
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(";")]
    if not lines or not re.fullmatch(r"\[gd_scene\b[^]]*\bformat=3\b[^]]*\]", lines[0]):
        raise ValueError("需要 Godot 4 格式的 main.tscn")
    nodes = {}
    selected = None
    for line in lines[1:]:
        if line.startswith("["):
            selected = None
            if line.startswith("[gd_scene"):
                raise ValueError("场景头重复")
            if not line.startswith("[node "):
                continue
            fields = re.findall(r'\s(name|type|parent)="([^"]*)"', line)
            attrs = dict(fields)
            # Do not let a later duplicate turn a relevant node into an ignored one.
            if len(fields) != len(attrs):
                names = {value for key, value in fields if key == "name"}
                if names.intersection(("Tidelight", "Terrain", "Markers")):
                    raise ValueError("场景节点的 name、type 或 parent 属性重复")
            name = attrs.get("name")
            if name == "Tidelight" and attrs.get("type") == "Node2D" and "parent" not in attrs:
                selected = name
            elif (name in ("Terrain", "Markers") and attrs.get("type") == "TileMapLayer"
                  and attrs.get("parent") == "Board"):
                selected = name
            if selected is not None:
                if selected in nodes:
                    raise ValueError(f"重复节点 {selected}")
                nodes[selected] = {}
        elif selected is not None:
            key, _, value = line.partition("=")
            key = key.strip()
            if key in ("move_budget", "metadata/seed", "tile_map_data"):
                if key in nodes[selected]:
                    raise ValueError(f"重复属性 {key}")
                nodes[selected][key] = value.strip()
    if set(nodes) != {"Tidelight", "Terrain", "Markers"}:
        raise ValueError("需要 Tidelight 根节点及 Board 下的 Terrain、Markers 两个 TileMapLayer")
    return nodes


def _cells(node, low, high):
    raw = node.get("tile_map_data", "")
    match = re.fullmatch(r"PackedByteArray\((.*)\)", raw)
    if not match:
        raise ValueError("无法找到单行 PackedByteArray 地图数据")
    body = match[1].strip()
    try:
        if body.startswith('"') and body.endswith('"'):
            data = base64.b64decode(body[1:-1], validate=True)
        else:
            values = body.split(",")
            if len(values) > 2 + 49 * 35 * _CELL.size or not all(
                    re.fullmatch(r"[0-9]{1,3}", v.strip()) for v in values):
                raise ValueError
            data = bytes(map(int, values))
    except (ValueError, binascii.Error) as exc:
        raise ValueError("地图字节格式错误") from exc
    if (data[:2] != bytes(2) or (len(data) - 2) % _CELL.size
            or not 1 <= (len(data) - 2) // _CELL.size <= 49 * 35):
        raise ValueError("地图格式版本、记录长度或格数不符")
    result = {}
    for x, y, source, col, row, alternative in _CELL.iter_unpack(data[2:]):
        if (not 0 <= x < 49 or not 0 <= y < 35 or (x, y) in result or source or row
                or alternative or not low <= col <= high):
            raise ValueError("格子越界、重复或使用了不支持的图块")
        result[x, y] = col
    return result


def _recover(p, ctx):
    nodes = _scene_fields(game._read_text(ctx.file(p["scene"])))
    terrain, markers = _cells(nodes["Terrain"], 0, 16), _cells(nodes["Markers"], 17, 19)
    width = max(x for x, _ in terrain) + 1
    height = max(y for _, y in terrain) + 1
    if len(terrain) != width * height or any(terrain.get(pos) != 16 for pos in markers):
        raise ValueError("地形需从 (0,0) 起铺满矩形，标记只能放在通路上")
    if (list(markers.values()).count(17) != 1 or list(markers.values()).count(19) != 1 or len(markers) > 10):
        raise ValueError("需要一个起点、一个出口和至多八个信标")
    symbols = {i: ch for ch, i in _MARKERS.items()}
    rows = ["".join(symbols.get(markers.get((x, y)), "." if terrain[x, y] == 16 else "#")
                    for x in range(width)) for y in range(height)]
    course = {"rows": rows}
    for prop, key, low, high in (("move_budget", "budget", 1, 65535), ("metadata/seed", "seed", 0, 2147483647)):
        if key == "seed" and prop not in nodes["Tidelight"]:
            continue
        value = nodes["Tidelight"].get(prop, "")
        if not re.fullmatch(r"[0-9]{1,10}", value) or not low <= int(value) <= high:
            raise ValueError(f"{prop} 应为 {low} 至 {high} 的整数")
        course[key] = int(value)
    solution = game._solve(rows)
    return {**solution, "level": _json(ctx.out("level.json"), course), "budget": course["budget"],
            "width": width, "height": height, "solvable": 0 <= solution["shortest_steps"] <= course["budget"]}


def run(op: str, p: dict, ctx) -> dict:
    actions = {"game.export_godot": _export, "game.sprite_bridge": _sprite_bridge,
               "game.godot_level": _recover}
    if op not in actions:
        raise ValueError("Unknown game bridge operation")
    return actions[op](p, ctx)
