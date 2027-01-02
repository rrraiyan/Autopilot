import json
from pathlib import Path

from autopilot.engine import learn
from autopilot.sitcom import dashboard as d


class Dash:
    why = ""

    def __init__(self, rules):
        self.rules, self.asked, self.sent = rules, [], []

    def _call(self, path, body=None, timeout=15):
        self.asked.append((path, body))
        if path.endswith("/take"):
            return {"rules": self.rules}
        return {"books": []} if path.startswith("/api/rules") else {"brief": "a cake", "series": "bangla-comedy"}

    def report(self, run_id, **f):
        self.sent.append(f)
        return {}


def room(cmd, **k):
    room.cmd = cmd
    out = Path(cmd[cmd.index("--out") + 1])
    (out / "script.json").write_text(json.dumps({"title": "T", "scenes": [], "flags": ["religion"]}), encoding="utf-8")
    (out / "script-panel.json").write_text(json.dumps([{"a": {"score": 7, "verdict": "fix"}}, {"a": {"score": 8.5, "verdict": "pass"}}]), encoding="utf-8")
    return type("R", (), {"returncode": 0})


def test_an_episode_is_written_with_its_shows_rules_and_its_score_is_kept(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dash = Dash(["End on a laugh."])
    d.story(dash, "s1", run=room)
    assert json.loads(Path(room.cmd[room.cmd.index("--rules") + 1]).read_text(encoding="utf-8")) == ["End on a laugh."]
    asked = [p for p, _ in dash.asked if "rules" in p]
    assert asked == ["/api/rules?book=bangla-comedy", "/api/rules/bangla-comedy/take"]  # learns first, then takes them
    assert ("/api/rules/bangla-comedy/take", {"ref": "e:s1"}) in dash.asked
    assert [s["score"] for s in dash.sent if s.get("score") is not None] == [8.5]


def test_learning_never_stops_an_episode(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(learn, "learn_books", lambda *a: (_ for _ in ()).throw(RuntimeError("what they said")))
    d.story(Dash([]), "s1", run=room)
    assert "--rules" not in room.cmd and "what they said" not in capsys.readouterr().out
