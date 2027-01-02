import os
import time
from collections.abc import Callable

import httpx


class Conflict(RuntimeError):
    """The dashboard refused a change because the owner (or an earlier step) already moved the item on."""


class Api:
    def __init__(self, base_url: str, token: str, client: httpx.Client, person: str = "", waits: tuple = (), sleep=time.sleep):
        """`waits`: seconds between tries when the dashboard is down for a moment; the cloud gives them, so that never ends a video."""
        self._waits, self._sleep = waits, sleep
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", **({"X-Person": person} if person else {})}
        self._client = client

    def _ask(self, method: str, path: str, body: dict | None, once: bool) -> httpx.Response:
        for wait in (*self._waits, None):
            try:
                r = self._client.request(method, self._base + path, json=body, headers=self._headers)
                if wait is None or not (r.status_code >= 500 or r.status_code == 429) or once:
                    return r
                why = f"HTTP {r.status_code}"
            except httpx.TransportError as e:
                if wait is None or (once and not isinstance(e, httpx.ConnectError)):
                    raise
                why = type(e).__name__
            print(f"The dashboard did not answer ({why}); trying again in {wait} s", flush=True)
            self._sleep(wait)

    def _call(self, method: str, path: str, body: dict | None = None, once: bool = False) -> dict:
        """`once`: for what would be made twice if the dashboard did take it and only its answer was lost."""
        r = self._ask(method, path, body, once)
        if r.status_code == 409:
            raise Conflict(f"dashboard API {path}: 409")
        if not r.is_success:
            raise RuntimeError(f"dashboard API {path}: {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise RuntimeError(
                f"dashboard API {path}: got a non-JSON reply (a login page?). "
                "Check the Cloudflare Access Bypass rule for /api/*"
            ) from None

    def state(self) -> dict:
        return self._call("GET", "/api/state")

    def add_topics(self, topics: list[dict]) -> int:
        return self._call("POST", "/api/topics", {"topics": topics})["added"]

    def set_topic(self, topic_id: int, status: str, note: str = "") -> None:
        self._call("POST", f"/api/topics/{topic_id}", {"status": status, **({"note": note} if note else {})})

    def new_video(self, topic_id: int, profile: str, go_on: int | None = None) -> int:
        """`go_on`: the stopped video to go on with, instead of a new one."""
        return self._call("POST", "/api/videos", {"topic_id": topic_id, "profile": profile, **({"continue": go_on} if go_on else {})}, once=True)["id"]

    def video(self, video_id: int) -> dict:
        """What the dashboard has of a video: {"script", "metadata", "parts"}"""
        return self._call("GET", f"/api/videos/{video_id}")

    def update_video(self, video_id: int, **fields) -> None:
        self._call("POST", f"/api/videos/{video_id}", fields)

    def used(self, video_id: int, usage: list[dict]) -> dict:
        """What this video has used so far of its maker's free allowance. The answer says whether Pause was pressed: {"pause": true}"""
        from autopilot import catalog
        return self._call("POST", "/api/engine", {"run": video_id, "usage": usage, "keys": catalog.keys_present(os.environ)})

    def improvement(self, video_id: int) -> dict:
        """What was asked on the Fix scenes page: {"topic_id", "profile", "round", "asks": {"shots": [...]}, "files": [...]}"""
        return self._call("GET", f"/api/improve/{video_id}")

    def report_improvement(self, video_id: int, status: str, result: dict, round: int | None = None) -> None:
        body = {"status": status, "result": result}
        if round is not None:  # the page ignores a report for a round other than its current one
            body["round"] = round
        self._call("POST", f"/api/improve/{video_id}", body)

    def add_comments(self, comments: list[dict]) -> int:
        return self._call("POST", "/api/comments", {"comments": comments})["added"]

    def set_comment(self, comment_id: str, reply_status: str, reply: str = "") -> None:
        self._call("POST", f"/api/comments/{comment_id}", {"reply_status": reply_status, "reply": reply})

    def set_notes(self, text: str) -> None:
        self._call("POST", "/api/settings", {"key": "learned_notes", "value": text})

    def run(self, job: str, status: str, detail: str = "") -> None:
        self._call("POST", f"/api/runs/{job}", {"status": status, "detail": detail})


class Failed(str):
    """What a job says when it ran to its end without making what it was for. The reason is on its page already."""


def annotate(level: str, text: str) -> None:
    """A line at the top of the run's page on GitHub (level: error or warning). Nothing outside GitHub."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::{level}::{text}", flush=True)


def run_job(job: str, api: Api, fn: Callable[[], str]) -> int:
    api.run(job, "started")
    try:
        detail = fn()
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        print(f"{job} failed: {detail}")
        annotate("error", f"{job} failed: {detail}")
        try:
            api.run(job, "failed", detail)
        except Exception as e2:  # shortcut: if the dashboard is unreachable the failure is only printed
            print(f"Could not report to the dashboard: {e2}")
        return 1
    print(detail)
    # "ok" also for a Failed one: Home already shows that video with its reason, and "failed" here would add a second card for it
    api.run(job, "ok", detail)
    if isinstance(detail, Failed):  # red on GitHub, where a green tick used to hide it
        annotate("error", detail)
        return 1
    return 0
