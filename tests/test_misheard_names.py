"""A name the listener can't spell was still spoken: it must not fail a good recording. An ending that is really missing must."""
import pytest

from autopilot.align import Word, align_words
from autopilot.voice import missing_sentences

FIRST = "There are parcels inside parcels here, and every one of them belongs to a different country."
# the sentence that ended the first voice block of the 1 January run: refused four times, in two voices
LAST = "One sits in the main exclave, one inside the second-largest, and an eighth inside Zondereigen itself."
UP_TO = "One sits in the main exclave, one inside the second largest, and"


def check(said: str, last: str = LAST):
    lines = [FIRST, last]
    alignment = align_words(lines, [Word(w, float(i), i + 0.5) for i, w in enumerate(f"{FIRST} {said}".split())])
    return alignment, missing_sentences(alignment, lines)


@pytest.mark.parametrize("end", [  # the first five are what Whisper wrote for complete recordings
    "an eighth inside Zondirajan itself.",
    "an eighth inside Zondurijan itself.",
    "an eighth inside's on derogen itself.",
    "an eighth inside zondurig in itself.",
    "an eighth inside zondorage in itself.",
    "an 8th inside Zondereigen itself.",
    "an 8th inside Zonder Eigen itself.",
])
def test_a_name_or_number_written_another_way_is_heard(end):
    alignment, missing = check(f"{UP_TO} {end}")
    assert missing == [] and all(alignment.matched[1])
    starts = [w.start for s in alignment.sentences for w in s.words]
    assert starts == sorted(starts)


@pytest.mark.parametrize("end", [
    "an eighth inside",  # cut short before the name
    "an eighth inside Zond",  # cut short in the name
    "an eighth inside Zondirajan",  # cut short after the name
    "an eighth inside itself.",  # the name was skipped
    "an eighth inside Amsterdam itself.",  # another name
    "a 9th inside Zondereigen itself.",  # another number
])
def test_an_ending_that_was_not_said_is_still_missing(end):
    assert check(f"{UP_TO} {end}")[1] == [1]


@pytest.mark.parametrize("said, missing", [("They live in Zondirajan.", []), ("They live in Zonder", [1]), ("They live in", [1])])
def test_a_name_that_is_the_very_last_word(said, missing):
    assert check(said, "They live in Zondereigen.")[1] == missing


def test_an_ordinary_word_gets_no_such_leeway():
    assert check("The border runs outside the house.", "The border runs inside the house.")[1] == [1]
