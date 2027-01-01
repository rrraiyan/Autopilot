"""A place in 3D from a recipe: a room or somewhere outside, with its things, its hour and its air. Runs inside Blender only.

People stand along y = 0; the camera is 5 m in front of them. Things stand behind them (y 0.8 to 3 in a room, further outside).
At y = 0 the picture is 4.03 m wide and 2.27 m high with the floor at 96%: the scale builders and animator share.
"""
from __future__ import annotations

import math
import random

import bpy

from kit import geo
from kit.geo import lamp, mat, obj, part

SEE = 5.0
LIGHT = {  # sky colour and strength, sun colour and strength and height, indoor lamp strength
    "day": ((172, 208, 244), 1.0, (1, .95, .86), 3.6, 42, 1.0),
    "dawn": ((250, 196, 170), .7, (1, .74, .55), 2.6, 16, .7),
    "dusk": ((238, 132, 96), .5, (1, .5, .26), 2.8, 11, .75),
    "night": ((34, 48, 104), .6, (.5, .62, 1), .8, 50, .5),
    "power_cut": ((14, 20, 48), .16, (.5, .62, 1), .3, 50, 0),
}
FLOORS = {"wood": ("tan", "wood"), "tiles": ("beige", "shiny"), "concrete": ("grey", "plain"), "carpet": ("maroon", "cloth"), "grass": ("green", "leaf"),
          "dirt": ("brown", "leaf"), "road": ("charcoal", "plain"), "sand": ("beige", "leaf"), "stone": ("grey", "leaf"), "water": ("blue", "glass")}


def box(at, size, colour, finish="plain", turn=(0, 0, 0)):
    return part({"shape": "box", "at": at, "size": size, "colour": colour, "finish": finish, "turn": turn})


def build(r: dict, own=None, rich=True):
    """rich: light you can see in the air (volumetric) when the recipe's air or hour calls for it."""
    r = {"kind": "room", "floor": "wood", "wall_color": "cream", "window": "none", "horizon": "city", "time": "day", "air": "clear", "items": [], **{k: v for k, v in r.items() if v not in (None, "")}}
    sky, sky_on, sun, sun_on, high, inside = LIGHT[r["time"]]
    floor(r)
    (room if r["kind"] == "room" else outside)(r, sky, sky_on, inside)
    window_x = -1.35 if r["window"] == "small" else 0
    aim = (window_x + .9, .6, .3) if r["kind"] == "room" else (.6, 1, 0)
    away = 9
    at = (aim[0] - (1.6 if r["kind"] == "room" else -5), aim[1] + away * math.cos(math.radians(high)) * (1 if r["kind"] == "room" else -.5), aim[2] + away * math.sin(math.radians(high)) + (1 if r["kind"] != "room" else 0))
    lamp("SUN", at, aim, sun_on * (1.6 if r["kind"] == "room" else 1), sun, 1.2)
    dark = r["time"] in ("night", "power_cut", "dusk")
    for i in r["items"]:
        h = float(i.get("z", 0))
        root, parts = geo.thing(i["what"], own, (float(i.get("x", 0)), float(i.get("y", 2)), h), float(i.get("face", 0)), float(i.get("size", 1)))
        if r["time"] == "power_cut":
            continue
        bpy.context.view_layer.update()
        for o in parts:
            if dark and o.data.materials and o.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value > 0:
                c = o.matrix_world.translation
                col = o.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Emission Color"].default_value
                lamp("POINT", (c.x, c.y - .35, c.z), (c.x, 0, 0), 26 if r["kind"] == "room" else 160, tuple(.35 + .65 * v for v in col[:3]), .25)
    if rich and r["air"] in ("fog", "dust", "smoke"):
        air(r)


def floor(r):
    colour, finish = FLOORS[r["floor"]]
    colour = r.get("floor_color") or colour
    room_ = r["kind"] == "room"
    w, d = (6.6, 9) if room_ else (90, 70)
    o = obj("floor", [(-w / 2, -5.6, 0), (w / 2, -5.6, 0), (w / 2, d - 5.6, 0), (-w / 2, d - 5.6, 0)], [(0, 1, 2, 3)], mat(colour, finish), smooth=False)
    if r["floor"] in ("wood", "tiles", "stone", "road"):  # boards, tiles, slabs: a brick pattern in the colour
        m = o.data.materials[0].copy()
        o.data.materials[0] = m
        nt, b = m.node_tree, m.node_tree.nodes["Principled BSDF"]
        t = nt.nodes.new("ShaderNodeTexBrick")
        c = geo.linear(colour)
        t.inputs["Color1"].default_value, t.inputs["Color2"].default_value = (*(v * .8 for v in c), 1), (*(min(1, v * 1.12) for v in c), 1)
        t.inputs["Mortar"].default_value = (*(v * .38 for v in c), 1)
        t.inputs["Scale"].default_value = 1
        bw, rh, mo = {"wood": (1.5, .16, .004), "tiles": (.6, .6, .006), "stone": (.8, .5, .014), "road": (200, 200, 0)}[r["floor"]]
        t.inputs["Brick Width"].default_value, t.inputs["Row Height"].default_value, t.inputs["Mortar Size"].default_value = bw, rh, mo
        t.offset = .5 if r["floor"] != "tiles" else 0
        co = nt.nodes.new("ShaderNodeTexCoord")
        nt.links.new(co.outputs["Object"], t.inputs["Vector"])
        nt.links.new(t.outputs["Color"], b.inputs["Base Color"])
        b.inputs["Roughness"].default_value = .32 if r["floor"] in ("wood", "tiles") else .8
    if r["floor"] == "road":
        for x in range(-9, 10, 3):
            box((x, 1.1, .004), (1.4, .1, .006), "white")
    if r["floor"] == "grass" and not geo.TOON:
        rnd = random.Random(2)
        v, f = [], []
        for _ in range(9000):  # blades, close enough to be seen
            y = rnd.uniform(-1.2, 7)
            x, h, a = rnd.uniform(-1, 1) * (3 + y * .6), rnd.uniform(.03, .1), rnd.uniform(0, 3.1)
            n, dx, dy = len(v), math.cos(a) * .006, math.sin(a) * .006
            v += [(x - dx, y - dy, 0), (x + dx, y + dy, 0), (x + rnd.uniform(-.03, .03), y, h)]
            f.append((n, n + 1, n + 2))
        obj("grass", v, f, mat("green"), smooth=False)


def room(r, sky, sky_on, inside):
    wall, back, side, top = r["wall_color"], 3.3, 3.05, 2.9
    hole = {"none": None, "small": (-2.0, -.7, 1.0, 2.2), "wide": (-1.5, 1.5, .85, 2.35)}[r["window"]]
    y = back + .1
    if hole:
        x0, x1, z0, z1 = hole
        for at, size in ((((-side + x0) / 2, y, top / 2), (x0 + side, .2, top)), (((x1 + side) / 2, y, top / 2), (side - x1, .2, top)),
                         (((x0 + x1) / 2, y, z0 / 2), (x1 - x0, .2, z0)), (((x0 + x1) / 2, y, (z1 + top) / 2), (x1 - x0, .2, top - z1))):
            obj("wall", *cube(at, size), mat(wall), smooth=False)
        cx, cz, w, h = (x0 + x1) / 2, (z0 + z1) / 2, x1 - x0, z1 - z0
        for at, size in (((cx, back, z0), (w + .16, .16, .07)), ((cx, back, z1), (w + .16, .1, .07)), ((x0, back, cz), (.07, .1, h)), ((x1, back, cz), (.07, .1, h)),
                         ((cx, back + .04, cz), (.04, .05, h)), ((cx, back + .04, cz + h * .18), (w, .05, .035))):
            box(at, size, "white", "shiny")
        for s, x in ((1, x0 - .12), (-1, x1 + .12)):  # curtains
            geo.loft("curtain", [(z0 - .5, .2, .045, back - .12, x), (cz, .17, .045, back - .12, x), (z1 + .18, .17, .045, back - .12, x)], mat(r.get("curtain", "coral") if r.get("curtain") in geo.recipes.COLOURS else "coral", "cloth"), 60, fold=.16, folds=8, power=3)
        geo.tube("rod", [(x0 - .4, back - .12, z1 + .2), (x1 + .4, back - .12, z1 + .2)], [.018, .018], mat("gold", "metal"), 10, 2)
        skyline(r, 16, sky, sky_on)
    else:
        obj("wall", *cube((0, y, top / 2), (2 * side, .2, top)), mat(wall), smooth=False)
    for s in (1, -1):
        obj("wall", *cube((s * (side + .1), -1, top / 2), (.2, 9, top)), mat(wall), smooth=False)
        box((s * (side - .012), -.9, .06), (.025, 8.4, .12), "white")
    obj("ceiling", *cube((0, -1, top + .05), (2 * side + .4, 9, .1)), mat("white"), smooth=False)
    box((0, back - .012, .06), (2 * side, .025, .12), "white")
    geo.world(sky, sky_on * (2.0 if hole else .5))
    if inside:
        warm = (1, .84, .64) if r["time"] != "day" else (1, .95, .88)
        lamp("AREA", (0, .9, top - .08), (0, .9, 0), 95 * inside, warm, 2.4)
        lamp("AREA", (-1.6, -4.2, 2.5), (.2, 1.5, .9), 85 * inside, warm, 2.2)
    else:
        lamp("POINT", (.9, .3, .75), (0, 0, 0), 16, (1, .58, .24), .06)


def cube(at, size):
    x, y, z = (v / 2 for v in size)
    v = [(at[0] + a * x, at[1] + b * y, at[2] + c * z) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]
    return v, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def skyline(r, y, sky, sky_on):
    """What stands on the horizon."""
    rnd, h = random.Random(5), r["horizon"]
    lit = r["time"] in ("night", "dusk")
    if h == "city":
        for i in range(17):
            x, w, t = -17 + i * 2.1 + rnd.uniform(-.2, .2), rnd.uniform(1.3, 1.85), rnd.uniform(2.5, 8)
            box((x, y, t / 2), (w, 1.4, t), rnd.choice(("beige", "coral", "grey", "tan", "cream")))
            for row in range(int((t - .5) / .75)):
                for col in (-.28, 0, .28):
                    on = lit and rnd.random() < .5
                    box((x + col * w, y - .75, .7 + row * .75), (.2, .08, .32), "yellow" if on else "navy", "glow" if on else "shiny")
    elif h in ("trees", "hills", "fields"):
        for i in range(26 if h == "trees" else 9):
            x = rnd.uniform(-20, 20)
            big = rnd.uniform(1.4, 2.8) if h == "trees" else rnd.uniform(9, 16)
            geo.ball("far", (x, y + rnd.uniform(0, 5) + (0 if h == "trees" else 10), big * .35 if h == "trees" else -1), (big, big, big * (1.6 if h == "trees" else .55)), mat(rnd.choice(("green", "dark_green", "olive")), "leaf"))
        if h == "fields":
            for i in range(9):
                box((0, 4 + i * 1.3, .03), (60, .5, .06), ("mustard", "green")[i % 2], "leaf")
    elif h == "sea":
        box((0, y + 20, .02), (120, 30, .05), "teal", "glass")


def outside(r, sky, sky_on, inside):
    skyline(r, 11, sky, sky_on)
    w = geo.world(sky, sky_on * .9)
    nt = w.node_tree  # a sky that fades towards the horizon
    co, sep, ramp = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeSeparateXYZ"), nt.nodes.new("ShaderNodeValToRGB")
    low = {"day": (.86, .93, 1), "dawn": (1, .72, .5), "dusk": (1, .36, .1), "night": (.05, .075, .2), "power_cut": (.02, .03, .09)}[r["time"]]
    top = {"day": (.12, .34, .8), "dawn": (.35, .4, .7), "dusk": (.12, .1, .32), "night": (.008, .012, .05), "power_cut": (.003, .005, .02)}[r["time"]]
    e = ramp.color_ramp.elements
    e[0].color, e[0].position, e[1].color, e[1].position = (*low, 1), .0, (*top, 1), .45
    nt.links.new(co.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], ramp.inputs[0])
    nt.links.new(ramp.outputs[0], nt.nodes["Background"].inputs[0])
    if r["time"] == "night":
        geo.ball("moon", (-5, 30, 8.5), (1.5,) * 3, mat("cream", "glow"))
        lamp("AREA", (-3, -4, 5), (0, 1, .6), 420, (.5, .64, 1), 3)
        lamp("AREA", (4, 9, 7), (0, 2, 0), 1500, (.45, .6, 1), 5)
    elif r["time"] == "day" and r["air"] == "clear" and not geo.TOON:
        for x, z, s in ((-6, 9, 3.4), (4, 11, 4.4), (10, 8.4, 3)):
            for k in range(4):
                geo.ball("cloud", (x + (k - 1.5) * s * .3, 30, z + (k % 2) * .5), (s * .6, s * .5, s * .36), mat("white"))


def air(r):
    """Fog, dust or smoke that light falls through."""
    room_ = r["kind"] == "room"
    at, size = ((0, -.9, 1.45), (6.05, 8.3, 2.88)) if room_ else ((0, 14, 4), (60, 38, 8))
    o = obj("air", *cube(at, size), None, smooth=False)
    m = bpy.data.materials.new("air")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.remove(nt.nodes["Principled BSDF"])
    v = nt.nodes.new("ShaderNodeVolumePrincipled")
    v.inputs["Density"].default_value = {"fog": .1, "dust": .055, "smoke": .16}[r["air"]] * (1 if room_ else .55)
    v.inputs["Anisotropy"].default_value = .45
    v.inputs["Color"].default_value = (*{"fog": (.85, .9, 1), "dust": (1, .9, .74), "smoke": (.6, .6, .62)}[r["air"]], 1)
    nt.links.new(v.outputs[0], nt.nodes["Material Output"].inputs["Volume"])
    o.data.materials.append(m)
