"""Every cloud run says how it ended, also one that was cancelled, ran out of time or broke before it could say so itself.

The engine writes down what it is working on (`take`) and crosses it off when the dashboard knows how it went (`done`). The
last step of each cloud job runs this file whatever happened before it. Anything still written down ended without a word, so
its page gets the reason, and a Continue that works at once.

    python3 -m autopilot.ended shows       # the last step of shows-engine.yml
    python3 -m autopilot.ended explainer   # the last step of engine-make.yml

Standard library only: it also has to work when the installation itself failed. The log is public, so it prints no titles.
"""
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

LAST_RESORT = 600  # seconds the closing step keeps trying a dashboard that doesn't answer
CONTINUE = "Press Continue to go on from where it stopped."


def _file() -> Path | None:
    """In the job's own temporary folder, which GitHub empties between runs. Nothing is written down outside the cloud."""
    return Path(os.environ["RUNNER_TEMP"]) / "at-work.json" if os.environ.get("RUNNER_TEMP") else None


def take(kind: str, name, **more) -> None:
    """kind: episode, show, video (an explainer) or improve (its scene fixes)."""
    if f := _file():
        f.write_text(json.dumps({"kind": kind, "name": str(name), **more}), encoding="utf-8")


def done(unsent: dict | None = None) -> None:
    """The work is over. `unsent`: what the dashboard could not be told, for the closing step to try again."""
    if f := _file():
        if unsent:
            f.write_text(json.dumps({"kind": "unsent", "name": "", "reports": unsent}), encoding="utf-8")
        else:
            f.unlink(missing_ok=True)


def run_url() -> str:
    e = os.environ
    return f"{e['GITHUB_SERVER_URL']}/{e['GITHUB_REPOSITORY']}/actions/runs/{e['GITHUB_RUN_ID']}" if e.get("GITHUB_RUN_ID") and e.get("GITHUB_REPOSITORY") and e.get("GITHUB_SERVER_URL") else ""


def reason(job: str, minutes: float, limit: float) -> str:
    """Why a run ended without a word, from what GitHub says about its job."""
    if job == "cancelled":
        return "It ran out of the time GitHub gives one run." if limit and minutes >= limit - 5 else "The cloud run was cancelled before it was finished."
    return "The cloud run broke off before it could say why. GitHub's own log of the run has the last lines."


def _note(dash, ref: str, text: str) -> None:
    dash._call("/api/log", {"ref": ref, "entries": [{"uid": uuid.uuid4().hex, "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                                                     "kind": "note", "step": "", "task": "", "note": text, "ok": False, "error": run_url()}]})


def _ended(dash, work: dict, why: str) -> bool:
    """Tells the page of a piece of work. False when the dashboard could not be told."""
    kind, name = work["kind"], work["name"]
    if kind == "unsent":
        return all([dash.report(k, **v) is not None for k, v in work["reports"].items()])
    if kind == "episode":
        now = dash._call(f"/api/episodes/{name}")
        if now is None:
            return False
        if now.get("status") != "running":  # it did say how it ended
            return True
        _note(dash, f"e:{name}", why)
        return dash.report(name, status="stopped", detail=f"{why} {CONTINUE}", log_append=f"cloud: {why} {run_url()}") is not None
    if kind == "show":
        _note(dash, f"s:{name}", why)
        return dash._call(f"/api/shows/{name}", {"detail": f"{why} It is tried again at the cloud's next check."}) is not None
    if kind == "improve":
        return dash._call(f"/api/improve/{name}", {"status": "failed", "result": {"note": why}, **({"round": work["round"]} if work.get("round") else {})}) is not None
    now = dash._call(f"/api/videos/{name}")
    if now is None:
        return False
    if now.get("status", "making") != "making":
        return True
    _note(dash, f"t:{work['topic']}", why)
    told = dash._call(f"/api/videos/{name}", {"status": "needs_attention", "issues": [{"check": "run", "detail": why}]})
    return dash._call(f"/api/topics/{work['topic']}", {"status": "failed"}) is not None and told is not None


def _not_started(dash, which: str) -> None:
    """The job ended before the engine took anything up: a step before it failed. What waits says so on its page."""
    why = "The cloud could not get ready for this run."
    if which == "explainer":
        if topic := os.environ.get("TOPIC_ID", ""):
            _note(dash, f"t:{topic}", why)
            dash._call(f"/api/topics/{topic}", {"status": "failed"})
        if video := os.environ.get("IMPROVE_VIDEO", ""):
            dash._call(f"/api/improve/{video}", {"status": "failed", "result": {"note": why}})
        return
    for e in (dash._call("/api/episodes") or {}).get("episodes", []):
        if e.get("status") == "queued" or e.get("resume") or e.get("rerun"):
            _note(dash, f"e:{e['id']}", why)
            dash.report(e["id"], detail=f"{why} It is tried again at the cloud's next check.", log_append=f"cloud: {why} {run_url()}")


def main(argv: list[str], dash=None, save=None) -> int:
    if argv not in (["shows"], ["explainer"]):
        print(__doc__)
        return 2
    if dash is None:
        from autopilot.sitcom.dashboard import Dashboard
        dash = Dashboard(patient=True)
    if not getattr(dash, "on", True):
        print("cloud: no dashboard is connected, so there is nobody to tell")
        return 0
    env, f = os.environ, _file()
    work = json.loads(f.read_text(encoding="utf-8")) if f and f.exists() else None
    if work is None:
        if env.get("JOB_STATUS") == "failure" and env.get("ENGINE_RAN") != "true":
            _not_started(dash, argv[0])
        print("cloud: nothing was left without an ending")
        return 0
    if work["kind"] == "episode":
        try:
            (save or _save)(work["name"])  # what was made since the last save, so Continue doesn't make it again
        except Exception as e:
            print(f"cloud: the last files could not be saved ({type(e).__name__})")
    began = float(work.get("began") or 0)
    why = reason(env.get("JOB_STATUS", ""), (time.time() - began) / 60 if began else 0, float(env.get("JOB_MINUTES") or 0))
    end = time.monotonic() + LAST_RESORT
    while not (told := _ended(dash, work, why)) and time.monotonic() < end:
        dash.rested()
    if told:
        f.unlink(missing_ok=True)
    print("cloud: work that ended without a word now has its reason on the dashboard" if told else "cloud: the dashboard could not be told how a piece of work ended")
    return 0 if told else 1


def _save(run_id: str) -> None:
    from autopilot.sitcom.cloud import Storage
    storage = Storage()
    if storage.on:
        storage.save(Path("out", run_id), f"shows/out/{run_id}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
