// Sitcom episodes: owner pages under /episodes and engine API under /api/episodes.
// Added next to Raiyan's explainer pages; it reads and writes only the episodes table (plus a row in
// decisions when the owner approves or rejects), so nothing of the explainer side changes.
import { Activity, activityOf, answer, commentText, did, EPISODE_STEPS, isQuestion, lasted, noteStatement, panel, reached, roadCard, talk, Where } from "./activity";
import { Env, now } from "./db";
import { billed, saveKeys, SHOW_JOBS } from "./ais";
import { happened, keptFile, keptOf, keptPanel, partsFrom, redoable, redoBar, redoWords, runLink } from "./kept";
import { lengthWords } from "./length";
import { dollars, stepsPanel } from "./log";
import { costs, PAUSED, pauseAsked, pausing, RESUMED } from "./pause";
import { afterApproval, ON_YOUTUBE, publishesItself, publishPanel, unschedule, when } from "./posts";
import { suggestNext } from "./story";
import { cloudFor, forRunner, requireRunner, runnerName, runnerOf, runnerWords } from "./runners";
import { respond } from "./assist";
import { approvedWaiting, editable, fromEngine, saveScript, scriptOf, scriptPage, writeAgain } from "./script";
import { cameOf, fixesOf, type Fix, fixWords, saveScenes, scenesPage } from "./scenes";
import { mixOf } from "./mix";
import { shortsHtml } from "./shorts";
import { hear, scored, verdictCard } from "./rules";
import { LATE, quiet, Signals, signals } from "./signal";
import { startShowsEngine } from "./github";
import { choicesPanel } from "./stages";
import { signedUrl } from "./store";
import { by as nameOf, cameFrom, count, esc, form, live, notFound, page as frame, redirect, thumb } from "./ui";
import { plain } from "./words";

export const STAGES = ["script", "logic", "voices", "render", "done"];
export const STATUSES = ["queued", "running", "waiting", "paused", "script_ready", "stopped", "failed", "awaiting_approval", "approved", "rejected"];
const LOG_KEEP = 20_000; // characters of log kept per episode
const ID = /^[A-Za-z0-9._-]{1,80}$/;

export interface EpisodeRow {
  pause?: string; step?: number; memory?: string; parts?: string; redo?: string; fixes?: string;
  research?: number; mix?: string; facts?: string; length?: string; review?: number; script?: string; script_ok?: number;
  id: string; brief?: string; created_by?: string; run_by?: string; series: string; title: string; episode_file: string; stage: string; status: string; detail: string;
  log: string; logic_report: string; video_url: string; video_key?: string; rerun: number; resume?: number; art?: string; show_name?: string; shorts_waiting?: number; post_title?: string; post_description?: string; post_tags?: string; note: string; created_at: string; updated_at: string;
}

const json = (data: unknown, status = 200): Response =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);

/** Engine side. Returns null when the path is not an episodes path. */
export async function handleEpisodesApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/api\/episodes(?:\/([^/]+?)(\/parts)?)?$/.exec(url.pathname);
  if (!m) return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const id = m[1] ? decodeURIComponent(m[1]) : "";
  if (request.method === "GET" && !id) {
    const rows = await env.DB.prepare("SELECT id, series, episode_file, stage, status, rerun, resume, redo, brief, research, run_by, updated_at FROM episodes ORDER BY updated_at DESC").all();
    return json({ runner: me.runner, episodes: forRunner(rows.results, me.runner) });
  }
  if (!ID.test(id)) return json({ error: "bad episode id" }, 400);
  if (request.method === "GET") {
    const row = await env.DB.prepare("SELECT id, series, episode_file, stage, status, rerun, resume, redo, fixes, brief, research, step, length, review, script_ok, script, run_by, updated_at, (SELECT mix FROM shows WHERE slug = series) AS mix FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
    return row ? json(forRunner([{ ...row, script: scriptOf(row), fixes: fixesOf(row.fixes), mix: mixOf(row.mix) }], me.runner)[0]) : json({ error: "not found" }, 404);
  }
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any;
  try {
    body = await request.json();
  } catch {
    return json({ error: "body must be JSON" }, 400);
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "body must be an object" }, 400);
  if (m[2]) {  // on its own, so that a report of the run at the same moment is never written over
    const text = partsFrom(body);
    if (text === null) return json({ error: "bad parts" }, 400);
    const r = await env.DB.prepare("UPDATE episodes SET parts = ?1 WHERE id = ?2 AND (run_by = ?3 OR ?3 = '')").bind(text, id, me.runner).run();
    return r.meta.changes ? json({ ok: true }) : json({ error: "not found" }, 404);
  }
  if (body.stage !== undefined && !STAGES.includes(body.stage)) return json({ error: "bad stage" }, 400);
  if (body.status !== undefined && !STATUSES.includes(body.status)) return json({ error: "bad status" }, 400);
  if (body.video_url !== undefined && !/^(https:\/\/|$)/.test(String(body.video_url))) return json({ error: "video_url must be https" }, 400);

  // only this episode's own files can be named, since the dashboard makes viewing links for them
  const folder = `episodes/${id}/`;
  if (body.video_key !== undefined && !(typeof body.video_key === "string" && body.video_key.startsWith(folder) && /^[\w-][\w.-]*\.(mp4|webm)$/.test(body.video_key.slice(folder.length)))) {
    return json({ error: `video_key must be ${folder}<file>.mp4` }, 400);
  }

  const script = body.script === undefined ? "" : fromEngine(body.script);
  if (script === null) return json({ error: "bad script" }, 400);

  const memory = body.memory === undefined ? "" : memoryFrom(body.memory);
  if (memory === null) return json({ error: "bad memory" }, 400);

  const t = now();
  const old = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (old && (old.run_by ?? "") !== me.runner && me.runner) return json({ error: "someone else's episode" }, 403);
  const row: EpisodeRow = old ? { ...old } : {
    id, series: "", title: "", episode_file: "", stage: "script", status: "running", detail: "", log: "",
    logic_report: "", video_url: "", rerun: 0, note: "", created_at: t, updated_at: t,
  };
  for (const k of ["series", "title", "episode_file", "stage", "status", "detail", "logic_report", "video_url"] as const) {
    const v = str(body[k]);
    if (v !== undefined) row[k] = v;
  }
  // the engine must not undo the owner's decision; a new run (stage script/logic) starts the review again
  if (old && (old.status === "approved" || old.status === "rejected") && !["script", "logic"].includes(row.stage)) {
    row.status = old.status;
    // a different video from the one decided on has to be watched and decided on again
    if (old.video_key && body.video_key && body.video_key !== old.video_key) {
      row.status = "awaiting_approval";
      await unschedule(env, id, 0);
    }
  }
  // Pause was pressed: no report of work going on, or waiting by itself, brings it back to life
  if (old && ["running", "waiting"].includes(row.status) && (old.status === "paused" || (old.pause && row.status === "waiting"))) { row.status = "paused"; row.detail = PAUSED; }
  const add = str(body.log_append);
  if (add) row.log = (row.log + add + (add.endsWith("\n") ? "" : "\n")).slice(-LOG_KEEP);
  if (body.rerun_taken === true) row.rerun = 0;
  if (body.resume_taken === true) row.resume = 0;
  row.updated_at = t;
  await env.DB.prepare(
    `INSERT INTO episodes (id, series, title, episode_file, stage, status, detail, log, logic_report, video_url, rerun, note, created_at, updated_at)
     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
     ON CONFLICT(id) DO UPDATE SET series=excluded.series, title=excluded.title, episode_file=excluded.episode_file,
       stage=excluded.stage, status=excluded.status, detail=excluded.detail, log=excluded.log, logic_report=excluded.logic_report,
       video_url=excluded.video_url, rerun=excluded.rerun, updated_at=excluded.updated_at`,
  ).bind(row.id, row.series, row.title, row.episode_file, row.stage, row.status, row.detail, row.log, row.logic_report,
    row.video_url, row.rerun, row.note, row.created_at, row.updated_at).run();
  if (!old || old.stage !== row.stage || old.status !== row.status) await noteStatement(env, `e:${id}`, "step", said(row), { author: cloudFor(me.runner), stage: row.stage, status: row.status, at: t }).run();
  // Start over: a script its owner wanted to read, and never approved, still has to be read in the new version
  if (!old && /-r\d+$/.test(id)) await env.DB.prepare(`UPDATE episodes SET review = COALESCE((SELECT e.review AND NOT e.script_ok FROM episodes e WHERE e.id <> ?1 AND (e.id = ?2 OR e.id GLOB ?2 || '-r[0-9]*') ORDER BY e.updated_at DESC LIMIT 1), 0) WHERE id = ?1`).bind(id, id.replace(/-r\d+$/, "")).run();
  // and it stays the same step of the show's storyline
  if (!old && /-r\d+$/.test(id)) await env.DB.prepare("UPDATE episodes SET step = COALESCE((SELECT MAX(e.step) FROM episodes e WHERE e.id <> ?1 AND (e.id = ?2 OR e.id GLOB ?2 || '-r[0-9]*')), 0) WHERE id = ?1").bind(id, id.replace(/-r\d+$/, "")).run();
  if (!old && me.runner) await env.DB.prepare("UPDATE episodes SET run_by = ? WHERE id = ?").bind(me.runner, id).run();
  // a script that came in has to be read again; when the writers start from nothing, the old one is gone
  if (script && body.script_stays === true) await env.DB.prepare("UPDATE episodes SET script = ? WHERE id = ?").bind(script, id).run();  // lines a person changed on the page: they have read them
  else if (script || (body.stage === "script" && body.status === "running")) await env.DB.prepare("UPDATE episodes SET script = ?, script_ok = 0, memory = '' WHERE id = ?").bind(script, id).run();
  if (body.score !== undefined) await scored(env, id, row.series, body.score);
  // it is not at work any more, so the wish to pause is settled; also one that was pressed while this report came in
  if (row.status !== "running") await env.DB.prepare("UPDATE episodes SET status = CASE status WHEN 'waiting' THEN 'paused' ELSE status END, pause = '' WHERE id = ? AND pause <> '' AND status <> 'running'").bind(id).run();
  if (memory) await env.DB.prepare("UPDATE episodes SET memory = ? WHERE id = ?").bind(memory, id).run();
  if (body.video_key) await env.DB.prepare("UPDATE episodes SET video_key = ? WHERE id = ?").bind(body.video_key, id).run();
  if (Array.isArray(body.facts)) await env.DB.prepare("UPDATE episodes SET facts = ? WHERE id = ?").bind(JSON.stringify(body.facts.slice(0, 12).map((f: any) => ({ fact: String(f?.fact ?? "").slice(0, 500), source: String(f?.source ?? "").slice(0, 600) }))), id).run();
  if (body.resume_taken === true) await env.DB.prepare("UPDATE episodes SET resume = 0, redo = '', fixes = '' WHERE id = ?").bind(id).run();
  return json({ ok: true, status: row.status, rerun: row.rerun });
}

/** What really happened in an episode, from the engine, in the shape the pages and the next writers rely on; null if it isn't that. */
function memoryFrom(x: any): string | null {
  const lists = ["changed", "secrets", "open", "details", "callbacks", "missed"];
  const ok = x && typeof x === "object" && typeof x.happened === "string" && x.happened.trim() && lists.every((k) => x[k] === undefined || (Array.isArray(x[k]) && x[k].every((v: unknown) => typeof v === "string")))
    && (x.knows === undefined || (Array.isArray(x.knows) && x.knows.every((k: any) => typeof k?.who === "string" && typeof k?.what === "string")));
  const text = ok ? JSON.stringify(x) : "";
  return text && text.length <= 20_000 ? text : null;
}

/** POST /api/engine: the engine says it is at work (every minute). */
export async function handleEngineStatus(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/engine") return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any = {};
  try { body = await request.json(); } catch { /* empty is fine */ }
  if (Array.isArray(body?.keys)) await saveKeys(env, me.runner, body.keys);
  if (Array.isArray(body?.usage) && body.usage.length) {
    const source = body.run ? `run:${String(body.run).slice(0, 20)}` : "shows", t = now();
    await env.DB.batch([
      env.DB.prepare("DELETE FROM allowance WHERE person = ? AND source LIKE 'run:%' AND updated_at < ?").bind(me.runner, new Date(Date.now() - 2 * 86_400_000).toISOString()),
      env.DB.prepare("INSERT INTO allowance (person, source, usage, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT(person, source) DO UPDATE SET usage = excluded.usage, updated_at = excluded.updated_at")
        .bind(me.runner, source, JSON.stringify(body.usage.slice(0, 5)), t),
    ]);
  }
  if (ID.test(String(body?.working ?? "")) && !body?.run) await env.DB.batch([
    env.DB.prepare("DELETE FROM allowance WHERE person = ? AND source LIKE 'at:%' AND updated_at < ?").bind(me.runner, new Date(Date.now() - 2 * 86_400_000).toISOString()),
    env.DB.prepare("INSERT INTO allowance (person, source, usage, updated_at) VALUES (?, ?, '[]', ?) ON CONFLICT(person, source) DO UPDATE SET updated_at = excluded.updated_at").bind(me.runner, `at:${body.working}`, now())]);
  const pause = body?.run ? await pauseAsked(env, "videos", Number(body.run)) : ID.test(String(body?.working ?? "")) && await pauseAsked(env, "episodes", body.working);
  const heard = pause ? { ok: true, pause: true } : { ok: true };
  if (me.runner || body?.run) return json(heard); // only the owner's shows cloud says whether it is at work
  await env.DB.prepare("INSERT INTO engine_status (id, seen_at, detail) VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET seen_at = excluded.seen_at, detail = excluded.detail")
    .bind(now(), String(body?.detail ?? "").slice(0, 200)).run();
  return json(heard);
}

const SILENT_AFTER = 5 * 60_000;

/** `button`: the dashboard may start the cloud itself. Without that, the cloud still checks for work on its own timer. */
export interface EngineState { online: boolean; seen: string; cloud: boolean; button: boolean; state: "on" | "idle" | "soon" | "stuck"; signals: Signals }

/** Whether the engine is working. It only runs while there is work, so silence alone is not a problem. */
export async function pcStatus(env: Env): Promise<EngineState> {
  const heard = await signals(env), [st, work] = await env.DB.batch([
    env.DB.prepare("SELECT seen_at, detail FROM engine_status WHERE id = 1"),
    env.DB.prepare(`SELECT MIN(updated_at) AS since FROM (
      SELECT updated_at FROM episodes WHERE run_by = '' AND (status = 'queued' OR (status <> 'paused' AND (rerun = 1 OR resume = 1)) OR (status = 'waiting' AND detail = ?))
      UNION ALL SELECT updated_at FROM shows WHERE run_by = '' AND (status IN ('queued','building')
        OR (status = 'painting' AND detail NOT LIKE 'Waiting for the free%'))
      UNION ALL SELECT season_asked FROM shows WHERE season_by = '' AND season_status = 'wanted' AND status = 'ready')`).bind(RESUMED),
  ]);
  const last = st.results[0] as { seen_at: string; detail: string } | undefined;
  const button = heard.button;
  const base = { signals: heard, seen: last?.seen_at ?? "", cloud: last?.detail === "cloud", button };
  const since = (work.results[0] as { since: string | null } | undefined)?.since ?? "";
  if (base.seen && Date.now() - Date.parse(base.seen) < SILENT_AFTER) return { ...base, online: true, state: "on" };
  return { ...base, online: false, state: !since ? "idle" : Date.now() - Date.parse(since) < (button ? LATE.button : LATE.timer) ? "soon" : "stuck" };
}

/** The state of the engine in one sentence, and the dot beside it. */
export function engineWords(pc: EngineState): { dot: string; text: string } {
  if (pc.state === "on") return { dot: "on", text: "The cloud is working now." };
  if (pc.state === "idle") return { dot: "", text: "The cloud is ready. It starts when there is work." };
  if (pc.state === "soon") return { dot: "wait", text: pc.button ? "Your request is in. The cloud should start soon." : "Your request is saved. The cloud checks for new work by itself every few hours." };
  return { dot: "off", text: `Work has waited over ${pc.button ? "30 minutes" : "12 hours"} and the cloud hasn't started. Your requests are saved.` };
}

interface Spent { person: string; provider?: string; model?: string; today: number; month: number; unknown: number }
/** What each person's paid AIs cost: today (Dhaka time) and this month, from the cost log. Empty until something was charged. */
export async function spendHtml(env: Env): Promise<string> {
  const dhaka = new Date(Date.now() + 6 * 3600_000), day = new Date(Date.UTC(dhaka.getUTCFullYear(), dhaka.getUTCMonth(), dhaka.getUTCDate()) - 6 * 3600_000).toISOString();
  const month = new Date(Date.UTC(dhaka.getUTCFullYear(), dhaka.getUTCMonth(), 1) - 6 * 3600_000).toISOString();
  const rows = (await env.DB.prepare("SELECT person, provider, model, SUM(CASE WHEN at >= ?1 THEN usd ELSE 0 END) AS today, SUM(usd) AS month, SUM(usd IS NULL AND ok = 1) AS unknown FROM ai_log WHERE kind = 'ai' AND at >= ?2 GROUP BY person, provider, model")
    .bind(day, month).all<Spent>()).results.reduce((all: Spent[], r) => {  // added up by person; only an AI that is paid for can have an unknown price
      const sum = all.find((x) => x.person === r.person) ?? { person: r.person, today: 0, month: 0, unknown: 0 };
      if (!all.includes(sum)) all.push(sum);
      sum.today += r.today ?? 0; sum.month += r.month ?? 0;
      if (billed(`${r.provider}:${r.model}`) === "paid") sum.unknown += r.unknown;
      return all;
    }, []).filter((r) => (r.month ?? 0) > 0 || r.unknown > 0);
  if (!rows.length) return "";
  return `<h2>Spent on paid AIs</h2><p class="muted">From the cost of every step in the log. Each person's AIs run on their own keys, so this is what their accounts were charged; see each video's log for the details.</p><div class="grid">${rows.map((r) =>
    `<div class="card"><h3>${esc(runnerName(r.person) || "Owner")}</h3><div class="facts"><div><small>Today</small><br><b>${dollars(r.today ?? 0)}</b></div><div><small>This month</small><br><b>${dollars(r.month ?? 0)}</b></div></div>${r.unknown ? `<p class="muted"><small>${count(r.unknown, "request")} this month had a cost the service didn't say.</small></p>` : ""}</div>`).join("")}</div>`;
}

/** What is left today of each person's free services: their shows and explainers added up, as counted by the engine. */
export async function budgetHtml(env: Env): Promise<string> {
  const [counts, connected] = await env.DB.batch([
    env.DB.prepare("SELECT person, usage FROM allowance ORDER BY updated_at"),
    env.DB.prepare("SELECT name FROM invites WHERE revoked = 0 AND engine_seen <> '' ORDER BY id"),
  ]);
  const rows = counts.results as { person: string; usage: string }[];
  if (!rows.length) return "";
  const people = ["", ...(connected.results as { name: string }[]).map((r) => `invite:${r.name}`)];
  return `<h2>Free allowance today</h2><p class="muted">Counted from the work done here, so it's an estimate.</p><div class="grid">${people.map((person) => {
    const sums = new Map<string, { used: number; limit: number; resets: number }>();
    for (const u of rows.filter((r) => r.person === person).flatMap((r) => JSON.parse(r.usage) as any[])) {
      const limit = Number(u?.limit), resets = Date.parse(u?.resets);
      if (!(limit > 0)) continue;
      const sum = sums.get(String(u.label)) ?? { used: 0, limit, resets: 0 };
      sum.limit = limit;
      if (resets > Date.now()) { sum.used += Math.max(0, Number(u.used) || 0); sum.resets = resets; } // else that day is over
      sums.set(String(u.label), sum);
    }
    const bars = [...sums].map(([label, { used, limit, resets }]) => {
      const back = resets ? ` · fresh at ${new Date(resets + 6 * 3600_000).toISOString().slice(11, 16)}` : "";
      return `<div><small>${esc(label.replace(/^./, (c) => c.toUpperCase()))}</small><br><b>${Math.max(0, limit - used)}</b> of about ${limit} left<br><meter min="0" max="${limit}" value="${Math.min(used, limit)}"></meter><br><small class="muted">${used} used${back}</small></div>`;
    }).join("");
    return `<div class="card"><h3>${esc(runnerName(person) || "Owner")}</h3>${bars ? `<div class="facts">${bars}</div>` : `<p class="muted">Nothing used yet.</p>`}</div>`;
  }).join("")}</div>`;
}

/** SQL for a picture that stands for an episode or show: a Short's cover if there is one, else a painted place or face. */
export const ART = (series: string, episode = ""): string => `COALESCE(${episode ? `(SELECT 's/' || c.n FROM shorts c WHERE c.episode = ${episode} AND c.cover <> '' ORDER BY c.n LIMIT 1), ` : ""}(SELECT m.kind || '/' || m.name FROM show_media m WHERE m.show = ${series} ORDER BY m.kind DESC, m.name LIMIT 1), '')`;
export const artOf = (series: string, art = "", episode = ""): string =>
  !art ? "" : art.startsWith("s/") ? `/episodes/${encodeURIComponent(episode)}/shorts/${art.slice(2)}/cover` : `/projects/${encodeURIComponent(series)}/art/${art}`;

export const STATUS_WORDS: Record<string, string> = {
  queued: "In line", running: "Being made", waiting: "Waiting, carries on by itself", paused: "Paused", script_ready: "Script ready to read", stopped: "Stopped, needs you", failed: "Failed",
  awaiting_approval: "Ready for your approval", approved: "Approved", rejected: "Rejected",
};

/** Parked between two turns of the engine, so nothing is being made at this moment. */
const parked = (e: EpisodeRow): boolean => ["queued", "paused"].includes(e.status) || (e.status === "waiting" && /^(You pressed Resume|Waiting for a free daily|This cloud session|You approved the script)/.test(e.detail));

const pausable = (e: EpisodeRow): boolean => ["queued", "running", "waiting"].includes(e.status);
/** Pause or Resume on an episode's own page, with what it costs. */
function pauseBox(e: EpisodeRow): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  if (e.status === "paused") return `<div class="row">${form(`${base}/resume`, "Resume", "main")}</div>`;
  if (!pausable(e)) return "";
  if (e.pause) return pausing(e.pause);
  const lost = e.status !== "running" ? "" : e.stage === "render" && keptOf(e.parts).stages?.drawing?.end ? "The episode is kept. Only its Shorts start again." : costs("episode", 1 + Math.max(0, STAGES.indexOf(e.stage)));
  return `<div class="row">${form(`${base}/pause`, "Pause")}</div><p class="muted">Pausing lets the next episode in line start. ${lost}</p>`;
}

/** The buttons a run needs right now: approve a finished one, continue or start over a stopped one. */
export function runActions(e: EpisodeRow, onPage = false, silent = false): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const b: string[] = [];
  if (e.status === "awaiting_approval" && !e.resume) {  // one that is made again is watched when it is new
    if (!onPage) b.push(`<a class="btn main" href="${base}">Watch first</a>`);
    b.push(form(`${base}/approve`, "Approve", onPage ? "go" : ""));
    if (onPage) b.push(form(`${base}/reject`, "Reject", "no"));
  }
  if (e.status === "script_ready") {
    b.push(`<a class="btn main" href="${base}/script">Read the script</a>`);
    if (!onPage) b.push(form(`${base}/reject`, "Drop it", "quiet"));
  }
  if (silent && e.status === "running" && !onPage) b.push(form(`${base}/continue`, "Continue", "main"), `<a class="btn" href="${base}#happened">See what happened</a>`);
  if (!onPage && !silent && pausable(e)) b.push(e.pause ? pausing(e.pause) : form(`${base}/pause`, "Pause"));
  if (!onPage && e.status === "paused") b.push(form(`${base}/resume`, "Resume", "main"));
  if (["stopped", "failed"].includes(e.status) && !onPage) {  // its own page has these in "What happened"
    if (!e.resume && editable(e)) b.push(`<a class="btn main" href="${base}/script">Change the script</a>`);
    b.push(e.resume ? `<span class="chip running">Continue asked</span>` : form(`${base}/continue`, "Continue", editable(e) ? "" : "main"));
    b.push(`<a class="btn" href="${base}#happened">See what happened</a>`, form(`${base}/reject`, "Drop it", "quiet"));
  }
  return b.length ? `<div class="row">${b.join("")}</div>` : "";
}

/** The quieter choices on an episode's own page. */
function otherActions(e: EpisodeRow): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  if (parked(e)) return `<div class="row">${form(`${base}/cancel`, "Cancel this episode", "no")}</div>`;
  if (["queued", "running", "waiting"].includes(e.status)) return "";
  if (e.status === "script_ready") return `<div class="row">${form(`${base}/reject`, "Drop this episode", "no")}</div>`;
  if (e.rerun) return `<p><span class="chip running">Start over asked</span></p>`;
  return `<details><summary>Make it again from the start</summary><p class="muted">The same story is voiced and drawn again as a new version. This one stays here.</p>${form(`${base}/rerun`, "Start over")}</details>`;
}

const DOING: Record<string, string> = { script: "The writers are working on the script.", logic: "The script is ready. Checking the story for holes.", voices: "The story holds up. Recording the voices.", render: "The voices are ready. Drawing the video." };
/** What the person needs to do, or what the engine said, in plain words. */
const reason = (e: EpisodeRow): string => plain(e.detail);

/** One sentence for the conversation each time an episode moves. */
function said(e: EpisodeRow): string {
  if (e.status === "running") return DOING[e.stage] ?? "Finishing up.";
  if (e.status === "paused") return "Paused. What is finished so far is kept.";
  if (e.status === "waiting") return `Waiting. ${reason(e)}`;
  if (e.status === "stopped") return `Stopped. ${reason(e)}`;
  if (e.status === "failed") return `Something went wrong. ${reason(e)}`;
  if (e.status === "script_ready") return reason(e) || "The script is ready for you to read.";
  if (e.status === "awaiting_approval") return "It's ready to watch.";
  return e.status === "queued" ? "In line." : `${STATUS_WORDS[e.status] ?? e.status}.`;
}

/** Where an episode is on its road. Null for one that was closed before it was finished. */
export function whereIs(e: EpisodeRow, pc?: EngineState): Where | null {
  const steps = EPISODE_STEPS;
  if (e.stage === "done") return { steps, at: 5, mood: "done", now: e.status === "awaiting_approval" ? "Ready for you to watch." : `${STATUS_WORDS[e.status] ?? e.status}.` };
  if (["approved", "rejected"].includes(e.status)) return null;
  const silent = pc && quiet(e, pc.signals);
  if (e.status === "queued") return silent ? { steps, at: 0, mood: "stop", now: silent.text } : /^The cloud could not get ready/.test(e.detail) ? { steps, at: 0, mood: "wait", now: e.detail } : { steps, at: 0, mood: "wait", now: e.run_by ? `In line for ${runnerName(e.run_by)}'s own keys.` : pc?.online ? "In line. The cloud is working and gets to it next." : "In line. The cloud hasn't started on it yet." };
  const at = 1 + Math.max(0, STAGES.indexOf(e.stage)), m = /scene (\d+) of (\d+)/i.exec(e.detail), part = m ? (Number(m[1]) - 1) / Math.max(1, Number(m[2])) : 0;
  const words = e.status === "paused" ? PAUSED : reason(e), dull = !words || /^(Starting\.|Picked up by)/.test(words);
  if (silent) return { steps, at, part, mood: "stop", now: silent.text };
  return { steps, at, part, mood: e.status === "running" ? (!e.run_by && pc && !pc.online ? "wait" : "go") : ["waiting", "paused", "script_ready"].includes(e.status) ? "wait" : "stop", now: e.status === "running" && dull ? DOING[e.stage] ?? "Being made." : words };
}

/** How things stand, as an answer to a comment. `since`: when this step began. */
async function standing(env: Env, e: EpisodeRow, pc: EngineState, since = ""): Promise<string> {
  const w = whereIs(e, pc), long = since ? ` It has been on this step for ${lasted(Date.now() - Date.parse(since))}.` : "";
  if (e.status === "queued") return `It's in line and hasn't been started. ${await runnerWords(env, e.run_by ?? "") ?? engineWords(pc).text}`;
  if (e.status === "running" && w) return `It's on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now}${long} I can't say exactly when it will be ready.`;
  if (e.status === "paused") return PAUSED;
  if (e.status === "waiting" && w) return `It's waiting on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now}`;
  if (e.status === "script_ready") return "The script is written and waits for you. Read it, change what you like, and approve it. Nothing is voiced before that.";
  if (["stopped", "failed"].includes(e.status)) return e.resume ? "It had stopped. Continue is asked, so the cloud takes it up again at its next run." : `It has stopped and needs you. ${reason(e)} Continue carries on from where it stopped.`;
  if (e.status === "awaiting_approval") return "It's ready. Watch it at the top of this page, then approve or reject it.";
  if (e.status === "approved") {
    const p = await env.DB.prepare("SELECT slot_at, status FROM posts WHERE episode = ? AND n = 0").bind(e.id).first<{ slot_at: string; status: string }>();
    return `It's approved. ${!p ? "It isn't in the publishing queue." : p.status === "failed" ? "Publishing it failed. The Schedule page says why." : p.status === "uploaded" && p.slot_at <= now() ? "It's on YouTube." : /^\d/.test(p.slot_at) ? `It goes public ${when(p.slot_at)}.` : "It is in the publishing queue, without a time yet."}`;
  }
  return "This episode is closed.";
}

const stopOf = (a: Activity): number => a.status === "queued" ? 0 : a.stage === "done" ? 5 : 1 + STAGES.indexOf(a.stage);

/** What can be done with an episode as it is now, as its page offers it. */
export async function episodeWays(env: Env, e: EpisodeRow): Promise<{ goOn: boolean; resume: boolean; pause: boolean; keep: boolean; over: boolean }> {
  const gone = e.status === "running" && Boolean(quiet(e, await signals(env))), stopped = ["stopped", "failed"].includes(e.status);
  return { goOn: (stopped && !e.resume) || gone, resume: e.status === "paused", pause: pausable(e) && !e.pause && !gone, keep: stopped && !e.resume && Boolean(e.video_key), over: stopped && !e.resume && !e.rerun };
}

const chipOf = (e: EpisodeRow, pc?: EngineState): string => {
  const silent = pc && quiet(e, pc.signals);
  return silent ? `<span class="chip stopped">${silent.chip}</span>` : `<span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span>`;
};

/** What an episode is called: the title someone chose or the one written for YouTube, else its working title. */
const titleOf = (e: EpisodeRow): string => e.post_title || e.title || e.id;

/** The road on a card, while there is something to follow. */
function onRoad(e: EpisodeRow, pc?: EngineState): string {
  const w = e.stage === "done" ? null : whereIs(e, pc);
  return w ? roadCard(w) : e.status === "awaiting_approval" ? "" : `<p class="muted">${esc(plain(e.detail))}</p>`;
}

/** One run as a card, with its picture, steps and buttons. */
export function runCard(e: EpisodeRow, pc?: EngineState, extra = ""): string {
  const href = `/episodes/${encodeURIComponent(e.id)}`;
  return `<div class="card vid">${e.stage === "done" ? thumb(href, artOf(e.series, e.art, e.id), `Open ${titleOf(e)}`, true) : ""}<div class="in"><h3><a href="${href}">${esc(titleOf(e))}</a></h3>
    ${e.show_name ? `<small>${esc(e.show_name)}</small>` : ""}<p style="margin:6px 0">${chipOf(e, pc)}</p>${onRoad(e, pc)}${extra}
    ${e.shorts_waiting ? `<p><a href="${href}#shorts">${count(e.shorts_waiting, "Short")} to approve</a></p>` : ""}${runActions(e, false, Boolean(pc && quiet(e, pc.signals)))}</div></div>`;
}

// ---------- owner pages ----------

/** Owner side, called after sign-in. Returns null when the path is not an episodes path. */
export async function handleEpisodePages(request: Request, env: Env, who = ""): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  if (path !== "/episodes" && !path.startsWith("/episodes/")) return null;
  const msg = url.searchParams.get("msg") ?? "";
  if (request.method === "GET" && path === "/episodes") return list(env, msg);
  let m: RegExpExecArray | null;
  if ((m = /^\/episodes\/([^/]+)\/script(\/again)?$/.exec(path))) {
    const id = decodeURIComponent(m[1]);
    if (request.method === "GET" && !m[2]) return scriptPage(env, id, msg);
    if (request.method === "POST") return m[2] ? writeAgain(request, env, id, who) : saveScript(request, env, id, who);
  }
  if ((m = /^\/episodes\/([^/]+)\/scenes$/.exec(path))) return request.method === "POST" ? saveScenes(request, env, decodeURIComponent(m[1]), who) : scenesPage(env, decodeURIComponent(m[1]), msg);
  if (request.method === "GET" && (m = /^\/episodes\/([^/]+)\/kept\/([^/]+\/[^/]+)$/.exec(path)) && ID.test(decodeURIComponent(m[1]))) return (await keptFile(env, decodeURIComponent(m[1]), decodeURIComponent(m[2]))) ?? notFound("/episodes", "See all episodes");
  if (request.method === "GET" && (m = /^\/episodes\/([^/]+)$/.exec(path))) return page(env, decodeURIComponent(m[1]), msg);
  if (request.method === "POST" && (m = /^\/episodes\/([^/]+)\/(approve|reject|rerun|continue|redo|keep|cancel|pause|resume|note|comment|texts)$/.exec(path))) {
    return act(request, env, decodeURIComponent(m[1]), m[2], who);
  }
  return notFound("/episodes", "See all episodes");
}

async function list(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name FROM episodes e ORDER BY updated_at DESC LIMIT 100`).all<EpisodeRow>()).results;
  const pc = await pcStatus(env);
  return frame("Episodes", "/episodes", (rows.length ? `<div class="grid">${rows.map((e) => runCard(e, pc)).join("")}</div>` : `<p class="muted">No episodes yet. <a href="/new">Create the first one</a>.</p>`), { msg });
}

const postTexts = (e: EpisodeRow, base: string): string => `<details id="texts"><summary>Change the title or description</summary><form method="post" action="${base}/texts" class="card">
    <label>Title<input type="text" name="title" required maxlength="100" value="${esc(titleOf(e))}"></label>
    <label>Description<textarea name="description" rows="3" maxlength="4000">${esc(e.post_description ?? "")}</textarea></label>
    <label>Hashtags<input type="text" name="tags" maxlength="300" value="${esc(e.post_tags ?? "")}"></label><button>Save texts</button></form></details>`;

/** Why there is no player on an episode's page. */
function noVideo(e: EpisodeRow): string {
  if (e.stage !== "done") return "";
  const text = e.video_key ? "The full episode is in storage, but it can't play here until the dashboard is connected to that storage."
    : "The full episode hasn't been sent here, so it can't be played yet. It was made before videos were stored in the cloud. Start over makes a new version you can watch here.";
  return `<p class="msg">${text}</p>`;
}

async function page(env: Env, id: string, msg: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return notFound("/episodes", "See all episodes");
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const src = (e.video_key ? await signedUrl(env, e.video_key) : "") || e.video_url;
  const video = src ? `<video controls playsinline preload="metadata" src="${esc(src)}"></video>` : noVideo(e);
  const show = await env.DB.prepare("SELECT name FROM shows WHERE slug = ?").bind(e.series).first<{ name: string }>();
  const pc = await pcStatus(env);
  const [rows, older] = await Promise.all([activityOf(env, `e:${id}`),
    env.DB.prepare("SELECT author, text, created_at FROM episode_comments WHERE episode = ? ORDER BY id").bind(id).all<{ author: string; text: string; created_at: string }>()]);
  const silent = e.status === "running" ? quiet(e, pc.signals) : null, kept = keptOf(e.parts);
  const w = whereIs(e, pc), making = ["queued", "running", "waiting"].includes(e.status), actions = runActions(e, true), shorts = await shortsHtml(env, e.id);
  const nShorts = (await env.DB.prepare("SELECT COUNT(*) AS n FROM shorts WHERE episode = ?").bind(id).first<{ n: number }>())?.n ?? 0;
  const theirs = await runnerWords(env, e.run_by ?? ""), auto = e.status === "awaiting_approval" && (await publishesItself(env, e.series));
  const cloud = theirs ? `<p>${esc(theirs)} <a href="/team">Team</a></p>${pc.button && e.status === "queued" && quiet(e, pc.signals)?.chip === "Not started" ? `<div class="row">${form("/engine/start", "Start the cloud now")}</div>` : ""}` : `<p><span class="live ${engineWords(pc).dot}"></span>${esc(engineWords(pc).text)}</p>${pc.button && !pc.online ? `<div class="row">${form("/engine/start", "Start the cloud now")}</div>` : ""}<p class="muted">You can close this page. The finished video appears on Home.</p>`;
  const conversation = talk(rows, `${base}/comment`, { older: older.results, hint: "Comments teach the writers of the next episodes. Before the writers start, they are added to this episode's idea too." });
  const body = `${live("player", video, e.video_key || e.video_url || e.stage)}
    ${live("head", `<h1${src ? ' style="margin-top:18px"' : ""}>${esc(titleOf(e))}</h1><p>${chipOf(e, pc)} <small>${show ? `${esc(show.name)} · ` : ""}${e.step ? `<a href="/projects/${esc(e.series)}/story">episode ${e.step} of the story</a> · ` : ""}updated ${esc(when(e.updated_at))}, Dhaka time</small></p>`)}
    ${live("where", w && e.stage !== "done" ? panel(w.mood === "stop" && (silent || ["stopped", "failed"].includes(e.status)) ? { ...w, now: `${silent ? "It seems to have stopped" : "It stopped"} at step ${w.at + 1} of ${w.steps.length}: ${w.steps[w.at].name.toLowerCase()}.` } : w, reached(rows, e.created_at, stopOf), `${making && !silent ? cloud : ""}${silent ? "" : pauseBox(e)}`, false) : w ? "" : `<p>${esc(plain(e.detail))}</p>`)}
    ${live("happened-box", happened(e, kept, silent?.text ?? "", editable(e)))}
    ${live("decide", actions ? `<div class="decide">${actions}${e.status === "awaiting_approval" && !e.resume && auto ? `<form method="post" action="${base}/approve"><input type="hidden" name="hold" value="1"><button class="quiet">Approve, don't publish</button></form>` : ""}</div>` : "")}
    ${e.status === "approved" || shorts ? live("publish", await publishPanel(env, e.series, e.id)) : ""}
    ${live("redo", ["awaiting_approval", "approved"].includes(e.status) ? (e.resume ? `<p><span class="chip running">In line to ${esc(inLine(e))}</span></p>` : `${cameOf(kept)}${redoBar(e, kept)}`) : "")}
    ${making && !silent ? conversation : ""}
    ${e.stage === "done" ? await verdictCard(env, e.series, `e:${id}`) : ""}
    ${live("shorts-box", shorts, `${shorts.length}`)}
    ${keptPanel(e, kept, Boolean(silent), { facts: factsCard(e), shorts: nShorts })}
    ${choicesPanel(kept, SHOW_JOBS)}
    ${await stepsPanel(env, `e:${id}`, making && !silent)}
    ${making && !silent ? "" : conversation}
    <h2>About this episode</h2>
    ${e.brief ? `<div class="card"><small>The idea${e.created_by ? `, from ${esc(e.created_by)}` : ""}</small>${live("idea", `<p class="pre">${esc(e.brief)}</p>`)}</div>` : ""}
    ${e.memory ? `<div class="card"><small>What happens, as the next writers are told</small><p>${esc(JSON.parse(e.memory).happened)}</p></div>` : ""}
    ${live("script", `${e.length ? `<p>Length asked for: ${esc(lengthWords(e.length))}</p>` : ""}${e.script ? `<p><a href="${base}/script">${approvedWaiting(e) ? "Read or change the script" : "Read the script"}</a></p>` : ""}`)}
    ${postTexts(e, base)}
    <details><summary>Technical log, for whoever looks into a fault</summary>${live("log", `<pre>${esc(e.log.split("\n").slice(-80).join("\n")) || "(empty)"}</pre>${runLink(e.log)}`)}</details>
    ${live("other", otherActions(e))}`;
  return frame(titleOf(e), "/episodes", body, { msg, heading: false, poll: making || (e.status !== "paused" && (e.resume || e.rerun)) ? 8 : undefined, back: show ? [`/projects/${e.series}`, show.name] : ["/library", "Library"] });
}

/** What an episode is in line for. */
const inLine = (e: EpisodeRow): string => (e.redo === "scenes" ? fixWords(fixesOf(e.fixes)) : redoWords(e.redo || "drawing"));

/** One part of an episode, or single scenes, made again. */
export async function askRedo(env: Env, e: EpisodeRow, what: string, who: string, fixes: Fix[] = []): Promise<Response> {
  const id = e.id, base = `/episodes/${encodeURIComponent(id)}`, t = now(), words = what === "scenes" ? fixWords(fixes) : redoWords(what);
  if (!redoable(e, keptOf(e.parts)).includes(what) || (what === "scenes") !== fixes.length > 0) return redirect(base, "That part can't be made again right now.");
  if (await env.DB.prepare("SELECT 1 FROM posts WHERE episode = ? AND status IN ('uploading','uploaded')").bind(id).first()) return redirect(base, "Part of this episode is already on YouTube, so it can't be changed. Start over makes a new version.");
  // what was approved is about to change: it is watched and approved again, and nothing of it goes out until then. An approved Short keeps
  // its place on the calendar, is held back meanwhile (posts.ts), and loses it only when a different cut of it arrives (shorts.ts)
  const r = await env.DB.prepare("UPDATE episodes SET resume = 1, redo = ?1, fixes = ?2, script_ok = CASE WHEN ?1 = 'check' AND review = 1 THEN 0 ELSE script_ok END, status = CASE status WHEN 'approved' THEN 'awaiting_approval' ELSE status END, run_by = ?3, updated_at = ?4 WHERE id = ?5 AND status = ?6 AND resume = 0")
    .bind(what, fixes.length ? JSON.stringify(fixes) : "", runnerOf(who), t, id, e.status).run();
  if (!r.meta.changes) return redirect(base, "The cloud has started on it already.");
  if (what !== "shorts") await unschedule(env, id, 0);
  const note = fixes.map((f) => ("scene" in f ? `Scene ${f.scene + 1}: ${f.change || "play it in another way"}` : `Line ${f.line + 1}: ${[f.text && `new words "${f.text}"`, f.say || !f.text ? `say it again${f.say ? `, ${f.say}` : ""}` : ""].filter(Boolean).join(", ")}`)).join("\n");
  await env.DB.batch([env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, ?, ?, '', ?, ?)").bind(id, `edit`, e.status, `redo ${what} by ${nameOf(who)}${note ? `: ${note.slice(0, 2000)}` : ""}`, t),
    did(env, `e:${id}`, who, `Asked to ${words}.${note ? `\n${note}` : ""}`, { stage: e.stage, status: "owner", at: t })]);
  return redirect(base, `Asked to ${words}. ${await engineNote(env, who)}`);
}

/** What was looked up on the web about the idea, with where each fact came from. */
function factsCard(e: { research?: number; facts?: string }): string {
  if (!e.research) return "";
  if (!e.facts) return `<p class="muted">The topic is looked up on the web before the script is written. What it finds is shown here.</p>`;
  const facts = JSON.parse(e.facts) as { fact: string; source: string }[];
  if (!facts.length) return `<p class="muted">The web search found nothing to use, so the script came from the idea alone.</p>`;
  const site = (u: string) => (/^https?:\/\//.test(u) && URL.canParse(u) ? ` <a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(new URL(u).hostname.replace(/^www\./, ""))}</a>` : "");
  return `<div class="card"><small>What it looked up</small><ul>${facts.map((f) => `<li>${esc(f.fact)}${site(f.source)}</li>`).join("")}</ul></div>`;
}

async function act(request: Request, env: Env, id: string, action: string, who = ""): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return redirect("/episodes", "That episode is not here.");
  const base = `/episodes/${encodeURIComponent(id)}`;
  const t = now();
  const by = nameOf(who);
  const tell = (text: string) => did(env, `e:${id}`, who, text, { stage: e.stage, status: "owner", at: t });
  const record = (act: string, after: string, note = "") =>
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, ?, ?, ?, ?, ?)")
      .bind(id, act, e.status, after, note ? `${by}: ${note}` : `by ${by}`, t);
  if (action === "comment") {
    const text = await commentText(request);
    if (!text) return redirect(base, "Write something first.");
    await env.DB.prepare("INSERT INTO episode_comments (episode, author, text, created_at) VALUES (?, ?, ?, ?)").bind(id, by, text, t).run();
    await hear(env, e.series, `e:${id}`, who, "comment", text).run();
    // an episode nobody has started can still take the comment in: the writers read the idea when they begin
    let kept = "Noted. It is read before the next episode is written, and can become a rule. It doesn't change this episode.";
    if (e.status === "queued" && e.brief && !isQuestion(text)) {
      const r = await env.DB.prepare("UPDATE episodes SET brief = substr(brief || ?, 1, 4000) WHERE id = ? AND status = 'queued'").bind(`\n\nAlso, from ${by}: ${text}`, id).run();
      if (r.meta.changes) kept = "Added to the idea, so the writers will see it.";
    }
    const steps = reached(await activityOf(env, `e:${id}`), e.created_at, stopOf), pc = await pcStatus(env), w = whereIs(e, pc);
    await respond(env, `e:${id}`, who, text, await standing(env, e, pc, w ? steps.get(w.at) : ""), kept, t);
    return redirect(base, "Comment added.", "#comments");
  }
  if (action === "approve" && e.resume) return redirect(base, "It is about to be made again. Watch the new version, then approve it.");
  if (action === "approve" || action === "reject") {
    const status = action === "approve" ? "approved" : "rejected";
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET status = ?, updated_at = ? WHERE id = ?").bind(status, t, id), record(action, status), tell(status === "approved" ? "Approved." : "Rejected."),
      // a finished episode changes what should come next: ask for fresh ideas for its show. One with a storyline knows what comes next
      env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_by = ? WHERE slug = ? AND season_status = ''").bind(runnerOf(who), e.series)]);
    if (action === "approve") {
      let hold = false;
      try { hold = (await request.formData()).has("hold"); } catch { /* the plain button sends nothing */ }
      const slot = await afterApproval(env, e.series, id, [0], hold);
      // the last one of a story: the writers think of the next
      const more = e.step && (await suggestNext(env, e.series, runnerOf(who))) ? ` That completes this story, so the writers now think of the next one. ${await engineNote(env, who)}` : "";
      return redirect(cameFrom(request, base), `Approved.${slot}${more}`);
    }
    return redirect(cameFrom(request, base), `Rejected.${(await unschedule(env, id, 0)) ? "" : ON_YOUTUBE}`);
  }
  if (action === "cancel") {
    if (!parked(e)) return redirect(base, "It is being made right now, so it can't be cancelled. You can reject it when it is finished.");
    // the WHERE keeps an engine that picked it up a moment ago from being overruled
    const r = await env.DB.prepare("UPDATE episodes SET status = 'rejected', detail = 'Cancelled before it was finished.', rerun = 0, resume = 0, updated_at = ? WHERE id = ? AND status = ? AND updated_at = ?").bind(t, id, e.status, e.updated_at).run();
    if (!r.meta.changes) return redirect(base, "It just started, so it can't be cancelled now.");
    await env.DB.batch([record("reject", "rejected", "cancelled"), tell("Cancelled.")]);
    return redirect(base, "Cancelled.");
  }
  if (action === "pause") {
    if (!pausable(e) || e.pause) return redirect(cameFrom(request, base), e.pause ? "It is pausing already." : "It is not being made, so there is nothing to pause.");
    // in line, or waiting between two turns of the cloud: paused at once, unless the cloud took it up this moment
    const held = e.status !== "running" && (await env.DB.prepare("UPDATE episodes SET status = 'paused', detail = ?, updated_at = ? WHERE id = ? AND status = ? AND updated_at = ?").bind(PAUSED, t, id, e.status, e.updated_at).run()).meta.changes;
    // updated_at stays as it is: it says when the cloud was last heard from
    if (!held && !(await env.DB.prepare("UPDATE episodes SET pause = ? WHERE id = ? AND status = 'running'").bind(t, id).run()).meta.changes) return redirect(base, "It just moved on. Look at where it is now, and press Pause again if you still want to.");
    await env.DB.batch([record("edit", "pause"), tell(held ? "Paused it." : "Asked it to pause.")]);
    return redirect(cameFrom(request, base), held ? "Paused. Press Resume when you want it to go on." : "Pausing. It stops within about a minute and keeps what is finished.");
  }
  if (action === "resume") {
    // one the cloud never took up goes back in line as it was
    const r = await env.DB.prepare("UPDATE episodes SET status = CASE WHEN log = '' THEN 'queued' ELSE 'waiting' END, detail = ?, pause = '', run_by = ?, updated_at = ? WHERE id = ? AND status = 'paused'").bind(RESUMED, runnerOf(who), t, id).run();
    if (!r.meta.changes) return redirect(base, "It is not paused.");
    await env.DB.batch([record("edit", "resume"), tell("Resumed it.")]);
    return redirect(cameFrom(request, base), `Resumed. ${await engineNote(env, who)}`);
  }
  if (action === "texts") {
    let f = new FormData();
    try { f = await request.formData(); } catch { /* handled below */ }
    const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
    if (!get("title", 100)) return redirect(base, "The episode needs a title.");
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET post_title = ?, post_description = ?, post_tags = ?, updated_at = ? WHERE id = ?")
      .bind(get("title", 100), get("description", 4000), get("tags", 300).replace(/[#<>,]/g, " ").replace(/\s+/g, " ").trim(), t, id), record("edit", "texts"), tell("Changed the title or description.")]);
    const up = await env.DB.prepare("SELECT 1 FROM posts WHERE episode = ? AND n = 0 AND status IN ('uploading','uploaded')").bind(id).first();
    return redirect(base, up ? "Saved here. The copy on YouTube keeps its old title: change that one in YouTube Studio." : "Saved.");
  }
  if (action === "note") {
    let note = "";
    try {
      note = String((await request.formData()).get("note") ?? "").slice(0, 4000);
    } catch { /* empty note */ }
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET note = ?, updated_at = ? WHERE id = ?").bind(note, t, id), record("note", "", note), tell("Changed the note.")]);
    return redirect(base, "Note saved.");
  }
  if (action === "continue") {
    // one that went quiet counts as stopped: its page says so, and the cloud would otherwise wait an hour before it looks
    const gone = e.status === "running" && quiet(e, await signals(env));
    if (!gone && !["stopped", "failed"].includes(e.status)) return redirect(base, "It is not stopped, so there is nothing to continue.");
    if (gone) await env.DB.prepare("UPDATE episodes SET status = 'stopped', detail = 'The cloud stopped without saying why.' WHERE id = ? AND status = 'running' AND updated_at = ?").bind(id, e.updated_at).run();
    const mine = editable(e) && scriptOf(e)?.edited && !e.script_ok ? 1 : 0; // lines they saved go into the script
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET resume = 1, redo = '', script_ok = MAX(script_ok, ?), run_by = ?, updated_at = ? WHERE id = ?").bind(mine, runnerOf(who), t, id), record("edit", "continue"), tell("Asked it to continue.")]);
    return redirect(cameFrom(request, base), `Continue asked. ${await engineNote(env, who)}`);
  }
  if (action === "redo") {
    let what = "";
    try { what = String((await request.formData()).get("part") ?? ""); } catch { /* refused below */ }
    return askRedo(env, e, what, who);
  }
  if (action === "keep") {
    const r = await env.DB.prepare("UPDATE episodes SET stage = 'done', status = 'awaiting_approval', detail = 'The earlier version was kept.', resume = 0, redo = '', updated_at = ? WHERE id = ? AND status IN ('stopped','failed') AND video_key <> ''").bind(t, id).run();
    if (!r.meta.changes) return redirect(base, "There is no earlier version to keep.");
    await env.DB.batch([record("edit", "keep"), tell("Kept the earlier version.")]);
    return redirect(base, "The earlier version is back, ready for your approval.");
  }
  // rerun (Start over)
  await env.DB.batch([env.DB.prepare("UPDATE episodes SET rerun = 1, run_by = ?, updated_at = ? WHERE id = ?").bind(runnerOf(who), t, id), record("edit", "rerun"), tell("Asked for a new version.")]);
  return redirect(base, `Start over asked. ${await engineNote(env, who)}`);
}

/** Start the cloud now: this person's episodes that went quiet go on too, instead of waiting until the cloud gives them up. */
export async function wakeQuiet(env: Env, who: string): Promise<number> {
  const heard = await signals(env), rows = (await env.DB.prepare("SELECT id, status, detail, run_by, updated_at FROM episodes WHERE status = 'running' AND run_by = ?").bind(runnerOf(who)).all<EpisodeRow>()).results.filter((e) => quiet(e, heard));
  for (const e of rows) await env.DB.batch([env.DB.prepare("UPDATE episodes SET status = 'stopped', detail = 'The cloud stopped without saying why.', resume = 1 WHERE id = ? AND status = 'running' AND updated_at = ?").bind(e.id, e.updated_at),
    did(env, `e:${e.id}`, who, "Asked it to continue.", { status: "owner" })]);
  return rows.length;
}

/** Starts the cloud engine if it is connected, and says when the work just asked for will begin. */
export async function engineNote(env: Env, who = ""): Promise<string> {
  const theirs = await runnerWords(env, runnerOf(who)), pc = await pcStatus(env);
  // a cloud run may be about to end, so it is asked again; only one copy per person runs at a time and nothing is done twice
  if (!theirs && pc.online && !pc.cloud) return "It starts within a minute.";
  const started = (await startShowsEngine(env))?.message ?? "The cloud picks it up at its next check, which can take 4 to 13 hours.";
  return theirs ? `${started} ${theirs}` : started;
}
