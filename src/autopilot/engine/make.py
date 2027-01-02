import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from autopilot import choices, claude_cli, ended, parts, trace, usage
from autopilot.pausing import Pause, PauseAsked
from autopilot.voice import FRESH_VOICE
from autopilot.engine.api import Api
from autopilot.engine.saver import S3_KEYS, Saver, fetch_kit
from autopilot.package import slugify
from autopilot.profile import install
from autopilot.engine.api import Failed, annotate

MAX_ATTEMPTS = 3
MAX_AI_CALLS = 12
CALLS_PER_ATTEMPT = 6  # assumed when a run left no metadata.json to count from
STEP = re.compile(r"== \d\d:\d\d:\d\d \(\+ *[\d.]+ min\) (.+)")  # as printed by calllog.step
SIGNAL_EVERY = 60  # seconds; the dashboard warns after 15 minutes without one
VOICE_CACHE = Path("cache") / "voice"  # where the maker keeps recordings (its --cache default)

# a busy store gets up to about a minute to come back; on its own, aws gives up after 3 tries in a few seconds
AWS_PATIENCE = {"AWS_RETRY_MODE": "standard", "AWS_MAX_ATTEMPTS": "8"}


def choose_topic(state: dict, topic_id: int | None, subject: str = "") -> dict | None:
    """The topic asked for, else the next in line (of `subject`, when the day has one)."""
    topics = state["topics"]
    if topic_id is not None:
        return next((t for t in topics if t["id"] == topic_id and t["status"] in ("approved", "proposed")), None)
    # one asked for by hand waits for its own run, on the keys of whoever asked
    topics = [t for t in topics if t.get("make_now_by") is None and subject in ("", t["profile"])]
    approved = [t for t in topics if t["status"] == "approved"]
    if approved:
        return min(approved, key=lambda t: (-t["priority"], t["id"]))
    if state["settings"].get("topic_mode") == "auto":
        proposed = [t for t in topics if t["status"] == "proposed" and t["source"] != "comment"]
        if proposed:
            return max(proposed, key=lambda t: t["score"])
    return None


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


@contextmanager
def _output(report: Callable[[str], None]):
    """A pipe for the video maker's output: every line is still printed, and the name of each step goes to `report`."""
    r, w = os.pipe()

    def read() -> None:
        with open(r, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                print(line, end="", flush=True)
                step = STEP.match(line)
                if step:
                    try:
                        report(step[1])
                    except Exception as e:  # progress is a nicety: a dashboard that is down must not stop the video
                        print(f"Could not report the step: {type(e).__name__}")

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        with open(w, "w", encoding="utf-8") as pipe:
            yield pipe
    finally:
        reader.join()  # so a late step never overwrites the finished video's details


@contextmanager
def _signal(send: Callable[[], None]):
    """Calls `send` at once and then every minute, because one step can take far longer than the dashboard waits before it warns."""
    stop = threading.Event()

    def loop() -> None:
        while True:
            send()
            if stop.wait(SIGNAL_EVERY):
                return

    beat = threading.Thread(target=loop, daemon=True, name="signal")
    beat.start()
    try:
        yield
    finally:
        stop.set()
        beat.join(5)  # a slow dashboard must not hold up the end of the run


def run_maker(topic: dict, notes_file: Path, out: Path, run=subprocess.run, report=lambda step: None,
              kit: Path | None = None) -> tuple[Path | None, int, list[dict]]:
    """`kit`: the package of a run that stopped, to go on from instead of starting over."""
    # shortcut: the learned notes travel inside the topic dict (key "learned_notes"), because the signature has no other way in
    detail = topic.get("detail") or ""
    urls = list(dict.fromkeys(u.rstrip(".,;") for u in re.findall(r"https?://[^\s<>\"]+", detail)))
    # only what a person typed under their own topic goes to the writer: the detail of a suggestion is the AI's reason for it, or a viewer's words
    typed = detail if topic.get("source") == "manual" else ""
    asked = "\n".join(x.strip() for x in (str(topic.get("note") or ""), typed) if x.strip())
    wanted = f"## What the owner asked for in this video (follow it, within the rules above)\n{asked}" if asked else ""
    notes_file.write_text(f"{topic.get('learned_notes', '')}\n\n{wanted}".strip() + "\n", encoding="utf-8")
    cmd = [sys.executable, "-m", "autopilot", "--profile", topic["profile"], "--notes", str(notes_file), "--out", str(out)]
    if kit is not None:
        cmd += ["--from-package", str(kit)]
    for u in urls:
        cmd += ["--url", u]
    cmd += ["--", topic["title"]]
    package = out / slugify(topic["title"])
    calls = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        for name in ("metadata.json", "issues.json"):  # never mistake a previous attempt's files for this one's
            (package / name).unlink(missing_ok=True)
        with _output(report) as pipe:
            code = run(cmd, check=False, stdout=pipe).returncode
        metadata, issues = _read(package / "metadata.json"), _read(package / "issues.json")
        used = metadata["llm_calls"] if metadata else CALLS_PER_ATTEMPT
        calls += used
        if code == 2 or (metadata is None and issues is None):
            return None, calls, [{"check": "run", "detail": f"video maker exit {code}"}]
        issues = issues or []
        script_only = bool(issues) and all(i["check"] not in ("media", "run") for i in issues)
        if not (code == 1 and script_only) or attempt == MAX_ATTEMPTS or calls + used > MAX_AI_CALLS:
            return package, calls, issues
    raise AssertionError("unreachable")


class UploadFailed(RuntimeError):
    def __init__(self, file: str, code: int, files: list[dict]):
        super().__init__(f"upload of {file} failed (aws exit {code})")
        self.file = file
        self.files = files  # every file; key is empty for those that did not upload


def _sub_env(env: Mapping[str, str]) -> dict:
    """The environment for the aws command: credentials go only through it, never on the command line."""
    return {k: env[k] for k in ("PATH", "HOME", "SYSTEMROOT") if k in env} | {
        "AWS_ACCESS_KEY_ID": env["S3_ACCESS_KEY_ID"],
        "AWS_SECRET_ACCESS_KEY": env["S3_SECRET_ACCESS_KEY"],
        "AWS_DEFAULT_REGION": env["S3_REGION"],
        **AWS_PATIENCE,
        "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
        "AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
    }


def watchable(files: list[dict], env: Mapping[str, str]) -> bool:
    """Was the long video made and, where there is a file store, did it get there?"""
    stored = all(env.get(k) for k in S3_KEYS)
    return any(f.get("role") == "long" and (f.get("key") or not stored) for f in files)


def improve_files(package: Path, run=subprocess.run) -> tuple[list[dict], dict | None]:
    """What the Fix scenes page needs from this package, to upload beside it: the kit packed into one file and the folder of
    small pictures; and the offer (plan.json), which goes into the video's metadata. ([], None) when the run saved no kit."""
    folder = package / "improve"
    plan = _read(folder / "plan.json")
    if plan is None:
        return [], None
    code = run(["tar", "-cf", str(package / "improve.tar"), "-C", str(package), "--exclude", "improve/thumbs", "--exclude", "improve/.cache", "improve"],
               check=False).returncode
    if code != 0:
        print(f"Fix scenes kit not packed (tar exit {code}): the page will not offer improvements")
        return [], None
    files = [{"file": "improve.tar", "role": "kit"}]
    if (folder / "thumbs").is_dir():
        files.append({"file": "improve/thumbs", "role": "thumbs", "folder": True})
    return files, plan


def upload(package: Path, outputs: list[dict], video_id: int, env: Mapping[str, str], run=subprocess.run, extra: list[dict] = ()) -> list[dict]:
    files = [*outputs, {"file": "metadata.json", "role": "metadata"}, {"file": "script.json", "role": "script"}, *extra]
    if not all(env.get(k) for k in S3_KEYS):
        return [{**f, "key": ""} for f in files]
    sub_env = _sub_env(env)
    done = []
    for f in files:
        key = f"videos/{video_id}/{f['file']}"
        cmd = ["aws", "s3", "cp", str(package / f["file"]), f"s3://{env['S3_BUCKET']}/{key}",
               "--endpoint-url", env["S3_ENDPOINT"], *(["--recursive", "--only-show-errors"] if f.get("folder") else [])]
        code = run(cmd, env=sub_env, check=False).returncode
        if code != 0:
            rest = [{**g, "key": ""} for g in files[len(done):]]
            raise UploadFailed(f["file"], code, [*done, *rest])
        done.append({**f, "key": key})
    return done


def _plain(metadata: dict | None) -> dict:
    """An earlier run's details without the step it stopped at."""
    return {k: v for k, v in (metadata or {}).items() if k != "progress"}


def _resume(topic: dict) -> dict:
    """What Continue or Redo the voice asked for: {"video": id, "redo": "voice" or ""}. {} for an ordinary run."""
    try:
        asked = json.loads(topic.get("resume") or "{}")
        return asked if isinstance(asked.get("video"), int) else {}
    except (ValueError, AttributeError):
        return {}


@contextmanager
def _environ(values: dict[str, str]):
    """Environment variables for the maker only; an empty value removes one."""
    before = {k: os.environ.get(k) for k in values}

    def put(wanted: dict) -> None:
        for k, v in wanted.items():
            if v:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)

    put(values)
    try:
        yield
    finally:
        put(before)


def make(api: Api, env: Mapping[str, str], topic_id: int | None, run=subprocess.run, now=time.monotonic, subject: str = "") -> str:
    state = api.state()
    install(state.get("subjects") or [])
    topic = choose_topic(state, topic_id, subject)
    if topic is None:
        # one asked for by number was paused, removed or made since; that is not "nothing lined up", which Home warns about
        return "That explainer is not waiting any more" if topic_id is not None else "No topic chosen for this week"
    trace.start(f"t:{topic['id']}")  # the maker, a process of its own, logs to this topic
    # the Claude sign-in here is this run's person's own: it writes only the explainers that person asked for
    person = env.get("DASHBOARD_PERSON", "")
    asked_by = topic.get("asked_by")
    if isinstance(asked_by, str) and asked_by.casefold() == (f"invite:{person}" if person else "").casefold():  # any case, as on the dashboard
        os.environ.pop(choices.NO_CLAUDE, None)
        claude_cli.tidy_key()
    else:
        os.environ[choices.NO_CLAUDE] = "1"
        os.environ.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    resume = _resume(topic)
    prior = {}
    if resume:
        try:
            prior = api.video(resume["video"])
        except Exception as e:  # the video is gone, or the dashboard is older than this engine: an ordinary new run
            print(f"Nothing to go on from ({type(e).__name__}): starting from the beginning")
            resume = {}
    video = api.new_video(topic["id"], topic["profile"], *([resume["video"]] if resume else []))
    ended.take("video", video, topic=topic["id"], began=time.time())
    sub_env = _sub_env(env) if all(env.get(k) for k in S3_KEYS) else None
    started, began = now(), datetime.now(timezone.utc).replace(microsecond=0)

    pause = Pause()

    def count_used() -> None:
        try:
            if (api.used(video, usage.today(since=began)) or {}).get("pause"):
                pause.ask()
        except Exception as e:  # the count is a nicety: it must not stop the video
            print(f"Could not report the free allowance: {type(e).__name__}")

    try:
        with tempfile.TemporaryDirectory() as tmp, _signal(count_used):
            out, kit = Path(tmp) / "out", None
            package_dir = out / slugify(topic["title"])
            if resume and fetch_kit(prior, video, Path(tmp) / "kit", env, sub_env, VOICE_CACHE, run):
                kit = Path(tmp) / "kit"
                if (kit / "voice").is_dir() and resume.get("redo") != "voice":  # a run that stops again still has them all
                    shutil.copytree(kit / "voice", Path(tmp) / "parts" / "voice")
            saver = Saver(api, video, package_dir, Path(tmp) / "parts", env, sub_env, run, prior.get("parts"))

            def report(step: str) -> None:
                saver.step(step)
                api.update_video(video, metadata={"title": topic["title"], "progress": step})

            try:
                with saver, _environ({parts.FOLDER: str(saver.dir), FRESH_VOICE: "1" if kit and resume.get("redo") == "voice" else ""}):
                    package, calls, issues = run_maker(
                        {**topic, "learned_notes": state["settings"].get("learned_notes", "")}, Path(tmp) / "notes.txt", out,
                        pause.run if run is subprocess.run else run, report, kit,
                    )
            except PauseAsked:
                saver.keep()
                api.update_video(video, status="paused", issues=[], parts={**saver.last(), **({"redo": "voice"} if resume.get("redo") == "voice" else {})})  # and its topic with it
                ended.done()
                return f"Video {video} is paused, as its owner asked"
            finally:
                count_used()
            metadata = _read(package / "metadata.json") if package else None
            script = _read(package / "script.json") if package else None
            extra, offer = improve_files(package, run) if metadata else ([], None)
            if offer is not None:
                metadata = {**metadata, "improve": offer}
            try:
                files = upload(package, metadata.get("outputs", []), video, env, run, extra) if metadata else []
            except UploadFailed as e:
                files = e.files
                if e.file in {f["file"] for f in extra}:  # only the Fix scenes kit is missing: the video itself is fine
                    metadata = {k: v for k, v in metadata.items() if k != "improve"}
                    print(f"Fix scenes kit not uploaded ({e.file}): the page will not offer improvements")
                else:
                    issues = [*issues, {"check": "media", "detail": f"upload failed: {e.file}"}]
            status = "needs_attention" if issues else "awaiting_approval"
            if issues:
                saver.keep()
            minutes = (now() - started) / 60
            made = {"metadata": metadata or {}, "script": script or {}, "files": files}
            if resume and not any(f.get("role") == "long" for f in files):  # the earlier run's script and video stay: this one made nothing to replace them
                made = {"metadata": {**_plain(prior.get("metadata")), "title": topic["title"]}, **({"script": script} if script else {})}
            api.update_video(video, slug=slugify(topic["title"]), **made, parts=saver.last(), issues=issues, ai_calls=calls, minutes=minutes,
                             status=status)
        api.set_topic(topic["id"], "failed" if issues else "made")
        ended.done()
    except Exception as e:
        try:
            api.update_video(video, status="needs_attention", issues=[{"check": "run", "detail": f"{type(e).__name__}: {e}"}])
            api.set_topic(topic["id"], "failed")
            ended.done()
        except Exception:  # shortcut: if the dashboard is down too, the original error is the one to show
            pass
        raise
    detail = f"Video {video} ({topic['title']}): {status}, {len(issues)} issues, AI calls: {calls}, {minutes:.1f} min"
    if files and not all(env.get(k) for k in S3_KEYS):
        detail += "; S3 settings missing, files stayed on the runner"
    if not watchable(files, env):
        return Failed(f"{detail}; there is no video to watch")
    if issues:  # finished, and someone has to look at it: not a failed run
        annotate("warning", f"Video {video} is finished, but its checks found something. Its page on the dashboard says what.")
    return detail
