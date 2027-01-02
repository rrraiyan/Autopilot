"""Pause, pressed on the dashboard while a run is at work."""
import json
import sys
import threading
import time
from pathlib import Path

import pytest

from autopilot.pausing import Pause, PauseAsked

LONG = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); print('begun', flush=True); time.sleep(60)"


def test_a_program_that_ends_by_itself_gives_its_code():
    assert Pause().run([sys.executable, "-c", "raise SystemExit(3)"]).returncode == 3


@pytest.mark.skipif(sys.platform == "win32", reason="the cloud runs on Linux")
def test_pause_ends_the_program_and_all_it_started(tmp_path):
    pause, t0 = Pause(), time.monotonic()
    threading.Timer(1, pause.ask).start()
    with (tmp_path / "log").open("w") as log, pytest.raises(PauseAsked):
        pause.run([sys.executable, "-c", LONG], stdout=log)
    assert time.monotonic() - t0 < 15 and (tmp_path / "log").read_text() == "begun\n"
    with pytest.raises(PauseAsked):  # and nothing new is started
        pause.run([sys.executable, "-c", "print(1)"])


def test_pause_ends_a_wait():
    pause = Pause()
    threading.Timer(0.2, pause.ask).start()
    with pytest.raises(PauseAsked):
        pause.sleep(30)


def test_time_running_out_still_ends_a_program():
    import subprocess
    with pytest.raises(subprocess.TimeoutExpired):
        Pause().run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)


def test_the_cloud_pauses_one_episode_makes_the_next_and_resumes_the_first(tmp_path, monkeypatch):
    from autopilot.sitcom import cloud
    from test_shows_cloud import FakeDash, engine
    monkeypatch.chdir(tmp_path)
    episodes = tmp_path / "series" / "bangla-comedy" / "episodes"
    episodes.mkdir(parents=True)
    (episodes / "ep01.json").write_text('{"title": "T"}', encoding="utf-8")
    ep = {"status": "waiting", "episode_file": "series/bangla-comedy/episodes/ep01.json"}
    dash, clock, turns = FakeDash([{"id": "first", **ep}, {"id": "second", **ep}]), cloud.Clock(), []

    def act(path, out):
        turns.append(out.name)
        if turns == ["first"]:
            clock.pause.ask()
            clock.sleep(300)
        if turns == ["first", "second"]:
            assert dash.eps["first"]["status"] == "paused" and not clock.pause.asked
            dash.eps["first"]["status"] = "waiting"  # Resume, while the second is made
        (out / "episode.mp4").write_bytes(b"mp4")
        return 0

    e = engine(tmp_path, dash, act=act, clock=clock)
    assert e.main() == 0
    assert turns == ["first", "second", "first"] and dash.eps["first"]["status"] == "awaiting_approval"
    assert "shows/out/first" in e.storage.saved


def test_a_paused_episode_is_no_work_for_the_timed_checks():
    from autopilot.sitcom import cloud
    from test_shows_cloud import FakeDash, ago
    dash = FakeDash([{"id": "a", "status": "paused", "resume": 0, "rerun": 0, "updated_at": ago(days=3)}])
    assert cloud.waiting_work(dash) == ([], [])
    assert cloud.check(dash, "raiyan") is False


@pytest.mark.skipif(sys.platform == "win32", reason="the cloud runs on Linux")
def test_an_explainer_is_paused_with_its_script_and_recordings_kept(tmp_path, monkeypatch):
    """The real maker is swapped for a program that saves a script and a recording and then goes on for a minute."""
    import os
    import subprocess

    from autopilot.engine import make as m
    from autopilot.package import slugify
    from engine.test_make import S3, SCRIPT, Dashboard, state, topic
    monkeypatch.chdir(tmp_path)
    tools, store = tmp_path / "bin", tmp_path / "store"
    tools.mkdir(), store.mkdir()
    (tools / "aws").write_text(f'#!/bin/sh\necho "$@" >> {store}/calls\n[ "$2" = cp ] && cp "$3" {store}/\nexit 0\n')
    (tools / "aws").chmod(0o755)
    path = f"{tools}:{os.environ['PATH']}"
    monkeypatch.setenv("PATH", path)
    package = slugify("Topic 1")
    code = ("import json, os, sys, time; from pathlib import Path\n"
            f"p = Path(sys.argv[sys.argv.index('--out') + 1]) / {package!r}; p.mkdir(parents=True)\n"
            f"(p / 'script.json').write_text({json.dumps(SCRIPT)!r}); (p / 'issues.json').write_text('[]')\n"
            "v = Path(os.environ['AUTOPILOT_PARTS']) / 'voice'; v.mkdir(parents=True); (v / ('a' * 40 + '.wav')).write_bytes(b'wav')\n"
            "Path('begun').write_text(''); time.sleep(60)")
    real = Pause.run
    monkeypatch.setattr(Pause, "run", lambda self, cmd, **kw: real(self, [sys.executable, "-c", code, *cmd[3:]], **kw))
    monkeypatch.setattr(m, "SIGNAL_EVERY", 0.2)

    class Api(Dashboard):
        def used(self, run, usage):
            return {"ok": True, "pause": Path("begun").exists()}

    api = Api(state([topic(1)]))
    said = m.make(api, {**S3, "PATH": path}, None, run=subprocess.run)
    assert said == "Video 42 is paused, as its owner asked"
    assert api.row["status"] == "paused" and api.row["issues"] == [] and api.row["parts"]["kit"] is True
    assert api.topic_status == []  # the dashboard moves the topic together with its video
    import tarfile
    with tarfile.open(store / "kit.tar") as t:
        assert {"script.json", f"voice/{'a' * 40}.wav"} <= set(t.getnames())
