"""Private, fixed Blender entry point. Arguments contain one local JSON job only."""
import json
from math import cos, isfinite, radians, sin, tau
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def rgb(text):
    def linear(x):
        return x / 12.92 if x < 0.04045 else ((x + 0.055) / 1.055) ** 2.4
    return tuple(linear(int(text[i:i+2], 16) / 255) for i in (1, 3, 5)) + (1.0,)


def material(name, color, roughness=0.52, metallic=0):
    mat = bpy.data.materials.new(name)
    if not mat.use_nodes:
        mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = rgb(color)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    mat.diffuse_color = rgb(color)
    return mat


def create_primitives(objects):
    ops = bpy.ops.mesh
    for index, item in enumerate(objects):
        kind = item["shape"]
        if kind == "box":
            ops.primitive_cube_add(size=1)
        elif kind == "sphere":
            ops.primitive_uv_sphere_add(segments=64, ring_count=32, radius=0.5)
        elif kind == "ico":
            ops.primitive_ico_sphere_add(subdivisions=2, radius=0.5)
        elif kind == "torus":
            ops.primitive_torus_add(major_segments=80, minor_segments=32,
                                    major_radius=0.39, minor_radius=0.11)
        elif kind == "cone":
            ops.primitive_cone_add(vertices=64, radius1=0.5, radius2=0, depth=1)
        else:
            ops.primitive_cylinder_add(vertices=64, radius=0.5, depth=1)
        obj = bpy.context.object
        obj.name = obj.data.name = f"{kind}_{index:02}"
        obj.scale = item.get("scale", [1, 1, 1])
        obj.location = item.get("position", [0, 0, 0])
        obj.rotation_euler = [radians(deg) for deg in item.get("rotate", [0, 0, 0])]
        if kind in ("box", "cylinder", "cone"):
            bevel = obj.modifiers.new("Edge highlights", "BEVEL")
            bevel.width = 0.026
            bevel.segments = 4
            bevel.harden_normals = True
            bpy.ops.object.modifier_apply(modifier=bevel.name)
            obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
        if kind in ("sphere", "torus"):
            bpy.ops.object.shade_smooth()
        obj.data.materials.append(material(obj.name, item.get("color", "#599694"),
                                           item.get("roughness", 0.34), item.get("metallic", 0)))


def import_geometry(path):
    if path.suffix == ".glb":
        status = bpy.ops.import_scene.gltf(filepath=str(path), import_pack_images=True)
    elif path.suffix == ".obj":
        status = bpy.ops.wm.obj_import(filepath=str(path), forward_axis="NEGATIVE_Z", up_axis="Y")
    elif path.suffix == ".stl":
        status = bpy.ops.wm.stl_import(filepath=str(path), use_facet_normal=False,
                                       forward_axis="Y", up_axis="Z")
    else:
        raise ValueError("Unsupported source format")
    if "FINISHED" not in status:
        raise ValueError("No geometry could be imported")
    clay = material("Porcelain", "#C79374")
    meshes = []
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH" and not obj.data.materials:
            obj.data.materials.append(clay)
        if obj.type == "MESH" and obj.data.polygons:
            meshes.append(obj)
    if not meshes:
        raise ValueError("Model contains no faces")


def export_glb(folder, filename="scene.glb"):
    status = bpy.ops.export_scene.gltf(
        filepath=str(folder / filename), export_format="GLB", export_apply=True,
        export_animations=False, export_cameras=False, export_lights=False,
        export_vertex_color="ACTIVE", export_yup=True)
    if "FINISHED" not in status:
        raise RuntimeError("GLB export failed")


def convert(folder, fmt):
    if fmt == "glb":
        export_glb(folder, "converted.glb")
        return
    if fmt == "obj":
        for i, obj in enumerate(bpy.context.scene.objects):
            if obj.type == "MESH":
                obj.name = obj.data.name = f"Mesh_{i:03}"
        status = bpy.ops.wm.obj_export(filepath=str(folder / "converted.obj"),
                                        export_materials=False, export_uv=False,
                                        forward_axis="NEGATIVE_Z", up_axis="Y")
    elif fmt == "stl":
        status = bpy.ops.wm.stl_export(filepath=str(folder / "converted.stl"),
                                        ascii_format=False, forward_axis="Y", up_axis="Z")
    else:
        raise ValueError("Unsupported mesh output format")
    if "FINISHED" not in status:
        raise RuntimeError("Mesh export failed")


def configure(scene, size, samples, transparent=False):
    scene.render.engine = "CYCLES"
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 2
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.max_bounces = 3
    scene.cycles.diffuse_bounces = 2
    scene.cycles.glossy_bounces = 2
    scene.cycles.sample_clamp_indirect = 3
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = transparent
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.use_stamp = False
    scene.world = bpy.data.worlds.new("Softbox")
    if not scene.world.use_nodes:
        scene.world.use_nodes = True


def world(scene, color, fill=0.36):
    tree = scene.world.node_tree
    bg = tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (1, 1, 1, 1)
    bg.inputs["Strength"].default_value = fill
    path = tree.nodes.new("ShaderNodeLightPath")
    output = tree.nodes.get("World Output")
    mix = tree.nodes.new("ShaderNodeMixShader")
    visible = tree.nodes.new("ShaderNodeBackground")
    visible.inputs["Color"].default_value = rgb(color)
    tree.links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
    tree.links.new(bg.outputs[0], mix.inputs[1])
    tree.links.new(visible.outputs[0], mix.inputs[2])
    tree.links.new(mix.outputs[0], output.inputs["Surface"])


def point_at(obj, target):
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()


def light(name, location, target, diameter, power, color):
    data = bpy.data.lights.new(name, "AREA")
    data.energy = power
    data.shape = "DISK"
    data.size = diameter
    data.color = color
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    point_at(obj, target)


def camera(scene, location, target, scale):
    if not scene.camera:
        cam = bpy.data.cameras.new("Orthographic lens")
        scene.camera = bpy.data.objects.new("Portrait camera", cam)
        bpy.context.collection.objects.link(scene.camera)
    obj = scene.camera
    obj.data.type = "ORTHO"
    obj.data.ortho_scale = scale
    obj.data.clip_start = max(0.00001, scale / 1000)
    obj.data.clip_end = max(100, scale * 30)
    obj.location = location
    point_at(obj, target)


def render(scene, path):
    scene.render.filepath = str(path)
    if "FINISHED" not in bpy.ops.render.render(write_still=True):
        raise RuntimeError("Render failed")


def studio(scene, options, folder, spinning):
    bpy.context.view_layer.update()
    objects = [obj for obj in scene.objects if obj.type == "MESH" and obj.data.polygons]
    if not objects:
        raise ValueError("No mesh faces found")
    corners = [obj.matrix_world @ Vector(v) for obj in objects for v in obj.bound_box]
    if not all(isfinite(c) and abs(c) < 1e8 for v in corners for c in v):
        raise ValueError("Nonfinite or out-of-range model bounds")
    lo = Vector(map(min, zip(*corners)))
    hi = Vector(map(max, zip(*corners)))
    center = (hi + lo) / 2
    diameter = (hi - lo).length
    if diameter < 1e-5:
        raise ValueError("No spatial extent")
    # Fit all views to the same orthographic scale. Compute support for each
    # camera direction in bulk, avoiding frame-to-frame changes in magnification.
    import numpy as np
    points = []
    for obj in objects:
        raw = np.empty(3 * len(obj.data.vertices), dtype=np.float32)
        obj.data.vertices.foreach_get("co", raw)
        matrix = np.asarray(obj.matrix_world)
        points.append(raw.reshape((-1, 3)) @ matrix[:3, :3].T + matrix[:3, 3] - np.asarray(center))
    points = np.concatenate(points)
    if not np.isfinite(points).all():
        raise ValueError("Invalid mesh positions")
    angle = radians(options["elevation"])
    frames = options.get("frames", 1)
    directions = []
    scale = 0
    for n in range(frames):
        az = radians(options["azimuth"]) + n * tau / frames
        eye = Vector((sin(az)*cos(angle), -cos(az)*cos(angle), sin(angle)))
        directions.append(eye)
        right = Vector((cos(az), sin(az), 0))
        up = eye.cross(right)
        scale = max(scale, float(np.abs(points @ np.asarray([right, up]).T).max()) * 2.32)
    scale = max(scale, 0.001 * diameter)
    back = options["background"]
    configure(scene, options["size"], 6 if spinning else 18, back == "transparent")
    world(scene, {"white": "#FFFFFF", "ivory": "#F6F1E7", "slate": "#27313A"}.get(back, "#FFFFFF"))
    for name, offset, size, power, color in [
        ("Key", (-1, -1.1, 1.7), 1.35, 46, (1.0, 0.93, 0.83)),
        ("Fill", (1.6, -0.7, 0.7), 1.3, 23, (0.82, 0.91, 1.0)),
        ("Rim", (0.6, 1.1, 1.2), 0.85, 47, (1.0, 0.96, 0.93)),
    ]:
        light(name, center + diameter * Vector(offset), center, size * diameter, power * diameter**2, color)
    for index, eye in enumerate(directions):
        camera(scene, center + 3 * diameter * eye, center, scale)
        scene.camera.data.clip_end = max(100, diameter * 10)
        render(scene, folder / (f"view{index:02}.png" if spinning else "render.png"))


def main():
    job = Path(sys.argv[sys.argv.index("--") + 1])
    folder = job.parent
    request = json.loads(job.read_text(encoding="utf8"))
    op, options = request["op"], request["options"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    if op == "flower.blender":
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import cosmos
        cosmos.build(options["petals"], options["seed"])
        export_glb(folder)
        configure(scene, options["size"], 20)
        world(scene, "#FAF4E8", 0.28)
        cosmos.photograph(scene, camera, light)
        render(scene, folder / "render.png")
    elif op == "blender.convert":
        import_geometry(folder / options["src"])
        convert(folder, options["format"])
    elif op in ("blender.scene", "blender.render", "blender.turntable"):
        if op == "blender.scene":
            create_primitives(options["objects"])
            export_glb(folder)
        else:
            import_geometry(folder / options["src"])
        studio(scene, options, folder, op == "blender.turntable")
    else:
        raise ValueError("Unknown operation")


if __name__ == "__main__":
    main()
