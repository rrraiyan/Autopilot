"""Tells the dashboard (Episodes page) what an episode run is doing, and starts reruns asked for there.

Settings, read from the environment or the project's .env file (never printed):
    DASHBOARD_URL           e.g. https://autopilot-dashboard.<account>.workers.dev
    DASHBOARD_ENGINE_TOKEN  the dashboard's ENGINE_TOKEN secret
Without them every call does nothing, so runs work the same with or without a dashboard.

    python -m autopilot.sitcom.dashboard watch       # on the PC: start new stories and reruns asked for there
    python -m autopilot.sitcom.dashboard story <id>  # one new story: writers' room, then the usual run
    python -m autopilot.sitcom.dashboard show <slug> # one new show: Claude writes it, the painter draws the cast
    python -m autopilot.sitcom.dashboard season <slug> # a show's storyline, from the chat there
    python -m autopilot.sitcom.dashboard ideas <slug># next-episode ideas for a show, from its story and comments
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def _setting(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name]
    env = Path(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    return ""


def stage_of(msg: str) -> tuple[str | None, str | None]:
    """(stage, status) from one runner log line; None where the line says nothing about it."""
    m = msg.lower()
    if m.startswith("run started"):
        return "logic", "running"
    if m.startswith("prepare:"):
        return "logic", ("stopped" if ("stopping" in m or "not voicing" in m) else "running")
    if m.startswith("voices:"):
        if "all lines ready" in m:
            return "render", "running"
        if "waiting" in m:
            return "voices", "waiting"
        if "stopping" in m or "gave up" in m:
            return "voices", "stopped"
        return "voices", "running"
    if m.startswith("shorts:"):
        return "render", "running"
    if m.startswith("render:"):
        return ("render", "failed") if "failed" in m else ("done", "awaiting_approval")
    return None, None


WAITS = (2, 5, 15, 30, 60)  # seconds between tries, for a dashboard that is being updated or is down for a moment
FINAL = (400, 403, 404, 405, 409, 413, 422)  # an answer that asking again won't change


def trouble(e: BaseException) -> str:
    """What went wrong with a call, without the address or anything else that is private: the cloud's logs are public."""
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError):
        return "no answer in time"
    if isinstance(e, ValueError):
        return "an answer that is not JSON"
    return f"no connection ({type(getattr(e, 'reason', e)).__name__})" if isinstance(e, OSError) else type(e).__name__


class NoAnswer(ConnectionError):
    """The dashboard could not be asked. Never to be taken for "there is nothing"."""


class Dashboard:
    """`patient`: for the cloud, where a dashboard that is gone for a moment used to end the whole run without a word. Its
    main thread then tries again for about two minutes, and keeps a run's report that still didn't arrive for later."""

    def __init__(self, url: str | None = None, token: str | None = None, opener=urllib.request.urlopen, patient: bool = False, sleep=time.sleep):
        self.patient, self._sleep = patient, sleep
        self.why, self.missed, self._worn = "", 0, False  # the last trouble, tries missed since the last report, and "waiting didn't help"
        self.unsent: dict[str, dict] = {}
        self.url = (url if url is not None else _setting("DASHBOARD_URL")).rstrip("/")
        self.token = token if token is not None else _setting("DASHBOARD_ENGINE_TOKEN")
        self.person = os.environ.get("DASHBOARD_PERSON", "")  # whose work this run does; empty is the owner's
        self._open = opener

    @property
    def on(self) -> bool:
        return bool(self.url and self.token)

    def _call(self, path: str, body: dict | None = None, timeout: float = 15) -> dict | None:
        if not self.on:
            return None
        req = urllib.request.Request(f"{self.url}{path}", method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": f"Bearer {self.token}", "content-type": "application/json",
                                              "User-Agent": "youtube-autopilot",
                                              **({"X-Person": self.person} if self.person else {})})
        waiting = self.patient and threading.current_thread() is threading.main_thread()
        for wait in (*(WAITS if waiting and not self._worn else ()), None):
            try:
                with self._open(req, timeout=timeout) as r:
                    answer = json.loads(r.read().decode("utf-8") or "{}")
                if waiting:
                    self._worn = False
                return answer
            except Exception as e:  # the dashboard must never stop a run
                if not waiting:
                    return None
                self.why, final = trouble(e), getattr(e, "code", 0) in FINAL
                self.missed += 1
                print(f"cloud: the dashboard did not answer ({self.why})" + ("" if final or wait is None else f"; trying again in {wait} s"), flush=True)
                if final:
                    return None
                if wait is None:
                    self._worn = True
                    return None
                self._sleep(wait)
        return None

    def rested(self) -> None:
        """Waiting may help again."""
        self._worn = False

    def report(self, run_id: str, **fields) -> dict | None:
        fields = {k: v for k, v in fields.items() if v is not None}
        if not self.patient:
            return self._call(f"/api/episodes/{run_id}", fields)
        before = self.unsent.pop(run_id, {})
        log = [before.get("log_append"), fields.get("log_append")]
        if self.missed and self.why:
            log.append(f"cloud: the dashboard did not answer {self.missed} time(s) ({self.why})")
        body = {**before, **fields, **({"log_append": "\n".join(x for x in log if x)} if any(log) else {})}
        missed, self.missed = self.missed, 0
        answer = self._call(f"/api/episodes/{run_id}", body)
        if answer is None and not re.search(rf"HTTP ({'|'.join(map(str, FINAL))})$", self.why):
            kept = {**before, **fields, **({"log_append": "\n".join(x for x in log[:2] if x)} if any(log[:2]) else {})}
            self.unsent[run_id], self.missed = kept, self.missed + missed
        return answer

    def settle(self) -> bool:
        """One more patient try for every report that didn't arrive. False when some still didn't."""
        self.rested()
        for run_id in list(self.unsent):
            self.report(run_id)
        return not self.unsent

    def episodes(self) -> list[dict]:
        return (self._call("/api/episodes") or {}).get("episodes", [])


DEFAULT_SHOW = "bangla-comedy"


def show_dir(slug: str | None) -> Path:
    """series/<slug>, only for a plain folder name that exists; otherwise the Bangla comedy."""
    if slug and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", slug) and (Path("series") / slug / "bible.md").exists():
        return Path("series") / slug
    return Path("series") / DEFAULT_SHOW


def playable(script: Path, show: Path) -> bool:
    """False when a script names a person or place the show has no drawing, voice or picture for."""
    from autopilot.shows.show import load
    from autopilot.writers_room import can_show, not_shown
    return not not_shown(json.loads(script.read_text(encoding="utf-8")), can_show(show, load(show).art))


def look_up(dash: "Dashboard", run_id: str, brief: str, show: Path, saved: Path) -> Path | None:
    """What the web says about an episode's idea, saved beside its script and shown on its page. None when there is nothing:
    the idea is then written as it was given, because a search that is down must not stop an episode."""
    from autopilot.shows import lookup
    from autopilot.shows.show import load
    if not saved.exists():  # Continue keeps what was found before
        dash.report(run_id, detail="Looking the topic up on the web first.", log_append="research: started")
        try:
            facts = lookup.for_show(brief, load(show).language)
        except Exception as e:
            dash.report(run_id, facts=[], log_append=f"research: could not look it up ({type(e).__name__}); writing from the idea alone")
            return None
        saved.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
        dash.report(run_id, facts=facts, detail="The writers' room is writing and judging the script.", log_append=f"research: {len(facts)} facts found")
    return saved if json.loads(saved.read_text(encoding="utf-8")) else None


def send_script(dash: "Dashboard", run_id: str, out: Path, ep: dict, show: Path, notes: list[dict] = (), **report) -> bool:
    """The script to the dashboard, to be read and changed there. The full one is kept here, for their changes to go into.
    False when it could not be sent, or the show has no cast file to read names from."""
    from autopilot.sitcom import owner
    from autopilot.sitcom.prepare import fingerprint
    if not (show / "cast.json").exists() or not all(sc.get("lines") for sc in ep.get("scenes") or [{}]):
        return False
    ep = owner.plain(ep)
    v = {**owner.view(ep, json.loads((show / "cast.json").read_text(encoding="utf-8")), notes),
         "v": fingerprint(json.dumps(ep, ensure_ascii=False, sort_keys=True), json.dumps(list(notes), ensure_ascii=False))}
    (out / "for-owner.json").write_text(json.dumps({"v": v["v"], "episode": ep}, ensure_ascii=False, indent=1), encoding="utf-8")
    return dash.report(run_id, script=v, **report) is not None


def story_so_far(dash: "Dashboard", run_id: str, step: int, show: Path, saved: Path) -> Path | None:
    """The season and everything that has happened, saved beside the script for its writers. None when there is none yet.
    Raises when an episode of a storyline can't get it: written blind, it would break the story."""
    from autopilot.shows import season
    from autopilot.shows.show import load
    context = dash._call(f"/api/shows/{show.name}/context") or {}
    plan = season.holding(context, step)
    if step and not plan:
        raise LookupError("the storyline could not be read")
    if step:
        build_new(dash, run_id, show, season.needed(plan, step))
    text = season.for_writer(context, step, load(show), run_id)
    if not text:
        return None
    saved.write_text(text, encoding="utf-8")
    return saved


class NotBuilt(Exception):
    pass


def build_new(dash: "Dashboard", run_id: str, show: Path, wants: dict) -> None:
    """The new people and places an approved storyline needs in this episode, built before its script is written. Free when they are there."""
    from autopilot.shows import season
    make = season.builder()
    if not make or not any(wants.values()):
        return
    from autopilot import choices
    dash.report(run_id, detail="Building the new people and places this episode needs.")
    try:
        got = make.make(show, wants, choices.chain("show.create"), log=lambda m: None)
    except Exception as e:
        raise NotBuilt(str(e)[:300]) from e
    if any(got.values()):
        dash.report(run_id, log_append="new in the show: " + ", ".join([*got["characters"], *got["places"]]))
        send_pictures(dash, show)
    dash.report(run_id, detail="The writers' room is writing and judging the script.")


def rule_book(dash: "Dashboard", run_id: str, series: str, file: Path) -> Path | None:
    """What people said since the last episode is read first, then the show's rules are fetched for the writers' room. Learning
    never stops an episode: when it can't be done, the episode is written with the rules there are."""
    from autopilot import choices
    from autopilot.engine.learn import learn_books
    try:
        learn_books(lambda path, body: dash._call(path, body), lambda: choices.chain("learn.rules"), series)
    except Exception as e:
        print(f"The rule book could not be brought up to date ({type(e).__name__}).", flush=True)
    rules = (dash._call(f"/api/rules/{series}/take", {"ref": f"e:{run_id}"}) or {}).get("rules")
    if not rules:
        file.unlink(missing_ok=True)
        return None
    file.write_text(json.dumps(rules, ensure_ascii=False, indent=1), encoding="utf-8")
    dash.report(run_id, log_append=f"writers' room: {len(rules)} rules from the rule book")
    return file


def panel_score(room: Path) -> float | None:
    """What the judges gave the script that is used, on average; None for a saved script nobody judged."""
    from autopilot.writers_room import Round, best
    try:
        rounds = [Round({}, v) for v in json.loads((room / "script-panel.json").read_text(encoding="utf-8")) if v]
    except (OSError, ValueError):
        return None
    return round(best(rounds).average(), 2) if rounds else None


def story(dash: "Dashboard", run_id: str, run=subprocess.run, runner=None, resume: bool = False) -> int:
    """A story started from the dashboard's New page: the writers' room writes it from the idea, then the run goes on.
    resume (the dashboard's Continue): keep a script already written, and take Continue on a script that waited for
    sign-off as the owner's go-ahead."""
    from autopilot import alive, choices, parts, trace
    from autopilot.sitcom import kept
    from autopilot.writers_room import saved_script
    trace.start(f"e:{run_id}")
    if not alive.hold(alive.marker(Path("out", run_id))):
        return 1
    info = dash._call(f"/api/episodes/{run_id}")
    if info is None:
        raise NoAnswer(getattr(dash, "why", "") or "no answer")
    brief = info.get("brief", "")
    show = show_dir(info.get("series"))
    if not brief:
        dash.report(run_id, status="failed", detail="No idea was saved with this story.")
        return 1
    out = Path("out", run_id)
    room = out / "room"
    room.mkdir(parents=True, exist_ok=True)
    parts.begin(kept.folder(out))
    script = room / "script.json"
    length, read_first = str(info.get("length") or ""), bool(info.get("review"))
    if resume and script.exists() and not playable(script, show):
        dash.report(run_id, log_append="continue: the script used someone or somewhere the show cannot draw; writing it again")
        resume = False  # a new script, so Continue is not a sign-off of it
    if resume and script.exists():
        dash.report(run_id, status="running", detail="Continuing with the script already written.",
                    log_append="continue: keeping the written script")
        code = 0
    else:
        dash.report(run_id, stage="script", status="running", detail="The writers' room is writing and judging the script.",
                    log_append="writers' room: started")
        script.unlink(missing_ok=True)
        trace.step(kept.STAGES["script"])
        parts.forget(list(kept.STAGES))
        parts.chosen(choices.picks())
        parts.stage("script")
        try:
            so_far = story_so_far(dash, run_id, int(info.get("step") or 0), show, room / "story.txt")
        except LookupError as e:
            dash.report(run_id, status="failed", detail="The storyline could not be read, and an episode written without it would break the story. Tap Continue.", log_append=f"writers' room: {e}")
            return 1
        except NotBuilt as e:
            dash.report(run_id, status="failed", detail="Someone or somewhere new in this episode could not be built. Tap Continue to try again.", log_append=f"build: {e}")
            return 1
        facts = look_up(dash, run_id, brief, show, room / "facts.json") if info.get("research") else None
        # a saved script is used as it is, so no rule shapes it
        rules = None if saved_script(show, brief) else rule_book(dash, run_id, str(info.get("series") or show.name), room / "rules.json")
        with (out / "room.log").open("a", encoding="utf-8") as log:
            code = run([sys.executable, "-m", "autopilot.writers_room", "write", "--bible", str(show / "bible.md"), "--brief", brief,
                        "--out", str(room), "--name", "script", *(["--facts", str(facts)] if facts else []), *(["--story", str(so_far)] if so_far else []),
                        *(["--length", length] if length else []), *(["--rules", str(rules)] if rules else [])], stdout=log, stderr=subprocess.STDOUT).returncode
    if code != 0 or not script.exists():
        tail = (out / "room.log").read_text(encoding="utf-8")[-600:]
        stop = "not signed in" if "Not logged in" in tail else "failed"
        dash.report(run_id, status="failed", detail=f"The writers' room {stop}; see the log.", log_append=tail)
        return 1
    parts.stage("script", done=True)
    score = panel_score(room)
    ep = json.loads(script.read_text(encoding="utf-8"))
    panel = (room / "script.md").read_text(encoding="utf-8") if (room / "script.md").exists() else ""
    if ep.get("flags") and resume:
        dash.report(run_id, log_append="continue: the owner signed off the script (" + ", ".join(ep["flags"]) + ")")
    elif ep.get("flags") and not read_first:  # else it is held after the story check, for them to read
        send_script(dash, run_id, out, ep, show)
        dash.report(run_id, stage="script", status="stopped", title=ep.get("title"),
                    detail="The script touches religion or a group of people: it waits for your sign-off before voicing.",
                    logic_report=panel, score=score, log_append="writers' room: needs the owner's sign-off: " + ", ".join(ep["flags"]))
        return 1
    episode = out / "episode.json"
    if read_first:
        ep["read_first"] = True
    episode.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
    dash.report(run_id, stage="logic", status="running", title=ep.get("title"), episode_file=episode.as_posix(),
                score=score, log_append="writers' room: script ready")
    if runner is None:
        from autopilot.sitcom.run import Runner
        runner = Runner(episode, out, [], dashboard=dash, show=str(show))
    return runner.main()


def thumbnail(img, height: int = 360) -> str:
    """A small picture as a data: URL for the dashboard (PNG keeps the cut-out's transparency)."""
    import base64
    import io
    from PIL import Image
    im = img if not isinstance(img, (str, Path)) else Image.open(img)
    im = im.convert("RGBA")
    im = im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS)
    if im.width > height * 2:
        im = im.resize((height * 2, round(im.height * height * 2 / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    if im.getextrema()[3][0] < 255:
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    im.convert("RGB").save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def send_pictures(dash: "Dashboard", show_dir: Path) -> None:
    """Characters (their neutral face) and places, as small previews on the show's page."""
    import json as _json
    from autopilot.shows.show import load
    show = load(show_dir)
    cast = _json.loads((show_dir / "cast.json").read_text(encoding="utf-8"))
    for key, c in cast["characters"].items():
        if c.get("art") and (show_dir / c["art"] / "neutral.png").exists():
            dash._call(f"/api/shows/{show.slug}/media", {"kind": "character", "name": key, "data": thumbnail(show_dir / c["art"] / "neutral.png")})
        elif c.get("rig"):
            from autopilot.sitcom import rig
            dash._call(f"/api/shows/{show.slug}/media", {"kind": "character", "name": key, "data": thumbnail(rig.CAST[c["rig"]]("neutral"))})
    for place in sorted((show_dir / "places").glob("*.jpg")):
        dash._call(f"/api/shows/{show.slug}/media", {"kind": "place", "name": place.stem.lower()[:40], "data": thumbnail(place, 240)})


def sync_shows(dash: "Dashboard") -> None:
    """Every show folder on this PC appears on the dashboard (the Bangla comedy included), with its pictures."""
    from autopilot.shows.show import all_shows
    known = {s["slug"] for s in (dash._call("/api/shows") or {}).get("shows", [])}
    for show in all_shows():
        if show.slug in known:
            continue
        dash._call(f"/api/shows/{show.slug}", {"name": show.name, "genre": show.genre, "language": show.language,
                                                "premise": show.premise, "look": show.look, "status": "ready", "detail": ""})
        send_pictures(dash, show.dir)


def build_show(dash: "Dashboard", slug: str, llm=None, painter=None, sleep=time.sleep) -> int:
    """A show started from the dashboard: Claude writes the bible and cast, the painter draws everyone."""
    from autopilot import trace
    from autopilot.shows import create, paint, season
    from autopilot.shows.show import load
    trace.start(f"s:{slug}")
    info = next((s for s in (dash._call("/api/shows") or {}).get("shows", []) if s.get("slug") == slug), None)
    if not info:
        return 1
    d = Path("series") / slug
    if not (d / "bible.md").exists():
        dash._call(f"/api/shows/{slug}", {"status": "building", "detail": "Claude is writing the show's rules, cast and places."})
        try:
            if llm is None:
                from autopilot import choices
                llm = choices.chain("show.create")
            create.create(llm, slug, info["name"], info["genre"], info.get("language", "bangla"), info["premise"],
                          info.get("characters", ""), info.get("look", ""), level=info.get("level", ""))
        except Exception as e:  # report and stop; nothing half-written is kept
            import shutil
            shutil.rmtree(d, ignore_errors=True)
            dash._call(f"/api/shows/{slug}", {"status": "failed", "detail": f"Writing the show failed: {str(e)[:300]}"})
            return 1
    if info.get("season_wanted"):  # before the painting, which can wait a day for its free allowance; a failure is told on the show's page
        make_season(dash, slug, llm)
    show = load(d)
    from autopilot.sitcom.run import places_in_bible
    places = places_in_bible(show.bible.read_text(encoding="utf-8"))
    if (make := season.builder()) and make.drawn_as(show) in make.KIT_LEVELS.values():
        dash._call(f"/api/shows/{slug}", {"status": "painting", "look": show.look, "detail": "Building every character and place."})
        try:
            make.cast_and_places(show, llm, log=lambda m: None)
        except Exception as e:
            dash._call(f"/api/shows/{slug}", {"status": "failed", "detail": f"Building the cast failed: {str(e)[:300]}"})
            return 1
        send_pictures(dash, d)
        dash._call(f"/api/shows/{slug}", {"status": "ready", "detail": f"{len(json.loads(show.cast.read_text(encoding='utf-8'))['characters'])} characters built."})
        return 0
    painter = painter or paint.Painter()
    for attempt in range(1, 48):
        dash._call(f"/api/shows/{slug}", {"status": "painting", "look": show.look,
                                           "detail": "Painting every character and place (each face is drawn from one master picture)."})
        try:
            create.paint_cast(show, painter, log=lambda m: None)
            for name, desc in list(places.items())[:5]:
                paint.paint_place(painter, d, name, desc, show.look, log=lambda m: None)
            break
        except paint.PaintError as e:
            send_pictures(dash, d)
            dash._call(f"/api/shows/{slug}", {"status": "painting", "detail": f"{e}; trying again in an hour."})
            sleep(3600)
    else:
        dash._call(f"/api/shows/{slug}", {"status": "failed", "detail": "Painting kept failing."})
        return 1
    send_pictures(dash, d)
    dash._call(f"/api/shows/{slug}", {"status": "ready", "detail": f"{len(json.loads(show.cast.read_text(encoding='utf-8'))['characters'])} characters painted."})
    return 0


def make_ideas(dash: "Dashboard", slug: str, llm=None) -> int:
    """Claude pitches the show's next episodes from its bible, the episodes so far and the team's comments."""
    from autopilot import trace
    from autopilot.shows import ideas
    from autopilot.shows.show import load
    trace.start(f"s:{slug}")
    d = Path("series") / slug
    if not (d / "bible.md").exists():
        return 1
    context = dash._call(f"/api/shows/{slug}/context") or {}
    if llm is None:
        from autopilot import choices
        llm = choices.chain("show.ideas")
    try:
        found = ideas.suggest(llm, load(d), context)
    except Exception as e:  # said on the show's page; the button there asks again
        dash._call(f"/api/shows/{slug}/ideas", {"failed": trace.why(e)})
        return 1
    return 0 if dash._call(f"/api/shows/{slug}/ideas", {"ideas": found}) is not None else 1


def make_season(dash: "Dashboard", slug: str, llm=None, critic=None) -> int:
    """Plans a show's season from the chat on the dashboard, or changes the plan as its owner asked, and sends it back to be read."""
    from autopilot import trace
    from autopilot.shows import season
    from autopilot.shows.show import load
    trace.start(f"s:{slug}")
    d = Path("series") / slug
    context = dash._call(f"/api/shows/{slug}/context")
    if context is None or not (d / "bible.md").exists():
        return 1
    if llm is None:
        from autopilot import choices
        llm, critic = choices.chain("show.season"), choices.chain("show.judge")
    asked = context.get("season_asked", "")
    try:
        plan = season.plan_season(llm, critic or llm, load(d), context)
    except Exception as e:
        dash._call(f"/api/shows/{slug}/season", {"failed": str(e)[:300], "asked": asked})
        return 1
    return 0 if dash._call(f"/api/shows/{slug}/season", {"season": plan, "asked": asked}) else 1


STALE = 3 * 60  # a run silent this long, whose lock nobody holds, is marked stopped


def age(stamp: str | None) -> float:
    from datetime import datetime, timezone
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds()
    except ValueError:
        return 1e9


def check_runs(dash: "Dashboard", episodes: list[dict], start) -> None:
    """Marks runs that died (PC off, crash) as stopped, and carries out Continue and Start over from the dashboard."""
    from autopilot import alive
    for e in episodes:
        run_id = e.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", run_id):
            continue
        out = Path("out", run_id)
        live = alive.is_held(alive.marker(out))
        if e.get("status") in ("running", "waiting") and not e.get("resume") and not live and age(e.get("updated_at")) > STALE:
            dash.report(run_id, status="stopped", detail="The run on the PC stopped (the PC was off, or it crashed). Tap Continue.",
                        log_append="watcher: no live process for this run; marked stopped")
            continue
        if e.get("resume"):
            if live:
                dash.report(run_id, resume_taken=True, log_append="continue: already running")
                continue
            dash.report(run_id, resume_taken=True, status="running", detail="Continuing on the PC from where it stopped.",
                        log_append="continue: asked on the dashboard")
            ep_file = e.get("episode_file") or ""
            if ep_file and Path(ep_file).exists():
                start([sys.executable, "-m", "autopilot.sitcom.run", "--episode", ep_file, "--out", str(out),
                       "--show", str(show_dir(e.get("series")))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "story", run_id, "--resume"],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def apply_settings(dash: "Dashboard", s: dict) -> bool:
    """A project's name, look or language changed on the dashboard: write it into the show folder's show.json."""
    from autopilot.shows import languages
    from autopilot.shows.show import load
    slug = s.get("slug", "")
    d = Path("series") / slug
    if (s.get("kind") or "series") != "series" or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", slug) or not (d / "bible.md").exists():
        return False
    show = load(d)
    show.name = s.get("name") or show.name
    show.look = s.get("look") or show.look
    if s.get("language") in languages.ALL:
        show.language = s["language"]
    show.save()
    dash._call(f"/api/shows/{slug}", {"settings_taken": True})
    return True


POST_EVERY = 5 * 60  # seconds between looks for videos to upload
IDEAS_WAIT = 30 * 60  # one ideas run per show per half hour, however often the button is pressed


def watch(dash: Dashboard, every: int = 60, sleep=time.sleep, start=subprocess.Popen, once: bool = False):
    """Starts each new show, new story and rerun asked for on the dashboard, in the background."""
    from autopilot import usage
    try:
        sync_shows(dash)
    except Exception:  # a picture that fails to send must not stop the watcher
        pass
    asked: dict[str, float] = {}
    posted = 0.0
    while True:
        for s in (dash._call("/api/shows") or {}).get("shows", []):
            slug = s.get("slug", "")
            if s.get("settings_dirty"):
                apply_settings(dash, s)
            if s.get("ideas_wanted") and s.get("status") == "ready" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", slug) \
                    and time.time() - asked.get(slug, 0) > IDEAS_WAIT:
                asked[slug] = time.time()
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "ideas", slug],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if s.get("season_wanted") and s.get("status") == "ready" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", slug) \
                    and time.time() - asked.get(f"season {slug}", 0) > IDEAS_WAIT:
                asked[f"season {slug}"] = time.time()
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "season", slug],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if s.get("status") == "queued" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", s.get("slug", "")):
                dash._call(f"/api/shows/{s['slug']}", {"status": "building", "detail": "Picked up by the PC."})
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "show", s["slug"]],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dash._call("/api/engine", {"detail": "watching", "usage": usage.today()})
        if time.time() - posted > POST_EVERY and any(Path(".youtube").glob("*.json")):  # a channel is connected on this PC
            posted = time.time()
            Path("out").mkdir(exist_ok=True)
            with Path("out", "youtube.log").open("a", encoding="utf-8") as log:
                start([sys.executable, "-m", "autopilot.youtube", "post"], stdout=log, stderr=subprocess.STDOUT)
        episodes = dash.episodes()
        check_runs(dash, episodes, start)
        for e in episodes:
            if e.get("rerun") and not e.get("episode_file") and e.get("brief"):  # Start over before a script existed
                dash.report(e["id"], rerun_taken=True, status="running", stage="script", detail="Starting over on the PC.",
                            log_append="start over: asked on the dashboard")
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "story", e["id"]],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                continue
            if e.get("status") == "queued" and e.get("brief"):
                dash.report(e["id"], status="running", detail="Picked up by the PC.")
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "story", e["id"]],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                continue
            if not e.get("rerun") or not e.get("episode_file"):
                continue
            base = re.sub(r"-r\d+$", "", e["id"])
            n = 2
            while Path("out", f"{base}-r{n}").exists():
                n += 1
            out = Path("out", f"{base}-r{n}")
            dash.report(e["id"], rerun_taken=True, log_append=f"rerun started as {out.name}")
            out.mkdir(parents=True)
            start([sys.executable, "-m", "autopilot.sitcom.run", "--episode", e["episode_file"], "--out", str(out),
                   "--show", str(show_dir(e.get("series")))],
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if once:
            return
        sleep(every)


if __name__ == "__main__":
    d = Dashboard()
    if not d.on:
        sys.exit("DASHBOARD_URL and DASHBOARD_ENGINE_TOKEN are not set")
    if sys.argv[1:] == ["watch"]:
        import socket
        guard = socket.socket()
        try:  # one watcher per PC: a second copy (autostart plus a manual start) would start every run twice
            guard.bind(("127.0.0.1", 47613))
        except OSError:
            sys.exit("a watcher is already running on this PC")
        watch(d)
    elif len(sys.argv) == 3 and sys.argv[1] == "ideas" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", sys.argv[2]):
        sys.exit(make_ideas(d, sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == "season" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", sys.argv[2]):
        sys.exit(make_season(d, sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == "show" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", sys.argv[2]):
        sys.exit(build_show(d, sys.argv[2]))
    elif len(sys.argv) == 4 and sys.argv[1] == "story" and sys.argv[3] == "--resume" and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", sys.argv[2]):
        sys.exit(story(d, sys.argv[2], resume=True))
    elif len(sys.argv) == 3 and sys.argv[1] == "story" and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", sys.argv[2]):
        sys.exit(story(d, sys.argv[2]))
    else:
        sys.exit(__doc__)
