"""The paid connectors, against fake services: what is sent, what comes back, what the log is told it cost."""
import json
import wave
from pathlib import Path

import httpx
import pytest

from autopilot import catalog, media, trace


@pytest.fixture
def logged(monkeypatch):
    seen = []
    monkeypatch.setattr(trace, "_add", lambda kind, **f: seen.append({"kind": kind, **f}))
    return seen


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_the_price_list_is_sound():
    d = catalog.data()
    ids = [m["id"] for m in d["models"]]
    assert len(ids) == len(set(ids))
    for m in d["models"]:
        assert catalog.provider_of(m["id"]) in d["providers"], m["id"]
        assert set(m["kinds"]) <= set(catalog.KINDS), m["id"]
        if m.get("price"):
            assert m.get("source", "").startswith("https://"), m["id"]  # every price says where it came from
    for p in d["providers"].values():
        assert set(p["kinds"]) <= set(catalog.KINDS)


def test_costs_come_from_the_service_when_it_says_and_from_the_price_list_otherwise():
    assert catalog.cost("openai:gpt-6.2-sol", {"in": 1_000_000, "out": 100_000}) == {"usd": 3.0, "estimated": True}
    assert catalog.cost("openrouter:some/model", {"in": 5, "out": 5, "usd": 0.0123}) == {"usd": 0.0123, "estimated": False}
    assert catalog.cost("gemini:gemini-helium", {"in": 10**6}) == {"usd": 0.0, "estimated": False}  # free
    assert catalog.cost("claude:opus", {"in": 10**6}) == {"usd": 0.0, "estimated": False}  # on the person's own plan
    assert catalog.cost("elevenlabs:eleven_v4", {"chars": 2000}) == {"usd": 0.16, "estimated": True}
    assert catalog.cost("elevenlabs:music_v2_5", {"seconds": 120}) == {"usd": 0.3, "estimated": True}
    assert catalog.cost("deepseek:anything", {"in": 100}) == {"usd": None, "estimated": True}  # no price known: said so, never 0


def test_tokens_are_read_from_every_kind_of_reply():
    assert catalog.tokens_of({"usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 4, "thoughtsTokenCount": 6}}) == {"in": 10, "out": 10}
    assert catalog.tokens_of({"usage": {"prompt_tokens": 3, "completion_tokens": 2, "cost": 0.5}}) == {"in": 3, "out": 2, "usd": 0.5}
    assert catalog.tokens_of({"usage": {"input_tokens": 7, "output_tokens": 1}}) == {"in": 7, "out": 1}
    assert catalog.tokens_of({"nothing": 1}) == {} and catalog.tokens_of("x") == {}


def test_keys_present_names_services_never_keys():
    env = {"OPENAI_API_KEY": "sk-secret", "CUSTOM_AI_API_KEY": "k", "CLOUDFLARE_AI_TOKEN": "t"}  # custom without address, cloudflare without account
    found = catalog.keys_present(env)
    assert "openai" in found and "custom" not in found and "cloudflare" not in found and "local" in found
    assert "sk-secret" not in json.dumps(found)


def test_an_elevenlabs_voice_writes_a_wav_and_logs_its_characters(tmp_path, logged):
    def handler(r):
        assert r.url.path == "/v1/text-to-speech/voice1" and r.headers["xi-api-key"] == "k"
        assert json.loads(r.content) == {"text": "Hello there.", "model_id": "eleven_v4"}
        return httpx.Response(200, content=b"\0\0" * 24000)
    v = media.ElevenLabsVoice("k", "eleven_v4", "voice1", client=client(handler))
    seconds = v.speak("Hello there.", tmp_path / "a.wav")
    assert seconds == pytest.approx(1.0)
    with wave.open(str(tmp_path / "a.wav")) as w:
        assert w.getframerate() == 24000 and w.getnframes() == 24000
    done = [e for e in logged if e.get("ok")][-1]
    assert done["provider"] == "elevenlabs" and done["used"] == {"chars": 12} and done["usd"] == pytest.approx(12 / 1000 * 0.08)


def test_a_failed_voice_says_why_without_the_key(tmp_path, logged):
    v = media.ElevenLabsVoice("secret-key", "eleven_v4", client=client(lambda r: httpx.Response(401, json={"detail": "invalid api key"})))
    with pytest.raises(media.MediaError) as e:
        v.speak("Hi.", tmp_path / "a.wav")
    assert "401" in str(e.value) and "secret-key" not in str(e.value)


def test_scribe_words_keep_only_words(tmp_path, logged):
    (tmp_path / "a.wav").write_bytes(b"x")
    body = {"words": [{"text": "Hi", "start": 0.1, "end": 0.4, "type": "word"}, {"text": " ", "start": 0.4, "end": 0.5, "type": "spacing"},
                      {"text": "there", "start": 0.5, "end": 0.9, "type": "word"}]}
    words = media.eleven_words(tmp_path / "a.wav", "k", client=client(lambda r: httpx.Response(200, json=body)))
    assert [(w.text, w.start, w.end) for w in words] == [("Hi", 0.1, 0.4), ("there", 0.5, 0.9)]
    assert [e for e in logged if e.get("ok")][-1]["used"] == {"seconds": 0.9}


def test_music_is_saved(tmp_path, logged):
    seen = []
    out = media.eleven_music("calm", 90, tmp_path / "m.mp3", "k",
                             client=client(lambda r: seen.append(json.loads(r.content)) or httpx.Response(200, content=b"m" * 5000)))
    assert out.read_bytes() == b"m" * 5000 and seen[0]["music_length_ms"] == 90000 and seen[0]["model_id"] == "music_v2_5"


class Service:
    """A fake Higgsfield: takes a job, says queued, then completed with a video, and counts what it was asked."""

    def __init__(self, end="completed"):
        self.submitted, self.polls, self.end, self.keys = 0, 0, end, []

    def __call__(self, r):
        if r.url.path.startswith("/estimate/"):
            return httpx.Response(200, json={"usd": "0.56"})
        if r.method == "POST" and r.url.path == "/kling/i2v":
            self.submitted += 1
            self.keys.append(r.headers.get("Idempotency-Key"))
            assert r.headers["Authorization"] == "Key id:secret"
            return httpx.Response(200, json={"status": "queued", "request_id": "r1", "status_url": "https://api.higgsfield.ai/requests/r1/status"})
        if r.url.path == "/requests/r1/status":
            self.polls += 1
            if self.polls < 2:
                return httpx.Response(200, json={"status": "in_progress"})
            if self.end != "completed":
                return httpx.Response(200, json={"status": self.end, "error": "bad"})
            return httpx.Response(200, json={"status": "completed", "video": {"url": "https://cdn.example/v.mp4"}})
        if r.url.host == "cdn.example":
            return httpx.Response(200, content=b"video-bytes")
        return httpx.Response(404)


def test_a_paid_job_is_sent_once_waited_for_and_never_paid_twice(tmp_path, logged):
    svc = Service()
    jobs = media.Jobs(tmp_path / "jobs", client(svc), sleep=lambda s: None)
    body = {"image_url": "https://x/a.jpg", "prompt": "slow push in", "duration": 5}
    out = jobs.run("higgsfield", "id:secret", "kling/i2v", body, "video", tmp_path / "out", role="Make a video shot", seconds=5)
    assert out.read_bytes() == b"video-bytes" and svc.submitted == 1
    again = jobs.run("higgsfield", "id:secret", "kling/i2v", body, "video", tmp_path / "out", role="Make a video shot", seconds=5)
    assert again == out and svc.submitted == 1  # the same shot asked again costs nothing
    done = [e for e in logged if e.get("ok")][-1]
    assert done["usd"] == pytest.approx(0.56) and done["estimated"] is True  # the price quoted before the job, not the charge
    assert svc.keys[0] == media.Jobs.fingerprint("higgsfield", "kling/i2v", body)


def test_a_job_waiting_when_the_run_stopped_is_picked_up_not_sent_again(tmp_path, logged):
    svc = Service()
    body = {"image_url": "https://x/a.jpg"}
    impatient = media.Jobs(tmp_path / "jobs", client(svc), sleep=lambda s: None, clock=iter(range(0, 10**6, 10**4)).__next__, wait_max=1)
    with pytest.raises(media.MediaError, match="kept"):
        impatient.run("higgsfield", "id:secret", "kling/i2v", body, "video", tmp_path / "out", role="r", seconds=5)
    assert svc.submitted == 1
    later = media.Jobs(tmp_path / "jobs", client(svc), sleep=lambda s: None)
    out = later.run("higgsfield", "id:secret", "kling/i2v", body, "video", tmp_path / "out", role="r", seconds=5)
    assert out.exists() and svc.submitted == 1  # waited for the same job


def test_a_failed_job_is_forgotten_so_a_later_try_is_a_new_job(tmp_path, logged):
    svc = Service(end="failed")
    jobs = media.Jobs(tmp_path / "jobs", client(svc), sleep=lambda s: None)
    with pytest.raises(media.MediaError, match="failed"):
        jobs.run("higgsfield", "id:secret", "kling/i2v", {"a": 1}, "video", tmp_path / "out", role="r")
    assert not list((tmp_path / "jobs").glob("*.json"))
    assert [e for e in logged if e.get("ok") is False]


def test_fal_reads_its_result_from_the_response_address(tmp_path, logged):
    def handler(r):
        if r.method == "POST":
            return httpx.Response(200, json={"request_id": "q", "status_url": "https://queue.fal.run/m/requests/q/status",
                                             "response_url": "https://queue.fal.run/m/requests/q"})
        if r.url.path.endswith("/status"):
            return httpx.Response(200, json={"status": "COMPLETED"})
        if r.url.path.endswith("/requests/q"):
            return httpx.Response(200, json={"images": [{"url": "https://cdn.example/p.jpg"}]})
        return httpx.Response(200, content=b"jpeg")
    out = media.Jobs(tmp_path / "jobs", client(handler), sleep=lambda s: None).run("fal", "k", "m", {"prompt": "p"}, "image", tmp_path, role="Draw a picture")
    assert out.read_bytes() == b"jpeg"
    assert [e for e in logged if e.get("ok")][-1]["usd"] is None  # fal didn't say, and the model has no price: shown as unknown


def test_a_rerun_with_a_new_upload_address_finds_the_same_job(tmp_path, monkeypatch):
    svc = Service()
    jobs = media.Jobs(tmp_path / "jobs", client(svc), sleep=lambda s: None)
    uploads = []

    def body():
        uploads.append(1)
        return {"image_url": f"https://x/{len(uploads)}.jpg", "prompt": "slow push in", "duration": 5}

    first = jobs.run("higgsfield", "id:secret", "kling/i2v", body, "video", tmp_path / "out", role="Make a video shot", seconds=5, identity="still-1|5|a")
    again = jobs.run("higgsfield", "id:secret", "kling/i2v", body, "video", tmp_path / "out", role="Make a video shot", seconds=5, identity="still-1|5|a")
    assert first == again and svc.submitted == 1 and len(uploads) == 1  # nothing uploaded or paid the second time
