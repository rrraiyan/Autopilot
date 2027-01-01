// A show's story: the short chat it starts from, and the season the writers plan from it. The questions are asked here, at once
// and without an AI; the writers then read every answer, plan the whole season, and ask back what they had to decide themselves.
// Nothing is made until the owner says yes to the storyline. After that each episode is its next step, in order, and the engine
// gives its writers what really happened in the ones before (src/autopilot/shows/season.py).
import { did, noteStatement } from "./activity";
import { catchesOf, known, levelOf, levelWords, Plan, planWords, readyLevels } from "./catches";
import { Env, now } from "./db";
import { engineNote, STATUS_WORDS } from "./episodes";
import { languageName, languageOf, languageSelect } from "./languages";
import { lengthField, lengthOf, lengthWords, usualLength, BAD_LENGTH } from "./length";
import { runnerOf } from "./runners";
import { GENRES, insertShow } from "./shows";
import { queueEpisode } from "./studio";
import { emblem } from "./theme";
import { by, count, esc, form, live, notFound, page, redirect } from "./ui";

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
const SIZES = [6, 8, 10, 12];
const YOU = "You decide";

const QUESTIONS: Question[] = [
  { key: "genre", ask: () => "What kind of story is it, and in which language?", example: "", must: true, only: "new" },
  { key: "lead", ask: () => "Who is it about? A name and a few words are enough.", example: "Rafi, a night guard who sends all his money home", must: true, only: "new" },
  { key: "want", ask: (_, show) => (show ? `What should the main character of ${show} want more than anything?` : "What do they want more than anything?"), example: "To bring his sister to the city before winter" },
  { key: "against", ask: (a) => AGAINST[a.genre] ?? AGAINST.drama, example: "" },
  { key: "hides", ask: () => "What are they hiding, or refusing to see about themselves? This is where the story gets its heart.", example: "He lost the job she is proud of, and he still writes home about it" },
  { key: "people", ask: (_, show) => (show ? "Who else should matter in this season, and what do they want?" : "Who else matters? One line each, with what they want."), example: "Mina, his sister, who wants to stay where she is" },
  { key: "feel", ask: () => "When the last episode ends, what should stay with the viewer?", example: "That being loved and being known are not the same", chips: ["A warm heart", "A good cry", "Hope", "A chill that stays"] },
  { key: "rules", ask: () => "Is there anything it must have, or must never do? A moment from a show you love is a good answer too.", example: "Nobody is a villain. I still think about the ending of…" },
  { key: "level", ask: () => "How good should it look? Richer takes longer.", example: "", must: true, only: "new", short: true },
  { key: "size", ask: () => "How many episodes until it ends?", example: "", chips: SIZES.map((n) => `${n} episodes`), short: true },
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
    <form method="post" action="${action}/done"><input type="hidden" name="length" value="${esc(length)}"><button class="big">${of ? "Plan the season" : "Create the show"}</button></form>
    <p class="muted">The writers plan the whole season with its ending and show it to you. No episode is made before your yes.</p>`;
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
    env.DB.prepare("UPDATE shows SET talk = ?, season_status = 'wanted', season_note = '', season_error = '', season_by = ?, season_asked = ?, season_length = ?, auto_days = ?, auto_by = ?, length = ?, level = CASE WHEN ? THEN ? ELSE level END, ideas_wanted = 0, start_first = NULL WHERE slug = ?")
      .bind(transcript(chat, a, name || undefined), runnerOf(who), t, parseInt(a.size), days, runnerOf(who), length, chat.show ? 0 : 1, levelOf(a.level).key, slug),
    did(env, `s:${slug}`, who, "Told the writers what the story is about. They are planning the season."),
  ]);
  return redirect(`/projects/${slug}/story`, `Thank you. ${await engineNote(env, who)}`);
}
/** A name until the story has one: the season's title takes its place. */
const untitled = (genre: string): string => `New ${GENRES.find(([k]) => k === genre)?.[1].toLowerCase() ?? "story"} show`;

// ---------- the season ----------

export interface Step { n: number; title: string; pitch: string; because: string; changes: string; when?: string; feels?: string; cast?: string[]; places?: string[] }
interface Thread { id: string; what: string; opens: number; grows?: number[]; pays: number; how?: string }
export interface Season { title: string; heart: string; question: string; ending: string; number?: number; lead: { name: string; wants: string; needs: string; believes: string };
  people?: { name: string; wants: string; hides: string; changes: string }[]; threads: Thread[]; episodes: Step[]; asks?: { question: string; assumed: string }[]; bolder?: { idea: string; why: string }[]; new?: { characters?: { name: string; who: string; look: string }[]; places?: { key: string; look: string }[] }; editor?: { score: number; passed: boolean; notes?: string[] } }
export interface StoryRow { slug: string; name: string; genre: string; season: string; season_status: string; season_error: string; season_note: string; talk: string; updated_at: string; auto_days?: string }

export const seasonOf = (s: { season?: string }): Season | null => (s.season ? JSON.parse(s.season) : null);
const texts = (x: any, ...keys: string[]): boolean => Boolean(x) && typeof x === "object" && keys.every((k) => typeof x[k] === "string" && x[k].trim());

/** The season from the engine, if it has the shape these pages and the writers rely on. */
export function seasonFromEngine(x: any): string | null {
  const ok = texts(x, "title", "heart", "question", "ending") && texts(x.lead, "name", "wants", "needs", "believes") && Array.isArray(x.threads) && Array.isArray(x.episodes) && x.episodes.length > 0
    && x.episodes.every((e: any, i: number) => e?.n === x.episodes[0].n + i && Number.isInteger(e.n) && e.n > 0 && texts(e, "title", "pitch", "because", "changes"))
    && x.threads.every((t: any) => texts(t, "id", "what") && Number.isInteger(t.opens) && Number.isInteger(t.pays))
    && (x.people ?? []).every((p: any) => texts(p, "name", "wants", "hides", "changes")) && (x.new?.characters ?? []).every((c: any) => texts(c, "name", "who", "look")) && (x.new?.places ?? []).every((w: any) => texts(w, "key", "look")) && (x.asks ?? []).every((q: any) => texts(q, "question", "assumed")) && (x.bolder ?? []).every((q: any) => texts(q, "idea", "why"));
  const text = ok ? JSON.stringify(x) : "";
  return text && text.length <= 100_000 ? text : null;
}

/** POST /api/shows/<show>/season: the plan, or why there is none. `asked` says which wish it answers: a newer one keeps it waiting. */
export async function takeSeason(env: Env, slug: string, body: any, cloud: string): Promise<{ error?: string }> {
  const s = await env.DB.prepare("SELECT slug, name, genre, season, season_status, season_asked FROM shows WHERE slug = ?").bind(slug).first<StoryRow & { season_asked: string }>();
  if (!s) return { error: "no such show" };
  const newer = s.season_asked !== String(body.asked ?? "");
  if (typeof body.failed === "string") {
    if (!newer) await env.DB.batch([
      env.DB.prepare("UPDATE shows SET season_status = 'failed', season_error = ? WHERE slug = ?").bind(body.failed.slice(0, 300), slug),
      noteStatement(env, `s:${slug}`, "step", "The storyline could not be planned.", { author: cloud, status: "failed" })]);
    return {};
  }
  const season = seasonFromEngine(body.season);
  if (!season) return { error: "bad season" };
  const rename = s.name === untitled(s.genre) ? (JSON.parse(season) as Season).title.slice(0, 80) : s.name;
  await env.DB.batch([
    env.DB.prepare("UPDATE shows SET season = ?, season_status = ?, season_note = CASE WHEN ? THEN season_note ELSE '' END, season_error = '', settings_dirty = CASE WHEN name <> ? THEN 1 ELSE settings_dirty END, name = ? WHERE slug = ?")
      .bind(season, newer ? "wanted" : "draft", newer ? 1 : 0, rename, rename, slug),
    noteStatement(env, `s:${slug}`, "step", "The storyline is ready for you to read.", { author: cloud })]);
  return {};
}

interface Made { id: string; step: number; status: string; memory: string }
/** The episode that stands for each step: the newest one. */
async function madeOf(env: Env, slug: string): Promise<Map<number, Made>> {
  const rows = (await env.DB.prepare("SELECT id, step, status, memory FROM episodes WHERE series = ? AND step > 0 ORDER BY created_at, id").bind(slug).all<Made>()).results;
  return new Map(rows.map((e) => [e.step, e]));
}

export type Next = { step: Step } | { wait: string; href?: string } | { over: true };
/** What comes next in a show's story; null for a show without a storyline. One step at a time and in order: the writers of a step
 *  need to know how the one before really went. */
export async function nextStep(env: Env, slug: string): Promise<Next | null> {
  const s = await env.DB.prepare("SELECT season, season_status FROM shows WHERE slug = ?").bind(slug).first<{ season: string; season_status: string }>();
  if (!s?.season_status) return null;
  const href = `/projects/${slug}/story`, season = seasonOf(s);
  if (s.season_status === "wanted") return { wait: "The writers are still working on the storyline.", href };
  if (s.season_status === "failed") return { wait: "The storyline could not be planned. Open it to try again.", href };
  if (s.season_status !== "approved" || !season) return { wait: "The storyline is waiting for your yes.", href };
  const made = await madeOf(env, slug);
  for (const step of season.episodes) {
    const e = made.get(step.n);
    if (!e || e.status === "rejected") return { step };
    if (e.status === "script_ready") return { wait: `The script of episode ${step.n} is waiting for you to read it.`, href: `/episodes/${encodeURIComponent(e.id)}/script` };
    if (["failed", "stopped"].includes(e.status)) return { wait: `Episode ${step.n} needs a hand first. The story goes in order.`, href: `/episodes/${encodeURIComponent(e.id)}` };
    if (!["awaiting_approval", "approved"].includes(e.status)) return { wait: `Episode ${step.n} is still being made. The next one needs to know how it goes.`, href: `/episodes/${encodeURIComponent(e.id)}` };
  }
  return { over: true };
}

/** Starts the next step. Returns the new episode's id, or null when there is none to start now. */
export async function startStep(env: Env, slug: string, who: string, o: { length?: string; review?: boolean; said?: string } = {}, extra = ""): Promise<string | null> {
  const next = await nextStep(env, slug);
  return next && "step" in next ? queueEpisode(env, slug, `${next.step.title}\n${next.step.pitch}${extra}`, who, { ...o, step: next.step.n }) : null;
}

/** Asks for a plan, a change to it, or the next season. */
export const askSeason = (env: Env, slug: string, who: string, note = "") =>
  env.DB.prepare("UPDATE shows SET season_status = 'wanted', season_note = ?, season_error = '', season_by = ?, season_asked = ? WHERE slug = ?").bind(note, runnerOf(who), now(), slug);

// ---------- pages ----------

const STATE: Record<string, [string, string]> = { wanted: ["running", "Being planned"], draft: ["awaiting_approval", "Waiting for your yes"], approved: ["approved", "Approved"], failed: ["failed", "Failed"] };

/** The story on the show's own page: where it stands and the one thing to do next. */
export async function storyCard(env: Env, s: StoryRow, outside = true): Promise<string> {
  const base = `/projects/${esc(s.slug)}/story`, season = seasonOf(s), next = await nextStep(env, s.slug);
  if (!next) return `<div class="card"><h3>This show has no storyline yet</h3><p>Answer a few short questions, and the writers plan a whole season: one story, step by step, with an ending.</p><div class="row">${form(`${base}/chat`, "Tell the writers", "main")}</div></div>`;
  const [cls, words] = STATE[s.season_status], at = "step" in next ? next.step.n : 0;
  const what = "step" in next ? `<h3>Next: episode ${next.step.n}, ${esc(next.step.title)}</h3><p>${esc(next.step.pitch)}</p>` : "wait" in next ? `<p>${esc(next.wait)}</p>` : `<p>Every episode of this season is made.</p>`;
  return `<div class="card"><p style="margin-top:0"><span class="chip ${cls}">${words}</span>${season && at ? ` <small>${at - season.episodes[0].n} of ${season.episodes.length} made</small>` : ""}</p>${season && outside ? `<p><b>${esc(season.title)}.</b> ${esc(season.question)}</p>` : ""}${what}
    <div class="row">${"step" in next ? form(`${base}/next`, `Make episode ${next.step.n}`, "main") : "over" in next ? form(`${base}/season`, "Plan the next season", "main") : ""}${outside || ("wait" in next && next.href?.startsWith("/episodes/")) ? `<a class="btn${s.season_status === "draft" ? " main" : ""}" href="${"wait" in next && next.href ? esc(next.href) : base}">${s.season_status === "draft" ? "Read it" : "wait" in next && next.href && next.href !== `/projects/${s.slug}/story` ? "Open the episode" : "Open the storyline"}</a>` : ""}</div></div>`;
}

async function storyPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<StoryRow & { run_by?: string }>();
  if (!s) return notFound("/projects", "See all shows");
  const base = `/projects/${esc(slug)}/story`, season = seasonOf(s), made = await madeOf(env, slug), o = { msg, back: [`/projects/${slug}`, s.name] as [string, string], heading: false };
  const talk = s.talk ? `<details><summary>What you told the writers</summary><p class="pre">${esc(s.talk.replace(/^Asked: /gm, "").replace(/^Answer: /gm, "→ "))}</p></details>` : "";
  const state = s.season_status === "wanted" ? `<div class="card track"><p class="nowline">${season ? "The writers are changing the storyline." : "The writers are planning your season."}</p><p>They plan every episode, a story editor looks for holes, and they fix them. It comes with the cloud's next run, and this page updates by itself.</p>${s.season_note ? `<p class="muted">You asked: ${esc(s.season_note)}</p>` : ""}</div>`
    : s.season_status === "failed" ? `<div class="card"><p class="bad">The storyline could not be planned. ${esc(s.season_error)}</p>${form(`${base}/again`, "Try again", "main")}</div>` : "";
  if (!season) return page(`The story of ${s.name}`, "/projects", `<h1>The story of ${esc(s.name)}</h1>${live("state", state || await storyCard(env, s))}${talk}`, { ...o, poll: s.season_status === "wanted" ? 15 : undefined });
  const thread = (n: number) => season.threads.flatMap((t) => (t.opens === n ? [`Plants: ${t.what}`] : t.pays === n ? [`Pays off: ${t.what}. ${t.how ?? ""}`] : t.grows?.includes(n) ? [`Comes back: ${t.what}`] : []));
  const steps = season.episodes.map((e, i) => {
    const m = made.get(e.n), memory = m?.memory ? JSON.parse(m.memory) : null;
    return `<li class="${m && m.status !== "rejected" ? "past" : ""}"><span class="dot"></span><div><h3>${e.n}. ${esc(e.title)}${m ? ` <a class="chip ${esc(m.status)}" href="/episodes/${encodeURIComponent(m.id)}">${esc(STATUS_WORDS[m.status] ?? m.status)}</a>` : ""}</h3>
      ${e.when ? `<p class="cause">${esc(e.when)}</p>` : ""}<p class="cause">${i ? "Why it happens: " : ""}${esc(e.because)}</p><p>${esc(e.pitch)}</p><p><b>What changes:</b> ${esc(e.changes)}</p>
      ${memory ? `<p><b>What really happened:</b> ${esc(memory.happened)}</p>` : ""}${thread(e.n).length ? `<details><summary>Threads</summary><ul>${thread(e.n).map((t) => `<li>${esc(t)}</li>`).join("")}</ul></details>` : ""}</div></li>`;
  }).join("");
  const ideas = (season.bolder ?? []).map((b, i) => `<div class="idea"><p><b>${esc(b.idea)}</b><br>${esc(b.why)}</p><form method="post" action="${base}/change"><input type="hidden" name="bold" value="${i}"><button>Build this in</button></form></div>`).join("");
  const fresh = [...(season.new?.characters ?? []).map((c) => `<p><b>${esc(c.name)}</b>, ${esc(c.who)}. ${esc(c.look)}</p>`), ...(season.new?.places ?? []).map((w) => `<p><b>${esc(w.key.replaceAll("_", " "))}</b>, a place. ${esc(w.look)}</p>`)];
  const draft = s.season_status === "draft", asks = season.asks ?? [], low = season.editor && !season.editor.passed;
  const change = s.season_status === "wanted" ? "" : `<h2 id="change">${draft ? "Something not right?" : "Change what comes next"}</h2><form method="post" action="${base}/change" class="card">
      ${draft ? asks.map((q, i) => `<label>${esc(q.question)} <small>I assumed: ${esc(q.assumed)}</small><input type="text" name="ask${i}" maxlength="400" placeholder="Leave empty if that is fine"></label>`).join("") : ""}
      <label>${draft && asks.length ? "Anything else?" : "Tell the writers"}<textarea name="note" rows="3" maxlength="2000" placeholder="Ammu should find out before the wedding, not after"></textarea></label><button>Send to the writers</button>
      <p class="muted">They change that, and everything it breaks elsewhere.${made.size ? " Episodes already made stay as they are." : ""}</p></form>`;
  return page(season.title, "/projects", `<h1>${esc(season.title)}</h1><p class="lead">${esc(season.question)}</p>${live("state", state || (s.season_status === "approved" ? await storyCard(env, s, false) : ""))}
    <section class="card"><p style="margin-top:0"><small>What it is really about</small><br><b>${esc(season.heart)}</b></p>
      <p><small>${esc(season.lead.name)} wants</small><br>${esc(season.lead.wants)}</p><p><small>But needs</small><br>${esc(season.lead.needs)}</p><p><small>And wrongly believes</small><br>${esc(season.lead.believes)}</p></section>
    ${fresh.length ? `<div class="card"><p><b>New in this season</b></p>${fresh.join("")}<p><small>Each is built once, when the first episode that needs them is made.</small></p></div>` : ""}
    ${season.people?.length ? `<details class="card fold"><summary>The people around ${esc(season.lead.name)}</summary>${season.people.map((p) => `<p><b>${esc(p.name)}</b> wants ${esc(p.wants)}. Hides: ${esc(p.hides)}. Changes: ${esc(p.changes)}.</p>`).join("")}</details>` : ""}
    <h2>${count(season.episodes.length, "episode")}, one story</h2><ol class="stops story">${steps}</ol>
    <section class="card"><p style="margin:0"><small>How it ends</small><br>${esc(season.ending)}</p></section>
    ${low ? `<details class="card fold"><summary>The story editor still has doubts: ${season.editor!.score} out of 10</summary><ul>${(season.editor!.notes ?? []).map((n) => `<li>${esc(n)}</li>`).join("")}</ul></details>` : ""}
    ${draft ? `<div class="decide"><div class="row">${form(`${base}/yes`, "Yes, this is our story", "go")}<a class="btn" href="#change">Change it</a></div></div>` : ""}${draft && ideas ? `<h2>Bolder, if you like</h2><div class="card">${ideas}</div>` : ""}${change}${talk}`, { ...o, poll: s.season_status === "wanted" ? 15 : undefined });
}

async function storyAction(request: Request, env: Env, slug: string, action: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ? AND kind = 'series'").bind(slug).first<StoryRow & { status: string }>(), at = `/projects/${slug}/story`;
  if (!s) return redirect("/projects", "That show is not here.");
  if (action === "chat") return redirect(`/projects/new/${(await openChat(env, slug, who)).id}`);
  if (action === "yes") {
    const r = await env.DB.prepare("UPDATE shows SET season_status = 'approved' WHERE slug = ? AND season_status = 'draft'").bind(slug).run();
    if (!r.meta.changes) return redirect(at, "There is no storyline waiting for a yes.");
    await did(env, `s:${slug}`, who, "Said yes to the storyline.").run();
    if (s.status !== "ready") return redirect(at, "It's a yes. Episodes start once the cast is painted.");
    const id = s.auto_days ? await startStep(env, slug, who) : null;
    return id ? redirect(`/episodes/${id}`, `It's a yes, and the next episode has started. ${await engineNote(env, who)}`) : redirect(at, "It's a yes. Start the first episode when you like.");
  }
  if (action === "next") {
    if (s.status !== "ready") return redirect(at, "The show is not ready yet: its cast is still being painted.");
    const id = await startStep(env, slug, who), next = id ? null : await nextStep(env, slug);
    return id ? redirect(`/episodes/${id}`, `Episode started. ${await engineNote(env, who)}`) : redirect(at, next && "wait" in next ? next.wait : "There is no episode to start.");
  }
  if (action === "change") {
    let f: FormData;
    try { f = await request.formData(); } catch { return redirect(at, "That did not send. Try again."); }
    const season = seasonOf(s), get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
    const note = [...(season?.asks ?? []).map((q, i) => (get(`ask${i}`, 400) ? `You asked: ${q.question} Answer: ${get(`ask${i}`, 400)}` : "")), get("note", 2000), season?.bolder?.[Number(get("bold", 2) || -1)]?.idea ?? ""].filter(Boolean).join("\n");
    if (!note) return redirect(at, "Write what should change first.", "#change");
    if (!season) return redirect(at, "There is no storyline to change yet.");
    const all = s.season_status === "wanted" && s.season_note ? `${s.season_note}\n${note}` : note;  // two wishes in a row are both kept
    await env.DB.batch([askSeason(env, slug, who, all), did(env, `s:${slug}`, who, `Asked the writers to change the storyline: ${note}`)]);
    return redirect(at, `Sent to the writers. ${await engineNote(env, who)}`);
  }
  if (action === "again" || action === "season") {
    const next = await nextStep(env, slug), good = action === "again" ? s.season_status === "failed" : next && "over" in next;
    if (!good) return redirect(at, "The writers can't do that now.");
    await env.DB.batch([askSeason(env, slug, who, action === "again" ? s.season_note : ""), did(env, `s:${slug}`, who, action === "again" ? "Asked for the storyline again." : "Asked for the next season.")]);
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
  const m = /^\/projects\/([a-z0-9-]+)\/story(?:\/(chat|yes|next|change|again|season))?$/.exec(path);
  if (!m) return null;
  if (request.method === "GET" && !m[2]) return storyPage(env, m[1], msg);
  return request.method === "POST" && m[2] ? storyAction(request, env, m[1], m[2], who) : null;
}
