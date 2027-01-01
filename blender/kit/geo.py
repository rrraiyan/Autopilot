"""Shapes, colours and light for the kit. Runs inside Blender only. Metres, z up, everything faces -Y."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Vector

sys.path.append(str(Path(__file__).resolve().parents[2] / "src"))  # recipes.py is plain Python, shared with the engine
from autopilot.builders import recipes  # noqa: E402

TOON = False  # flat colours with ink lines instead of soft 3D light (set by render.py)


def linear(rgb) -> tuple:
    """sRGB 0..255 (or a colour's name) to Blender's linear 0..1."""
    if isinstance(rgb, str):
        rgb = recipes.COLOURS[rgb]
    return tuple(((v / 255 + .055) / 1.055) ** 2.4 if v > 10 else v / 255 / 12.92 for v in rgb)


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _mats.clear()
    return bpy.context.scene


_mats: dict = {}


def mat(colour, finish="plain", rough=None, sss=0.0):
    key = (str(colour), finish, rough, sss)
    if key in _mats:
        return _mats[key]
    m = bpy.data.materials.new(f"m{len(_mats)}")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes["Principled BSDF"]
    c = linear(colour)
    b.inputs["Base Color"].default_value = (*c, 1)
    b.inputs["Roughness"].default_value = rough if rough is not None else \
        {"wood": .55, "metal": .28, "glass": .08, "cloth": .9, "leaf": .7, "shiny": .18}.get(finish, .6)
    if finish == "metal":
        b.inputs["Metallic"].default_value = .9
    if finish == "glass":
        b.inputs["Coat Weight"].default_value = 1
    if finish == "shiny":
        b.inputs["Coat Weight"].default_value = .6
    if finish == "cloth" and not TOON:
        b.inputs["Sheen Weight"].default_value = .35
    if finish == "glow":
        b.inputs["Emission Color"].default_value = (*c, 1)
        b.inputs["Emission Strength"].default_value = 2.2
    if sss and not TOON:
        b.inputs["Subsurface Weight"].default_value = sss
        b.inputs["Subsurface Radius"].default_value = (1, .35, .2)
        b.inputs["Subsurface Scale"].default_value = .02
    if finish in ("wood", "cloth", "leaf") and not TOON:
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Detail"].default_value = 6
        noise.inputs["Scale"].default_value = {"wood": 5, "cloth": 220, "leaf": 14}[finish]
        coord = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if finish == "wood":
            mp.inputs["Scale"].default_value = (1, 9, 9)
            ramp = nt.nodes.new("ShaderNodeMix")
            ramp.data_type = "RGBA"
            ramp.inputs[6].default_value = (*(v * .62 for v in c), 1)
            ramp.inputs[7].default_value = (*(min(1, v * 1.25) for v in c), 1)
            nt.links.new(noise.outputs["Fac"], ramp.inputs[0])
            nt.links.new(ramp.outputs[2], b.inputs["Base Color"])
        nt.links.new(coord.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = {"wood": .12, "cloth": .18, "leaf": .7}[finish]
        bump.inputs["Distance"].default_value = .02 if finish == "leaf" else .004
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    _mats[key] = m
    return m


def obj(name, verts, faces, material, sub=0, smooth=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(map(float, v)) for v in verts], [], faces)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    if material:
        me.materials.append(material)
    if smooth:
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if sub:
        s = o.modifiers.new("s", "SUBSURF")
        s.levels = s.render_levels = sub
    return o


def _closed(rings):
    """Faces joining rings of equal length, with a fan at each end."""
    n, faces, verts = len(rings[0]), [], [v for r in rings for v in r]
    for j in range(len(rings) - 1):
        for i in range(n):
            a, b = j * n + i, j * n + (i + 1) % n
            faces.append((a, b, b + n, a + n))
    faces += [tuple(reversed(range(n))), tuple(range((len(rings) - 1) * n, len(rings) * n))]
    return verts, faces


def smooth_path(pts, k=5):
    """Catmull-Rom through points of any dimension."""
    p = [np.array(q, float) for q in pts]
    p = [2 * p[0] - p[1], *p, 2 * p[-1] - p[-2]]
    out = []
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        for t in np.linspace(0, 1, k, endpoint=False):
            out.append(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return out + [p[-2]]


def tube(name, pts, radii, material, n=14, k=5, flat=1.0, sub=1):
    """A soft limb or cord through pts; radii per point; flat < 1 squashes it front to back."""
    path = smooth_path([(*p, r) for p, r in zip(pts, radii)], k)
    xyz, rad = [q[:3] for q in path], [max(.0005, q[3]) for q in path]
    rings, side = [], None
    for i, q in enumerate(xyz):
        d = Vector(xyz[min(i + 1, len(xyz) - 1)] - xyz[max(i - 1, 0)]).normalized()
        if side is None:
            side = d.cross(Vector((0, 1, 0)))
            side = side.normalized() if side.length > .05 else Vector((1, 0, 0))
        side = (side - d * side.dot(d)).normalized()
        up = d.cross(side)
        rings.append([Vector(q) + side * math.cos(a) * rad[i] + up * math.sin(a) * rad[i] * flat
                      for a in (2 * math.pi * s / n for s in range(n))])
    for end, way in ((0, -1), (-1, 1)):  # round the ends
        d = Vector(xyz[end] - xyz[1 if end == 0 else -2]).normalized()
        cap = [Vector(xyz[end]) + (v - Vector(xyz[end])) * .6 + d * rad[end] * .7 for v in rings[end]]
        rings = [cap, *rings] if way < 0 else [*rings, cap]
    v, f = _closed(rings)
    return obj(name, v, f, material, sub)


def loft(name, rings, material, n=36, sub=1, power=2.3, fold=0.0, folds=9):
    """A body from flat rings bottom to top: (z, half width, half depth, y[, x]). power > 2 squares it a little; fold adds cloth folds
    that fade towards the top."""
    path = smooth_path([(*r, 0)[:5] for r in rings], 4)
    out, z0, z1 = [], path[0][0], path[-1][0]
    for z, rx, ry, y, x in path:
        ring = []
        for s in range(n):
            a = 2 * math.pi * s / n
            c, d = math.cos(a), math.sin(a)
            m = (abs(c) ** power + abs(d) ** power) ** (-1 / power)
            w = 1 + fold * math.sin(a * folds + 1.3) * (1 - (z - z0) / (z1 - z0)) ** 1.5
            ring.append((x + c * m * rx * w, y + d * m * ry * w, z))
        out.append(ring)
    v, f = _closed(out)
    return obj(name, v, f, material, sub)


def ball(name, at, size, material, turn=(0, 0, 0), seg=32, sub=0):
    """An ellipsoid; size is its full width, depth and height."""
    bpy.ops.mesh.primitive_uv_sphere_add(radius=.5, segments=seg, ring_count=seg // 2, location=at, rotation=[math.radians(t) for t in turn])
    o = bpy.context.active_object
    o.name, o.scale = name, size
    o.data.materials.append(material)
    o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
    return o


def part(p: dict, name="part", n=0):
    """One part of a thing (recipes.parts) as an object. n, its number, makes it a hair larger: two faces in exactly the same
    place would flicker black."""
    w, d, h = (v + .0009 * n for v in p["size"])
    turn = tuple(math.radians(t) for t in p["turn"])
    m = mat(p["colour"], p["finish"])
    if p["shape"] == "ball":
        return ball(name, p["at"], (w, d, h), m, p["turn"])
    add = bpy.ops.mesh
    if p["shape"] == "box":
        add.primitive_cube_add(size=1, location=p["at"], rotation=turn)
    elif p["shape"] == "cyl":
        add.primitive_cylinder_add(radius=.5, depth=1, vertices=40, location=p["at"], rotation=turn)
    elif p["shape"] == "cone":
        add.primitive_cone_add(radius1=.5, radius2=.06, depth=1, vertices=40, location=p["at"], rotation=turn)
    elif p["shape"] == "ring":
        add.primitive_torus_add(major_radius=.46, minor_radius=.04, major_segments=40, minor_segments=10, location=p["at"], rotation=turn)
    else:  # dome: the upper half of a ball
        add.primitive_uv_sphere_add(radius=.5, segments=32, ring_count=16, location=p["at"], rotation=turn)
        o = bpy.context.active_object
        for v in o.data.vertices:
            v.co.z = max(v.co.z * 2 - .5, -.5) if v.co.z > 0 else -.5
    o = bpy.context.active_object
    o.name = name
    o.scale = (w, d, h) if p["shape"] != "ring" else (w, d, max(w, d) * max(.6, h / .08))
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(m)
    o.data.polygons.foreach_set("use_smooth", [p["shape"] != "box"] * len(o.data.polygons))
    if p["shape"] in ("box", "cyl") and min(w, d, h) > .012:  # no edge in the world is perfectly sharp
        b = o.modifiers.new("b", "BEVEL")
        b.width, b.segments, b.limit_method = min(.03, min(w, d, h) * .22), 3, "ANGLE"
        b.harden_normals = False
        if p["shape"] == "cyl":
            o.data.polygons.foreach_set("use_smooth", [len(f.vertices) == 4 for f in o.data.polygons])
    return o


def thing(name, own=None, at=(0, 0, 0), face=0.0, size=1.0):
    """A whole thing from its parts, hung on one empty so that it can be placed."""
    root = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(root)
    out = [part(p, f"{name}_{i}", i + 1) for i, p in enumerate(recipes.thing(name, own))]
    for o in out:
        o.parent = root
    root.location, root.rotation_euler, root.scale = at, (0, 0, math.radians(face)), (size,) * 3
    return root, out


def lamp(kind, at, aim, energy, colour=(1, 1, 1), size=1.0):
    d = bpy.data.lights.new("l", kind)
    d.energy, d.color = energy, colour
    if kind == "AREA":
        d.size = size
    elif kind == "SUN":
        d.angle = math.radians(size)
    else:
        d.shadow_soft_size = size
    o = bpy.data.objects.new("l", d)
    o.location = at
    o.rotation_euler = (Vector(aim) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(o)
    return o


def world(colour, strength):
    w = bpy.data.worlds.new("w")
    bpy.context.scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs[0].default_value, bg.inputs[1].default_value = (*linear(colour), 1), strength
    return w


def turned(v, yaw):
    return Euler((0, 0, yaw)).to_matrix() @ Vector(v)
