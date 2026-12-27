"""The list of every AI the pipeline can use (ais.json): which service it is on, which key that service needs, what each model
can do and what it costs. The dashboard reads the same file, so its dropdowns and the engine always agree.

    catalog.model("anthropic:claude-opus-5-6")    # the entry, or a plain one for a typed model id on an any_model service
    catalog.of_kind("voice")                       # every model that can speak
    catalog.cost("openai:gpt-6.2-sol", {"in": 1200, "out": 300})   # {"usd": 0.0054, "estimated": True}
    catalog.keys_present(os.environ)               # the services this engine has a key for (names only, never values)
"""
import json
from functools import lru_cache
from pathlib import Path

FILE = Path(__file__).with_name("ais.json")
KINDS = ("text", "vision", "image", "edit", "video", "voice", "timing", "music", "listen")


@lru_cache(maxsize=1)
def data() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8"))


def providers() -> dict[str, dict]:
    return data()["providers"]


def provider_of(ai: str) -> str:
    return ai.partition(":")[0]


def model(ai: str) -> dict | None:
    """The entry for "provider:model". A model id that isn't listed is still an AI when its service takes any model."""
    for m in data()["models"]:
        if m["id"] == ai:
            return m
    p = providers().get(provider_of(ai))
    name = ai.partition(":")[2]
    if p and p.get("any_model") and name:
        return {"id": ai, "name": f"{name} ({p['name']})", "kinds": list(p["kinds"]), "typed": True}
    return None


def of_kind(kind: str) -> list[dict]:
    return [m for m in data()["models"] if kind in m["kinds"]]


def can(ai: str, kind: str) -> bool:
    m = model(ai)
    return bool(m) and kind in m["kinds"]


def key_name(provider: str) -> str:
    return providers().get(provider, {}).get("key", "")


def keys_present(env) -> list[str]:
    """The services this engine can reach: their key is set (and, for a custom service, its address too)."""
    out = []
    for name, p in providers().items():
        if name == "local":
            out.append(name)
            continue
        if not env.get(p.get("key", "")):
            continue
        if p.get("base_url_key") and not env.get(p["base_url_key"]):
            continue
        if name == "cloudflare" and not env.get("CLOUDFLARE_ACCOUNT_ID"):
            continue
        out.append(name)
    return out


def name_of(ai: str) -> str:
    m = model(ai)
    return m["name"] if m else ai.partition(":")[2] or ai


def free(ai: str) -> bool:
    m = model(ai) or {}
    billing = providers().get(provider_of(ai), {}).get("billing")
    return bool(m.get("free")) or billing in ("free", "plan")


def cost(ai: str, used: dict) -> dict:
    """What one call cost. `used` holds what the service reported: "in"/"out" tokens, "chars", "seconds", "images", and "usd"
    when the service itself said what it charged (that wins). Free AIs cost 0; an unknown price gives usd None."""
    if used.get("usd") is not None:  # the service's own charge, or ("est_usd") the price it quoted before the job
        return {"usd": round(float(used["usd"]), 6), "estimated": False}
    if used.get("est_usd") is not None:
        return {"usd": round(float(used["est_usd"]), 6), "estimated": True}
    if free(ai):
        return {"usd": 0.0, "estimated": False}
    price = (model(ai) or {}).get("price") or {}
    usd = 0.0
    known = False
    if "in_mtok" in price and ("in" in used or "out" in used):
        usd += used.get("in", 0) / 1e6 * price["in_mtok"] + used.get("out", 0) / 1e6 * price.get("out_mtok", 0)
        known = True
    if "per_1k_chars" in price and "chars" in used:
        usd += used["chars"] / 1000 * price["per_1k_chars"]
        known = True
    if "per_hour" in price and "seconds" in used:
        usd += used["seconds"] / 3600 * price["per_hour"]
        known = True
    if "per_minute" in price and "seconds" in used:
        usd += used["seconds"] / 60 * price["per_minute"]
        known = True
    if "per_second" in price and "seconds" in used:
        usd += used["seconds"] * price["per_second"]
        known = True
    if "per_image" in price and "images" in used:
        usd += used["images"] * price["per_image"]
        known = True
    if not known and "per_image_estimate" in price and "images" in used:
        usd += used["images"] * price["per_image_estimate"]
        known = True
    return {"usd": round(usd, 6), "estimated": True} if known else {"usd": None, "estimated": True}


def tokens_of(reply: dict) -> dict:
    """The token counts in a reply from Gemini, an OpenAI-style service or Claude's API; {} when it has none."""
    if not isinstance(reply, dict):
        return {}
    u = reply.get("usageMetadata")
    if isinstance(u, dict):  # Gemini: thinking is billed as output
        return {"in": int(u.get("promptTokenCount") or 0), "out": int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0)}
    u = reply.get("usage")
    if isinstance(u, dict):
        out = {"in": int(u.get("prompt_tokens") or u.get("input_tokens") or 0),
               "out": int(u.get("completion_tokens") or u.get("output_tokens") or 0)}
        if u.get("cost") is not None:  # OpenRouter's own figure
            out["usd"] = float(u["cost"])
        return out
    return {}
