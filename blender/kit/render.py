"""Draws what the engine asks for, in one Blender process: people, things, places and physics shots, each from a recipe.

    python blender/kit/render.py jobs.json          (Python with the `bpy` package)
    blender -b --factory-startup --python blender/kit/render.py -- jobs.json

jobs.json: {"jobs": [{"kind": "figure" | "pair" | "thing" | "place" | "moment", "out": "...png or .mp4 folder", ...}]}
A picture that exists is skipped, so a stopped run carries on. Writes <jobs>.times.json: seconds per job.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bpy  # noqa: E402

from kit import figure, geo, moment, place  # noqa: E402

FIG = (864, 1440)  # a person's picture: 2 metres high
TURN = 14  # degrees a person is turned, towards the right of the picture


def settings(w, h, samples, clear=True, bounces=4):
    sc = bpy.context.scene
    r = sc.render
    r.engine = "CYCLES"
    c = sc.cycles
    c.device, c.samples, c.use_adaptive_sampling, c.adaptive_threshold = "CPU", samples, True, .06
    c.use_denoising, c.denoiser = True, "OPENIMAGEDENOISE"
    if clear or w < 1200:  # people, things and short shots: many pictures, so a quicker clean-up (a third less time)
        c.denoising_quality = c.denoising_prefilter = "FAST"
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces = bounces, min(bounces, 3), 2, 2
    c.caustics_reflective = c.caustics_refractive = False
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
    r.film_transparent = clear
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA" if clear else "RGB"
    r.use_persistent_data = True
    sc.view_settings.view_transform = "AgX" if not geo.TOON else "Standard"
    sc.view_settings.look = "AgX - Medium High Contrast" if not geo.TOON else "None"
    if geo.TOON:
        ink(h)
    return sc


def ink(h):
    """Black outlines, as in a drawn cartoon."""
    sc = bpy.context.scene
    sc.render.use_freestyle = True
    sc.render.line_thickness_mode = "ABSOLUTE"
    sc.render.line_thickness = h / 900
    fs = sc.view_layers[0].freestyle_settings
    ls = fs.linesets[0] if len(fs.linesets) else fs.linesets.new("ink")
    if ls.linestyle is None:
        ls.linestyle = bpy.data.linestyles.new("ink")
    ls.select_silhouette = ls.select_border = ls.select_crease = ls.select_external_contour = True
    fs.crease_angle = math.radians(120)
    ls.linestyle.color = (.02, .012, .016)


def camera(at, aim, width=None, lens=50, shift=(0, 0)):
    d = bpy.data.cameras.new("c")
    if width:
        d.type, d.ortho_scale = "ORTHO", width
    else:
        d.lens = lens
    d.shift_x, d.shift_y = shift
    o = bpy.data.objects.new("c", d)
    o.location = at
    o.rotation_euler = (geo.Vector(aim) - geo.Vector(at)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(o)
    bpy.context.scene.camera = o
    return o


def soft_light(size=1.0, name=""):
    """One warm sun with soft edges, and little else, round something `size` times as big as a person; drawn cartoons keep an even
    light. name: one of ingredients.LIGHTS, to stand in the same light as the place."""
    L = geo.ingredients.light(name)
    lights = [((-2.7, -2.3, 2.3), (0, 0, 1), 165, L["key"], L["soft"]), ((2.4, -1.8, 1.5), (0, 0, 1), 14, L["fill"], 2), ((1.5, 2.2, 2.4), (0, 0, 1.2), 120, L["rim"], 1)]
    around = .42 * L["ambient"]
    if geo.TOON and not name:
        around = .55
        lights = [((-1.9, -2.6, 2.9), (0, 0, 1), 125, ((1, .94, .86), 1), 1.6), ((2.4, -1.8, 1.5), (0, 0, 1), 30, ((.8, .88, 1), 1), 2), ((1.4, 2.2, 2.6), (0, 0, 1.2), 90, ((1, .96, .9), 1), 1)]
    geo.world(L["sky"][0] if name else (206, 214, 232), around)
    for at, aim, power, (colour, strong), wide in lights:
        geo.lamp("AREA", tuple(v * size for v in at), tuple(v * size for v in aim), power * strong * size ** 2, colour, wide * size)


def shoot(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.stem}.part{os.getpid()}.png")
    bpy.context.scene.render.filepath = str(part)
    bpy.ops.render.render(write_still=True)
    part.replace(path)


def hang(root_name="all", but=()):
    """Everything made so far under one empty, to turn and size it as one. but: what stays out of it."""
    root = bpy.data.objects.new(root_name, None)
    for o in list(bpy.context.scene.collection.objects):
        if o.parent is None and o not in but and o.type not in ("LIGHT", "CAMERA"):
            o.parent = root
    bpy.context.scene.collection.objects.link(root)
    return root


def face_box(size):
    """Where the face is in a person's picture: left, top, right, bottom, 0 to 1. builders/studio.py pastes it back there."""
    c, half = (size * 1.475 + .05) / 2, .17 * size / 2
    wide = half * FIG[1] / FIG[0]
    return .5 - wide * .8, 1 - c - half * 1.02, .5 + wide * 1.2, 1 - c + half * 1.12


def draw_figure(j):
    w, h = j.get("size", FIG)
    geo.reset()
    size = figure.build(j["recipe"], j.get("face", "neutral"), j.get("left", "down"), j.get("right", "down"), j.get("talk", 0), j.get("blink", False), j.get("walk"))
    root = hang()
    root.rotation_euler[2] = math.radians(j.get("turn", TURN))
    root.scale = (size,) * 3
    settings(w, h, j.get("samples", 24))
    sc = bpy.context.scene
    tall = 2.0
    camera((0, -8, tall / 2 - .05 + .25), (0, 0, tall / 2 - .05), width=tall)
    soft_light(1, j.get("light", ""))
    if j.get("part") == "face":  # only the picture's square around the face changes with the mouth and the eyes
        x0, y0, x1, y1 = face_box(size)
        r = sc.render
        r.use_border = r.use_crop_to_border = True
        r.border_min_x, r.border_max_x, r.border_min_y, r.border_max_y = x0, x1, 1 - y1, 1 - y0
    shoot(Path(j["out"]))


def draw_pair(j):
    """Two people in each other's arms, in one picture as large as one person's: the first on the left, both eyes closed."""
    geo.reset()
    thick = [{"slim": .88, "average": 1.0, "stocky": 1.2}.get(r.get("build") or "average", 1) for r in j["people"]]
    apart = .1 * sum(thick) + .07
    roots = []
    for side, r, face, arm in zip((-1, 1), j["people"], j["faces"], ("hug", "hug_low")):
        size = figure.build(r, face, arm, arm, 0, True)
        root = hang(f"who{side}", roots)
        root.rotation_euler[2] = math.radians(-side * 66)
        root.scale = (size,) * 3
        root.location = (side * apart / 2, side * .1, 0)  # a little beside each other, so that the heads pass
        roots.append(root)
    settings(*j.get("size", FIG), j.get("samples", 24))
    camera((0, -8, 1.2), (0, 0, .95), width=2.0)
    soft_light(1, j.get("light", ""))
    shoot(Path(j["out"]))


def stand_camera():
    """The view every place is drawn from (see place.py)."""
    camera((0, -place.SEE, 1.35), (0, 0, 1.35), lens=36 * place.SEE / 4.03, shift=(0, -.077))


def draw_place(j):
    w, h = j.get("size", (1920, 1080))
    geo.reset()
    place.build(j["recipe"], j.get("things"), j.get("rich", True), j.get("light", ""))
    sc = settings(w, h, j.get("samples", 48), clear=False, bounces=3 if geo.TOON else 6)
    sc.cycles.volume_bounces = 0
    sc.cycles.volume_step_rate = 2
    stand_camera()
    shoot(Path(j["out"]))


def draw_thing(j):
    """One thing on a clear background, cut to its own size; <out>.json says how wide and high it is in metres."""
    geo.reset()
    parts = geo.recipes.thing(j["what"], j.get("things"))
    geo.thing(j["what"], j.get("things"), face=j.get("turn", 18))
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ geo.Vector(c) for o in bpy.context.scene.collection.objects if o.type == "MESH" for c in o.bound_box]
    x0, x1, top = min(p.x for p in pts), max(p.x for p in pts), max(p.z for p in pts)
    wide, tall = (x1 - x0) * 1.08, top * 1.06 + .02
    px = min(j.get("pixels", 720), 1400)
    w, h = (px, max(16, round(px * tall / wide))) if wide >= tall else (max(16, round(px * wide / tall)), px)
    settings(w, h, j.get("samples", 24))
    mid = ((x0 + x1) / 2, 0, tall / 2 - .01)
    camera((mid[0], -12, mid[2] + 1.6), mid, width=max(wide, tall))
    soft_light(max(wide, tall) / 1.8)
    out = Path(j["out"])
    shoot(out)
    out.with_suffix(".json").write_text(json.dumps({"wide": round(wide, 3), "tall": round(tall, 3), "parts": len(parts)}), encoding="utf-8")


def draw_moment(j):
    """A physics shot as numbered pictures in the folder <out>, every `step`th frame. Two jobs share one shot: `half` 0 draws the
    first, third, fifth... and 1 the rest; <out>/DONE0 and DONE1 say that each is through."""
    geo.reset()
    wide = moment.build(j["recipe"], j.get("things"))
    w, h = j.get("size", (1280, 720))
    sc = settings(w, h, j.get("samples", 24), clear=False)
    sc.render.use_motion_blur, sc.render.motion_blur_shutter = True, .6
    camera((0, -wide * 1.5, wide * .62), (0, 0, wide * .2), lens=50)
    soft_light(max(.8, wide / 1.3))
    out = Path(j["out"])
    for f in range(sc.frame_start, sc.frame_end + 1):  # one by one: each step of the simulation needs the one before
        sc.frame_set(f)
        n, left = divmod(f - 1, j.get("step", 2))
        if left == 0 and n % 2 == j["half"] and not (out / f"{f:04d}.png").exists():
            shoot(out / f"{f:04d}.png")
    (out / f"DONE{j['half']}").write_text("", encoding="utf-8")


KINDS = {"moment": draw_moment, "figure": draw_figure, "pair": draw_pair, "place": draw_place, "thing": draw_thing}


def main(argv):
    file = Path(argv[-1])
    jobs = json.loads(file.read_text(encoding="utf-8"))["jobs"]
    times = []
    for n, j in enumerate(jobs, 1):
        out = Path(j["out"])
        if (out / f"DONE{j['half']}" if j["kind"] == "moment" else out).exists():
            continue
        geo.TOON, geo.SURFACE = bool(j.get("toon")), j.get("surface", "")
        t = time.time()
        KINDS[j["kind"]](j)
        times.append([j["kind"], j["out"], round(time.time() - t, 2)])
        print(f"drawn {n} of {len(jobs)} in {times[-1][2]} s", flush=True)
    file.with_suffix(".times.json").write_text(json.dumps(times), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv)
