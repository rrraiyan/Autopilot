"""A typed topic is looked up before the episode is written."""
import json
from pathlib import Path

import httpx
import pytest

from autopilot.shows import lookup
from autopilot.sitcom import dashboard as d

NEWS = {"articles": [{"url": "https://news.example/1", "title": "Metro fare to rise", "domain": "news.example", "seendate": "20261229T070000Z"}]}
FOUND = {"facts": [{"fact": "The metro fare rises in January.", "source": "https://news.example/1"}]}


class Says:
    def __init__(self, *answers):
        self.answers, self.prompts = list(answers), []

    def complete(self, prompt):
        self.prompts.append(prompt)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a if isinstance(a, str) else json.dumps(a)


def web(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_web_search_answers_and_nothing_else_is_asked():
    ai = Says()
    assert lookup.look_up("metro fare", "bangla", Says(FOUND), ai, web(lambda r: pytest.fail("not needed"))) == FOUND["facts"]
    assert ai.prompts == []


def test_without_a_web_search_the_news_headlines_are_read():
    ai = Says({"searches": ["metro fare", "মেট্রো ভাড়া"]}, FOUND)

    def handler(r):
        return httpx.Response(200, json=NEWS) if "gdelt" in str(r.url) else httpx.Response(500)

    assert lookup.look_up("metro fare", "bangla", Says(RuntimeError("down")), ai, web(handler), sleep=lambda s: None) == FOUND["facts"]
    assert "Metro fare to rise" in ai.prompts[1] and "https://news.example/1" in ai.prompts[1]


def test_a_source_that_was_never_found_is_dropped():
    made_up = {"facts": [*FOUND["facts"], {"fact": "Invented", "source": "https://nowhere.example"}]}
    ai = Says({"searches": ["metro"]}, made_up)
    ok = web(lambda r: httpx.Response(200, json=NEWS) if "gdelt" in str(r.url) else httpx.Response(500))
    assert lookup.look_up("metro", "bangla", None, ai, ok, sleep=lambda s: None) == FOUND["facts"]


def test_a_made_up_situation_needs_no_facts():
    assert lookup.look_up("Abbu loses his glasses", "bangla", Says({"facts": []}), Says()) == []


class Dash:
    def __init__(self, info):
        self.info, self.sent = info, []

    def _call(self, path, body=None, timeout=15):
        return self.info

    def report(self, run_id, **f):
        self.sent.append(f)
        return {}


def write(cmd, **k):
    write.cmd = cmd
    room = Path(cmd[cmd.index("--out") + 1])
    (room / "script.json").write_text(json.dumps({"title": "T", "scenes": [], "flags": ["religion"]}), encoding="utf-8")
    return type("R", (), {"returncode": 0})


def test_the_story_is_written_from_what_was_found(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(lookup, "for_show", lambda brief, language: FOUND["facts"])
    dash = Dash({"brief": "metro fare", "research": 1})
    d.story(dash, "s1", run=write)
    facts = Path(write.cmd[write.cmd.index("--facts") + 1])
    assert json.loads(facts.read_text(encoding="utf-8")) == FOUND["facts"]
    assert {"facts": FOUND["facts"]}.items() <= next(s for s in dash.sent if "facts" in s).items()
    monkeypatch.setattr(lookup, "for_show", lambda *a: pytest.fail("looked up twice"))
    d.story(dash, "s1", run=write)


def test_a_failed_look_up_does_not_stop_the_episode_and_is_told(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(lookup, "for_show", lambda *a: (_ for _ in ()).throw(RuntimeError("no net")))
    dash = Dash({"brief": "metro fare", "research": 1})
    d.story(dash, "s1", run=write)
    assert "--facts" not in write.cmd and any(s.get("facts") == [] for s in dash.sent)


def test_an_idea_without_the_look_up_is_written_as_before(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(lookup, "for_show", lambda *a: pytest.fail("not asked"))
    d.story(Dash({"brief": "x", "research": 0}), "s1", run=write)
    assert "--facts" not in write.cmd


def test_the_writer_gets_the_facts_and_the_rules_for_using_them():
    from autopilot.writers_room import with_facts
    text = with_facts("metro fare", FOUND["facts"])
    assert text.startswith("metro fare") and "rises in January" in text and "real person" in text
    assert with_facts("metro fare", []) == "metro fare"


def test_a_web_search_gets_that_tool_and_no_other():
    from autopilot.claude_cli import ClaudeCLI
    seen = []

    def run(args, **k):
        seen.append(args)
        return type("R", (), {"stdout": b'{"result": "{}"}', "stderr": b"", "returncode": 0})
    ClaudeCLI(run=run, binary="claude", web=True).complete("x")
    ClaudeCLI(run=run, binary="claude").complete("x")
    assert seen[0][seen[0].index("--tools") + 1] == seen[0][seen[0].index("--allowedTools") + 1] == "WebSearch"
    assert seen[1][seen[1].index("--tools") + 1] == "" and "--allowedTools" not in seen[1]


def test_a_link_in_the_idea_is_read_even_when_the_news_is_down():
    page = web(lambda r: httpx.Response(200, text="<p>Fares rise</p>") if r.url.host == "paper.example" else httpx.Response(500))
    ai = Says({"searches": ["metro"]}, {"facts": [{"fact": "Fares rise.", "source": "https://paper.example/a"}]})
    assert lookup.look_up("this https://paper.example/a", "x", None, ai, page, sleep=lambda s: None)[0]["fact"] == "Fares rise."
    with pytest.raises(RuntimeError, match="no news"):
        lookup.look_up("metro", "x", None, Says({"searches": ["metro"]}), page, sleep=lambda s: None)
