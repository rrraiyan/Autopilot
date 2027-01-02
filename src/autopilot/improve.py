"""Fix scenes: after the free video is made, a person picks shots on the dashboard to make move, or describes a change to a
picture ("replace the tree with a red car"). This makes exactly those, judges every result, and renders the long video again
from the kit the free run saved (autopilot.rebuild), so only the chosen shots change. Anything that fails keeps its picture.

    python -m autopilot.improve --kit out/<video>/improve --asks asks.json --out out/improved

asks.json: {"shots": [{"i": 12, "move": true}, {"i": 30, "change": "replace the tree with a red car", "free": true}]}
A change with "free" is made by a free AI and never by a paid one; without it, by the paid picture AI.
Writes <out>/video.mp4 and <out>/result.json (what became of each ask, and what it cost).

The offer's prices come from price_offer(), run at the end of the free video when a paid AI's key is there: the price list, or
the service's own quote, per clip length, and a per-change estimate. The dashboard adds them up as boxes are ticked.
"""
import argparse
import base64
import hashlib
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import httpx
from PIL import Image, ImageFilter

from autopilot import aiimage, calllog, catalog, choices, media, rebuild, swap, trace, usage, videoshots

PARALLEL = 3
EDITORS = ("openai:gpt-image-2.6-sunburst", "fal:openai/gpt-image-2.6/flare/edit")  # the first with a key, unless one is picked
MOVERS = ("higgsfield:kling-video/v4.5-preview/image-to-video",)

EDITOR = """You edit pictures for a documentary-style explainer video. The attached picture is one shot. The person making the
video asked: "{ask}"

The narrator says over this shot: "{said}". The video is about: {topic}.

Write the instruction for an AI picture editor that makes exactly this change and nothing else:
- Name what to change and where it is in the picture, and what it becomes, concretely (colour, size, angle, material).
- Say what must stay exactly as it is: everything else, the composition, the light and its direction, the shadows, the colours,
  the lens, the grain and the medium (a photo stays a photo, a painting stays painted). The new thing must sit in the scene's
  light and perspective, with its own shadow.
- Refuse, with a short reason, a change that would alter a real, identifiable person's face, body or identity; put words, a
  sign or a logo into a real photo that makes it say something false; show violence, sexual content or hate; or add a real
  company's brand. A change that contradicts what the narrator says is allowed, but say so in "warning".

Answer with JSON only: {{"ok": true or false, "refuse": "<reason, when not ok>", "warning": "<or empty>",
"prompt": "<the editor's instruction, under 80 words>"}}"""

WHERE = """

The editor is given only the part of the picture that changes, so name things by what they are ("the blue car"), never by where
they are in the whole picture. Keep the instruction direct: what to change, what it becomes, and what stays the same.
Add to the JSON: "box_2d": [top, left, bottom, right] in whole numbers from 0 to 1000, the smallest box around everything that
changes, with its shadow and reflection; for something new, around the place it goes. The whole picture is [0, 0, 1000, 1000]."""

EDIT_JUDGE = """You check one AI picture edit for a documentary. The FIRST picture is the original; the SECOND is the edit. The
edit was asked to do: "{ask}"

Answer each check with true or false:
- "change_made": the change asked for is clearly there
- "rest_kept": everything else is the same: composition, people, buildings, objects, colours, light
- "natural": the new thing sits in the scene's light and perspective; nothing looks pasted, warped or melted
- "no_new_text": no new or garbled text, signs or logos appeared

Then score the edit 1 to 5 (4: a viewer would not notice it was edited). When a check fails or the score is under 4, write a
corrected editor instruction that fixes it.

Answer with JSON only: {{"change_made": true, "rest_kept": true, "natural": true, "no_new_text": true, "score": <1-5>,
"problems": "<or empty>", "better_prompt": "<or empty>"}}"""
EDIT_CHECKS = ("change_made", "rest_kept", "natural", "no_new_text")


def _with_key(env, wanted: str, defaults) -> tuple[str, str]:
    """The AI to use and its key: the one picked on the dashboard when its key is there, else the first default with a key."""
    for ai in ([wanted] if wanted else []) + [a for a in defaults if a != wanted]:
        key = env.get(catalog.key_name(ai.partition(":")[0]) or "")
        if key:
            return ai, key
    return "", ""


def video_ai(env) -> tuple[str, str]:
    return _with_key(env, choices.picked("explainer.video"), MOVERS)


def edit_ai(env) -> tuple[str, str]:
    return _with_key(env, choices.picked("explainer.edit"), EDITORS)


class Editor:
    """Changes a picture as a person described: the vision AI writes the editor's instruction (and refuses what it must), the
    picture AI edits, the vision AI judges the edit beside the original; one corrected retry, then the picture stays."""
    brief, tries = EDITOR, 2

    def __init__(self, ai: str, key: str, client, cache: Path, see=None, jobs=None):
        self.ai, self.key, self.client, self.cache, self.see = ai, key, client, cache, see
        self.provider, _, self.model = ai.partition(":")
        self.jobs = jobs or media.Jobs(cache / "jobs", client)

    def _instruction(self, frame: bytes, ask: str, said: str, topic: str) -> dict:
        if self.see is None:  # nothing can screen the change (real faces, false claims): it is not made
            return {"ok": False, "refuse": "no AI is connected to check picture changes", "warning": "", "prompt": ""}
        try:
            with trace.doing("Write a picture change"):
                got = videoshots._json(self.see.complete_images(self.brief.format(ask=ask[:400], said=said[:300] or "(nothing)", topic=topic[:200] or "the topic"), [frame]))
        except Exception as e:
            print(f"Change writer failed ({type(e).__name__}); the change is not made")
            return {"ok": False, "refuse": "the AI that checks changes could not be reached; nothing was paid", "warning": "", "prompt": ""}
        prompt = str(got.get("prompt") or "").strip()[:800]
        if got.get("ok") is not False and not prompt:
            return {"ok": False, "refuse": "the AI that checks changes gave no instruction; nothing was paid", "warning": "", "prompt": ""}
        return {"ok": got.get("ok") is not False, "refuse": str(got.get("refuse") or "")[:200], "warning": str(got.get("warning") or "")[:200], "prompt": prompt, "box": got.get("box_2d")}

    def _edit(self, frame: bytes, prompt: str, attempt: int, box=None) -> bytes:
        if self.provider == "openai":
            note = self.cache / "edits" / f"{hashlib.sha256(frame + prompt.encode() + bytes([attempt])).hexdigest()[:32]}.jpg"
            if note.exists() and note.stat().st_size:
                return note.read_bytes()
            data = media.openai_edit(frame, prompt, self.key, self.model, self.client)
            note.parent.mkdir(parents=True, exist_ok=True)
            note.write_bytes(data)
            return data
        identity = hashlib.sha256(frame + f"|{prompt}|{attempt}".encode()).hexdigest()

        def body():
            return {"image_urls": [media.upload(self.provider, self.key, frame, "image/jpeg", self.client)], "prompt": prompt[:2000], "quality": "medium"}

        return self.jobs.run(self.provider, self.key, self.model, body, "image", self.cache / "edits", role="Change a picture", identity=identity).read_bytes()

    def _judge(self, before: bytes, after: bytes, ask: str) -> dict:
        if self.see is None:
            return {"passed": None, "problems": "", "better_prompt": ""}
        try:
            with trace.doing("Check a picture change"):
                v = videoshots._json(self.see.complete_images(EDIT_JUDGE.format(ask=ask[:400]), [before, after]))
            score = int(v.get("score", 0))
        except Exception as e:
            return {"passed": None, "problems": f"the judge failed ({type(e).__name__})", "better_prompt": ""}
        failed = [c for c in EDIT_CHECKS if v.get(c) is False]
        return {"passed": score >= 4 and not failed, "problems": (str(v.get("problems") or "") or ", ".join(failed))[:300],
                "better_prompt": str(v.get("better_prompt") or "").strip()[:800]}

    def change(self, frame: bytes, ask: str, said: str = "", topic: str = "") -> dict:
        """{"picture": bytes | None, "status": "made" | "unchecked" | "refused" | "failed", "note": str}"""
        d = self._instruction(frame, ask, said, topic)
        if not d["ok"]:
            return {"picture": None, "status": "refused", "note": d["refuse"] or "this change can't be made in a documentary"}
        prompt, last = d["prompt"], ""
        for attempt in range(1, self.tries + 1):
            try:
                after = self._edit(frame, prompt, attempt, d.get("box"))
            except media.MediaError as e:
                return {"picture": None, "status": "failed", "note": str(e)[:300]}
            v = self._judge(frame, after, ask)
            if v["passed"] is None:
                return {"picture": after, "status": "unchecked", "note": v["problems"] or "not checked by an AI", "warning": d["warning"]}
            if v["passed"]:
                return {"picture": after, "status": "made", "note": "", "warning": d["warning"]}
            last = v["problems"]
            if not v["better_prompt"]:
                break
            prompt = v["better_prompt"]
        return {"picture": None, "status": "failed", "note": f"the judge turned it down: {last}"[:300]}


FREE_MODEL = "flux-2-klein-4b"
FREE_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/" + FREE_MODEL
MOST = 0.6         # a change that covers more of the picture than this is drawn as a whole new picture
AREA = 1024 * 1024  # how large a part is drawn: what the model is best at, whatever size the part has in the video
SMALL = 504        # the service's guide says input pictures must be smaller than 512 on each side, though it takes larger ones
SPENT = "the free pictures for today are used up; they start again at 00:00 UTC (06:00 in Dhaka)"


def part_of(box, width: int, height: int) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]] | None:
    """Two parts of the picture, in pixels: the one the model is given, with room around the box so it sees what the change sits
    in, and the smaller one that is used of its answer, as it also alters small things near the change, such as far-off signs.
    None for the whole picture, also when the box makes no sense."""
    try:
        top, left, bottom, right = (min(max(float(v) / 1000, 0.0), 1.0) for v in box)
    except (TypeError, ValueError):
        return None
    if right <= left or bottom <= top:
        return None
    # at least 384 pixels a side, never thinner than one to two, and a third of the box's own size around it
    w, h = max((right - left) * width * 1.66, 384.0), max((bottom - top) * height * 1.66, 384.0)
    w, h = min(max(w, h / 2), width), min(max(h, w / 2), height)
    if w * h > MOST * width * height:
        return None
    x = min(max((left + right) / 2 * width - w / 2, 0), width - w)
    y = min(max((top + bottom) / 2 * height - h / 2, 0), height - h)
    seen = round(x), round(y), round(x + w), round(y + h)
    room_x, room_y = (right - left) * width * 0.15 + 16, (bottom - top) * height * 0.15 + 16  # a box is never quite exact
    return seen, (max(round(left * width - room_x), seen[0]), max(round(top * height - room_y), seen[1]),
                  min(round(right * width + room_x), seen[2]), min(round(bottom * height + room_y), seen[3]))


def put_back(whole: Image.Image, part: Image.Image, at: tuple[int, int, int, int]) -> Image.Image:
    """The new part in its place. It fades into the old picture over its outer edge, except where that is the picture's edge."""
    x0, y0, x1, y1 = at
    w, h = x1 - x0, y1 - y0
    fade = max(8, min(w, h) // 12)
    mask = Image.new("L", (w + 4 * fade, h + 4 * fade), 0)
    mask.paste(255, (0 if x0 == 0 else 3 * fade, 0 if y0 == 0 else 3 * fade, w + (4 if x1 == whole.width else 1) * fade, h + (4 if y1 == whole.height else 1) * fade))
    mask = mask.filter(ImageFilter.GaussianBlur(fade / 2.5)).crop((2 * fade, 2 * fade, 2 * fade + w, 2 * fade + h))
    out = whole.copy()
    out.paste(part, (x0, y0), mask)
    return out


def _jpeg(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=95, subsampling=0)
    return buf.getvalue()


class FreeEditor(Editor):
    """The same work on a free AI: FLUX.2 klein on Cloudflare, within its daily free allowance. A small model alters a little
    everywhere when it is given a whole picture, so it gets only the part that changes, and the result is put back in its
    place: everything outside that part is the picture it was."""
    brief, tries, pause = EDITOR + WHERE, 3, 3.0

    def __init__(self, account: str, token: str, client, cache: Path, see=None):
        super().__init__(f"cloudflare:{FREE_MODEL}", token, client, cache, see=see)
        self.account = account

    def _edit(self, frame: bytes, prompt: str, attempt: int, box=None) -> bytes:
        whole = Image.open(io.BytesIO(frame)).convert("RGB")
        found = part_of(box, *whole.size)
        part = whole.crop(found[0]) if found else whole
        scale = (AREA / (part.width * part.height)) ** 0.5 if found else 1.0
        size = tuple(min(1920, max(256, round(side * scale / 16) * 16)) for side in part.size)  # the service's own limits
        new = Image.open(io.BytesIO(self._draw(part.resize(size, Image.LANCZOS), prompt, attempt))).convert("RGB")
        new = new.resize(part.size, Image.LANCZOS)
        if not found:
            return _jpeg(new)
        (x, y, *_), used = found
        return _jpeg(put_back(whole, new.crop((used[0] - x, used[1] - y, used[2] - x, used[3] - y)), used))

    def _draw(self, part: Image.Image, prompt: str, attempt: int) -> bytes:
        """One drawing. A busy moment, or a picture the service holds back by mistake, gets one more go from another start."""
        try:
            return self._drawn(part, prompt, attempt)
        except media.MediaError:
            if aiimage.USED_UP.is_set():
                raise
        time.sleep(self.pause)
        return self._drawn(part, prompt, attempt + 100)

    def _drawn(self, part: Image.Image, prompt: str, attempt: int) -> bytes:
        if aiimage.USED_UP.is_set():
            raise media.MediaError(SPENT)
        started, since = calllog.timed()
        seed = int(hashlib.sha256(f"{prompt}|{attempt}".encode()).hexdigest()[:7], 16)

        def ask(picture: Image.Image) -> httpx.Response:
            usage.count("pictures")
            return self.client.post(FREE_URL.format(account=self.account), headers={"Authorization": f"Bearer {self.key}"}, timeout=240,
                                    data={"prompt": prompt[:2000], "width": str(part.width), "height": str(part.height), "seed": str(seed)},
                                    files={"input_image_0": ("picture.jpg", _jpeg(picture), "image/jpeg")})
        said = ""
        try:
            r = ask(part)
            if r.status_code == 400 and "512" in r.text:
                small = part.copy()
                small.thumbnail((SMALL, SMALL), Image.LANCZOS)
                r = ask(small)
            if r.status_code != 200:
                said = r.text[:2000].replace(self.key, "[key]")
                spent = r.status_code == 429 or "daily free allocation" in said.lower()
                if "daily free allocation" in said.lower() or '"code":4006' in said.replace(" ", ""):
                    aiimage.USED_UP.set()
                raise media.MediaError(SPENT if spent and aiimage.USED_UP.is_set() else f"the free picture AI did not answer (HTTP {r.status_code}); try again later")
            body = r.json()
            data = base64.b64decode((body.get("result") or body)["image"])
            Image.open(io.BytesIO(data)).load()
        except media.MediaError as e:
            trace.ai("Change a picture", "cloudflare", FREE_MODEL, started, since(), False, prompt, error=f"{e}\n{said}")
            raise
        except Exception as e:  # never the error's own text: it can echo the request
            trace.ai("Change a picture", "cloudflare", FREE_MODEL, started, since(), False, prompt, error=type(e).__name__)
            raise media.MediaError("the free picture AI sent no picture; try again later") from None
        trace.ai("Change a picture", "cloudflare", FREE_MODEL, started, since(), True, prompt, "[a picture]")
        return data


def make_free_editor(env, client, cache, see) -> FreeEditor | None:
    account, token = env.get("CLOUDFLARE_ACCOUNT_ID"), env.get("CLOUDFLARE_AI_TOKEN")
    return FreeEditor(account, token, client, cache, see=see) if account and token else None


def change_id(ask: dict) -> str:
    """What a change is kept under: its words, apart for a free one, so a free and a paid picture never stand in for each other."""
    change = str(ask.get("change") or "").strip()
    return f"{change}\n(free)" if change and ask.get("free") else change


def price_offer(folder: Path, env, client) -> dict:
    """Adds prices to the offer in `folder`/plan.json: what moving each shot and changing a picture cost, before anything is
    paid. Without a paid AI's key the offer says which key is missing instead. Never raises."""
    plan_file = folder / "plan.json"
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    rows = plan.get("rows", [])
    vai, vkey = video_ai(env)
    eai, ekey = edit_ai(env)
    plan["video_ai"], plan["edit_ai"] = (catalog.name_of(vai) if vai else ""), (catalog.name_of(eai) if eai else "")
    plan["needs"] = [n for n, ok in (("video", vai), ("edit", eai)) if not ok]
    if eai:
        price = (catalog.model(eai) or {}).get("price") or {}
        plan["edit_usd"] = price.get("per_image") or price.get("per_image_estimate")
    if vai:
        mover = videoshots.Mover(vai, vkey, client, folder / ".cache")
        quoted: dict[int, float | None] = {}
        image_url = ""
        try:
            first = next((r for r in rows if r.get("can_move") and r.get("thumb")), None)
            if first and mover.provider == "higgsfield" and (mover.entry.get("price") or {}).get("per_second") is None:
                image_url = media.upload(mover.provider, vkey, (folder / first["thumb"]).read_bytes(), "image/jpeg", client)
        except Exception as e:
            print(f"Price check upload failed ({type(e).__name__})")
        for r in rows:
            if not r.get("can_move"):
                continue
            r["seconds"] = mover.seconds(r["end"] - r["start"])
            if r["seconds"] + 0.05 < r["end"] - r["start"]:  # longer than this video AI makes: it would freeze on its last frame
                r["can_move"], r["key"], r["why"] = False, False, ""
                continue
            if r["seconds"] not in quoted:
                try:
                    quoted[r["seconds"]] = mover.price(r["seconds"], image_url)
                except Exception:
                    quoted[r["seconds"]] = None
            r["move_usd"] = quoted[r["seconds"]]
    plan_file.write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    return plan


def check(video: Path) -> list[str]:
    """The same file checks the free video passed (it plays, its sound and pictures are whole)."""
    from autopilot.checks import check_media
    try:
        return [i.detail for i in check_media(video)]
    except Exception as e:
        return [f"it could not be checked ({type(e).__name__})"]


GOOD = ("made", "unchecked")


class Made:
    """The parts of improvements already made, kept in the cache between runs: a changed picture by its shot and change, a
    moving shot by its shot and the change it starts from. A later round reuses them as they were."""

    def __init__(self, cache: Path):
        self.cache, self.file = cache, cache / "made.json"
        try:
            self.parts = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.parts = {}
        self.lock = threading.Lock()

    @staticmethod
    def _key(kind: str, i: int, change: str) -> str:
        return json.dumps([kind, i, change], ensure_ascii=False)

    def get(self, kind: str, i: int, change: str):
        part = self.parts.get(self._key(kind, i, change))
        if not part:
            return None
        path = self.cache / part["file"]
        return (path, part["outcome"]) if path.is_file() else None

    def outcomes(self, kind: str, i: int) -> list[dict]:
        """What every part of this kind made for this shot was, whatever was asked for."""
        return [p["outcome"] for k, p in self.parts.items() if json.loads(k)[:2] == [kind, i]]

    def put(self, kind: str, i: int, change: str, path: Path, outcome: dict) -> Path:
        if outcome.get("status") not in GOOD:
            return path
        try:
            rel = path.resolve().relative_to(self.cache.resolve())
        except ValueError:  # kept outside the cache: copy it in, so the next run finds it
            rel = Path("made") / f"{kind}-{i}-{hashlib.sha256(path.read_bytes()).hexdigest()[:16]}{path.suffix}"
            (self.cache / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.cache / rel).write_bytes(path.read_bytes())
        with self.lock:  # saved at once, so a run that stops halfway still keeps what it paid for
            self.parts[self._key(kind, i, change)] = {"file": rel.as_posix(), "outcome": outcome}
            self.save()
        return self.cache / rel

    def save(self) -> None:
        self.cache.mkdir(parents=True, exist_ok=True)
        self.file.write_text(json.dumps(self.parts, indent=1, ensure_ascii=False), encoding="utf-8")


def missing(store: "Made", asks: list[dict], kept: list[dict]) -> list[int]:
    """The shots whose parts the page priced as already made (kept) and still asks for, but that are not in the store."""
    lost = []
    for k in kept or []:
        i, change = int(k.get("i", -1)), change_id(k)
        ask = next((a for a in asks if int(a.get("i", -2)) == i and change_id(a) == change), None)
        if ask is None or swap.clean(k.get("swap")) != swap.clean(ask.get("swap")):
            continue  # no longer asked for: nothing would be paid for it
        if swap.clean(k.get("swap")):  # a picture someone has already seen must not turn into another one
            if store.get("swap", i, swap.ident(k["swap"])) is None and k["swap"]["kind"] == "find":
                lost.append(i)
            continue
        move_back = bool(k.get("move") and ask.get("move"))
        if move_back and store.get("move", i, change) is None:
            lost.append(i)
        elif change and not move_back and store.get("change", i, change) is None:  # a kept move brings its picture with it
            lost.append(i)
    return sorted(set(lost))


def run(folder: Path, asks: list[dict], out: Path, env, client, see=None, jobs=None, mover=None, editor=None, cache: Path | None = None,
        kept: list[dict] | None = None, finder=None, own=lambda key: None, room: int = 5000, free_editor=None, free_see=None) -> dict:
    """Make the asked moves and changes and render the long video again. `asks` is every improvement the video should have,
    earlier rounds included: what was made before comes back from `cache` at no cost. An ask with a "swap" shows another picture,
    free (autopilot.swap); `finder` searches for it, `own(key)` gives an uploaded file, and `room` is how long the credits may
    be. A change with "free" goes to `free_editor` (checked by `free_see`), never to a paid AI. Returns the result written to
    <out>/result.json."""
    kit = rebuild.load_kit(folder)
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    rows = {r["i"]: r for r in plan.get("rows", [])}
    shots = kit["shots"]
    cache = cache or out / "cache"
    if mover is None and any(a.get("move") for a in asks):
        vai, vkey = video_ai(env)
        mover = videoshots.Mover(vai, vkey, client, cache, see=see, jobs=jobs) if vai else None
    if editor is None and any(change_id(a) and not a.get("free") for a in asks):
        eai, ekey = edit_ai(env)
        editor = Editor(eai, ekey, client, cache, see=see, jobs=jobs) if eai else None

    if free_editor is None and any(change_id(a) and a.get("free") for a in asks):
        free_editor = make_free_editor(env, client, cache, free_see)

    def neighbour(i: int, step: int) -> str:
        j = i + step
        return shots[j].description if 0 <= j < len(shots) else ""

    store = Made(cache)
    lost = missing(store, asks, kept or [])
    if lost:  # checked before any paid call: the page called these free, so they must not be bought again
        out.mkdir(parents=True, exist_ok=True)
        result = {"asked": len(asks), "changed": [], "shots": [], "video": "", "lost": lost,
                  "failed": f"parts made in an earlier round were not found (shots {', '.join(str(i + 1) for i in lost)}), so nothing was made and nothing was paid; try again"}
        (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        return result

    def one(ask: dict):
        i = int(ask["i"])
        row = rows.get(i)
        if row is None or i >= len(shots):
            return i, None, {"i": i, "status": "failed", "note": "this shot can't be improved"}
        s = shots[i]
        if i in how:  # a swapped picture is shown as it is: a move or change was priced for the one it replaces
            return i, swapped.get(i), {"i": i, "swap": how[i]}
        if s.clip is None:
            return i, None, {"i": i, "status": "failed", "note": "this scene has no picture to work from"}
        said = row.get("said", "")
        outcome = {"i": i}
        change, ident = str(ask.get("change") or "").strip(), change_id(ask)
        changer = free_editor if ask.get("free") else editor
        wants_move = bool(ask.get("move") and row.get("can_move"))
        new = None
        # a part made in an earlier round comes back as it was: no new prompt, judge or paid job, so it is never bought twice
        got_move = store.get("move", i, ident) if wants_move else None
        if got_move is not None:
            outcome["move"] = got_move[1]
            if change:
                got_change = store.get("change", i, ident)
                if got_change is not None:
                    outcome["change"] = got_change[1]
            return i, replace(s, clip=got_move[0], crop=None, offset=0.0, kind="video"), outcome
        try:
            frame = videoshots.first_frame(s.clip, s.crop, s.offset)
        except media.MediaError as e:
            return i, None, {**outcome, "status": "failed", "note": str(e)}
        if change:
            got_change = store.get("change", i, ident)
            if got_change is not None:
                path, outcome["change"] = got_change
                frame = path.read_bytes()
                new = replace(s, clip=path, crop=None, offset=0.0, kind="photo")
            elif changer is None:
                outcome["change"] = {"status": "failed", "note": "free changes need a Cloudflare key" if ask.get("free") else "no picture AI is connected"}
            else:
                c = changer.change(frame, change, said, kit["topic"])
                outcome["change"] = {k: v for k, v in c.items() if k != "picture"}
                if c["picture"] is not None:
                    path = cache / "changed" / f"{i}-{hashlib.sha256(c['picture']).hexdigest()[:16]}.jpg"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(c["picture"])
                    store.put("change", i, ident, path, outcome["change"])
                    frame = c["picture"]
                    new = replace(s, clip=path, crop=None, offset=0.0, kind="photo")
        if ask.get("move") and change and new is None:
            outcome["move"] = {"status": "failed", "note": "not made, because the change it was to start from wasn't made"}
        elif wants_move:
            if mover is None:
                outcome["move"] = {"status": "failed", "note": "no video AI is connected"}
            else:
                m = mover.move(frame, s.end - s.start, said, row.get("why", ""), neighbour(i, -1), neighbour(i, 1), kit["topic"])
                outcome["move"] = {k: v for k, v in m.items() if k != "clip"}
                if m["clip"] is not None:
                    clip = store.put("move", i, ident, Path(m["clip"]), outcome["move"])
                    new = replace(s, clip=clip, crop=None, offset=0.0, kind="video")
        return i, new, outcome

    # the free swaps first, one at a time, so no two shots are given the same picture
    swapped, how = swap.make(kit, asks, rows, store, finder, own, cache / "own")
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        done = list(pool.map(one, asks))
    changed = {i: new for i, new, _ in done if new is not None}
    outcomes = [o for _, _, o in done]
    result = {"asked": len(asks), "changed": sorted(changed), "shots": outcomes, "video": ""}
    out.mkdir(parents=True, exist_ok=True)
    if changed:
        video = rebuild.rebuild_long(kit, changed, out / "work")
        problems = check(video)
        if problems:  # the rebuilt video is not used: the one already there stays
            result["note"] = "the rebuilt video failed its checks: " + "; ".join(problems)[:300]
        else:
            final = out / "video.mp4"
            video.replace(final)
            result["video"] = final.name
            made = {i: o for i, o in how.items() if i in swapped}
            if made:
                result["credits"] = swap.credits(kit, made, room)
            result["thumbs"] = [i for i, s in changed.items() if swap.thumb(s, out / "thumbs" / f"{i}.jpg")]
    (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m autopilot.improve", description=__doc__.split("\n\n")[0])
    parser.add_argument("--kit", type=Path, required=True, help="the improve folder a free run saved beside its package")
    parser.add_argument("--asks", type=Path, required=True, help='JSON: {"shots": [{"i": 3, "move": true, "change": "..."}]}')
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--profile", help="profile folder under profiles/ (its AIs direct and judge)")
    parser.add_argument("--cache", type=Path, help="where paid results are kept between runs, so nothing is paid twice (default: <out>/cache)")
    args = parser.parse_args(argv)
    from autopilot import __main__ as maker, captions, pipeline
    from autopilot.profile import load_profile
    asked = json.loads(args.asks.read_text(encoding="utf-8"))
    asks, kept, uploads = asked.get("shots", []), asked.get("kept", []), asked.get("uploads", {})
    profile = load_profile(args.profile)
    pipeline.configure_channel(profile.bank_padding, profile.picture_rules)
    captions.set_look(profile.caption_look)  # the captions are drawn again: in the channel's look, as in the first video
    kinds = [(swap.clean(a.get("swap")) or {}).get("kind") for a in asks]
    fixes = [a for a, k in zip(asks, kinds) if k is None]
    free = any(change_id(a) and a.get("free") for a in fixes)
    judge = see = free_see = None
    # the owner's own pictures need no AI at all; a swap is free, and so is a
    # change asked for free: neither ever uses a paid AI picked on the dashboard
    if any(k != "own" for k in kinds):
        try:
            if "find" in kinds or free:
                with choices.usual():
                    judge = maker.build_kit(profile).judge
                free_see = getattr(judge, "llm", None) if free else None
            if any(a.get("move") or not a.get("free") for a in fixes):
                see = getattr(maker.build_kit(profile).judge, "llm", None)
        except maker.RunStopped as e:
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "result.json").write_text(json.dumps({"asked": len(asks), "changed": [], "shots": [], "video": "",
                "failed": f"{str(e)[:200]}; nothing was made and nothing was paid, so try again later"}, ensure_ascii=False), encoding="utf-8")
            print(e)
            return 1
    files = Path("cache")
    with httpx.Client(timeout=120) as client, httpx.Client(timeout=60, follow_redirects=True) as web:
        with choices.usual():
            finder = swap.Finder(
                maker.choose_finder(os.environ, files, web), maker.image_finder(files, web, profile, os.environ),
                maker.ai_finder(os.environ, files, web, profile.max_ai_images, profile.ai_style or None), judge) if "find" in kinds else None
        result = run(args.kit, asks, args.out, os.environ, client, see=see, free_see=free_see, cache=args.cache, kept=kept, finder=finder,
                     own=lambda key: Path(uploads[key]) if key in uploads else None, room=int(asked.get("room") or 5000))
    if result.get("failed"):
        print(result["failed"])
        return 1
    made = sum(1 for o in result["shots"] if any((o.get(k) or {}).get("status") in ("made", "unchecked") for k in ("move", "change", "swap")))
    print(f"Improved {made} of {len(asks)} shots" + (f"; new video: {args.out / result['video']}" if result["video"] else "; the video is unchanged"))
    return 0 if result["video"] or not asks else 1


if __name__ == "__main__":
    sys.exit(main())
