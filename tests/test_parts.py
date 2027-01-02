"""What a run keeps for the dashboard as it goes (autopilot.parts), and the AIs that stand in for a chosen one."""
import json
from pathlib import Path

import pytest

from autopilot import __main__ as cli
from autopilot import choices, claude_cli, parts, trace
from test_trace import Says, pick, sent  # noqa: F401
from test_voice_slot import NAMED, TEXTS, FakeTTS, fake_align, hears, write_wav
from autopilot.voice import VoiceSlot


@pytest.fixture
def kept(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOPILOT_PARTS", str(tmp_path / "parts"))
    return lambda: json.loads((tmp_path / "parts" / "state.json").read_text(encoding="utf-8"))


def test_nothing_is_kept_on_a_computer(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOPILOT_PARTS", raising=False)
    monkeypatch.chdir(tmp_path)
    parts.chosen({"explainer.write": choices.HAIKU})
    parts.used("writer", choices.HAIKU, True)
    assert list(tmp_path.iterdir()) == []


def test_a_preview_that_cannot_be_kept_never_stops_a_run(kept, tmp_path, capsys):
    parts.voice(tmp_path / "missing.wav", "g", "v", 1)
    assert "Preview not kept (voice" in capsys.readouterr().out


def test_the_page_learns_which_ai_was_chosen_which_was_used_and_why(kept, sent):  # noqa: F811
    trace.start("t:1")
    parts.chosen({"explainer.write": choices.HAIKU, "show.write": choices.OPUS})
    trace.ai("writer", "claude", "haiku", 0.0, 1.0, False, error="claude: Failed to authenticate. API Error: 401 Invalid bearer token")
    trace.ai("writer", "gemini", "gemini-helium", 0.0, 1.0, True)
    state = kept()
    assert state["chosen"] == {"explainer.write": choices.HAIKU}
    assert state["ais"]["explainer.write"] == {"claude:haiku": {"ok": 0, "failed": 1, "why": "its key was refused"}, "gemini:gemini-helium": {"ok": 1, "failed": 0}}


def test_recordings_are_kept_the_good_ones_for_continue_and_the_bad_ones_to_hear(kept, tmp_path):
    cut, whole = "the border is strange here it runs an eighth inside", "the border is strange here it runs an eighth inside zondereigen itself"
    VoiceSlot([FakeTTS("m")], None, align=hears(cut, whole)).voice_script(NAMED, tmp_path, tmp_path / "cache")
    take = kept()["takes"][0]
    assert take["engine"] == "m" and "cut short" in take["why"] and (tmp_path / "parts" / "files" / take["file"]).stat().st_size
    fresh = tmp_path / "elsewhere"
    assert parts.restore_voice(tmp_path / "parts" / "voice", fresh) == 1
    again = FakeTTS("m")
    VoiceSlot([again], None, align=hears(whole)).voice_script(NAMED, tmp_path, fresh)
    assert again.calls == 0


def test_the_finished_recording_can_be_played(kept, tmp_path):
    write_wav(tmp_path / "n.wav", 2)
    parts.voice(tmp_path / "n.wav", "gemini-x", "Charon", 2.2)
    assert kept()["voice"] == {"file": "voice.mp3", "engine": "gemini-x", "voice": "Charon", "seconds": 2}


# ---------- who stands in for a chosen AI ----------

def test_the_ais_below_a_chosen_one_go_from_the_strongest_down():
    assert choices.below(choices.HAIKU)[0] == choices.HELIUM and choices.below(choices.HAIKU)[-1] == choices.LITE
    assert choices.below(choices.G38)[:2] == [choices.G36, choices.NEMOTRON]
    assert not [a for a in choices.below(choices.OPUS) if a.startswith("claude:")]


def test_a_chosen_ai_that_fails_is_followed_by_the_next_best(monkeypatch, sent):  # noqa: F811
    asked = []

    class Ai(Says):
        def complete(self, prompt):
            asked.append(self.model)
            return super().complete(prompt)

    working = {choices.G36}
    monkeypatch.setattr(choices, "text_ai", lambda ai, role, env, waits=(): Ai(ai.partition(":")[2], "{}" if ai in working else RuntimeError("HTTP 503")))
    pick(monkeypatch, explainer_check=choices.G38)
    assert cli._lead("explainer.check", "checks", Ai("usual", "{}"), {}).complete("x") == "{}"
    assert asked == [choices.G38.partition(":")[2], choices.G36.partition(":")[2]]


# ---------- the Claude key ----------

@pytest.mark.parametrize("saved", ["sk-ant-oat01-aaa\n  bbb ", "\ufeffsk-ant-oat01-aaabbb", "\u200bsk-ant-oat01-aaabbb\u200b", "\u00a0sk-ant-oat01-aaabbb",
                                   '"sk-ant-oat01-aaabbb"', '$env:CLAUDE_CODE_OAUTH_TOKEN = "sk-ant-oat01-aaabbb"', "sk-ant-oat01-aaabbb"])
def test_a_good_key_is_found_in_whatever_was_copied_with_it(saved, monkeypatch):
    monkeypatch.setenv(claude_cli.KEY, saved)
    claude_cli.tidy_key()
    assert claude_cli.os.environ[claude_cli.KEY] == "sk-ant-oat01-aaabbb" and claude_cli.key_problem() == ""


@pytest.mark.parametrize("key", ["hello", "second-half-of-a-key", "sk-ant-api03-x"])
def test_something_else_saved_as_the_claude_key_is_said_at_once_without_showing_it(key, kept, sent, monkeypatch):  # noqa: F811
    trace.start("t:1")
    monkeypatch.setenv(claude_cli.KEY, key)
    pick(monkeypatch, explainer_write=choices.HAIKU)
    lead = cli._lead("explainer.write", "writer", Says("usual", "{}"), {claude_cli.KEY: key})
    assert lead.complete("x") == "{}"
    why = kept()["ais"]["explainer.write"][choices.HAIKU]["why"]
    assert why == "the saved Claude key isn't complete" and key not in json.dumps(sent)


def test_no_key_at_all_is_left_to_the_sign_in_of_the_computer():
    assert claude_cli.key_problem({}) == ""
