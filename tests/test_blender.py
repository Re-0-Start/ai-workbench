"""Offline tests. Set AIWB_BLENDER_EXE to also exercise the real renderer."""
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tests.support import Sandbox
from packs import blender


def _glb(meta, data=b"\0" * 36):
    payload = json.dumps(meta).encode()
    payload += b" " * (-len(payload) % 4)
    return (struct.pack("<4sIIII", b"glTF", 2, 28 + len(payload) + len(data),
                        len(payload), 0x4E4F534A) + payload +
            struct.pack("<II", len(data), 0x004E4942) + data)


class TestBlender(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = Sandbox(Path(tmp.name), {"blender": os.getenv("AIWB_BLENDER_EXE", "blender.exe")})

    def test_contract(self):
        params = blender.SPECS["flower.blender"]["inputs"]
        self.assertEqual(set(params), {"size", "seed", "petals"})
        for key, limits in {"size": (768, 256, 1600), "petals": (8, 5, 16),
                            "seed": (42, 0, 100000)}.items():
            self.assertEqual(params[key]["type"], "integer")
            self.assertEqual(tuple(params[key][f] for f in ("default", "minimum", "maximum")), limits)
        self.assertEqual(blender.SPECS["flower.blender"]["outputs"], ["image", "model"])

    def test_invalid_requests_never_launch(self):
        for op, p in [("flower.blender", {"size": 1}), ("flower.blender", {"seed": True}),
                      ("flower.blender", {"petals": 32}), ("flower.blender", {"script": "x"}),
                      ("blender.render", {"src": "../invalid"}),
                      ("blender.scene", {"objects": [{"shape": "box", "color": "red"}]}),
                      ("blender.scene", {"objects": [{"shape": "box", "scale": [0, 1, 1]}]}),
                      ("blender.scene", {"objects": [{"shape": "box", "rotate": [0, 0, float("nan")]}]}),
                      ("blender.scene", {"objects": [{"shape": "python"}]}),
                      ("blender.scene", {"objects": []}), ("blender.shell", {})]:
            with self.subTest(p=p), patch("subprocess.run") as tool, self.assertRaises(ValueError):
                blender.run(op, p, self.ctx)
            tool.assert_not_called()

    def test_reject_active_or_external_input(self):
        cases = [
            ("evil.blend", b"BLENDER"), ("bad.glb", b"text"),
            ("external.glb", _glb({"asset": {"version": "2.0"},
                                   "buffers": [{"uri": "../../file.bin", "byteLength": 36}]})),
            ("external.obj", b"mtllib ../image.mtl\nv 1 2 3"),
            ("invalid.obj", b"v 0 0 0\nv 1 1 1\nv 0 nan 0\nf 1 2 3"),
            ("invalid_index.obj", b"v 0 0 0\nv 1 1 1\nv 0 1 0\nf 1 2 999"),
            ("invalid.stl", b"solid a\nfacet normal 0 0 0\nendsolid a"),
            ("huge.stl", b" " * 80 + struct.pack("<I", 1000000000)),
        ]
        for name, payload in cases:
            (self.ctx.workspace / name).write_bytes(payload)
            with self.subTest(name=name), patch("subprocess.run") as tool, self.assertRaises(ValueError):
                blender.run("blender.render", {"src": name}, self.ctx)
            tool.assert_not_called()

    def test_convert_never_overwrites_source(self):
        source = self.ctx.workspace / "sample.obj"
        source.write_bytes(b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3")
        for fmt in ("blend", "../sample.obj", "obj"):
            with self.subTest(fmt=fmt), patch("subprocess.run") as tool, self.assertRaises(ValueError):
                blender.run("blender.convert", {"src": source.name, "format": fmt}, self.ctx)
            tool.assert_not_called()

    def test_glb_unsafe_boundaries(self):
        base = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 36}],
                "bufferViews": [{"buffer": 0, "byteLength": 36}],
                "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
                "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}]}
        for override in [
            {"images": [{"uri": "../../outside.png"}]},
            {"nodes": [{"mesh": 0, "children": [0]}]},
            {"nodes": [{"mesh": -1}]},
            {"scenes": [{"nodes": [0, 0]}]},
            {"accessors": [{**base["accessors"][0], "count": 1_000_000}]},
            {"extensions": {"KHR_draco_mesh_compression": {}}},
        ]:
            (self.ctx.workspace / "bad.glb").write_bytes(_glb({**base, **override}))
            with self.subTest(override=override), patch("subprocess.run") as tool, self.assertRaises(ValueError):
                blender.run("blender.render", {"src": "bad.glb"}, self.ctx)
            tool.assert_not_called()

    def test_command_is_fixed_and_requires_real_outputs(self):
        with patch("subprocess.run") as tool:
            tool.return_value.returncode = 0
            tool.return_value.stdout = b""
            with self.assertRaises(RuntimeError):
                blender.run("flower.blender", {}, self.ctx)
        cmd = tool.call_args.args[0]
        self.assertIsInstance(cmd, list)
        for flag in ("--factory-startup", "--disable-autoexec", "--offline-mode", "--background"):
            self.assertIn(flag, cmd)
        self.assertNotIn("--python-expr", cmd)
        self.assertLessEqual(int(cmd[cmd.index("--threads") + 1]), 4)
        self.assertLessEqual(tool.call_args.kwargs["timeout"], 600)
        self.assertFalse(tool.call_args.kwargs.get("shell", False))
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    @unittest.skipUnless(os.getenv("AIWB_BLENDER_EXE"), "Set AIWB_BLENDER_EXE for Cycles")
    def test_real_flower(self):
        from PIL import Image
        result = blender.run("flower.blender", {"size": 256}, self.ctx)
        with Image.open(result["image"]) as image:
            self.assertEqual(image.size, (256, 256))
            self.assertIsNone(image.convert("RGB").getcolors(1200))
        data = Path(result["model"]).read_bytes()
        self.assertEqual(data[:4], b"glTF")
        spec = json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]])
        self.assertTrue(any("COLOR_0" in prim["attributes"]
                            for mesh in spec["meshes"] for prim in mesh["primitives"]))
        self.assertFalse(spec.get("cameras"))
        self.assertEqual(len([m for m in spec["meshes"] if m.get("name", "").startswith("Petal")]), 8)

    @unittest.skipUnless(os.getenv("AIWB_BLENDER_EXE"), "Set AIWB_BLENDER_EXE for Cycles")
    def test_real_exchange(self):
        from tests.support import ROOT
        path = self.ctx.workspace / "gem.obj"
        path.write_bytes((ROOT / "examples" / "blender" / "gem.obj").read_bytes())
        for fmt in ("glb", "stl", "obj"):
            with self.subTest(fmt=fmt):
                result = blender.run("blender.convert", {"src": str(path), "format": fmt}, self.ctx)
                path = Path(result["model"])
                self.assertEqual(path.suffix, "." + fmt)
                self.assertGreater(path.stat().st_size, 100)
        self.assertNotIn("mtllib", path.read_text(encoding="utf-8"))
        self.assertGreater(len([s for s in path.read_text(encoding="utf8").splitlines() if s.startswith("f ")]), 12)

    @unittest.skipUnless(os.getenv("AIWB_BLENDER_EXE"), "Set AIWB_BLENDER_EXE for Cycles")
    def test_real_scene_glb_obj_turntable(self):
        from PIL import Image
        scene = blender.run("blender.scene", {"size": 160, "objects": [
            {"shape": "box", "color": "#DD5055", "rotate": [12, 0, 14]},
            {"shape": "torus", "position": [0, 0, 1.1], "metallic": 0.8}
        ]}, self.ctx)
        rendered = blender.run("blender.render", {"src": scene["model"], "size": 160,
                                                   "background": "transparent"}, self.ctx)
        with Image.open(rendered["image"]) as image:
            self.assertEqual(image.size, (160, 160))
            self.assertEqual(image.getchannel("A").getextrema(), (0, 255))
        mesh = self.ctx.workspace / "三角形.obj"
        mesh.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 1 1 1\nf -4 -3 -2\nf 1 3 4\n")
        result = blender.run("blender.turntable", {"src": str(mesh), "size": 128,
                                                    "frames": 4}, self.ctx)
        with Image.open(result["animation"]) as image:
            self.assertEqual(image.n_frames, 4)
            self.assertEqual(image.size, (128, 128))
        with Image.open(result["sheet"]) as image:
            self.assertEqual(image.size, (256, 256))


if __name__ == "__main__":
    unittest.main()
