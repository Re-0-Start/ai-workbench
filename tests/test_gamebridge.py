"""Passive checks of Godot 4 text resources, tile payloads and sprite timing."""
import ast
import base64
import configparser
import hashlib
import json
from pathlib import Path
import re
import tempfile
import unittest
import zipfile

from tests.support import Sandbox
from aiwb.base import input_schema, validate
from packs import game, gamebridge
from PIL import Image, PngImagePlugin


def read(path):
    return Path(path).read_text(encoding="utf-8")


def load(path):
    return json.loads(read(path))


def decode_layer(scene, layer):
    """Check the Godot v0 little-endian layout independently of the pack's codec."""
    section = scene.split('[node name="' + layer + '"', 1)[1].split("[node ", 1)[0]
    encoded = re.search(r'tile_map_data = PackedByteArray\("([^"]+)"\)', section)[1]
    data = base64.b64decode(encoded, validate=True)
    if data[:2] != bytes(2) or len(data) % 12 != 2:
        raise AssertionError("Invalid v0 map")
    fields = [int.from_bytes(data[i:i + 2], "little") for i in range(2, len(data), 2)]
    result = {}
    for x, y, source, col, row, alternative in zip(*[iter(fields)] * 6):
        if (x, y) in result or source or row or alternative:
            raise AssertionError("Invalid tile identifiers")
        result[x, y] = col
    return result


def parse_frames(resource):
    """Use JSON with explicit translation only of known Godot Variant tokens."""
    parts = resource.split("[resource]\nanimations = ")
    if len(parts) != 2:
        raise AssertionError("Missing SpriteFrames animations")
    regions = {
        name: ast.literal_eval(rect)
        for name, rect in re.findall(
            r'\[sub_resource type="AtlasTexture" id="(\w+)"\]\s+'
            r'atlas = ExtResource\("1_sheet"\)\s+region = Rect2(\([\d, ]+\))', parts[0])
    }
    timeline = re.sub(r'SubResource\("(\w+)"\)', r'"\1"', parts[1]).replace('&"', '"')
    animation, = json.loads(timeline)
    return regions, animation


class GameBridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ctx = Sandbox(self.root)
        self.counter = 0

    def write(self, name, data):
        path = self.root / name
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return str(path)

    def action(self, op, **params):
        self.counter += 1
        self.ctx.output = self.root / str(self.counter)
        self.ctx.output.mkdir()
        op = "game." + op
        package = game if op in game.SPECS else gamebridge
        spec = package.SPECS[op]
        validate(params, input_schema(spec), ctx=self.ctx)
        result = package.run(op, params, self.ctx)
        self.assertTrue(set(spec["outputs"]) <= result.keys())
        json.dumps(result, allow_nan=False)
        return result

    def check_bundle(self, result):
        with zipfile.ZipFile(result["bundle"]) as archive:
            names = archive.namelist()
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(names), len(set(names)))
            self.assertIn("project.godot", names)
            for name in names:
                self.assertRegex(name, r"^[a-z0-9_]+\.[a-z]+$")
                data = archive.read(name)
                self.assertEqual(data, Path(result["project"]).with_name(name).read_bytes())
                if name.endswith((".tscn", ".tres")):
                    text = data.decode()
                    self.assertRegex(text.splitlines()[0], r" format=3\]$")
                    declarations = re.findall(r'\[(?:sub|ext)_resource\s+.+?id="(\w+)"\]', text)
                    self.assertEqual(len(declarations), len(set(declarations)))
                    self.assertEqual(int(re.search(r"load_steps=(\d+)", text)[1]), len(declarations) + 1)
                    refs = re.findall(r'(?:Ext|Sub)Resource\("(\w+)"\)', text)
                    self.assertEqual(set(declarations), set(refs))
                    for uri in re.findall('path="([^"]+)"', text):
                        self.assertTrue(uri.startswith("res://"))
                        self.assertIn(uri[6:], names)
            settings = configparser.ConfigParser()
            settings.read_string("[root]\n" + archive.read("project.godot").decode())
            self.assertEqual(settings.getint("root", "config_version"), 5)
            self.assertEqual(json.loads(settings["application"]["run/main_scene"]),
                             "res://" + Path(result["scene"]).name)
            self.assertEqual(settings["rendering"]["renderer/rendering_method"], '"gl_compatibility"')
            self.assertEqual(settings["display"]["window/stretch/aspect"], '"keep"')
        return names

    def test_playable_project_dependencies_and_fixed_logic(self):
        demo = self.action("export_godot")
        self.assertEqual((demo["shortest_steps"], demo["budget"]), (46, 63))
        entries = self.check_bundle(demo)
        self.assertIn("tidelight.gd", entries)
        self.assertIn("tiles.tres", entries)
        script = read(demo["script"])
        self.assertEqual(script, read(self.ctx.root / "resources/gamebridge/tidelight.gd"))
        check = load(self.ctx.root / "resources/gamebridge/parser-check.json")["check"]
        self.assertEqual(check["script_sha256_utf8_lf"], hashlib.sha256(script.encode()).hexdigest())
        self.assertEqual(check["functions"], len(re.findall(r"^func ", script, re.M)))
        self.assertNotRegex(script, r"@tool|OS\.|FileAccess|ResourceLoader|HTTP|load\(|eval\(")
        scene = read(demo["scene"])
        for path in re.findall(r"\$([A-Za-z0-9_/]+)", script):
            parent, _, name = path.rpartition("/")
            self.assertRegex(scene, rf'\[node name="{name}" .*parent="{re.escape(parent or ".")}"')
        for key in ("KEY_W", "KEY_UP", "KEY_R", "KEY_Z", "KEY_RIGHT", "KEY_DOWN", "KEY_LEFT"):
            self.assertIn(key, script)
        for token in ("erase_cell", "map_to_local", "get_cell_atlas_coords", "set_cell"):
            self.assertIn(token, script)
        self.assertIn('type="AnimatedSprite2D"', scene)
        self.assertIn('autoplay = "swim"', scene)
        strip = read(demo["tileset"])
        self.assertEqual(re.findall(r"^(\d+):0/0 = 0$", strip, re.M), list(map(str, range(20))))
        with Image.open(demo["tiles"]) as tiles:
            self.assertEqual(tiles.size, (640, 32))
            for x in (17, 18, 19):
                marker = tiles.crop((x * 32, 0, (x + 1) * 32, 32))
                self.assertEqual(marker.getchannel("A").getextrema(), (0, 255))
        other = self.action("export_godot", level=self.write("new.json", {
            "rows": ["SE*"], "budget": 3, "script": 'evil.gd"\n[autoload]'}))
        self.assertEqual(read(demo["script"]), read(other["script"]))
        self.assertNotIn("evil", read(other["scene"]) + read(other["project"]) + read(other["level"]))
        self.assertEqual(other["shortest_steps"], 3)
        self.assertEqual(Path(demo["bundle"]).read_bytes(),
                         Path(self.action("export_godot")["bundle"]).read_bytes())

    def test_exact_tiles_and_custom_art(self):
        level = self.write("course", "S*E")
        asset = self.root / "terrain.png"
        Image.new("RGBA", (544, 32), "#7852ab").save(asset)
        build = self.action("export_godot", level=level, tileset=str(asset))
        with Image.open(build["tiles"]) as tiles, Image.open(asset) as original:
            self.assertEqual(tiles.crop((0, 0, 544, 32)).tobytes(), original.tobytes())
        terrain, marks = re.findall(r'PackedByteArray\("([^"]+)"\)', read(build["scene"]))
        self.assertEqual(base64.b64decode(terrain), bytes.fromhex(
            "0000 000000000000100000000000 010000000000100000000000 020000000000100000000000"))
        self.assertEqual(base64.b64decode(marks), bytes.fromhex(
            "0000 000000000000110000000000 010000000000120000000000 020000000000130000000000"))
        Image.new("RGBA", (543, 32)).save(asset)
        with self.assertRaises(ValueError):
            self.action("export_godot", tileset=str(asset))

    def test_roundtrip_grid_payloads_and_replay(self):
        for width, height, beacons in ((7, 7, 0), (14, 12, 4), (49, 35, 8)):
            with self.subTest(size=(width, height)):
                generated = self.action("level_generate", seed=width, width=width, height=height,
                                        beacons=beacons, slack=0)
                model = load(generated["level"])
                build = self.action("export_godot", level=generated["level"])
                text = read(build["scene"])
                ground = decode_layer(text, "Terrain")
                markers = decode_layer(text, "Markers")
                self.assertEqual(len(ground), width * height)
                self.assertEqual(len(markers), beacons + 2)
                self.assertEqual(sum(1 for n in markers.values() if n == 18), beacons)
                for y, row in enumerate(model["rows"]):
                    for x, cell in enumerate(row):
                        if cell == "#":
                            adjacent = [(x, y - 1), (x + 1, y), (x, y + 1), (x - 1, y)]
                            mask = sum(2 ** i for i, point in enumerate(adjacent) if ground.get(point, 16) < 16)
                            self.assertEqual(ground[x, y], mask)
                        else:
                            self.assertEqual(ground[x, y], 16)
                        self.assertEqual(markers.get((x, y)), {"S": 17, "*": 18, "E": 19}.get(cell))
                back = self.action("godot_level", scene=build["scene"])
                self.assertEqual(load(back["level"]), model)
                self.assertTrue(back["solvable"])
                self.assertEqual(back["shortest_steps"], generated["shortest_steps"])
                run = self.action("level_check", level=back["level"], moves=back["solution"])
                self.assertEqual(run["simulation"]["state"], "won")
                self.assertEqual(run["simulation"]["remaining"], 0)

    def test_import_after_painting_and_resaving(self):
        # Literal decimal representation of the same raw fields as the engine's base64 form.
        build = self.action("export_godot", level=self.write("level.txt", "S.*E"))
        scene = read(build["scene"])
        layers = re.findall(r'PackedByteArray\("([^"]+)"\)', scene)
        raw = bytearray(base64.b64decode(layers[1]))
        raw[14] = 1  # move the beacon left
        edited = scene.replace(f'"{layers[1]}"', ", ".join(map(str, raw)))
        edited = edited.replace('name="Terrain"', 'name="Terrain" unique_id=1686425')
        edited = edited.replace("move_budget = 5", "move_budget = 2")
        edited = edited.replace("res://tidelight.gd", "res://missing.gd")
        back = self.action("godot_level", scene=self.write("editor.tscn", edited))
        self.assertEqual(load(back["level"]), {"rows": ["S*.E"], "budget": 2})
        self.assertFalse(back["solvable"])
        self.assertEqual(back["shortest_steps"], 3)
        self.assertFalse(any(p.suffix == ".gd" for p in self.ctx.output.iterdir()))

    def test_reject_malformed_tile_records_and_ambiguous_layers(self):
        scene = read(self.action("export_godot", level=self.write("course", "S.*E"))["scene"])
        terrain, markers = re.findall(r'PackedByteArray\("([^"]+)"\)', scene)
        original = base64.b64decode(terrain)
        bad = [scene.replace('name="Terrain"', 'name="Wrong"'), scene + scene,
               scene.replace(markers, "invalid*"), scene.replace("move_budget = 5", "move_budget = 0"),
               scene.replace('type="TileMapLayer"', 'type="TileMap"'), "A" * 524289]
        for raw in (original[:-1], original[:-12], b"\1" + original[1:], original + original[2:14]):
            bad.append(scene.replace(terrain, base64.b64encode(raw).decode()))
        for index, value in [(2, 49), (4, 35), (6, 1), (8, 18), (10, 1), (12, 1), (8, 0)]:
            buf = bytearray(original)
            buf[index] = value
            bad.append(scene.replace(terrain, base64.b64encode(buf).decode()))
        for i, data in enumerate(bad):
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.action("godot_level", scene=self.write("bad.tscn", data))

    def test_unsolvable_levels_are_never_exported(self):
        for data in ({"rows": ["S#E"]}, {"rows": ["S*E"], "budget": 1},
                     {"rows": ["SE#*"]}, "S.E\n.E", '{"rows":["SE"],"rows":["SE"]}'):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.action("export_godot", level=self.write("course", data))

    def test_irregular_atlas_roundtrip_and_unity_origin(self):
        paths = []
        for i, size in enumerate([(7, 9), (5, 17), (11, 4)]):
            image = Image.new("RGBA", size, (127, i, 34, 144))
            image.putpixel((0, 0), (1, 2, 3, 255))
            paths.append(str(self.root / f"src_{i}.png"))
            image.save(paths[-1])
        packed = self.action("atlas_pack", sprites=paths)
        result = self.action("sprite_bridge", sheet=packed["atlas"], manifest=packed["manifest"],
                             clip="pulse", fps=12, pixels_per_unit=24, loop=False)
        self.assertNotIn("tidelight.gd", self.check_bundle(result))
        self.assertEqual(result["duration_ms"], 250)
        self.assertIn('autoplay = "pulse"', read(result["scene"]))
        index = load(result["manifest"])
        self.assertEqual(index["animations"]["pulse"], list(index["frames"]))
        unpacked = self.action("atlas_unpack", atlas=result["sheet"], manifest=result["manifest"])
        unity = load(result["unity"])
        self.assertEqual(unity["pixelsPerUnit"], 24)
        self.assertEqual(unity["origin"], "bottom-left")
        self.assertFalse(unity["loop"])
        regions, animation = parse_frames(read(result["sprite_frames"]))
        self.assertEqual((animation["name"], animation["loop"]), ("pulse", False))
        with Image.open(result["sheet"]) as sheet:
            for i, (a, b) in enumerate(zip(paths, unpacked["frames"], strict=True)):
                with Image.open(a) as original, Image.open(b) as restored:
                    self.assertEqual(original.tobytes(), restored.tobytes())
                    sprite = unity["sprites"][i]
                    self.assertEqual(sprite["pivot"], {"x": .5, "y": .5})
                    rect = sprite["rect"]
                    x, y = rect["x"], sheet.height - rect["y"] - rect["height"]
                    box = x, y, x + rect["width"], y + rect["height"]
                    self.assertEqual(sheet.crop(box).tobytes(), original.tobytes())
                    self.assertEqual(regions[animation["frames"][i]["texture"]], (x, y, *original.size))

    def test_pingpong_timing_matches_both_projects(self):
        ship = self.action("sprite_create")
        preview = self.action("sprite_preview", frames=ship["frames"], fps=12, ping_pong=True)
        source = load(preview["manifest"])
        for op in ("export_godot", "sprite_bridge"):
            result = self.action(op, sheet=preview["sheet"], manifest=preview["manifest"])
            self.assertEqual(result["count"], 14)
            self.assertEqual(result["duration_ms"], preview["duration_ms"])
            regions, animation = parse_frames(read(result["sprite_frames"]))
            self.assertEqual(len(regions), 8)
            converted = load(result["manifest"])
            self.assertEqual(converted["animations"]["swim"], [e["frame"] for e in source["animation"]])
            self.assertEqual(converted["animation"], source["animation"])
            unity = load(result["unity"])
            self.assertEqual(unity["animation"], source["animation"])
            for entry, frame in zip(source["animation"], animation["frames"], strict=True):
                self.assertAlmostEqual(1000 * frame["duration"] / animation["speed"], entry["duration_ms"])
                self.assertEqual(regions[frame["texture"]], tuple(source["frames"][entry["frame"]]["frame"].values()))

    def test_clean_pixels_and_no_manifest_filename_trust(self):
        source = self.root / "texture.png"
        info = PngImagePlugin.PngInfo()
        info.add_text("internal", "do not copy")
        Image.new("RGBA", (18, 21), "magenta").save(source, pnginfo=info)
        raw = self.action("sprite_bridge", frames=[str(source)] * 3, fps=30)
        self.assertEqual((raw["count"], raw["duration_ms"]), (3, 100))
        with Image.open(raw["sheet"]) as pixels:
            self.assertNotIn("internal", pixels.info)
        hostile = '../door"\n[autoload]\n'
        data = {"meta": {"image": hostile}, "frames": {hostile: {
            "frame": {"x": 1, "y": 2, "w": 7, "h": 8}}}}
        result = self.action("sprite_bridge", sheet=str(source), manifest=self.write("a", data))
        for key in ("scene", "sprite_frames", "unity", "manifest"):
            self.assertNotIn("door", read(result[key]))
        self.assertEqual(list(load(result["manifest"])["frames"]), ["frame_001.png"])
        with Image.open(result["sheet"]) as pixels:
            self.assertNotIn("internal", pixels.info)

    def test_invalid_input_combinations_and_frames(self):
        png = self.action("sprite_create")["frames"][0]
        rect = {"frame": {"x": 0, "y": 0, "w": 24, "h": 24}}
        record = {"frames": {"s": rect}}
        for invalid in ({"frames": {}}, {**record, "animation": []}, {**record, "meta": {"size": {"w": 1, "h": 1}}},
                        {"frames": {"s": {**rect, "rotated": True}}}, {"frames": {"s": {**rect, "trimmed": True}}},
                        {"frames": {"s": {"frame": {**rect["frame"], "x": True}}}},
                        {"frames": {"s": {"frame": {**rect["frame"], "h": 1000}}}},
                        {**record, "animation": [{"frame": "missing", "duration_ms": 200}]},
                        {**record, "animation": [{"frame": "s", "duration_ms": 0}]},
                        {**record, "animation": [{"frame": "s", "duration_ms": True}]},
                        {**record, "animation": [{"frame": "s", "duration_ms": 10}] * 257}):
            with self.subTest(invalid=str(invalid)[:180]), self.assertRaises(ValueError):
                self.action("sprite_bridge", sheet=png, manifest=self.write("invalid", invalid))
        file = self.write("a", record)
        for params in ({"sheet": png}, {"manifest": file}, {"frames": [png], "sheet": png, "manifest": file},
                       {"frames": [file]}, {"clip": 'x"\n[autoload]'}, {"frames": [png], "fps": 0}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                gamebridge.run("game.sprite_bridge", params, self.ctx)
        with self.assertRaises(ValueError):
            gamebridge.run("game.bad_operation", {}, self.ctx)

    def test_example_flow_and_shipped_projects(self):
        from aiwb.engine import Runner
        from aiwb.state import Store

        folder = self.ctx.root / "examples/gamebridge"
        runner = Runner(self.root, store=Store(self.root / "state"))
        receipt = runner.flow(load(folder / "flow.json"))
        self.assertTrue(receipt["ok"])
        results = {step["id"]: step["result"] for step in receipt["steps"]}
        self.assertEqual(load(results["course"]["level"]), load(results["readback"]["level"]))
        self.assertEqual(results["verify"]["simulation"], {"state": "won", "position": [15, 11],
                         "collected": 4, "remaining": 18, "steps": 58, "blocked": 0})
        self.assertEqual((results["sprite"]["count"], results["sprite"]["duration_ms"]), (14, 1170))
        for key, name in (("project", "tidelight-godot.zip"), ("sprite", "hover-godot.zip")):
            with zipfile.ZipFile(results[key]["bundle"]) as actual, zipfile.ZipFile(folder / name) as sample:
                self.assertEqual(actual.namelist(), sample.namelist())
                for filename in sample.namelist():
                    if filename.endswith(".png"):
                        with sample.open(filename) as src, actual.open(filename) as new:
                            with Image.open(src) as a, Image.open(new) as b:
                                self.assertEqual(a.size, b.size)
                                self.assertEqual(a.tobytes(), b.tobytes())
                    else:
                        self.assertEqual(sample.read(filename), actual.read(filename))


if __name__ == "__main__":
    unittest.main()
