"""The cloud job behind Improve shots: it always tells the page how it ended, keeps paid results for the next round, and never
replaces the video unless the rebuilt one exists."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from autopilot.engine import improve as job

ENV = {"S3_ENDPOINT": "https://s3.example", "S3_BUCKET": "b", "S3_REGION": "auto", "S3_ACCESS_KEY_ID": "id", "S3_SECRET_ACCESS_KEY": "secret", "PATH": "/bin"}


class FakeApi:
    def __init__(self, asked):
        self.asked, self.reports = asked, []

    def improvement(self, video_id):
        if isinstance(self.asked, Exception):
            raise self.asked
        return self.asked

    def report_improvement(self, video_id, status, result, round=None):
        self.reports.append((status, result))
        self.rounds = getattr(self, "rounds", []) + [round]


ASKED = {"topic_id": 7, "profile": "history", "round": 2, "asks": {"shots": [{"i": 0, "move": True, "change": ""}]},
         "files": [{"file": "improve.tar", "role": "kit", "key": "videos/5/improve.tar"}]}


def runner(made=True, cache_exists=False, cache_reads=False, cache_saves=True):
    seen = []

    def run(cmd, env=None, check=False):
        seen.append(cmd)
        if cmd[:3] == ["aws", "s3", "ls"]:
            return SimpleNamespace(returncode=0 if cache_exists else 1)
        if cmd[:3] == ["aws", "s3", "cp"] and cmd[3].startswith("s3://") and cmd[3].endswith("improve-cache.tar"):
            return SimpleNamespace(returncode=0 if cache_reads else 1)  # none yet: the first round
        if cmd[:3] == ["aws", "s3", "cp"] and cmd[4].endswith("improve-cache.tar"):
            return SimpleNamespace(returncode=0 if cache_saves else 1)
        if "autopilot.improve" in cmd:
            run.asks = json.loads(Path(cmd[cmd.index("--asks") + 1]).read_text())
            out = Path(cmd[cmd.index("--out") + 1])
            out.mkdir(parents=True, exist_ok=True)
            if made:
                (out / "video.mp4").write_bytes(b"v")
            (out / "result.json").write_text(json.dumps({"changed": [0] if made else [], "shots": [], "video": "video.mp4" if made else ""}))
        return SimpleNamespace(returncode=0)
    return run, seen


def test_a_finished_round_uploads_the_new_video_and_keeps_the_paid_results():
    api = FakeApi(ASKED)
    run, seen = runner()
    job.improve_video(api, ENV, 5, run)
    assert [s for s, _ in api.reports] == ["running", "done"]
    done = api.reports[-1][1]
    assert done["key"] == "videos/5/improved-2.mp4" and done["cache_key"] == "videos/5/improve-cache.tar"
    maker = next(c for c in seen if "autopilot.improve" in c)
    assert "--cache" in maker and "--profile" in maker
    assert any(c[:3] == ["aws", "s3", "cp"] and c[4] == "s3://b/videos/5/improve-cache.tar" for c in seen)  # the cache went back up
    assert all("secret" not in " ".join(map(str, c)) for c in seen)  # credentials never on a command line


def test_nothing_made_leaves_the_video_alone():
    api = FakeApi(ASKED)
    job.improve_video(api, ENV, 5, runner(made=False)[0])
    assert api.reports[-1][0] == "done" and "key" not in api.reports[-1][1]


def test_a_job_that_dies_still_tells_the_page():
    api = FakeApi(RuntimeError("dashboard down"))
    with pytest.raises(RuntimeError):
        job.improve_video(api, ENV, 5, runner()[0])
    assert api.reports and api.reports[-1][0] == "failed"


def test_without_a_file_store_it_says_so():
    api = FakeApi(ASKED)
    job.improve_video(api, {}, 5, runner()[0])
    assert api.reports == [("failed", {"note": "the file store (S3) is not set up, so the video can't be rebuilt"})]


def paid(seen):
    return [c for c in seen if "autopilot.improve" in c]


def cache_upload(seen):
    return [c for c in seen if c[:3] == ["aws", "s3", "cp"] and c[4].endswith("improve-cache.tar")]


def test_every_report_names_its_round():
    api = FakeApi(ASKED)
    job.improve_video(api, ENV, 5, runner()[0])
    assert api.rounds == [2, 2]


def test_a_store_that_exists_but_cannot_be_read_stops_before_paying_and_is_not_replaced():
    api = FakeApi(ASKED)
    run, seen = runner(cache_exists=True)
    job.improve_video(api, ENV, 5, run)
    assert api.reports[-1][0] == "failed" and "nothing was paid" in api.reports[-1][1]["note"]
    assert not paid(seen) and not cache_upload(seen)


def test_parts_priced_as_kept_with_no_store_stop_before_paying():
    api = FakeApi({**ASKED, "kept": [{"i": 0, "move": True, "change": ""}]})
    run, seen = runner()
    job.improve_video(api, ENV, 5, run)
    assert api.reports[-1][0] == "failed" and not paid(seen) and not cache_upload(seen)


def test_kept_parts_go_to_the_maker_with_the_asks():
    api = FakeApi({**ASKED, "kept": [{"i": 0, "move": True, "change": ""}]})
    run, seen = runner(cache_exists=True, cache_reads=True)
    job.improve_video(api, ENV, 5, run)
    assert api.reports[-1][0] == "done" and api.reports[-1][1]["cache_saved"] is True
    assert run.asks["kept"] == [{"i": 0, "move": True, "change": ""}]


def test_a_store_that_could_not_be_saved_is_reported():
    api = FakeApi(ASKED)
    job.improve_video(api, ENV, 5, runner(cache_saves=False)[0])
    assert api.reports[-1][0] == "done" and api.reports[-1][1]["cache_saved"] is False


def test_the_maker_stopping_before_paying_is_reported_as_failed():
    api = FakeApi(ASKED)
    base, seen = runner()

    def run(cmd, env=None, check=False):
        r = base(cmd, env, check)
        if "autopilot.improve" in cmd:
            out = Path(cmd[cmd.index("--out") + 1])
            (out / "result.json").write_text(json.dumps({"failed": "parts made in an earlier round were not found", "shots": [], "video": ""}))
        return r
    job.improve_video(api, ENV, 5, run)
    assert api.reports[-1] == ("failed", {"note": "parts made in an earlier round were not found", "lost": [], "cache_key": "videos/5/improve-cache.tar", "cache_saved": True})


def test_a_store_that_cannot_be_listed_counts_as_unreadable():
    api = FakeApi(ASKED)
    base, seen = runner()

    def run(cmd, env=None, check=False):
        if cmd[:3] == ["aws", "s3", "ls"]:
            seen.append(cmd)
            return SimpleNamespace(returncode=255)  # a network error, not "not found"
        return base(cmd, env, check)
    job.improve_video(api, ENV, 5, run)
    assert api.reports[-1][0] == "failed" and not paid(seen) and not cache_upload(seen)


def test_uploads_are_fetched_only_from_this_videos_own_folder_and_new_scenes_get_small_pictures():
    swaps = [{"kind": "own", "key": "videos/5/own/3-ab12.jpg", "credit": "me"}, {"kind": "own", "key": "videos/6/own/3-ab12.jpg", "credit": "x"},
             {"kind": "own", "key": "videos/5/own/../../secret", "credit": "x"}]
    api = FakeApi({**ASKED, "credits_room": 900, "asks": {"shots": [{"i": n, "move": False, "change": "", "swap": s} for n, s in enumerate(swaps)]}})
    base, seen = runner()

    def run(cmd, env=None, check=False):
        r = base(cmd, env, check)
        if "autopilot.improve" in cmd:
            out = Path(cmd[cmd.index("--out") + 1])
            (out / "result.json").write_text(json.dumps({"changed": [0], "shots": [], "video": "video.mp4", "thumbs": [0]}))
        return r
    run.asks = None
    job.improve_video(api, ENV, 5, run)
    fetched = [c[3] for c in seen if c[:3] == ["aws", "s3", "cp"] and "/own/" in c[3]]
    assert fetched == ["s3://b/videos/5/own/3-ab12.jpg"]
    assert base.asks["room"] == 900 and list(base.asks["uploads"]) == ["videos/5/own/3-ab12.jpg"]
    assert api.reports[-1][1]["thumbs"] == {"0": "videos/5/improve/new/2-0.jpg"}
