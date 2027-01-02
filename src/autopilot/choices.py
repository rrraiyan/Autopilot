"""Which AI does which step. The dashboard's "AIs" page holds the choices of the person whose engine this is; a step without
a choice runs on the first AI of its list here, which is how things were set up before there was a choice.

When an AI fails or its allowance is used up, the next one of the list takes over and the log says so. Claude on a plan is
always the Claude signed in on this engine, so work never runs on another person's Claude.

Every step's dropdown offers every AI in ais.json that can do that kind of work (catalog.py), paid ones included; a service
marked any_model also takes a model id typed on the dashboard. Nothing paid is used unless someone picks it: the usual
lists ("order") are free.
"""
import os
import time
from contextlib import contextmanager

from autopilot import catalog, trace

OPUS, SONNET, HAIKU = "claude:opus", "claude:sonnet", "claude:haiku"
HELIUM, HYDROGEN, G38, G36 = "gemini:gemini-helium", "gemini:gemini-4-hydrogen", "gemini:gemini-3.8-flash", "gemini:gemini-3.6-flash"
LITE = "gemini:gemini-3.5-flash-lite"
GLM, NEMOTRON = "openrouter:z-ai/glm-5.3:free", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"
TTS, TTS_LITE = "gemini:gemini-3.8-flash-tts", "gemini:gemini-3.8-flash-lite-tts"


def _options(kind: str, only: tuple[str, ...] = ()) -> tuple[str, ...]:
    return tuple(m["id"] for m in catalog.of_kind(kind) if not only or catalog.provider_of(m["id"]) in only)


TEXT = _options("text")
STORY = {"kind": "text", "options": TEXT, "order": (OPUS, SONNET, G38, G36, GLM)}  # order: today's AI first, then who takes over
JOBS = {
    "show.write": STORY, "show.judge": STORY, "show.check": STORY, "show.direct": STORY, "show.shorts": STORY,
    "show.ideas": STORY, "show.create": STORY, "show.season": STORY,
    # a show's cast speaks in Gemini's named voices, so only Gemini's voice models can speak for them (for now)
    "show.voice": {"kind": "voice", "options": _options("voice", ("gemini",)), "order": (TTS, TTS_LITE), "providers": ("gemini",)},
    "show.listen": {"kind": "listen", "options": _options("listen"), "order": (G36, HELIUM, HYDROGEN, LITE), "providers": ("gemini",)},
    # the explainers' own lists of stand-ins are in __main__.py and providers.py; a choice goes in front of them
    "explainer.write": {"kind": "text", "options": TEXT, "order": ()},
    "explainer.check": {"kind": "text", "options": TEXT, "order": ()},
    "explainer.pictures": {"kind": "vision", "options": _options("vision"), "order": ()},
    "explainer.voice": {"kind": "voice", "options": _options("voice"), "order": ()},
    "explainer.draw": {"kind": "image", "options": _options("image"), "order": ()},
    "explainer.timing": {"kind": "timing", "options": _options("timing"), "order": ()},
    "explainer.music": {"kind": "music", "options": _options("music"), "order": ()},
    "explainer.video": {"kind": "video", "options": _options("video"), "order": ()},
    "explainer.edit": {"kind": "edit", "options": _options("edit"), "order": ()},
    "learn.rules": {"kind": "text", "options": TEXT, "order": (G38, G36, LITE, GLM)},
}
# the writing AIs from the strongest down. When a chosen one fails, the next one below it takes over, so a step never drops
# straight from a strong AI to the smallest
STRENGTH = (OPUS, SONNET, HAIKU, HELIUM, HYDROGEN, G38, G36, NEMOTRON, GLM, LITE)
NAMES = {"show.write": "Write the script", "show.judge": "Judge the script", "show.check": "Check the story", "show.direct": "Direct the lines",
         "show.shorts": "Pick the Shorts", "show.ideas": "Suggest episode ideas", "show.create": "Create the show", "show.season": "Plan the story",
         "show.voice": "Speak the lines", "show.listen": "Listen to the recordings",
         "learn.rules": "Learn from your comments"}


def allowed(job: str, ai: str) -> bool:
    """A choice the step can take: one of its options, or a model id typed for a service of the right kind that takes any model."""
    j = JOBS.get(job)
    if not j or not isinstance(ai, str) or ":" not in ai:
        return False
    if ai in j["options"]:
        return True
    m = catalog.model(ai)
    return bool(m and m.get("typed") and j["kind"] in m["kinds"]
                and (not j.get("providers") or catalog.provider_of(ai) in j["providers"]))


NO_CLAUDE = "AUTOPILOT_NO_CLAUDE"  # set for work that its owner did not start: it must not run on their Claude
AGAIN = 20.0  # seconds before a failed AI is asked once more


class NotConnected(RuntimeError):
    """This engine has no key or sign-in for the AI."""


def dashboard():
    from autopilot.sitcom.dashboard import Dashboard, _setting
    return Dashboard(token=_setting("DASHBOARD_ENGINE_TOKEN") or _setting("ENGINE_TOKEN"))


_usual = False


@contextmanager
def usual():
    """What is set up in here runs on the usual, free AIs, whatever is picked on the dashboard: for work promised to be free."""
    global _usual
    was, _usual = _usual, True
    try:
        yield
    finally:
        _usual = was


def picks() -> dict[str, str]:
    """The choices on the dashboard, read afresh for each step so that a change counts from the next step on."""
    if _usual or os.environ.get(trace.OFF) == "0":
        return {}
    got = (dashboard()._call("/api/ais") or {}).get("choices")
    return {j: a for j, a in got.items() if allowed(j, a)} if isinstance(got, dict) else {}


def picked(job: str) -> str:
    """The AI chosen for a step ("provider:model"), or "" for today's setup."""
    return picks().get(job, "")


def below(ai: str) -> list[str]:
    """The free AIs weaker than `ai`, strongest first. Claude is never a stand-in: it runs on a person's own plan, only when
    they picked it. An AI that isn't in the list (a paid or typed one) is taken as the strongest."""
    free = [a for a in STRENGTH if not a.startswith("claude:")]
    return free if ai not in free else free[free.index(ai) + 1:]


def order(job: str) -> list[str]:
    """The AIs for a step, best first: the chosen one, then the usual ones."""
    first = picked(job)
    return [*([first] if first else []), *(a for a in JOBS[job]["order"] if a != first)]


def text_ai(ai: str, role: str, env=None, timeout: float = 360, waits: tuple = ()):
    """The model behind "provider:model"; `waits`: seconds before each further try of a busy one. Raises NotConnected when this engine cannot use it."""
    env = os.environ if env is None else env
    provider, _, model = ai.partition(":")
    if provider == "claude":
        if env.get(NO_CLAUDE):
            raise NotConnected("not connected: Claude is only used on work its own owner asked for")
        from autopilot.claude_cli import ClaudeCLI, ClaudeError, find_claude, key_problem
        if key_problem(env):
            raise NotConnected(f"not connected: {key_problem(env)}")
        try:
            find_claude()
        except ClaudeError as e:
            raise NotConnected(f"not connected: {e}") from None
        return ClaudeCLI(model, role=role)
    if provider == "gemini" and env.get("GEMINI_API_KEY"):
        from autopilot.llm import GeminiLLM
        return GeminiLLM(env["GEMINI_API_KEY"], model, role=role, timeout=timeout, waits=waits)
    p = catalog.providers().get(provider, {})
    key = env.get(p.get("key", "")) if p.get("key") else ""
    if provider == "anthropic" and key:
        from autopilot.providers import AnthropicLLM
        return AnthropicLLM(model, key, role=role, timeout=timeout, waits=waits, base_url=p["base_url"])
    if provider in ("openrouter", "openai", "deepseek", "mistral", "groq", "custom") and key:
        from autopilot.providers import OpenAIStyleLLM, Provider
        base = env.get(p["base_url_key"], "") if p.get("base_url_key") else p.get("base_url", "")
        if not base:
            raise NotConnected(f"not connected: no address for {provider} ({p.get('base_url_key')})")
        extra = {}
        if provider == "openrouter" and "nemotron" in model:
            extra = {"response_format": None}  # the free Nemotron does not take "answer in JSON" as a setting; the prompt asks for it anyway
        if provider == "openai":
            extra = {"temperature": None}  # OpenAI's thinking models take only their own temperature
        return OpenAIStyleLLM(Provider(provider, base.rstrip("/"), model, p["key"], extra), key, role=role, timeout=timeout, waits=waits)
    raise NotConnected(f"not connected: no key for {provider}" + (f" ({p['key']})" if p.get("key") else ""))


class Chain:
    """Several AIs for one step. The first answers; when it fails (asked twice), the next one answers instead and the log
    says why. One whose allowance is used up or that isn't connected is not asked again in this run."""

    def __init__(self, models: list, role: str = "", sleep=time.sleep):
        self.models, self.role, self._sleep = list(models), role, sleep

    @property
    def calls(self) -> int:
        return sum(getattr(m, "calls", 0) for m in self.models)

    def _one(self, m, prompt: str) -> str:
        try:
            return m.complete(prompt)
        except Exception as e:
            if trace.GONE.search(str(e)) or "timeout" in type(e).__name__.lower():
                raise
        self._sleep(AGAIN)
        return m.complete(prompt)

    def complete(self, prompt: str) -> str:
        line = [m for m in self.models if not getattr(m, "_out", False)] or self.models[-1:]
        for m, after in zip(line, [*line[1:], None]):
            try:
                return self._one(m, prompt)
            except Exception as e:
                m._out = bool(trace.GONE.search(str(e)))
                if after is None:
                    raise
                trace.switch(self.role, trace.name_of(m), trace.name_of(after), trace.why(e), str(e))
        raise AssertionError("unreachable")


def chain(job: str, env=None) -> Chain:
    """The AIs of a show's writing step, ready to use."""
    models, missing, names = [], {}, order(job)
    for ai in names:
        try:
            models.append(text_ai(ai, NAMES[job], env))
        except NotConnected as e:
            missing[ai] = str(e)
    if not models:  # nothing is connected: Claude's own error says what to do
        from autopilot.claude_cli import ClaudeCLI
        models = [ClaudeCLI("opus", role=NAMES[job])]
    elif names[0] in missing:
        trace.switch(NAMES[job], names[0], trace.name_of(models[0]), "it isn't connected", missing[names[0]])
    return Chain(models, NAMES[job])
