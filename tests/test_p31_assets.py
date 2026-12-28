"""Offline checks for label serialization, scene identity and GLB attribute layout."""
import base64
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tests.support import Sandbox
from packs import game, gamebridge, three


class AssetContracts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ctx = Sandbox(Path(temp.name))

    def test_atlas_rejects_unencodable_label_before_writing_any_frames(self):
        from PIL import Image
        image = self.ctx.workspace / "sheet.png"
        Image.new("RGBA", (2, 1), (4, 10, 20, 255)).save(image)
        manifest = self.ctx.workspace / "frames.json"

        def unpack(label):
            frames = {name: {"frame": {"x": i, "y": 0, "w": 1, "h": 1}}
                      for i, name in enumerate(("first", label))}
            manifest.write_text(json.dumps({"frames": frames}), encoding="utf8")
            return game.run("game.atlas_unpack", {"manifest": manifest.name, "atlas": image.name}, self.ctx)

        for label in ("\ud800", "end\udfff"):
            with self.subTest(label=ascii(label)):
                with self.assertRaisesRegex(ValueError, "Unicode"):
                    unpack(label)
                self.assertEqual(list(self.ctx.output.iterdir()), [])
        result = unpack("星\U0001f31f")
        self.assertEqual(result["count"], 2)
        index = json.loads(Path(result["index"]).read_text(encoding="utf8"))
        self.assertEqual(index[1]["name"], "星\U0001f31f")

    def test_scene_duplicate_identity_fields(self):
        def layer(name, tiles):
            cells = b"\0\0" + b"".join(struct.pack("<hhHHHH", x, 0, 0, tile, 0, 0)
                                       for x, tile in enumerate(tiles))
            return (f'[node name="{name}" type="TileMapLayer" parent="Board" unique_id=11]\n'
                    f'tile_map_data = PackedByteArray("{base64.b64encode(cells).decode()}")\n')

        scene = ('[gd_scene format=3]\n[node name="Tidelight" type="Node2D"]\nmove_budget = 1\n'
                 + layer("Terrain", [16, 16]) + layer("Markers", [17, 19]))
        path = self.ctx.workspace / "main.tscn"

        def recover(text):
            path.write_text(text, encoding="utf8")
            return gamebridge.run("game.godot_level", {"scene": path.name}, self.ctx)

        for attr in ('name="Duplicate"', 'type="Other"', 'parent="Wrong"'):
            with self.subTest(attr=attr):
                with self.assertRaisesRegex(ValueError, "属性重复"):
                    recover(scene.replace('name="Terrain"', attr + ' name="Terrain"'))
                with self.assertRaisesRegex(ValueError, "属性重复"):
                    extra = layer("Terrain", [16, 16]).replace("unique_id=11", attr)
                    recover(scene + extra)
                self.assertEqual(list(self.ctx.output.iterdir()), [])
        result = recover(scene)
        self.assertEqual((result["width"], result["height"], result["shortest_steps"]), (2, 1, 1))
        self.assertTrue(result["solvable"])

    def test_glb_interleaved_offset_without_final_padding(self):
        # Leading 4-byte offset, 20-byte stride, no padding after the last position.
        points = [(-1.25, 0, 0), (2, 0, 0), (0, 1.5, -0.125)]
        packed = [struct.pack("<3f", *point) for point in points]
        blob = b"HEAD" + b"skipme08".join(packed)
        doc = {
            "asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0, "translation": [1, 2, 3]}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "buffers": [{"byteLength": len(blob)}],
            "bufferViews": [{"buffer": 0, "byteLength": len(blob), "byteStride": 20}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "type": "VEC3", "count": 3,
                           "byteOffset": 4, "min": [-1.25, 0, -0.125], "max": [2, 1.5, 0]}],
        }
        path = self.ctx.workspace / "triangle.glb"

        def write_glb():
            text = json.dumps(doc).encode()
            text += b" " * (-len(text) % 4)
            raw = (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(blob), len(text), b"JSON")
                   + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
            path.write_bytes(raw)
            return raw

        raw = write_glb()
        result = three.run("three.inspect", {"src": path.name}, self.ctx)
        self.assertEqual(result["bounds"], {"min": [-0.25, 2, 2.875], "max": [3, 3.5, 3]})
        self.assertEqual(json.loads(Path(result["report"]).read_text(encoding="utf8"))["sha256"],
                         hashlib.sha256(raw).hexdigest())
        _, draws = three._decode(raw, include_data=True)
        self.assertEqual(base64.b64decode(draws[0]["p"]), b"".join(packed))
        doc["bufferViews"][0]["byteLength"] -= 1
        write_glb()
        with self.assertRaisesRegex(ValueError, "越界"):
            three.run("three.inspect", {"src": path.name}, self.ctx)
