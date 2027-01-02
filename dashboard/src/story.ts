// A show's story: the short chat it starts from, and the season the writers plan from it. The questions are asked here, at once
// and without an AI; the writers then read every answer, plan the whole season, and ask back what they had to decide themselves.
// Nothing is made until the owner says yes to the storyline. After that each episode is its next step, in order, and the engine
// gives its writers what really happened in the ones before (src/autopilot/shows/season.py).
import { did, noteStatement } from "./activity";
import { catchesOf, known, levelOf, levelWords, Plan, planWords, readyLevels } from "./catches";
import { Env, now } from "./db";
import { engineNote } from "./episodes";
import { languageName, languageOf, languageSelect } from "./languages";
import { lengthField, lengthOf, lengthWords, usualLength, BAD_LENGTH } from "./length";
import { runnerOf } from "./runners";
import { editPage, saveEdit, SIZES } from "./series";
import { GENRES, insertShow } from "./shows";
import { queueEpisode } from "./studio";
import { emblem } from "./theme";
import { by, count, esc, form, page, redirect } from "./ui";

// ---------- the chat ----------

type Answers = Record<string, string>;
interface Question { key: string; ask: (a: Answers, show?: string) => string; example: string; chips?: string[]; must?: boolean; only?: "new" | "show"; short?: boolean }

const AGAINST: Record<string, string> = {
  comedy: "What keeps going wrong for them? In a comedy it is usually someone they love.",
  horror: "What is the danger? Give it one rule, like: it only moves when nobody is looking.",
  thriller: "Who or what is against them, and what runs out if they are too slow?",
  psychological: "What is not as it seems? You can tell me the truth here. The viewer finds out last.",
  drama: "Who stands in the way, and why are they a little bit right?",
};
const DAYS: [string, string][] = [["Every day", "1,2,3,4,5,6,7"], ["Three a week", "2,4,7"], ["One a week", "5"], ["Only when I say", ""]];
const YOU = "You decide";

const QUESTIONS: Question[] = [
  { key: "genre", ask: () => "What kind of story is it, and in which language?", example: "", must: true, only: "new" },
  { key: "lead", ask: () => "Who is it about? A name and a few words are enough.", example: "Rafi, a night guard who sends all his money home", must: true, only: "new" },
  { key: "want", ask: (_, show) => (show ? `What should the main character of ${show} want more than anything?` : "What do they want more than anything?"), example: "To bring his sister to the city before winter" },
  { key: "against", ask: (a) => AGAINST[a.genre] ?? AGAINST.drama, example: "" },
  { key: "hides", ask: () => "What are they hiding, or refusing to see about themselves? This is where the story gets its heart.", example: "He lost the job she is proud of, and he still writes home about it" },
  { key: "people", ask: (_, show) => (show ? "Who else should matter in this story, and what do they want?" : "Who else matters? One line each, with what they want."), example: "Mina, his sister, who wants to stay where she is" },
  { key: "feel", ask: () => "When the last episode ends, what should stay with the viewer?", example: "That being loved and being known are not the same", chips: ["A warm heart", "A good cry", "Hope", "A chill that stays"] },
  { key: "rules", ask: () => "Is there anything it must have, or must never do? A moment from a show you love is a good answer too.", example: "Nobody is a villain. I still think about the ending of…" },
  { key: "level", ask: () => "How good should it look? Richer takes longer.", example: "", must: true, only: "new", short: true },
  { key: "size", ask: () => "How many episodes until this story ends? After it, the writers suggest the next one.", example: "", chips: [6, 8, 10, 12].map((n) => `${n} episodes`), short: true },
  { key: "days", ask: () => "How often should an episode be made by itself? You still watch each one before it is posted.", example: "", chips: DAYS.map(([d]) => d), must: true, short: true },
  { key: "name", ask: () => "Last one. What is it called?", example: "Night Guard", only: "new", short: true },
];
const ABOUT: Record<string, string> = { lead: "About", want: "Wants", against: "In the way", hides: "Hides" };

interface Chat { id: string; show: string; answers: string; created_by: string }
const road = (chat: { show: string }): Question[] => QUESTIONS.filter((q) => (q.key !== "level" || readyLevels().length > 1) && (chat.show ? q.only !== "new" : q.only !== "show"));
const show = (env: Env, slug: string) => env.DB.prepare("SELECT slug, name, genre, language, level, length FROM shows WHERE slug = ?").bind(slug).first<{ slug: string; name: string; genre: string; language: string; level: string; length: string }>();
const answered = (q: Question, a: Answers): string => q.key === "genre" ? `${GENRES.find(([k]) => k === a.genre)?.[1] ?? a.genre}, in ${languageName(a.language)}` : q.key === "level" ? levelOf(a.level).name : a[q.key] || YOU;

/** What the writers read: every question with its answer, as it was given. */
const transcript = (chat: { show: string }, a: Answers, name?: string): string =>
  road(chat).filter((q) => !["size", "days", "name", "level"].includes(q.key) && a[q.key] !== undefined).map((q) => `Asked: ${q.ask(a, name)}\nAnswer: ${q.key === "genre" ? answered(q, a) : a[q.key] || "(you decide)"}`).join("\n\n");

/** Before anything starts: how long it takes, whether it is worth it, the catches, and what would be quicker. The choice stays theirs. */
async function expect(env: Env, chat: Chat, a: Answers, of: { slug: string; language: string; level: string; length: string; name: string } | null, asked: string, who: string): Promise<string> {
  const usual = of?.length || usualLength(of?.slug ?? ""), length = asked || usual, action = `/projects/new/${chat.id}`;
  const plan: Plan = { language: of?.language ?? a.language, level: of && !of.level ? null : levelOf(of?.level ?? a.level), length, days: daysOf(a.days), size: parseInt(a.size), isNew: !of };
  const c = catchesOf(plan, await known(env, plan.language, runnerOf(who), of?.slug)), list = (x: string[]) => `<ul>${x.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`;
  return `<div class="say">${emblem(26)}<div><p>That's all I need. Before we start, here is what to expect.</p></div></div>
    <section class="before"><p><b>${esc(planWords(plan))}</b></p><h3>How long it takes</h3><p>${esc(c.time)}</p><h3>Is it worth it?</h3><p${c.good ? "" : ' class="bad"'}>${esc(c.worth)}</p>
      <h3>The catches</h3>${list(c.catches)}<h3>What would make it quicker</h3>${list(c.faster)}</section>
    <form method="get" action="${action}">${lengthField(length, `As usual: ${lengthWords(usual)}`)}<button>See what this length changes</button></form>
    <form method="post" action="${action}/done"><input type="hidden" name="length" value="${esc(length)}"><button class="big">${of ? "Plan the story" : "Create the show"}</button></form>
    <p class="muted">The writers plan the whole story with its ending and show it to you. No episode is made before your yes.</p>`;
}
/** The length that was shown with the catches, if it is one that can be made. */
const planned = (v: string): string => { const m = /^(\d{2,3})-(\d{2,3})$/.exec(v); return m && Number(m[1]) >= 25 && Number(m[1]) < Number(m[2]) && Number(m[2]) <= 345 ? v : ""; };
const daysOf = (answer: string): string => DAYS.find(([d]) => d === answer)?.[1] ?? "";

/** The page of a chat; without one, the first question of a new show. */
async function chatPage(env: Env, chat: Chat | null, msg: string, who = "", asked = ""): Promise<Response> {
  const a: Answers = chat ? JSON.parse(chat.answers) : {}, of = chat?.show ? await show(env, chat.show) : null;
  if (of) a.genre = of.genre;
  const qs = road(chat ?? { show: "" }), given = qs.filter((q) => (q.key === "genre" ? a.language !== undefined : a[q.key] !== undefined)), q = qs.find((x) => !given.includes(x));
  const said = given.map((x) => `<div class="say">${emblem(26)}<div><p>${esc(x.ask(a, of?.name))}</p></div></div><div class="say me"><p>${esc(answered(x, a))}</p></div>`).join("");
  const action = chat ? `/projects/new/${chat.id}` : "/projects/new/chat", hidden = (k: string) => `<input type="hidden" name="q" value="${k}">`;
  let box: string;
  if (!q) {
    box = await expect(env, chat!, a, of, asked, who);
  } else if (q.key === "genre") {
    box = `<form method="post" action="${action}">${hidden(q.key)}<label>Language${languageSelect("bangla")}</label>
      <div class="chips">${GENRES.map(([k, l]) => `<button name="answer" value="${k}">${l}</button>`).join("")}</div></form>`;
  } else {
    const chips = [...(q.chips ?? []), ...(q.must || q.key === "size" ? [] : [YOU])];
    const choice = q.key === "days" || q.key === "size", field = q.short ? `<input type="text" id="answer" name="answer" required maxlength="80" autofocus placeholder="${esc(q.example)}">` : `<textarea id="answer" name="answer" required maxlength="1000" rows="3" autofocus placeholder="${esc(q.example)}"></textarea>`;
    box = `${choice ? "" : `<form method="post" action="${action}">${hidden(q.key)}<label class="sr" for="answer">Your answer</label>${field}<button class="main">Send</button></form>`}
      ${chips.length ? `<form method="post" action="${action}" class="chips">${hidden(q.key)}${chips.map((c) => `<button name="answer" value="${esc(c === YOU ? "" : c)}">${esc(c)}</button>`).join("")}</form>` : ""}`;
  }
  if (q?.key === "level") box = `<form method="post" action="${action}">${hidden("level")}${readyLevels().map((l) => `<button name="answer" value="${l.key}" class="way"><b>${esc(l.name)}</b><span>${esc(l.says)}</span><small>${esc(levelWords(l))}</small></button>`).join("")}</form>`;
  const title = of ? `The story of ${of.name}` : "New show", left = qs.length - given.length;
  return page(title, "/projects", `<p class="lead">${given.length ? (left ? `${count(left, "question")} to go.` : "Ready.") : "A short chat, and the writers turn it into one story with a beginning, an end and a reason to keep watching."}</p>
    <div class="card talk chat">${said}${q ? `<div class="say">${emblem(26)}<div><p>${esc(q.ask(a, of?.name))}</p></div></div>` : ""}<div id="now">${box}</div></div>
    ${skippable(qs, a).length > 1 && given.length > 1 ? form(`${action}/rest`, "Let the writers decide the rest") : ""}
    ${given.length && chat ? form(`${action}/back`, "Change my last answer", "quiet") : ""}
    ${!chat ? `<p class="muted"><a href="/projects/new?how=form">I have it all written down already</a></p>` : ""}`, { msg, back: of ? [`/projects/${of.slug}`, of.name] : ["/projects", "Shows"] });
}

async function takeAnswer(request: Request, env: Env, id: string, who: string): Promise<Response> {
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect("/projects/new", "That did not send. Try again."); }
  const key = String(f.get("q") ?? ""), text = String(f.get("answer") ?? "").trim().slice(0, 1000);
  const q = QUESTIONS.find((x) => x.key === key);
  let chat = id === "chat" ? null : await env.DB.prepare("SELECT * FROM story_chats WHERE id = ?").bind(id).first<Chat>();
  if (!q || (id !== "chat" && !chat)) return redirect("/projects/new", "That chat is over. Start a new one.");
  const at = chat ? `/projects/new/${chat.id}` : "/projects/new";
  if (key === "genre" && !GENRES.some(([k]) => k === text)) return redirect(at, "Pick one of the kinds of story.");
  if (key === "size" && !SIZES.includes(parseInt(text))) return redirect(at, "Pick how many episodes.");
  if (key === "level" && !readyLevels().some((l) => l.key === text)) return redirect(at, "Pick how good it should look.");
  if (key === "days" && !DAYS.some(([d]) => d === text)) return redirect(at, "Pick how often.");
  if (q.must && !text) return redirect(at, "I need this one to begin.");
  const a: Answers = chat ? JSON.parse(chat.answers) : {};
  a[key] = text;
  if (key === "genre") a.language = languageOf(String(f.get("language") ?? ""));
  if (!chat) {
    if (key !== "genre") return redirect("/projects/new", "Start with the kind of story.");
    chat = await openChat(env, "", who);
  }
  await env.DB.prepare("UPDATE story_chats SET answers = ? WHERE id = ?").bind(JSON.stringify(a), chat.id).run();
  return redirect(`/projects/new/${chat.id}`, "", "#now");
}

async function openChat(env: Env, slug: string, who: string): Promise<Chat> {
  const id = [...crypto.getRandomValues(new Uint8Array(6))].map((b) => b.toString(16).padStart(2, "0")).join("");
  await env.DB.batch([
    env.DB.prepare("DELETE FROM story_chats WHERE created_at < ?").bind(new Date(Date.now() - 30 * 86_400_000).toISOString()),
    env.DB.prepare("INSERT INTO story_chats (id, show, created_by, created_at) VALUES (?, ?, ?, ?)").bind(id, slug, by(who), now()),
  ]);
  return { id, show: slug, answers: "{}", created_by: by(who) };
}

/** The questions that can be left to the writers, still unanswered. */
const skippable = (qs: Question[], a: Answers): Question[] => qs.filter((q) => !q.must && a[q.key] === undefined);

async function rest(env: Env, chat: Chat): Promise<Response> {
  const a: Answers = JSON.parse(chat.answers);
  for (const q of skippable(road(chat), a)) a[q.key] = q.key === "size" ? `${SIZES[1]} episodes` : "";
  await env.DB.prepare("UPDATE story_chats SET answers = ? WHERE id = ?").bind(JSON.stringify(a), chat.id).run();
  return redirect(`/projects/new/${chat.id}`, "", "#now");
}

async function back(env: Env, chat: Chat): Promise<Response> {
  const a: Answers = JSON.parse(chat.answers), last = road(chat).filter((q) => a[q.key] !== undefined).pop();
  if (last) delete a[last.key];
  if (last?.key === "genre") delete a.language;
  await env.DB.prepare("UPDATE story_chats SET answers = ? WHERE id = ?").bind(JSON.stringify(a), chat.id).run();
  return redirect(`/projects/new/${chat.id}`, "", "#now");
}

/** The chat is over: a new show with everything that was said, or a storyline for the show it was about. */
async function finish(env: Env, chat: Chat, who: string, length: string): Promise<Response> {
  const a: Answers = JSON.parse(chat.answers), missing = road(chat).find((q) => a[q.key] === undefined);
  if (missing) return redirect(`/projects/new/${chat.id}`, "One more question first.");
  // taken first, so two taps make one show
  if (!(await env.DB.prepare("DELETE FROM story_chats WHERE id = ?").bind(chat.id).run()).meta.changes) return redirect("/projects", "That chat is already finished.");
  let slug = chat.show, name = "";
  if (slug) {
    const s = await show(env, slug);
    if (!s) return redirect("/projects", "That show is not here.");
    name = s.name;
    a.genre = s.genre;
  } else {
    const premise = Object.entries(ABOUT).filter(([k]) => a[k]).map(([k, label]) => `${label}: ${a[k]}`).join("\n");
    slug = await insertShow(env, { name: a.name || untitled(a.genre), genre: a.genre, language: languageOf(a.language), premise, characters: [a.lead, a.people].filter(Boolean).join("\n"), look: "" }, who);
  }
  const days = daysOf(a.days), t = now();
  await env.DB.batch([
    env.DB.prepare("UPDATE shows SET talk = ?, season_status = 'wanted', season_note = '', season_error = '', season_next = 1, season_by = ?, season_asked = ?, season_length = ?, auto_days = ?, auto_by = ?, length = ?, level = CASE WHEN ? THEN ? ELSE level END, ideas_wanted = 0, start_first = NULL WHERE slug = ?")
      .bind(transcript(chat, a, name || undefined), runnerOf(who), t, parseInt(a.size), days, runnerOf(who), length, chat.show ? 0 : 1, levelOf(a.level).key, slug),
    did(env, `s:${slug}`, who, "Told the writers what the story is about. They are planning the first story."),
  ]);
  return redirect(`/projects/${slug}`, `Thank you. ${await engineNote(env, who)}`);
}
/** A name until the story has one: the season's title takes its place. */
const untitled = (genre: string): string => `New ${GENRES.find(([k]) => k === genre)?.[1].toLowerCase() ?? "story"} show`;

// ---------- the season ----------

export interface Step { n: number; title: string; pitch: string; because: string; changes: string; when?: string; feels?: string; cast?: string[]; places?: string[]; own?: boolean; leaves?: { question: string; answered: number } | null }
interface Thread { id: string; what: string; opens: number; grows?: number[]; pays: number; how?: string }
export interface Season { title: string; heart: string; question: string; ending: string; number?: number; lead: { name: string; wants: string; needs: string; believes: string };
  people?: { name: string; wants: string; hides: string; changes: string }[]; threads: Thread[]; episodes: Step[]; asks?: { question: string; assumed: string }[]; bolder?: { idea: string; why: string }[]; new?: { characters?: { name: string; who: string; look: string }[]; places?: { key: string; look: string }[] }; editor?: { score: number; passed: boolean; notes?: string[] } }
export interface StoryRow { slug: string; name: string; genre: string; season: string; season_status: string; season_error: string; season_note: string; talk: string; updated_at: string; auto_days?: string }

export const seasonOf = (s: { season?: string }): Season | null => (s.season ? JSON.parse(s.season) : null);
const texts = (x: any, ...keys: string[]): boolean => Boolean(x) && typeof x === "object" && keys.every((k) => typeof x[k] === "string" && x[k].trim());

/** The season from the engine, if it has the shape these pages and the writers rely on. */
export function seasonFromEngine(x: any): string | null {
  const ok = texts(x, "title", "heart", "question", "ending") && texts(x.lead, "name", "wants", "needs", "believes") && Array.isArray(x.threads) && Array.isArray(x.episodes) && x.episodes.length > 0
    && x.episodes.every((e: any, i: number) => e?.n === x.episodes[0].n + i && Number.isInteger(e.n) && e.n > 0 && texts(e, "title", "pitch", "because", "changes") && (!e.leaves || (texts(e.leaves, "question") && Number.isInteger(e.leaves.answered))))
    && x.threads.every((t: any) => texts(t, "id", "what") && Number.isInteger(t.opens) && Number.isInteger(t.pays))
    && (x.people ?? []).every((p: any) => texts(p, "name", "wants", "hides", "changes")) && (x.new?.characters ?? []).every((c: any) => texts(c, "name", "who", "look")) && (x.new?.places ?? []).every((w: any) => texts(w, "key", "look")) && (x.asks ?? []).every((q: any) => texts(q, "question", "assumed")) && (x.bolder ?? []).every((q: any) => texts(q, "idea", "why"));
  const text = ok ? JSON.stringify(x) : "";
  return text && text.length <= 100_000 ? text : null;
}

/** POST /api/shows/<show>/season: the plan, or why there is none. `asked` says which wish it answers: a newer one keeps it waiting. */
export async function takeSeason(env: Env, slug: string, body: any, cloud: string): Promise<{ error?: string }> {
  const s = await env.DB.prepare("SELECT slug, name, genre, season, season_status, season_asked FROM shows WHERE slug = ?").bind(slug).first<StoryRow & { season_asked: string }>();
  if (!s) return { error: "no such show" };
  const old = seasonOf(s), newer = s.season_asked !== String(body.asked ?? "");
  if (typeof body.failed === "string") {
    if (!newer) await env.DB.batch([
      env.DB.prepare("UPDATE shows SET season_status = 'failed', season_error = ? WHERE slug = ?").bind(body.failed.slice(0, 300), slug),
      noteStatement(env, `s:${slug}`, "step", "The story could not be planned.", { author: cloud, status: "failed" })]);
    return {};
  }
  const season = seasonFromEngine(body.season);
  if (!season) return { error: "bad season" };
  const first = (JSON.parse(season) as Season).episodes[0].n, before = old && first > old.episodes[old.episodes.length - 1].n;  // the next story: the one before it is kept
  const rename = s.name === untitled(s.genre) ? (JSON.parse(season) as Season).title.slice(0, 80) : s.name;
  await env.DB.batch([
    ...(before ? [env.DB.prepare("INSERT OR REPLACE INTO story_arcs (show, first, season, ended_at) SELECT slug, ?, season, ? FROM shows WHERE slug = ?").bind(old.episodes[0].n, now(), slug)] : []),
    env.DB.prepare("UPDATE shows SET season = ?1, season_status = ?2, season_note = CASE WHEN ?3 THEN season_note ELSE '' END, season_next = CASE WHEN ?3 THEN season_next ELSE 0 END, season_error = '', settings_dirty = CASE WHEN name <> ?4 THEN 1 ELSE settings_dirty END, name = ?4 WHERE slug = ?5")
      .bind(season, newer ? "wanted" : "draft", newer ? 1 : 0, rename, slug),
    noteStatement(env, `s:${slug}`, "step", before ? `The next story is ready for you to read: ${(JSON.parse(season) as Season).title}.` : "The story is ready for you to read.", { author: cloud })]);
  return {};
}

/** The stories of a show before its newest one, in order. */
export const arcsOf = async (env: Env, slug: string): Promise<Season[]> =>
  (await env.DB.prepare("SELECT season FROM story_arcs WHERE show = ? ORDER BY first").bind(slug).all<{ season: string }>()).results.map((r) => JSON.parse(r.season));

export interface Made { id: string; step: number; status: string; memory: string; art?: string }
export const isMade = (e: Made | undefined): boolean => Boolean(e) && e!.status !== "rejected";
/** The episode that stands for each step: the newest one. */
export async function madeOf(env: Env, slug: string, art = "''"): Promise<Map<number, Made>> {
  const rows = (await env.DB.prepare(`SELECT id, step, status, memory, ${art} AS art FROM episodes WHERE series = ? AND step > 0 ORDER BY created_at, id`).bind(slug).all<Made>()).results;
  return new Map(rows.map((e) => [e.step, e]));
}

/** What the writers plan from. In place of a suggestion that wasn't wanted, they go on from the story before it. */
export async function planFrom(env: Env, slug: string, s: { season: string; season_next: number } | null): Promise<{ season: Season | null; arcs: Season[] }> {
  const season = s && seasonOf(s), arcs = await arcsOf(env, slug);
  if (!season || !s.season_next) return { season, arcs };
  const made = await madeOf(env, slug);
  return season.episodes.some((e) => isMade(made.get(e.n))) ? { season, arcs } : { season: arcs.pop() ?? null, arcs };
}

export type Next = { step: Step } | { wait: string; href?: string; episode?: string } | { over: true; approved: boolean };
/** What comes next in a show's story; null for a show without one. One step at a time and in order, through every story of the show:
 *  the writers of a step need to know how the one before really went. */
export async function nextStep(env: Env, slug: string): Promise<Next | null> {
  const s = await env.DB.prepare("SELECT season, season_status FROM shows WHERE slug = ?").bind(slug).first<{ season: string; season_status: string }>();
  if (!s?.season_status) return null;
  const href = `/projects/${slug}`, season = seasonOf(s), made = await madeOf(env, slug);
  const within = (steps: Step[]): Next | null => {
    for (const step of steps) {
      const e = made.get(step.n);
      if (!e || e.status === "rejected") return { step };
      const at = `/episodes/${encodeURIComponent(e.id)}`;
      if (e.status === "script_ready") return { wait: `The script of episode ${step.n} is waiting for you to read it.`, href: `${at}/script`, episode: e.id };
      if (e.status === "paused") return { wait: `Episode ${step.n} is paused. Resume it first, because the story goes in order.`, href: at, episode: e.id };
      if (["failed", "stopped"].includes(e.status)) return { wait: `Episode ${step.n} needs a hand first. The story goes in order.`, href: at, episode: e.id };
      if (!["awaiting_approval", "approved"].includes(e.status)) return { wait: `Episode ${step.n} is still being made. The next one needs to know how it goes.`, href: at, episode: e.id };
    }
    return null;
  };
  const before = within((await arcsOf(env, slug)).flatMap((a) => a.episodes));  // one that was rejected after its story ended
  if (before) return before;
  if (s.season_status === "wanted") return { wait: "The writers are still working on the story.", href };
  if (s.season_status === "failed") return { wait: "The story could not be planned. Open it to try again.", href };
  if (s.season_status !== "approved" || !season) return { wait: "The story is waiting for your yes.", href };
  return within(season.episodes) ?? { over: true, approved: season.episodes.every((e) => made.get(e.n)?.status === "approved") };
}

/** Starts the next step. Returns the new episode's id, or null when there is none to start now. */
export async function startStep(env: Env, slug: string, who: string, o: { length?: string; review?: boolean; said?: string } = {}, extra = ""): Promise<string | null> {
  const next = await nextStep(env, slug);
  return next && "step" in next ? queueEpisode(env, slug, `${next.step.title}\n${next.step.pitch}${extra}`, who, { ...o, step: next.step.n }) : null;
}

/** Asks for a change to the story that is there. */
export const askSeason = (env: Env, slug: string, who: string, note = "") =>
  env.DB.prepare("UPDATE shows SET season_status = 'wanted', season_next = 0, season_note = ?, season_error = '', season_by = ?, season_asked = ? WHERE slug = ?").bind(note, runnerOf(who), now(), slug);
/** Asks for the next story, or another one in place of a suggestion, with what the owner wants in it. */
const askNext = (env: Env, slug: string, runner: string, note: string, size = 0) =>
  env.DB.prepare("UPDATE shows SET season_status = 'wanted', season_next = 1, season_note = ?1, next_wish = '', season_error = '', season_by = ?2, season_asked = ?3, season_length = CASE WHEN ?4 > 0 THEN ?4 ELSE season_length END WHERE slug = ?5").bind(note, runner, now(), size, slug);

/** When every episode of a story is approved, the writers think of the next one by themselves. It waits for the owner's yes like the first. */
export async function suggestNext(env: Env, slug: string, runner: string): Promise<boolean> {
  const next = await nextStep(env, slug);
  if (!next || !("over" in next) || !next.approved) return false;
  const s = await env.DB.prepare("SELECT next_wish FROM shows WHERE slug = ?").bind(slug).first<{ next_wish: string }>();
  await env.DB.batch([askNext(env, slug, runner, s!.next_wish), did(env, `s:${slug}`, runner, "This story is complete. The writers are thinking of the next one, and it waits for a yes.")]);
  return true;
}
/** The same for every story that ended unseen, on the keys it was planned with. Asked by each cloud run. */
export async function suggestDue(env: Env, runner: string): Promise<void> {
  for (const { slug } of (await env.DB.prepare("SELECT slug FROM shows WHERE season_status = 'approved' AND status = 'ready' AND season_by = ?").bind(runner).all<{ slug: string }>()).results) await suggestNext(env, slug, runner);
}

// ---------- what the owner can do with it ----------

/** In place of the story, on the page of a show that has none. */
export const noStory = (slug: string): string => `<div class="card"><h3>This show has no story yet</h3><p>Answer a few short questions, and the writers plan one story of about eight episodes, with an ending. When it is told, they suggest the next.</p><div class="row">${form(`/projects/${esc(slug)}/story/chat`, "Tell the writers", "main")}</div></div>`;

async function storyAction(request: Request, env: Env, slug: string, action: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ? AND kind = 'series'").bind(slug).first<StoryRow & { status: string; season_next: number; next_wish: string }>(), at = `/projects/${slug}`;
  if (!s) return redirect("/projects", "That show is not here.");
  if (action === "chat" && s.season_status) return redirect(at, "This show has its story already.");
  if (action === "chat") return redirect(`/projects/new/${(await openChat(env, slug, who)).id}`);
  let f = new FormData();
  try { f = await request.formData(); } catch { /* a button without fields */ }
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n), size = SIZES.includes(Number(get("size", 3))) ? Number(get("size", 3)) : 0;
  if (action === "yes") {
    const r = await env.DB.prepare("UPDATE shows SET season_status = 'approved', season_by = ? WHERE slug = ? AND season_status = 'draft'").bind(runnerOf(who), slug).run();
    if (!r.meta.changes) return redirect(at, "There is no story waiting for a yes.");
    await did(env, `s:${slug}`, who, `Said yes to the story${s.season ? `: ${seasonOf(s)!.title}` : ""}.`).run();
    if (s.status !== "ready") return redirect(at, "It's a yes. Episodes start once the cast is painted.");
    const id = s.auto_days ? await startStep(env, slug, who) : null;
    return id ? redirect(`/episodes/${id}`, `It's a yes, and the next episode has started. ${await engineNote(env, who)}`) : redirect(at, "It's a yes. Start its first episode when you like.");
  }
  if (action === "next") {
    if (s.status !== "ready") return redirect(at, "The show is not ready yet: its cast is still being painted.");
    const id = await startStep(env, slug, who), next = id ? null : await nextStep(env, slug);
    return id ? redirect(`/episodes/${id}`, `Episode started. ${await engineNote(env, who)}`) : redirect(at, next && "wait" in next ? next.wait : "There is no episode to start.");
  }
  if (action === "change") {
    const season = seasonOf(s);
    const note = [...(season?.asks ?? []).map((q, i) => (get(`ask${i}`, 400) ? `You asked: ${q.question} Answer: ${get(`ask${i}`, 400)}` : "")), get("note", 2000), season?.bolder?.[Number(get("bold", 2) || -1)]?.idea ?? ""].filter(Boolean).join("\n");
    if (!note) return redirect(at, "Write what should change first.", "#change");
    if (!season) return redirect(at, "There is no story to change yet.");
    if (s.season_status === "wanted" && s.season_next) return redirect(at, "The writers are on a new story right now. Change it when you have read it.");
    const all = s.season_status === "wanted" && s.season_note ? `${s.season_note}\n${note}` : note;  // two wishes in a row are both kept
    await env.DB.batch([askSeason(env, slug, who, all), did(env, `s:${slug}`, who, `Asked the writers to change the story: ${note}`)]);
    return redirect(at, `Sent to the writers. ${await engineNote(env, who)}`);
  }
  if (action === "wish") {  // kept until this story ends
    await env.DB.batch([env.DB.prepare("UPDATE shows SET next_wish = ?, season_length = CASE WHEN ? > 0 THEN ? ELSE season_length END WHERE slug = ?").bind(get("note", 1000), size, size, slug),
      ...(get("note", 1000) && get("note", 1000) !== s.next_wish ? [did(env, `s:${slug}`, who, `Left a wish for the next story: ${get("note", 1000)}`)] : [])]);
    return redirect(at, "Kept. The writers get it when this story ends.", "#after");
  }
  if (action === "again") {
    if (s.season_status !== "failed") return redirect(at, "It didn't fail, so there is nothing to try again.");
    await env.DB.batch([s.season_next ? askNext(env, slug, runnerOf(who), s.season_note) : askSeason(env, slug, who, s.season_note), did(env, `s:${slug}`, who, "Asked the writers to try again.")]);
    return redirect(at, `Asked. ${await engineNote(env, who)}`);
  }
  if (action === "keep") {
    const r = await env.DB.prepare("UPDATE shows SET season_status = 'draft', season_note = '', season_error = '', season_next = 0 WHERE slug = ? AND season_status = 'failed' AND season <> ''").bind(slug).run();
    return redirect(at, r.meta.changes ? "Kept as it was. Say yes to go on." : "There is nothing to keep.");
  }
  if (action === "season" || action === "other") {
    const next = await nextStep(env, slug), season = seasonOf(s);
    if (action === "season" ? !(next && "over" in next) : s.season_status !== "draft" || !season) return redirect(at, "The writers can't do that now.");
    const note = [action === "other" ? `Not this one, which was turned down: "${season!.title}" (${season!.question}). Bring a clearly different story.` : "", get("note", 1000)].filter(Boolean).join("\n");
    if (action === "other" && (await planFrom(env, slug, { season: s.season, season_next: 1 })).season?.episodes[0].n === season!.episodes[0].n) return redirect(at, "Some of its episodes are already made, so it can only be changed.");
    await env.DB.batch([askNext(env, slug, runnerOf(who), note, size), did(env, `s:${slug}`, who, action === "other" ? `Asked for a different story than ${season!.title}.` : "Asked for the next story.")]);
    return redirect(at, `Asked. ${await engineNote(env, who)}`);
  }
  return redirect(at);
}

export async function handleStory(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url), path = url.pathname, msg = url.searchParams.get("msg") ?? "";
  if (path === "/projects/new" && request.method === "GET" && url.searchParams.get("how") !== "form") return chatPage(env, null, msg);
  const c = /^\/projects\/new\/(chat|[0-9a-f]{12})(?:\/(back|rest|done))?$/.exec(path);
  if (c) {
    if (request.method === "POST" && !c[2]) return takeAnswer(request, env, c[1], who);
    const chat = await env.DB.prepare("SELECT * FROM story_chats WHERE id = ?").bind(c[1]).first<Chat>();
    if (!chat) return redirect("/projects/new", "That chat is over. Start a new one.");
    if (request.method === "POST" && c[2] === "back") return back(env, chat);
    if (request.method === "POST" && c[2] === "rest") return rest(env, chat);
    let f = new FormData();
    if (request.method === "POST") { try { f = await request.formData(); } catch { /* a button without fields */ } }
    else url.searchParams.forEach((v, k) => f.set(k, v));
    const length = lengthOf(f);
    if (length === null) return redirect(`/projects/new/${chat.id}`, BAD_LENGTH, "#now");
    return request.method === "POST" ? finish(env, chat, who, planned(String(f.get("length") ?? ""))) : chatPage(env, chat, msg, who, length);
  }
  const ed = /^\/projects\/([a-z0-9-]+)\/story\/edit(?:\/(\d{1,4}))?$/.exec(path);
  if (ed) return request.method === "POST" ? saveEdit(request, env, ed[1], Number(ed[2] ?? 0), who) : editPage(env, ed[1], Number(ed[2] ?? 0), msg);
  const m = /^\/projects\/([a-z0-9-]+)\/story(?:\/(chat|yes|next|change|again|season|other|wish|keep))?$/.exec(path);
  if (!m) return null;
  if (request.method === "GET") return redirect(`/projects/${m[1]}`, msg, "#story");  // the story is the series' own page now
  return request.method === "POST" && m[2] ? storyAction(request, env, m[1], m[2], who) : null;
}
