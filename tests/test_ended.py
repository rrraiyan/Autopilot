"""No cloud run ends without its page knowing why: a dashboard that goes away, a cancel, a timeout, a crash, a failed setup."""
import io
import json
import time
import threading
import urllib.error

import httpx
import pytest

from autopilot import ended
from autopilot.engine.api import Api
from autopilot.sitcom import cloud
from autopilot.sitcom.dashboard import WAITS, Dashboard, NoAnswer
from test_shows_cloud import FakeDash, ago, engine, world  # noqa: F401


class Site:
    """A dashboard behind the real client: episodes as the engine sees them, and minutes in which nothing answers."""

    def __init__(self, *episodes):
        self.inner, self.down, self.down_after_start, self.asked = FakeDash(episodes), 0, 0, 0

    def __call__(self, req, timeout):
        self.asked += 1
        if self.down:
            self.down -= threading.current_thread() is threading.main_thread()  # the heartbeat may ask at any moment; only the run's own tries count
            raise urllib.error.HTTPError(req.full_url, 503, "no", {}, None)
        path, body = "/" + req.full_url.split("/", 3)[3], json.loads(req.data) if req.data else None
        if path.startswith("/api/episodes/") and body is not None:
            answer = self.inner.report(path.rsplit("/", 1)[1], **body)
            if body.get("detail") == "Picked up by the cloud." and self.down_after_start:
                self.down, self.down_after_start = self.down_after_start, 0
        else:
            answer = self.inner._call(path, body)
        return io.BytesIO(json.dumps(answer).encode())


@pytest.fixture
def job(tmp_path, monkeypatch):
    """The environment of a job on GitHub."""
    (tmp_path / "runner").mkdir()
    for k, v in {"RUNNER_TEMP": str(tmp_path / "runner"), "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "77"}.items():
        monkeypatch.setenv(k, v)
    for k in ("TOPIC_ID", "IMPROVE_VIDEO", "ENGINE_RAN"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path / "runner" / "at-work.json"


def dash(site, slept=None):
    return Dashboard("https://dash.example", "tok", opener=site, patient=True, sleep=(slept if slept is not None else []).append)


STORY = {"id": "story-1", "status": "queued", "brief": "It is payday."}


def test_a_dashboard_that_goes_away_after_started_no_longer_ends_the_episode(world, job, monkeypatch, capsys):  # noqa: F811
    """What happened on 2 January 2027: the cloud said "started", the dashboard was gone for a few seconds, and the run ended in silence."""
    site, slept = Site(STORY), []
    site.down_after_start = 3
    monkeypatch.setattr(cloud.pc, "story", lambda d, run_id, **k: 0 if d._call(f"/api/episodes/{run_id}")["brief"] else 1)
    monkeypatch.setattr(cloud.Engine, "_deliver", lambda self, run_id: self.dash.report(run_id, status="awaiting_approval"))
    assert engine(world, dash(site, slept)).main() == 0
    assert site.inner.eps["story-1"]["status"] == "awaiting_approval" and slept == list(WAITS[:3])
    assert "did not answer (HTTP 503); trying again in 2 s" in capsys.readouterr().out
    assert any("did not answer 3 time(s) (HTTP 503)" in f.get("log_append", "") for _, f in site.inner.reports)
    assert not job.exists()


def test_a_dashboard_that_stays_away_pauses_the_episode_and_says_so_when_it_is_back(world, job):  # noqa: F811
    site = Site(STORY)
    site.down_after_start = 14  # longer than one patient call, shorter than the last try at the end
    e = engine(world, dash(site))
    assert e.main() == 1
    told = site.inner.eps["story-1"]
    assert told["status"] == "waiting" and "HTTP 503" in told["detail"] and "continues by itself" in told["detail"]
    assert cloud.waiting_work(site.inner)[1], "the next cloud check takes it up again"


def test_what_could_not_be_told_at_all_is_told_by_the_last_step(world, job, monkeypatch):  # noqa: F811
    site = Site(STORY)
    site.down_after_start = 10_000
    assert engine(world, dash(site)).main() == 1
    assert site.inner.eps["story-1"]["status"] == "running" and json.loads(job.read_text())["kind"] == "unsent"
    site.down = 0
    monkeypatch.setenv("JOB_STATUS", "failure")
    monkeypatch.setenv("ENGINE_RAN", "true")
    assert ended.main(["shows"], dash(site), save=lambda run_id: None) == 0
    assert site.inner.eps["story-1"]["status"] == "waiting" and not job.exists()


@pytest.mark.parametrize("status, minutes, words", [("cancelled", 20, "cancelled before it was finished"), ("cancelled", 344, "ran out of the time"), ("failure", 20, "broke off")])
def test_a_killed_episode_gets_its_reason_its_files_and_a_way_on(job, monkeypatch, status, minutes, words):
    site, saved = Site({**STORY, "status": "running"}), []
    ended.take("episode", "story-1", began=time.time() - minutes * 60)
    monkeypatch.setenv("JOB_STATUS", status)
    monkeypatch.setenv("JOB_MINUTES", "345")
    assert ended.main(["shows"], dash(site), save=saved.append) == 0
    told = site.inner.eps["story-1"]
    assert told["status"] == "stopped" and words in told["detail"] and "Continue" in told["detail"] and saved == ["story-1"]
    log = next(b for p, b in site.inner.calls if p == "/api/log")
    assert log["ref"] == "e:story-1" and words in log["entries"][0]["note"] and log["entries"][0]["error"] == "https://github.com/o/r/actions/runs/77"
    assert not job.exists()


def test_an_episode_that_said_how_it_ended_is_left_alone(job, monkeypatch):
    site = Site({**STORY, "status": "awaiting_approval"})
    ended.take("episode", "story-1")
    assert ended.main(["shows"], dash(site), save=lambda run_id: 1 / 0) == 0  # files that can't be saved don't matter to the reason
    assert site.inner.eps["story-1"]["status"] == "awaiting_approval"


def test_a_job_that_could_not_get_ready_says_so_on_what_waits(job, monkeypatch):
    site = Site(STORY, {"id": "done-1", "status": "approved"})
    monkeypatch.setenv("JOB_STATUS", "failure")
    monkeypatch.setenv("ENGINE_RAN", "false")
    assert ended.main(["shows"], dash(site)) == 0
    assert "could not get ready" in site.inner.eps["story-1"]["detail"] and site.inner.eps["story-1"]["status"] == "queued"
    assert [r[0] for r in site.inner.reports] == ["story-1"]


class Calls:
    """Notes what the closing step sends for an explainer."""

    def __init__(self, status="making"):
        self.status, self.sent = status, {}

    def __call__(self, req, timeout):
        path = "/" + req.full_url.split("/", 3)[3]
        if req.data:
            self.sent[path] = json.loads(req.data)
        return io.BytesIO(json.dumps({"status": self.status}).encode())


def test_a_killed_explainer_gets_its_reason_too(job, monkeypatch):
    calls = Calls()
    ended.take("video", 9, topic=4, began=time.time())
    monkeypatch.setenv("JOB_STATUS", "cancelled")
    assert ended.main(["explainer"], dash(calls)) == 0
    assert calls.sent["/api/videos/9"] == {"status": "needs_attention", "issues": [{"check": "run", "detail": "The cloud run was cancelled before it was finished."}]}
    assert calls.sent["/api/topics/4"] == {"status": "failed"} and calls.sent["/api/log"]["ref"] == "t:4"


def test_a_killed_scene_fix_and_an_explainer_that_never_started(job, monkeypatch):
    calls = Calls()
    ended.take("improve", 9, round=2)
    monkeypatch.setenv("JOB_STATUS", "failure")
    assert ended.main(["explainer"], dash(calls)) == 0
    assert calls.sent["/api/improve/9"]["status"] == "failed" and calls.sent["/api/improve/9"]["round"] == 2
    calls = Calls()
    monkeypatch.setenv("TOPIC_ID", "4")
    assert ended.main(["explainer"], dash(calls)) == 0
    assert calls.sent["/api/topics/4"] == {"status": "failed"} and "could not get ready" in calls.sent["/api/log"]["entries"][0]["note"]


def test_a_finished_explainer_is_not_touched(job):
    calls = Calls("approved")
    ended.take("video", 9, topic=4)
    assert ended.main(["explainer"], dash(calls)) == 0 and calls.sent == {}


def test_nothing_is_written_down_outside_the_cloud(tmp_path, monkeypatch):
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    monkeypatch.chdir(tmp_path)
    ended.take("episode", "x")
    ended.done()
    assert not list(tmp_path.iterdir())


def test_an_episode_that_ends_without_a_word_shows_the_last_lines_of_its_log(world, job):  # noqa: F811
    d = FakeDash([{"id": "story-1", "status": "stopped", "resume": 1, "episode_file": "out/story-1/episode.json"}])
    stored = world / "bucket/shows/out/story-1"
    stored.mkdir(parents=True)
    (stored / "episode.json").write_text("{}", encoding="utf-8")

    def act(path, out):
        (out / "run.log").write_text("MemoryError in scene 4", encoding="utf-8")
        return 1
    engine(world, d, act=act).main()
    assert d.eps["story-1"]["status"] == "failed" and any("MemoryError in scene 4" in f.get("log_append", "") for _, f in d.reports)


def test_storage_that_is_down_is_said_on_the_page(world, job):  # noqa: F811
    d = FakeDash([STORY])
    e = engine(world, d)
    real = e.storage.fetch
    e.storage.fetch = lambda key, dest: real(key, dest) if "out/" not in key else (_ for _ in ()).throw(cloud.StorageError("storage cp failed (exit 1)"))
    with pytest.raises(cloud.StorageError):
        e.main()
    assert d.eps["story-1"]["status"] == "stopped" and "file storage" in d.eps["story-1"]["detail"]


def test_a_refusal_is_not_asked_again_and_a_pc_run_never_waits():
    slept = []

    def refuse(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 400, "no", {}, None)
    d = dash(refuse, slept)
    assert d.report("x", status="running") is None and slept == [] and d.unsent == {}
    gone = Dashboard("https://dash.example", "tok", opener=lambda *a, **k: (_ for _ in ()).throw(OSError("offline")), sleep=slept.append)
    assert gone.report("x", status="running") is None and slept == [] and gone.unsent == {}


def test_no_answer_is_never_taken_for_nothing_to_do(world):  # noqa: F811
    d = FakeDash([STORY])
    d._call = lambda path, body=None, timeout=15: None
    with pytest.raises(NoAnswer):
        cloud.waiting_work(d)


def web(answers):
    it = iter(answers)

    def handler(request):
        a = next(it)
        if isinstance(a, Exception):
            raise a
        return a
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_an_explainer_waits_for_the_dashboard_too():
    slept = []
    api = Api("https://d", "t", web([httpx.Response(503), httpx.ReadTimeout("x"), httpx.Response(200, json={"ok": 1})]), waits=(1, 2), sleep=slept.append)
    api.update_video(3, status="making")
    assert slept == [1, 2]


def test_a_new_video_is_never_asked_for_twice():
    api = Api("https://d", "t", web([httpx.Response(503)]), waits=(1, 2), sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="503"):
        api.new_video(1, "p")
    api = Api("https://d", "t", web([httpx.ConnectError("x"), httpx.Response(200, json={"id": 5})]), waits=(1,), sleep=lambda s: None)
    assert api.new_video(1, "p") == 5


def test_both_cloud_jobs_end_with_the_step_that_says_how_it_ended():
    import yaml
    from pathlib import Path
    for name, job_name, what in (("shows-engine", "shows", "shows"), ("engine-make", "make", "explainer")):
        job = yaml.safe_load((Path(__file__).parents[1] / f".github/workflows/{name}.yml").read_text(encoding="utf-8"))["jobs"][job_name]
        last = job["steps"][-1]
        assert last["run"].endswith(f"autopilot.ended {what}") and last["if"].startswith("always()") and int(last["env"]["JOB_MINUTES"]) == job["timeout-minutes"]
        assert any(s.get("id") == "work" for s in job["steps"]) and job["steps"][0]["uses"].startswith("actions/checkout")


def test_a_new_explainer_request_never_pushes_out_one_that_waits():
    """The dashboard forgets a request once GitHub takes it, so a waiting run that GitHub cancels would be lost without a word."""
    import yaml
    from pathlib import Path
    job = yaml.safe_load((Path(__file__).parents[1] / ".github/workflows/engine-make.yml").read_text(encoding="utf-8"))["jobs"]["make"]
    assert job["concurrency"]["queue"] == "max" and job["concurrency"]["cancel-in-progress"] is False  # GitHub refuses max with true


def test_without_a_dashboard_it_ends_at_once(tmp_path, monkeypatch, capsys):
    from autopilot.sitcom.dashboard import Dashboard
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    ended.take("episode", "e1")
    assert ended.main(["shows"], dash=Dashboard("", "", patient=True)) == 0
    assert "no dashboard is connected" in capsys.readouterr().out
