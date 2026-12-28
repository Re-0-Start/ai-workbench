"""Fixed FreeCAD worker. Invoked by packs/freecad.py in a fresh directory."""
import sys

sys.dont_write_bytecode = True

# FreeCAD's startup imports and removes a global named Path.
import FreeCAD as App

import json
import math
from pathlib import Path
import traceback

def _profile():
    root = Path("profile").resolve()
    if App.GuiUp or not root.is_dir():
        raise RuntimeError("profile")
    for key in ("UserHomePath", "UserAppData", "AppTempPath", "UserParameter",
                "SystemParameter", "UserCachePath", "UserConfigPath"):
        path = App.ConfigGet(key)
        if not path or root not in Path(path).resolve().parents:
            raise RuntimeError("profile")


def _dimensions(doc, values):
    params = doc.addObject("App::VarSet", "Dimensions")
    for name, length in values.items():
        params.addProperty("App::PropertyLength", name, "Model")
        setattr(params, name, float(length))
    params.Visibility = False


def _place(obj, xyz):
    for axis, expression in zip("xyz", xyz):
        if expression:
            obj.setExpression("Placement.Base."+axis, expression)
    obj.Visibility = False
    return obj


def _box(doc, name, x, y, z, offset=()):
    obj = doc.addObject("Part::Box", name)
    for prop, expression in zip(("Length", "Width", "Height"), (x, y, z)):
        obj.setExpression(prop, expression)
    return _place(obj, offset)


def _cylinder(doc, name, radius, height, offset, along_y=False):
    obj = doc.addObject("Part::Cylinder", name)
    if along_y:
        obj.Placement = App.Placement(App.Vector(), App.Rotation(App.Vector(1, 0, 0), -90))
    obj.setExpression("Radius", radius)
    obj.setExpression("Height", height)
    return _place(obj, offset)


def _cut(doc, name, base, tool):
    obj = doc.addObject("Part::Cut", name)
    obj.Base, obj.Tool = base, tool
    obj.Refine = True
    obj.Visibility = False
    return obj


def _join(doc, name, pieces):
    obj = doc.addObject("Part::MultiFuse", name)
    obj.Shapes = pieces
    obj.Refine = True
    obj.Visibility = False
    return obj


def _model(doc, obj, label):
    obj.Label = label
    for piece in doc.Objects:
        piece.Visibility = piece.Name == obj.Name
    doc.recompute()
    return obj


def _tray(doc, p):
    """Use native document features and constant expressions, never Python proxies."""
    values = {"OuterWidth": p["width_mm"], "OverallDepth": p["depth_mm"],
              "OverallHeight": p["height_mm"], "Wall": p["wall_mm"], "Floor": p["floor_mm"]}
    if "opening" in p:
        opening = p["opening"]
        values.update(OpeningWidth=opening["width_mm"], OpeningHeight=opening["height_mm"],
                      OpeningSill=opening["sill_mm"])
    if "posts" in p:
        posts = p["posts"]
        values.update(InsetX=posts["inset_x_mm"], InsetY=posts["inset_y_mm"],
                      PostDiameter=posts["outer_mm"], BoreDiameter=posts["bore_mm"],
                      PostHeight=posts["height_mm"])
    _dimensions(doc, values)
    outer = _box(doc, "OuterBox", "Dimensions.OuterWidth", "Dimensions.OverallDepth",
                 "Dimensions.OverallHeight")
    interior = _box(doc, "Interior", "Dimensions.OuterWidth - 2 * Dimensions.Wall",
                    "Dimensions.OverallDepth - 2 * Dimensions.Wall",
                    "Dimensions.OverallHeight - Dimensions.Floor + 1 mm",
                    ("Dimensions.Wall", "Dimensions.Wall", "Dimensions.Floor"))
    shell = _cut(doc, "OpenTray", outer, interior)
    if "opening" in p:
        aperture = _box(doc, "Window", "Dimensions.OpeningWidth", "Dimensions.Wall + 2 mm",
                        "Dimensions.OpeningHeight",
                        ("(Dimensions.OuterWidth - Dimensions.OpeningWidth) / 2", "-1 mm",
                         "Dimensions.Floor + Dimensions.OpeningSill"))
        shell = _cut(doc, "FrontOpening", shell, aperture)
    if "posts" in p:
        pieces = [shell]
        for x in ("Dimensions.InsetX", "Dimensions.OuterWidth - Dimensions.InsetX"):
            for y in ("Dimensions.InsetY", "Dimensions.OverallDepth - Dimensions.InsetY"):
                boss = _cylinder(doc, "Boss", "Dimensions.PostDiameter / 2",
                                 "Dimensions.PostHeight + 0.1 mm", (x, y, "Dimensions.Floor - 0.1 mm"))
                bore = _cylinder(doc, "Bore", "Dimensions.BoreDiameter / 2",
                                 "Dimensions.PostHeight + 1 mm", (x, y, "Dimensions.Floor - 0.2 mm"))
                pieces.append(_cut(doc, "Post", boss, bore))
        shell = _join(doc, "TrayWithPosts", pieces)
    return _model(doc, shell, "Electronics enclosure")


def _support(doc, p):
    values = {"OuterWidth": p["width_mm"], "OverallDepth": p["depth_mm"],
              "OverallHeight": p["height_mm"], "Thickness": p["thickness_mm"]}
    if "holes" in p:
        values.update(HoleSpacing=p["holes"]["spacing_mm"], HoleDiameter=p["holes"]["diameter_mm"])
    _dimensions(doc, values)
    foot = _box(doc, "Foot", "Dimensions.OuterWidth", "Dimensions.OverallDepth", "Dimensions.Thickness")
    upright = _box(doc, "Upright", "Dimensions.OuterWidth", "Dimensions.Thickness", "Dimensions.OverallHeight")
    bracket = _join(doc, "Angle", [foot, upright])
    if "holes" in p:
        for x in ("(Dimensions.OuterWidth - Dimensions.HoleSpacing) / 2",
                  "(Dimensions.OuterWidth + Dimensions.HoleSpacing) / 2"):
            base_hole = _cylinder(doc, "BaseHole", "Dimensions.HoleDiameter / 2", "Dimensions.Thickness + 2 mm",
                                  (x, "(Dimensions.OverallDepth + Dimensions.Thickness) / 2", "-1 mm"))
            bracket = _cut(doc, "FootOpening", bracket, base_hole)
            upright_hole = _cylinder(doc, "UprightHole", "Dimensions.HoleDiameter / 2", "Dimensions.Thickness + 2 mm",
                                     (x, "-1 mm", "(Dimensions.OverallHeight + Dimensions.Thickness) / 2"),
                                     along_y=True)
            bracket = _cut(doc, "UprightOpening", bracket, upright_hole)
    return _model(doc, bracket, "Display support")


def _solid(shape):
    if shape.isNull() or len(shape.Solids) != 1 or not shape.isValid():
        raise ValueError("single valid solid required")
    solid = shape.Solids[0]
    if not solid.isClosed() or not solid.isValid() or not 1e-5 < solid.Volume <= 1e12:
        raise ValueError("invalid volume")
    if len(solid.Faces) > 2048 or len(solid.Edges) > 8192:
        raise ValueError("complexity")
    return solid


def _measure(solid):
    box = solid.optimalBoundingBox()
    bounds = [[box.XMin, box.YMin, box.ZMin], [box.XMax, box.YMax, box.ZMax]]
    if not all(abs(x) <= 1e6 for side in bounds for x in side):
        raise ValueError("coordinate range")
    size = [b-a for a, b in zip(*bounds)]
    if not all(1e-4 < value <= 1e4 for value in size):
        raise ValueError("size range")
    return {"bounds_mm": [[round(x, 6) for x in side] for side in bounds],
            "size_mm": [round(x, 6) for x in size],
            "center_mm": [round(v, 8) for v in solid.CenterOfMass],
            "area_mm2": solid.Area, "volume_mm3": solid.Volume, "valid": True,
            "faces": len(solid.Faces), "edges": len(solid.Edges), "solids": 1}


def _compare(reference, shape):
    other = _measure(_solid(shape))
    for key in ("volume_mm3", "area_mm2"):
        if not math.isclose(reference[key], other[key], abs_tol=1e-5, rel_tol=1e-7):
            raise ValueError("geometry changed")
    for side, updated in zip(reference["bounds_mm"], other["bounds_mm"]):
        if math.dist(side, updated) > 1e-4:
            raise ValueError("bounds changed")


def _run():
    global _stage
    _profile()
    import Part
    _stage = "input"
    job = json.loads(Path("job.json").read_text(encoding="utf-8"))
    op, params = job["op"], job["params"]
    modelled = op in ("freecad.enclosure", "freecad.angle_support")
    if modelled:
        _stage = "build"
        doc = App.newDocument("Workbench")
        obj = _tray(doc, params) if op == "freecad.enclosure" else _support(doc, params)
        solid = _solid(obj.Shape)
    elif op in ("freecad.step_inspect", "freecad.step_convert"):
        _stage = "source_step"
        source = Part.Shape()
        source.read("source.step")
        solid = _solid(source)
    else:
        raise ValueError("unknown operation")
    _stage = "measure"
    stats = _measure(solid)
    checks = {}
    stats.update(freecad_version=".".join(App.Version()[:3]), occ_version=str(Part.OCC_VERSION),
                 parametric=modelled, checks=checks, profile_isolated=True, gui=bool(App.GuiUp),
                 isolated_python=bool(sys.flags.isolated and sys.flags.dont_write_bytecode))
    if op == "freecad.step_inspect":
        return stats
    if modelled:
        _stage = "step_roundtrip"
        solid.exportStep("model.step")
        restored = Part.Shape()
        restored.read("model.step")
        _compare(stats, restored)
        checks["step_reopened"] = True
    else:
        doc = App.newDocument("Converted")
        obj = doc.addObject("Part::Feature", "ImportedSolid")
        obj.Shape = solid
        _model(doc, obj, "Imported solid")

    _stage = "fcstd_save"
    doc.CreatedBy = "AI Workbench"
    name = obj.Name
    doc.saveAs("model.FCStd")
    _stage = "mesh"
    import Mesh
    import MeshPart
    for angle in (.12, .06, .03):
        mesh = MeshPart.meshFromShape(Shape=solid, LinearDeflection=.025,
                                      AngularDeflection=angle, Relative=False)
        if not 4 <= mesh.CountFacets <= 200000:
            raise ValueError("mesh size")
        mesh.write("model.stl")
        reread = Mesh.Mesh("model.stl")
        err = abs(reread.Volume/stats["volume_mm3"]-1.)
        if reread.isSolid() and err <= .003:
            break
    else:
        raise ValueError("mesh accuracy")
    checks["stl_reopened"] = True
    stats.update(mesh_triangles=reread.CountFacets, mesh_volume_mm3=reread.Volume,
                 mesh_volume_relative_error=err)
    App.closeDocument(doc.Name)
    _stage = "fcstd_roundtrip"
    reopened = App.openDocument(str(Path("model.FCStd").resolve()))
    reopened.recompute()
    _compare(stats, reopened.getObject(name).Shape)
    checks["fcstd_reopened"] = True
    if modelled:
        _stage = "parametric_recompute"
        # Modify only the in-memory copy, never the exported file.
        reopened.Dimensions.OuterWidth = float(params["width_mm"])+1.
        reopened.recompute()
        width = _measure(_solid(reopened.getObject(name).Shape))["size_mm"][0]
        if not math.isclose(width, stats["size_mm"][0]+1., abs_tol=1e-5):
            raise ValueError("expressions did not recompute")
        checks["width_recompute"] = True
    App.closeDocument(reopened.Name)
    return stats


_stage = "profile"
try:
    _result = {"ok": True, "stats": _run()}
except Exception as error:
    # Never echo external STEP strings or machine-specific paths.
    _result = {"ok": False, "stage": _stage, "kind": type(error).__name__,
               "line": traceback.extract_tb(error.__traceback__)[-1].lineno}
Path("response.json").write_text(json.dumps(_result, allow_nan=False), encoding="utf-8")
