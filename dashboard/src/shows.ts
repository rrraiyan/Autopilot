// Shows: one folder per series, grouped by genre. Anyone signed in can start a new show from a name, a genre, a premise
// and a few lines about the characters; the engine builds it (Claude writes the bible and cast, the painter draws everyone)
// and sends back small preview pictures. Explainers are Raiyan's and stay on his pages.
import { Activity, activityOf, answer, commentText, did, isQuestion, noteStatement, panel, reached, SHOW_STEPS, talk, Where } from "./activity";
import { Env, now } from "./db";
import { SHOW_JOBS } from "./ais";
import { keptOf, partsFrom } from "./kept";
import { stepsPanel } from "./log";
import { choicesPanel } from "./stages";
import { ART, artOf, engineNote, EngineState, engineWords, EpisodeRow, pcStatus, runCard } from "./episodes";
import { languageName, languageOf, languageSelect } from "./languages";
import { mixOf, mixPage, mixWords, saveMix } from "./mix";
import { BAD_LENGTH, lengthField, lengthOf, lengthWords, reviewField, usualLength } from "./length";
import { respond } from "./assist";
import { hear } from "./rules";
import { quiet } from "./signal";
import { cloudFor, forRunner, requireRunner, runnerName, runnerOf, runnerWords } from "./runners";
import { nextWords, tale, updatesOf } from "./series";
import { nextStep, noStory, planFrom, startStep, StoryRow, suggestDue, takeSeason } from "./story";
import { parseSlots, slotWords } from "./plan";
import { askAndStart, nextEpisode, queueEpisode, startIdea } from "./studio";
import { DAY_NAMES, dhaka, listed } from "./subjects";
import { by, cameFrom, count, esc, form, live, notFound, page, picture, redirect, thumb } from "./ui";

export const GENRES: [string, string][] = [["comedy", "Comedy"], ["horror", "Horror"], ["thriller", "Thriller"], ["psychological", "Psychological"], ["drama", "Drama"]];
const DEFAULT_SLOTS = JSON.stringify([{ days: "daily", time: "13:00", type: "short" }, { days: "daily", time: "21:00", type: "short" }, { days: "fri", time: "20:00", type: "video" }]);
const SHOW_STATUS = ["queued", "building", "painting", "ready", "failed"];
const SLUG = /^[a-z0-9][a-z0-9-]{1,60}$/;
const MEDIA_MAX = 400_000; // characters of a data: URL (about 300 kB of picture)

export interface ShowRow { parts?: string; ideas_error?: string; length?: string; review?: number; auto_days?: string; auto_by?: string; run_by?: string; yt_channel?: string; kind?: string; youtube?: string; slots?: string; settings_dirty?: number; season?: string; season_status?: string; season_by?: string; level?: string; mix?: string; ideas_wanted?: number; ideas_at?: string; slug: string; name: string; genre: string; language: string; premise: string; characters: string; look: string; status: string; detail: string; created_by: string; created_at: string; updated_at: string }

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const genreLabel = (g: string) => GENRES.find(([k]) => k === g)?.[1] ?? g;
const SHOW_WORDS: Record<string, string> = { queued: "In line", building: "Writing the show", painting: "Painting the cast", ready: "Ready", failed: "Failed" };

/** Where a new show is on its road. */
export function showWhere(s: { status: string; detail: string; run_by?: string; updated_at: string }, pc?: EngineState): Where {
  const at = { queued: 0, building: 1, painting: 2, ready: 3 }[s.status] ?? 1;
  if (s.status === "failed") return { steps: SHOW_STEPS, at: /paint/i.test(s.detail) ? 2 : 1, mood: "stop", now: s.detail };
  const silent = pc && quiet(s, pc.signals);
  if (silent) return { steps: SHOW_STEPS, at, mood: "stop", now: silent.text };
  const waits = s.status === "queued" || /^Waiting for the free|trying again/.test(s.detail);
  return { steps: SHOW_STEPS, at, mood: s.status === "ready" ? "done" : waits ? "wait" : "go", now: s.status === "queued" ? s.run_by ? `In line for ${runnerName(s.run_by)}'s own keys.` : "In line. The cloud hasn't started on it yet." : s.detail || `${SHOW_WORDS[s.status]}.` };
}
const showStop = (a: Activity): number => ({ building: 1, painting: 2, ready: 3 } as Record<string, number>)[a.status] ?? 0;
const SHOW_SAID: Record<string, string> = { queued: "In line for the cloud.", building: "Writing the show's rules, cast and places.", painting: "The show is written. Painting the cast and places.", ready: "The show is ready for its first episode." };

export function slugify(name: string): string {
  return name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 50) || "show";
}

// ---------- engine API ----------

export async function handleShowsApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/api\/shows(?:\/([^/]+))?(\/media|\/context|\/ideas|\/season|\/parts)?$/.exec(url.pathname);
  if (!m) return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const slug = m[1] ? decodeURIComponent(m[1]) : "";
  if (request.method === "GET" && !slug) {
    await startDue(env, me.runner);
    const rows = (await env.DB.prepare("SELECT * FROM shows ORDER BY created_at").all<any>()).results;
    // the storyline itself is in /context; here only whether this person's run has one to plan
    return json({ shows: forRunner(rows.map(({ season, talk, parts, ...x }) => ({ ...x, season_wanted: Number(x.season_status === "wanted" && x.season_by === me.runner) })), me.runner) });
  }
  if (!SLUG.test(slug)) return json({ error: "bad show" }, 400);
  if (request.method === "GET" && m[2] === "/context") {
    const [eps, comments, ideas, posted, story] = await env.DB.batch([
      env.DB.prepare("SELECT id, title, brief, status, step, memory, created_at FROM episodes WHERE series = ? ORDER BY created_at, id").bind(slug),
      env.DB.prepare("SELECT c.episode, c.author, c.text, c.created_at FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? ORDER BY c.id").bind(slug),
      env.DB.prepare("SELECT title, pitch, status FROM show_ideas WHERE show = ? ORDER BY id DESC LIMIT 30").bind(slug),
      env.DB.prepare("SELECT p.episode, p.n, p.views, p.avg_pct, p.subs, s.title FROM posts p LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n WHERE p.show = ? AND p.views IS NOT NULL ORDER BY p.n").bind(slug),
      env.DB.prepare("SELECT talk, season, season_note, season_length, season_asked, season_next FROM shows WHERE slug = ?").bind(slug),
    ]);
    const plan = story.results[0] as any;
    const seen = new Map<string, string[]>();
    for (const p of posted.results as any[]) seen.set(p.episode, [...(seen.get(p.episode) ?? []),
      `${p.n === 0 ? "full episode" : `Short "${p.title ?? p.n}"`}: ${p.views} views${p.avg_pct === null ? "" : `, ${Math.round(p.avg_pct)}% watched`}${p.subs === null ? "" : `, ${p.subs} new subscribers`}`]);
    const byEp = new Map<string, any[]>();
    for (const c of comments.results as any[]) byEp.set(c.episode, [...(byEp.get(c.episode) ?? []), { author: c.author, text: c.text }]);
    return json({ ...plan, ...(await planFrom(env, slug, plan)), episodes: (eps.results as any[]).map((e) => ({ ...e, memory: e.memory ? JSON.parse(e.memory) : null, comments: byEp.get(e.id) ?? [], results: (seen.get(e.id) ?? []).join("; ") })), ideas: ideas.results });
  }
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  if (me.runner && !(await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?1 AND (run_by = ?2 OR (?3 IN ('/ideas', '/parts') AND ideas_by = ?2) OR (?3 IN ('/season', '/parts') AND season_by = ?2))").bind(slug, me.runner, m[2] ?? "").first())) return json({ error: "someone else's show" }, 403);
  let body: any;
  try { body = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "body must be an object" }, 400);
  const t = now();
  if (m[2] === "/season") {
    const r = await takeSeason(env, slug, body, cloudFor(me.runner));
    return json(r.error ? r : { ok: true }, r.error ? 400 : 200);
  }
  if (m[2] === "/parts") {
    const text = partsFrom(body);
    if (text === null) return json({ error: "bad parts" }, 400);
    await env.DB.prepare("UPDATE shows SET parts = ? WHERE slug = ?").bind(text, slug).run();
    return json({ ok: true });
  }
  if (m[2] === "/ideas" && typeof body.failed === "string") {  // said on the page, with a button to ask again; not tried again in silence
    const w = await env.DB.prepare("SELECT start_first FROM shows WHERE slug = ?").bind(slug).first<{ start_first: string | null }>();
    await env.DB.batch([env.DB.prepare("UPDATE shows SET ideas_wanted = 0, ideas_error = ?, start_first = NULL, start_with = '' WHERE slug = ?").bind(body.failed.slice(0, 300) || "it failed", slug),
      noteStatement(env, `s:${slug}`, "step", `The AI couldn't think of ideas${w?.start_first != null ? ", so no episode was started" : ""}.`, { author: cloudFor(me.runner), status: "failed", at: t })]);
    return json({ ok: true });
  }
  if (m[2] === "/ideas") {
    const ideas = Array.isArray(body.ideas) ? body.ideas : null;
    if (!ideas || !ideas.length || ideas.length > 8 || ideas.some((i: any) => typeof i?.title !== "string" || typeof i?.pitch !== "string" || !i.title.trim() || !i.pitch.trim())) {
      return json({ error: "ideas must be 1 to 8 items with a title and a pitch" }, 400);
    }
    await env.DB.batch([
      env.DB.prepare("DELETE FROM show_ideas WHERE show = ? AND status = 'new'").bind(slug),
      ...ideas.map((i: any) => env.DB.prepare("INSERT INTO show_ideas (show, title, pitch, why, created_at) VALUES (?,?,?,?,?)")
        .bind(slug, i.title.slice(0, 200), i.pitch.slice(0, 1500), String(i.why ?? "").slice(0, 600), t)),
      env.DB.prepare("UPDATE shows SET ideas_wanted = 0, ideas_error = '', ideas_at = ? WHERE slug = ?").bind(t, slug),
    ]);
    const waiting = await env.DB.prepare("SELECT start_first, start_with FROM shows WHERE slug = ? AND start_first IS NOT NULL").bind(slug).first<{ start_first: string; start_with: string }>();
    if (waiting) {
      await env.DB.prepare("UPDATE shows SET start_first = NULL, start_with = '' WHERE slug = ?").bind(slug).run();
      await startIdea(env, slug, waiting.start_first, "", JSON.parse(waiting.start_with || "{}"));
    }
    return json({ ok: true });
  }
  if (m[2] === "/media") {
    if (!["character", "place"].includes(body.kind) || typeof body.name !== "string" || !/^[a-z0-9_-]{1,40}$/.test(body.name)) return json({ error: "bad media" }, 400);
    if (typeof body.data !== "string" || !/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(body.data) || body.data.length > MEDIA_MAX) return json({ error: "bad picture" }, 400);
    await env.DB.prepare("INSERT INTO show_media (show, kind, name, data, updated_at) VALUES (?,?,?,?,?) ON CONFLICT(show, kind, name) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at")
      .bind(slug, body.kind, body.name, body.data, t).run();
    return json({ ok: true });
  }
  if (body.settings_taken === true) {
    await env.DB.prepare("UPDATE shows SET settings_dirty = 0 WHERE slug = ?").bind(slug).run();
    return json({ ok: true });
  }
  if (body.status !== undefined && !SHOW_STATUS.includes(body.status)) return json({ error: "bad status" }, 400);
  if (body.genre !== undefined && !GENRES.some(([k]) => k === body.genre)) return json({ error: "bad genre" }, 400);
  const old = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  const row: ShowRow = old ? { ...old } : { slug, name: slug, genre: "drama", language: "bangla", premise: "", characters: "", look: "", status: "ready", detail: "", created_by: "engine", created_at: t, updated_at: t };
  for (const k of ["name", "genre", "language", "premise", "characters", "look", "status", "detail"] as const) {
    if (typeof body[k] === "string") row[k] = body[k].slice(0, 4000);
  }
  row.updated_at = t;
  const wantIdeas = row.status === "ready" && old?.status !== "ready" && !old?.season_status ? 1 : (old?.ideas_wanted ?? 0);
  await env.DB.prepare(`INSERT INTO shows (slug, name, genre, language, premise, characters, look, status, detail, created_by, created_at, updated_at)
    VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET name=excluded.name, genre=excluded.genre, language=excluded.language,
    premise=excluded.premise, characters=excluded.characters, look=excluded.look, status=excluded.status, detail=excluded.detail, updated_at=excluded.updated_at`)
    .bind(row.slug, row.name, row.genre, row.language, row.premise, row.characters, row.look, row.status, row.detail, row.created_by, row.created_at, row.updated_at).run();
  if (old && old.status !== row.status) await noteStatement(env, `s:${slug}`, "step", SHOW_SAID[row.status] ?? `Something went wrong. ${row.detail}`, { author: cloudFor(me.runner), status: row.status, at: t }).run();
  if (!old) await env.DB.prepare("UPDATE shows SET slots = ? WHERE slug = ?").bind(DEFAULT_SLOTS, slug).run();
  if (wantIdeas) await env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_by = run_by WHERE slug = ?").bind(slug).run();
  return json({ ok: true });
}

/** Starts the episodes due today, for shows set to make them by themselves on this person's keys. Asked by each cloud run. */
async function startDue(env: Env, runner: string): Promise<void> {
  await suggestDue(env, runner);
  const { date, day } = dhaka();
  const due = await env.DB.prepare(`SELECT slug FROM shows s WHERE instr(auto_days, ?1) AND auto_by = ?2 AND auto_last <> ?3 AND status = 'ready'
    AND NOT EXISTS (SELECT 1 FROM episodes e WHERE e.series = s.slug AND e.status IN ('queued','running','waiting','paused','script_ready'))`).bind(day, runner, date).all<{ slug: string }>();
  for (const { slug } of due.results) {
    const next = await nextStep(env, slug); // a show with a storyline: its next step, or nothing while it waits for a person
    if (next && !("step" in next)) continue;
    if (!(await env.DB.prepare("UPDATE shows SET auto_last = ?1 WHERE slug = ?2 AND auto_last <> ?1").bind(date, slug).run()).meta.changes) continue;
    if (next) {
      await startStep(env, slug, runner, { said: "Started by itself: today is one of this show's days." });
      continue;
    }
    if (!(await startIdea(env, slug, runner, "", { said: "Started by itself: today is one of this show's days." }))) await askAndStart(env, slug, runner);
  }
}

// ---------- pages ----------

export async function handleShowPages(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  const msg = url.searchParams.get("msg") ?? "";
  if (path === "/shows" || path.startsWith("/shows/")) {  // old links
    return new Response(null, { status: 301, headers: { location: path.replace(/^\/shows/, "/projects") + url.search } });
  }
  if (path === "/projects" && request.method === "GET") return list(env, msg);
  const art = /^\/projects\/([a-z0-9-]+)\/art\/(character|place)\/([a-z0-9_-]{1,40})$/.exec(path);
  if (art && request.method === "GET") return picture((await env.DB.prepare("SELECT data FROM show_media WHERE show = ? AND kind = ? AND name = ?").bind(art[1], art[2], art[3]).first<{ data: string }>())?.data);
  const mx = /^\/projects\/([a-z0-9-]+)\/mix$/.exec(path);
  if (mx && request.method === "GET") return mixPage(env, mx[1], msg);
  if (mx && request.method === "POST") return saveMix(request, env, mx[1], who);
  const st = /^\/projects\/([a-z0-9-]+)\/settings$/.exec(path);
  if (st && request.method === "GET") return settingsPage(env, st[1], msg);
  if (st && request.method === "POST") return saveSettings(request, env, st[1], who);
  if (path === "/projects/new" && request.method === "GET") return newShow(msg, url.searchParams.get("genre") ?? "");
  if (path === "/projects/new" && request.method === "POST") return createShow(request, env, who);
  const n = /^\/projects\/([a-z0-9-]+)\/rename$/.exec(path);
  if (n && request.method === "POST") return rename(request, env, n[1], who);
  const m = /^\/projects\/([a-z0-9-]+)$/.exec(path);
  if (m && request.method === "GET") return showPage(env, m[1], msg);
  const c = /^\/projects\/([a-z0-9-]+)\/comment$/.exec(path);
  if (c && request.method === "POST") return showComment(request, env, c[1], who);
  const r = /^\/projects\/([a-z0-9-]+)\/again$/.exec(path);
  if (r && request.method === "POST") {
    const done = await env.DB.prepare("UPDATE shows SET status = 'queued', detail = '', run_by = ?, updated_at = ? WHERE slug = ? AND status = 'failed'").bind(runnerOf(who), now(), r[1]).run();
    if (!done.meta.changes) return redirect(`/projects/${r[1]}`, "It didn't fail, so there is nothing to try again.");
    await did(env, `s:${r[1]}`, who, "Asked to try again.", { status: "queued" }).run();
    return redirect(`/projects/${r[1]}`, `Asked to try again. ${await engineNote(env, who)}`);
  }
  const a = /^\/projects\/([a-z0-9-]+)\/ideas(?:\/(\d+)\/(start|dismiss))?$/.exec(path);
  if (a && request.method === "POST") return ideaAction(request, env, a[1], a[2] ? Number(a[2]) : 0, a[3] ?? "ask", who);
  return null;
}

async function list(env: Env, msg: string): Promise<Response> {
  const [shows, eps] = await env.DB.batch([
    env.DB.prepare(`SELECT s.*, ${ART("s.slug")} AS art, (SELECT COUNT(*) FROM show_ideas i WHERE i.show = s.slug AND i.status = 'new') AS ideas FROM shows s ORDER BY updated_at DESC`),
    env.DB.prepare("SELECT series, COUNT(*) AS n, SUM(status = 'awaiting_approval') AS waiting FROM episodes GROUP BY series"),
  ]);
  const counts = new Map((eps.results as any[]).map((r) => [r.series, r]));
  const rows = shows.results as unknown as (ShowRow & { art: string; ideas: number })[];
  const card = (s: ShowRow & { art: string; ideas: number }) => {
    const c: any = counts.get(s.slug), href = `/projects/${esc(s.slug)}`;
    const line = s.kind === "explainers" ? "One topic a video, researched and sourced" : [c ? count(c.n, "episode") : "No episodes yet", s.ideas ? count(s.ideas, "new idea") : ""].filter(Boolean).join(" · ");
    return `<div class="card vid">${thumb(href, artOf(s.slug, s.art), `Open ${s.name}`)}<div class="in"><h3><a href="${href}">${esc(s.name)}</a></h3>
      <small>${esc(s.kind === "explainers" ? "Explainers" : genreLabel(s.genre))} · ${esc(line)}</small>${s.season ? `<p>Now: <b>${esc(JSON.parse(s.season).title)}</b></p>` : ""}
      ${c?.waiting ? `<p><span class="chip awaiting_approval">${c.waiting} to approve</span></p>` : ""}${s.status === "ready" ? "" : `<p><span class="chip ${s.status === "failed" ? "failed" : "running"}">${esc(SHOW_WORDS[s.status] ?? s.status)}</span></p>`}</div></div>`;
  };
  const series = rows.filter((s) => (s.kind ?? "series") === "series");
  const others = rows.filter((s) => s.kind === "explainers");
  return page("Shows", "/projects", `<p class="lead">Each show has its own cast, look, YouTube channel and posting times.</p>
    <a class="btn main" href="/projects/new">New show</a>
    <h2>Story shows</h2>${series.length ? `<div class="grid">${series.map(card).join("")}</div>` : `<p class="muted">None yet. Give a name and a basic story, and the cloud writes the cast and paints them.</p>`}
    <h2>Explainers</h2><div class="grid">${others.map(card).join("")}</div>`, { msg });
}

function newShow(msg: string, g: string): Response {
  const options = GENRES.map(([k, l]) => `<option value="${k}"${k === g ? " selected" : ""}>${l}</option>`).join("");
  return page("New show", "/projects", `<p class="lead">The cloud writes the show's rules and cast, then paints every character. Their pictures appear on the show's page for you to check.</p><form method="post" action="/projects/new">
    <label>Name<input type="text" name="name" required maxlength="80" placeholder="e.g. Night Guard"></label>
    <label>Genre<select name="genre">${options}</select></label>
    <label>Language${languageSelect()}</label>
    <label>The basic story<textarea name="premise" required maxlength="3000" rows="4" placeholder="A night guard at an old Tejgaon factory starts hearing the machines run after midnight."></textarea></label>
    <label>Characters, a line each (optional: the writers invent the rest)<textarea name="characters" maxlength="3000" rows="4" placeholder="Rafi, 30s, the guard, nervous, sends money home&#10;Mina, his sister, nurse, does not believe in ghosts"></textarea></label>
    <label>Look (optional)<input type="text" name="look" maxlength="300" placeholder="Leave empty for the genre's look"></label>
    <button class="big">Create the show</button></form>`, { msg, back: ["/projects", "Shows"] });
}

/** A new show in line for the cloud. Returns its address. */
export async function insertShow(env: Env, o: { name: string; genre: string; language: string; premise: string; characters: string; look: string }, who: string): Promise<string> {
  let slug = slugify(o.name);
  for (let i = 2; await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?").bind(slug).first(); i++) slug = `${slugify(o.name)}-${i}`;
  const t = now();
  await env.DB.prepare(`INSERT INTO shows (slug, name, genre, language, premise, characters, look, status, detail, created_by, created_at, updated_at)
    VALUES (?,?,?,?,?,?,?,'queued','Waiting for the cloud to start.',?,?,?)`).bind(slug, o.name, o.genre, o.language, o.premise, o.characters, o.look, by(who), t, t).run();
  await env.DB.prepare("UPDATE shows SET slots = ?, run_by = ? WHERE slug = ?").bind(DEFAULT_SLOTS, runnerOf(who), slug).run();
  await did(env, `s:${slug}`, who, "Show created. It's in line for the cloud.", { status: "queued", at: t }).run();
  return slug;
}

async function createShow(request: Request, env: Env, who: string): Promise<Response> {
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect("/projects/new", "That did not send. Try again."); }
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
  const name = get("name", 80), premise = get("premise", 3000), genre = get("genre", 20), language = languageOf(get("language", 30));
  if (!name || !premise) return redirect("/projects/new", "A show needs a name and a basic story.");
  if (!GENRES.some(([k]) => k === genre)) return redirect("/projects/new", "Pick a genre.");
  const slug = await insertShow(env, { name, genre, language, premise, characters: get("characters", 3000), look: get("look", 300) }, who);
  return redirect(`/projects/${slug}`, `Show created. ${await engineNote(env, who)}`);
}

async function showPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return notFound("/projects", "See all shows");
  if (s.kind === "explainers") return explainersPage(env, s, msg);
  const [media, eps, ideas, counts] = await env.DB.batch([
    env.DB.prepare("SELECT kind, name FROM show_media WHERE show = ? ORDER BY kind, name").bind(slug),
    env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT COUNT(*) FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE series = ? ORDER BY created_at DESC LIMIT 50`).bind(slug),
    env.DB.prepare("SELECT * FROM show_ideas WHERE show = ? AND status = 'new' ORDER BY id").bind(slug),
    env.DB.prepare("SELECT c.episode, COUNT(*) AS n FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? GROUP BY c.episode").bind(slug),
  ]);
  const commentCount = new Map((counts.results as any[]).map((r) => [r.episode, r.n]));
  const base = `/projects/${esc(s.slug)}`;
  const pics = (kind: string) => (media.results as any[]).filter((r) => r.kind === kind)
    .map((r) => `<figure><img src="${base}/art/${kind}/${esc(r.name)}" alt="${esc(r.name)}" loading="lazy"><figcaption>${esc(r.name.replace(/_/g, " "))}</figcaption></figure>`).join("");
  const cast = pics("character"), places = pics("place");
  const [pc, said] = await Promise.all([pcStatus(env), s.season_status ? updatesOf(env, slug) : activityOf(env, `s:${slug}`)]), theirs = await runnerWords(env, s.run_by ?? "");
  const told = Boolean(s.season_status), story = told ? await tale(env, s as unknown as Parameters<typeof tale>[1], pc, said) : null;
  const episodes = (eps.results as unknown as EpisodeRow[]).filter((e) => !told || !e.step).map((e) => {
    const n = commentCount.get(e.id) ?? 0;
    return runCard(e, pc, n ? `<p><small><a href="/episodes/${encodeURIComponent(e.id)}#comments">${count(n, "comment")}</a></small></p>` : "");
  }).join("");
  const ready = s.status === "ready";
  const ideaCards = (ideas.results as any[]).map((i) => `<div class="card"><h3>${esc(i.title)}</h3><p>${esc(i.pitch)}</p>${i.why ? `<small>${esc(i.why)}</small>` : ""}
    <div class="row">${form(`${base}/ideas/${i.id}/start`, "Start this episode", "main")}${form(`${base}/ideas/${i.id}/dismiss`, "Not this one", "quiet")}</div></div>`).join("");
  const thinking = s.ideas_wanted ? `<p class="msg">New ideas are on their way, based on the story so far and your comments. They come with the cloud's next run.</p>` : s.ideas_error ? `<div class="card"><p class="bad" style="margin-top:0">The AI couldn't think of ideas: ${esc(s.ideas_error)}.</p><p class="muted">The log below shows which AIs were tried. Ask again with the button below.</p></div>` : "";
  const make = ready && told ? `<p class="muted">${esc(autoWords(s))} <a href="${base}/settings#episodes">Change</a></p><details><summary>Make a one-off beside the story</summary><p class="muted">For a holiday or a trending topic. It knows everything that has happened, and changes none of it.</p>${nextEpisode(s, true)}${thinking}${ideaCards ? `<h3 style="margin:22px 0 10px">Or pick an idea</h3><div class="grid">${ideaCards}</div>` : ""}</details>`
    : ready ? `<h2 id="make">Next episode</h2><p class="muted">${esc(autoWords(s))} <a href="${base}/settings#episodes">Change</a></p>${nextEpisode(s)}
    ${thinking}${ideaCards ? `<h3 style="margin:22px 0 10px">Or pick an idea</h3><div class="grid">${ideaCards}</div>` : ""}${s.ideas_wanted ? "" : form(`${base}/ideas`, ideaCards ? "Suggest different ideas" : "Suggest ideas")}`
    : live("where", panel(showWhere(s, pc), reached(said, s.created_at, showStop), s.status === "failed" ? `<p>What was already made stays, so it goes on from there.</p><div class="row">${form(`${base}/again`, "Try again", "main")}</div>` : theirs ? `<p>${esc(theirs)} <a href="/team">Team</a></p>` : `<p><span class="live ${engineWords(pc).dot}"></span>${esc(engineWords(pc).text)}</p>${pc.button && !pc.online ? `<div class="row">${form("/engine/start", "Start the cloud now")}</div>` : ""}`, false));
  const conversation = !ready || told || said.length ? talk(said, `${base}/comment`, told ? { hint: "Everything that happened to the story, newest last. A note here is for everyone who signs in. To change the story, edit a part or tell the writers." } : { hint: "Notes stay with the show for everyone who signs in. Before the writers start, they are added to its story too." }) : "";
  const cover = (media.results as any[]).find((r) => r.kind === "place");
  return page(s.name, "/projects", `${cover ? `<div class="thumb" style="border-radius:20px;max-height:300px;width:100%"><img src="${base}/art/place/${esc(cover.name)}" alt=""></div>` : ""}
    <h1 style="margin-top:16px">${esc(s.name)}</h1>${renameFold(s)}<p><span class="chip">${esc(genreLabel(s.genre))}</span> <span class="chip">${esc(languageName(s.language))}</span></p>${ready ? `<p><a href="/rules/${esc(s.slug)}">What the writers have learned from you</a></p>` : ""}
    ${story ? `${ready ? "" : make}${story.html}${ready ? make : ""}<div id="updates">${conversation}</div>${episodes ? `<h2>Beside the story</h2>${live("episodes", `<div class="grid">${episodes}</div>`)}` : ""}` : `<p class="lead pre">${esc(s.premise)}</p>
    <h2>The story</h2>${noStory(slug)}${make}
    ${ready ? "" : conversation}
    <h2>Episodes</h2>${live("episodes", episodes ? `<div class="grid">${episodes}</div>` : `<p class="muted">None yet. Start the first one above.</p>`)}`}
    <h2>Cast</h2>${live("cast", cast ? `<div class="gallery">${cast}</div>` : `<p class="muted">Pictures appear when the cast is painted.</p>`)}${s.characters ? `<details><summary>Character notes</summary><p class="pre">${esc(s.characters)}</p></details>` : ""}
    ${places ? `<h2>Places</h2><div class="gallery wide">${places}</div>` : ""}
    ${story ? `${story.told}${s.premise ? `<details class="card fold"><summary>What the series started from</summary><p class="pre">${esc(s.premise)}</p></details>` : ""}` : ready ? conversation : ""}
    ${choicesPanel(keptOf(s.parts), SHOW_JOBS)}
    ${await stepsPanel(env, `s:${slug}`, !ready)}
    <h2>YouTube</h2>${projectStrip(s)}`, { msg, heading: false, poll: !ready && s.status !== "failed" ? 8 : s.season_status === "wanted" ? 15 : (eps.results as any[]).some((e) => ["queued", "running", "waiting"].includes(e.status)) ? 10 : undefined, back: ["/projects", "Shows"] });
}

async function showComment(request: Request, env: Env, slug: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return redirect("/projects", "That show is not here.");
  const text = await commentText(request), author = by(who), t = now();
  if (!text) return redirect(`/projects/${slug}`, "Write something first.");
  let kept = "Noted. It is read before the next episode is written, and can become a rule.";
  if (s.status === "queued" && !isQuestion(text)) {
    const r = await env.DB.prepare("UPDATE shows SET premise = substr(premise || ?, 1, 4000) WHERE slug = ? AND status = 'queued'").bind(`\n\nAlso, from ${author}: ${text}`, slug).run();
    if (r.meta.changes) kept = "Added to the show's story, so the writers will see it.";
  }
  const w = showWhere(s, await pcStatus(env)), next = await nextStep(env, slug), status = s.status === "ready" && next ? nextWords(next) : s.status === "ready" ? "The show is ready. You can start an episode at the top of this page." : s.status === "queued" ? `The show is in line and hasn't been started. ${await runnerWords(env, s.run_by ?? "") ?? engineWords(await pcStatus(env)).text}`
    : s.status === "failed" ? `Setting up the show failed. ${s.detail}` : `The show is on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now}`;
  await env.DB.batch([hear(env, slug, `s:${slug}`, who, "comment", text), noteStatement(env, `s:${slug}`, "comment", text, { author, at: t })]);
  await respond(env, `s:${slug}`, who, text, status, kept, t);
  return redirect(`/projects/${slug}`, "Comment added.", "#comments");
}

async function ideaAction(request: Request, env: Env, slug: string, id: number, action: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT status FROM shows WHERE slug = ?").bind(slug).first<{ status: string }>();
  if (!s) return redirect("/projects", "That show is not here.");
  const base = `/projects/${slug}`;
  if (action === "ask") {
    await env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_error = '', ideas_by = ? WHERE slug = ?").bind(runnerOf(who), slug).run();
    await did(env, `s:${slug}`, who, "Asked for new episode ideas.").run();
    return redirect(cameFrom(request, base), `Asked for new ideas. ${await engineNote(env, who)}`);
  }
  const idea = await env.DB.prepare("SELECT * FROM show_ideas WHERE id = ? AND show = ? AND status = 'new'").bind(id, slug).first<any>();
  if (!idea) return redirect(base, "That idea is gone.");
  if (action === "dismiss") {
    await env.DB.prepare("UPDATE show_ideas SET status = 'dismissed' WHERE id = ?").bind(id).run();
    await did(env, `s:${slug}`, who, `Set aside the idea "${idea.title}".`).run();
    return redirect(cameFrom(request, base), "Idea set aside.");
  }
  if (s.status !== "ready") return redirect(base, "The show is not ready yet.");
  const epId = await queueEpisode(env, slug, `${idea.title}\n${idea.pitch}`, who);
  await env.DB.prepare("UPDATE show_ideas SET status = 'used' WHERE id = ?").bind(id).run();
  return redirect(`/episodes/${epId}`, `Episode added. ${await engineNote(env, who)}`);
}

const autoWords = (s: ShowRow): string => s.auto_days ? `One is made by itself every ${listed(s.auto_days.split(",").map((d) => DAY_NAMES[Number(d) - 1]))}, on ${runnerName(s.auto_by ?? "") || "the owner"}'s keys. You still approve each video.` : "Episodes are made only when you start one.";

// ---------- project settings ----------

function projectStrip(s: ShowRow): string {
  const slots = parseSlots(s.slots);
  return `<div class="card"><p style="margin-top:0"><small>YouTube channel</small><br>${s.yt_channel ? `<b>${esc(s.yt_channel)} ✓</b>` : `${s.youtube ? `<b>${esc(s.youtube)}</b>, ` : ""}not connected yet`} · <a href="/channels">${s.yt_channel ? "Change" : "Connect"}</a></p>
    <p><small>Publishing times, Dhaka</small><br>${slots.length ? slots.map((x) => esc(slotWords(x))).join("<br>") : "None set"}</p>
    <div class="row"><a class="btn" href="/calendar/times/${esc(s.slug)}">Change times</a><a class="btn" href="/calendar">Publishing queue</a>${(s.kind ?? "series") === "series" ? `<a class="btn" href="/projects/${esc(s.slug)}/mix">Look recipe</a>` : ""}<a class="btn" href="/projects/${esc(s.slug)}/settings">Show settings</a></div></div>`;
}

const renameFold = (s: ShowRow): string => `<details class="help"><summary>Rename</summary><form method="post" action="/projects/${esc(s.slug)}/rename"><label>New name<input type="text" name="name" required maxlength="80" value="${esc(s.name)}"></label><p class="muted">Changes the name here and for the writers. Its episodes, story and YouTube channel stay as they are, and titles already on YouTube don't change.</p><button>Save the name</button></form></details>`;

async function rename(request: Request, env: Env, slug: string, who: string): Promise<Response> {
  let name = "";
  try { name = String((await request.formData()).get("name") ?? "").replace(/\s+/g, " ").trim().slice(0, 80); } catch { /* said below */ }
  if (!name) return redirect(`/projects/${slug}`, "A show needs a name.");
  const old = await env.DB.prepare("SELECT name, kind FROM shows WHERE slug = ?").bind(slug).first<{ name: string; kind: string }>();
  if (!old) return redirect("/projects", "That show is not here.");
  if (old.name === name) return redirect(`/projects/${slug}`, "Nothing changed.");
  // the engine writes the new name into the show's own file at its next run, so the writers use it too
  await env.DB.prepare("UPDATE shows SET name = ?, settings_dirty = CASE WHEN kind = 'series' THEN 1 ELSE settings_dirty END, updated_at = ? WHERE slug = ?").bind(name, now(), slug).run();
  await did(env, `s:${slug}`, who, `Renamed it from "${old.name}" to "${name}".`).run();
  return redirect(`/projects/${slug}`, "Renamed.");
}

async function explainersPage(env: Env, s: ShowRow, msg: string): Promise<Response> {
  const [topics, videos] = await env.DB.batch([
    env.DB.prepare("SELECT COUNT(*) AS n, SUM(status = 'approved') AS lined FROM topics WHERE status IN ('proposed','approved')"),
    env.DB.prepare("SELECT COUNT(*) AS n, SUM(status IN ('awaiting_approval','needs_attention')) AS waiting, SUM(status = 'published') AS live FROM videos"),
  ]);
  const t = topics.results[0] as any, v = videos.results[0] as any;
  return page(s.name, "/projects", `${renameFold(s)}<p class="lead">Research, script, pictures and voice, with a source for every claim.</p>
    <div class="card facts"><div><small>Videos made</small><br><b>${v.n}</b></div><div><small>To review</small><br><b>${v.waiting ?? 0}</b></div><div><small>Published</small><br><b>${v.live ?? 0}</b></div><div><small>Topics lined up</small><br><b>${t.lined ?? 0}</b></div></div>
    <div class="row"><a class="btn main" href="/new?kind=explainer">New explainer</a><a class="btn" href="/videos">Videos</a><a class="btn" href="/topics">Topics</a><a class="btn" href="/comments">YouTube replies</a><a class="btn" href="/settings">Explainer settings</a></div>
    <p><a href="/rules/explainers">What the writers have learned from you</a></p>
    <h2>YouTube</h2>${projectStrip(s)}`, { msg, back: ["/projects", "Shows"] });
}

async function settingsPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return notFound("/projects", "See all shows");
  const sel = (name: string, opts: [string, string][], v: string) =>
    `<select name="${name}">${opts.map(([k, l]) => `<option value="${k}"${k === v ? " selected" : ""}>${l}</option>`).join("")}</select>`;
  const series = (s.kind ?? "series") === "series";
  return page(`${s.name}: settings`, "/projects", `<form method="post" action="/projects/${esc(s.slug)}/settings">
    <label>Name<input type="text" name="name" required maxlength="80" value="${esc(s.name)}"></label>
    ${series ? `<label>Look (every new picture is painted in this style)<textarea name="look" rows="3" maxlength="300">${esc(s.look)}</textarea></label>
    <p class="muted">Look recipe: ${esc(mixWords(mixOf(s.mix, s.level === "model")))}. <a href="/projects/${esc(s.slug)}/mix">Change the light, colour and style</a></p>
    <label>Language${languageSelect(s.language)}</label>` : ""}
    <label>YouTube channel <small>a note for yourself; the real one is chosen under YouTube channels</small><input type="text" name="youtube" maxlength="100" value="${esc(s.youtube ?? "")}" placeholder="@yourchannel"></label>
    ${series ? `<h2 id="episodes">New episodes</h2><label style="margin-top:0">Who starts them?${sel("episodes", [["manual", "Manual: only when I start one"], ["auto", "Automatic: on the days I pick"]], s.auto_days ? "auto" : "manual")}</label>
    <div class="ifauto"><p class="muted">On these days the next episode of the story is made, or the show's next idea if it has no storyline, on your own keys and Claude plan. If one is still being made, or its script waits for you to read it, no new one starts. You still watch and approve every video before it is posted.</p>
    <div class="ticks">${DAY_NAMES.map((d, i) => `<label><input type="checkbox" name="ep${i + 1}" value="1"${(s.auto_days ?? "").includes(String(i + 1)) ? " checked" : ""}>${d}</label>`).join("")}</div></div>
    ${lengthField(s.length ?? "", `Automatic: ${lengthWords(usualLength(s.slug))}`)}${reviewField(s.review ? "1" : "0")}<p class="muted">These are for every new episode. You can choose differently when you start one yourself.</p>
` : ""}<p><a href="/calendar/times/${esc(s.slug)}">Publishing times</a> · <a href="/channels">YouTube channel</a></p>
    <button class="big">Save</button></form>`, { msg, back: [`/projects/${s.slug}`, s.name] });
}

async function saveSettings(request: Request, env: Env, slug: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return redirect("/projects", "That project is not here.");
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(`/projects/${slug}/settings`, "That did not send. Try again."); }
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
  const days = get("episodes", 10) === "auto" ? DAY_NAMES.map((_, i) => String(i + 1)).filter((d) => f.has(`ep${d}`)).join(",") : "";
  if (get("episodes", 10) === "auto" && !days) return redirect(`/projects/${slug}/settings`, "Not saved: automatic episodes need at least one day.");
  const length = f.has("length") ? lengthOf(f) : s.length ?? "";
  if (length === null) return redirect(`/projects/${slug}/settings`, `Not saved. ${BAD_LENGTH}`);
  const name = get("name", 80) || s.name;
  const series = (s.kind ?? "series") === "series";
  const look = series ? get("look", 300) || s.look : s.look;
  const language = series ? (f.has("language") ? languageOf(get("language", 30)) : s.language) : s.language;
  const dirty = series && (name !== s.name || look !== s.look || language !== s.language) ? 1 : (s.settings_dirty ?? 0);
  await env.DB.prepare("UPDATE shows SET name = ?, look = ?, language = ?, youtube = ?, settings_dirty = ?, length = ?, review = ?, updated_at = ? WHERE slug = ?")
    .bind(name, look, language, get("youtube", 100), dirty, length, f.has("review") ? Number(get("review", 1) === "1") : s.review ?? 0, now(), slug).run();
  if (f.has("episodes") && days !== (s.auto_days ?? "")) {
    // on the keys of whoever turned it on; switching it off also drops an episode that was only waiting for an idea
    await env.DB.prepare("UPDATE shows SET auto_days = ?1, auto_by = CASE WHEN auto_days = '' THEN ?2 ELSE auto_by END, start_first = CASE WHEN ?1 = '' THEN NULL ELSE start_first END WHERE slug = ?3").bind(days, runnerOf(who), slug).run();
    await did(env, `s:${slug}`, who, days ? "Set the show to make episodes by itself on chosen days." : "Set the show back to making episodes only when asked.").run();
  }
  return redirect(`/projects/${slug}`, `${dirty && series ? "Saved. The cloud updates the show at its next run, and new pictures use the new look." : "Saved."}`);
}
