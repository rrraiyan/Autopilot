"""Pause, asked for on the dashboard while a cloud run is at work.

A run tells the dashboard every minute that it is alive, and the answer says whether its owner pressed Pause. The program that
is running then is ended, what is finished so far is kept as for any run that stops, and the page says "Paused". Nothing takes
it up again until someone presses Resume."""
import os
import signal
import subprocess
import threading
import time

LOOK_EVERY = 0.5  # seconds
GRACE = 10  # seconds a program gets to end by itself


class PauseAsked(Exception):
    """The owner pressed Pause: keep what there is and stop."""


def _end(p: subprocess.Popen) -> None:
    """The program and everything it started: FFmpeg or an AI's own tool would otherwise go on alone and hold the log open."""
    for sig in ("SIGTERM", "SIGKILL"):
        try:
            if hasattr(os, "killpg"):
                os.killpg(p.pid, getattr(signal, sig))
            else:
                p.kill()
        except (ProcessLookupError, PermissionError):
            pass
        try:
            p.wait(GRACE)
        except subprocess.TimeoutExpired:
            pass


class Pause:
    def __init__(self):
        self._asked = threading.Event()

    def ask(self) -> None:
        self._asked.set()

    def clear(self) -> None:
        self._asked.clear()

    @property
    def asked(self) -> bool:
        return self._asked.is_set()

    def check(self) -> None:
        if self.asked:
            raise PauseAsked

    def sleep(self, seconds: float) -> None:
        self._asked.wait(seconds)
        self.check()

    def run(self, cmd, check: bool = False, timeout: float | None = None, **kw) -> subprocess.CompletedProcess:
        """Like subprocess.run without captured output, but it ends as soon as Pause is pressed. A program that has just
        finished counts as finished."""
        self.check()
        end = None if timeout is None else time.monotonic() + timeout
        p = subprocess.Popen(cmd, start_new_session=True, **kw)
        try:
            while True:
                try:
                    code = p.wait(LOOK_EVERY)
                    break
                except subprocess.TimeoutExpired:
                    self.check()
                    if end is not None and time.monotonic() > end:
                        raise subprocess.TimeoutExpired(cmd, timeout) from None
        except BaseException:
            _end(p)
            raise
        if check and code:
            raise subprocess.CalledProcessError(code, cmd)
        return subprocess.CompletedProcess(cmd, code)
