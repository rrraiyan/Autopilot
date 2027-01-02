"""The engine's side of the kit: sends recipes to Blender (blender/kit/render.py) and keeps every picture it draws.

Free and without an allowance: Blender runs on the same machine as the rest of the episode. Each picture is drawn once and kept
with the show, so the second episode with the same people costs almost nothing.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from autopilot.builders import ingredients, recipes

KIT = Path(__file__).resolve().parents[3] / "blender" / "kit" / "render.py"
BPY = "5.3.1"  # the Blender that the drawings were made and checked with, as a Python package
TOP, FOOT = 1.95, .05  # metres shown above and below the floor in a person's picture
METRE = 1920 / 2.27  # room pixels for a metre where people stand (see blender/kit/place.py)
LOOKS = {"toon": {"toon": True, "samples": 10}, "model": {"toon": False, "samples": 14}}  # what cast.json calls "drawn"
PROFILE = 62  # degrees people turn to walk, or towards someone they hand a thing to
WALK = 6  # pictures of a walk, two steps long
FACE = (.17, .8, 1.2, 1.02, 1.12)  # as in render.face_box


class StudioError(Exception):
    pass


def command() -> list[str]:
    """How to start Blender here: KIT_PYTHON (a Python with bpy), a Blender on the PATH, else uv fetches the package (430 MB, once)."""
    if os.environ.get("KIT_PYTHON"):
        return [os.environ["KIT_PYTHON"], str(KIT)]
    blender = os.environ.get("BLENDER") or shutil.which("blender")
    if blender:
        return [blender, "-b", "--factory-startup", "--python", str(KIT), "--"]
    uv = shutil.which("uv")
    if not uv:
        raise StudioError("the 3D levels need Blender or uv on this machine")
    return [uv, "run", "--no-project", "--python", "3.13", "--with", f"bpy=={BPY}", "python", str(KIT)]


def draw(jobs: list[dict], log=print, run=subprocess.run) -> None:
    """Draws every job whose picture does not exist yet. A crash loses one picture, not the batch."""
    missing = lambda: [j for j in jobs if not finished(j)]  # noqa: E731
    todo = missing()
    if not todo:
        return
    log(f"build: {len(todo)} picture(s) to draw")
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(2) as pool:
        for attempt in (1, 2):
            def batch(n):  # two Blenders side by side: a small picture never keeps every core busy
                mine = [{**j, "out": str(Path(j["out"]).resolve())} for j in todo[n::2]]
                if not mine:
                    return None
                file = Path(tmp, f"jobs{n}.json")
                file.write_text(json.dumps({"jobs": mine}), encoding="utf-8")
                return run([*command(), str(file)], capture_output=True, text=True, encoding="utf-8", errors="replace")
            done = [r for r in (pool.map(batch, (0, 1)) if len(todo) > 3 else [batch(0), batch(1)]) if r]
            todo = missing()
            if not todo:
                return
    last = [ln for ln in "\n".join((r.stderr or r.stdout or "") for r in done).splitlines() if "Error" in ln][-1:]
    raise StudioError(f"{len(todo)} picture(s) could not be drawn" + (f" ({last[0][:160]})" if last else ""))


def stamp(*things) -> str:
    return hashlib.sha1(json.dumps(things, sort_keys=True).encode("utf-8")).hexdigest()[:8]


@lru_cache(maxsize=1)
def version() -> str:
    """Changes when the code that draws people does, so old and new pictures are never mixed in one person."""
    kit = KIT.parent
    return hashlib.sha1(b"".join(f.read_bytes().replace(b"\r\n", b"\n") for f in (kit / "figure.py", kit / "geo.py", Path(ingredients.__file__)))).hexdigest()[:6]


class ModelFigure:
    """A person built in 3D, with the same call as the code-drawn rigs: figure(face, talk, left, right, blink) -> picture.
    One picture per face and pose; the mouth and the blink redraw only the square around the face."""

    def __init__(self, show_dir: Path, key: str, recipe: dict, drawn: str = "model", log=print, turn: int = 0, made: dict | None = None):
        """turn: degrees away from the viewer, for people who only pass by; 0 is the usual stand. made: the light and the surface
        of the show's look recipe (ingredients.built)."""
        self.recipe, self.drawn, self.log, self.turn = recipes.figure(recipe), drawn, log, turn
        self.made = made or {}
        self.folder = Path(show_dir) / "characters" / key / f"{drawn}-{stamp(self.recipe, version(), *([turn] if turn else []), *([self.made] if self.made else []))}"
        self._seen: dict[tuple, Image.Image] = {}

    def _job(self, face, left, right, talk=0, blink=False, step=None) -> dict:
        part = bool(talk or blink)
        if part:  # the head does not move with the arms, so one mouth serves every pose
            left, right, step = "down", "down", None
        name = f"{face}-{talk}{'b' if blink else ''}" if part else f"{face}-{left}-{right}{'' if step is None else f'-walk{step}'}".replace(":", "_")
        return {"kind": "figure", "recipe": self.recipe, "face": face, "left": left, "right": right, "talk": round(talk / 3, 2), "blink": blink,
                "part": "face" if part else "all", "out": str(self.folder / f"{name}.png"), **LOOKS[self.drawn], **self.made, **({"turn": self.turn} if self.turn else {}),
                **({} if step is None else {"walk": round(step / WALK, 3)})}

    def jobs(self, states) -> list[dict]:
        """states: (face, left, right, talk 0 to 3, blink), and for a walk which picture of it."""
        out = {}
        for face, left, right, talk, blink, *step in states:
            talk = 0 if blink else talk  # a blink is four frames: no second set of mouths for it
            for j in (self._job(face, left, right, step=step[0] if step else None), *([self._job(face, left, right, talk, blink)] if talk or blink else [])):
                out[j["out"]] = j
        return list(out.values())

    def __call__(self, expr="neutral", talk=0.0, left="down", right="down", blink=False, step=None) -> Image.Image:
        t = 0 if blink else round(talk * 3)
        state = (expr, left, right, t, blink, step)
        if state not in self._seen:
            jobs = self.jobs([state])
            draw(jobs, self.log)  # only for a pose nobody asked for ahead of time
            im = Image.open(jobs[0]["out"]).convert("RGBA")
            if len(jobs) > 1:
                patch = Image.open(jobs[1]["out"]).convert("RGBA")
                x, y = self.corner(im, patch)
                im.paste(patch, (x, y), soft_edge(patch.size))
            self._seen[state] = on_feet(im)
        return self._seen[state]

    def corner(self, im: Image.Image, patch: Image.Image) -> tuple[int, int]:
        x, y, _, _ = face_box(size_of(self.recipe), im.width / im.height)
        # Blender rounds the square's edges to whole pixels; its bottom left corner is the one it keeps
        bottom = face_box(size_of(self.recipe), im.width / im.height)[3]
        return int(x * im.width + 1e-6), im.height - int((1 - bottom) * im.height + 1e-6) - patch.height


def on_feet(im: Image.Image) -> Image.Image:
    """The picture down to the floor, without the strip below it."""
    return im.crop((0, 0, im.width, round(im.height * (1 - FOOT / (TOP + FOOT)))))


def pair_job(show_dir: Path, recipes_: list[dict], faces: list[str], drawn: str, made: dict | None = None) -> dict:
    """Two people hugging, the first on the left."""
    people = [recipes.figure(r) for r in recipes_]
    return {"kind": "pair", "people": people, "faces": faces, "out": str(Path(show_dir) / "characters" / "_pairs" / f"hug-{stamp(people, faces, drawn, version(), *([made] if made else []))}.png"), **LOOKS[drawn], **(made or {})}


@lru_cache(maxsize=32)
def soft_edge(size: tuple[int, int], px: int = 12) -> Image.Image:
    """Fades a face into the picture around it: two drawings of the same hair are never equal to the last dot."""
    mask = Image.new("L", size, 0)
    mask.paste(255, (px, px, size[0] - px, size[1] - px))
    return mask.filter(ImageFilter.BoxBlur(px - 1))


def size_of(recipe: dict) -> float:
    r = recipes.figure(recipe)
    return {"child": .74, "teen": .93, "old": .97}.get(r["age"], 1.0) * {"short": .94, "average": 1, "tall": 1.06}[r["height"]]


def face_box(size: float, shape: float) -> tuple[float, float, float, float]:
    half0, left, right, up, down = FACE
    c, half = (size * 1.475 + FOOT) / (TOP + FOOT), half0 * size / (TOP + FOOT)
    wide = half / shape
    return .5 - wide * left, 1 - c - half * up, .5 + wide * right, 1 - c + half * down


def cast_entry(recipe: dict, drawn: str) -> dict:
    """The size fields of a person in cast.json. height: the picture's height in room pixels; stands: how tall they look."""
    if drawn == "flat":
        k = {"child": .76, "teen": .93, "old": .97}.get(recipes.figure(recipe)["age"], 1.0) * {"short": .95, "average": 1, "tall": 1.05}[recipes.figure(recipe)["height"]]
        return {"recipe": recipe, "drawn": drawn, "height": round(1420 * k)}
    return {"recipe": recipe, "drawn": drawn, "height": round(TOP * METRE), "stands": round(1.68 * METRE * size_of(recipe))}


def place_job(recipe: dict, out: Path, drawn: str, things: dict | None = None, size=(1920, 1080)) -> dict:
    return {"kind": "place", "recipe": recipe, "things": things or {}, "out": str(out), "size": list(size), "toon": drawn != "model", "samples": 24 if drawn == "model" else 14,
            "rich": drawn == "model"}


def moment_jobs(recipe: dict, out: Path, things: dict | None = None, size=(960, 540)) -> list[dict]:
    """A physics shot as two jobs: both Blenders work out the same movement, and each draws every other picture of it."""
    return [{"kind": "moment", "recipe": recipe, "things": things or {}, "out": str(out), "size": list(size), "samples": 8, "step": 2, "half": h} for h in (0, 1)]


def finished(j: dict) -> bool:
    return (Path(j["out"]) / f"DONE{j['half']}" if j["kind"] == "moment" else Path(j["out"])).exists()


def mirrored(im: Image.Image) -> Image.Image:
    return ImageOps.mirror(im)


if __name__ == "__main__":
    print(" ".join(command()), file=sys.stderr)
