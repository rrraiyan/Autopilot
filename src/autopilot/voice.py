import base64
import hashlib
import os
import shutil
import subprocess
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

import httpx

from autopilot import calllog, parts, trace, usage
from autopilot.align import MIN_RATIO, AlignerError, Alignment, SentenceTimes, Word, align_chunk, script_words, spread_words

SAMPLE_RATE = 24000
# One TTS call voices whole sections up to about this many words. Measured: one 882-word take drifted from 177 words per
# minute (sections 0-1) down to 141 wpm (section 6), and the next take was back at 187 wpm; shorter takes drift less.
CHUNK_WORDS = 450
PACE_TOLERANCE = 0.04  # a section within 4% of the target pace is left alone
PACE_CLAMP = (0.88, 1.12)  # the most a section is sped up or slowed down
PACE_MAX_WPM = 155  # issue 6 (21 Dec): a lively take read at the median pace felt rushed; the even pace never goes above this
MIN_SENTENCE_HEARD = 0.6  # a sentence with fewer of its words heard than this counts as missing from the recording
TAIL_WORDS = 5  # the last words of a chunk must all be heard: a voice that stops early loses the end
# how a long recording is cut into sentences: a cut goes into a pause that can be heard, never where the word times alone say
PAUSE_MIN = 0.08  # seconds: a shorter dip is a sound inside a word (the closed lips of a "p"), not a pause
PAUSE_REAL = 0.15  # silence is added only inside a pause at least this long; a shorter one is left as it was spoken
PAUSE_OWN = 0.25  # a pause the voice made itself counts towards the added silence once it is longer than this
PAUSE_BACK, PAUSE_ON = 0.4, 0.6  # how far before and after the heard sentence boundary a pause may be (Whisper is mostly early)
HOP = 0.01  # seconds per step when looking for pauses
RETRY_CAP = 30.0  # seconds: the longest a 429/5xx answer may ask us to wait before the one retry
RETRY_DEFAULT = 5.0
VOICE_RETRY_WAIT = 30.0  # seconds before a chunk that failed is asked once more of the same Gemini voice model
FRESH_VOICE = "AUTOPILOT_FRESH_VOICE"  # "1": Redo the voice was asked for, so recordings saved by earlier runs are not used
_sleep = time.sleep
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_URL ="https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class Voice(Protocol):
    def speak(self, text: str, out_path: Path) -> float: ...  # writes a WAV, returns seconds


class KokoroVoice:
    def __init__(self, voice: str = "af_heart", speed: float = 1.0):
        try:
            import numpy
            import soundfile
            from kokoro import KPipeline
        except ImportError as e:
            raise RuntimeError("voice needs the voice extra: run `uv sync --extra voice`") from e
        self._numpy = numpy
        self._soundfile = soundfile
        self._voice = voice
        self._speed = speed
        self.engine, self.voice_name = "kokoro", voice
        self.name = f"{voice}@{speed}"  # part of the recording cache key: another voice or speed records anew
        self._pipeline = KPipeline(lang_code=voice[0])  # a = American English, b = British English

    def speak(self, text: str, out_path: Path) -> float:
        if not text.strip():
            raise ValueError("text is empty")
        chunks = [
            audio.detach().cpu().numpy() if hasattr(audio, "detach") else audio
            for _, _, audio in self._pipeline(text, voice=self._voice, speed=self._speed)
        ]
        if not chunks:
            raise ValueError("no audio produced")
        self._soundfile.write(
            str(out_path), self._numpy.concatenate(chunks), SAMPLE_RATE, subtype="PCM_16"
        )
        return wav_seconds(out_path)


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def _write_wav(path: Path, frames: bytes, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def join_wavs(paths: list[Path], gaps: list[float], out_path: Path) -> None:
    """Join WAV files of the same format, adding gaps[i] seconds of silence after file i."""
    params, frames = None, []
    for path, gap in zip(paths, gaps):
        with wave.open(str(path), "rb") as w:
            if params is None:
                params = w.getparams()
            elif (w.getnchannels(), w.getsampwidth(), w.getframerate()) != params[:3]:
                raise ValueError(f"{path.name} has a different audio format")
            frames.append(w.readframes(w.getnframes()))
        frames.append(b"\0" * (round(gap * params.framerate) * params.sampwidth * params.nchannels))
    with wave.open(str(out_path), "wb") as w:
        w.setparams(params)
        w.writeframes(b"".join(frames))


class VoiceError(Exception):
    pass


def _strip_wav(data: bytes) -> bytes:
    """The sound samples only. Newer Gemini voice models send a whole WAV file (a header, then a metadata chunk after the
    sound); written out as raw sound, the header clicks and the metadata crackles at the end of every line."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    pos = 12
    while pos + 8 <= len(data):
        kind, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        if kind == b"data":
            return data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)  # chunks are padded to an even length
    raise VoiceError("WAV answer has no sound data")


class GeminiVoice:
    """One Gemini text-to-speech model with one prebuilt voice; each speak() is one API request, or two when the first got a 429/5xx."""

    def __init__(self, key: str, model: str, voice: str = "Charon", style_tags: str = "",
                 client: httpx.Client | None = None, timeout: float = 180):  # 900 words took 40 s when measured
        self._key, self._client, self._timeout = key, client, timeout
        self.engine, self.voice_name, self.style_tags = model, voice, style_tags.strip()
        self.name = f"{model}|{voice}|{self.style_tags}"

    def _logged(self, asked: str, how) -> float:
        """Runs one recording and writes it in the video's log."""
        started, since = calllog.timed()
        uid = trace.begin("Speak the lines", "gemini", self.engine, started)
        try:
            seconds = how()
        except Exception as e:
            trace.ai("Speak the lines", "gemini", self.engine, started, since(), False, asked, error=f"{type(e).__name__}: {e}", uid=uid)
            raise
        trace.ai("Speak the lines", "gemini", self.engine, started, since(), True, asked, f"[{seconds:.0f} seconds of speech]", uid=uid)
        return seconds

    def speak(self, text: str, out_path: Path) -> float:
        if not text.strip():
            raise ValueError("text is empty")
        return self._logged(f"Voice: {self.voice_name}. {self.style_tags}\n{text}", lambda: self._speak(text, out_path))

    def _speak(self, text: str, out_path: Path) -> float:
        body = {
            # a style tag in square brackets is not read aloud by the tts models; a spoken prefix would be
            "contents": [{"parts": [{"text": f"{self.style_tags} {text}".strip()}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice_name}}},
            },
        }
        for attempt in (0, 1):  # a busy or failing server (429, 5xx) gets one more try after a short wait
            try:
                usage.count("voice")
                r = (self._client or httpx).post(
                    GEMINI_URL.format(model=self.engine), headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout,
                )
            except httpx.HTTPError as e:  # the message may carry the request URL: keep only the kind of error
                raise VoiceError(f"{self.engine}: request failed ({type(e).__name__})") from None
            if attempt == 0 and (r.status_code == 429 or r.status_code >= 500):
                try:
                    wait = float(r.headers.get("retry-after", RETRY_DEFAULT))
                except ValueError:
                    wait = RETRY_DEFAULT
                _sleep(max(0.0, min(wait, RETRY_CAP)))
                continue
            break
        if r.status_code != 200:
            raise VoiceError(f"{self.engine}: HTTP {r.status_code}")
        try:
            pcm = base64.b64decode(r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        except (KeyError, IndexError, TypeError, ValueError):
            try:  # 16 Dec: gemini-3.1-flash-tts-preview answered finishReason SAFETY to plain history narration
                why = r.json()["candidates"][0].get("finishReason") or "none"
            except Exception:
                why = "unreadable"
            raise VoiceError(f"{self.engine}: no audio in the answer (finishReason {why})") from None
        pcm = _strip_wav(pcm)
        if len(pcm) < SAMPLE_RATE or len(pcm) % 2:  # under half a second, or not whole 16-bit samples
            raise VoiceError(f"{self.engine}: bad audio ({len(pcm)} bytes)")
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        return wav_seconds(out_path)

    def speak_lines(self, lines: list[tuple[str, str]], out_path: Path) -> float:
        asked = "\n".join(f"{text}  ({delivery})" if delivery else text for text, delivery in lines)
        return self._logged(f"Voice: {self.voice_name}. {self.style_tags}\n{asked}", lambda: self._speak_lines(lines, out_path))

    def _speak_lines(self, lines: list[tuple[str, str]], out_path: Path) -> float:
        """Several lines in one request, each with its own delivery, as Google documents for the 3.x voice models:
        the text holds only the words to speak, each line's delivery goes in its own style field, and a <long pause>
        tag sits between lines. Directions written into the text (as in speak()) were read aloud or set off ad-libs."""
        persona = self.style_tags.strip("[] ")
        content = []
        for n, (text, delivery) in enumerate(lines):
            if n:
                content.append({"type": "text", "text": "<long pause>"})
            style = "; ".join(x for x in (delivery, persona) if x)
            item = {"type": "text", "text": text}
            if style:
                item["annotations"] = [{"type": "speech_metadata", "style": style}]
            content.append(item)
        body = {"model": self.engine, "input": [{"type": "user_input", "content": content}],
                "response_format": {"type": "audio"}, "generation_config": {"speech_config": [{"voice": self.voice_name}]}}
        for attempt in (0, 1):
            try:
                usage.count("voice")
                r = (self._client or httpx).post(INTERACTIONS_URL, headers={"x-goog-api-key": self._key}, json=body,
                                                 timeout=self._timeout)
            except httpx.HTTPError as e:
                raise VoiceError(f"{self.engine}: request failed ({type(e).__name__})") from None
            if attempt == 0 and (r.status_code == 429 or r.status_code >= 500):
                _sleep(RETRY_DEFAULT)
                continue
            break
        if r.status_code != 200:
            raise VoiceError(f"{self.engine}: HTTP {r.status_code}")
        try:
            audio = [c for step in r.json()["steps"] for c in step.get("content", []) if c.get("type") == "audio"]
            pcm = _strip_wav(base64.b64decode(audio[0]["data"]))
        except (KeyError, IndexError, TypeError, ValueError):
            raise VoiceError(f"{self.engine}: no audio in the answer") from None
        if len(pcm) < SAMPLE_RATE or len(pcm) % 2:
            raise VoiceError(f"{self.engine}: bad audio ({len(pcm)} bytes)")
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        return wav_seconds(out_path)


@dataclass
class Narration:
    """Every sentence as its own WAV, with when each word is spoken inside that file."""
    paths: list[list[Path]] = field(default_factory=list)
    lengths: list[list[float]] = field(default_factory=list)
    words: list[list[list[Word]]] = field(default_factory=list)  # per sentence; seconds from the start of its file
    engine: str = ""
    voice: str = ""
    calls: int = 0
    note: str = ""  # e.g. word times were estimated because no aligner could load
    issues: list[str] = field(default_factory=list)  # sentences the recording lacks: the caller reports each as Issue("media", ...)
    pace: dict = field(default_factory=dict)  # {"target_wpm", "before": {section: wpm}, "after": {section: wpm}} from even_pace
    # per sentence: the seconds of real silence at the cut after it, None when the voice ran on without a pause. Empty: every
    # sentence was recorded on its own, so the usual silence goes after each
    pauses: list[list[float | None]] = field(default_factory=list)

    def gaps(self, sentence: float, section: float, apart: bool = False) -> list[list[float]]:
        """Seconds of silence to add after each sentence (`section` after the last of a section). What the voice already
        paused counts, and where it ran on nothing is added: silence there would land inside a word.
        `apart`: every section is a video of its own (reels), so its end always gets silence."""
        out = []
        for n, lengths in enumerate(self.lengths):
            row = [section if j == len(lengths) - 1 else sentence for j in range(len(lengths))]
            if self.pauses:
                row = [0.0 if own is None else min(gap, max(0.0, gap + PAUSE_OWN - own)) for gap, own in zip(row, self.pauses[n])]
                if apart and row and self.pauses[n][-1] is None:
                    row[-1] = section
            out.append(row)
        return out

    def info(self) -> dict:
        return {"engine": self.engine, "voice": self.voice, "calls": self.calls, **({"note": self.note} if self.note else {}),
                **({"pace": self.pace} if self.pace else {})}


def _section_pace(out: "Narration", n: int) -> float | None:
    """Words per second the section is spoken at: first word start to last word end per sentence, else the WAV length."""
    count, seconds = 0, 0.0
    for words, length in zip(out.words[n], out.lengths[n]):
        count += len(words)
        seconds += (words[-1].end - words[0].start) if words else length
    return count / seconds if count and seconds > 0 else None


def _stretch_wav(src: Path, dst: Path, factor: float) -> None:
    from autopilot.checks import ffmpeg_exe

    r = subprocess.run(
        [ffmpeg_exe(), "-y", "-v", "error", "-i", str(src), "-filter:a", f"atempo={factor:.5f}",
         "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
        capture_output=True, text=True, timeout=120,
    )
    if r.returncode != 0 or not dst.exists():
        raise RuntimeError((r.stderr or "ffmpeg failed").strip().splitlines()[-1][:120] if (r.stderr or "").strip() else "ffmpeg failed")


def _cut_again(stretched: Path, out: "Narration", n: int) -> None:
    """Cut a stretched section back into its sentences at the same moments, and move the word times and pauses with them."""
    with wave.open(str(stretched), "rb") as w:
        rate, frames, width = w.getframerate(), w.readframes(w.getnframes()), w.getsampwidth() * w.getnchannels()
    old = out.lengths[n]
    # the stretched file's real length (atempo misses length/factor by 10-20 ms), so the timeline matches the sound
    ratio = sum(old) / (len(frames) // width / rate)
    edges, t = [0], 0.0
    for length in old:
        t += length
        edges.append(round(t / ratio * rate))
    for j, path in enumerate(out.paths[n]):
        _write_wav(path, frames[edges[j] * width : edges[j + 1] * width], rate)
        old[j] = wav_seconds(path)
        if j < len(out.words[n]):
            for w in out.words[n][j]:
                w.start, w.end = w.start / ratio, w.end / ratio
    if out.pauses:
        out.pauses[n] = [p and p / ratio for p in out.pauses[n]]


def even_pace(out: "Narration", max_wpm: float | None = None) -> "Narration":
    """Give every section the narration's median pace (at most `max_wpm`) by time-stretching its sound (pitch kept).
    A section is never sped up past the pace it was read at when that pace is already above `max_wpm`. Never raises."""
    paces = {n: _section_pace(out, n) for n in range(len(out.paths))}
    paces = {n: p for n, p in paces.items() if p}
    if len(paces) < 2:
        return out
    ordered = sorted(paces.values())
    mid = len(ordered) // 2
    target = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    if max_wpm:
        target = min(target, max_wpm / 60)
    after, changed = dict(paces), []
    for n, pace in paces.items():
        if abs(pace - target) / target <= PACE_TOLERANCE:
            continue
        factor = min(max(target / pace, PACE_CLAMP[0]), PACE_CLAMP[1])
        whole, tmp = out.paths[n][0].with_name(f"s{n}_whole.wav"), out.paths[n][0].with_name(f"s{n}_pace.wav")
        try:  # the section is stretched in one piece: done sentence by sentence, every join would get an audible edge
            join_wavs(out.paths[n], [0.0] * len(out.paths[n]), whole)
            _stretch_wav(whole, tmp, factor)
            _cut_again(tmp, out, n)
        except Exception as e:  # ffmpeg missing, a bad file, a timeout: keep the section as it was
            print(f"Voice pace: section {n} left as is ({str(e) or type(e).__name__})")
            calllog.degrade("voice_pace", f"section {n} could not be sped up or slowed to the median pace ({str(e) or type(e).__name__}); it keeps its own pace")
            continue
        finally:
            whole.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
        after[n] = pace * factor
        changed.append((n, factor))
    out.pace = {"target_wpm": round(target * 60), "before": {n: round(p * 60) for n, p in paces.items()},
                "after": {n: round(p * 60) for n, p in after.items()}}
    if changed:
        print(f"Voice pace: target {round(target * 60)} wpm; sections {', '.join(str(n) for n, _ in changed)} adjusted "
              f"({', '.join(f'{(f - 1) * 100:+.0f}%' for _, f in changed)})")
    else:
        print("Voice pace: even (all within 4%)")
    return out


def cache_key(engine: str, voice: str, style: str, text: str) -> str:
    return hashlib.sha1(f"{engine}|{voice}|{style}|{text}".encode("utf-8")).hexdigest()


def speak_cached(voice: Voice, text: str, path: Path, cache: Path | None) -> bool:
    """Speak one sentence, reusing an earlier recording of the same words by the same voice. True when it spoke anew."""
    if cache is None:
        voice.speak(text, path)
        return True
    key = hashlib.sha1(f"{type(voice).__name__}|{getattr(voice, 'name', '')}|{text}".encode("utf-8")).hexdigest()
    saved = cache / f"{key}.wav"
    if saved.exists() and os.environ.get(FRESH_VOICE) != "1":
        shutil.copyfile(saved, path)
        return False
    cache.mkdir(parents=True, exist_ok=True)
    voice.speak(text, path)
    shutil.copyfile(path, saved)
    return True


def voice_sentences(voice: Voice, texts: list[list[str]], work: Path, cache: Path | None) -> Narration:
    """One sentence at a time; word times are spread over each sentence by letter count."""
    out = Narration(
        engine=getattr(voice, "engine", type(voice).__name__.lower()),
        voice=getattr(voice, "voice_name", getattr(voice, "name", "")),
    )
    for n, lines in enumerate(texts):
        out.paths.append([])
        out.lengths.append([])
        out.words.append([])
        for j, line in enumerate(lines):
            path = work / f"s{n}_{j}.wav"
            out.calls += speak_cached(voice, line, path, cache)
            length = wav_seconds(path)  # the real length, not the reported one
            out.paths[-1].append(path)
            out.lengths[-1].append(length)
            out.words[-1].append(spread_words(line, 0.0, length))
    return out


def narrate(voice, texts: list[list[str]], work: Path, cache: Path | None) -> Narration:
    if hasattr(voice, "voice_script"):
        return voice.voice_script(texts, work, cache)
    return voice_sentences(voice, texts, work, cache)


def make_chunks(texts: list[list[str]], cap: int = CHUNK_WORDS) -> list[list[tuple[int, int, str]]]:
    """Whole sections together up to `cap` words; a section longer than that is cut between sentences.

    Each chunk is a list of (section, sentence, text).
    """
    units = []
    for n, lines in enumerate(texts):
        unit, count = [], 0
        for j, line in enumerate(lines):
            w = len(line.split())
            if unit and count + w > cap:
                units.append(unit)
                unit, count = [], 0
            unit.append((n, j, line))
            count += w
        if unit:
            units.append(unit)
    chunks, current, size = [], [], 0
    for unit in units:
        w = sum(len(t.split()) for _, _, t in unit)
        if current and size + w > cap:
            chunks.append(current)
            current, size = [], 0
        current += unit
        size += w
    if current:
        chunks.append(current)
    return chunks


def chunk_text(chunk: list[tuple[int, int, str]]) -> str:
    """The sentences of a chunk as one text: a blank line wherever a new section starts."""
    out, last = [], None
    for n, _, line in chunk:
        out.append(("\n\n" if n != last else " ") + line if last is not None else line)
        last = n
    return "".join(out)


def aligner_available() -> bool:
    """Load the speech-to-text model once, before any paid TTS call. True when words can be matched to the recording."""
    if os.environ.get("GROQ_API_KEY"):
        return True  # Groq does the listening; the local model is only its fallback
    try:
        from autopilot import align

        if "m" not in align._model:
            from faster_whisper import WhisperModel

            align._model["m"] = WhisperModel(align.WHISPER_MODEL, device="cpu", compute_type="int8")
        return True
    except Exception as e:
        print(f"Alignment model unavailable ({type(e).__name__}): {e}")
        return False


def estimated_alignment(path: Path, lines: list[str]) -> Alignment:
    """Word times spread by letter count over the whole recording, for when nothing can listen to it."""
    words = spread_words(" ".join(script_words(" ".join(lines))), 0.0, wav_seconds(path))
    sentences, flags, i = [], [], 0
    for line in lines:
        n = len(script_words(line))
        got = words[i : i + n]
        i += n
        sentences.append(SentenceTimes(got[0].start, got[-1].end, got) if got else SentenceTimes(0.0, 0.0, []))
        flags.append([True] * n)
    return Alignment(1.0, sentences, flags)


def missing_sentences(alignment: Alignment, lines: list[str]) -> list[int]:
    """Sentences with under 60% of their words heard, and the last sentence if the chunk's last 5 words are not all heard."""
    flags = alignment.matched
    if len(flags) != len(lines):
        return []  # an aligner that does not say which words it matched
    bad = [k for k, f in enumerate(flags) if f and sum(f) / len(f) < MIN_SENTENCE_HEARD]
    tail = [x for f in flags for x in f][-TAIL_WORDS:]
    if tail and not all(tail):
        last = max(k for k, f in enumerate(flags) if f)
        if last not in bad:
            bad.append(last)
    return sorted(bad)


class Quiet:
    """Where a recording is silent, found in the sound itself."""

    def __init__(self, frames: bytes, rate: int):
        import numpy as np

        pcm = np.frombuffer(frames[: len(frames) // 2 * 2], np.int16).astype(np.float32)
        self.hop, self.total = max(1, round(HOP * rate)) / rate, len(pcm) / rate
        size = max(1, round(HOP * rate))
        n = len(pcm) // size
        self.loud = np.sqrt(np.mean(pcm[: n * size].reshape(n, size) ** 2, axis=1)) if n else np.zeros(0)
        speech, floor = (np.percentile(self.loud, 95), np.percentile(self.loud, 5)) if n else (0.0, 0.0)
        # quiet is far below the speech; a recording with some hiss gets a higher line, but never one that soft speech is under
        self.line = min(max(40.0, speech * 0.02, floor * 2), max(40.0, speech * 0.06))
        self.pauses, start = [], None  # (start, end) in seconds
        for k in range(n + 1):
            if k < n and self.loud[k] < self.line:
                start = k if start is None else start
            elif start is not None:
                if PAUSE_MIN <= (k - start) * self.hop and k - start < n:  # a recording that is all silence has no pauses
                    self.pauses.append((start * self.hop, k * self.hop))
                start = None

    def between(self, end: float, start: float, lo: float, hi: float) -> tuple[float, float] | None:
        """The pause between a sentence heard to end at `end` and one heard to start at `start`, looked for from `lo` to `hi`.
        A long pause wins over a short one, and a near one over one further away. None when the voice ran on."""
        a, b = min(end, start), max(end, start)

        def score(p):
            away = max(0.0, p[0] - b, a - p[1])
            short = 0.2 if p[1] - p[0] < PAUSE_REAL else 0.0  # perhaps only the closed lips of a "p"
            return min(p[1] - p[0], 0.6) - short - 0.8 * away

        near = [p for p in self.pauses if lo < (p[0] + p[1]) / 2 < hi and p[1] > a - PAUSE_BACK and p[0] < b + PAUSE_ON]
        # a real pause right where the boundary was heard wins: "But, ..." has a longer one after its first word
        there = [p for p in near if p[1] - p[0] >= PAUSE_REAL and p[1] > a and p[0] < b]
        return max(there, key=lambda p: p[1] - p[0]) if there else max(near, key=score, default=None)

    def quietest(self, a: float, b: float) -> float:
        """The quietest moment from a to b (seconds), the one nearest the middle when several are as quiet."""
        lo, hi = max(0, int(a / self.hop)), min(len(self.loud), int(b / self.hop) + 1)
        if hi <= lo:
            return min(max(a, 0.0), self.total)
        middle = (lo + hi - 1) / 2
        return (min(range(lo, hi), key=lambda k: (self.loud[k], abs(k - middle))) + 0.5) * self.hop

    def speech(self) -> tuple[float, float]:
        """When the first sound starts and the last one ends."""
        voiced = (self.loud >= self.line).nonzero()[0]
        return (voiced[0] * self.hop, (voiced[-1] + 1) * self.hop) if len(voiced) else (0.0, self.total)


class VoiceSlot:
    """The channel's voice order. Gemini models voice the script in big chunks; Kokoro is the whole-video fallback.

    One video is voiced by one engine. If a model cannot finish every chunk (any error, bad audio, or words
    heard that do not match the script) the whole script starts again with the next Gemini model, then with
    Kokoro, so one video never mixes voices.
    """

    def __init__(self, gemini: list[GeminiVoice], kokoro: Callable[[], Voice] | None,
                 align: Callable[[Path, list[str]], Alignment] = align_chunk, cap: int = CHUNK_WORDS,
                 aligner_ready: Callable[[], bool] | None = None):
        self.gemini, self._kokoro, self._align, self._cap = gemini, kokoro, align, cap
        self._ready = aligner_ready or (aligner_available if align is align_chunk else (lambda: True))
        self.name = "slot:" + ",".join(v.name for v in gemini) + ("+kokoro" if kokoro else "")
        self._spent = 0  # Gemini requests made by the current script
        self._used = ""  # the engine that voiced the last script: the next one (the reels) starts with it, so one video never has two voices
        self._made: set[str] = set()  # the saved recordings this run made or used
        self._listen = True  # False when no aligner could load: Gemini audio is kept and timed by letter count

    def _kokoro_may(self) -> bool:
        return self._kokoro is not None and os.environ.get("AUTOPILOT_ALLOW_KOKORO") == "1"

    def voice_script(self, texts: list[list[str]], work: Path, cache: Path | None) -> Narration:
        self._spent = 0
        fell, tried = False, []  # Kokoro is reached only after Gemini failed (a profile with no Gemini voice, or a video Kokoro already voiced, is on purpose)
        if self.gemini and self._used != "kokoro":
            self._listen = self._ready()  # before the first paid request, so a missing model cannot waste quota
            if not self._listen:
                print("WARNING: no speech-to-text model: Gemini audio is kept and word times are estimated by letter count")
            # the engine that voiced the long video goes first, so the reels sound like it
            engines = sorted(self.gemini, key=lambda g: g.engine != self._used)
            for n, v in enumerate(engines):
                last_resort = n == len(engines) - 1 and not self._kokoro_may()  # nobody is left to read it: a small flaw is reported, not fatal
                try:
                    out = self._gemini_script(v, texts, work, cache, last_resort)
                    self._used = v.engine
                    return out
                except AlignerError:
                    raise  # nothing could listen to the recording: another voice would not help
                except Exception as e:  # quota, server error, timeout, bad audio: the whole script goes to the next engine
                    if n + 1 < len(engines):
                        trace.switch("Speak the lines", f"{getattr(v, 'provider', 'gemini')}:{v.engine}",
                                     f"{getattr(engines[n + 1], 'provider', 'gemini')}:{engines[n + 1].engine}", trace.why(e), f"{type(e).__name__}: {e}")
                    tried.append(f"{v.engine}: {str(e).replace(f'{v.engine}: ', '', 1)}")
                    print(f"Voice {v.engine} gave up ({type(e).__name__}: {e}); voicing the whole video again with the next engine")
            fell = True
        if self._kokoro is None:
            raise VoiceError("no voice engine could voice the script" + (f" ({'; '.join(tried)})" if tried else ""))
        if fell:
            if not self._kokoro_may():
                raise VoiceError("every Gemini voice model failed and the Kokoro fallback is off (a different, flatter voice): "
                                 f"set AUTOPILOT_ALLOW_KOKORO=1 to allow it. What happened: {'; '.join(tried)}")
            calllog.degrade("voice", "every Gemini voice model failed; the whole video is voiced by Kokoro (AUTOPILOT_ALLOW_KOKORO=1)")
        result = voice_sentences(self._kokoro(), texts, work, cache)
        self._used = "kokoro" if self.gemini else self._used
        result.calls += self._spent  # the failed Gemini requests still used quota
        return result

    def _gemini_script(self, v: GeminiVoice, texts: list[list[str]], work: Path, cache: Path | None,
                       last_resort: bool = False) -> Narration:
        out = Narration(paths=[[] for _ in texts], lengths=[[] for _ in texts], words=[[] for _ in texts],
                        pauses=[[] for _ in texts])
        for number, chunk in enumerate(make_chunks(texts, self._cap)):
            text, lines = chunk_text(chunk), [t for _, _, t in chunk]
            try:
                path, alignment, missing = self._voice_chunk(v, text, lines, work / f"chunk{number}.wav", cache, last_resort)
            except VoiceError as e:
                raise VoiceError(f"chunk {number + 1}: {e}") from None
            out.issues += [f"voice: this sentence is missing from the recording: {lines[k][:80]!r}" for k in missing]
            self._slice(path, alignment, chunk, work, out)
        if not self._listen:
            out.note = "word times estimated by letter count (no speech-to-text model could load)"
        out.engine, out.voice, out.calls = v.engine, v.voice_name, self._spent
        return even_pace(out, PACE_MAX_WPM)

    def _speak(self, v: GeminiVoice, text: str, path: Path) -> None:
        """One request for a chunk; when it fails, once more after VOICE_RETRY_WAIT s on the same model (the next model only after that)."""
        self._spent += 1
        try:
            v.speak(text, path)
        except VoiceError as e:
            if "SAFETY" in str(e):  # a refusal will not change in 30 s (a 429 may: per-minute limits pass)
                raise
            print(f"Voice {v.engine}: {e}; waiting {VOICE_RETRY_WAIT:g} s and asking the same model once more")
            _sleep(VOICE_RETRY_WAIT)
            self._spent += 1
            v.speak(text, path)

    def _voice_chunk(self, v: GeminiVoice, text: str, lines: list[str], path: Path, cache: Path | None,
                     last_resort: bool = False):
        """Returns (wav, alignment, indexes of sentences still missing). Missing ones are accepted only as a last resort."""
        saved = cache / f"{cache_key(v.engine, v.voice_name, v.style_tags, text)}.wav" if cache else None
        fresh = os.environ.get(FRESH_VOICE) == "1" and saved is not None and str(saved) not in self._made  # asked to record again: only this run's own takes count
        why = ""
        for attempt in (0, 1):  # a recording that does not match the script is made once more, then given up
            if attempt == 0 and saved is not None and saved.exists() and not fresh:
                shutil.copyfile(saved, path)
            else:
                self._speak(v, text, path)
            if self._listen:
                alignment = self._align(path, lines)
                missing = missing_sentences(alignment, lines)
            else:
                alignment, missing = estimated_alignment(path, lines), []
            matches = alignment.ratio >= MIN_RATIO and not alignment.extra
            if matches and (not missing or (last_resort and attempt == 1)):
                if saved is not None and (attempt or fresh or not saved.exists()) and not missing:  # a new take replaces a bad saved one
                    cache.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, saved)
                if saved is not None and saved.exists():
                    self._made.add(str(saved))
                    parts.keep_take(saved)
                return path, alignment, missing
            if alignment.extra:
                why = f"it added words that are not in the script: {alignment.extra[:120]!r}"
            elif matches:
                why = f"{len(missing)} sentence(s) missing or cut short in the recording: {lines[missing[0]][-80:]!r}"
            else:
                why = f"the words heard match the script only {alignment.ratio:.0%}"
            print(f"Voice {v.engine}: {why}")
            parts.rejected_take(path, v.engine, why)
        raise VoiceError(f"{v.engine}: recording does not match the script ({why})")

    @staticmethod
    def _slice(path: Path, alignment: Alignment, chunk, work: Path, out: Narration) -> None:
        """Cut the chunk's recording into one WAV per sentence, each cut in the middle of the pause between two sentences.

        The word times only say where to look: they are often a few tenths of a second off, and a cut placed by them alone
        lands inside a word. The pieces follow each other without loss, so where no pause is found the cut cannot be heard."""
        with wave.open(str(path), "rb") as w:
            rate, frames = w.getframerate(), w.readframes(w.getnframes())
        width, times = 2, alignment.sentences
        sound = Quiet(frames, rate)
        first, last = sound.speech()
        # all of the first and last word: the sound is followed, but not to a stray noise far from the speech
        head = max(0.0, max(min(first, times[0].start), times[0].start - 1.0) - 0.1)
        tail = min(sound.total, min(max(last, times[-1].end), times[-1].end + 1.5) + 0.2)
        cuts, silent = [head], [(head, max(head, min(first, times[0].start + 1.0)))]
        for k in range(len(times) - 1):
            before, after = times[k], times[k + 1]
            lo = max(cuts[-1], min(before.start, before.end - 0.05))
            hi = max(after.end, after.start + 0.05) if k + 2 < len(times) else tail
            pause = sound.between(before.end, after.start, lo, hi)
            cut = sum(pause) / 2 if pause else sound.quietest(max(lo, min(before.end, after.start) - 0.1), max(before.end, after.start) + 0.1)
            cut = min(max(cut, cuts[-1] + 0.05), max(tail - 0.05, cuts[-1] + 0.05))
            cuts.append(cut)
            silent.append(pause or (cut, cut))
        cuts.append(max(tail, cuts[-1] + 0.05))
        silent.append((max(min(last, tail), cuts[-2]), cuts[-1]))
        for k, ((n, j, _), t) in enumerate(zip(chunk, times)):
            lo, hi = cuts[k], cuts[k + 1]
            piece = work / f"s{n}_{j}.wav"
            _write_wav(piece, frames[round(lo * rate) * width : round(hi * rate) * width], rate)
            length = wav_seconds(piece)
            spoken = max(0.0, silent[k][1] - lo), min(length, silent[k + 1][0] - lo)  # no word is said in the silence at either end
            if spoken[1] <= spoken[0]:
                spoken = 0.0, length
            own = silent[k + 1][1] - silent[k + 1][0]
            out.paths[n].append(piece)
            out.lengths[n].append(length)
            # after the last sentence comes another recording, so silence can always be added there
            out.pauses[n].append(own if own >= PAUSE_REAL or k + 1 == len(times) else None)
            out.words[n].append([Word(x.text, *(min(max(v - lo, spoken[0]), spoken[1]) for v in (x.start, x.end))) for x in t.words])
