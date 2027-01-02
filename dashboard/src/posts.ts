// Publishing to YouTube. Approving says a video is good; being in a show's queue (a row in posts) says it goes out. A queued
// video takes the show's next publishing time in order, or a time of its own. The engine uploads each one ahead of time as
// private with a go-live time, so YouTube publishes it even if the engine is not running then.
// The Google sign-in stays in channels.ts; nothing secret is stored here.
import { did, noteStatement } from "./activity";
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { startPublisher } from "./github";
import { DAY, dayName, DHAKA, fromDhaka, MOST_TIMES, parseSlots, REPEATS, slotFrom, slotTimes, slotWords, today, TYPES, WEEKDAYS, when } from "./plan";
import { by as nameOf, count, esc, form, notFound, page, redirect } from "./ui";

export { slotTimes, when } from "./plan";
const LEAD = 30 * 60_000; // the engine needs time to upload before a publishing time
const AHEAD = DAY; // uploaded at most this long before going live, so there is time to change your mind
const SOON = 4 * 3600_000; // this close, the upload is started now instead of at the cloud's next check
const STALE = 2 * 3600_000;
const MAKING = ["queued", "running", "waiting", "paused", "script_ready", "stopped", "failed"]; // an episode that is made again: its Shorts may be about to change
const TOO_LATE = 12 * 3600_000; // a time picked by hand that went by this long ago is asked about, not sent as a surprise
const SLUG = /^[a-z0-9][a-z0-9-]{0,60}$/;
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const jsonOr = <T>(s: unknown, other: T): T => { try { return (JSON.parse(String(s)) as T) ?? other; } catch { return other; } };

export interface PostRow { id: number; show: string; episode: string; n: number; type: string; slot_at: string; status: string; youtube_id: string; error: string; place: number; fixed: number; cut: string; views: number | null; likes: number | null; comments: number | null; minutes: number | null; avg_pct: number | null; subs: number | null; show_name?: string; title?: string; updated_at: string }

// ---------- what can be published ----------

/** One video file: an episode (n 0) or its Short, an explainer's long video (n 0) or one of its Reels. */
export interface Piece { show: string; episode: string; n: number; title: string; cut: string; approved: boolean }
const explainerId = (episode: string): number => Number(/^explainer-(\d+)$/.exec(episode)?.[1] ?? 0);
export const explainerRef = (id: number): string => `explainer-${id}`;
const hrefOf = (episode: string, n: number): string => (explainerId(episode) ? `/videos/${explainerId(episode)}` : `/episodes/${encodeURIComponent(episode)}${n ? `#short-${n}` : ""}`);

/** An explainer's videos: the long one is 0, its Reels or Shorts follow in their own order. */
export function explainerPieces(v: { id: number; status: string; metadata: string; files: string }): Piece[] {
  const meta = jsonOr<any>(v.metadata, {}), files = jsonOr<any[]>(v.files, []), made: any[] = Array.isArray(meta.reels?.made) ? meta.reels.made : [];
  const main = files.find((f) => f?.role === "long"), cuts = files.filter((f) => f?.role === "reel" || f?.role === "short");
  return [main, ...cuts].map((f, n) => ({ show: "explainers", episode: explainerRef(v.id), n, cut: String(f?.key ?? ""), approved: ["approved", "published"].includes(v.status),
    title: n ? String(made.find((m) => m?.file === f.file)?.title || `${meta.title ?? "Explainer"} (${n})`) : String(meta.title ?? "Explainer") })).filter((p) => p.cut);
}

async function pieceOf(env: Env, episode: string, n: number): Promise<Piece | null> {
  const id = explainerId(episode);
  if (id) {
    const v = await env.DB.prepare("SELECT id, status, metadata, files FROM videos WHERE id = ?").bind(id).first<any>();
    return v ? explainerPieces(v).find((p) => p.n === n) ?? null : null;
  }
  const r = await env.DB.prepare(`SELECT e.series, CASE WHEN ?2 = 0 THEN e.status ELSE s.status END AS status, CASE WHEN ?2 = 0 THEN COALESCE(NULLIF(e.post_title,''), e.title) ELSE s.title END AS title,
    CASE WHEN ?2 = 0 THEN e.video_key ELSE s.stamp END AS cut FROM episodes e LEFT JOIN shorts s ON s.episode = e.id AND s.n = ?2 WHERE e.id = ?1`).bind(episode, n).first<any>();
  return r?.status ? { show: r.series, episode, n, title: r.title || episode, cut: r.cut ?? "", approved: r.status === "approved" } : null;
}

/** Everything approved that is neither on YouTube nor in a queue, newest first. */
async function unpicked(env: Env, episode = ""): Promise<Piece[]> {
  const free = (e: string, n: string) => `NOT EXISTS (SELECT 1 FROM posts p WHERE p.episode = ${e} AND p.n = ${n})`;
  const [shows, explainers, posts] = await env.DB.batch([
    env.DB.prepare(`SELECT * FROM (SELECT e.series AS show, e.id AS episode, 0 AS n, COALESCE(NULLIF(e.post_title,''), e.title) AS title, e.video_key AS cut, e.created_at AS at FROM episodes e WHERE e.status = 'approved' AND ${free("e.id", "0")}
      UNION ALL SELECT e.series, s.episode, s.n, s.title, s.stamp, e.created_at FROM shorts s JOIN episodes e ON e.id = s.episode WHERE s.status = 'approved' AND ${free("s.episode", "s.n")}) WHERE ?1 = '' OR episode = ?1 ORDER BY at DESC, episode, n LIMIT 300`).bind(episode),
    env.DB.prepare("SELECT id, status, metadata, files FROM videos WHERE (status = 'approved' OR (status = 'published' AND EXISTS (SELECT 1 FROM posts p WHERE p.episode = 'explainer-' || videos.id))) AND (?1 = 0 OR id = ?1) ORDER BY id DESC LIMIT 60").bind(explainerId(episode)),
    env.DB.prepare("SELECT episode, n FROM posts WHERE episode LIKE 'explainer-%'"),
  ]);
  const taken = new Set((posts.results as any[]).map((p) => `${p.episode}#${p.n}`));
  return [...(shows.results as any[]).map((r) => ({ show: r.show, episode: r.episode, n: r.n, title: r.title || r.episode, cut: r.cut ?? "", approved: true })),
    ...(episode && !explainerId(episode) ? [] : (explainers.results as any[]).flatMap(explainerPieces).filter((p) => !taken.has(`${p.episode}#${p.n}`)))];
}

// ---------- the queue ----------

const noTime = (p: { slot_at: string }): boolean => !/^\d/.test(p.slot_at);

/** Gives every video in a show's queue its time: the show's next publishing times, in order. Times picked by hand stay. */
export async function replan(env: Env, show: string): Promise<void> {
  for (let attempt = 0; ; attempt++) {
    const [s, all] = await env.DB.batch([env.DB.prepare("SELECT slots FROM shows WHERE slug = ?").bind(show), env.DB.prepare("SELECT id, type, slot_at, status, place, fixed FROM posts WHERE show = ? ORDER BY place, id").bind(show)]);
    const rows = all.results as unknown as PostRow[], t = Date.now(), flexible = (p: PostRow) => p.status === "scheduled" && p.place > 0 && !p.fixed;
    const mine = rows.filter(flexible), held = new Set(mine.map((p) => p.slot_at)), taken = new Set(rows.filter((p) => !flexible(p)).map((p) => p.slot_at));
    // a time that is very near is kept by the queue if it has it already, but never given out anew
    const times = mine.length ? slotTimes(parseSlots((s.results[0] as any)?.slots), t).filter((x) => !taken.has(x.at) && (held.has(x.at) || Date.parse(x.at) >= t + LEAD)) : [];
    const moves: { id: number; at: string }[] = [], given = new Set<string>();
    for (const p of mine) {
      const at = times.find((x) => !given.has(x.at) && (x.type === p.type || x.type === "any"))?.at ?? `none:${p.id}`;
      given.add(at);
      if (at !== p.slot_at) moves.push({ id: p.id, at });
    }
    if (!moves.length) return;
    try { // two steps in one go, because no two videos of a show may hold the same time even for a moment
      await env.DB.batch([...moves.map((m) => env.DB.prepare("UPDATE posts SET slot_at = 'moving:' || id WHERE id = ? AND status = 'scheduled' AND fixed = 0").bind(m.id)),
        ...moves.map((m) => env.DB.prepare("UPDATE posts SET slot_at = ?, updated_at = ? WHERE id = ? AND slot_at = 'moving:' || id").bind(m.at, now(), m.id))]);
      return;
    } catch (e) { if (attempt >= 4) throw e; } // someone changed the queue a moment ago: look again
  }
}

/** Puts a video in its show's queue, or at a time of its own (`at`). Returns its row, or null when it is on its way to YouTube. */
export async function enqueue(env: Env, p: Piece, at = ""): Promise<PostRow | null> {
  const t = now();
  for (let bump = 0; ; bump++) {
    const own = at && new Date(Date.parse(at) + bump * 1000).toISOString(); // one a second at most: a show's times differ
    try {
      await env.DB.prepare(`INSERT INTO posts (show, episode, n, type, slot_at, place, fixed, cut, created_at, updated_at)
        VALUES (?1, ?2, ?3, ?4, CASE WHEN ?5 = '' THEN 'new:' || ?2 || '#' || ?3 ELSE ?5 END, (SELECT COALESCE(MAX(place), 0) + 1 FROM posts WHERE show = ?1), ?6, ?7, ?8, ?8)
        ON CONFLICT (episode, n) DO UPDATE SET slot_at = excluded.slot_at, place = excluded.place, fixed = excluded.fixed, cut = excluded.cut, status = 'scheduled', error = '', updated_at = excluded.updated_at WHERE posts.status IN ('scheduled', 'failed')`)
        .bind(p.show, p.episode, p.n, p.n ? "short" : "video", own, own ? 1 : 0, p.cut, t).run();
      break;
    } catch (e) { if (!own || bump > 60) throw e; }
  }
  await replan(env, p.show);
  const row = await env.DB.prepare("SELECT * FROM posts WHERE episode = ? AND n = ?").bind(p.episode, p.n).first<PostRow>();
  return row?.status === "scheduled" ? row : null;
}

/** Takes a video out of the queue. False when it is already on YouTube, where only YouTube Studio can remove it. */
export async function unschedule(env: Env, episode: string, n: number): Promise<boolean> {
  const gone = await env.DB.prepare("DELETE FROM posts WHERE episode = ? AND n = ? AND status IN ('scheduled','failed') RETURNING show").bind(episode, n).first<{ show: string }>();
  if (gone) await replan(env, gone.show);
  return !(await env.DB.prepare("SELECT 1 FROM posts WHERE episode = ? AND n = ?").bind(episode, n).first());
}

/** Takes an explainer's videos out of the queue before its files go. False while one is being uploaded. */
export async function releaseExplainer(env: Env, id: number): Promise<boolean> {
  const ref = explainerRef(id);
  await env.DB.prepare("DELETE FROM posts WHERE episode = ? AND status IN ('scheduled','failed')").bind(ref).run();
  await replan(env, "explainers");
  return !(await env.DB.prepare("SELECT 1 FROM posts WHERE episode = ? AND status = 'uploading'").bind(ref).first());
}

interface Rules { slug: string; name: string; kind: string; slots: string; publish: string; channel: string; yt_channel: string; yt_problem: string }
const rulesOf = (env: Env, show: string) => env.DB.prepare("SELECT slug, name, kind, slots, publish, channel, yt_channel, yt_problem FROM shows WHERE slug = ?").bind(show).first<Rules>();
const connected = (s: Rules | null): boolean => Boolean(s && (s.channel || s.yt_channel));
/** Does approving a video of this show also publish it? Only once a channel is chosen and the show is set to do so. */
export const publishesItself = async (env: Env, show: string): Promise<boolean> => { const s = await rulesOf(env, show); return connected(s) && s!.publish === "auto"; };

/** After an approval: joins the queue if the show does that by itself. Says what happened. */
export async function afterApproval(env: Env, show: string, episode: string, ns: number[], hold = false): Promise<string> {
  const rest = " It isn't going on YouTube unless you add it to the publishing queue.";
  if (hold) return rest;
  const s = await rulesOf(env, show);
  if (!connected(s) || s!.publish !== "auto") return rest;
  const fits = parseSlots(s!.slots);
  let first: PostRow | null = null, added = 0;
  for (const n of ns) {
    const p = await pieceOf(env, episode, n);
    if (!p?.approved || !fits.some((x) => x.type === "any" || x.type === (n ? "short" : "video"))) continue;
    const row = await enqueue(env, p);
    if (row) { added++; first ??= row; }
  }
  if (!first) return ` ${s!.name} has no publishing time for it, so it waits on the Schedule page.`;
  await wake(env, [first]);
  return added > 1 ? ` ${added} videos joined the queue. The first goes out ${when(first.slot_at)}.` : ` It joined the queue and goes out ${when(first.slot_at)}.`;
}

/** Starts the upload now when one is due soon. Returns words for the page, or "" when nothing is that near. */
async function wake(env: Env, rows: (PostRow | null)[]): Promise<string> {
  if (!rows.some((r) => r && !noTime(r) && Date.parse(r.slot_at) < Date.now() + SOON)) return "";
  const r = await startPublisher(env);
  return r?.ok ? " The upload starts within a few minutes." : " It is uploaded at the cloud's next check, which can take a few hours.";
}

export const ON_YOUTUBE = " It is already on YouTube: remove it in YouTube Studio.";

// ---------- engine side ----------

const DUE = `SELECT p.*, CASE WHEN p.n = 0 THEN COALESCE(NULLIF(e.post_title,''), e.title) ELSE s.title END AS title,
  CASE WHEN p.n = 0 THEN e.post_description ELSE s.description END AS description, CASE WHEN p.n = 0 THEN e.post_tags ELSE s.tags END AS tags,
  COALESCE(s.stamp, '') AS stamp, CASE WHEN p.n = 0 THEN e.video_key ELSE '' END AS file_key, w.genre, w.language, CASE WHEN p.n = 0 THEN e.status ELSE s.status END AS decision, e.status AS episode_status, e.resume,
  v.id AS vid, v.status AS vstatus, v.metadata, v.files
  FROM posts p JOIN shows w ON w.slug = p.show LEFT JOIN episodes e ON e.id = p.episode LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n AND p.n > 0 LEFT JOIN videos v ON p.episode = 'explainer-' || v.id`;

/** What the uploader needs to know of a queued video; null when it may not go out. */
function toSend(r: any): any {
  const { vid, vstatus, metadata, files, ...p } = r;
  if (!vid) return p.decision === "approved" ? { ...p, now_cut: p.n ? p.stamp : p.file_key ?? "", go_now: p.slot_at <= now() } : null;
  const piece = explainerPieces({ id: vid, status: vstatus, metadata, files }).find((x) => x.n === p.n), meta = jsonOr<any>(metadata, {});
  if (!["approved", "published"].includes(vstatus)) return null;
  return { ...p, title: piece?.title ?? "", description: String(meta.description ?? ""), tag_list: Array.isArray(meta.tags) ? meta.tags.map(String) : [], tags: "", synthetic: meta.altered_or_synthetic === true,
    decision: "approved", file_key: piece?.cut ?? "", now_cut: piece?.cut ?? "", go_now: p.slot_at <= now() };
}

async function dueOf(env: Env, show: string): Promise<any[]> {
  const t = now(), iso = (ms: number) => new Date(ms).toISOString();
  await env.DB.prepare("DELETE FROM posts WHERE show = ? AND status = 'scheduled' AND place = 0").bind(show).run(); // never picked by anyone
  const fail = async (sql: string, ...v: unknown[]) => { for (const p of (await env.DB.prepare(`UPDATE posts SET status = 'failed', error = ?, updated_at = ? WHERE ${sql} RETURNING *`).bind(...v).all<PostRow>()).results) await posted(env, p); };
  await fail("show = ? AND status = 'uploading' AND updated_at < ?", "The upload was cut off. Check YouTube Studio before trying again.", t, show, iso(Date.now() - STALE));
  await fail("show = ? AND status = 'scheduled' AND fixed = 1 AND slot_at < ?", "Its time passed before it could be uploaded. Choose a new time.", t, show, iso(Date.now() - TOO_LATE));
  // a publishing time that went by (the cloud was late, the channel was not connected) passes to the next one, so videos never go out in a burst
  if (await env.DB.prepare("SELECT 1 FROM posts WHERE show = ? AND status = 'scheduled' AND fixed = 0 AND slot_at < ?").bind(show, t).first()) await replan(env, show);
  const rows = (await env.DB.prepare(`${DUE} WHERE p.show = ?1 AND p.status = 'scheduled' AND p.slot_at <= ?3 AND (p.fixed = 1 OR p.slot_at >= ?2) ORDER BY p.slot_at LIMIT 20`).bind(show, t, iso(Date.now() + AHEAD)).all<any>()).results;
  const out = [];
  for (const r of rows) {
    const p = toSend(r);
    if (!p || (p.n && (p.resume || MAKING.includes(p.episode_status)))) continue;
    if (p.now_cut !== p.cut) await fail("id = ? AND status = 'scheduled'", "The video changed after it was added to the queue. Watch it, then add it again.", t, p.id);
    else out.push(p);
  }
  return out;
}

export async function handlePostsApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const yt = /^\/api\/youtube\/([^/]+)$/.exec(url.pathname), one = /^\/api\/posts\/(\d+)$/.exec(url.pathname);
  if (!yt && !one && url.pathname !== "/api/posts") return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  const t = now();
  if (url.pathname === "/api/posts") {
    if (request.method !== "GET") return json({ error: "not found" }, 404);
    // only projects whose channel is connected in the engine are asked for, so nothing moves for the others
    const shows = (url.searchParams.get("shows") ?? "").split(",").filter((x) => SLUG.test(x)).slice(0, 50);
    const due = [], live = [];
    for (const show of shows) {
      due.push(...(await dueOf(env, show)));
      live.push(...(await env.DB.prepare("SELECT id, show, youtube_id, slot_at, stats_at FROM posts WHERE show = ? AND status = 'uploaded' AND slot_at < ? ORDER BY slot_at DESC LIMIT 200").bind(show, t).all()).results);
    }
    return json({ due, live });
  }
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let b: any;
  try { b = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  if (!b || typeof b !== "object") return json({ error: "body must be an object" }, 400);
  if (yt) {
    if (!SLUG.test(yt[1])) return json({ error: "bad project" }, 400);
    const r = await env.DB.prepare("UPDATE shows SET yt_channel = COALESCE(?, yt_channel), yt_problem = ? WHERE slug = ?")
      .bind(typeof b.channel === "string" ? b.channel.slice(0, 100) : null, String(b.problem ?? "").slice(0, 300), yt[1]).run();
    return r.meta.changes ? json({ ok: true }) : json({ error: "no such project" }, 404);
  }
  const id = Number(one![1]);
  if (b.stats && typeof b.stats === "object") {
    const num = (k: string) => (Number.isFinite(b.stats[k]) ? Number(b.stats[k]) : null);
    await env.DB.prepare("UPDATE posts SET views = COALESCE(?, views), likes = COALESCE(?, likes), comments = COALESCE(?, comments), minutes = COALESCE(?, minutes), avg_pct = COALESCE(?, avg_pct), subs = COALESCE(?, subs), stats_at = ? WHERE id = ?")
      .bind(num("views"), num("likes"), num("comments"), num("minutes"), num("avg_pct"), num("subs"), t, id).run();
    return json({ ok: true });
  }
  // each step is allowed only from the one before it, so two copies of the uploader can never both take a video
  const from: Record<string, string> = { uploading: "scheduled", uploaded: "uploading", failed: "uploading", scheduled: "uploading" };
  if (!from[b.status]) return json({ error: "bad status" }, 400);
  if (b.status === "uploaded" && !/^[A-Za-z0-9_-]{6,20}$/.test(String(b.youtube_id ?? ""))) return json({ error: "bad youtube id" }, 400);
  // taken only at the time the uploader was told: one that was moved meanwhile is left for the next look
  const told = b.status === "uploading" && typeof b.slot_at === "string" ? b.slot_at : "";
  const r = await env.DB.prepare("UPDATE posts SET status = ?1, youtube_id = ?2, error = ?3, updated_at = ?4 WHERE id = ?5 AND status = ?6 AND (?1 <> 'uploading' OR place > 0) AND (?7 = '' OR slot_at = ?7) RETURNING *")
    .bind(b.status, b.status === "uploaded" ? b.youtube_id : "", String(b.error ?? "").slice(0, 500), t, id, from[b.status], told).first<PostRow>();
  if (r && ["uploaded", "failed"].includes(r.status)) await posted(env, r);
  if (r?.status === "uploaded" && r.n === 0 && explainerId(r.episode)) { // its comments are read from this link
    await env.DB.prepare("UPDATE videos SET status = 'published', youtube_url = ?, updated_at = ? WHERE id = ? AND status = 'approved'").bind(`https://youtu.be/${r.youtube_id}`, t, explainerId(r.episode)).run();
  }
  return r ? json({ ok: true }) : json({ error: "not in that state" }, 409);
}

/** An explainer's notes are kept under its topic, an episode's under its own name. */
async function refOf(env: Env, episode: string): Promise<string> {
  const id = explainerId(episode);
  return id ? `t:${(await env.DB.prepare("SELECT topic_id FROM videos WHERE id = ?").bind(id).first<{ topic_id: number }>())?.topic_id ?? 0}` : `e:${episode}`;
}

/** How an upload ended, for the Activity page and the video's own. */
const posted = async (env: Env, p: PostRow): Promise<void> => { await noteStatement(env, await refOf(env, p.episode), "step", p.status === "failed" ? `${kindWord(p)} didn't upload. ${p.error}`
  : `${kindWord(p)} is on YouTube. ${p.slot_at > now() ? "It goes public" : "It went public"} ${when(p.slot_at)}.`, { author: "The cloud", status: p.status }).run(); };

// ---------- team side ----------

const kindWord = (p: { n: number; episode?: string }) => (p.n ? `Short ${p.n}` : explainerId(p.episode ?? "") ? "Explainer" : "Full episode");
const link = (p: PostRow) => (p.youtube_id ? `<a href="https://youtu.be/${esc(p.youtube_id)}" rel="noreferrer">Watch on YouTube</a>` : "");
const NAMED = `SELECT p.*, COALESCE(CASE WHEN p.n = 0 THEN COALESCE(NULLIF(e.post_title,''), e.title) ELSE s.title END, CASE WHEN json_valid(v.metadata) THEN json_extract(v.metadata, '$.title') END, p.episode) AS title,
  (SELECT name FROM shows w WHERE w.slug = p.show) AS show_name, v.id AS vid, v.status AS vstatus, v.metadata, v.files FROM posts p LEFT JOIN episodes e ON e.id = p.episode LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n AND p.n > 0 LEFT JOIN videos v ON p.episode = 'explainer-' || v.id`;

/** An explainer's Reels under their own titles. */
const named = (rows: any[]): PostRow[] => rows.map(({ vid, vstatus, metadata, files, ...p }) => (vid && p.n ? { ...p, title: explainerPieces({ id: vid, status: vstatus, metadata, files }).find((x) => x.n === p.n)?.title ?? p.title } : p));

const atForm = (action: string, at = ""): string => { const d = new Date((at ? Date.parse(at) : Date.now() + 3600_000) + DHAKA).toISOString();
  return `<form method="post" action="${action}" class="own"><label>Date<input type="date" name="date" required value="${d.slice(0, 10)}" min="${today()}"></label><label>Time<input type="time" name="time" required value="${d.slice(11, 16)}"></label><button>Use this time</button></form>`; };

/** One post as a row: time, title, state and what can still be changed. `day` adds the date; `order` the buttons that move it in the queue. */
export function postCard(p: PostRow, buttons = true, day = false, order: { up: boolean; down: boolean } | null = null): string {
  const live = p.status === "uploaded" && p.slot_at <= now();
  const word = live ? "Published" : { scheduled: p.fixed ? "At a time you picked" : noTime(p) ? "No time yet" : "In the queue", uploading: "Uploading", uploaded: "Uploaded, public at its time", failed: "Failed" }[p.status] ?? p.status;
  const to = (act: string) => `/calendar/${p.id}/${act}`, b = (act: string, label: string, cls = "") => form(to(act), label, cls);
  const more = `<details data-k="post-${p.id}"><summary>${p.status === "failed" ? "Choose what happens" : "Change"}</summary><div class="row">${p.status === "failed" ? b("queue", "Back in the queue") : p.fixed ? b("queue", "Use the show's times") : order?.up ? b("first", "Make it the next one") : ""}${b("off", p.status === "failed" ? "Leave it out" : "Take it out")}</div>
    <p class="muted">Or give it a time of its own, in Dhaka time.</p>${atForm(to("at"), noTime(p) || p.slot_at < now() ? "" : p.slot_at)}<p class="muted">Or don't wait.</p>${b("now", "Publish now", "main")}</details>`;
  const moves = order && (order.up || order.down) ? `<div class="row">${order.up ? b("up", "↑ Earlier") : ""}${order.down ? b("down", "↓ Later") : ""}</div>` : "";
  const [date, time] = noTime(p) ? ["", "–"] : when(p.slot_at).split(", ");
  return `<div class="item"><span class="when">${day && date ? `<small>${esc(date)}</small><br>` : ""}${esc(time)}</span><div class="body"><a class="t" href="${hrefOf(p.episode, p.n)}">${esc(p.title ?? p.episode)}</a><br>
    <small>${esc(p.show_name ?? p.show)} · ${kindWord(p)}</small>${p.error ? `<br><small class="bad">${esc(p.error)}</small>` : ""}<br><span class="chip ${live ? "approved" : p.status === "failed" ? "failed" : p.status === "uploading" ? "running" : ""}">${word}</span> ${link(p)}${buttons && ["scheduled", "failed"].includes(p.status) ? moves + more : ""}</div></div>`;
}

/** Anything that failed, then the next posts, for Home. */
export async function comingPosts(env: Env): Promise<string> {
  const start = Math.floor((Date.now() + DHAKA) / DAY) * DAY - DHAKA;
  const rows = (await env.DB.prepare(`${NAMED} WHERE (p.slot_at >= ? AND p.slot_at < 'a') OR p.status = 'failed' ORDER BY p.status <> 'failed', p.slot_at LIMIT 5`).bind(new Date(start).toISOString()).all<PostRow>()).results;
  return named(rows).map((p) => postCard(p, p.status === "failed", true)).join("");
}

const keyOf = (p: { episode: string; n: number }): string => `${p.episode}#${p.n}`;
/** Approved videos to tick, and when they go out. `all`: ticked already, on a video's own page. */
function pickForm(pieces: Piece[], can: boolean, all = false): string {
  return `<form method="post" action="/calendar/pick">${pieces.map((p) => `<label class="tick"><input type="checkbox" name="item" value="${esc(keyOf(p))}"${all ? " checked" : ""}><span>${esc(p.title)}<br><small>${kindWord(p)}${all ? "" : ` · <a href="${hrefOf(p.episode, p.n)}">Watch</a>`}</small></span></label>`).join("")}
    <label>When?<select name="how"><option value="next">At the next free publishing times</option>${can ? `<option value="at">At a time I choose</option><option value="now">Now</option>` : ""}</select></label>
    <div class="ifat"><div class="own"><label>Date<input type="date" name="date" value="${today()}" min="${today()}"></label><label>Time, Dhaka<input type="time" name="time" value="20:00"></label></div></div>
    <button class="main">Publish the ticked ones</button>${can ? "" : `<p class="muted">They wait in the queue until a <a href="/channels">YouTube channel is chosen</a>. Publishing now or at an exact time works after that.</p>`}</form>`;
}

/** The YouTube part of an approved video's own page: where each of its videos stands, and a way to publish the rest. */
export async function publishPanel(env: Env, show: string, episode: string): Promise<string> {
  const [s, rest, rows] = await Promise.all([rulesOf(env, show), unpicked(env, episode), env.DB.prepare(`${NAMED} WHERE p.episode = ? ORDER BY p.n`).bind(episode).all<PostRow>()]);
  if (!rest.length && !rows.results.length) return "";
  return `<h2 id="youtube">YouTube</h2>${s?.yt_problem ? `<p class="msg warn">${esc(s.yt_problem)}</p>` : ""}${rows.results.length ? `<div class="list">${named(rows.results).map((p) => postCard(p, true, true)).join("")}</div>` : ""}
    ${rest.length ? `<div class="card"><p style="margin-top:0">${rows.results.length ? "Not on YouTube yet:" : "Approved, and not on YouTube. It goes there only if you choose so."}</p>${pickForm(rest, connected(s), true)}</div>` : ""}`;
}

export async function handleCalendar(request: Request, env: Env, who = ""): Promise<Response | null> {
  const url = new URL(request.url);
  const msg = url.searchParams.get("msg") ?? "";
  const rules = /^\/calendar\/times\/([a-z0-9-]+)$/.exec(url.pathname);
  if (rules) return request.method === "POST" ? saveTimes(request, env, rules[1]) : timesPage(env, rules[1], msg);
  if (request.method === "GET" && url.pathname === "/calendar") return calendar(env, msg);
  if (request.method === "GET" && url.pathname === "/results") return results(env, msg);
  if (request.method !== "POST") return null;
  const log = async (p: { episode: string; n: number }, note: string, text: string) => { await env.DB.batch([did(env, await refOf(env, p.episode), who, text),
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('post', ?, 'edit', '', ?, ?, ?)").bind(keyOf(p), note, `by ${nameOf(who)}`, now())]); };
  const fields = async (): Promise<FormData> => { try { return await request.formData(); } catch { return new FormData(); } };
  const from = backTo(request);
  const ownTime = (f: FormData): string | null => { const at = fromDhaka(String(f.get("date") ?? ""), String(f.get("time") ?? "")); return at && at > now() ? at : null; };
  const NO_CHANNEL = "Choose a YouTube channel for it first, under Settings, YouTube channels.", PAST = "Choose a date and a time that are still ahead.";

  if (url.pathname === "/calendar/pick") {
    const f = await fields(), how = String(f.get("how") ?? "next");
    const items = [...new Set(f.getAll("item").map(String))].slice(0, 100).map((x) => /^(.+)#(\d{1,2})$/.exec(x)).filter((x) => x !== null);
    if (!items.length) return redirect(from, "Tick at least one video.");
    const at = how === "now" ? now() : how === "at" ? ownTime(f) : "";
    if (at === null) return redirect(from, PAST);
    const rows: PostRow[] = [];
    for (const m of items) {
      const p = await pieceOf(env, m[1], Number(m[2]));
      if (!p?.approved) return redirect(from, "Approve it first.");
      if (at && !connected(await rulesOf(env, p.show))) return redirect(from, NO_CHANNEL);
      const row = await enqueue(env, p, at);
      if (!row) continue;
      rows.push(row);
      await log(p, "picked", how === "now" ? `Chose to publish ${kindWord(p).toLowerCase()} now.` : `Added ${kindWord(p).toLowerCase()} to the publishing queue.`);
    }
    if (!rows.length) return redirect(from, "Nothing was added: it is already on its way to YouTube.");
    rows.sort((a, b) => a.slot_at.localeCompare(b.slot_at));
    const first = rows[0], words = how === "now" ? `${count(rows.length, "video")} to publish now.` : noTime(first) ? "Added to the queue. The show has no publishing time for it yet, so add one under Publishing times."
      : rows.length > 1 && how === "next" ? `${rows.length} videos added. The first goes out ${when(first.slot_at)}.` : `Added. It goes out ${when(first.slot_at)}.`;
    return redirect(from, words + (await wake(env, rows)));
  }

  const m = /^\/calendar\/(\d+)\/(up|down|first|off|now|at|queue)$/.exec(url.pathname);
  if (!m) return null;
  const act = m[2], p = await env.DB.prepare("SELECT * FROM posts WHERE id = ?").bind(Number(m[1])).first<PostRow>();
  if (!p || !["scheduled", "failed"].includes(p.status)) return redirect(from, "That one is already on its way to YouTube, so it can only be changed in YouTube Studio.");
  if (act === "off") {
    await log(p, "off", `Took ${kindWord(p).toLowerCase()} out of the publishing queue.`);
    await unschedule(env, p.episode, p.n);
    return redirect(from, "Taken out of the queue. It stays approved.");
  }
  if (["up", "down", "first"].includes(act)) {
    const line = (await env.DB.prepare("SELECT id, place FROM posts WHERE show = ? AND type = ? AND status = 'scheduled' AND fixed = 0 ORDER BY place, id").bind(p.show, p.type).all<{ id: number; place: number }>()).results;
    const i = line.findIndex((x) => x.id === p.id), to = act === "first" ? 0 : act === "up" ? i - 1 : i + 1;
    if (i < 0 || to < 0 || to >= line.length || to === i) return redirect(from, "It can't move further.");
    const order = line.filter((x) => x.id !== p.id);
    order.splice(to, 0, line[i]);
    await env.DB.batch(order.map((x, k) => env.DB.prepare("UPDATE posts SET place = ? WHERE id = ?").bind(line[k].place, x.id)));
    await replan(env, p.show);
  } else {
    const piece = await pieceOf(env, p.episode, p.n), at = act === "now" ? now() : act === "at" ? ownTime(await fields()) : "";
    if (!piece?.approved) return redirect(from, "Approve it first.");
    if (at === null) return redirect(from, PAST);
    if (at && !connected(await rulesOf(env, p.show))) return redirect(from, NO_CHANNEL);
    await enqueue(env, piece, at);
  }
  const row = await env.DB.prepare("SELECT * FROM posts WHERE id = ?").bind(p.id).first<PostRow>();
  await log(p, act, act === "now" ? `Chose to publish ${kindWord(p).toLowerCase()} now.` : `Changed when ${kindWord(p).toLowerCase()} is published.`);
  return redirect(from, (act === "now" ? "Publishing now." : row && !noTime(row) ? `Changed. It goes out ${when(row.slot_at)}.` : "Changed. It has no publishing time yet.") + (await wake(env, [row])));
}

/** The page of this site the button was on: the Schedule page, or the video's own. */
function backTo(request: Request): string {
  try { const u = new URL(request.headers.get("referer") ?? ""); if (u.origin === new URL(request.url).origin && /^\/(episodes|videos)\/[^/]+$/.test(u.pathname)) return u.pathname; } catch { /* none was sent */ }
  return "/calendar";
}

const ruleWords = (s: Rules): string => !connected(s) ? "No YouTube channel yet, so nothing goes out." : s.publish === "auto" ? "Videos you approve join the queue by themselves." : "Only videos you add here go out.";

async function calendar(env: Env, msg: string): Promise<Response> {
  const start = Math.floor((Date.now() + DHAKA) / DAY) * DAY - DHAKA, t = now();
  const [posts, shows] = await env.DB.batch([
    env.DB.prepare(`${NAMED} WHERE p.slot_at >= ? OR p.status IN ('failed','uploading') ORDER BY p.slot_at LIMIT 400`).bind(new Date(start - 7 * DAY).toISOString()),
    env.DB.prepare("SELECT slug, name, kind, slots, publish, channel, yt_channel, yt_problem FROM shows WHERE status = 'ready' ORDER BY kind DESC, name"),
  ]);
  const all = named(posts.results), rules = shows.results as unknown as Rules[], loose = await unpicked(env);
  const failed = all.filter((p) => p.status === "failed"), past = all.filter((p) => p.status === "uploaded" && p.slot_at <= t).reverse();
  const queue = (s: Rules): string => {
    const mine = all.filter((p) => p.show === s.slug && (p.status === "scheduled" || p.status === "uploading" || (p.status === "uploaded" && p.slot_at > t)));
    const line = (type: string) => mine.filter((p) => p.status === "scheduled" && !p.fixed && p.type === type).sort((a, b) => a.place - b.place || a.id - b.id).map((p) => p.id);
    const lines: Record<string, number[]> = { video: line("video"), short: line("short") };
    return mine.length ? `<h3 class="part">${esc(s.name)} <small>${esc(s.yt_channel || "no channel yet")}</small></h3><div class="list">${mine.map((p) => { const l = lines[p.type] ?? [], i = l.indexOf(p.id); return postCard(p, true, true, i < 0 ? null : { up: i > 0, down: i < l.length - 1 }); }).join("")}</div>` : "";
  };
  const queues = rules.map(queue).join("");
  const box = (rows: string) => `<div class="list">${rows}</div>`;
  const choose = rules.map((s) => { const mine = loose.filter((p) => p.show === s.slug); return mine.length ? `<details class="card fold" data-k="pick-${esc(s.slug)}"><summary><b>${esc(s.name)}</b> <small>${count(mine.length, "approved video")} not on YouTube</small></summary>${pickForm(mine, connected(s))}</details>` : ""; }).join("");
  const times = rules.map((s) => { const slots = parseSlots(s.slots); return `<div class="card"><h3>${esc(s.name)}</h3><p>${esc(ruleWords(s))}</p><p><small>${slots.length ? slots.map((x) => esc(slotWords(x))).join("<br>") : "No publishing times"}</small></p><div class="row"><a class="btn" href="/calendar/times/${esc(s.slug)}">Change times</a>${connected(s) ? "" : `<a class="btn" href="/channels">Choose a channel</a>`}</div></div>`; }).join("");
  return page("Schedule", "/calendar", `<p class="lead">What goes on YouTube, in which order and when, in Dhaka time. Each video is uploaded up to a day early as private, so it goes public on time.</p>
    ${rules.filter((s) => s.yt_problem).map((s) => `<p class="msg warn">${esc(s.name)}: ${esc(s.yt_problem)} <a href="/channels">YouTube channels</a></p>`).join("")}
    ${failed.length ? `<h2>Needs a hand</h2>${box(failed.map((p) => postCard(p, true, true)).join(""))}` : ""}
    <h2>Publishing queue</h2>${queues || `<p class="muted">Nothing is in the queue, so nothing goes public. Choose videos below.</p>`}
    <h2 id="choose">Choose videos to publish</h2>${choose || `<p class="muted">Every approved video is in the queue or on YouTube already.</p>`}
    <h2 id="times">Publishing times</h2><div class="grid">${times}</div>
    ${past.length ? `<h2>Last 7 days</h2>${box(past.map((p) => postCard(p, false, true)).join(""))}` : ""}`, { msg });
}

// ---------- a show's publishing times ----------

async function timesPage(env: Env, show: string, msg: string): Promise<Response> {
  const s = await rulesOf(env, show);
  if (!s) return notFound("/calendar", "See the schedule");
  const slots = parseSlots(s.slots), to = `/calendar/times/${esc(s.slug)}`;
  const opts = (list: [string, string][], on = "") => list.map(([k, l]) => `<option value="${k}"${k === on ? " selected" : ""}>${l}</option>`).join("");
  return page(`${s.name}: publishing times`, "/calendar", `<form method="post" action="${to}" class="card"><input type="hidden" name="do" value="mode"><label style="margin-top:0">When I approve a video${publishModes(s.publish)}</label><button>Save</button></form>
    <h2>Times</h2><p class="muted">The queue fills these in order, in Dhaka time.</p>${slots.length ? `<div class="list">${slots.map((x, i) => `<div class="item"><div class="body">${esc(slotWords(x))}</div><form method="post" action="${to}"><input type="hidden" name="do" value="remove"><input type="hidden" name="slot" value="${esc(JSON.stringify(x))}"><button aria-label="Remove time ${i + 1}">Remove</button></form></div>`).join("")}</div>` : `<p>None yet. Without one, only videos with a time of their own go out.</p>`}
    <h2>Add a time</h2><form method="post" action="${to}" class="card repeat"><input type="hidden" name="do" value="add"><label style="margin-top:0">How often?<select name="repeat">${opts(REPEATS)}</select></label>
      <div class="ifpick ticks">${WEEKDAYS.map(([k, l]) => `<label><input type="checkbox" name="on_${k}" value="1">${l}</label>`).join("")}</div>
      <div class="ifevery own"><label>Days apart<input type="number" name="n" min="2" max="60" value="2"></label><label>Starting on<input type="date" name="from" value="${today()}"></label></div>
      <div class="ifmonthly"><label>Day of the month <small>a month without it uses its last day</small><input type="number" name="monthday" min="1" max="31" value="1"></label></div>
      <div class="own"><label>Time<input type="time" name="time" required value="20:00"></label><label>What goes out?<select name="type">${opts(TYPES)}</select></label></div><button class="main">Add this time</button></form>`, { msg, back: ["/calendar", "Schedule"] });
}

export const publishModes = (on: string): string => `<select name="publish">${[["auto", "Queue it for YouTube"], ["pick", "Wait until I add it"]].map(([k, l]) => `<option value="${k}"${k === on ? " selected" : ""}>${l}</option>`).join("")}</select>`;

async function saveTimes(request: Request, env: Env, show: string): Promise<Response> {
  const s = await rulesOf(env, show), to = `/calendar/times/${show}`;
  if (!s) return redirect("/calendar", "That show is not here.");
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(to, "That did not send. Try again."); }
  if (f.get("do") === "mode") {
    const mode = f.get("publish") === "pick" ? "pick" : "auto";
    await env.DB.prepare("UPDATE shows SET publish = ? WHERE slug = ?").bind(mode, show).run();
    return redirect(to, mode === "auto" ? "Saved. Videos you approve from now on join the queue." : "Saved. Only videos you add go out. What is in the queue already stays there.");
  }
  const slots = parseSlots(s.slots);
  let next = slots;
  if (f.get("do") === "remove") next = slots.filter((x) => JSON.stringify(x) !== f.get("slot"));
  else {
    const x = slotFrom(f);
    if (typeof x === "string") return redirect(to, x);
    if (slots.length >= MOST_TIMES) return redirect(to, `A show can have ${MOST_TIMES} times. Remove one first.`);
    if (!slots.some((y) => JSON.stringify(y) === JSON.stringify(x))) next = [...slots, x];
  }
  // saved only over the times this page was about, so two people changing them at once lose nothing
  const r = await env.DB.prepare("UPDATE shows SET slots = ? WHERE slug = ? AND slots = ?").bind(JSON.stringify(next), show, s.slots).run();
  if (!r.meta.changes) return redirect(to, "Someone changed the times just now. Look again.");
  await replan(env, show);
  return redirect(to, "Saved. The queue now follows these times.");
}


const nice = (n: number | null, d = 0) => (n === null || n === undefined ? "–" : n.toLocaleString("en-GB", { maximumFractionDigits: d }));
async function results(env: Env, msg: string): Promise<Response> {
  const rows = named((await env.DB.prepare(`${NAMED} WHERE p.status = 'uploaded' AND p.slot_at <= ? ORDER BY COALESCE(p.views, -1) DESC LIMIT 200`).bind(now()).all()).results);
  const sum = (k: "views" | "minutes" | "subs") => rows.reduce((a, r) => a + (r[k] ?? 0), 0);
  const tile = (label: string, v: string) => `<div><small>${label}</small><br><b>${v}</b></div>`;
  const most = Math.max(1, ...rows.map((r) => r.views ?? 0));
  return page("Results", "/results", rows.length ? `<p class="lead">How the posted videos are doing, best first. These numbers also shape the next episode ideas.</p>
    <div class="card facts">${tile("Views", nice(sum("views")))}${tile("Hours watched", nice(sum("minutes") / 60, 1))}${tile("New subscribers", nice(sum("subs")))}${tile("Videos posted", nice(rows.length))}</div>
    <h2>Every video</h2><div class="list">${rows.map((p) => `<div class="item"><div class="body"><a class="t" href="/episodes/${encodeURIComponent(p.episode)}${p.n ? `#short-${p.n}` : ""}">${esc(p.title ?? p.episode)}</a><br><small>${esc(p.show_name ?? p.show)} · ${kindWord(p)} · ${esc(when(p.slot_at))}</small>
      <div class="bar" style="width:${Math.round(((p.views ?? 0) / most) * 100)}%"></div><b>${nice(p.views)} views</b> <small>· ${nice(p.avg_pct)}% watched on average · ${nice(p.likes)} likes · ${nice(p.comments)} comments · ${nice(p.subs)} subscribers</small><br>${link(p)}</div></div>`).join("")}</div>
    <p class="foot">Updated through the day. YouTube's watch figures run about two days behind.</p>` : `<p class="lead">Views, watch time and new subscribers for every video you post.</p><div class="card"><h3>Nothing has been posted yet</h3><p class="muted">Create a video, approve it, and it goes out at its posting time. Its numbers then appear here.</p><a class="btn main" href="/new">Create a video</a></div>`, { msg });
}
