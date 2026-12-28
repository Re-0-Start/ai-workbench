"""Exercise the bundled worker under an isolated, real FreeCADCmd process."""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests.support import Sandbox
from packs import cad, freecad


def _command():
    from aiwb.catalog import tools
    return tools().get("freecad") or shutil.which("freecadcmd")


_EXE = _command()
_TRAY = {
    "width_mm": 110, "depth_mm": 72, "height_mm": 30, "wall_mm": 2, "floor_mm": 3,
    "posts": {"inset_x_mm": 10, "inset_y_mm": 10, "outer_mm": 7, "bore_mm": 3, "height_mm": 6},
    "opening": {"width_mm": 24, "height_mm": 10, "sill_mm": 5},
}
_ANGLE = {"width_mm": 72, "depth_mm": 36, "height_mm": 48, "thickness_mm": 4,
          "holes": {"diameter_mm": 5, "spacing_mm": 54}}


class FreeCadChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ctx = Sandbox(Path(folder.name), {"freecad": _EXE or "freecadcmd"})

    def test_specs(self):
        json.dumps(freecad.SPECS, allow_nan=False)
        for op, spec in freecad.SPECS.items():
            self.assertTrue(op.startswith("freecad."))
            self.assertLessEqual(set(spec["required"]), spec["example"].keys())
            self.assertLessEqual(spec["example"].keys(), spec["inputs"].keys())
            self.assertEqual(spec["requires"], ["tool:freecad"])
            self.assertFalse(spec.get("network"))
        with self.assertRaises(ValueError):
            freecad.run("freecad.exec", {}, self.ctx)

    @patch("packs.freecad.subprocess.run")
    def test_reject_invalid_before_launch(self, child):
        for base, op, bad in (
            (_TRAY, "enclosure", {"height_mm": 3}),
            (_TRAY, "enclosure", {"depth_mm": 10, "wall_mm": 6}),
            (_TRAY, "enclosure", {"width_mm": 8, "depth_mm": 8}),
            (_TRAY, "enclosure", {"posts": _TRAY["posts"] | {"bore_mm": 7}}),
            (_TRAY, "enclosure", {"posts": _TRAY["posts"] | {"inset_x_mm": 55}}),
            (_TRAY, "enclosure", {"posts": _TRAY["posts"] | {"inset_y_mm": 2}}),
            (_TRAY, "enclosure", {"posts": _TRAY["posts"] | {"height_mm": 40}}),
            (_TRAY, "enclosure", {"opening": _TRAY["opening"] | {"sill_mm": 20}}),
            (_TRAY, "enclosure", {"opening": _TRAY["opening"] | {"width_mm": 107}}),
            (_ANGLE, "angle_support", {"height_mm": 3}),
            (_ANGLE, "angle_support", {"holes": {"diameter_mm": 10, "spacing_mm": 8}}),
            (_ANGLE, "angle_support", {"holes": {"diameter_mm": 10, "spacing_mm": 65}}),
            (_ANGLE, "angle_support", {"holes": {"diameter_mm": 5, "foo": 12}}),
            (_ANGLE, "angle_support", {"thickness_mm": float("nan")}),
            (_ANGLE, "angle_support", {"width_mm": True}),
            (_ANGLE, "angle_support", {"code": "ignored"}),
            (_ANGLE, "angle_support", {"depth_mm": "5 + 2"}),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                freecad.run("freecad."+op, base | bad, self.ctx)
        child.assert_not_called()

    @patch("packs.freecad.subprocess.run")
    def test_non_step_and_oversized_data(self, child):
        for name, raw in (("x.py", b"print('not allowed')"), ("x.FCStd", b"PK"),
                          ("x.step", b"not a model"), ("x.stp", b"\0\0"),
                          ("x.STEP", b"a"*(4*1024*1024+1))):
            (self.ctx.workspace/name).write_bytes(raw)
            with self.subTest(name=name), self.assertRaises(ValueError):
                freecad.run("freecad.step_convert", {"src": name}, self.ctx)
        child.assert_not_called()

    @patch("packs.freecad.subprocess.run")
    def test_step_subset_rejects_unsupported_data_before_launch(self, child):
        source = (self.ctx.root/"examples/freecad/enclosure.step").read_bytes()
        for old, new in (
            (b"#1 = APPLICATION_PROTOCOL_DEFINITION", b"#2 = APPLICATION_PROTOCOL_DEFINITION"),
            (b"#4,#10", b"#4,#999999"),
            (b"#4,#10", b"#3,#10"),
            (b"APPLICATION_CONTEXT(", b"EXTERNALLY_DEFINED_ITEM("),
            (b"SI_UNIT(.MILLI.,.METRE.)", b"SI_UNIT($,.METRE.)"),
            (b"MANIFOLD_SOLID_BREP(", b"OPEN_SHELL("),
            (b"AUTOMOTIVE_DESIGN", b"UNKNOWN_SCHEMA"),
            (b"END-ISO-10303-21;", b"END-ISO-10303-21;\nimport example"),
            (b"0.,0.,0.", b"1.E+999,0.,0."),
            (b"PRODUCT(", b"DOCUMENT_FILE("),
        ):
            self.assertIn(old, source)
            (self.ctx.workspace/"edited.step").write_bytes(source.replace(old, new, 1))
            with self.subTest(change=new), self.assertRaises(ValueError):
                freecad.run("freecad.step_inspect", {"src": "edited.step"}, self.ctx)
        child.assert_not_called()

    def test_step_sanitized_without_external_metadata(self):
        raw = (self.ctx.root/"examples/freecad/support.step").read_bytes()
        src = self.ctx.workspace/"测试.step"
        src.write_bytes(raw.replace(b"Open CASCADE Shape Model", b"unrelated header")
                        .replace(b"mechanical", b"unrelated field"))
        cleaned, meta = freecad._safe_step(src)
        self.assertNotIn(b"unrelated", cleaned)
        self.assertNotIn(b"Open CASCADE", cleaned)
        self.assertIn(b"ADVANCED_BREP_SHAPE_REPRESENTATION", cleaned)
        self.assertEqual(meta["unit"], "mm")

    def test_process_isolation_and_failure(self):
        def inspect(command, **kw):
            self.assertNotIn("shell", kw)
            self.assertLessEqual(kw["timeout"], 120)
            self.assertEqual(kw["stdin"], subprocess.DEVNULL)
            work = Path(kw["cwd"])
            env = kw["env"]
            for key in ("PYTHONPATH", "PYTHONHOME", "UNRELATED_PRIVATE_VARIABLE"):
                self.assertNotIn(key, env)
            for key in ("FREECAD_USER_HOME", "FREECAD_USER_DATA", "FREECAD_USER_TEMP", "APPDATA", "HOME"):
                self.assertTrue(Path(env[key]).is_dir())
                self.assertTrue(Path(env[key]).is_relative_to(work))
            if Path(command[0]).name.lower() == "python.exe":
                self.assertEqual(command[1:3], ["-I", "-B"])
                self.assertEqual(Path(command[0]).parent, Path(self.ctx.tool("freecad")).resolve().parent)
            else:
                for flag in ("--user-cfg", "--system-cfg"):
                    self.assertTrue((work/command[command.index(flag)+1]).resolve().is_relative_to(work))
            self.assertEqual((work/command[-1]).read_bytes(),
                             (self.ctx.root/"resources/freecad/worker.py").read_bytes())
            self.assertEqual(command[-1], "worker.py")
            return subprocess.CompletedProcess(command, 0)

        with patch.dict(os.environ, {"UNRELATED_PRIVATE_VARIABLE": "dummy", "PYTHONPATH": "unsafe"}):
            with patch("packs.freecad.subprocess.run", side_effect=inspect), self.assertRaises(RuntimeError):
                freecad.run("freecad.enclosure", _TRAY, self.ctx)
        self.assertEqual(list(self.ctx.output.iterdir()), [])
        with patch("packs.freecad.subprocess.run", side_effect=subprocess.TimeoutExpired("FreeCADCmd", 90)):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                freecad.run("freecad.angle_support", _ANGLE, self.ctx)
        self.assertEqual(list(self.ctx.output.iterdir()), [])


@unittest.skipUnless(_EXE, "FreeCADCmd not configured")
class FreeCadIntegration(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "CAD 样本 [A] #1"
        self.root.mkdir()

    def call(self, op, args):
        ctx = Sandbox(self.root, {"freecad": _EXE})
        ctx.output = Path(tempfile.mkdtemp(dir=self.root))
        result = freecad.run("freecad."+op, args, ctx)
        json.dumps(result, allow_nan=False)
        spec = freecad.SPECS["freecad."+op]
        self.assertLessEqual(set(spec["outputs"]), result.keys())
        self.assertTrue(result["valid"])
        self.assertEqual(result["solids"], 1)
        self.assertTrue(result["profile_isolated"])
        self.assertFalse(result["gui"])
        if (Path(_EXE).parent / "FreeCAD.pyd").is_file() and (Path(_EXE).parent / "python.exe").is_file():
            self.assertEqual(result["runner"], "FreeCAD Python API")
            self.assertTrue(result["isolated_python"])
        self.assertGreater(result["area_mm2"], 0)
        self.assertGreater(result["volume_mm3"], 0)
        self.assertGreater(len(result["freecad_version"]), 2)
        self.assertAlmostEqual(json.loads(Path(result["report"]).read_text("utf-8"))["volume_mm3"],
                               result["volume_mm3"])
        expected = {Path(result[k]).name for k in ("step", "fcstd", "stl", "report") if k in result}
        self.assertEqual({f.name for f in ctx.output.iterdir()}, expected)
        if "fcstd" in result:
            with ZipFile(result["fcstd"]) as f:
                xml = f.read("Document.xml")
                self.assertNotIn(b"Part::FeaturePython", xml)
                self.assertNotIn(b"App::FeaturePython", xml)
                self.assertNotIn(str(self.root).encode(), xml)
                if result["parametric"]:
                    self.assertIn(b"App::VarSet", xml)
                    self.assertIn(b"Dimensions.OuterWidth", xml)
                    if op == "enclosure" or "holes" in args:
                        self.assertTrue(b"Part::Cut" in xml)
                    if op == "angle_support":
                        self.assertTrue(b"Part::MultiFuse" in xml)
                    self.assertTrue(result["checks"]["width_recompute"])
            self.assertTrue(result["checks"]["fcstd_reopened"])
            mesh = cad.run("cad.stl_inspect", {"src": result["stl"]}, Sandbox(self.root))
            self.assertTrue(mesh["closed_oriented"])
            self.assertEqual(mesh["triangles"], result["mesh_triangles"])
            self.assertAlmostEqual(mesh["volume_mm3"], result["volume_mm3"], delta=.003*result["volume_mm3"])
        if "step" in result:
            self.assertTrue(Path(result["step"]).read_bytes().startswith(b"ISO-10303-21;"))
            self.assertTrue(result["checks"]["step_reopened"])
        return result

    def test_parametric_enclosure_and_step_roundtrip(self):
        result = self.call("enclosure", _TRAY)
        expected = 110*72*30 - 106*68*27 - 24*10*2 + math.pi*(7**2-3**2)*6
        self.assertAlmostEqual(result["volume_mm3"], expected, places=5)
        self.assertEqual(result["size_mm"], [110, 72, 30])
        self.assertEqual(result["bounds_mm"][0], [0, 0, 0])
        self.assertTrue(result["parametric"])
        original = Path(result["step"]).read_bytes()
        src = self.root / "自定义 图纸.stp"
        src.write_bytes(original)
        for op in ("step_inspect", "step_convert"):
            with self.subTest(op=op):
                data = self.call(op, {"src": src.name})
                self.assertEqual(src.read_bytes(), original)
                self.assertFalse(data["parametric"])
                self.assertEqual(data["size_mm"], [110, 72, 30])
                self.assertAlmostEqual(data["volume_mm3"], expected, places=5)
                self.assertEqual(data["source"]["schema"], "AUTOMOTIVE_DESIGN")
                self.assertGreater(data["source"]["entities"], 100)
                self.assertEqual("fcstd" in data, op == "step_convert")

    def test_angle_support(self):
        bracket = self.call("angle_support", _ANGLE)
        self.assertEqual(bracket["size_mm"], [72, 36, 48])
        self.assertAlmostEqual(bracket["volume_mm3"], 72*4*(36+48-4) - math.pi*5**2*4, places=5)
        self.assertAlmostEqual(bracket["center_mm"][0], 36)
        self.assertTrue(bracket["parametric"])

    def test_plain_shapes_and_fractional_mm(self):
        tray = {k: v for k, v in _TRAY.items() if k not in ("opening", "posts")}
        support = {k: v for k, v in _ANGLE.items() if k != "holes"}
        self.assertAlmostEqual(self.call("enclosure", tray)["volume_mm3"], 110*72*30 - 106*68*27)
        support.update(width_mm=76.125, thickness_mm=2.75)
        result = self.call("angle_support", support)
        self.assertEqual(result["size_mm"], [76.125, 36, 48])
        self.assertAlmostEqual(result["volume_mm3"], 76.125*2.75*(36+48-2.75))

    def test_catalog_workflow(self):
        from aiwb.engine import Runner
        from aiwb.state import Store
        examples = Path(__file__).resolve().parents[1]/"examples/freecad"
        flow = json.loads((examples/"enclosure-flow.json").read_text("utf-8"))
        self.assertEqual(flow["steps"][0]["params"], _TRAY)
        result = Runner(self.root, store=Store(self.root/"history")).flow(flow)
        self.assertTrue(result["ok"])
        model, measured, mesh = [item["result"] for item in result["steps"]]
        self.assertEqual(measured["size_mm"], model["size_mm"])
        self.assertAlmostEqual(measured["volume_mm3"], model["analytic_volume_mm3"], places=5)
        self.assertTrue(mesh["closed_oriented"])
        self.assertEqual(mesh["triangles"], model["mesh_triangles"])
