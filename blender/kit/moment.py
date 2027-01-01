"""A short shot where things move by real physics (Blender's Bullet solver and cloth): a vase falls and breaks, a pile topples,
money rains, a sheet drops over something. Runs inside Blender only. The simulation costs seconds; drawing the frames costs the rest.
"""
from __future__ import annotations

import math
import random

import bmesh
import bpy
from mathutils import Vector

from kit import geo
from kit.geo import mat, part

FPS = 24


def world(seconds):
    sc = bpy.context.scene
    sc.render.fps, sc.frame_start, sc.frame_end = FPS, 1, round(seconds * FPS)
    bpy.ops.rigidbody.world_add()
    w = sc.rigidbody_world
    w.substeps_per_frame, w.solver_iterations = 20, 30
    w.point_cache.frame_end = sc.frame_end


def body(o, mass=1.0, kind="ACTIVE", shape="CONVEX_HULL", bounce=.25, rub=.6):
    bpy.context.view_layer.objects.active = o
    for x in bpy.context.selected_objects:
        x.select_set(False)
    o.select_set(True)
    bpy.ops.rigidbody.object_add(type=kind)
    b = o.rigid_body
    b.mass, b.collision_shape, b.restitution, b.friction = mass, shape, bounce, rub
    b.use_margin, b.collision_margin = True, .001
    return o


def solid(what, own, at, turn=(0, 0, 0), size=1.0):
    """A whole thing as one mesh, so that it falls as one."""
    root, parts = geo.thing(what, own, (0, 0, 0), 0, size)
    bpy.context.view_layer.update()
    for o in parts:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
        bpy.context.view_layer.objects.active = o
        for m in list(o.modifiers):
            bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.data.objects.remove(root)
    for x in bpy.context.selected_objects:
        x.select_set(False)
    for o in parts:
        o.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    if len(parts) > 1:
        bpy.ops.object.join()
    o = bpy.context.active_object
    bpy.ops.object.transform_apply()
    bpy.ops.object.origin_set(type="ORIGIN_CENTER_OF_VOLUME")
    o.location = Vector(at) + Vector((0, 0, o.location.z))
    o.rotation_euler = [math.radians(t) for t in turn]
    return o


def chunks(o, n, rnd):
    """The mesh cut into about n sharp pieces along random planes."""
    todo = [o]
    while len(todo) < n:
        todo.sort(key=lambda x: -(x.dimensions.x * x.dimensions.y * x.dimensions.z))
        big = todo.pop(0)
        c = sum((Vector(v) for v in big.bound_box), Vector()) / 8
        cut = Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, .8))).normalized()
        for side in (True, False):
            bm = bmesh.new()
            bm.from_mesh(big.data)
            r = bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=c, plane_no=cut, clear_inner=side, clear_outer=not side)
            edges = [e for e in r["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
            if edges:
                bmesh.ops.holes_fill(bm, edges=edges)
            if len(bm.verts) > 3:
                me = big.data.copy()
                bm.to_mesh(me)
                p = bpy.data.objects.new("chunk", me)
                p.matrix_world = big.matrix_world
                bpy.context.scene.collection.objects.link(p)
                todo.append(p)
            bm.free()
        bpy.data.objects.remove(big)
        bpy.context.view_layer.update()
    for p in todo:
        for x in bpy.context.selected_objects:
            x.select_set(False)
        p.select_set(True)
        bpy.context.view_layer.objects.active = p
        bpy.ops.object.origin_set(type="ORIGIN_CENTER_OF_VOLUME")
    return todo


def build(r: dict, own=None):
    """r: {"kind", "what", "seconds", "floor_color", "wall_color"}. Returns how wide the view must be, in metres."""
    rnd = random.Random(7)
    secs = float(r.get("seconds", 2.5))
    world(secs)
    ground = part({"shape": "box", "at": (0, 0, -.1), "size": (14, 14, .2), "colour": r.get("floor_color", "tan"), "finish": "wood", "turn": (0, 0, 0)})
    body(ground, kind="PASSIVE", shape="BOX", bounce=.35)
    part({"shape": "box", "at": (0, 4.5, 3), "size": (16, .2, 6), "colour": r.get("wall_color", "cream"), "finish": "plain", "turn": (0, 0, 0)})
    what, kind = r.get("what", "vase"), r["kind"]
    size = max(geo.recipes.height(what, own), .05)
    if kind == "shatter":
        o = solid(what, own, (0, 0, max(.5, size * 1.6)), (14, 8, 0))
        bpy.context.view_layer.update()
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        ps = chunks(o, 26, rnd)
        for p in ps:  # the pieces hold together until they land: joints that break under load
            body(p, .15, bounce=.15)
            p.rigid_body.use_deactivation = False
        for i, a in enumerate(ps):
            for b in sorted(ps[i + 1:], key=lambda q: (q.location - a.location).length)[:3]:
                e = bpy.data.objects.new("glue", None)
                e.location = (a.location + b.location) / 2
                bpy.context.scene.collection.objects.link(e)
                bpy.context.view_layer.objects.active = e
                bpy.ops.rigidbody.constraint_add(type="FIXED")
                k = e.rigid_body_constraint
                k.object1, k.object2, k.use_breaking, k.breaking_threshold, k.disable_collisions = a, b, True, .35, False
        return max(.9, size * 4)
    if kind == "fall":
        body(solid(what, own, (0, 0, max(.5, size * 1.2)), (24, 14, 20)), 2, bounce=.35)
        return max(1.2, size * 3.4)
    if kind == "topple":
        for i in range(7):  # a pile that leans too far
            body(solid(what, own, (.03 * i + .006 * i * i, 0, i * size * 1.001), (0, 0, rnd.uniform(-9, 9))), .8, rub=.7, bounce=.05)
        return max(1.6, size * 11)
    if kind == "rain_of":
        for i in range(70):
            o = solid(what, own, (rnd.uniform(-.9, .9), rnd.uniform(-.5, .8), 1.1 + i * .045), (rnd.uniform(0, 360), rnd.uniform(0, 360), rnd.uniform(0, 360)), min(1, .22 / size))
            body(o, .05, bounce=.1)
            o.rigid_body.linear_damping = .35
        return 2.4
    # "cover": a sheet drops over the thing
    o = solid(what, own, (0, 0, 0))
    bpy.context.view_layer.objects.active = o
    o.modifiers.new("c", "COLLISION")
    o.collision.thickness_outer = .012
    o.collision.cloth_friction = 20
    ground.modifiers.new("c", "COLLISION")
    side = size * 2.3 + .6
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=64, y_subdivisions=64, size=side, location=(0, 0, size + .45), rotation=(0, 0, .5))
    s = bpy.context.active_object
    s.data.materials.append(mat(r.get("color", "red"), "cloth"))
    s.data.polygons.foreach_set("use_smooth", [True] * len(s.data.polygons))
    m = s.modifiers.new("cloth", "CLOTH")
    m.settings.quality, m.settings.mass, m.settings.bending_stiffness = 6, .25, .3
    m.collision_settings.distance_min, m.collision_settings.use_self_collision = .012, False
    m.point_cache.frame_end = bpy.context.scene.frame_end
    t = s.modifiers.new("t", "SOLIDIFY")
    t.thickness = .008
    t = s.modifiers.new("s", "SUBSURF")
    t.levels = t.render_levels = 1
    return side * 1.5
