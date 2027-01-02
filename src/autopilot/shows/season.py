"""The storyline of a show: one season planned from the owner's short chat, and the memory that keeps every episode in it.

    python -m autopilot.shows.season remember --episode out/x/ready.json --show series/x --out out/x/memory.json [--story out/x/room/story.txt]

A season knows its ending before its first episode is written. Each episode is one step: it grows out of the step before,
changes something for good, and still stands alone for a stranger. Threads are planted early and paid off later, and that is
checked by counting, not by taste. What an episode really did is written down once its script is final (its memory), and the
next writer gets all of it. The dashboard keeps both: the plan waits there for the owner's yes, and the memory sits beside each
episode, so a rejected episode never happened as far as the story is concerned.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from autopilot.shows.show import Show

PASS_SCORE = 8
LEAST, MOST = 4, 16  # episodes in a season
NEW = {"characters": 3, "places": 2}  # people and places a season may ask to have built
FULL = 6  # the latest episodes are told in full, older ones in a sentence

PLAN = """You are the head writer of "{name}", a {genre} web series for YouTube ({size}). Before any episode is written you plan
season {number}: {count} episodes, numbered {first} to {last}, that together tell ONE story.

WHAT THE OWNER TOLD YOU about the story they want (their own words; this outranks everything below except the limits):
{talk}

THE SHOW'S BIBLE:
{bible}

THE STORY SO FAR (already made; it happened and cannot be changed):
{so_far}
{before}
How a good season works:
- HEART: one true thing about people that the whole season shows and never says aloud. It is a sentence someone could argue with, not a
  topic ("money") or a moral ("be honest").
- The lead WANTS something they can name. They NEED something else, which they cannot see, because of something false they believe. Every
  episode presses on that belief. The ending costs them the belief.
- "Because of that", never "and then". Each episode happens BECAUSE of what the one before changed. If two episodes could swap places,
  the plan is wrong.
- Each episode CHANGES something that stays changed: someone now knows, owes, has lost, has promised. No reset at the end.
- THREADS: {threads} or more. A thread is a concrete thing a viewer can see or hear (an object, a lie, a promise, a question), planted in one
  episode, touched again, paid off later. Nothing is planted without being paid off, and nothing pays off that was not planted.
- OPEN LOOPS: a viewer comes back for a question they cannot drop. Each episode settles its own trouble, and that very answer leaves one new
  question: "He did pay her back. So whose money was it?" Put it in "leaves", with the later episode that answers it. Never the empty "what
  happens next?", never a scene cut off in the middle, never a fact hidden only to tease. Every question gets a true answer, soon: no two
  episodes in a row go by without answering one, and none waits longer than three. The last episode answers the season's question and leaves none.
- It gets harder. The worst moment comes about three quarters in and is the lead's own doing. The ending is surprising when it comes and
  obvious afterwards, and it is made only from things already planted.
- Nobody is stupid to help the plot. If one honest sentence would end the story, the reason nobody says it must be strong and human.
- Everybody important wants something too, and is a little right.
- Each episode also STANDS ALONE: one situation with its own beginning, trouble and payoff, clear to someone who has seen no other. The
  season moves through it; it is never homework.
- Be specific to this place and these people. Throw away the first idea everyone would have.

What can be made: {makeable}. On screen there are people, their faces, and only two kinds of object: a message on a phone, and a
banknote. Anything else can only be talked about, so a thread that must be SEEN is one of those two, or something people do.
- People: only {people}. Anyone else may be talked about, never seen, heard or quoted.
{places}
{new}Where the owner left something open, decide it yourself. Put the (at most 3) decisions that most change the story in "asks", each with
what you assumed, so they can say no. Put at most 2 ideas in "bolder": something they did not ask for that would make this season
braver or stranger. Do not build them in; they choose.

Write in plain English, short sentences. Answer as JSON only:
{{"title": "<the season's title>", "heart": "<one sentence>", "question": "<the question a viewer keeps watching to answer>",
  "lead": {{"name": "", "wants": "", "needs": "", "believes": "<the false thing>"}},
  "people": [{{"name": "", "wants": "", "hides": "", "changes": "<from what to what>"}}],
  "threads": [{{"id": "t1", "what": "<the concrete thing>", "opens": <episode>, "grows": [<episodes between>], "pays": <episode>, "how": "<how it pays off>"}}],
  "episodes": [{{"n": {first}, "title": "<short>", "when": "<when it happens, counted from the episode before: the same evening, next Friday>", "pitch": "<2 or 3 sentences: the situation, the turn, how it ends>",
                "because": "<what in the episode before causes this one; for the very first, why today>", "changes": "<what is different for good>",
                "leaves": {{"question": "<the question its ending puts in the viewer's head>", "answered": <the later episode that answers it>}} (null for the last episode),
                "feels": "<what the viewer feels at the end, a few words>", "cast": ["<everyone who appears>"], "places": ["<where>"]}}],
  "ending": "<how the season ends, and what it costs>",
  "asks": [{{"question": "", "assumed": ""}}], "bolder": [{{"idea": "", "why": "<what it would give the story>"}}]{new_shape}}}"""

ASK_NEW = f"""- New people and places: the limits above can be widened, but only for what the story cannot do without. Most seasons need nobody new.
  At most {NEW['characters']} people and {NEW['places']} places, in "new"; then use that name or key in the episodes like the others. Each must matter in the
  episode it appears in. Write names in Latin letters.
"""
NEW_SHAPE = """,
  "new": {"characters": [{"name": "", "who": "<who they are to the others>", "look": "<age, hair, clothes, one thing people remember>"}],
          "places": [{"key": "<lowercase_words>", "look": "<what one sees there>"}]}"""

BEFORE = """
YOUR PLAN SO FAR for this season:
{plan}

WHAT THE OWNER SAYS ABOUT IT:
{note}

Change what they ask for, and then everything that this breaks elsewhere in the plan. Keep what they did not mention.
{locked}"""
OWN = 'Episodes marked "own" were rewritten by the owner by hand: keep those words as they are, unless the owner asks for something else above.\n'
NEXT = """
THE STORIES BEFORE THIS ONE, in order:
{arcs}
The last one ended like this: {ending}
This one starts from what that cost. It is a new story with its own heart and its own question, not a repeat, and whoever followed the
series is rewarded: something they remember comes back and means more.
"""
WISH = """
WHAT THE OWNER WANTS FOR THIS ONE (it outranks what they said at the start):
{wish}
"""
LOCKED = "Episodes {made} are already made and stay exactly as they are. Threads planted in them stay and must still pay off.\n"

CRITIC = """You are a story editor reading the plan of one season of "{name}", a {genre} web series, before money and weeks go into it. You did
not write it. Be demanding: most first plans deserve 5 to 7. Judge the STORY, not the prose.

THE OWNER ASKED FOR:
{talk}

THE STORY SO FAR:
{so_far}

THE PLAN:
{plan}

Check, naming the episode each time:
1. Cause. Read each "because". Does the episode before truly force this one, or are they only next to each other? Try swapping two: does
   anything break? It should.
2. Stupidity. Does anyone act against what they know or want just to keep the plot alive? Would one honest sentence end it, and if so is
   the reason for silence strong enough?
3. Memory. Does anyone know something they could not know yet, or forget something they learned? Does a change from an earlier episode
   quietly disappear?
4. Threads. Is each planted thing concrete and worth remembering? Is the payoff earned, and different from what a viewer expects?
5. Shape. Does it get harder? Is the lowest point the lead's own doing? Is the ending built only from what was planted?
6. Alone. Could a stranger enjoy each episode with no other? Name any that is only a bridge.
7. Heart. Is it shown through what people do, or preached? Does the lead really change?
8. The owner. Is anything they asked for missing or bent?
9. Sameness. Do two episodes run on the same trick?
10. Follow the things. Take every object, sum of money and date, and write down where it is after each episode. Could someone simply
   give it back, or look at it, and end the trouble? Do the days add up? This is where plans that read well fall apart.
11. Questions. Read what each episode "leaves the viewer asking". Would a real person lie awake over it, and does it grow out of that episode's
   own answer? Is it truly answered where the plan says, by something better than they guessed? A tease without an answer is a broken promise.

Answer as JSON only: {{"score": <1-10>, "verdict": "pass" or "fix", "notes": ["<episode and problem, then what would fix it>"],
"retell": "<the whole season in 3 sentences, as you would tell a friend>", "best": "<the strongest turn>"}}"""

REWRITE = """

YOUR DRAFT OF THIS PLAN:
{plan}

THE STORY EDITOR'S NOTES:
{notes}

Write the whole plan again with every note dealt with. Keep what works."""

REMEMBER = """You keep the memory of "{name}", a web series. The next writers will know ONLY what you write down here, so what you leave out is
forgotten and what you get wrong becomes a plot hole. This episode's script is final.

{story}
THE SCRIPT:
{script}

Write down only what the script really shows or says, never what was planned but is not there. Plain English. Answer as JSON only:
{{"happened": "<2 or 3 sentences: what happened and how it ended>",
  "changed": ["<what is different for good after this episode>"],
  "knows": [{{"who": "<name>", "what": "<something they learned here, or still wrongly believe>"}}],
  "secrets": ["<who hides what from whom at the end>"],
  "open": ["<a question, promise, debt or lie left hanging>"],
  "details": ["<a fact that must stay the same: an amount, a date, a job, an object and where it is now>"],
  "callbacks": ["<a line, object or joke worth bringing back>"],
  "missed": ["<something the plan said would happen here that the script does not show>"]}}
Each list may be empty. At most 6 entries in a list, each under 30 words."""
LISTS = ("changed", "secrets", "open", "details", "callbacks", "missed")


# ---- reading a plan ----

def numbers(plan: dict) -> list[int]:
    return [e["n"] for e in plan.get("episodes", [])]


def step_of(plan: dict | None, n: int) -> dict | None:
    return next((e for e in (plan or {}).get("episodes", []) if e.get("n") == n), None) if n else None


def holding(context: dict, n: int) -> dict | None:
    """The story episode n belongs to: the newest one, or one that came before it."""
    return next((p for p in (context.get("season"), *(context.get("arcs") or [])) if step_of(p, n)), None)


def threads_at(plan: dict, n: int) -> list[str]:
    out = []
    for t in plan.get("threads", []):
        if t["opens"] == n:
            out.append(f"PLANT: {t['what']}. Let the viewer notice it; do not explain it. For you alone: it pays off in episode {t['pays']}, {t.get('how', '')}")
        elif t["pays"] == n:
            out.append(f"PAY OFF: {t['what']}. {t.get('how', '')}".strip())
        elif n in t.get("grows", []):
            out.append(f"TOUCH AGAIN: {t['what']}. It should mean more now than last time.")
    return out


def questions_at(plan: dict, n: int) -> list[str]:
    """The open loops in episode n: the questions it answers, those still waiting, and the one its ending leaves. None in a plan from before there were any."""
    out, mine = [], ""
    for e in plan.get("episodes", []):
        q = e.get("leaves") or {}
        if not q:
            continue
        if e["n"] == n:
            mine = (f"LEAVE THEM ASKING: {q['question']} Settle this episode's own trouble first; the question rises from that answer. Nobody says it aloud, "
                    f"and no scene is cut off for it. For you alone: episode {q['answered']} answers it.")
        elif q["answered"] == n:
            out.append(f"ANSWER: since episode {e['n']} the viewer has been asking: {q['question']} They get the true answer here, and cannot miss it.")
        elif e["n"] < n < q["answered"]:
            out.append(f"STILL OPEN: {q['question']} It may itch, but do not answer it yet.")
    return [*out, mine] if mine else out


def plan_text(plan: dict) -> str:
    lead = plan["lead"]
    out = [f"TITLE: {plan['title']}", f"HEART: {plan['heart']}", f"QUESTION: {plan['question']}",
           f"LEAD: {lead['name']} wants {lead['wants']}; needs {lead['needs']}; wrongly believes {lead['believes']}"]
    out += [f"- {p['name']}: wants {p['wants']}; hides {p['hides']}; changes {p['changes']}" for p in plan.get("people", [])]
    new = newcomers(plan)
    out += [f"- New, to be built: {c['name']}, {c['who']}" for c in new["characters"]] + [f"- New place, to be built: {w['key']}, {w['look']}" for w in new["places"]]
    out += ["THREADS:"] + [f"- {t['id']}: {t['what']} (planted {t['opens']}, touched {t.get('grows') or 'never'}, paid off {t['pays']}: {t.get('how', '')})" for t in plan["threads"]]
    out += ["EPISODES:"] + [f"{e['n']}. {e['title']} ({e['when']}). Because: {e['because']} What happens: {e['pitch']} Changes for good: {e['changes']} "
                            + (f"Leaves the viewer asking: {e['leaves']['question']} (answered in episode {e['leaves']['answered']}) " if e.get("leaves") else "")
                            + f"(with {', '.join(e['cast'])}; {', '.join(e['places'])})" for e in plan["episodes"]]
    return "\n".join(out + [f"ENDING: {plan['ending']}"])


# ---- what can be counted ----

def _said(x: dict, *keys) -> list[str]:
    return [k for k in keys if not isinstance(x.get(k), str) or not x[k].strip()]


def builder():
    """builders/make.py, which draws new people and places; None where this copy of the engine has none, and then nobody may be asked for."""
    try:
        from autopilot.builders import make
    except ImportError:
        return None
    return make


def newcomers(plan: dict) -> dict:
    new = plan.get("new") or {}
    return {k: list(new.get(k) or []) for k in NEW}


def with_new(plan: dict, able: dict) -> tuple[list[str], dict]:
    """(problems with who and what the plan asks to have built, `able` with them in it). Whoever is there already is taken off the list."""
    new = plan.get("new") or {}
    if not isinstance(new, dict) or any(not isinstance(new.get(k) or [], list) or not all(isinstance(x, dict) for x in new.get(k) or []) for k in NEW):
        return ['"new" needs a list of characters and a list of places'], able
    known = {x.lower() for k, c in (able.get("cast") or {"characters": {}})["characters"].items() for x in (k, *c.get("aliases", []))}
    p, people, places, firsts = [], [], [], {x.split()[0] for x in known}
    for c in new.get("characters") or []:
        name = str(c.get("name") or "").strip()
        if _said(c, "name", "who", "look") or not re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,40}", name):
            p.append(f"new person '{name or '?'}' needs who, look and a name in Latin letters")
        elif name.lower() in known:
            continue
        elif (first := name.split()[0].lower()) in firsts:  # people are found by their first name
            p.append(f"new person '{name}' has the first name of someone else; give them another")
        else:
            people.append({**c, "name": name})
            firsts.add(first)
    for w in new.get("places") or []:
        if _said(w, "key", "look") or not re.fullmatch(r"[a-z][a-z0-9_]{1,30}", w["key"]):
            p.append(f"new place '{w.get('key') or '?'}' needs a look, and a key of lowercase words joined by _")
        elif w["key"] not in (able.get("places") or []):
            places.append(w)
    for k, got in (("characters", people), ("places", places)):
        if len(got) > NEW[k]:
            p.append(f"at most {NEW[k]} new {k} in a season")
    plan["new"] = {"characters": people, "places": places}
    able = dict(able)
    if people and able.get("cast"):
        able["cast"] = {**able["cast"], "characters": {**able["cast"]["characters"], **{f"new {i}": {"aliases": [c["name"].strip(), c["name"].split()[0]]} for i, c in enumerate(people)}}}
    if places and able.get("places"):
        able["places"] = [*able["places"], *(w["key"] for w in places)]
    return p, able


def needed(plan: dict, n: int) -> dict:
    """Of the new people and places in the plan, those that episode n uses."""
    step, new = step_of(plan, n) or {"cast": [], "places": []}, newcomers(plan)
    seen = {w.lower() for c in step["cast"] for w in (c, c.split()[0])}
    return {"characters": [c for c in new["characters"] if {c["name"].strip().lower(), c["name"].split()[0].lower()} & seen],
            "places": [w for w in new["places"] if w["key"] in step["places"]]}


def check(plan, first: int, count: int, able: dict, lead: str = "", locked: list[dict] = (), was: list[dict] = ()) -> list[str]:
    """Free checks on a plan: every step is there and has a cause, every thread is planted before it pays, and only people
    and places the show can draw are used. `locked`: steps already made, put back as they were; `was`: the threads before."""
    from autopilot.writers_room import not_shown
    if not isinstance(plan, dict):
        return ["not a JSON object"]
    p = [f"missing {k}" for k in _said(plan, "title", "heart", "question", "ending")]
    if not isinstance(plan.get("lead"), dict) or _said(plan["lead"], "name", "wants", "needs", "believes"):
        p.append("lead needs name, wants, needs and believes")
    for key in ("people", "threads", "episodes"):
        if not isinstance(plan.get(key), list) or not all(isinstance(x, dict) for x in plan[key]):
            return p + [f'"{key}" must be a list of objects']
    for x in plan["people"]:
        if _said(x, "name", "wants", "hides", "changes"):
            p.append(f"{x.get('name') or 'someone'} needs name, wants, hides and changes")
    if able.get("new"):
        wrong, able = with_new(plan, able)
        p += wrong
    else:
        plan.pop("new", None)
    want = list(range(first, first + count))
    if [e.get("n") for e in plan["episodes"]] != want:
        return p + [f"episodes must be numbered {want[0]} to {want[-1]}, in order"]
    kept = {s["n"]: s for s in locked}
    plan["episodes"] = [kept.get(e["n"], e) for e in plan["episodes"]]
    for e in plan["episodes"]:
        gone = _said(e, "title", "when", "pitch", "because", "changes")
        if gone:
            p.append(f"episode {e['n']} is missing {', '.join(gone)}")
        if not all(isinstance(e.get(k), list) and e[k] and all(isinstance(v, str) for v in e[k]) for k in ("cast", "places")):
            p.append(f"episode {e['n']} needs its cast and places")
        else:
            if len(e["cast"]) > able.get("most", 99):
                p.append(f"episode {e['n']} has {len(e['cast'])} people; at most {able['most']}")
            p += [f"episode {e['n']}: {q}" for q in not_shown({"scenes": [{"place": w, "lines": [{"who": c} for c in e["cast"]]} for w in e["places"]]}, able)]
    if not p and plan.get("new"):
        used = [needed(plan, n) for n in want]
        p += [f"new {x.get('name') or x['key']} is in no episode; use them or leave them out" for k in NEW for x in plan["new"][k] if not any(x in u[k] for u in used)]
    p += loose_questions(plan["episodes"], kept)
    titles = [str(e.get("title", "")).strip().lower() for e in plan["episodes"]]
    if len(set(titles)) < len(titles):
        p.append("two episodes have the same title")
    busy: set[int] = set()
    for t in plan["threads"]:
        opens, pays, grows = t.get("opens"), t.get("pays"), t.get("grows") or []
        name = t.get("id") or "a thread"
        if _said(t, "id", "what", "how") or type(opens) is not int or type(pays) is not int or not isinstance(grows, list):
            p.append(f"{name} needs id, what, how, opens and pays")
            continue
        if opens not in want or pays not in want or opens >= pays:
            p.append(f"{name} must be planted in one of these episodes and pay off in a later one")
        if any(type(g) is not int or not opens < g < pays for g in grows):
            p.append(f"{name} can only be touched again between its planting and its payoff")
        if pays - opens > 3 and not grows:
            p.append(f"{name} disappears for {pays - opens - 1} episodes; touch it in between, or viewers forget it")
        busy |= {opens, pays, *(g for g in grows if type(g) is int)}
    if len(plan["threads"]) < least_threads(count):
        p.append(f"at least {least_threads(count)} threads")
    p += [f"episode {n} touches no thread, so the season would not miss it" for n in want if n not in busy]
    if not any(t.get("pays") == want[-1] for t in plan["threads"]):
        p.append("no thread pays off in the last episode, so it cannot be an ending")
    if lead and not all(any(lead.lower() == str(c).split()[0].lower() for c in plan["episodes"][i].get("cast") or []) for i in (0, -1)):
        p.append(f"{lead} must be in the first and the last episode")
    had, has = {t["id"]: t for t in was if t["opens"] in kept}, {t.get("id"): t for t in plan["threads"]}
    p += [f"{i} was planted in episode {t['opens']}, which is already made; it must stay and still pay off" for i, t in had.items()
          if (has.get(i) or {}).get("opens") != t["opens"]]
    p += [f"{i} cannot be planted in episode {t['opens']}, which is already made without it" for i, t in has.items() if t.get("opens") in kept and i not in had]
    asks = plan.get("asks") or []
    if not isinstance(asks, list) or len(asks) > 3 or any(not isinstance(a, dict) or _said(a, "question", "assumed") for a in asks):
        p.append("asks: at most 3, each with question and assumed")
    bolder = plan.get("bolder") or []
    if not isinstance(bolder, list) or len(bolder) > 2 or any(not isinstance(b, dict) or _said(b, "idea", "why") for b in bolder):
        p.append("bolder: at most 2, each with idea and why")
    return p


def loose_questions(episodes: list[dict], kept: dict) -> list[str]:
    """Every episode but the last leaves a question, and a later one answers it in good time. Steps already made (`kept`) stay as they are."""
    p, last, answers = [], episodes[-1]["n"], set()
    for e in episodes:
        n, q = e["n"], e.get("leaves")
        if n == last:
            if q and n not in kept:
                p.append(f"episode {n} is the last, so it leaves no question; make its \"leaves\" null")
        elif not isinstance(q, dict) or _said(q, "question") or type(q.get("answered")) is not int:
            if n not in kept or q:
                p.append(f'episode {n} needs "leaves": the question its ending raises, and the number of the episode that answers it')
        elif not n < q["answered"] <= last:
            p.append(f"the question episode {n} leaves must be answered in a later episode of this season")
        else:
            answers.add(q["answered"])
            if q["answered"] - n > 3 and n not in kept:
                p.append(f"the question episode {n} leaves waits {q['answered'] - n} episodes for its answer; at most 3, or viewers feel cheated")
    if not p and not any(e["n"] in kept and not e.get("leaves") for e in episodes):  # a plan from before there were questions is not held to this
        p += [f"episodes {n} and {n + 1} answer none of the questions left open; one of them must" for n in range(episodes[0]["n"] + 1, last) if not {n, n + 1} & answers]
    return p


def least_threads(count: int) -> int:
    return 3 if count <= 8 else 4


# ---- planning ----

def told(context: dict) -> list[dict]:
    """The episodes that are part of the story, in story order: not the rejected ones, and of two goes at one step the newer.
    Steps come by number; an episode outside the storyline stands where it was made."""
    eps = [e for e in context.get("episodes", []) if e.get("status") != "rejected"]
    latest = {e["step"]: e for e in eps if e.get("step")}
    eps = [e for e in eps if not e.get("step") or latest[e["step"]] is e]
    place, last = {}, 0
    for e in eps:
        last = max(last, e.get("step") or 0)
        place[id(e)] = (e["step"], 0) if e.get("step") else (last, 1)
    return sorted(eps, key=lambda e: place[id(e)])


def tell(episodes: list[dict], local: list[dict] = ()) -> str:
    """The story so far as the next writer reads it: what happened, then what is true now."""
    lines, now = [], {k: [] for k in ("knows", "secrets", "open", "details", "callbacks")}
    every = [*local, *episodes]
    for i, e in enumerate(every):
        m = e.get("memory") or {}
        name = f"Episode {e['step']}" if e.get("step") else "An episode outside the storyline"
        what = m.get("happened") or str(e.get("brief", ""))[:500]
        lines.append(f"- {name}, \"{e.get('title') or '(untitled)'}\": {what if i >= len(every) - FULL else what.split('. ')[0]}")
        lines += [f"    Changed for good: {c}" for c in m.get("changed", [])]
        lines += [f"    Planned but not shown, so it has NOT happened: {c}" for c in m.get("missed", [])]
        lines += [f"    The team said: {str(c.get('text', ''))[:300]}" for c in e.get("comments", [])[-3:]]
        where = f"(ep {e['step']})" if e.get("step") else "(side episode)"
        now["knows"] += [f"{k['who']}: {k['what']} {where}" for k in m.get("knows", [])]
        for key in ("details", "callbacks"):
            now[key] += [f"{x} {where}" for x in m.get(key, [])]
        for key in ("secrets", "open"):  # these end; only the latest episodes say what still stands
            if i >= len(every) - 3:
                now[key] += [f"{x} {where}" for x in m.get(key, [])]
    if not lines:
        return "(nothing yet: this is the beginning)"
    heads = {"knows": "WHO KNOWS WHAT (later lines replace earlier ones)", "secrets": "SECRETS, as the latest episodes left them", "open": "STILL HANGING",
             "details": "FACTS THAT MUST STAY THE SAME", "callbacks": "WORTH BRINGING BACK"}
    for key, head in heads.items():
        if now[key]:
            lines += ["", f"{head}:", *(f"- {x}" for x in now[key][-24:])]
    return "\n".join(lines)


def makeable(show: Show) -> tuple[str, str, str, str, dict]:
    """(size, what can be made, the people, the places rule, what the free checks allow)."""
    from autopilot.shows.ideas import COMEDY_SIZE, SIZE
    from autopilot.sitcom.run import places_in_bible
    from autopilot.writers_room import can_show, named
    able = can_show(show.dir, show.art)
    rooms = able.get("places") or list(places_in_bible(show.bible.read_text(encoding="utf-8")))
    if rooms:
        able["places"] = rooms
    rig = show.art == "rig"
    able["most"] = 4 if rig else 5
    return (COMEDY_SIZE if rig else SIZE, "one room and at most 4 people in an episode" if rig else "1 to 3 places and at most 5 people in an episode",
            ", ".join(named(able)) if able.get("cast") else "the cast in the bible",
            f"- Places: exactly as written here, {', '.join(rooms)}." if rooms else "- Places: the ones in the bible.", able)


def plan_season(llm, critic, show: Show, context: dict, rounds: int = 3) -> dict:
    """Plans, has it judged, and plans again from the notes; the best round wins. `context` is the dashboard's: the chat
    (talk), how many episodes, the plan so far and what the owner said about it, and every episode with its memory."""
    from autopilot import trace
    from autopilot.shows.ideas import local_episodes
    from autopilot.writers_room import _judge_check, ask_json
    old, note, done = context.get("season") or None, str(context.get("season_note") or "").strip(), told(context)
    made = [e for e in done if e.get("step")]
    count = max(LEAST, min(MOST, int(context.get("season_length") or 8)))
    if old and note and not context.get("season_next"):  # the same season, changed
        first, number, count = old["episodes"][0]["n"], old.get("number", 1), len(old["episodes"])
        locked = [s for s in old["episodes"] if any(e["step"] == s["n"] for e in made)]
        before = BEFORE.format(plan=json.dumps({k: v for k, v in old.items() if k not in ("asks", "bolder", "editor")}, ensure_ascii=False, indent=1), note=note,
                               locked=LOCKED.format(made=", ".join(str(s["n"]) for s in locked)) if locked else "") + (OWN if any(s.get("own") for s in old["episodes"]) else "")
    else:
        first = max([*numbers(old or {}), *(e["step"] for e in made), 0]) + 1
        number, locked, before = (old.get("number", 1) + 1 if old else 1), [], ""
        if old:
            arcs = [*(context.get("arcs") or []), old]
            before = NEXT.format(ending=old["ending"], arcs="\n".join(f"{i}. \"{a['title']}\": {a['heart']} It asked: {a['question']}" for i, a in enumerate(arcs, 1)))
        if note:
            before += WISH.format(wish=note)
    size, can, people, places, able = makeable(show)
    able["new"] = bool(builder())
    was = old["threads"] if locked else []
    titles = {str(e.get("title", "")).strip().lower() for e in done}
    so_far = tell(done, [e for e in local_episodes(show) if str(e["title"]).strip().lower() not in titles])
    talk = str(context.get("talk") or "").strip() or f"(no chat; only this premise) {show.premise}"
    g = show.profile
    words = dict(name=show.name, genre=g["label"].lower(), talk=talk, so_far=so_far)
    prompt = PLAN.format(size=size, number=number, count=count, first=first, last=first + count - 1, bible=show.bible.read_text(encoding="utf-8")[:12000],
                         before=before, threads=least_threads(count), makeable=can, people=people, places=places,
                         new=ASK_NEW if able["new"] else "", new_shape=NEW_SHAPE if able["new"] else "", **words)
    ok = lambda a: check(a, first, count, able, show.lead, locked, was)  # noqa: E731
    with trace.doing("Plan the season"):
        plan = ask_json(llm, prompt, ok, tries=4)
    tried = []
    for n in range(1, rounds + 1):
        with trace.doing("Judge the season"):
            v = ask_json(critic, CRITIC.format(plan=plan_text(plan), **words), _judge_check)
        tried.append((v["verdict"] == "pass" and v["score"] >= PASS_SCORE, v["score"], n, plan, v))
        trace.note(f"Storyline, round {n} of {rounds}: the story editor gave it {v['score']} out of 10.")
        if tried[-1][0] or n == rounds:
            break
        notes = "\n".join(f"- {x}" for x in v.get("notes", []))
        try:
            with trace.doing("Plan the season again"):
                plan = ask_json(llm, prompt + REWRITE.format(plan=json.dumps(plan, ensure_ascii=False, indent=1), notes=notes), ok)
        except Exception as e:  # a judged draft is better than nothing
            trace.note("The rewrite didn't work, so the best plan so far is kept.", ok=False, error=str(e)[:300])
            break
    passed, score, _, plan, v = max(tried, key=lambda t: t[:3])
    return {**plan, "number": number, "editor": {"score": score, "passed": passed, "retell": str(v.get("retell", "")), "notes": [str(x) for x in v.get("notes", [])][:6]}}


# ---- what one episode's writers are told ----

STEP = """

THE STORY THIS EPISODE BELONGS TO. It is episode {n} of a season that runs to episode {last}. {stranger}
The season moves THROUGH this episode's one situation. It is not a second story beside it, and it takes no extra scene or topic.

THE SEASON: {heart} (Show it. Nobody may say it.)
{lead} wants {wants}, needs {needs}, and wrongly believes this: {believes}.
{people}
Where it all ends, which this episode must not give away or use up: {ending}

THIS EPISODE'S PLACE IN IT:
{when}- It happens because: {because}
- By its end this must really have happened, on screen: {changes}
- The viewer should be left feeling: {feels}
{threads}
A thread to touch or pay off that the story so far never really showed has to be planted here first.
{after}
THE STORY SO FAR. It happened. Nothing may contradict it, and nobody may know more, or less, than it says:
{so_far}"""
SIDE = """

THE STORY SO FAR. This is a one-off episode beside the season, so it must not move the season's story: no secret comes out, nothing is settled,
nobody's life changes. But these are the same people and it all happened to them; nothing may contradict it:
{so_far}"""
STRANGER = ("It must still work alone: anything from earlier that it needs is shown or said again here, in one plain line, as people who "
            "lived it would say it. Nobody explains the plot to someone who was there.")

CONTINUITY = """You judge CONTINUITY. You have read every episode of this show and you forget nothing. Be demanding. You do not judge humour or style.
{story}

Check this new episode against the story so far, line by line:
- Does anyone know something they have not learned yet, or act as if they never learned what they did?
- Does a change from before quietly disappear? Is an amount, a job, a date or an object different from the facts?
- Does anyone behave against who they have become, with no reason shown?
- Has everything that "must really have happened" really happened on screen, not only been mentioned?
- Are the threads planted, touched and paid off as asked, so that a viewer would notice?
- Is every question it was told to ANSWER truly answered, and does its ending leave the one it was told to leave, without anyone saying it?
- Does it spend something the season needs later, or give the ending away?
- Would a stranger still follow it, with no line that only makes sense to those who saw the rest?
One broken fact is "fix", however good the episode is. Quote the line and the fact it breaks."""


# for everyone else who reads the script: what is planted for later must not be marked down, or "fixed" away
ON_PURPOSE = """

This episode is one step of a season. What its writers were told is below. Something planted here for a later episode is left open on purpose:
that is not a loose thread, as long as this episode's own situation is paid off. What breaks the story so far is a hole.
{story}"""


def for_writer(context: dict, n: int = 0, show: Show | None = None, run_id: str = "") -> str:
    """What the writers and the continuity judge are told. n: the step being written, 0 for an episode outside the storyline."""
    from autopilot.shows.ideas import local_episodes
    plan = holding(context, n)
    step = step_of(plan, n)
    done = [e for e in told(context) if e.get("id") != run_id and (e.get("memory") or e.get("status") in ("approved", "awaiting_approval"))]
    titles = {str(e.get("title", "")).strip().lower() for e in done}
    local = [e for e in local_episodes(show) if str(e["title"]).strip().lower() not in titles] if show else []
    if not step:
        return SIDE.format(so_far=tell(done, local)) if done else ""
    before, later = [e for e in done if (e.get("step") or 0) < n], [e for e in done if (e.get("step") or 0) > n]
    after = ""
    if later:  # an earlier step made again
        after = "Already made, and set AFTER this one, so this episode must lead to it:\n" + "\n".join(f"- Episode {e['step']}: {(e.get('memory') or {}).get('happened') or e.get('brief', '')}" for e in later) + "\n"
    elif coming := step_of(plan, n + 1):
        after = f"Next comes \"{coming['title']}\", because: {coming['because']} Leave room for it, and do not start it.\n"
    threads = "\n".join(f"- {t}" for t in threads_at(plan, n) + questions_at(plan, n))
    hidden = [f"- {p['name']} wants {p['wants']}, and hides {p['hides']}." for p in plan.get("people", [])]
    people = "\n".join(["What is true about the others all along, for you to write them by. The viewer learns it only when the plan says so:", *hidden, ""]) if hidden else ""
    return STEP.format(n=n, last=numbers(plan)[-1], stranger=STRANGER, heart=plan["heart"], lead=plan["lead"]["name"], wants=plan["lead"]["wants"], needs=plan["lead"]["needs"],
                       when=f"- When: {step['when']}\n" if step.get("when") else "",
                       people=people,
                       believes=plan["lead"]["believes"], ending=plan["ending"], because=step["because"], changes=step["changes"],
                       feels=step.get("feels") or "that they want the next one", threads=threads, after=after, so_far=tell(before, local))


# ---- the memory ----

def check_memory(m) -> list[str]:
    if not isinstance(m, dict):
        return ["not a JSON object"]
    p = [] if str(m.get("happened") or "").strip() else ["happened is missing"]
    p += [f"{k} must be a list of at most 6 short texts" for k in LISTS if not isinstance(m.get(k) or [], list) or len(m.get(k) or []) > 6 or not all(isinstance(x, str) for x in m.get(k) or [])]
    knows = m.get("knows") or []
    if not isinstance(knows, list) or len(knows) > 6 or any(not isinstance(k, dict) or _said(k, "who", "what") for k in knows):
        p.append("knows must be a list of at most 6, each with who and what")
    return p


def remember(llm, show: Show, ep: dict, story: str = "") -> dict:
    from autopilot.writers_room import ask_json, numbered
    story = f"WHAT ITS WRITERS WERE TOLD (the plan, and the story before it):{story}\n" if story else ""
    m = ask_json(llm, REMEMBER.format(name=show.name, story=story, script=numbered(ep)), check_memory)
    return {"happened": str(m["happened"])[:900], "knows": [{"who": k["who"][:60], "what": k["what"][:300]} for k in m.get("knows") or []],
            **{k: [x[:300] for x in m.get(k) or []] for k in LISTS}}


def main(argv=None) -> int:
    from autopilot import choices
    from autopilot.shows.show import load
    from autopilot.story import load_env
    ap = argparse.ArgumentParser(prog="autopilot.shows.season")
    ap.add_argument("what", choices=["remember"])
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--show", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--story", type=Path)
    a = ap.parse_args(argv)
    load_env()
    story = a.story.read_text(encoding="utf-8") if a.story and a.story.exists() else ""
    m = remember(choices.chain("show.season"), load(a.show), json.loads(a.episode.read_text(encoding="utf-8")), story)
    a.out.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
