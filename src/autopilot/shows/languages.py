"""The languages a show can be in (languages.json), and what the writers, the captions and YouTube need to know about each."""
import json
import unicodedata
from pathlib import Path

ALL: dict[str, dict] = {x["key"]: x for x in json.loads((Path(__file__).parents[1] / "languages.json").read_text(encoding="utf-8"))["languages"]}
# the two the writers' rules were first made for keep their own wording
SPEECH = {"bangla": "Dhaka colloquial Bangla in Bangla script, English words in Latin letters", "english": "natural spoken English"}


def get(key: str) -> dict:
    return ALL.get(key) or ALL["english"]


def speech(key: str) -> str:
    x = get(key)
    return SPEECH.get(x["key"]) or (f"natural everyday spoken {x['name']}, as people really talk at home and in the street, never the "
                                    f"language of textbooks or news, written in its usual script ({x['native']})")


def in_script(text: str, key: str) -> bool:
    """Is any letter of the text in the language's own script? Always true for the Latin ones, which can't be told from English."""
    script = get(key)["script"]
    return script == "LATIN" or any(unicodedata.name(ch, "").startswith(script) for ch in text)
