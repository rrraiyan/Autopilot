"""Subjects, days and requests set on the dashboard, as the engine follows them."""
from datetime import date

import pytest
from fakes import FakeLLM
from engine.test_make import state, topic
from engine.test_trends import FakeApi, feeds

from autopilot import profile as prof
from autopilot.engine import due
from autopilot.engine.make import choose_topic
from autopilot.engine.trends import scan

FOOD = {"slug": "own-food", "name": 'Food "history"', "about": "Where dishes come from", "audience": "Home cooks", "style": "Light and funny"}


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    monkeypatch.setattr(prof, "SUBJECTS", tmp_path / "subjects")


def test_an_own_subject_works_like_the_built_in_ones():
    prof.install([FOOD])
    p = prof.load_profile("own-food")
    assert p.name == 'Food "history"' and p.concept and p.reel_count == 3 and p.picture_rules
    for words in ("Where dishes come from", "Home cooks", "Light and funny", "No claim without a quoted source"):
        assert words in p.brief()
    assert "{" not in p.playbook
    prof.install([{**FOOD, "style": "Serious", "audience": ""}])
    assert "Serious" in prof.load_profile("own-food").brief() and "curious general viewers" in prof.load_profile("own-food").brief()


def test_an_own_subject_can_never_replace_a_built_in_one_or_leave_its_folder():
    prof.install([{**FOOD, "slug": "history"}, {**FOOD, "slug": "../x"}, {**FOOD, "slug": "own-../x"}])
    assert not prof.SUBJECTS.exists() or not list(prof.SUBJECTS.iterdir())
    assert "Where dishes" not in prof.load_profile("history").brief()


def test_a_day_with_a_subject_makes_only_that_subject():
    topics = [topic(1, priority=5), topic(2, profile="history"), topic(3, "proposed", score=.9, source="trend"), topic(4, "proposed", score=.2, source="trend", profile="history")]
    assert choose_topic(state(topics), None, "history")["id"] == 2
    assert choose_topic(state(topics), None)["id"] == 1
    assert choose_topic(state(topics[2:], "auto"), None, "history")["id"] == 4
    assert choose_topic(state(topics[:1]), None, "history") is None


def test_the_days_own_video_leaves_requests_to_the_person_who_asked():
    asked = topic(1, priority=9, make_now_by="invite:rai")
    assert choose_topic(state([asked, topic(2, make_now_by=None)]), None)["id"] == 2
    assert choose_topic(state([asked]), None) is None
    assert choose_topic(state([asked]), 1)["id"] == 1


def test_topics_are_looked_for_in_every_subject_that_has_a_day():
    api = FakeApi("")
    api.state = lambda: {"settings": api.settings, "look_for": ["geography", "own-food"], "subjects": [FOOD]}
    one = '[{"title": "%s", "detail": "d", "score": 0.5, "trend": "Big war"}]'
    llm = FakeLLM([one % "A", one % "B"])
    assert "2 topics added" in scan(api, llm, feeds(), {}, date(2026, 11, 17))
    assert [(t["title"], t["profile"]) for t in api.added] == [("A", "geography"), ("B", "own-food")]


class Dash:
    on = True

    def __init__(self, answer):
        self.answer = answer

    def _call(self, path):
        self.path = path
        return self.answer


def test_the_check_tells_the_job_what_to_make(tmp_path):
    out = tmp_path / "out"
    dash = Dash({"make": True, "topic_id": 7, "person": "rai", "subject": ""})
    assert due.main(["ask"], dash, out) == 0
    assert dash.path == "/api/due?slot=ask&fixes=1" and out.read_text().splitlines() == ["make=true", "topic_id=7", "person=rai", "subject=", "improve_video="]


def test_the_check_writes_only_plain_values_and_fails_when_the_dashboard_is_silent(tmp_path):
    out = tmp_path / "out"
    due.main(["day"], Dash({"make": True, "topic_id": "7\nx=1", "person": "a;b", "subject": "own-food"}), out)
    assert out.read_text().splitlines() == ["make=true", "topic_id=", "person=", "subject=own-food", "improve_video="]
    waited = []
    assert due.main(["day"], Dash(None), out, sleep=waited.append) == 1 and waited == list(due.WAITS)


def test_a_dashboard_that_is_gone_for_a_moment_does_not_cost_the_days_explainer(tmp_path):
    class Blinks(Dash):
        def _call(self, path):
            self.answer, now = {"make": True, "topic_id": 7}, self.answer
            return now

    out = tmp_path / "out"
    assert due.main(["day"], Blinks(None), out, sleep=lambda s: None) == 0 and "make=true" in out.read_text()
