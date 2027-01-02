import { activityOf, Activity, answer, commentText, did, EXPLAINER_STEPS, isQuestion, noteStatement, panel, reached, talk, Where } from "./activity";
import { decide, Env, getSettings, now, setSetting } from "./db";
import { makeNow } from "./github";
import { deleteImproveKeys, improveCancel, improveCard, improveGood, improvementOf, improvePage, improveSubmit, improveUpload, improveUse } from "./improve";
import { stepsPanel } from "./log";
import { choicesPanel, exact, Issue, issueItems, Parts, partKeys, plainRun, scriptStands, stagesPanel } from "./stages";
import { deleteKeys, signedUrl } from "./store";
import { costs, PAUSED, pausing } from "./pause";
import { afterApproval, explainerPieces, explainerRef, publishesItself, publishPanel, releaseExplainer, when } from "./posts";
import { runnerName, runnerOf } from "./runners";
import { EXPLAINERS, hear, verdictCard } from "./rules";
import { respond } from "./assist";
import { ASKED, Quiet, quietExplainer, signals } from "./signal";
import { DAY_NAMES, listed, lookFor, planOf, planWords, subjects } from "./subjects";
import { by, cameFrom, count, esc, form as button, live, notFound, page, redirect } from "./ui";
import { plain } from "./words";


export const VIDEO_WORDS: Record<string, string> = {
  making: "Being made", paused: "Paused", needs_attention: "Needs attention", awaiting_approval: "Ready for your approval",
  approved: "Approved", rejected: "Rejected", published: "Published",
};
const statusWords = (s: string): string => VIDEO_WORDS[s] ?? s;

const jsonOr = <T>(s: string, fallback: T): T => {
  try {
    const v = JSON.parse(s);
    return v === null || v === undefined ? fallback : v;
  } catch {
    return fallback;
  }
};

/** Same video-id rules as the Python side: watch?v=ID, youtu.be/ID, shorts/ID; ID is 11 chars of A-Za-z0-9_-. */
export function youtubeId(link: string): string | null {
  const text = link.trim();
  let u: URL;
  try {
    u = new URL(text.includes("://") ? text : `https://${text}`);
  } catch {
    return null;
  }
  if (u.protocol !== "https:" && u.protocol !== "http:") return null;
  const host = u.hostname.toLowerCase().replace(/^(www|m)\./, "");
  let id: string | null = null;
  if (host === "youtube.com") {
    if (u.pathname === "/watch") id = u.searchParams.get("v");
    else id = /^\/shorts\/([^/]+)\/?$/.exec(u.pathname)?.[1] ?? null;
  } else if (host === "youtu.be") {
    id = /^\/([^/]+)\/?$/.exec(u.pathname)?.[1] ?? null;
  }
  return id && /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
}

interface VideoRow {
  id: number;
  topic_id: number;
  profile: string;
  slug: string;
  status: string;
  issues: string;
  metadata: string;
  script: string;
  files: string;
  youtube_url: string;
  note: string;
  pause?: string;
  ai_calls: number;
  minutes: number;
  topic?: string;  // the topic's title, where the query asks for it
}
const WITH_TOPIC = "SELECT v.*, (SELECT title FROM topics t WHERE t.id = v.topic_id) AS topic FROM videos v";
interface FileEntry {
  file: string;
  role: string;
  key: string;
}

/** Its title; before it has one, its topic, which a person recognises better than a file name. */
export const videoTitle = (v: Pick<VideoRow, "id" | "metadata" | "slug" | "topic">): string => String(jsonOr<any>(v.metadata, {}).title || v.topic || v.slug || `Video ${v.id}`);
/** A finished long video, Short or reel that is still in storage, so it can be watched here. */
const watchable = (f: FileEntry): boolean => Boolean(f.key) && f.role !== "own" && /\.(mp4|webm|mov)$/i.test(f.file);
const issuesOf = (s: string): Issue[] => { const v = jsonOr<any>(s, []); return Array.isArray(v) ? v : []; };
const partsOf = (v: unknown): Parts => { const p = jsonOr<any>(String((v as any)?.parts ?? ""), {}); return p && typeof p === "object" && !Array.isArray(p) ? p : {}; };

/** What can be done with a video that stopped, or that isn't right. Nothing while its pictures are being changed by hand.
 *  `silent`: it counts as being made, but nothing was heard from it for too long, so it is treated as stopped. */
function ways(v: VideoRow, silent = false): { goOn: boolean; voice: boolean; again: boolean } {
  const open = !(v as any).improve, script = scriptStands(jsonOr<any>(v.script, {}), issuesOf(v.issues)), parts = partsOf(v), files = jsonOr<FileEntry[]>(v.files, []);
  const spoken = Boolean(parts.voice || parts.takes?.length || files.some(watchable)), stopped = v.status === "needs_attention" || (silent && v.status === "making");
  return { goOn: open && (v.status === "paused" || (stopped && script)), voice: open && script && spoken && (stopped || v.status === "awaiting_approval"), again: open && stopped };
}
/** What can be done with an explainer as it is now, as its page offers it: `v` is its newest video, if there is one. */
export async function explainerWays(env: Env, t: any, v: any): Promise<{ goOn: boolean; voice: boolean; again: boolean; pause: boolean; now: boolean; hold: boolean }> {
  const gone = v && t.status === "making" && quietExplainer({ status: "making", video: v.id, updated_at: v.updated_at }, await signals(env)), waiting = t.status === "approved" || (t.status === "making" && !gone);
  const can = v && !waiting && !["published", "rejected"].includes(v.status) ? ways(v, Boolean(gone)) : { goOn: false, voice: false, again: false }, back = v && resumes(t, v.id);
  return { ...can, pause: v?.status === "making" && !v.pause && !gone, now: ["approved", "proposed"].includes(t.status) && !back || (t.status === "paused" && v?.status !== "paused"), hold: t.status === "approved" && !back };
}
/** Whether this video waits for the cloud to go on with it. */
const resumes = (t: { status?: string; resume?: string } | null, id: number): boolean => t?.status === "approved" && jsonOr<any>(t.resume ?? "", {}).video === id;

async function form(request: Request): Promise<FormData | null> {
  try {
    return await request.formData();
  } catch {
    return null;
  }
}
const field = (f: FormData, name: string): string => {
  const v = f.get(name);
  return typeof v === "string" ? v : "";
};

// ---------- Following an explainer ----------

const PROGRESS: [RegExp, number, string][] = [[/^Checking which AI/, 1, "Checking which AI helpers are free."], [/^Research/, 1, "Finding and reading sources."], [/^Script: checking/, 2, "Checking every claim in the script."], [/^Script/, 2, "Writing the script."],
  [/^Pictures/, 3, "Planning a picture for every phrase."], [/^Reels: voic/, 4, "Recording the reels."], [/^Reels: render/, 4, "Putting the reels together."], [/^Reels/, 4, "Choosing pictures for the reels."],
  [/^Long video: voic/, 4, "Recording the long video."], [/^Long video: render/, 4, "Putting the long video together."], [/^Long video/, 4, "Choosing pictures for the long video."]];

/** Where an explainer is on its road, from its topic's state and the maker's last line. */
export function whereTopic(status: string, progress = "", silent: Quiet | null = null): Where {
  const steps = EXPLAINER_STEPS;
  if (silent) return { ...whereTopic(status, progress), mood: "stop", now: silent.text };
  if (status === "making") { const p = PROGRESS.find(([re]) => re.test(progress ?? "")); return { steps, at: p?.[1] ?? 1, mood: "go", now: p?.[2] ?? (progress || "The cloud has started on it.") }; }
  if (status === "made") return { steps, at: 5, mood: "done", now: "Ready." };
  if (status === "paused") { const p = progress ? whereTopic("making", progress) : null; return { steps, at: p?.at ?? 0, mood: "wait", now: PAUSED }; }
  if (status === "failed") return { steps, at: 1, mood: "stop", now: "It stopped before it was finished." };
  return { steps, at: 0, mood: "wait", now: "In line. The cloud hasn't started on it yet." };
}

const instant = (env: Env): boolean => Boolean(env.GITHUB_TOKEN && env.GITHUB_REPO);
/** What an explainer in line is waiting for. */
async function topicWait(env: Env, t: { make_now_by: string | null; asked?: string | null }): Promise<string> {
  if (t.make_now_by !== null) {
    const name = runnerName(t.make_now_by), invite = name ? await env.DB.prepare("SELECT engine_seen FROM invites WHERE name = ? AND revoked = 0").bind(name).first<{ engine_seen: string }>() : null;
    const keys = name && invite && !invite.engine_seen ? ` It runs on ${name}'s own keys, which haven't been used yet: Settings, then Team, lists them.` : "";
    if (!name || invite) return `The cloud looks for requests by itself every few hours and starts this one then.${keys}`;
  }
  if (t.asked && instant(env)) return "The cloud was asked to start. That can take a few minutes. If nothing moves, tap Make now.";
  const days = planWords(await getSettings(env), (await subjects(env)).name);
  return days ? `One explainer is made ${days}, the first in line first. Tap Make now to have this one sooner.` : "Explainers are made only when you ask. Tap Make now to start this one.";
}
const topicStop = (a: Activity): number => Number(a.stage) || 0;

/** An explainer before its video exists. Once it does, its own page takes over. */
async function topicPage(env: Env, id: number, msg: string): Promise<Response> {
  const [t, v] = await Promise.all([env.DB.prepare(`SELECT t.*, ${ASKED} AS asked FROM topics t WHERE id = ?`).bind(id).first<any>(), env.DB.prepare("SELECT id, status FROM videos WHERE topic_id = ? ORDER BY id DESC LIMIT 1").bind(id).first<{ id: number; status: string }>()]);
  if (!t) return notFound("/topics", "See all topics");
  if (v && (!(["approved", "proposed"].includes(t.status) || (t.status === "paused" && v.status !== "paused")) || resumes(t, v.id))) return redirect(`/videos/${v.id}`, msg);
  const rows = await activityOf(env, `t:${id}`), open = ["approved", "proposed"].includes(t.status), held = t.status === "paused", silent = quietExplainer(t, await signals(env));
  return page(t.title, "/topics", `<p><span class="chip${silent ? " stopped" : ""}">${silent ? silent.chip : open ? "In line" : esc(String(t.status).replace(/^./, (c) => c.toUpperCase()))}</span> <small>Explainer</small></p>
    ${live("where", t.status === "rejected" ? `<p class="muted">This topic was removed.</p>` : panel(whereTopic(t.status, "", silent), reached(rows, t.created_at, topicStop), open ? `<p>${esc(await topicWait(env, t))}</p>` : ""))}
    ${open ? `<div class="row">${button(`/topics/${id}/now`, "Make now", "main")}${t.status === "approved" ? button(`/topics/${id}/pause`, "Pause") : ""}${button(`/topics/${id}/reject`, "Remove", "quiet")}</div>` : held ? `<div class="row">${button(`/topics/${id}/now`, "Resume", "main")}${button(`/topics/${id}/reject`, "Remove", "quiet")}</div>` : ""}
    ${talk(rows, `/topics/${id}/comment`, { hint: "Before it is started, your comments are added to the notes the writer reads." })}
    ${t.detail ? `<h2>Your notes</h2><p class="pre">${esc(t.detail)}</p>` : ""}`, { msg, poll: open || t.status === "making" ? 10 : undefined, back: ["/topics", "Ideas"] });
}

async function topicComment(request: Request, env: Env, id: number, who: string): Promise<Response> {
  const [t, v] = await Promise.all([env.DB.prepare(`SELECT t.*, ${ASKED} AS asked FROM topics t WHERE id = ?`).bind(id).first<any>(), env.DB.prepare("SELECT id, status, metadata, updated_at FROM videos WHERE topic_id = ? ORDER BY id DESC LIMIT 1").bind(id).first<any>()]);
  if (!t) return redirect("/topics", "That topic is not here.");
  const going = v && resumes(t, v.id), open = ["approved", "proposed"].includes(t.status) && !going, back = v && !open ? `/videos/${v.id}` : `/topics/${id}`;
  const text = await commentText(request), author = by(who), at = now();
  if (!text) return redirect(back, "Write something first.");
  let kept = "Noted. It is read once a day, and can become a rule for the next explainers. It doesn't change this video.";
  if (open && !isQuestion(text)) {
    await env.DB.prepare("UPDATE topics SET note = substr(note || ?, 1, 4000) WHERE id = ?").bind(`${t.note ? "\n" : ""}${text}`, id).run();
    kept = "Added to the notes the writer reads.";
  }
  const w = whereTopic(t.status, jsonOr<any>(v?.metadata ?? "", {}).progress, quietExplainer({ ...t, video: v?.id, updated_at: v?.updated_at }, await signals(env)));
  const status = open ? `It's in line and hasn't been started. ${await topicWait(env, t)}` : t.status === "making" ? `It's on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now} I can't say exactly when it will be ready.` : v?.status === "paused" && !going ? PAUSED : going ? `It waits for the cloud to go on with it. ${await topicWait(env, t)}` : v?.status === "needs_attention" ? "It stopped, and a comment doesn't start it again. Use the buttons under \"What happened\" above." : v ? `${statusWords(v.status)}.` : t.status === "paused" ? PAUSED : "This topic is closed.";
  await env.DB.batch([hear(env, EXPLAINERS, `t:${id}`, who, "comment", text), noteStatement(env, `t:${id}`, "comment", text, { author, at })]);
  await respond(env, `t:${id}`, who, text, status, kept, at);
  return redirect(back, "Comment added.", "#comments");
}

export async function handlePages(request: Request, env: Env, who = ""): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname;
  const msg = url.searchParams.get("msg") ?? "";
  let m: RegExpExecArray | null;
  if (request.method === "GET") {
    if (path === "/videos") return videoList(env, msg);
    if ((m = /^\/videos\/(\d+)$/.exec(path))) return videoPage(env, Number(m[1]), msg);
    if ((m = /^\/videos\/(\d+)\/improve$/.exec(path))) return improvePage(env, Number(m[1]), msg, who);
    if ((m = /^\/videos\/(\d+)\/improve\/price$/.exec(path))) return redirect(`/videos/${m[1]}/improve`);
    if (path === "/topics") return topicsPage(env, msg);
    if ((m = /^\/topics\/(\d+)$/.exec(path))) return topicPage(env, Number(m[1]), msg);
    if (path === "/comments") return commentsPage(env, msg);
    if (path === "/settings") return settingsPage(env, msg);
    return notFound();
  }
  if (request.method !== "POST") return notFound();
  if ((m = /^\/topics\/(\d+)\/comment$/.exec(path))) return topicComment(request, env, Number(m[1]), who);
  if ((m = /^\/videos\/(\d+)\/improve\/file$/.exec(path))) return improveUpload(request, env, Number(m[1]));  // its body is the file
  const f = await form(request);
  if (!f) return new Response("Bad form", { status: 400 });
  if ((m = /^\/videos\/(\d+)\/improve\/good$/.exec(path))) return improveGood(env, Number(m[1]), f);
  if ((m = /^\/videos\/(\d+)\/improve\/cancel$/.exec(path))) return improveCancel(env, Number(m[1]), who);
  if ((m = /^\/videos\/(\d+)\/(approve|reject|edit|publish|clear)$/.exec(path))) return videoAction(env, Number(m[1]), m[2], f, who);
  if ((m = /^\/videos\/(\d+)\/(continue|voice|again|stay|pause)$/.exec(path))) return goOn(request, env, Number(m[1]), m[2], who);
  if ((m = /^\/videos\/(\d+)\/improve(?:\/price)?$/.exec(path))) return improveSubmit(env, Number(m[1]), f, who);
  if ((m = /^\/videos\/(\d+)\/improve\/(undo|use)$/.exec(path))) return improveUse(env, Number(m[1]), m[2] === "undo" ? "original" : "improved", who);
  if (path === "/topics/add") return topicAdd(env, f, who);
  if ((m = /^\/topics\/(\d+)\/(approve|reject|next|now|pause)$/.exec(path))) {
    if (!["reject", "pause"].includes(m[2])) await env.DB.prepare("UPDATE topics SET asked_by = ? WHERE id = ?").bind(runnerOf(who), Number(m[1])).run();
    return topicAction(request, env, Number(m[1]), m[2], f, who);
  }
  if ((m = /^\/comments\/([^/]+)\/(approve|reject|edit)$/.exec(path))) {
    return commentAction(env, decodeURIComponent(m[1]), m[2], f, who);
  }
  if (path === "/settings") return settingsSave(env, f);
  return notFound();
}

// ---------- For Home ----------

export const JOBS: Record<string, string> = { trends: "Looking for new topics", comments: "Reading and answering YouTube comments", learn: "Reading your comments for the rule book", make: "Making the explainer" };

/** The explainer side of Home: what to review, and what needs a hand. `toReview` counts the videos only. */
export async function attention(env: Env): Promise<{ review: string; problems: string; toReview: number }> {
  const db = env.DB;
  const settings = await getSettings(env);
  const [attn, waiting, replies, runs, approved, empty] = await db.batch([
    // one that is being made again, or waits to be, needs nothing from anyone
    db.prepare(`${WITH_TOPIC} WHERE status = 'needs_attention' AND NOT EXISTS (SELECT 1 FROM topics t WHERE t.id = v.topic_id AND (t.status IN ('making','paused') OR (t.status = 'approved' AND t.priority > 0))) AND NOT EXISTS (SELECT 1 FROM videos w WHERE w.topic_id = v.topic_id AND w.topic_id > 0 AND w.id > v.id) ORDER BY id DESC`),
    db.prepare(`${WITH_TOPIC} WHERE status = 'awaiting_approval' ORDER BY id DESC`),
    db.prepare("SELECT * FROM comments WHERE reply_status IN ('drafted','posting','failed') ORDER BY published_at"),
    db.prepare("SELECT * FROM runs WHERE status = 'failed'"),
    db.prepare("SELECT COUNT(*) AS n FROM topics WHERE status = 'approved'"),
    db.prepare("SELECT last_end FROM runs WHERE job = 'make' AND detail LIKE 'No topic chosen%'"),
  ]);
  const card = (inner: string) => `<div class="card">${inner}</div>`;
  let review = "", problems = "";
  for (const v of waiting.results as unknown as VideoRow[]) {
    review += card(`<h3><a href="/videos/${v.id}">${esc(videoTitle(v))}</a></h3><small>Explainer, waiting for your approval</small><div class="row"><a class="btn main" href="/videos/${v.id}">Watch first</a><form method="post" action="/videos/${v.id}/approve"><input type="hidden" name="version" value="${esc(versionOf(jsonOr<FileEntry[]>(v.files, [])))}"><button>Approve</button></form></div>`);
  }
  const all = replies.results as any[];
  for (const c of all.slice(0, 5)) {
    const drafted = c.reply_status === "drafted";
    const inner = card(`<small>${drafted ? "Reply waiting for you" : c.reply_status === "posting" ? "Reply stuck while posting. Check YouTube before trying again." : "Reply could not be posted"}</small>
      <p><b>${esc(c.author)}</b>: ${esc(c.text)}</p><p class="muted">${esc(c.reply || c.draft)}</p><a class="btn" href="/comments">Open replies</a>`);
    if (drafted) review += inner; else problems += inner;
  }
  if (all.length > 5) review += card(`<h3><a href="/comments">${count(all.length - 5, "more reply", "more replies")} to look at</a></h3>`);
  for (const v of attn.results as unknown as VideoRow[]) {
    problems += card(`<h3><a href="/videos/${v.id}">${esc(videoTitle(v))}</a></h3><small>Explainer</small> <span class="chip needs_attention">Needs a look</span><ul>${issueItems(issuesOf(v.issues))}</ul><div class="row">${ways(v).goOn && !jsonOr<FileEntry[]>(v.files, []).some(watchable) ? button(`/videos/${v.id}/continue`, "Continue", "main") : ""}<a class="btn" href="/videos/${v.id}">See what happened</a></div>`);
  }
  for (const r of runs.results as any[]) {
    problems += card(`<h3>${esc(JOBS[r.job] ?? r.job)} didn't work</h3><small>${r.last_end ? `${esc(when(r.last_end))}, Dhaka time. ` : ""}It is tried again at its next run.</small><p>${esc(plainRun(String(r.detail ?? "")))}</p>${exact([{ check: "run", detail: r.detail }])}`);
  }
  const nothing = empty.results[0] as { last_end: string } | undefined;
  const days = planWords(settings, (await subjects(env)).name);
  if (days && (approved.results[0] as { n: number }).n === 0 && (nothing || settings.topic_mode === "manual")) {
    problems += card(`<h3>${nothing ? "The last explainer run made nothing" : "No topic chosen for the next explainer"}</h3><p class="muted">${nothing ? `It ran${nothing.last_end ? ` ${esc(when(nothing.last_end))}, Dhaka time,` : ""} and found no topic lined up.` : `One is made ${days} from the topics you approve.`}</p><a class="btn" href="/topics">Pick a topic</a>`);
  }
  return { review, problems, toReview: waiting.results.length };
}

// ---------- Videos ----------

async function videoList(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare(`${WITH_TOPIC} ORDER BY id DESC LIMIT 100`).all<VideoRow>()).results;
  const body = rows
    .map((v) => `<div class="item"><div class="body"><a class="t" href="/videos/${v.id}">${esc(videoTitle(v))}</a><br><span class="chip ${esc(v.status)}">${esc(statusWords(v.status))}</span></div></div>`)
    .join("");
  return page("Explainers", "/videos", (body ? `<div class="list">${body}</div>` : `<p class="muted">No explainers yet. <a href="/new?kind=explainer">Create one</a>.</p>`), { msg });
}

async function videoPage(env: Env, id: number, msg: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>();
  if (!v) return notFound();
  const meta = jsonOr<any>(v.metadata, {});
  const script = jsonOr<any>(v.script, {});
  const files = jsonOr<FileEntry[]>(v.files, []);
  const tags = Array.isArray(meta.tags) ? meta.tags.join(", ") : "";
  let players = "";
  for (const f of files) {
    if (!watchable(f) || ["original", "older"].includes(f.role)) continue;  // the version not in use is kept for undo, not shown
    const link = await signedUrl(env, f.key);
    if (link) players += `<figure style="margin:0 0 16px"><video controls playsinline preload="metadata" src="${esc(link)}"></video>${files.filter(watchable).length > 1 ? `<figcaption><small>${esc(({ long: "The video", reel: "Reel", short: "Short" } as Record<string, string>)[String(f.role)] ?? String(f.role).replace(/^./, (c) => c.toUpperCase()))}</small></figcaption>` : ""}</figure>`;
  }
  const auto = !["approved", "published", "rejected", "making"].includes(v.status) && (await publishesItself(env, "explainers"));
  const hold = auto ? `<button class="quiet" name="hold" value="1">Approve, don't publish</button>` : "";
  const open = v.status !== "published" && v.status !== "rejected", making = v.status === "making", paused = v.status === "paused", issues = issuesOf(v.issues), parts = partsOf(v);
  const topic = await env.DB.prepare(`SELECT t.*, ${ASKED} AS asked FROM topics t WHERE id = ?`).bind(v.topic_id).first<any>(), waits = open && !making && resumes(topic, id);
  const title = String(meta.title || topic?.title || videoTitle(v)), playable = files.some(watchable);
  const rows = await activityOf(env, `t:${v.topic_id}`), started = String((v as any).created_at);
  const silent = making ? quietExplainer({ status: "making", video: id, updated_at: (v as any).updated_at }, await signals(env)) : null, can = ways(v, Boolean(silent));
  let body = `${players || (making ? "" : open ? "" : `<p class="msg">The video files were deleted when this was closed.</p>`)}<h1>${esc(title)}</h1>
<p>${waits ? `<span class="chip">In line to go on</span>` : silent ? `<span class="chip stopped">${silent.chip}</span>` : `<span class="chip ${esc(v.status)}">${esc(statusWords(v.status))}</span>`} <small>Explainer</small></p>`;
  if (v.note) body += `<p>Note: ${esc(v.note)}</p>`;
  const w = whereTopic(paused ? "paused" : "making", meta.progress, silent);
  if (making) body += live("where", panel(silent ? { ...w, now: `It seems to have stopped at step ${w.at + 1} of ${w.steps.length}: ${w.steps[w.at].name.toLowerCase()}.` } : w, reached(rows, started, topicStop), silent ? "" : `<p class="muted">You can close this page. The finished video appears on Home.</p>${v.pause ? pausing(v.pause) : `<div class="row">${button(`/videos/${id}/pause`, "Pause")}</div><p class="muted">Pausing lets the next explainer in line start. ${costs("explainer", scriptStands(script, []) ? Math.max(3, w.at) : w.at)}</p>`}`, false));
  else if (paused && !waits) body += live("where", panel(w, reached(rows, started, topicStop), `<div class="row">${button(`/videos/${id}/continue`, "Resume", "main")}</div>`, false));
  if (v.youtube_url) body += `<p>${youtubeId(v.youtube_url) ? `<a class="btn" href="https://youtu.be/${esc(youtubeId(v.youtube_url))}" rel="noreferrer">Open on YouTube</a>` : esc(v.youtube_url)}</p>`;
  if (waits) body += `<section class="card"><h2 style="margin-top:0">It goes on soon</h2><p>${esc(await topicWait(env, topic))}</p><div class="row">${button(`/topics/${v.topic_id}/now`, "Make now", "main")}${button(`/videos/${id}/stay`, "Call it off", "quiet")}</div></section>`;
  else if (issues.length || v.status === "needs_attention" || silent) {
    const way = (action: string, name: string, does: string, main = false) => `<form method="post" action="/videos/${id}/${action}"><button class="way${main ? " main" : ""}"><b>${name}</b><small>${does}</small></button></form>`;
    body += `<section class="card" id="happened"><h2 style="margin-top:0">What ${playable ? "needs a look" : "happened"}</h2><ul>${silent ? `<li>${esc(silent.text)} No reason was given.</li>` : issueItems(issues) || "<li>It stopped without saying why. The stages below show how far it got.</li>"}</ul>
      ${can.goOn && !playable ? `<p>The script is finished and safe, so nothing before that has to be done again.</p>` : ""}${exact(issues)}
      ${open ? `${can.goOn ? way("continue", "Continue", playable ? "Keeps the script and the good recordings, and makes the video again." : "Goes on from where it stopped. Keeps the script and every recording that passed.", !playable) : ""}${can.voice ? way("voice", "Redo the voice", "Keeps the script and records it again. Pictures are chosen again to fit the new timing.") : ""}${can.again ? way("again", "Start again", "Makes a new script and a new video on the same topic. This one stays here.", !can.goOn) : ""}` : ""}</section>`;
  }
  body += await stagesPanel(env, { id, making: making && !silent, paused, script, files, issues, parts });
  body += choicesPanel(parts);
  if (can.voice && !issues.length && !waits) body += `<details><summary>The voice isn't right?</summary><p class="muted">The script stays, and it is recorded again. Pictures are chosen again to fit the new timing. This version stays until the new one is ready.</p>${button(`/videos/${id}/voice`, "Redo the voice")}</details>`;
  const notes = [...(Array.isArray(meta.qa) ? meta.qa : []).filter((q: any) => q?.check !== "qa:info"), ...(Array.isArray(meta.degraded) ? meta.degraded : [])];
  if (notes.length) body += `<h2>Small things noticed</h2><p class="muted">None of these stopped the video.</p><ul>${[...new Set(notes.map((q: any) => plain(q?.detail)))].map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;
  if (!making) body += await improveCard(env, v);
  const improving = ["asked", "running"].includes(improvementOf(v)?.status ?? "");  // approve the new version once it is here
  if (v.status === "awaiting_approval" && !improving && !waits) body += `<div class="decide"><div class="row"><form method="post" action="/videos/${id}/approve"><input type="hidden" name="version" value="${esc(versionOf(files))}"><button class="go">Approve</button>${hold}</form><a class="btn" href="#reject">Reject</a></div></div>`;
  if (v.status === "needs_attention" && playable && !improving && !waits) body += `<div class="decide"><div class="row"><form method="post" action="/videos/${id}/approve"><input type="hidden" name="version" value="${esc(versionOf(files))}"><button class="go">Approve anyway</button>${hold}</form><a class="btn" href="#reject">Reject</a></div></div>`;
  if (v.status === "approved") {
    body += `${await publishPanel(env, "explainers", explainerRef(id))}<details><summary>I uploaded it myself in YouTube Studio</summary><p class="muted">Copy these into YouTube Studio, upload the files, then paste the link below.</p>
<label>Title<textarea readonly rows="2">${esc(meta.title ?? "")}</textarea></label>
<label>Description<textarea readonly rows="8">${esc(meta.description ?? "")}</textarea></label>
<label>Tags<textarea readonly rows="3">${esc(tags)}</textarea></label>
<form method="post" action="/videos/${id}/publish"><label>YouTube link<input type="text" name="link" placeholder="https://youtu.be/..."></label><button class="main">Mark as published and delete the stored files</button></form></details>`;
  }
  if (!making && playable) body += await verdictCard(env, EXPLAINERS, `t:${v.topic_id}`);
  if (v.status === "published" && playable) body += `${await publishPanel(env, "explainers", explainerRef(id))}<details><summary>Free up storage</summary><p class="muted">The video stays on YouTube. Here it can't be watched or published again.</p>${button(`/videos/${id}/clear`, "Delete the stored files", "no")}</details>`;
  if (making || rows.length) body += talk(rows, `/topics/${v.topic_id}/comment`, { hint: "Notes stay with this explainer for everyone who signs in." });
  body += await stepsPanel(env, `t:${v.topic_id}`, making && !silent, started);
  if (open && !making) {
    if (!paused) body += `<details${v.status === "approved" || !playable ? "" : " open"}><summary>Title, description and tags</summary><form method="post" action="/videos/${id}/edit">
<label>Title<input type="text" name="title" value="${esc(meta.title ?? "")}"></label>
<label>Description<textarea name="description">${esc(meta.description ?? "")}</textarea></label><input type="hidden" name="description_was" value="${esc(meta.description ?? "")}">${String(meta.description ?? "").length > 5000 ? `<p class="bad">This is ${String(meta.description).length} characters and YouTube takes 5,000. Shorten it before you upload.</p>` : ""}
<label>Tags <small>separated by commas</small><input type="text" name="tags" value="${esc(tags)}"></label>
<button>Save changes</button></form></details>`;
    body += `<h2 id="reject">Reject it</h2><form method="post" action="/videos/${id}/reject"><label>Why? <small>The writer learns from this.</small><input type="text" name="note" required></label><button class="no">Reject and delete the files</button></form>`;
  }

  if (!making && !paused) body += `<p><small>Took ${esc(Math.round(Number(v.minutes) || 0))} minutes and ${esc(v.ai_calls)} AI requests.</small></p>`;
  return page(title, "/videos", body, { msg, poll: making || waits || ["asked", "running"].includes(improvementOf(v)?.status ?? "") ? 10 : undefined, heading: false, back: ["/videos", "Explainers"] });
}

/** Continue, Redo the voice, Start again, or calling that off. The topic goes first in line, and the engine reads `resume`. */
async function goOn(request: Request, env: Env, id: number, action: string, who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>(), back = `/videos/${id}`;
  const t = v && await env.DB.prepare("SELECT * FROM topics WHERE id = ?").bind(v.topic_id).first<any>();
  if (!v || !t) return notFound("/videos", "See all explainers");
  if (action === "stay") {
    const res = await env.DB.prepare("UPDATE topics SET status = CASE ? WHEN 'awaiting_approval' THEN 'made' WHEN 'paused' THEN 'paused' ELSE 'failed' END, make_now_by = NULL, resume = '' WHERE id = ? AND status = 'approved' AND resume <> ''").bind(v.status, v.topic_id).run();
    if (res.meta.changes) await did(env, `t:${v.topic_id}`, who, "Called it off.").run();
    return redirect(back, res.meta.changes ? "Called off. Nothing changed." : "The cloud has started on it already.");
  }
  if (action === "pause") {  // the engine is told at its next sign of life
    const r = await env.DB.prepare("UPDATE videos SET pause = ? WHERE id = ? AND status = 'making' AND pause = ''").bind(now(), id).run();
    if (r.meta.changes) await did(env, `t:${t.id}`, who, "Asked it to pause.").run();
    return redirect(cameFrom(request, back), r.meta.changes ? "Pausing. It stops within about a minute and keeps what is finished." : v.pause ? "It is pausing already." : "It is not being made, so there is nothing to pause.");
  }
  // one that went quiet counts as stopped, as its page says
  const gone = v.status === "making" ? quietExplainer({ status: "making", video: id, updated_at: (v as any).updated_at }, await signals(env)) : null;
  if (t.status === "approved" || (t.status === "making" && !gone)) return redirect(back, "This one is already in line or being made.");
  const can = ways(v, Boolean(gone));
  if (!(action === "continue" ? can.goOn : action === "voice" ? can.voice : can.again)) return redirect(back, "That can't be done with this video as it is now.");
  if (gone) {
    const r = await env.DB.prepare("UPDATE videos SET status = 'needs_attention', issues = ? WHERE id = ? AND status = 'making' AND updated_at = ?").bind(JSON.stringify([{ check: "run", detail: "The cloud went quiet and gave no reason." }]), id, (v as any).updated_at).run();
    if (!r.meta.changes) return redirect(back, "It just moved on, so it isn't stopped.");
    await noteStatement(env, `t:${t.id}`, "step", "The cloud went quiet and gave no reason, so this counts as stopped.", { status: "failed" }).run();
  }
  if (action === "again") {
    await env.DB.prepare("UPDATE topics SET resume = '' WHERE id = ?").bind(t.id).run();
    return redirect(`/topics/${t.id}`, await startTopic(env, t, who));
  }
  const ask = JSON.stringify({ video: id, redo: action === "voice" || (v.status === "paused" && partsOf(v).redo === "voice") ? "voice" : "" });
  await env.DB.batch([env.DB.prepare(FIRST).bind(t.id), env.DB.prepare("UPDATE topics SET asked_by = ?, resume = ? WHERE id = ?").bind(runnerOf(who), ask, t.id)]);
  await did(env, `t:${t.id}`, who, action === "voice" ? "Asked to record the voice again." : v.status === "paused" ? "Resumed it." : "Asked to continue from where it stopped.").run();
  return redirect(action === "continue" ? cameFrom(request, back) : back, (await makeNow(env, (await getSettings(env)).github_ref, t.id, who)).message);
}

async function deleteVideoFiles(env: Env, v: VideoRow): Promise<number> {
  const files = jsonOr<FileEntry[]>(v.files, []);
  const failed = await deleteKeys(env, files.map((f) => f.key));
  await deleteKeys(env, partKeys(v.id, partsOf(v)));  // the previews of each stage
  await deleteImproveKeys(env, v);  // the small pictures of the Fix scenes page; a missed one is harmless and private
  await env.DB.prepare("UPDATE videos SET files = ? WHERE id = ?")
    .bind(JSON.stringify(files.map((f) => (failed.includes(f.key) ? f : { ...f, key: "" }))), v.id)
    .run();
  return failed.length;
}

const lines = (s: string): string => s.replace(/\r\n?/g, "\n");  // a browser sends every line end as two characters
const UPLOADING = "One of its videos is being uploaded to YouTube right now. Try again in a few minutes.";
/** Which cut of the video a page shows. */
const versionOf = (files: FileEntry[]): string => files.find((f) => f.role === "long")?.key ?? "";
async function videoAction(env: Env, id: number, action: string, f: FormData, who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>();
  if (!v) return notFound();
  const back = `/videos/${id}`;
  const stamp = now();
  // a video that is decided on isn't gone on with any more
  const settled = () => env.DB.prepare("UPDATE topics SET status = 'made', make_now_by = NULL, resume = '' WHERE id = ? AND (status = 'paused' OR (status = 'approved' AND resume <> ''))").bind(v.topic_id).run();
  const ref = String(id), tell = (text: string) => did(env, `t:${v.topic_id}`, who, text).run();
  if (action === "approve") {
    const anyway = v.status === "needs_attention" && jsonOr<FileEntry[]>(v.files, []).some(watchable);
    if (v.status !== "awaiting_approval" && !anyway) return redirect(back, "This video is not waiting for approval.");
    const improving = improvementOf(v);
    if (improving && ["asked", "running"].includes(improving.status)) return redirect(back, "Some scenes are still being changed. Approve once the new version is here and you have watched it.");
    if (f.has("version") && field(f, "version") !== versionOf(jsonOr<FileEntry[]>(v.files, []))) return redirect(back, "Not approved yet: the video changed since you opened this page. Watch this version first.");
    // guarded in the same statement: an improvement started a moment ago wins, so its result is never thrown away
    const ok = await env.DB.prepare("UPDATE videos SET status = 'approved', updated_at = ? WHERE id = ? AND improve = ?").bind(stamp, id, (v as any).improve ?? "").run();
    if (!ok.meta.changes) return redirect(back, "Some scenes are still being changed. Approve once the new version is here and you have watched it.");
    if (anyway) await env.DB.prepare("UPDATE topics SET status = 'made' WHERE id = ? AND status = 'failed'").bind(v.topic_id).run();
    await decide(env, "video", ref, "approve", "", "", anyway ? "approved with issues" : "");
    await settled();
    await tell(anyway ? "Approved the video, with its known problems." : "Approved the video.");
    const ns = explainerPieces(v).map((p) => p.n);
    return redirect(back, `Approved.${await afterApproval(env, "explainers", explainerRef(id), ns, f.has("hold"))}`);
  }
  if (action === "reject") {
    const note = field(f, "note").trim();
    if (!note) return redirect(back, "Please say why you are rejecting it.");
    if (v.status === "published" || v.status === "rejected") return redirect(back, "This video is already closed.");
    const improving = improvementOf(v);  // its files are in use by the job: reject once it has finished
    if (improving && ["asked", "running"].includes(improving.status)) return redirect(back, "Some scenes are still being changed. Reject once that has finished, so no file is left behind.");
    if (!(await releaseExplainer(env, id))) return redirect(back, UPLOADING);
    await env.DB.prepare("UPDATE videos SET status = 'rejected', note = ?, updated_at = ? WHERE id = ?").bind(note, stamp, id).run();
    await decide(env, "video", ref, "reject", "", "", note);
    await settled();
    await hear(env, EXPLAINERS, `t:${v.topic_id}`, who, "rejected", note).run();
    await tell(`Rejected the video. ${note}`);
    const failed = await deleteVideoFiles(env, v);
    return redirect(back, failed ? `Rejected, but ${failed} stored file(s) could not be deleted.` : "Rejected. Stored files deleted.");
  }
  if (action === "edit") {
    const meta = jsonOr<any>(v.metadata, {});
    const next = {
      title: field(f, "title").trim(),
      description: lines(field(f, "description")),
      tags: field(f, "tags").split(",").map((t) => t.trim()).filter(Boolean),
    };
    const before: Record<string, string> = {
      title: String(meta.title ?? ""),
      description: String(meta.description ?? ""),
      tags: Array.isArray(meta.tags) ? meta.tags.join(", ") : "",
    };
    // the page may be older than the picture credits, which change with the scenes: an untouched description is left as it is now
    const seen = f.has("description_was") ? lines(field(f, "description_was")) : before.description;
    if (next.description.trim() === seen.trim()) next.description = before.description;
    else if (seen.trim() !== lines(before.description).trim()) return page("Not saved", "/videos", `<p class="lead">The description changed since you opened the page. Copy what you wrote from here into the newest one.</p><label>Title<input type="text" readonly value="${esc(next.title)}"></label><label>Tags<input type="text" readonly value="${esc(next.tags.join(", "))}"></label><label>Description<textarea readonly rows="12">${esc(next.description)}</textarea></label><a class="btn main" href="${back}">Open the newest one</a>`, { back: [back, "The video"] });
    const after: Record<string, string> = { title: next.title, description: next.description, tags: next.tags.join(", ") };
    const changed = Object.keys(after).filter((k) => after[k] !== before[k]);
    if (!changed.length) return redirect(back, "Nothing changed.");
    const saved = await env.DB.prepare("UPDATE videos SET metadata = ?, updated_at = ? WHERE id = ? AND metadata = ?")
      .bind(JSON.stringify({ ...meta, ...next }), stamp, id, v.metadata)
      .run();
    if (!saved.meta.changes) return redirect(back, "Not saved: this video changed just now. Try again.");
    for (const k of changed) await decide(env, "video", ref, "edit", before[k], after[k], k);
    if (changed.includes("title")) await hear(env, EXPLAINERS, `t:${v.topic_id}`, who, "title", `"${before.title}" became "${after.title}"`).run();
    await tell(`Changed the ${changed.join(" and ")}.`);
    return redirect(back, "Saved.");
  }
  if (action === "clear") {
    if (v.status !== "published") return redirect(back, "Only the files of a published video can be deleted here.");
    if (!(await releaseExplainer(env, id))) return redirect(back, UPLOADING);
    const failed = await deleteVideoFiles(env, v);
    await tell("Deleted the stored files.");
    return redirect(back, failed ? `${failed} stored file(s) could not be deleted.` : "Stored files deleted. The video stays on YouTube.");
  }
  // publish
  if (v.status !== "approved") return redirect(back, "Approve the video first.");
  const link = field(f, "link").trim();
  if (!youtubeId(link)) {
    return redirect(back, "That is not a YouTube link I understand. Use a watch, youtu.be or shorts link. Nothing was deleted.");
  }
  if (!(await releaseExplainer(env, id))) return redirect(back, UPLOADING);
  await env.DB.prepare("UPDATE videos SET status = 'published', youtube_url = ?, updated_at = ? WHERE id = ?").bind(link, stamp, id).run();
  await decide(env, "video", ref, "note", "", link, "published");
  await tell("Published it on YouTube.");
  const failed = await deleteVideoFiles(env, v);
  return redirect(back, failed ? `Published, but ${failed} stored file(s) could not be deleted.` : "Published. Stored files deleted.");
}

// ---------- Topics ----------

const cap = (x: unknown): string => String(x).replace(/^./, (c) => c.toUpperCase());

/** Ideas for everything that can be made: explainer topics of every subject, then each show's episodes. */
async function topicsPage(env: Env, msg: string): Promise<Response> {
  const settings = await getSettings(env), { options, name } = await subjects(env), days = planWords(settings, name);
  const [topics, shows, ideas] = await env.DB.batch([
    env.DB.prepare("SELECT * FROM topics WHERE status IN ('proposed','approved','failed') ORDER BY priority DESC, score DESC, id"),
    env.DB.prepare("SELECT slug, name, ideas_wanted, season_status FROM shows WHERE kind = 'series' AND status = 'ready' ORDER BY updated_at DESC"),
    env.DB.prepare("SELECT id, show, title, pitch FROM show_ideas WHERE status = 'new' ORDER BY id"),
  ]);
  const rows = topics.results as any[], of = (status: string) => rows.filter((t) => t.status === status);
  const card = (t: any) => `<div class="card"><h3><a href="/topics/${t.id}">${esc(t.title)}</a></h3><small>${esc(name(t.profile))} · ${esc(({ manual: "Added by hand", trend: "Trending", comment: "Asked in a comment" } as Record<string, string>)[t.source] ?? cap(t.source))}</small>${t.status === "failed" ? `<br><span class="chip failed">Didn't work</span>` : ""}${t.detail ? `<p>${esc(t.detail)}</p>` : ""}
<div class="row">${t.status === "failed" ? button(`/topics/${t.id}/approve`, "Try again") : (t.status === "approved" ? button(`/topics/${t.id}/now`, "Make now", "main") + button(`/topics/${t.id}/next`, "Make next") : button(`/topics/${t.id}/approve`, "Approve", "main") + button(`/topics/${t.id}/now`, "Make now")) + button(`/topics/${t.id}/reject`, "Remove", "quiet")}</div></div>`;
  const grid = (list: any[], none: string) => (list.length ? `<div class="grid">${list.map(card).join("")}</div>` : `<p class="muted">${none}</p>`);
  const show = (s: any) => {
    const mine = (ideas.results as any[]).filter((i) => i.show === s.slug), base = `/projects/${esc(s.slug)}/ideas`;
    return `<details class="card fold" data-k="${esc(s.slug)}" open><summary><b>${esc(s.name)}</b> <small>${mine.length ? count(mine.length, "idea") : "no ideas yet"}</small></summary>${s.season_status ? `<p>This show follows <a href="/projects/${esc(s.slug)}">its story</a>. An idea here becomes a one-off beside it.</p>` : ""}${mine.map((i) => `<div class="idea"><h3>${esc(i.title)}</h3><p>${esc(i.pitch)}</p><div class="row">${button(`${base}/${i.id}/start`, "Make this one", "main")}${button(`${base}/${i.id}/dismiss`, "Not this one", "quiet")}</div></div>`).join("")}
      ${s.ideas_wanted ? `<p class="muted">New ideas are on their way. They come with the cloud's next run.</p>` : button(base, mine.length ? "Suggest different ideas" : "Suggest ideas")}</details>`;
  };
  return page("Ideas", "/topics", `<p class="lead">What to make next. Pick one and the cloud takes it from there. <a href="#explainers">Go to explainers</a></p>
    <h2>Episodes for your shows</h2>${(shows.results as any[]).map(show).join("") || `<p class="muted">No show is ready yet. <a href="/projects/new">Create one</a>.</p>`}
    <h2 id="explainers">Explainers</h2><p class="muted">${days ? `One is made ${esc(days)}, and whenever you ask.` : "They are made only when you ask."} <a href="/settings#explainers">Change the days</a></p>
    <form method="post" action="/topics/add" class="card"><label style="margin-top:0">Add your own<input type="text" name="title" required placeholder="A topic or a question"></label>
      <label>Subject${sel("subject", options, settings.active_profile)}</label><p><a href="/subjects">Add or change your own subjects</a></p>
      <details><summary>Details or source links</summary><textarea name="detail" aria-label="Details or source links"></textarea></details><button class="main">Add topic</button></form>
    <h3 class="part">Lined up</h3>${grid([...of("failed"), ...of("approved")], "None yet. Approve a suggestion or add your own.")}
    <h3 class="part">Suggestions</h3><p class="muted">Looked for every day, for ${esc(listed(lookFor(settings).map(name)))}. <a href="/settings#explainers">Change the subject</a></p>${grid(of("proposed"), "None right now.")}`, { msg });
}

async function topicAdd(env: Env, f: FormData, who: string): Promise<Response> {
  const title = field(f, "title").trim();
  if (!title) return redirect("/topics", "A topic needs a title.");
  const subject = field(f, "subject") || (await getSettings(env)).active_profile;
  if (!(await subjects(env)).options.some(([s]) => s === subject)) return redirect("/topics", "Pick a subject from the list.");
  const res = await env.DB.prepare(
    "INSERT OR IGNORE INTO topics (profile, title, source, detail, status, created_at) VALUES (?, ?, 'manual', ?, 'approved', ?)",
  )
    .bind(subject, title, field(f, "detail"), now())
    .run();
  if (!res.meta.changes) return redirect("/topics", "That topic already exists.");
  await env.DB.prepare("UPDATE topics SET asked_by = ? WHERE id = ?").bind(runnerOf(who), res.meta.last_row_id).run();
  await decide(env, "topic", String(res.meta.last_row_id), "approve", "", title, "added by hand");
  await did(env, `t:${res.meta.last_row_id}`, who, "Added the topic.").run();
  return redirect("/topics", "Topic added.");
}

async function topicAction(request: Request, env: Env, id: number, action: string, f: FormData, who: string): Promise<Response> {
  const t = await env.DB.prepare("SELECT * FROM topics WHERE id = ?").bind(id).first<any>();
  if (!t) return notFound();
  const ref = String(id), list = cameFrom(request, "/topics", `/topics/${id}`);
  if (action === "reject") {
    await env.DB.prepare("UPDATE topics SET status = 'rejected', make_now_by = NULL, note = ? WHERE id = ?").bind(field(f, "note"), id).run();
    await decide(env, "topic", ref, "reject", t.title, "", field(f, "note"));
    if (field(f, "note").trim()) await hear(env, EXPLAINERS, `t:${id}`, who, "rejected", `The topic, before it was made: ${field(f, "note")}`).run();
    await did(env, `t:${id}`, who, `Rejected the topic. ${field(f, "note")}`.trim()).run();
    return redirect(list, "Topic rejected.");
  }
  if (action === "approve") {
    await env.DB.prepare("UPDATE topics SET status = 'approved' WHERE id = ?").bind(id).run();
    await decide(env, "topic", ref, "approve", t.title);
    await did(env, `t:${id}`, who, "Approved the topic.").run();
    return redirect(list, "Topic approved.");
  }
  if (action === "pause") {  // only one that waits: once it is being made, its video has the button
    const r = await env.DB.prepare("UPDATE topics SET status = 'paused', make_now_by = NULL WHERE id = ? AND status = 'approved' AND resume = ''").bind(id).run();
    if (r.meta.changes) await did(env, `t:${id}`, who, "Paused it.").run();
    return redirect(cameFrom(request, `/topics/${id}`), r.meta.changes ? "Paused. Press Resume when you want it to go on." : "The cloud has started on it already, so pause it on its own page.");
  }
  if (action === "now") return redirect(`/topics/${id}`, await startTopic(env, t, who));
  await env.DB.prepare(FIRST).bind(id).run();
  await decide(env, "topic", ref, "approve", t.title, "", "make next");
  await did(env, `t:${id}`, who, "Moved to the front of the line.").run();
  return redirect(list, "This topic will be made next.");
}

const FIRST = "UPDATE topics SET status = 'approved', priority = (SELECT COALESCE(MAX(priority), 0) + 1 FROM topics) WHERE id = ?";

/** Puts a topic first and asks for it to be made at once, on the keys of whoever asked. `note` is for the writer. */
export async function startTopic(env: Env, t: { id: number; title: string }, who: string, note = ""): Promise<string> {
  await env.DB.batch([env.DB.prepare(FIRST).bind(t.id), env.DB.prepare("UPDATE topics SET asked_by = ?1, note = trim(note || char(10) || ?2, char(10)) WHERE id = ?3").bind(runnerOf(who), note, t.id)]);
  await decide(env, "topic", String(t.id), "approve", t.title, "", "make now");
  await did(env, `t:${t.id}`, who, "Asked to make this one now.").run();
  return (await makeNow(env, (await getSettings(env)).github_ref, t.id, who)).message;
}

/** What the AI would make next: the first in line, else the best suggestion. `subject` keeps to one. */
export async function nextTopic(env: Env, subject = ""): Promise<{ id: number; title: string } | null> {
  const among = JSON.stringify(subject ? [subject] : lookFor(await getSettings(env)));
  return (await env.DB.prepare("SELECT id, title FROM topics WHERE status = 'approved' AND (make_now_by IS NULL OR (make_now_by <> '' AND NOT EXISTS (SELECT 1 FROM invites i WHERE 'invite:' || i.name = make_now_by AND i.revoked = 0))) AND ?1 IN ('', profile) ORDER BY priority DESC, id LIMIT 1").bind(subject).first<{ id: number; title: string }>())
    ?? env.DB.prepare("SELECT id, title FROM topics WHERE status = 'proposed' AND source <> 'comment' AND profile IN (SELECT value FROM json_each(?)) ORDER BY score DESC, id LIMIT 1").bind(among).first();
}

// ---------- Comments ----------

async function commentsPage(env: Env, msg: string): Promise<Response> {
  const rows = (
    await env.DB.prepare("SELECT * FROM comments WHERE reply_status IN ('drafted','posting','failed') ORDER BY published_at").all<any>()
  ).results;
  let body = "";
  for (const c of rows) {
    const q = encodeURIComponent(c.id);
    if (c.reply_status !== "drafted") {
      const stuck = c.reply_status === "posting";
      body += `<div class="card"><b>${esc(c.author)}</b> <span class="chip failed">${stuck ? "Stuck while posting, check YouTube first" : "Could not be posted"}</span><p>${esc(c.text)}</p>
<p class="muted">${esc(c.reply || c.draft)}</p><div class="row">${stuck ? "" : button(`/comments/${q}/approve`, "Approve again")}${button(`/comments/${q}/reject`, "Dismiss", "quiet")}</div></div>`;
      continue;
    }
    body += `<div class="card"><b>${esc(c.author)}</b><p>${esc(c.text)}</p>
<form method="post" action="/comments/${q}/edit"><label>Reply<textarea name="reply" rows="3">${esc(c.reply || c.draft)}</textarea></label><button>Save edit</button></form>
<div class="row">${button(`/comments/${q}/approve`, "Approve", "go")}${button(`/comments/${q}/reject`, "Reject", "no")}</div></div>`;
  }
  return page("YouTube replies", "/comments", `<p class="lead">Answers drafted for comments on your explainers. Approved ones are posted at the next daily run. If you change the words, save before you approve.</p>${body ? `<div class="grid">${body}</div>` : `<p class="muted">No replies waiting.</p>`}`, { msg });
}

async function commentAction(env: Env, id: string, action: string, f: FormData, who: string): Promise<Response> {
  const c = await env.DB.prepare("SELECT * FROM comments WHERE id = ?").bind(id).first<any>();
  if (!c) return notFound();
  const stamp = now();
  const open = action === "reject" ? ["drafted", "posting", "failed"] : action === "approve" ? ["drafted", "failed"] : ["drafted"];
  if (!open.includes(c.reply_status)) return redirect("/comments", "That reply is no longer waiting.");
  const current = c.reply || c.draft;
  if (action === "edit") {
    const text = field(f, "reply").trim();
    if (!text) return redirect("/comments", "A reply cannot be empty.");
    await env.DB.prepare("UPDATE comments SET reply = ?, updated_at = ? WHERE id = ?").bind(text, stamp, id).run();
    if (text !== current) {
      await decide(env, "reply", id, "edit", current, text);
      await did(env, `r:${id}`, who, "Changed the reply.").run();
    }
    return redirect("/comments", "Saved.");
  }
  const status = action === "approve" ? "approved" : "rejected";
  await env.DB.prepare("UPDATE comments SET reply_status = ?, reply = ?, updated_at = ? WHERE id = ?")
    .bind(status, current, stamp, id)
    .run();
  await decide(env, "reply", id, action === "approve" ? "approve" : "reject", current);
  await did(env, `r:${id}`, who, action === "approve" ? "Approved the reply." : "Rejected the reply.").run();
  return redirect("/comments", action === "approve" ? "Approved. It will be posted at the next run." : "Rejected.");
}

// ---------- Settings ----------

export const sel = (name: string, options: [string, string][], current: string): string =>
  `<select name="${esc(name)}">${options.map(([o, l]) => `<option value="${esc(o)}"${o === current ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;

/** What the dashboard is connected to. Only whether each value is there is shown, never the value. */
async function connections(env: Env): Promise<string> {
  const [shows, st] = await env.DB.batch([
    env.DB.prepare("SELECT slug, name, yt_channel, yt_problem FROM shows WHERE kind = 'series' AND status = 'ready' ORDER BY name"),
    env.DB.prepare("SELECT seen_at FROM engine_status WHERE id = 1"),
  ]);
  const seen = (st.results[0] as { seen_at: string } | undefined)?.seen_at;
  const line = (ok: boolean, name: string, text: string) => `<div class="item"><div class="body"><b>${esc(name)}</b><br><small>${esc(text)}</small></div><span class="chip ${ok ? "approved" : ""}">${ok ? "Connected" : "Not yet"}</span></div>`;
  const start = Boolean(env.GITHUB_TOKEN && env.GITHUB_REPO), store = Boolean(env.S3_ENDPOINT && env.S3_BUCKET && env.S3_REGION && env.S3_ACCESS_KEY_ID && env.S3_SECRET_ACCESS_KEY);
  return `<h2>Connections</h2><div class="list">
    ${line(start, "Instant start", start ? "Create starts the cloud straight away." : "Your requests wait for the cloud's own check, every few hours. It needs a GitHub key from the repository's owner.")}
    ${line(store, "Video storage", store ? "Finished videos play here." : "Finished videos can't play here until the storage details are added.")}
    ${(shows.results as any[]).map((s) => line(Boolean(s.yt_channel) && !s.yt_problem, `YouTube: ${s.name}`, s.yt_problem || s.yt_channel || "Approved videos wait on the schedule until a channel is connected.")).join("")}</div>
    <p><small>${seen ? `The cloud last reported ${esc(when(seen))}, Dhaka time.` : "The cloud has not reported yet."}</small></p>`;
}

async function settingsPage(env: Env, msg: string): Promise<Response> {
  const s = await getSettings(env);
  const p = s.active_profile, { options, name } = await subjects(env), plan = planOf(s), mode = !s.explainer_days ? "auto" : Object.keys(plan).length ? "custom" : "off";
  const day = (d: string, i: number) => `<label>${d}${sel(`day${i + 1}`, [["", "No explainer"], ["any", "Whatever is next in line"], ...options.map(([k, l]): [string, string] => [k, `Only ${l}`])], plan[i + 1] ?? "")}</label>`;
  const ask: [string, string][] = [["on", "Yes, ask me"], ["off", "No, go ahead"]];
  const body = `${await connections(env)}
<p>Publishing times are on the <a href="/calendar#times">Schedule page</a>. A show's name and look are on its <a href="/projects">own page</a>.</p>
<h2 id="explainers">Explainers</h2><form method="post" action="/settings">
<label>Subject <small>which new topics are looked for; ones you already approved are still made</small>${sel("active_profile", options, p)}</label>
<p><a href="/subjects">Add or change your own subjects</a></p>
<label>Which days is one made? <small>it starts some time that day; GitHub is often hours late</small>${sel("days_mode", [["auto", "Monday, Wednesday and Friday"], ["custom", "Custom: I pick the days"], ["off", "Only when I ask"]], mode)}</label>
<div class="ifdays days">${DAY_NAMES.map(day).join("")}</div>
<input type="hidden" name="keywords_for" value="${esc(p)}">
<label>Words to look for in trends, for ${esc(name(p))} <small>separated by commas; empty means everything</small><textarea name="keywords" rows="2">${esc(s[`keywords:${p}`])}</textarea></label>
<label>Who picks the topics?${sel("topic_mode", [["manual", "I do"], ["auto", "Pick for me"]], s.topic_mode)}</label>
<label>Ask me to approve each video?${sel("video_approval", ask, s.video_approval)}</label>
<label>Ask me before a reply is posted?${sel("reply_approval", ask, s.reply_approval)}</label>
<label>Most replies posted in a day<input type="number" name="reply_daily_cap" min="0" max="1000" value="${esc(s.reply_daily_cap)}"></label>
<details><summary>Advanced</summary>
<label>Code version the explainer jobs run <small>a GitHub branch; leave it unless asked</small><input type="text" name="github_ref" value="${esc(s.github_ref)}"></label></details>
<button class="big">Save settings</button></form>`;
  return page("Settings", "/settings", body, { msg });
}

async function settingsSave(env: Env, f: FormData): Promise<Response> {
  const updates: [string, string][] = [];
  const has = (n: string) => f.has(n);
  const bad = (what: string) => redirect("/settings", `Not saved: ${what}.`);
  const known = (await subjects(env)).options.map(([k]) => k);
  if (has("active_profile")) {
    const v = field(f, "active_profile");
    if (!known.includes(v)) return bad("unknown profile");
    updates.push(["active_profile", v]);
  }
  if (has("keywords")) {
    const forProfile = field(f, "keywords_for");
    if (!known.includes(forProfile)) return bad("unknown profile for keywords");
    updates.push([`keywords:${forProfile}`, field(f, "keywords").trim()]);
  }
  if (has("days_mode")) {
    const mode = field(f, "days_mode"), days = DAY_NAMES.map((_, i) => [String(i + 1), field(f, `day${i + 1}`)]).filter(([, v]) => v);
    if (!["auto", "custom", "off"].includes(mode) || days.some(([, v]) => v !== "any" && !known.includes(v))) return bad("pick each day from the list");
    updates.push(["explainer_days", mode === "auto" ? "" : JSON.stringify(mode === "off" ? {} : Object.fromEntries(days))]);
  }
  for (const [name, options] of [["topic_mode", ["manual", "auto"]], ["video_approval", ["on", "off"]], ["reply_approval", ["on", "off"]]] as const) {
    if (!has(name)) continue;
    const v = field(f, name);
    if (!options.includes(v as never)) return bad(`${name} must be one of ${options.join(", ")}`);
    updates.push([name, v]);
  }
  if (has("reply_daily_cap")) {
    const v = field(f, "reply_daily_cap").trim();
    if (!/^\d{1,4}$/.test(v)) return bad("daily reply cap must be a whole number");
    updates.push(["reply_daily_cap", String(Number(v))]);
  }
  if (has("github_ref")) {
    const v = field(f, "github_ref").trim();
    if (!/^[\w./-]{1,100}$/.test(v)) return bad("branch name has odd characters");
    updates.push(["github_ref", v]);
  }
  for (const [k, v] of updates) await setSetting(env, k, v);
  return redirect("/settings", "Saved.");
}
