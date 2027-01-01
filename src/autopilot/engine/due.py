"""Asks the dashboard whether an explainer should be made now, for the first job of engine-make.yml.

    python3 -m autopilot.engine.due day   the day's own explainer, if the owner's days include today
    python3 -m autopilot.engine.due ask   one asked for by hand that is still waiting

Standard library only: it runs before anything is installed. The log is public, so it prints no titles.
"""
import os
import re
import sys
import time
from pathlib import Path

PLAIN = {"topic_id": r"\d+", "person": r"[\w .-]{1,60}", "subject": r"[a-z0-9-]{1,80}", "improve_video": r"\d+"}

WAITS = (5, 15, 30, 60)  # seconds between tries


def main(argv: list[str], dash=None, out: Path | None = None, sleep=time.sleep) -> int:
    if argv not in (["day"], ["ask"]):
        print(__doc__)
        return 2
    if dash is None:
        from autopilot.sitcom.dashboard import Dashboard
        dash = Dashboard()
    for wait in (*WAITS, None):  # the day's explainer is asked about once a day: a moment without an answer must not cost it
        answer = dash._call(f"/api/due?slot={argv[0]}&fixes=1")  # fixes=1: this engine can also be handed a waiting scene fix
        if answer is not None or wait is None:
            break
        sleep(wait)
    if answer is None or "make" not in answer:
        print("The dashboard did not answer, or it needs its update first.")
        return 1
    lines = [f"make={'true' if answer['make'] else 'false'}"]
    for name, shape in PLAIN.items():  # these end up in a workflow's settings: only the expected shape gets through
        value = str(answer.get(name) or "")
        lines.append(f"{name}={value if re.fullmatch(shape, value) else ''}")
    with (out or Path(os.environ["GITHUB_OUTPUT"])).open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(lines[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
