"""Offline boundaries for external adapters. No renderer, SDK, or device is launched."""
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

from tests.support import Sandbox
from packs import androidlab, blender, desktop, freecad


def indexed_triangle(code, last, declared_max=None):
    # Four bytes each of buffer-view and accessor offset; padded four-byte records.
    fmt = {5121: "<B3x", 5123: "<H2x", 5125: "<I"}[code]
    vertices = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    data = vertices + bytes(8) + b"".join(struct.pack(fmt, i) for i in (0, 1, last))
    indices = {"bufferView": 1, "byteOffset": 4, "type": "SCALAR", "componentType": code, "count": 3}
    if declared_max is not None:
        indices["max"] = [declared_max]
    meta = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(data)}],
        "bufferViews": [{"buffer": 0, "byteLength": 36},
                        {"buffer": 0, "byteOffset": 40, "byteStride": 4, "byteLength": 16}],
        "accessors": [{"bufferView": 0, "type": "VEC3", "componentType": 5126, "count": 3}, indices],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}],
    }
    payload = json.dumps(meta).encode()
    payload += b" " * (-len(payload) % 4)
    return (struct.pack("<4sIIII", b"glTF", 2, 28 + len(payload) + len(data), len(payload), 0x4E4F534A)
            + payload + struct.pack("<II", len(data), 0x004E4942) + data)


class ExternalBoundaries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx = Sandbox(Path(tmp.name))

    def test_blender_checks_actual_indices_with_offsets_and_stride(self):
        for code in (5121, 5123, 5125):
            with self.subTest(code=code):
                blender._check_glb(indexed_triangle(code, 2))
                for upper in (None, 2):
                    with self.assertRaisesRegex(ValueError, "triangle indices"):
                        blender._check_glb(indexed_triangle(code, 3, upper))

    def test_freecad_mesh_and_document_handoff(self):
        folder = self.ctx.output
        files = {"stl": "model.stl", "fcstd": "model.FCStd"}
        stats = {"mesh_triangles": 4, "mesh_volume_relative_error": .003}
        stl = folder / files["stl"]
        doc = folder / files["fcstd"]
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("Document.xml", "<Document/>")
        # Only the binary record envelope and worker measurements are checked here.
        stl.write_bytes(bytes(80) + struct.pack("<I", 4) + bytes(200))
        freecad._check_files(folder, files, stats)
        for error in (-.1, .0031, float("nan"), False):
            with self.subTest(error=error), self.assertRaises(RuntimeError):
                freecad._check_files(folder, files, stats | {"mesh_volume_relative_error": error})
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("Document.xml", "")
        with self.assertRaisesRegex(RuntimeError, "FCStd"):
            freecad._check_files(folder, files, stats)
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("Document.xml", "<Document/>")
        for n in (0, True, 3, 4.0):
            stl.write_bytes(bytes(80) + struct.pack("<I", int(n)) + bytes(50 * int(n)))
            with self.subTest(n=n), self.assertRaises(RuntimeError):
                freecad._check_files(folder, files, stats | {"mesh_triangles": n})

    def test_android_badging_rejects_conflicting_or_malformed_sdk(self):
        owner = "dev.synthetic.counter"
        prefix = f"package: name='{owner}'\r\nlaunchable-activity: name='{owner}.Main'\r\n"
        valid = prefix + "sdkVersion:'21'\r\nminSdkVersion:'21'\r\ntargetSdkVersion:'28'\r\n"
        self.assertEqual(androidlab._metadata(prefix, owner), owner + ".Main")
        self.assertEqual(androidlab._metadata(valid, owner), owner + ".Main")
        for extra in ("sdkVersion:'37'", "targetSdkVersion:'26'", "targetSdkVersion:'bad'",
                      "sdkVersion:'21'junk", " minSdkVersion:'37'"):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                androidlab._metadata(valid + extra, owner)

    def test_audacity_does_not_split_labels_on_hidden_controls(self):
        src = self.ctx.workspace / "labels.txt"
        def read(sep):
            src.write_bytes(("0\t1\t起点" + sep + "1\t2\t终点").encode("utf-8-sig"))
            return desktop.run("audacity.read_labels", {"src": src.name}, self.ctx)
        for sep in ("\n", "\r", "\r\n"):
            self.assertEqual([r["text"] for r in read(sep)["labels"]], ["起点", "终点"])
        for sep in ("\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(sep=sep), self.assertRaises(ValueError):
                read(sep)
