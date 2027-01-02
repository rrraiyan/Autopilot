"""The cloud job behind the Fix scenes page: makes the moving shots and picture changes a person asked for on one video, then
uploads the rebuilt long video beside the original, which is kept, so the change can be undone on the page.

Every paid result is kept between runs in the video's own store (improve-cache.tar), so a second round, a rerun after a failure
or a crash never pays again for what was already made. Whatever happens, the page is told how it ended.

    python -m autopilot.engine improve --video 12
"""
import json
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path

from autopilot import ended, trace
from autopilot.engine.api import Api
from autopilot.engine.make import S3_KEYS, _sub_env
from autopilot.profile import install
from autopilot.engine.api import Failed


def _s3(env: Mapping[str, str], key: str) -> str:
    return f"s3://{env['S3_BUCKET']}/{key}"


class _Round:
    """Every report names the round it is for, so the page never applies a late report to a newer round."""

    def __init__(self, api: Api):
        self.api, self.round = api, None

    def improvement(self, video_id: int) -> dict:
        job = self.api.improvement(video_id)
        self.round = job.get("round")
        return job

    def report_improvement(self, video_id: int, status: str, result: dict) -> None:
        self.api.report_improvement(video_id, status, result, round=self.round)


def _exists(run, env: Mapping[str, str], sub, key: str) -> bool:
    """Whether the store may have this key, so a failed download is told apart from a first round with nothing kept yet.
    Only a plain "not found" (exit 1) counts as no store: any other error is taken as a store that couldn't be read."""
    return run(["aws", "s3", "ls", _s3(env, key), "--endpoint-url", env["S3_ENDPOINT"]], env=sub, check=False).returncode != 1


def improve_video(api: Api, env: Mapping[str, str], video_id: int, run=subprocess.run) -> str:
    api = _Round(api)
    try:
        said = _improve(api, env, video_id, run)
        ended.done()
        return said
    except Exception as e:  # the page must never wait for a job that died
        try:
            api.report_improvement(video_id, "failed", {"note": f"it stopped before it finished ({type(e).__name__})"})
            ended.done()
        except Exception:  # the job's last step tries again
            pass
        raise


def _improve(api: Api, env: Mapping[str, str], video_id: int, run) -> str:
    job = api.improvement(video_id)
    asks = (job.get("asks") or {}).get("shots") or []
    if not asks:
        api.report_improvement(video_id, "failed", {"note": "nothing was asked"})
        return Failed(f"Video {video_id}: nothing to improve")
    if not all(env.get(k) for k in S3_KEYS):
        api.report_improvement(video_id, "failed", {"note": "the file store (S3) is not set up, so the video can't be rebuilt"})
        return Failed(f"Video {video_id}: no file store")
    kit = next((f for f in job.get("files", []) if f.get("role") == "kit" and f.get("key")), None)
    if kit is None:
        api.report_improvement(video_id, "failed", {"note": "this video was made before improvements were possible"})
        return Failed(f"Video {video_id}: no kit")
    trace.start(f"t:{job['topic_id']}")  # every paid call is logged, with its cost, on this explainer
    ended.take("improve", video_id, round=job.get("round"), began=time.time())
    api.report_improvement(video_id, "running", {})
    sub, cache_key = _sub_env(env), f"videos/{video_id}/improve-cache.tar"

    def aws(*args: str) -> bool:
        return run(["aws", "s3", "cp", *args, "--endpoint-url", env["S3_ENDPOINT"], "--only-show-errors"], env=sub, check=False).returncode == 0

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cache = tmp / "cache"
        cache.mkdir()
        if not aws(_s3(env, kit["key"]), str(tmp / "improve.tar")) or run(["tar", "-xf", str(tmp / "improve.tar"), "-C", str(tmp)], check=False).returncode != 0:
            api.report_improvement(video_id, "failed", {"note": "the saved video could not be read back"})
            return Failed(f"Video {video_id}: kit download failed")
        kept = job.get("kept") or []
        # what earlier rounds made: nothing is paid for twice. If the store exists but can't be read, or the page priced
        # parts as already made and there is no store, stop here: going on would pay again for what the page called free,
        # and saving afterwards would replace the store that holds them.
        got = aws(_s3(env, cache_key), str(tmp / "cache.tar"))
        if got and run(["tar", "-xf", str(tmp / "cache.tar"), "-C", str(cache)], check=False).returncode != 0:
            got = False
        if not got and (kept or _exists(run, env, sub, cache_key)):
            api.report_improvement(video_id, "failed", {"note": "the results of earlier rounds could not be read back, so nothing was made and nothing was paid; try again"})
            return Failed(f"Video {video_id}: earlier results unreadable")
        uploads = {}  # the owner's own pictures and clips, by the key they were uploaded under: only this video's
        for n, key in enumerate(sorted({(a.get("swap") or {}).get("key") or "" for a in asks} - {""})):
            here = tmp / "uploads" / f"{n}{Path(key).suffix.lower()}"
            here.parent.mkdir(exist_ok=True)
            if re.fullmatch(rf"videos/{video_id}/own/[a-z0-9-]+\.[a-z0-9]+", key) and aws(_s3(env, key), str(here)):
                uploads[key] = str(here)
        (tmp / "asks.json").write_text(json.dumps({"shots": asks, "kept": kept, "uploads": uploads, "room": job.get("credits_room") or 5000}), encoding="utf-8")
        out = tmp / "out"
        cmd = [sys.executable, "-m", "autopilot.improve", "--kit", str(tmp / "improve"), "--asks", str(tmp / "asks.json"), "--out", str(out), "--cache", str(cache)]
        if job.get("profile"):
            install(job.get("subjects") or [])
            cmd += ["--profile", job["profile"]]
        saved = False
        try:
            run(cmd, check=False)
        finally:  # kept even when the step failed halfway: what was paid for is reused next time
            saved = run(["tar", "-cf", str(tmp / "cache.tar"), "-C", str(cache), "."], check=False).returncode == 0 and aws(str(tmp / "cache.tar"), _s3(env, cache_key))
            if not saved:
                print("The paid results could not be kept for the next round")
        try:
            result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            api.report_improvement(video_id, "failed", {"note": "the improvement step stopped before it finished", "cache_key": cache_key, "cache_saved": saved})
            return Failed(f"Video {video_id}: improvement failed")
        if result.get("failed"):  # stopped before any paid call
            api.report_improvement(video_id, "failed", {"note": result["failed"], "lost": result.get("lost", []), "cache_key": cache_key, "cache_saved": saved})
            return Failed(f"Video {video_id}: {result['failed']}")
        result["cache_key"], result["cache_saved"] = cache_key, saved  # not saved: the page must not call these parts free next time
        if not result.get("video"):
            api.report_improvement(video_id, "done", result)
            return f"Video {video_id}: no shot could be improved; the video is unchanged"
        key = f"videos/{video_id}/improved-{job.get('round', 1)}.mp4"
        if not aws(str(out / result["video"]), _s3(env, key)):
            api.report_improvement(video_id, "failed", {**result, "note": "the new video could not be uploaded"})
            return Failed(f"Video {video_id}: upload failed")
        thumbs = {}  # a small picture of every changed scene; one that is missing only means the page shows none
        for i in result.pop("thumbs", None) or []:
            small = f"videos/{video_id}/improve/new/{job.get('round', 1)}-{i}.jpg"
            if aws(str(out / "thumbs" / f"{i}.jpg"), _s3(env, small)):
                thumbs[str(i)] = small
        api.report_improvement(video_id, "done", {**result, "key": key, "thumbs": thumbs})
    return f"Video {video_id}: {len(result.get('changed', []))} of {len(asks)} shots improved"
