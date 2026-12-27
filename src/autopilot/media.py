"""Connectors for AIs that make sound and pictures: ElevenLabs (voice, word timing, music), OpenAI pictures, and the job-based
services Higgsfield and fal.ai (pictures and video). Each one logs its call with what it used, so the dashboard shows the cost.

Every function takes the key and an httpx client, so tests run without the network, and raises MediaError with a short reason
(never the key) when the service fails; the caller then falls back to the free AI of that step.

Sources, read on 27 December 2026:
  ElevenLabs models   https://elevenlabs.io/docs/overview/models  (eleven_v4 ... eleven_flash_v2_5, scribe_v3, music_v2_5)
  ElevenLabs prices   https://elevenlabs.io/pricing/api
  Higgsfield          https://docs.higgsfield.ai/docs/concepts/requests.md, .../file-uploads.md, .../billing-and-retention.md:
                      POST https://api.higgsfield.ai/<model path> with "Authorization: Key <id>:<secret>" returns request_id and
                      status_url; statuses queued, in_progress, completed, failed, nsfw, canceled; a video is at video.url, pictures
                      at images[].url; failed and nsfw requests are not charged; POST /estimate/<model path> returns {"usd": ...};
                      an Idempotency-Key header makes a repeated submission safe; files are deleted after 7 days.
  fal.ai              queue API: POST https://queue.fal.run/<model> with "Authorization: Key <key>" returns request_id,
                      status_url and response_url.
  OpenAI pictures     POST https://api.openai.com/v1/images/generations, the picture in data[0].b64_json.
"""
import base64
import hashlib
import json
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from autopilot import calllog, trace

ELEVEN = "https://api.elevenlabs.io/v1"
HIGGSFIELD = "https://api.higgsfield.ai"
FAL = "https://queue.fal.run"
OPENAI = "https://api.openai.com/v1"
ELEVEN_VOICE = "JBFqnCBsd6RMkjVDRZzb"  # "George", one of ElevenLabs' premade voices; a profile or ELEVENLABS_VOICE_ID can choose another
PCM_RATE = 24000
POLL, WAIT_MAX = 5.0, 30 * 60.0  # seconds between status checks, and the most a job may take before it is left
DONE, FAILED = {"completed", "COMPLETED", "OK"}, {"failed", "nsfw", "canceled", "FAILED", "ERROR"}


class MediaError(RuntimeError):
    def __init__(self, message: str, over: bool = False):
        super().__init__(message)
        self.over = over  # the job is finished for good (failed): its note is dropped so a later run asks anew


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(name: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(name, threading.Lock())


def _short(r: httpx.Response) -> str:
    try:
        body = r.json()
        msg = body.get("detail") or body.get("error") or body.get("message") or body
    except Exception:
        msg = r.text
    return f"HTTP {r.status_code}: {str(msg)[:300]}"


def _logged(role: str, provider: str, model: str, asked: str, how, used_of):
    """Runs one call and writes it in the video's log, with what it used (used_of(result) -> dict) for the cost."""
    started, since = calllog.timed()
    uid = trace.begin(role, provider, model, started)
    try:
        out = how()
    except Exception as e:
        trace.ai(role, provider, model, started, since(), False, asked, error=f"{type(e).__name__}: {e}", uid=uid)
        raise
    trace.ai(role, provider, model, started, since(), True, asked, f"[{role.lower()}]", uid=uid, used=used_of(out))
    return out


# --- ElevenLabs -------------------------------------------------------------------------------------------------------------

def _wav(pcm: bytes, path: Path, rate: int = PCM_RATE) -> float:
    """Raw 16-bit mono sound written as a WAV file; returns its length in seconds."""
    head = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(head + b"data" + struct.pack("<I", len(pcm)) + pcm)
    return len(pcm) / (rate * 2)


class ElevenLabsVoice:
    """One ElevenLabs voice model, speaking like GeminiVoice does (speak(text, path) writes a WAV and returns its seconds), so the
    voice slot can use it in the same place."""

    def __init__(self, key: str, model: str, voice_id: str = ELEVEN_VOICE, client: httpx.Client | None = None, timeout: float = 300):
        self._key, self._client = key, client or httpx.Client(timeout=timeout)
        self.engine, self.voice_name, self.style_tags = model, voice_id, ""
        self.name = f"elevenlabs:{model}|{voice_id}"
        self.provider = "elevenlabs"

    def speak(self, text: str, out_path: Path) -> float:
        if not text.strip():
            raise ValueError("text is empty")

        def go():
            r = self._client.post(f"{ELEVEN}/text-to-speech/{self.voice_name}", params={"output_format": f"pcm_{PCM_RATE}"},
                                  headers={"xi-api-key": self._key}, json={"text": text, "model_id": self.engine})
            if r.status_code >= 300:
                raise MediaError(f"ElevenLabs voice: {_short(r)}")
            if not r.content:
                raise MediaError("ElevenLabs voice: no sound came back")
            return _wav(r.content, out_path)

        return _logged("Speak the lines", "elevenlabs", self.engine, text, go, lambda _: {"chars": len(text)})


@dataclass
class Heard:
    text: str
    start: float
    end: float


def eleven_words(path: Path, key: str, model: str = "scribe_v3", client: httpx.Client | None = None) -> list[Heard]:
    """Every word heard in a recording, with its start and end seconds (ElevenLabs speech to text)."""
    client = client or httpx.Client(timeout=600)

    def go():
        r = client.post(f"{ELEVEN}/speech-to-text", headers={"xi-api-key": key}, data={"model_id": model, "timestamps_granularity": "word"},
                        files={"file": (path.name, path.read_bytes(), "audio/wav" if path.suffix == ".wav" else "audio/mpeg")})
        if r.status_code >= 300:
            raise MediaError(f"ElevenLabs timing: {_short(r)}")
        words = [Heard(w["text"].strip(), float(w["start"]), float(w["end"])) for w in r.json().get("words") or []
                 if w.get("type", "word") == "word" and str(w.get("text", "")).strip()]
        if not words:
            raise MediaError("ElevenLabs timing: no words heard")
        return words

    return _logged("Hear when each word is spoken", "elevenlabs", model, f"[the recording {path.name}]", go,
                   lambda words: {"seconds": words[-1].end if words else 0})


def eleven_music(prompt: str, seconds: float, out_path: Path, key: str, model: str = "music_v2_5", client: httpx.Client | None = None) -> Path:
    """A music track for the prompt, `seconds` long, saved as MP3."""
    client = client or httpx.Client(timeout=600)
    ms = int(max(10, min(seconds, 300)) * 1000)

    def go():
        r = client.post(f"{ELEVEN}/music", headers={"xi-api-key": key}, json={"prompt": prompt, "music_length_ms": ms, "model_id": model})
        if r.status_code >= 300:
            raise MediaError(f"ElevenLabs music: {_short(r)}")
        if len(r.content) < 1000:
            raise MediaError("ElevenLabs music: no track came back")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(r.content)
        return out_path

    return _logged("Make the music", "elevenlabs", model, prompt, go, lambda _: {"seconds": ms / 1000})


# --- Pictures ---------------------------------------------------------------------------------------------------------------

def openai_picture(prompt: str, key: str, model: str, client: httpx.Client | None = None, size: str = "1536x1024") -> bytes:
    """One picture from OpenAI, as image bytes."""
    client = client or httpx.Client(timeout=300)

    def go():
        r = client.post(f"{OPENAI}/images/generations", headers={"Authorization": f"Bearer {key}"},
                        json={"model": model, "prompt": prompt, "size": size, "n": 1})
        if r.status_code >= 300:
            raise MediaError(f"OpenAI picture: {_short(r)}")
        body = r.json()
        try:
            return base64.b64decode(body["data"][0]["b64_json"]), body.get("usage") or {}
        except (KeyError, IndexError, TypeError, ValueError):
            raise MediaError("OpenAI picture: no picture came back") from None

    data, used = _logged("Draw a picture", "openai", model, prompt, go,
                         lambda out: {"in": int(out[1].get("input_tokens") or 0), "out": int(out[1].get("output_tokens") or 0), "images": 1})
    return data


def openai_edit(image: bytes, prompt: str, key: str, model: str, client: httpx.Client | None = None, size: str = "1920x1088") -> bytes:
    """The picture changed as the prompt says, by OpenAI's image editor, as JPEG bytes. The size keeps the video's 16:9 shape (in
    the multiples of 16 the editor takes), so the change lands where it was asked."""
    client = client or httpx.Client(timeout=300)
    url = "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")

    def go():
        r = client.post(f"{OPENAI}/images/edits", headers={"Authorization": f"Bearer {key}"},
                        json={"model": model, "prompt": prompt, "images": [{"image_url": url}], "size": size, "quality": "medium",
                              "output_format": "jpeg"})
        if r.status_code >= 300:
            raise MediaError(f"OpenAI picture change: {_short(r)}")
        body = r.json()
        try:
            return base64.b64decode(body["data"][0]["b64_json"]), body.get("usage") or {}
        except (KeyError, IndexError, TypeError, ValueError):
            raise MediaError("OpenAI picture change: no picture came back") from None

    def used(out):
        u = out[1]
        got = {"in": int(u.get("input_tokens") or 0), "out": int(u.get("output_tokens") or 0)}
        return got if got["in"] or got["out"] else {"images": 1}  # no token counts reported: the price list's estimate per picture

    data, _ = _logged("Change a picture", "openai", model, prompt, go, used)
    return data


# --- Job services (Higgsfield, fal.ai) ---------------------------------------------------------------------------------------

def _auth(provider: str, key: str) -> dict:
    return {"Authorization": f"Key {key}"}


def upload(provider: str, key: str, data: bytes, content_type: str, client: httpx.Client) -> str:
    """A public address for a local picture, so a job service can read it. Higgsfield gives a presigned upload; fal.ai takes the
    picture inline as a data address."""
    if provider == "fal":
        return f"data:{content_type};base64," + base64.b64encode(data).decode("ascii")
    r = client.post(f"{HIGGSFIELD}/files/generate-upload-url", headers=_auth(provider, key), json={"content_type": content_type})
    if r.status_code >= 300:
        raise MediaError(f"Higgsfield upload: {_short(r)}")
    u = r.json()
    put = client.put(u["upload_url"], content=data, headers=u.get("upload_headers") or {"Content-Type": content_type})
    if put.status_code >= 300:
        raise MediaError(f"Higgsfield upload: HTTP {put.status_code}")
    return u["public_url"]


def estimate(provider: str, key: str, path: str, body: dict, client: httpx.Client) -> float | None:
    """What the job will cost in US dollars, asked before it is sent (Higgsfield only); None when it can't be told."""
    if provider != "higgsfield":
        return None
    try:
        r = client.post(f"{HIGGSFIELD}/estimate/{path}", headers=_auth(provider, key), json=body)
        return float(r.json()["usd"]) if r.status_code < 300 else None
    except Exception:
        return None


class Jobs:
    """Paid jobs that are sent once and waited for. Every job is kept by a fingerprint of what was asked (service, model and
    body), with its request id saved the moment it is accepted: a run that restarts, or asks the same again, picks up the
    waiting job or the finished file instead of paying twice. The same fingerprint is the Idempotency-Key, so even a lost
    answer to the submission does not make a second job.

        jobs = Jobs(Path("cache/jobs"), client)
        path = jobs.run("higgsfield", key, "kling-video/v4.5-preview/image-to-video", body, "video", out_dir, role="Make a video shot")
    """

    def __init__(self, folder: Path, client: httpx.Client | None = None, sleep=time.sleep, clock=time.monotonic,
                 poll: float = POLL, wait_max: float = WAIT_MAX):
        self.folder, self._client = folder, client or httpx.Client(timeout=120)
        self._sleep, self._clock, self._poll, self._wait_max = sleep, clock, poll, wait_max

    @staticmethod
    def fingerprint(provider: str, path: str, body: dict) -> str:
        return hashlib.sha256(json.dumps([provider, path, body], sort_keys=True).encode()).hexdigest()[:32]

    def _note(self, fp: str) -> Path:
        return self.folder / f"{fp}.json"

    def _saved(self, fp: str) -> dict:
        try:
            return json.loads(self._note(fp).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, fp: str, note: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        part = self._note(fp).with_suffix(".part")
        part.write_text(json.dumps(note), encoding="utf-8")
        part.replace(self._note(fp))

    def run(self, provider: str, key: str, path: str, body, output: str, out_dir: Path, role: str, seconds: float = 0,
            identity: str | None = None) -> Path:
        """The finished file for this job: from the cache, from a job already waiting, or from a new job. `output` is "video" or
        "image". `body` is the request, or a function that builds it (called only when a new job is sent, so an upload it does
        is skipped when the file or the job already exists). `identity` names the job when the body can differ from run to run
        (a fresh upload address): give the hash of what truly decides the result. Raises MediaError when the job fails
        (nothing is charged for a failed Higgsfield job)."""
        if identity is None and callable(body):
            raise ValueError("a job built later needs an identity")
        fp = self.fingerprint(provider, path, identity if identity is not None else body)
        out = out_dir / f"{fp}.{'mp4' if output == 'video' else 'jpg'}"
        if out.exists() and out.stat().st_size > 0:
            return out
        with _lock(fp):  # two shots asking the same at once send one job
            if out.exists() and out.stat().st_size > 0:
                return out
            return self._run(fp, out, provider, key, path, body, output, role, seconds)

    def _run(self, fp: str, out: Path, provider: str, key: str, path: str, body, output: str, role: str, seconds: float) -> Path:
        note = self._saved(fp)
        started, since = calllog.timed()
        uid = trace.begin(role, provider, path, started)
        asked = ""
        try:
            if not note.get("status_url"):
                sent = body() if callable(body) else body
                asked = json.dumps({k: (v if not str(v).startswith(("data:", "http")) else "[a file]") for k, v in sent.items()})
                usd = estimate(provider, key, path, sent, self._client)
                note = {"provider": provider, "path": path, "usd": usd, "asked": asked, **self._submit(provider, key, path, sent, fp)}
                self._save(fp, note)
            asked = asked or note.get("asked", "")
            result = self._wait(provider, key, note)
            url = _output_url(result, output)
            if not url:
                raise MediaError(f"{provider}: the job finished with no {output}")
            got = self._client.get(url, timeout=300)
            if got.status_code >= 300 or not got.content:
                raise MediaError(f"{provider}: the {output} could not be downloaded (HTTP {got.status_code})")
            out.parent.mkdir(parents=True, exist_ok=True)
            part = out.with_suffix(out.suffix + ".part")
            part.write_bytes(got.content)
            part.replace(out)
        except Exception as e:
            if isinstance(e, MediaError) and e.over:
                self._note(fp).unlink(missing_ok=True)  # a failed job is over: asking again later is a new job
            trace.ai(role, provider, path, started, since(), False, asked, error=f"{type(e).__name__}: {e}", uid=uid)
            raise
        used = {"seconds": seconds} if seconds else {"images": 1}
        if note.get("usd") is not None:
            used["est_usd"] = note["usd"]  # the price quoted before the job: an estimate, not the charge
        trace.ai(role, provider, path, started, since(), True, asked, f"[a {output}]", uid=uid, used=used)
        return out

    def _submit(self, provider: str, key: str, path: str, body: dict, fp: str) -> dict:
        base = FAL if provider == "fal" else HIGGSFIELD
        r = self._client.post(f"{base}/{path}", headers={**_auth(provider, key), "Idempotency-Key": fp}, json=body)
        if r.status_code >= 300:
            raise MediaError(f"{provider}: the job was refused ({_short(r)})")
        j = r.json()
        if not j.get("status_url"):
            raise MediaError(f"{provider}: the job was accepted with no address to follow it")
        return {"request_id": j.get("request_id", ""), "status_url": j["status_url"], "response_url": j.get("response_url", "")}

    def _wait(self, provider: str, key: str, note: dict) -> dict:
        began = self._clock()
        while True:
            r = self._client.get(note["status_url"], headers=_auth(provider, key))
            if r.status_code >= 500 or r.status_code == 429:
                status = {"status": "in_progress"}
            elif r.status_code >= 300:
                raise MediaError(f"{provider}: the job's status could not be read ({_short(r)})")
            else:
                status = r.json()
            state = str(status.get("status", ""))
            if state in DONE:
                if provider == "fal" and note.get("response_url"):
                    res = self._client.get(note["response_url"], headers=_auth(provider, key))
                    if res.status_code >= 300:  # fal reports a failed job as done; its result then answers with an error
                        raise MediaError(f"fal: the result could not be read ({_short(res)})", over=400 <= res.status_code < 500)
                    return res.json()
                return status
            if state in FAILED:
                raise MediaError(over=True, message=f"{provider}: the job failed ({state}{': ' + str(status.get('error'))[:200] if status.get('error') else ''})")
            if self._clock() - began > self._wait_max:
                raise MediaError(f"{provider}: the job took longer than {self._wait_max / 60:.0f} minutes; it is kept, and the next run picks it up")
            self._sleep(self._poll)


def _output_url(result: dict, output: str) -> str:
    """The file address in a finished job (Higgsfield: video.url or images[].url; fal.ai: the same names, or a list of videos)."""
    payload = result.get("payload") if isinstance(result.get("payload"), dict) else result
    if output == "video":
        v = payload.get("video") or (payload.get("videos") or [None])[0]
        return (v or {}).get("url", "") if isinstance(v, dict) else ""
    imgs = payload.get("images") or ([payload["image"]] if isinstance(payload.get("image"), dict) else [])
    return (imgs[0] or {}).get("url", "") if imgs else ""
