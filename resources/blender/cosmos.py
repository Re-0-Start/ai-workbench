"""Original parametric Cosmos study, in Blender's Z-up coordinates."""
from math import cos, exp, pi, sin, sqrt, tau
from random import Random

import bpy
from mathutils import Vector


ORIGIN = Vector((-0.135, 0, 0.615))
Z = Vector((0, 0, 1))
FRONT = Vector((0, -1, 0))
N = Vector((0.195, -0.88, 0.435)).normalized()
X = Z.cross(N).normalized()
Y = N.cross(X).normalized()


def mix(a, b, f):
    return a * (1 - f) + b * f


def pigment(text):
    channels = [int(text[i:i+2], 16) / 255 for i in (0, 2, 4)]
    return Vector([((x + 0.055) / 1.055) ** 2.4 if x >= 0.04045 else x / 12.92 for x in channels])


def surface(name, rough):
    mat = bpy.data.materials.new(name)
    if not mat.use_nodes:
        mat.use_nodes = True
    tree = mat.node_tree
    shader = tree.nodes.get("Principled BSDF")
    color = tree.nodes.new("ShaderNodeVertexColor")
    color.layer_name = "Pigment"
    tree.links.new(color.outputs["Color"], shader.inputs["Base Color"])
    shader.inputs["Roughness"].default_value = rough
    return mat


class Geometry:
    """Batch small botanical parts into one indexed mesh per material."""
    def __init__(self):
        self.vertices = []
        self.colors = []
        self.faces = []

    def point(self, p, c):
        self.vertices.append(p)
        self.colors.extend((*c, 1.0))

    def join(self, rows, cols, loop=False, flip=False):
        start = len(self.vertices) - rows * cols
        for i in range(rows - 1):
            base = start + i * cols
            for j in range(cols if loop else cols - 1):
                left, right = base + j, base + (j + 1) % cols
                face = (left, left + cols, right + cols, right)
                self.faces.append(face[::-1] if flip else face)

    def tube(self, path, radii, colors, sides=9, texture=0):
        last = None
        for index, c in enumerate(path):
            tangent = (path[min(index + 1, len(path) - 1)] - path[max(0, index - 1)]).normalized()
            if last is None:
                last = FRONT if abs(tangent.dot(FRONT)) < 0.90 else Z
            u = tangent.cross(last).normalized()
            v = u.cross(tangent).normalized()
            last = v
            for j in range(sides):
                angle = tau * j / sides
                offset = (u * cos(angle) + v * sin(angle)) * radii[index]
                self.point(c + offset, colors[index] * (1 + texture * sin(7 * angle)))
        self.join(len(path), sides, loop=True)

    def finish(self, name, mat):
        data = bpy.data.meshes.new(name)
        data.from_pydata(self.vertices, [], self.faces)
        shade = data.color_attributes.new(name="Pigment", type="FLOAT_COLOR", domain="POINT")
        shade.data.foreach_set("color", self.colors)
        data.color_attributes.active_color = shade
        data.materials.append(mat)
        data.polygons.foreach_set("use_smooth", [True] * len(data.polygons))
        data.update()
        obj = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(obj)
        return obj


def petals(count, rng):
    mat = surface("Silk • coral", 0.49)
    root, heart = pigment("88143F"), pigment("E84463")
    lip, edge = pigment("FF938B"), pigment("FFBEAA")
    phase = rng.uniform(-0.035, 0.045)
    for i in range(count):
        angle = 0.19 + tau * i / count + rng.uniform(-0.034, 0.034) + phase
        long = cos(angle)*X + sin(angle)*Y
        side = -sin(angle)*X + cos(angle)*Y
        length = rng.uniform(1.235, 1.365)
        width = min(0.73, 0.453 * (8 / count) ** 0.86) * rng.uniform(0.94, 1.07)
        twist = rng.uniform(-0.125, 0.063)
        curl = rng.uniform(0.015, 0.32) + (0.14 if i % 2 else -0.095)
        bend = rng.uniform(-0.095, 0.095)
        offset = rng.uniform(-0.080, 0.025)
        flutter = rng.uniform(0, tau)
        fold_phase = rng.uniform(-0.2, 0.2)
        warmth = rng.uniform(0.80, 1.05)
        rim = mix(lip, edge, rng.uniform(0, 0.55))
        g = Geometry()
        rows, cols = 55, 89
        for a in range(rows):
            t = a / (rows - 1)
            # Fans taper into a slender claw, with shallow clefts at the distal end.
            spread = (0.155 + 0.94 * sin(1.88*t)**0.98) * (1 - 0.28*t**5)
            for b in range(cols):
                s = 2*b / (cols - 1) - 1
                flute = s + 0.028*sin(7*s + 2.1*t + flutter) + 0.016*sin(t*5+flutter)
                scallop = 0.053 * (0.5 + 0.5*cos(3.7*pi*s + fold_phase))**4
                scallop += 0.020 * (0.5 + 0.5*cos(8.7*pi*s + flutter))**3
                scallop += 0.073 * exp(-((s-0.035)/0.086)**2)
                r = 0.14 + length*t - t**4 * (0.17*s**4 + scallop + 0.025*sin(7*s+flutter))
                w = spread*width*s*(1 + 0.015*sin(17*t + flutter) + 0.009*sin(29*t+s))
                w += bend*t*t
                height = offset*sin(pi*t) + 0.082*sin(pi*t*1.18) + curl*t**3
                height += (0.12*s*s + twist*s) * spread
                height += 0.027*sin(3*pi*flute + fold_phase) * spread
                height += 0.008*sin(7*pi*flute + 0.6) * spread
                height += 0.0011*sin(17*pi*flute + 0.9*sin(t*6)) * spread
                height += t**4 * (0.036*sin(7*s + flutter) + 0.016*cos(15*s+flutter))
                gpos = ORIGIN + long*r + side*w + N*height
                tone = mix(root, heart, min(1, t * 3.3)**0.8)
                tone = mix(tone, rim, min(1, max(0, t - 0.18) * 1.23)**0.9)
                vein = (0.5 + 0.5*cos(11*pi*flute + 0.85*sin(2*t)))**7
                fine = (0.5 + 0.5*cos(21*pi*flute - 0.48))**3
                tone *= warmth * (1 - (0.34*vein + 0.13*fine)*(1.06 - t*0.56))
                tone = mix(tone, edge, (0.31*t**11 + 0.15*s**10)*t)
                g.point(gpos, tone)
        g.join(rows, cols)
        g.finish(f"Petal {i+1:02}", mat)


def florets(rng):
    g = Geometry()
    mat = surface("Pollen • ochre", 0.64)
    bronze, saffron = pigment("772F0D"), pigment("C6660C")
    yellow, tip, honey = pigment("FFB319"), pigment("FFDB64"), pigment("CD5406")
    # Domed receptacle below the spiral of individual tubular disk florets.
    row_count, ring_count = 15, 64
    for i in range(row_count):
        t = i / (row_count - 1)
        for j in range(ring_count):
            az = tau * j / ring_count
            radial = cos(az)*X + sin(az)*Y
            g.point(ORIGIN + N*(0.209 - 0.155*t*t) + radial*(0.001 + 0.329*t),
                    mix(saffron, bronze, t))
    g.join(row_count, ring_count, loop=True)
    total = 207
    for i in range(total):
        f = sqrt((i + 0.5)/total)
        angle = i * pi * (3 - sqrt(5))
        axis = cos(angle)*X + sin(angle)*Y
        radius = 0.305*f + rng.uniform(-0.007, 0.007)
        loc = ORIGIN + radius*axis + N*(0.203 - 0.10*f*f)
        up = (N + (0.46*f)*axis).normalized()
        dx = (-sin(angle)*X + cos(angle)*Y)
        dy = up.cross(dx)
        height = (0.03 + 0.075*f + rng.uniform(-0.017, 0.022))
        width = rng.uniform(0.017, 0.025)
        col = mix(honey, yellow, min(1, 1.18*f)) * rng.uniform(0.57, 1.03)
        pol = mix(yellow, tip, rng.uniform(0, 0.86)) * (0.31 + 0.69*f)
        # A five-lobed corolla around a darker throat, tipped with pollen.
        for h, w, color, teeth in [
            (-0.43, 0.57, bronze, 0), (0.51, 0.68, col*0.68, 0),
            (0.76, 0.85, col, 0), (0.87, 1.17, pol, 1), (0.78, 0.58, col, 1),
            (0.64, 0.30, bronze, 0),
        ]:
            for j in range(10):
                az = tau * j / 10 + i * 0.23
                tooth = teeth * (j % 2)
                d = (dx*cos(az) + dy*sin(az)) * (width * (w + 0.13*tooth))
                g.point(loc + up*(height*h + tooth*0.018) + d, color)
        g.join(6, 10, loop=True, flip=True)
        d = dx * rng.uniform(-0.014, 0.014)
        h = height * rng.uniform(1.0, 1.25)
        g.tube([loc+up*(h*k)+d*k for k in (0.48, 0.95, 1.03, 1.08)],
               [0.004, 0.008, 0.009, 0.002], [bronze, honey, pol, tip], sides=6)
    g.finish("Golden florets", mat)


def stem(t):
    return ORIGIN - 0.13*N + Vector((0.47*sin(1.33*pi*t)*t + 0.27*t, 0.04*sin(6*t), -2.93*t))


def foliage():
    mat = surface("Leaf • olive", 0.55)
    g = Geometry()
    shadow = pigment("33451E")
    olive = pigment("73873F")
    basil = pigment("4C712D")
    lime = pigment("ABB956")
    path = [stem(i/72) for i in range(73)]
    g.tube(path, [0.027 + 0.012*(i/72) + 0.071*exp(-(i/2.5)**2) for i in range(73)],
           [mix(olive, basil, i/72) for i in range(73)], sides=24, texture=0.18)
    for j in range(9):
        axis = cos(tau*j/9)*X + sin(tau*j/9)*Y
        side = axis.cross(N)
        for i in range(14):
            t = i/13
            for k in range(7):
                s = (k - 3)/3
                g.point(ORIGIN + N*(-0.17 + 0.162*t - 0.028*(1 - s*s)*sin(pi*t)) +
                        axis*(0.025 + t*0.45) + side*0.112*s*sin(pi*t)**0.66,
                        mix(shadow, olive, t))
        g.join(14, 7)
    g.finish("Stem and sepals", mat)
    g = Geometry()

    def leaf(origin, reach, arc, width, angle, depth, shade=1):
        direction = Vector((reach, depth, angle))
        side = FRONT.cross(direction).normalized()
        def evaluate(t, s):
            edge = (0.011 + sin(pi*t)**0.86) * width * (1 + 0.017*sin(t*42))
            offset = s * edge
            wave = 0.29*sin(5*t + 0.4)
            fold = -edge * (0.35*abs(s)**0.67 + wave*s + 0.16*s*s)
            center = origin + direction*t + Z*(sin(pi*t)*arc)
            return center + side*offset + FRONT*fold
        rows, cols = 44, 17
        for i in range(rows):
            t = i / (rows - 1)
            for j in range(cols):
                s = 2*j / (cols - 1) - 1
                c = mix(basil, olive, 0.47 + 0.37*s)
                c = mix(c, shadow, 0.52*(1-t)**1.5)
                c = mix(c, lime, 0.36*t*t + 0.18*abs(s)**8)
                vein = (0.5 + 0.5*cos((t - abs(s)*0.082)*tau*9))**6
                g.point(evaluate(t, s), c * shade * (1 + 0.105*vein))
        g.join(rows, cols)
        g.tube([evaluate(i/24, 0) for i in range(25)],
               [width*0.074*(1 - i/25) for i in range(25)], [lime*0.8]*25, sides=5)
        if width > 0.09:
            for q in (-1, 1):
                for j in range(1, 9):
                    g.tube([evaluate(j/10 + 0.087*(k/7), q*k/8) for k in range(8)],
                           [0.0024*(1 - k/9) for k in range(8)], [olive*1.24]*8, sides=4)

    for t0, direction, length, height, slope, tilt in [
        (0.74, 1, 1.14, 0.98, -0.115, -0.16), (0.82, -1, 1.19, 0.73, 0.11, -0.09)
    ]:
        origin = stem(t0)
        def branch(t):
            return origin + Vector((direction*length*t, tilt*t, height*t+slope*sin(pi*t)))
        g.tube([branch(i/32) for i in range(21)],
               [0.018*(1-i/25) for i in range(21)], [olive]*21, sides=9)
        leaf(branch(0.59), direction*length*0.645, slope*0.7, 0.104, height*0.53, tilt)
        leaf(branch(0.210), direction*length*0.52, 0.047, 0.084, -height*0.018, tilt*0.5, 0.92)
        leaf(branch(0.243), direction*length*0.151, -0.015, 0.063, height*0.52, -tilt, 0.85)
        leaf(branch(0.439), direction*length*0.615, 0.072, 0.091, height*0.081, 0.06)
        leaf(branch(0.496), direction*length*0.246, 0.036, 0.092, height*0.656, 0.028)
    g.finish("Olive foliage", mat)


def build(count, seed):
    rng = Random(seed)
    petals(count, rng)
    florets(rng)
    foliage()


def photograph(scene, camera, light):
    # Add optical microstructure only after the portable vertex-color export.
    for name, scale, weight, gloss in [
        ("Silk • coral", 180, 0.18, 0.15),
        ("Leaf • olive", 126, 0.16, 0.18),
        ("Pollen • ochre", 115, 0.23, 0.16),
    ]:
        mat = bpy.data.materials[name]
        tree = mat.node_tree
        bsdf = tree.nodes.get("Principled BSDF")
        bsdf.inputs["Specular IOR Level"].default_value = gloss
        noise = tree.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = 2
        bump = tree.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = weight
        bump.inputs["Distance"].default_value = 0.0028
        tree.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        tree.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        if name.startswith("Silk"):
            translucent = tree.nodes.new("ShaderNodeBsdfTranslucent")
            blend = tree.nodes.new("ShaderNodeMixShader")
            blend.inputs[0].default_value = 0.19
            tree.links.new(bsdf.inputs["Base Color"].links[0].from_socket, translucent.inputs["Color"])
            tree.links.new(bsdf.outputs[0], blend.inputs[1])
            tree.links.new(translucent.outputs[0], blend.inputs[2])
            tree.links.new(blend.outputs[0], tree.nodes.get("Material Output").inputs["Surface"])
    # A softly lit paper sweep catches only a faint shadow of the stem.
    bpy.ops.mesh.primitive_plane_add(size=10, location=(0, 1.06, 0), rotation=(pi/2, 0, 0))
    paper = bpy.context.object
    paper.visible_diffuse = False
    paper.visible_glossy = False
    paper.visible_shadow = False
    mat = bpy.data.materials.new("Warm ivory sweep")
    if not mat.use_nodes:
        mat.use_nodes = True
    tree = mat.node_tree
    bsdf = tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*pigment("6A6966"), 1)
    bsdf.inputs["Specular IOR Level"].default_value = 0
    bsdf.inputs["Emission Color"].default_value = (*pigment("F9F3E5"), 1)
    bsdf.inputs["Emission Strength"].default_value = 0.86
    mat.cycles.emission_sampling = "NONE"
    paper.data.materials.append(mat)
    light("North window", (-3.4, -4.25, 5.7), ORIGIN, 4.3, 643, (1.0, 0.94, 0.88))
    light("Silk fill", (3.7, -3.6, 0.25), ORIGIN, 4.1, 218, (0.89, 0.93, 1.0))
    light("Sun through petal", (1.96, 1.54, 3.8), ORIGIN, 2.8, 303, (1.0, 0.78, 0.57))
    top = max(v.co.z for mesh in bpy.data.meshes if mesh.name.startswith("Petal") for v in mesh.vertices)
    dz = max(0.0, top + 0.28 - 2.175)
    camera(scene, (0, -8, dz), Vector((0, 0, dz)), 4.35)
