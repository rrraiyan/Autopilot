"""One episode from script to video, unattended: logic check and direction (Claude), voices (Gemini, retried through
quota stops), then the render. Safe to stop and start again: every finished step is kept.

    python -m autopilot.sitcom.run --episode series/bangla-comedy/episodes/ep02.json --out out/ep02

Log: <out>/run.log. Finished when <out>/DONE exists. Extra arguments after -- go to the voice step, for example
    ... -- --model gemini-3.8-flash-lite-tts
"""
import argparse
import json
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from autopilot import choices, parts, trace
from autopilot.sitcom import kept

SHOW = "series/bangla-comedy"
CUT_ERRORS = ("listener", "no pause near", "cut looks wrong", "pauses for", "came out silent", "spoken before", "not in the script")
FOR_OWNER = 3  # main()'s answer when the script waits for the owner: nothing went wrong
SHORTS_READY = "its Shorts are ready too"
MAX_RERECORDS = 2  # a recording that keeps cutting badly will not fix itself: stop rather than spend the allowance
BUSY = re.compile(r"HTTP 5\d\d|imeout|request failed")  # the voice service, or the way to it, is down for a moment
MAX_UNKNOWN = 3  # failures in a row that are neither a busy service nor a used-up allowance


def tail_of(log: Path, start: int) -> str:
    """The end of what was written to the log after byte `start`: one command's own words, never an earlier one's error."""
    return log.read_bytes()[start:].decode("utf-8", "replace")[-1500:]


class Runner:
    def __init__(self, episode: Path, out: Path, extra: list[str], sleep=time.sleep, dashboard=None, show: str = SHOW,
                 painter=None):
        from autopilot.sitcom.dashboard import Dashboard
        self.episode, self.out, self.extra, self._sleep = episode, out, extra, sleep
        self.show_dir, self._painter = Path(show), painter
        self.held = False  # the script went back to the owner
        self.cast_path, self.bible_path = str(self.show_dir / "cast.json"), str(self.show_dir / "bible.md")
        self.dash = dashboard if dashboard is not None else Dashboard()
        self.voices, self.log_path, self.ready = out / "voices", out / "run.log", out / "ready.json"

    def log(self, msg: str):
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%d %b %H:%M}] {msg}\n")
        self.tell(msg)
        trace.note(msg)

    def tell(self, msg: str, **extra):
        """Passes the line to the dashboard's Episodes page; does nothing when no dashboard is set."""
        from autopilot.sitcom.dashboard import stage_of
        stage, status = stage_of(msg)
        report = self.out / "logic-report.md"
        if stage in ("voices", "render", "done") or "not voicing" in msg:
            extra.setdefault("logic_report", report.read_text(encoding="utf-8") if report.exists() else None)
        self.dash.report(self.out.name, stage=stage, status=status, detail=msg, log_append=msg, **extra)

    def run(self, args: list[str]) -> tuple[int, str]:
        # the project's own Python, not "uv run": that re-syncs packages and failed overnight on 18 December 2026
        start = self.log_path.stat().st_size if self.log_path.exists() else 0
        with self.log_path.open("a", encoding="utf-8") as f:
            r = subprocess.run([sys.executable, "-m", *args], stdout=f, stderr=subprocess.STDOUT)
        return r.returncode, tail_of(self.log_path, start)

    @contextmanager
    def stage(self, key: str):
        """One stage of the episode, as its page lists them. It is only marked done by done(), so one that stops shows as stopped."""
        trace.step(kept.STAGES[key])
        parts.stage(key)
        yield lambda: parts.stage(key, done=True)

    def prepare_step(self) -> bool:
        same = self.out / kept.SAME_SCRIPT
        if same.exists() and self.ready.exists():  # one part is made again: a new check could change words that are already recorded
            self._ready(json.loads(self.ready.read_text(encoding="utf-8")), self._script())
            same.unlink()
            return True
        for attempt in range(1, 6):
            code, tail = self.run(["autopilot.sitcom.prepare", "--episode", str(self.episode), "--bible", self.bible_path,
                                   "--cast", self.cast_path, "--out", str(self.out)])
            if code == 0:
                return True
            if "prepare: STOPPED" in tail:
                from autopilot.sitcom.dashboard import send_script
                checked = json.loads((self.out / "checked.json").read_text(encoding="utf-8")) if (self.out / "checked.json").exists() else None
                if checked and self._script().get("owner"):
                    self.held = self.hand_over(checked, self.notes(), "The story check found a problem in your changes. Fix it, or voice the script as it is.")
                    if self.held:
                        return False
                elif checked:
                    send_script(self.dash, self.out.name, self.out, checked, self.show_dir, self.notes())
                self.log("prepare: major story holes left; not voicing (see logic-report.md)")
                return False
            if "Not logged in" in tail or "not found" in tail:
                self.log("prepare: the claude tool is not signed in or not found (see docs/claude-sign-in.md); stopping")
                return False
            if "is not in the cast file" in tail:  # asking again cannot help
                self.log("prepare: the script uses someone who has no drawing or voice; stopping")
                return False
            if attempt < 5:
                self.log(f"prepare: failed (attempt {attempt}); trying again in 5 min")
                self._sleep(300)
        self.log("prepare: failed 5 times; stopping")
        return False

    # ---- the owner reads the script first ----

    def _show(self):
        from autopilot.shows.show import load
        return load(self.show_dir)

    def _keep(self, ep: dict) -> None:
        """The script from here on, in this run's own folder (never over a script saved with the show)."""
        self.episode = self.out / "episode.json"
        self.episode.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")

    def _script(self) -> dict:
        return json.loads(self.episode.read_text(encoding="utf-8"))

    def take_answer(self, info: dict) -> bool:
        """Puts what the owner approved on the dashboard into the script. False when it cannot be made as it came back."""
        from autopilot.sitcom import owner
        sent = self.out / "for-owner.json"
        theirs = info.get("script")
        if not info.get("script_ok") or not isinstance(theirs, dict) or not sent.exists():
            return True
        kept = json.loads(sent.read_text(encoding="utf-8"))
        if kept["v"] != theirs.get("v") or kept.get("taken") == [info["script_ok"], theirs.get("rev", 0)]:
            return True  # an older script's answer, or one already taken in
        cast = json.loads(Path(self.cast_path).read_text(encoding="utf-8"))
        try:
            ep = owner.apply(kept["episode"], theirs, cast)
            wrong = owner.problems(ep, self.show_dir)
        except owner.BadEdit as e:
            ep, wrong = kept["episode"], [f"your changes could not be put in ({e}), so this is the script as it was"]
        if wrong:
            self.hand_over(ep, [{"lines": [], "problem": w[:1].upper() + w[1:], "major": True, "try": []} for w in wrong],
                           "Your changes can't be drawn as they are. See the notes on the script.")
            return False
        ready = json.loads(self.ready.read_text(encoding="utf-8")) if self.ready.exists() else {}
        same = owner.plain({**ready, "title": ep["title"]}) == owner.plain(ep)  # a new title alone needs no new check
        if same:
            self._ready(ready, ep)
        final = same or info["script_ok"] == 2
        self._keep({**ep, "owner": "final" if final else "edited"})
        self.dash.report(self.out.name, title=ep["title"], episode_file=self.episode.as_posix())
        sent.write_text(json.dumps({**kept, "taken": [info["script_ok"], theirs.get("rev", 0)]}, ensure_ascii=False, indent=1), encoding="utf-8")
        self.log("script: approved on the dashboard" + ("" if final else "; checking the changes"))
        return True

    def _ready(self, ready: dict, ep: dict) -> None:
        """Marks the checked and directed script as made from `ep`, so that it is not checked again."""
        from autopilot.sitcom.prepare import stamp_of
        ready |= {"title": ep.get("title", ""), "prepared_from": stamp_of(ep, Path(self.bible_path).read_text(encoding="utf-8"), self._show())}
        self.ready.write_text(json.dumps(ready, ensure_ascii=False, indent=1), encoding="utf-8")

    def hand_over(self, ep: dict, notes: list[dict], detail: str) -> bool:
        from autopilot.sitcom.dashboard import send_script
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%d %b %H:%M}] script: waits for the owner\n")
        return send_script(self.dash, self.out.name, self.out, ep, self.show_dir, notes, title=ep.get("title"), stage="logic", status="script_ready",
                           detail=detail, episode_file=self.episode.as_posix(), log_append="script: waits for the owner")

    def notes(self) -> list[dict]:
        f = self.out / "script-notes.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []

    def hold(self) -> bool:
        """After the story check: the script exactly as it would be voiced goes to the owner. False when it could not be sent."""
        from autopilot.sitcom import owner
        ready = json.loads(self.ready.read_text(encoding="utf-8"))
        ep = owner.plain(ready)
        # the checked words become the script, so that carrying on neither checks nor changes them again
        self._keep({**ep, "read_first": True})
        self._ready(ready, ep)
        flags = f" It touches {', '.join(map(str, ep['flags']))}, so read it with that in mind." if ep.get("flags") else ""
        return self.hand_over(ep, [], f"The script is ready for you to read. Nothing is voiced until you approve it.{flags}")

    def remember_step(self, info: dict) -> None:
        """What happens in the final script, for the writers of the next episodes. Kept with the episode on the dashboard.
        Without it the next writers still get the episode's idea, so a failure here never stops the episode."""
        from autopilot.sitcom.prepare import fingerprint
        if "step" not in info:  # a dashboard without storylines
            return
        text, saved, mark = self.ready.read_text(encoding="utf-8"), self.out / "memory.json", self.out / "memory-of.txt"
        # only what is said: another look or another take changes nothing for the next writers
        stamp = fingerprint(json.dumps([[sc.get("place"), [[ln.get("who"), ln.get("text")] for ln in sc.get("lines", [])]] for sc in json.loads(text).get("scenes") or []], ensure_ascii=False))
        if not (saved.exists() and mark.exists() and mark.read_text(encoding="utf-8") == stamp):
            code, _ = self.run(["autopilot.shows.season", "remember", "--episode", str(self.ready), "--show", str(self.show_dir),
                                "--out", str(saved), "--story", str(self.out / "room" / "story.txt")])
            if code != 0 or not saved.exists():
                saved.unlink(missing_ok=True)
                self.log("memory: what happens in this episode could not be written down; the next writers get its idea instead")
                return
            mark.write_text(stamp, encoding="utf-8")
        self.dash.report(self.out.name, memory=json.loads(saved.read_text(encoding="utf-8")), log_append="memory: written down for the next episodes")

    def unfinished_recording(self) -> Path | None:
        """The recording whose lines are not all cut yet, if it was already made."""
        from autopilot.sitcom import voices
        ep = json.loads(self.ready.read_text(encoding="utf-8"))
        cast = json.loads(Path(self.cast_path).read_text(encoding="utf-8"))
        lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
        keys = [voices.character(cast, ln["who"]) for ln in lines]
        return next((whole for _, _, whole in voices.missing(lines, keys, cast, self.voices) if whole.exists()), None)

    def voices_step(self) -> bool:
        cut_fails = rerecords = unknown = 0
        failing = None
        for attempt in range(1, 200):
            code, tail = self.run(["autopilot.sitcom.voices", "--batch", "--episode", str(self.ready), "--cast", self.cast_path,
                                   "--out", str(self.voices), *self.extra])
            if code == 0:
                self.log("voices: all lines ready")
                return True
            error = [ln for ln in tail.splitlines() if "Error" in ln][-1:] or [""]
            busy, used_up = BUSY.search(error[0]), "HTTP 429" in error[0]
            bad_cut = "HTTP" not in error[0] and any(e in error[0] for e in CUT_ERRORS)  # a busy server is not a bad cut
            unknown = 0 if busy or used_up or bad_cut else unknown + 1
            if bad_cut:
                whole = self.unfinished_recording()
                if whole != failing:  # count failures per recording, not across characters
                    failing, cut_fails = whole, 0
                cut_fails += 1
                self.log(f"voices: a cut failed ({cut_fails} in a row for {whole.name if whole else '?'}); asking again")
                if cut_fails >= 3:
                    if rerecords >= MAX_RERECORDS:
                        self.log("voices: cuts keep failing after re-recording; stopping so the allowance is not wasted")
                        return False
                    if whole:
                        self.log(f"voices: re-recording {whole.name}")
                        kept.turn_down(self.out, whole, error[0].partition("Error:")[2].strip() or "it couldn't be cut into lines")
                        rerecords += 1
                    cut_fails = 0
                self._sleep(120)
                continue
            if used_up and not busy:  # the cloud parks the episode at a wait this long
                self.log(f"voices: stopped (attempt {attempt}); waiting 20 min. Gemini's daily allowance resets at 14:00 Dhaka time")
                self._sleep(1200)
                continue
            if unknown >= MAX_UNKNOWN:  # a refused key or a broken script: waiting for an allowance would never end
                why = error[0].strip()[:200] or "it ended without a message"
                self.log(f"voices: failed {unknown} times in a row ({why}); stopping")
                return False
            self.log(f"voices: {'the voice service is busy' if busy else 'something went wrong'} (attempt {attempt}); trying again in 5 min")
            self._sleep(300)
        self.log("voices: gave up after many attempts")
        return False

    def change_step(self, info: dict) -> bool:
        """What a person asked to change in some scenes (rescene.py). A scene that can't be changed stays as it was, and its page says why."""
        from autopilot.sitcom.dashboard import send_script
        asked = json.loads(self.ready.read_text(encoding="utf-8")).get("asked") if self.ready.exists() else None
        if not asked:
            return True
        if any(a.get("change") is not None for a in asked):
            self.log(f"scenes: changing {sum(a.get('change') is not None for a in asked)} as asked")
            self.run(["autopilot.sitcom.rescene", "--episode", str(self.ready), "--show", str(self.show_dir)])
        ep = json.loads(self.ready.read_text(encoding="utf-8"))
        if any("text" in a or a.get("back") for a in asked):  # the script on the dashboard says what the video says
            send_script(self.dash, self.out.name, self.out, ep, self.show_dir, script_stays=True)
            sent = self.out / "for-owner.json"
            if sent.exists():  # it is their own wording: there is no answer to wait for or to take in
                sent.write_text(json.dumps({**json.loads(sent.read_text(encoding="utf-8")), "taken": [info.get("script_ok"), 0]}, ensure_ascii=False, indent=1), encoding="utf-8")
        ep.pop("asked", None)
        self.ready.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
        return True

    def paint_step(self) -> bool:
        """Painted shows: paint any character face or place this episode needs that does not exist yet."""
        from autopilot.builders.make import drawn_as
        from autopilot.shows import paint
        from autopilot.shows.show import load
        show = load(self.show_dir)
        if drawn_as(show) != "painted":
            return True
        ep = json.loads(self.ready.read_text(encoding="utf-8"))
        cast = json.loads(Path(self.cast_path).read_text(encoding="utf-8"))
        places = places_in_bible(Path(self.bible_path).read_text(encoding="utf-8"))
        painter = self._painter or paint.Painter()
        for attempt in range(1, 30):
            try:
                for key, c in cast["characters"].items():
                    paint.paint_character(painter, self.show_dir, key, c.get("look", c.get("style", key)), show.look,
                                          show.faces, log=self.log)
                for sc in ep["scenes"]:
                    paint.paint_place(painter, self.show_dir, sc["place"], places.get(sc["place"], sc["place"].replace("_", " ")),
                                      show.look, log=self.log)
                return True
            except paint.PaintError as e:
                self.log(f"paint: {e}; waiting 60 min (attempt {attempt})" if "allowance" in str(e) else f"paint: {e}; waiting 5 min")
                self._sleep(3600 if "allowance" in str(e) else 300)
        self.log("paint: gave up")
        return False

    def dress_step(self) -> bool:
        """The art department (builders/dress.py): hours, weather, sounds and physics shots, and the people and places of a show
        that is made from recipes. Only such a show needs it; any other is filmed plainly when it fails."""
        from autopilot.builders.make import built
        from autopilot.shows.show import load
        with trace.work("Dress the scenes") as done:
            code, tail = self.run(["autopilot.builders.dress", "--episode", str(self.ready), "--show", str(self.show_dir)])
            done.update(ok=code == 0, error="" if code == 0 else tail)
        if code != 0:
            needed = built(load(self.show_dir))
            self.log("render: FAILED, the people and places could not be built (see the lines above)" if needed else "build: the scenes stay plain")
            return not needed
        return True

    def draw_step(self) -> bool:
        with trace.work("Draw the episode") as drawn:
            code, tail = self.run(["autopilot.sitcom.animate", "--episode", str(self.ready), "--cast", self.cast_path,
                                   "--places", str(self.show_dir / "places"), "--voices", str(self.voices),
                                   "--out", str(self.out), "--only", "episode"])
            drawn.update(ok=code == 0, error="" if code == 0 else tail)
        if code != 0:
            self.log("render: FAILED, see the lines above")
            return False
        try:
            kept.stills(self.out, json.loads(self.ready.read_text(encoding="utf-8")), json.loads(Path(self.cast_path).read_text(encoding="utf-8")))
            kept.mark_drawn(self.out)
        except Exception as e:  # the small pictures are only for the page
            trace.note(f"The small pictures of the scenes could not be made ({type(e).__name__})", ok=False)
        return True

    def shorts_step(self) -> str:
        """3 to 5 Shorts from the finished episode. Their failure never holds the episode back."""
        self.log("shorts: picking the best moments and drawing them")
        for attempt in (1, 2):
            code, _ = self.run(["autopilot.sitcom.shorts", "--episode", str(self.ready), "--show", str(self.show_dir),
                                "--voices", str(self.voices), "--out", str(self.out)])
            if code == 0:
                return SHORTS_READY
            if attempt == 1:
                self._sleep(300)
        return "its Shorts could not be finished (see the log)"

    def main(self) -> int:
        from autopilot import alive
        trace.start(f"e:{self.out.name}")
        self.out.mkdir(parents=True, exist_ok=True)
        parts.begin(kept.folder(self.out))
        if not alive.hold(alive.marker(self.out)):
            print(f"{self.out} is already running in another process", flush=True)
            return 1
        try:
            title = json.loads(self.episode.read_text(encoding="utf-8")).get("title", "")
        except (OSError, ValueError):
            title = ""
        self.dash.report(self.out.name, title=title, series=self.show_dir.name,
                         episode_file=self.episode.as_posix())
        info = self.dash._call(f"/api/episodes/{self.out.name}")
        self.log("run started")
        if info is None and title and self._script().get("read_first"):  # it may not be voiced unread, and nobody can say it was
            self.log("prepare: the dashboard didn't answer, so whether the script is approved isn't known; stopping")
            return 1
        info = info or {}
        if "mix" in info:  # the look recipe picked on the show's page; the next pictures are made with it
            from autopilot.builders import make
            from autopilot.shows.show import load
            make.save_mix(load(self.show_dir), info["mix"])
        if not self.take_answer(info):
            return FOR_OWNER
        parts.chosen(choices.picks())
        with self.stage("check") as done:
            if not self.prepare_step():
                return FOR_OWNER if self.held else 1
            done()
        if info.get("review") and not info.get("script_ok"):
            if self.hold():
                return FOR_OWNER
            self.log("prepare: the script could not be sent to the dashboard for you to read; stopping")
            return 1
        if not (self.out / "for-owner.json").exists():  # nobody has to read it, but they can
            from autopilot.sitcom.dashboard import send_script
            try:
                send_script(self.dash, self.out.name, self.out, json.loads(self.ready.read_text(encoding="utf-8")), self.show_dir)
            except Exception as e:  # only for reading, so it never stops an episode
                self.log(f"script: could not be shown on the dashboard ({e})")
        self.remember_step(info)
        if self._script().get("owner") == "edited":  # checked now, so a later turn has nothing more to ask
            self._keep({**self._script(), "owner": "final"})
        with self.stage("voices") as done:
            if not self.voices_step():
                return 1
            done()
        if not kept.drawn(self.out):  # a turn that only has the Shorts left to do keeps the video
            with self.stage("pictures") as done:
                if not self.change_step(info) or not self.paint_step() or not self.dress_step():
                    return 1
                done()
            with self.stage("drawing") as done:
                if not self.draw_step():
                    return 1
                done()
        with self.stage("shorts") as done:
            shorts = self.shorts_step()
            if shorts == SHORTS_READY:
                done()
        (self.out / "DONE").write_text(datetime.now().isoformat(), encoding="utf-8")
        self.log(f"render: the episode is ready in {self.out}; {shorts}")
        return 0


def places_in_bible(bible: str) -> dict[str, str]:
    """'- **name**: description' lines under '## Places'."""
    import re
    part = bible.split("## Places", 1)[-1].split("\n## ", 1)[0] if "## Places" in bible else ""
    return {m.group(1).strip().lower(): m.group(2).strip() for m in re.finditer(r"\*\*([^*]+)\*\*\s*[:\-]\s*(.+)", part)}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    ap = argparse.ArgumentParser(prog="autopilot.sitcom.run")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--show", default=SHOW, help="the show's folder (series/<name>)")
    a = ap.parse_args(argv[: argv.index("--")] if "--" in argv else argv)
    return Runner(a.episode, a.out, extra, show=a.show).main()


if __name__ == "__main__":
    sys.exit(main())
