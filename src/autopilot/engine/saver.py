"""Sends what a run has made so far to the dashboard, while it is being made, and keeps what a later run needs to go on from it.

The video maker puts its recordings, scenes and AI counts in a folder (autopilot/parts.py). Every 20 seconds the new files go to
the store under videos/<id>/parts/ and a list of everything goes to the video's page. When a run stops, its checked script, its
sources and its accepted recordings are packed into parts/kit.tar: Continue starts from that.
"""
import json
import re
import subprocess
import tarfile
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from autopilot import parts
from autopilot.models import Script

EVERY = 20.0  # seconds
S3_KEYS = ("S3_ENDPOINT", "S3_BUCKET", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
# the step names the maker prints, as the stages the page shows (dashboard/src/stages.ts)
STAGES = [(re.compile(p), name) for p, name in (
    (r"Checking which AI", "ais"), (r"Research", "sources"), (r"Script", "script"), (r"Pictures", "plan"), (r"Long video: voic", "voice"),
    (r"Long video: render", "video"), (r"Long video", "pictures"), (r"Reels", "reels"))]
# a script with one of these problems is not one to go on with: it has to be written again
SCRIPT_CHECKS = ("claims", "similarity", "limits", "facts", "policy")


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json(path: Path):
    """The file's content, or None when it is missing or half written."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class Saver:
    """`parts_dir` is the folder named in AUTOPILOT_PARTS, `package` the maker's own folder, `before` the list an earlier run of the
    same video sent. Nothing here may stop a run: a dashboard or store that is down costs the previews, not the video."""

    def __init__(self, api, video: int, package: Path, parts_dir: Path, env: Mapping[str, str], sub_env: dict | None, run=subprocess.run,
                 before: dict | None = None):
        self.api, self.video, self.package, self.dir = api, video, package, parts_dir
        self.env, self.sub_env, self.run = env, sub_env, run
        self.before = before or {}
        # the stages a continued run doesn't repeat keep their times
        self.stages: dict[str, dict] = {k: v for k, v in (self.before.get("stages") or {}).items() if k in ("sources", "script", "plan")}
        self._begun: set[str] = set()
        self.stored = set(self.before.get("files") or [])  # everything in the store, so closing the video can delete it all
        self.kit = bool(self.before.get("kit"))
        self._sent, self._seen, self._script = None, None, None
        self._lock, self._stop = threading.RLock(), threading.Event()
        self._thread: threading.Thread | None = None

    def step(self, name: str) -> None:
        """The maker began a step: the stage it belongs to is under way."""
        stage = next((s for p, s in STAGES if p.match(name)), None)
        if stage is None:
            return
        with self._lock:
            now = _stamp()
            for other, row in self.stages.items():
                if other != stage:
                    row.setdefault("end", now)
            if stage not in self._begun:
                self._begun.add(stage)
                self.stages[stage] = {"start": now}
            self.stages[stage].pop("end", None)

    def _put(self, *cmd: str) -> bool:
        return self.run(["aws", "s3", *cmd, "--endpoint-url", self.env["S3_ENDPOINT"], "--only-show-errors"], env=self.sub_env, check=False).returncode == 0

    def _where(self, name: str = "") -> str:
        return f"s3://{self.env['S3_BUCKET']}/videos/{self.video}/parts/{name}"

    def _files(self) -> None:
        """The new previews into the store."""
        folder = self.dir / "files"
        now = {p.relative_to(folder).as_posix(): p.stat().st_mtime_ns for p in folder.rglob("*") if p.is_file() and not p.name.endswith((".tmp", ".tmp.mp3"))}
        if not now or now == self._seen or self.sub_env is None:
            return
        if self._put("sync", str(folder), self._where(), "--exclude", "*.tmp*"):
            self._seen = now
            self.stored.update(now)

    def manifest(self) -> dict:
        state = _json(self.dir / "state.json") or {}
        if self.before.get("sources"):  # with their titles, which a kit doesn't have
            state["sources"] = self.before["sources"]
        ais = {**(self.before.get("ais") or {}), **(state.get("ais") or {})}  # who wrote the script is still true after Continue
        out = {**state, **({"ais": ais} if ais else {}), "stages": {k: dict(v) for k, v in self.stages.items()}, "files": sorted(self.stored)}
        if self.kit:
            out["kit"] = True
        return out

    def checked_script(self) -> dict | None:
        """The script, once it has passed its checks."""
        issues = _json(self.package / "issues.json")
        if not isinstance(issues, list) or any(i.get("check") in SCRIPT_CHECKS for i in issues):
            return None
        return _json(self.package / "script.json")

    def tick(self) -> None:
        with self._lock:
            try:
                self._files()
                body = {"parts": self.manifest()}
                script = self.checked_script()
                if script and script != self._script:
                    body["script"] = script
                if body != {"parts": self._sent}:
                    self.api.update_video(self.video, **body)
                    self._sent, self._script = body["parts"], script or self._script
            except Exception as e:
                print(f"Previews not sent: {type(e).__name__}")

    def last(self) -> dict:
        """The list as it is at the end of the run, with the newest previews stored."""
        with self._lock:
            try:
                self._files()
            except Exception as e:
                print(f"Previews not stored: {type(e).__name__}")
            for row in self.stages.values():
                row.setdefault("end", _stamp())
            return self.manifest()

    def _loop(self) -> None:
        while not self._stop.wait(EVERY):
            self.tick()

    def __enter__(self) -> "Saver":
        self._thread = threading.Thread(target=self._loop, daemon=True, name="saver")
        self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._stop.set()
        self._thread.join(60)

    def keep(self) -> None:
        """After a run that stopped: what Continue needs, in one file."""
        with self._lock:
            try:
                if self.checked_script() is None or self.sub_env is None:
                    return
                tar = self.dir / "kit.tar"
                tar.parent.mkdir(parents=True, exist_ok=True)
                with tarfile.open(tar, "w") as t:
                    for name in ("script.json", "avoid.json", "sources"):
                        if (self.package / name).exists():
                            t.add(self.package / name, name)
                    if (self.dir / "voice").is_dir():
                        t.add(self.dir / "voice", "voice")
                if self._put("cp", str(tar), self._where("kit.tar")):
                    self.kit = True
                    self.stored.add("kit.tar")
            except Exception as e:
                print(f"What Continue needs was not kept: {type(e).__name__}")


def _from_script(script: dict, kit: Path) -> None:
    """A package made from the script alone, for a run that stopped before kits existed. A source is then the quotes taken from it."""
    (kit / "sources").mkdir(parents=True, exist_ok=True)
    (kit / "script.json").write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
    quotes: dict[str, list[str]] = {}
    for s in script["sections"]:
        for c in s["claims"]:
            quotes.setdefault(c["source_url"], []).append(c["quote"])
    for n, (url, said) in enumerate(quotes.items()):
        (kit / "sources" / f"{n}.txt").write_text(f"{url}\n\n" + "\n".join(said), encoding="utf-8")


def fetch_kit(prior: dict, video: int, kit: Path, env: Mapping[str, str], sub_env: dict | None, voice_cache: Path, run=subprocess.run) -> bool:
    """What the stopped run of `video` left, into `kit`; its recordings into the voice cache. False when there is no usable script."""
    kit.mkdir(parents=True, exist_ok=True)
    if (prior.get("parts") or {}).get("kit") and sub_env is not None:
        tar = kit.parent / "kit.tar"
        code = run(["aws", "s3", "cp", f"s3://{env['S3_BUCKET']}/videos/{video}/parts/kit.tar", str(tar), "--endpoint-url", env["S3_ENDPOINT"],
                    "--only-show-errors"], env=sub_env, check=False).returncode
        if code == 0 and tar.is_file():
            with tarfile.open(tar) as t:
                t.extractall(kit, filter="data")
            print(f"Recordings kept from the run before: {parts.restore_voice(kit / 'voice', voice_cache)}")
    try:
        if not (kit / "script.json").is_file():
            _from_script(Script.from_dict(prior["script"]).to_dict(), kit)
        return bool(Script.from_dict(_json(kit / "script.json")).sections)
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        print(f"The script of the run before can't be used ({type(e).__name__}): starting from the beginning")
        return False
