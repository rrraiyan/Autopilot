import json

import pytest

from autopilot.engine import learn
from fakes import FakeLLM

BOOK = {"book": "s1", "name": "Tea House", "genre": "comedy", "most": 12,
        "heard": [{"id": 7, "kind": "bad", "text": "Abbu talks too much", "about": "The cake"}],
        "rules": [{"id": 1, "step": "script", "text": "End on a laugh.", "status": "on", "source": "learned"},
                  {"id": 2, "step": "script", "text": "Use puns.", "status": "off", "source": "learned"}]}
GOOD = {"rules": [{"step": "script", "text": "Give Abbu two lines before the joke.", "because": 7, "replaces": [1]}], "doubt": []}


class Board:
    def __init__(self, *books, answer=None):
        self.books, self.answer, self.sent = list(books), {"added": 1} if answer is None else answer, []

    def __call__(self, path, body=None):
        if body is None:
            return {"books": self.books}
        self.sent.append((path, body))
        return self.answer


def test_nothing_new_asks_no_ai():
    def no_ai():
        raise AssertionError("asked for an AI")
    assert learn.learn_books(Board(), no_ai) == "Nothing new to learn from"
    assert learn.learn_books(lambda path, body: None, no_ai) == "Nothing new to learn from"  # no answer from the dashboard


def test_feedback_becomes_rules_and_is_marked_read():
    board, llm = Board(BOOK), FakeLLM([json.dumps(GOOD)])
    assert learn.learn_books(board, lambda: llm) == "1 notes read, 1 new rules"
    assert board.sent == [("/api/rules/s1", {"heard": [7], "add": GOOD["rules"], "doubt": []})]
    used, off = llm.prompts[0].split("RULES THAT WERE SWITCHED OFF")
    assert "1. (script) End on a laugh." in used and "Use puns." not in used
    assert "2. (script) Use puns." in off and "Abbu talks too much" in off


def test_no_rule_is_a_good_answer():
    board = Board(BOOK, answer={"added": 0})
    assert learn.learn_books(board, lambda: FakeLLM(['{"rules": [], "doubt": []}'])) == "1 notes read, 0 new rules"
    assert board.sent[0][1]["heard"] == [7]  # read, so it isn't paid for again


@pytest.mark.parametrize("bad", [
    {"rules": "x"}, {"rules": [{"step": "script", "text": "Too\nlong a rule", "because": 7}]},
    {"rules": [{"step": "music", "text": "Use louder music.", "because": 7}]},
    {"rules": [{"step": "script", "text": "From nobody at all.", "because": 99}]},
    {"rules": [{"step": "script", "text": "Replaces a rule that is off.", "because": 7, "replaces": [2]}]},
    {"rules": [], "doubt": [{"id": 5, "why": "no such rule"}]}])
def test_an_answer_that_does_not_fit_is_asked_again(bad):
    board, llm = Board(BOOK), FakeLLM([json.dumps(bad), json.dumps(GOOD)])
    learn.learn_books(board, lambda: llm)
    assert llm.calls == 2 and board.sent[0][1]["add"] == GOOD["rules"]


def test_one_book_that_fails_leaves_the_others_alone_and_keeps_its_feedback(capsys):
    board, llm = Board({**BOOK, "book": "s2"}, BOOK), FakeLLM(["secret words"] * 3 + [json.dumps(GOOD)])
    assert learn.learn_books(board, lambda: llm) == "1 notes read, 1 new rules"
    assert [p for p, _ in board.sent] == ["/api/rules/s1"]
    with pytest.raises(RuntimeError, match="kept and tried again"):
        learn.learn_books(Board(BOOK), lambda: FakeLLM(["secret words"] * 3))
    out = capsys.readouterr()
    assert "secret" not in out.out + out.err and "Abbu" not in out.out + out.err  # the log is public


def test_feedback_another_run_read_first_is_not_counted():
    assert learn.learn_books(Board(BOOK, answer={}), lambda: FakeLLM([json.dumps(GOOD)])) == "0 notes read, 0 new rules"
