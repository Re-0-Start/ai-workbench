"""Offline geometry and read-only CAM checks. No machine files are emitted by the pack."""
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest
from xml.etree import ElementTree

from tests.support import Sandbox
from packs import cad


def hole(x, y, d):
    return {"x_mm": x, "y_mm": y, "diameter_mm": d}


class CadChecks(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.ctx = Sandbox(Path(temporary.name))

    def call(self, operation, **params):
        result = cad.run(operation, params, self.ctx)
        json.dumps(result, allow_nan=False)
        self.assertLessEqual(set(cad.SPECS[operation]["outputs"]), result.keys())
        for name in ("report", "svg", "dxf", "stl"):
            if name in result:
                self.assertEqual(Path(result[name]).parent, self.ctx.output)
                self.assertGreater(Path(result[name]).stat().st_size, 0)
        if "report" in result:
            self.assertIsInstance(json.loads(Path(result["report"]).read_text("utf-8")), dict)
        if "svg" in result:
            root = ElementTree.parse(result["svg"]).getroot()
            self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        return result

    def fixture(self, name, data):
        path = self.ctx.workspace / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return name

    def test_contract(self):
        json.dumps(cad.SPECS, allow_nan=False)
        for op, spec in cad.SPECS.items():
            self.assertTrue(op.startswith(("cad.", "cam.")))
            self.assertLessEqual(set(spec["required"]), set(spec["example"]))
            self.assertLessEqual(spec["example"].keys(), spec["inputs"].keys())
        with self.assertRaises(ValueError):
            cad.run("cad.invalid", {}, self.ctx)

    def test_examples_run_offline(self):
        base = Path(__file__).resolve().parents[1] / "examples/cad"
        for op, spec in cad.SPECS.items():
            with self.subTest(op=op):
                params = spec["example"].copy()
                if "src" in params:
                    source = base / params["src"]
                    params["src"] = self.fixture(source.name, source.read_bytes())
                else:
                    source = base / ("panel.json" if op == "cad.panel" else "path.json")
                    self.assertEqual(params, json.loads(source.read_text("utf-8")))
                result = self.call(op, **params)
                if op == "cam.gcode_lint":
                    self.assertEqual(result["diagnostics"][0]["line"], 2)
                elif op == "cam.path_report":
                    self.assertEqual(result["length_mm"], 114)
                    self.assertEqual(result["outside_length_mm"], 54.4)
                    self.assertEqual(result["duration_s"], 60)
                elif op == "cad.dxf_inspect":
                    self.assertEqual(result["entities"]["CIRCLE"], 5)
                elif op == "cad.stl_inspect":
                    self.assertEqual(result["euler_characteristic"], -8)
                    self.assertTrue(result["closed_oriented"])

    def test_panel_round_trip(self):
        panel = self.call("cad.panel", width_mm=80, height_mm=48, thickness_mm=2.5,
                          radius_mm=6, holes=[hole(8, 8, 4), hole(8, 40, 4), hole(57, 21, 12)])
        area = 80*48 - (4-math.pi)*6**2 - math.pi*(2*2**2 + 6**2)
        self.assertAlmostEqual(panel["area_mm2"], area, places=6)
        self.assertAlmostEqual(panel["volume_mm3"], area*2.5, places=6)
        mesh = self.call("cad.stl_inspect", src=panel["stl"])
        self.assertTrue(mesh["closed_oriented"])
        self.assertEqual(mesh["boundary_edges"], 0)
        self.assertEqual(mesh["euler_characteristic"], 2-2*3)
        self.assertEqual(mesh["bounds_mm"], [[0, 0, 0], [80, 48, 2.5]])
        self.assertAlmostEqual(mesh["volume_mm3"], area*2.5, delta=area*2.5*0.001)
        self.assertEqual(mesh["format"], "binary")
        drawing = self.call("cad.dxf_inspect", src=panel["dxf"])
        self.assertEqual(drawing["unit"], "mm")
        self.assertEqual(drawing["entities"], {"CIRCLE": 3, "LINE": 4, "ARC": 4})
        self.assertEqual(drawing["layers"], {"OUTLINE": 8, "HOLES": 3})
        self.assertTrue(drawing["geometry_complete"])
        self.assertEqual(drawing["bounds"], [[0, 0, 0], [80, 48, 0]])
        self.assertAlmostEqual(drawing["length"], panel["perimeter_mm"], places=6)
        import ezdxf
        self.assertFalse(ezdxf.readfile(panel["dxf"]).audit().has_errors)

    def test_precise_and_degenerate_shapes(self):
        for w, h, r, holes in [(24, 10, 0, []), (24, 10, 5, [hole(5, 5, 1)]),
                                (12, 12, 6, [hole(6, 6, 2)]),
                                (24.12, 19.17, 4.2, [hole(7.6, 6.8, 3.4),
                                                      hole(9.3, 11.1, 3.4), hole(17.3, 5, 1.4)])]:
            with self.subTest(shape=(w, h, r)):
                panel = self.call("cad.panel", width_mm=w, height_mm=h, radius_mm=r,
                                  holes=holes, thickness_mm=1.1)
                stl = self.call("cad.stl_inspect", src=panel["stl"])
                self.assertTrue(stl["closed_oriented"])
                self.assertEqual(stl["euler_characteristic"], 2-2*len(holes))
                self.assertAlmostEqual(panel["volume_mm3"], stl["volume_mm3"],
                                       delta=0.002*panel["volume_mm3"])
                dxf = self.call("cad.dxf_inspect", src=panel["dxf"])
                self.assertAlmostEqual(dxf["length"], panel["perimeter_mm"], places=6)

    def test_invalid_geometry_no_outputs(self):
        base = dict(width_mm=30, height_mm=20, radius_mm=8, thickness_mm=2)
        for change in ({"radius_mm": 11}, {"radius_mm": -1}, {"thickness_mm": 0},
                       {"holes": [hole(2, 2, 2)]}, {"holes": [hole(4, 10, 8)]},
                       {"holes": [hole(10, 10, 4), hole(14, 10, 4)]},
                       {"holes": [hole(math.nan, 8, 2)]}, {"width_mm": float("inf")}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.call("cad.panel", **(base | change))
        self.assertEqual(list(self.ctx.output.iterdir()), [])

    def test_mesh_refines_nearly_concentric_arcs(self):
        result = self.call("cad.panel", width_mm=100, height_mm=100, thickness_mm=2,
                           radius_mm=50, holes=[hole(50, 50, 99.98)])
        self.assertLessEqual(result["mesh_volume_relative_error"], .002)
        self.assertEqual(result["mesh"]["euler_characteristic"], 0)
        self.assertGreater(result["mesh"]["segments_per_quadrant"], 24)

    def test_dxf_polyline_exact_bulge_and_unsupported_entity(self):
        import ezdxf
        doc = ezdxf.new("R2010", units=1)
        doc.modelspace().add_lwpolyline([(0, 0, 1), (4, 0, 0), (4, 2, 0)], format="xyb")
        doc.modelspace().add_text("skip")
        doc.saveas(self.ctx.workspace / "edit.dxf")
        drawing = self.call("cad.dxf_inspect", src="edit.dxf")
        self.assertEqual(drawing["unit"], "in")
        self.assertEqual(drawing["skipped"], {"TEXT": 1})
        self.assertFalse(drawing["geometry_complete"])
        self.assertAlmostEqual(drawing["length"], 2*math.pi+2, places=6)
        self.assertAlmostEqual(drawing["bounds"][0][1], -2)
        self.assertAlmostEqual(drawing["bounds"][1][1], 2)

    def test_bad_dxf_input(self):
        for name, data in (("file.dxf", b"0\nEOF\n"), ("file.dwg", b"AC1015"),
                           ("bad.dxf", b"not a drawing\x00")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.call("cad.dxf_inspect", src=self.fixture(name, data))

    def test_dxf_missing_units_does_not_assume_meters(self):
        old = ("0\nSECTION\n2\nENTITIES\n0\nLINE\n8\nA\n10\n1\n20\n1\n"
               "11\n3\n21\n4\n0\nENDSEC\n0\nEOF\n")
        result = self.call("cad.dxf_inspect", src=self.fixture("legacy.dxf", old))
        self.assertEqual(result["unit"], "unitless")
        self.assertAlmostEqual(result["length"], math.sqrt(13))

    def test_ascii_open_stl(self):
        data = """solid triangle
facet normal 0 0 1
 outer loop
 vertex 0 0 0
 vertex 2 0 0
 vertex 0 3 0
 endloop
endfacet
endsolid triangle
"""
        result = self.call("cad.stl_inspect", src=self.fixture("一.stl", data))
        self.assertEqual(result["format"], "ascii")
        self.assertEqual(result["area_mm2"], 3)
        self.assertEqual(result["boundary_edges"], 3)
        self.assertFalse(result["closed_oriented"])
        self.assertIsNone(result["volume_mm3"])
        for malformed in (data.replace("endloop", ""), data.replace("0 3 0", "0 NaN 0"),
                          data.replace("endsolid triangle", ""), data+"garbage"):
            with self.assertRaises(ValueError):
                self.call("cad.stl_inspect", src=self.fixture("bad.stl", malformed))

    def test_binary_solid_header_and_defects(self):
        triangle = struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 2, 0, 0, 0, 3, 0, 0)
        header = b"solid confusing binary".ljust(80, b" ")
        blob = header + struct.pack("<I", 2) + triangle * 2
        result = self.call("cad.stl_inspect", src=self.fixture("dup.stl", blob))
        self.assertEqual(result["format"], "binary")
        self.assertEqual(result["orientation_conflicts"], 3)
        self.assertIsNone(result["volume_mm3"])
        for broken in (blob[:-1], header + bytes(4), blob + b"xx",
                       header + struct.pack("<I", 1) + bytes(12) + struct.pack("<f", math.inf) + bytes(34)):
            with self.assertRaises(ValueError):
                self.call("cad.stl_inspect", src=self.fixture("bad.stl", broken))

    def test_path_geometry(self):
        points = [[1, 2, 3], [4, 6, 3], [4, 6, 15]]
        result = self.call("cam.path_report", points_mm=points, speed_mm_min=60, closed=True,
                           envelope_mm={"min": [0, 0, 0], "max": [5, 10, 12]})
        self.assertEqual(result["length_mm"], 30)
        self.assertEqual(result["duration_s"], 30)
        self.assertEqual(result["bounds_mm"], [[1, 2, 3], [4, 6, 15]])
        self.assertEqual(result["outside_indices"], [2])
        self.assertAlmostEqual(result["outside_length_mm"], 3 + 13/4)
        self.assertAlmostEqual(result["outside_duration_s"], 3 + 13/4)
        self.assertEqual(result["ascent_mm"], 12)
        self.assertEqual(result["descent_mm"], 12)
        self.assertEqual(result["segments"], 3)
        self.assertEqual(len(points), 3)
        point = self.call("cam.path_report", points_mm=[[0, 0, 1], [0, 0, 1]])
        self.assertIsNone(point["duration_s"])
        self.assertIsNone(point["outside_length_mm"])
        self.assertEqual(point["zero_length_segments"], 1)
        for args in (dict(points_mm=[]), dict(points_mm=[[0], [0]]),
                     dict(points_mm=points, speed_mm_min=0),
                     dict(points_mm=points, envelope_mm={"min": [2, 1, 0], "max": [1, 2, 3]})):
            with self.assertRaises(ValueError):
                self.call("cam.path_report", **args)

    def test_segment_clipping_and_height_profile(self):
        envelope = {"min": [0, 0, 0], "max": [10, 10, 1]}
        for first, last, outside_length in (([-5, 0, 0], [15, 0, 0], 10),
                                           ([0, 0, -1], [0, 0, 2], 2),
                                           ([1, 20, 0], [11, 20, 0], 10),
                                           ([0, 0, 1], [10, 10, 1], 0)):
            with self.subTest(first=first, last=last):
                result = self.call("cam.path_report", points_mm=[first, last], envelope_mm=envelope)
                self.assertAlmostEqual(result["outside_length_mm"], outside_length)
                self.assertIsNone(result["outside_duration_s"])
                self.assertIn("Elevation", Path(result["svg"]).read_text("utf-8"))

    def lint(self, content):
        name = self.fixture("读入.nc", content)
        result = self.call("cam.gcode_lint", src=name)
        self.assertEqual((self.ctx.workspace/name).read_bytes(), content.encode("utf-8"))
        self.assertEqual({p.suffix for p in self.ctx.output.iterdir()}, {".json"})
        return result

    def test_lint_units_modes_and_comments(self):
        result = self.lint("%\nN1 g20 g90 (demo)\nG1X1 F60 ; Y100\nG91\nY-1\nM30\n%\n")
        self.assertTrue(result["complete"])
        self.assertAlmostEqual(result["prefix_length_mm"], 50.8)
        self.assertEqual(result["prefix_bounds_mm"], [[0, -25.4, 0], [25.4, 0, 0]])
        self.assertAlmostEqual(result["known_feed_time_s"], 2)
        self.assertEqual(result["segments"], 2)

    def test_lint_arc_bounds_and_rapid(self):
        result = self.lint("G17 G21 G90\nG0 X10\nG3 I-10 J0 F60\n")
        self.assertTrue(result["complete"])
        self.assertAlmostEqual(result["prefix_length_mm"], 10+20*math.pi)
        self.assertEqual(result["prefix_bounds_mm"], [[-10, -10, 0], [10, 10, 0]])
        self.assertAlmostEqual(result["known_feed_time_s"], 20*math.pi)
        self.assertEqual(result["rapid_length_mm"], 10)
        self.assertIsNone(result["duration_s"])
        helix = self.lint("G17 G21 G90\nG2 X10 Y0 I5 J0 Z4 F120\n")
        self.assertAlmostEqual(helix["duration_s"], math.hypot(5*math.pi, 4)/2)
        self.assertEqual(helix["prefix_bounds_mm"], [[0, 0, 0], [10, 5, 4]])

    def test_lint_unsupported_or_malformed_stops_prefix(self):
        for line in ("G92 X0", "M123", "G1 X#1", "G1 X3 X4", "G1 X1 Y2 (broken",
                     "G1 X1 Y2 Z3 !", "G0 G1 X4", "G90 G91", "G17 G2 X10 I1",
                     "G1 X5 F0", "G2 X10 R3", "G1 X1 F1e9", "G1 X1 [1+2]"):
            with self.subTest(line=line):
                result = self.lint("G21 G90\nG1 X3 F60\n"+line+"\nG1 X20\n")
                self.assertFalse(result["complete"])
                self.assertEqual(result["diagnostics"][0]["line"], 3)
                self.assertEqual(result["prefix_length_mm"], 3)
                self.assertIsNone(result["duration_s"])
        for snippet in ("G1 X3", "G21 G1 X2", "G21 G90\nM30\nG0 X9", "G21 G90\nG1 X4"):
            self.assertFalse(self.lint(snippet)["complete"])

    def test_lint_resource_limits_and_source_type(self):
        for name, text in (("huge.txt", ";" * (2*1024**2+1)),
                           ("wide.ngc", ";" * 2050), ("long.tap", "\n"*30_001),
                           ("nul.nc", b"\x00"), ("bad.gcode", b"\xff"), ("input.py", "text")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.call("cam.gcode_lint", src=self.fixture(name, text))

    def test_mesh_boundary_and_nonmanifold_edges(self):
        header = bytes(80) + struct.pack("<I", 4)
        tri = struct.pack("<12fH", 0,0,1, 0,0,0, 2,0,0, 0,3,0, 0)
        blob = header + tri*3 + bytes(50)
        result = self.call("cad.stl_inspect", src=self.fixture("broken.stl", blob))
        self.assertEqual(result["nonmanifold_edges"], 3)
        self.assertEqual(result["degenerate_faces"], 1)
        self.assertFalse(result["closed_oriented"])
        self.assertIsNone(result["volume_mm3"])


if __name__ == "__main__":
    unittest.main()
