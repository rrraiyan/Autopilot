"""What an episode does when its voices fail: wait for a busy service, park for a used-up allowance, stop for anything else."""
import pytest

from autopilot.sitcom import run as sitcom_run


class Dash:
    def report(self, run_id, **fields):
        return {}


def runner(tmp_path, tails):
    """A Runner whose voice command ends with each of `tails` in turn ("" = it worked), and the waits it asked for."""
    waits, left = [], list(tails)
    r = sitcom_run.Runner(tmp_path / "e.json", tmp_path, [], sleep=waits.append, dashboard=Dash())

    def run(args):
        tail = left.pop(0)
        return (1 if tail else 0), tail

    r.run = run
    return r, waits


@pytest.mark.parametrize("error", ["HTTP 503", "HTTP 500", "HTTP 502", "request failed (ConnectError)", "request failed (ReadTimeout)"])
def test_a_busy_voice_service_is_asked_again_in_minutes(tmp_path, error):
    r, waits = runner(tmp_path, [f"autopilot.voice.VoiceError: gemini: {error}"] * 4 + [""])
    assert r.voices_step() and waits == [300] * 4  # 20 minutes would park the episode in the cloud for hours


def test_a_used_up_allowance_waits_long(tmp_path):
    r, waits = runner(tmp_path, ["autopilot.voice.VoiceError: gemini: HTTP 429", ""])
    assert r.voices_step() and waits == [1200]
    assert "14:00" in (tmp_path / "run.log").read_text(encoding="utf-8")


def test_what_waiting_cannot_mend_stops_with_its_reason(tmp_path):
    r, waits = runner(tmp_path, ["KeyError: \"'Nabila' is not in the cast file\""] * 3)
    assert not r.voices_step() and waits == [300, 300]
    last = (tmp_path / "run.log").read_text(encoding="utf-8").splitlines()[-1]
    assert "Nabila" in last and "stopping" in last and "allowance" not in last


def test_different_hiccups_do_not_add_up_to_a_stop(tmp_path):
    other, busy = "autopilot.voice.VoiceError: gemini: no audio in the answer", "autopilot.voice.VoiceError: gemini: HTTP 503"
    r, _ = runner(tmp_path, [other, other, busy, other, other, ""])
    assert r.voices_step()


def test_a_step_is_judged_by_its_own_words_not_an_earlier_ones(tmp_path):
    r = sitcom_run.Runner(tmp_path / "e.json", tmp_path, [], sleep=lambda s: None, dashboard=Dash())
    r.log_path.write_text("VoiceError: HTTP 503 এক\n", encoding="utf-8")
    code, tail = r.run(["autopilot.no_such_step"])
    assert code == 1 and "no_such_step" in tail and "503" not in tail
