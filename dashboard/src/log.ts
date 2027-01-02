// The full log of a video: what every AI was asked, what it answered, how long it took, when another one took over and why.
// The engine sends the entries (src/autopilot/trace.py) with keys already taken out. Everyone who signs in can read them.
import { lasted } from "./activity";
import { aiName, aiTabs, billed } from "./ais";
import { Env, now } from "./db";
import { when } from "./posts";
import { requireRunner } from "./runners";
import { count, esc, live, notFound, page } from "./ui";
import { plain, stepName, taskDoes, taskName, whyFailed } from "./words";

const KINDS = ["ai", "switch", "note", "work", "step"];
const REF = /^[est]:[A-Za-z0-9._-]{1,80}$/;
const LONG = 62_000, SHOWN = 600;
export const KEEP_DAYS = 90; // the long texts (question, answer, error) are cleared after this; the line itself stays
const LINE = "id, ref, at, kind, step, task, provider, model, was, seconds, ok, note, kept, usd, estimated, CASE WHEN ok = 0 THEN substr(error, 1, 400) ELSE '' END AS error";

export interface LogRow { id: number; ref: string; at: string; kind: string; step: string; task: string; provider: string; model: string; was: string; seconds: number | null; ok: number | null; note: string; kept: number; usd?: number | null; estimated?: number | null; error?: string; asked?: string; answered?: string }

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });

/** Engine side: POST /api/log {ref, entries}. An entry sent again (or finished after it was shown as running) replaces itself. */
export async function handleLogApi(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/log" || request.method !== "POST") return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  let body: any;
  try { body = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  const ref = body?.ref, list = body?.entries;
  if (typeof ref !== "string" || !REF.test(ref) || !Array.isArray(list) || !list.length || list.length > 50) return json({ error: "bad log" }, 400);
  if (me.runner) {
    const id = ref.slice(2), theirs = ref[0] === "e" ? env.DB.prepare("SELECT 1 FROM episodes WHERE id = ?1 AND run_by = ?2") : ref[0] === "s" ? env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?1 AND (run_by = ?2 OR ideas_by = ?2)") : null;
    const theirs2 = theirs ?? (ref[0] === "t" ? env.DB.prepare(
      // an explainer is theirs when they asked for it, or when they are improving its video's shots right now
      "SELECT 1 FROM topics WHERE id = ?1 AND asked_by = ?2 UNION SELECT 1 FROM videos WHERE topic_id = ?1 AND CASE WHEN json_valid(improve) THEN json_extract(improve, '$.by') = ?2 COLLATE NOCASE AND json_extract(improve, '$.status') IN ('asked', 'running') END") : null);
    if (!theirs2 || !(await theirs2.bind(id, me.runner).first())) return json({ error: "someone else's work" }, 403);
  }
  const s = (v: unknown, n: number): string => (typeof v === "string" ? v.slice(0, n) : ""), sql = [];
  for (const e of list) {
    if (!e || typeof e !== "object" || !KINDS.includes(e.kind) || !/^[\w-]{8,64}$/.test(String(e.uid ?? "")) || Number.isNaN(Date.parse(e.at))) return json({ error: "bad entry" }, 400);
    const usd = typeof e.usd === "number" && Number.isFinite(e.usd) && e.usd >= 0 && e.usd < 10_000 ? e.usd : null;
    const used = e.used && typeof e.used === "object" ? JSON.stringify(Object.fromEntries(Object.entries(e.used).filter(([k, v]) => /^\w{1,20}$/.test(k) && typeof v === "number" && Number.isFinite(v)).slice(0, 8))) : "";
    sql.push(env.DB.prepare(`INSERT INTO ai_log (uid, ref, at, kind, step, task, provider, model, was, seconds, ok, note, error, asked, answered, usd, estimated, used, person) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
      ON CONFLICT(uid) DO UPDATE SET seconds = excluded.seconds, ok = excluded.ok, error = excluded.error, asked = excluded.asked, answered = excluded.answered, usd = excluded.usd, estimated = excluded.estimated, used = excluded.used WHERE excluded.ok IS NOT NULL AND ai_log.ref = excluded.ref`)
      .bind(e.uid, ref, new Date(Date.parse(e.at)).toISOString(), e.kind, s(e.step, 200), s(e.task, 200), s(e.provider, 40), s(e.model, 100), s(e.was, 140),
        typeof e.seconds === "number" && Number.isFinite(e.seconds) ? e.seconds : null, typeof e.ok === "boolean" ? Number(e.ok) : null, s(e.note, 2000), s(e.error, 8000), s(e.asked, LONG), s(e.answered, LONG),
        usd, typeof e.estimated === "boolean" ? Number(e.estimated) : null, used, me.runner));
  }
  sql.push(env.DB.prepare("UPDATE ai_log SET asked = '', answered = '', error = '', kept = 0 WHERE kept = 1 AND at < ?").bind(new Date(Date.now() - KEEP_DAYS * 86_400_000).toISOString()));
  await env.DB.batch(sql);
  return json({ ok: true });
}

/** Dollars as people read them: cents to four places when tiny, so a call that cost a fraction of a cent still shows. */
export const dollars = (usd: number): string => usd === 0 ? "free" : usd < 0.1 ? `$${usd.toFixed(4).replace(/0+$/, "")}` : `$${usd.toFixed(2)}`;
const priced = (r: LogRow): string => r.kind !== "ai" || r.ok !== 1 ? "" : !r.usd && billed(`${r.provider}:${r.model}`) !== "paid" ? "" : r.usd === null || r.usd === undefined ? ", cost not known" : `, ${dollars(r.usd)}${r.estimated && r.usd > 0 ? " (estimate)" : ""}`;
const took = (s: number | null): string => s === null ? "" : s < 1 ? "under a second" : s < 90 ? `${Math.round(s)} s` : lasted(s * 1000);
const of = (r: LogRow): string => aiName(`${r.provider}:${r.model}`);
const clock = (at: string): string => new Date(Date.parse(at) + 6 * 3600_000).toISOString().slice(11, 16);
/** An AI that never reported back: its machine was stopped. Claude may take 15 minutes for one answer, so half an hour is surely lost. */
const lost = (r: LogRow): boolean => r.ok === null && Date.now() - Date.parse(r.at) > 30 * 60_000;

function words(r: LogRow): { title: string; line: string; state: string; mark: string } {
  if (r.kind === "switch") return { title: `${of(r)} took over`, line: `${aiName(r.was)} was doing "${taskName(r.task)}", but ${r.note || "it failed"}.`, state: "Switched", mark: "switch" };
  if (r.kind === "note") return { title: plain(r.note), line: taskName(r.task), state: "", mark: r.ok === 0 ? "bad" : "" };
  const state = r.ok === 1 ? "Worked" : r.ok === 0 ? "Failed" : lost(r) ? "Never finished" : "Working now";
  const why = r.ok === 0 ? whyFailed(r.error ?? "") : "";
  return { title: taskName(r.task) || "A step", line: `${r.kind === "work" ? "Done by the computer, no AI" : of(r)}${r.seconds === null ? "" : `, ${took(r.seconds)}`}${priced(r)}${why ? `. It failed because ${why}.` : ""}`, state, mark: r.ok === 1 ? "ok" : r.ok === 0 || lost(r) ? "bad" : "now" };
}

function row(r: LogRow): string {
  if (r.kind === "step") return `<li class="head">${esc(stepName(r.task))}</li>`;
  const w = words(r);
  return `<li><a href="/log/entry/${r.id}"><time>${clock(r.at)}</time><span class="dot ${w.mark}"></span><span class="what"><b>${esc(w.title)}</b>${w.line ? `<small>${esc(w.line)}</small>` : ""}</span>${w.state && w.mark !== "ok" && w.mark !== "switch" ? `<em class="${w.mark}">${w.state}</em>` : ""}</a></li>`;
}
const MANY = 6;
/** The steps in order. The same small job done many times (a picture for every sentence) is one line that opens to all of them. */
function rows(list: LogRow[]): string {
  const same = (r: LogRow) => (r.kind === "ai" || r.kind === "work" ? r.task : ""), n = new Map<string, LogRow[]>(), shown = new Set<string>();
  for (const r of list) if (same(r)) n.set(r.task, [...(n.get(r.task) ?? []), r]);
  return `<ol class="log">${list.map((r) => {
    const all = same(r) ? n.get(r.task)! : [];
    if (all.length <= MANY) return row(r);
    if (shown.has(r.task)) return "";
    shown.add(r.task);
    const bad = all.filter((x) => x.ok === 0).length;
    return `<li><details data-many="${esc(r.task)}"><summary>${esc(taskName(r.task))}, ${all.length} times${bad ? ` <small class="bad">${bad} failed</small>` : ""}</summary><ol class="log">${all.map(row).join("")}</ol></details></li>`;
  }).join("")}</ol>`;
}

const fetchLog = async (env: Env, ref: string, n: number, since = ""): Promise<LogRow[]> =>
  (await env.DB.prepare(`SELECT ${LINE} FROM ai_log WHERE ref = ? AND at >= ? ORDER BY at DESC, id DESC LIMIT ?`).bind(ref, since, n).all<LogRow>()).results.reverse();

/** Who did how much, in one line for each AI. */
async function tally(env: Env, ref: string, since = "", refused = false): Promise<string> {
  const list = (await env.DB.prepare("SELECT kind, provider, model, COUNT(*) AS n, SUM(ok = 0) AS bad, SUM(seconds) AS secs, SUM(usd) AS usd, SUM(ok = 1 AND usd IS NULL) AS unknown, MAX(estimated) AS est FROM ai_log WHERE ref = ? AND at >= ? AND kind IN ('ai','switch') GROUP BY kind, provider, model ORDER BY n DESC").bind(ref, since).all<any>()).results;
  const ais = list.filter((r) => r.kind === "ai"), switches = list.filter((r) => r.kind === "switch").reduce((n, r) => n + r.n, 0);
  if (!ais.length) return "";
  const kind = (r: any) => billed(`${r.provider}:${r.model}`), total = ais.reduce((n, r) => n + (r.usd ?? 0), 0), unknown = ais.reduce((n, r) => n + (kind(r) === "paid" ? r.unknown ?? 0 : 0), 0), bad = ais.reduce((n, r) => n + (r.bad ?? 0), 0), est = ais.some((r) => r.est && r.usd);
  const money = (r: any) => r.usd ? `, ${dollars(r.usd)}` : kind(r) === "free" ? ", free" : kind(r) === "plan" ? ", on the Claude plan" : r.unknown ? ", cost not known" : "";
  const head = `<p class="cost"><b>${total ? `${dollars(total)} so far` : unknown ? "No price known yet" : "No extra cost"}</b>${est ? " (some of it estimated from the price list)" : ""}${unknown ? `. ${count(unknown, "request")} with a cost the service didn't say` : ""}.</p>${refused ? `<p class="bad">A key was refused, so that AI can't work for you until it is replaced. <a href="/team">Fix the key</a></p>` : bad ? `<p class="muted">A few failed tries are normal: free AIs are often busy, and then it tries again or another one takes over.</p>` : ""}`;
  return `${head}<ul class="tally">${ais.map((r) => `<li><b>${esc(aiName(`${r.provider}:${r.model}`))}</b> ${count(r.n, "request")}, ${took(r.secs ?? 0)}${money(r)}${r.bad ? `, <span class="bad">${r.bad} failed</span>` : ""}</li>`).join("")}</ul>${switches ? `<p>Another AI had to take over ${switches === 1 ? "once" : `${switches} times`}.</p>` : ""}`;
}

/** The steps, each folded to one line that says how much was done in it and what failed. `day` keeps the folds of two days apart. */
function folds(list: LogRow[], ref: string, day = ""): string {
  const groups: { name: string; rows: LogRow[] }[] = [];
  for (const r of list) {
    const name = r.kind === "step" ? r.task : r.step || (ref[0] === "t" ? groups.at(-1)?.name : r.kind === "note" ? "" : r.task) || "Getting ready", last = groups.find((g) => g.name === name);
    const g = last ?? { name, rows: [] };
    if (!last) groups.push(g);
    if (r.kind !== "step") g.rows.push(r);
  }
  const fold = (g: { name: string; rows: LogRow[] }) => {
    const bad = g.rows.filter((r) => r.ok === 0).length, over = g.rows.filter((r) => r.kind === "switch").length;
    const note = [count(g.rows.length, "step"), bad ? `<span class="bad">${bad} failed</span>` : "", over ? `another AI took over ${over === 1 ? "once" : `${over} times`}` : ""].filter(Boolean).join(", ");
    return g.rows.length ? `<details data-step="${esc(day + g.name)}"><summary>${esc(stepName(g.name))} <small>${note}</small></summary>${rows(g.rows)}</details>` : "";
  };
  return groups.map(fold).join("");
}
const refused = (list: LogRow[]): boolean => list.some((r) => r.kind === "ai" && r.ok === 0 && whyFailed(r.error ?? "") === "its key was refused");
const nothing = (ref: string): string => ref[0] === "s" ? "Nothing yet for the show itself. Every episode keeps its own log on its own page." : "Nothing was written down for this one. It stopped before its first step, or it was made before this log existed.";

/** The log of a piece of work on its own page. `since`: when this attempt began. */
export async function stepsPanel(env: Env, ref: string, making: boolean, since = ""): Promise<string> {
  const list = await fetchLog(env, ref, SHOWN, since), sum = await tally(env, ref, since, refused(list)), steps = folds(list, ref);
  if (!steps && !making) return `<h2 id="log">Who did what</h2><p class="muted">${nothing(ref)}</p>`;
  return `<h2 id="log">Who did what</h2>${live("ailog", steps ? `<div class="card fold">${sum}${steps}<a class="btn" href="/log/${esc(ref)}">Open the whole log</a></div>` : `<p class="muted">Nothing yet. Every step shows here as it happens, with the AI that did it.</p>`)}`;
}

/** The name and page of the work an entry belongs to, and whether it is still being made. */
async function workOf(env: Env, ref: string): Promise<{ title: string; href: string; busy: boolean } | null> {
  const id = ref.slice(2);
  if (ref[0] === "e") {
    const e = await env.DB.prepare("SELECT title, status FROM episodes WHERE id = ?").bind(id).first<any>();
    return e && { title: e.title || id, href: `/episodes/${encodeURIComponent(id)}`, busy: ["queued", "running", "waiting"].includes(e.status) };
  }
  if (ref[0] === "s") {
    const s = await env.DB.prepare("SELECT name, status, ideas_wanted, season_status FROM shows WHERE slug = ?").bind(id).first<any>();
    return s && { title: s.name, href: `/projects/${encodeURIComponent(id)}`, busy: ["queued", "building", "painting"].includes(s.status) || Boolean(s.ideas_wanted) || s.season_status === "wanted" };
  }
  const t = await env.DB.prepare("SELECT title, status FROM topics WHERE id = ?").bind(Number(id) || 0).first<any>();
  return t && { title: t.title, href: `/topics/${id}`, busy: t.status === "making" };
}

export async function handleLog(request: Request, env: Env): Promise<Response | null> {
  const path = decodeURIComponent(new URL(request.url).pathname);
  if (request.method !== "GET" || (path !== "/log" && !path.startsWith("/log/"))) return null;
  if (path === "/log") return recent(env);
  const one = /^\/log\/entry\/(\d+)$/.exec(path);
  if (one) return entry(env, Number(one[1]));
  const ref = path.slice(5), work = REF.test(ref) ? await workOf(env, ref) : null;
  if (!work) return notFound("/log", "See what the AIs did");
  const list = await fetchLog(env, ref, SHOWN), sum = await tally(env, ref, "", refused(list));
  return page("The whole log", "/library", `<p class="lead">${esc(work.title)}</p>${live("ailog", list.length ? `${sum ? `<div class="card">${sum}</div>` : ""}${list.length === SHOWN ? `<p class="muted">Only the latest ${SHOWN} steps are shown.</p>` : ""}<p class="muted">Tap a step to open it, then tap a line to see what was asked and answered. Times are Dhaka time.</p><div class="card fold">${days(list, ref)}</div>` : `<p class="muted">${nothing(ref)}</p>`)}`,
    { poll: work.busy ? 8 : undefined, back: [work.href, "Back to it"] });
}

/** The steps with a heading for each day. */
function days(list: LogRow[], ref: string): string {
  const day = (r: LogRow) => new Date(Date.parse(r.at) + 6 * 3600_000).toISOString().slice(0, 10), out: string[] = [];
  let from = 0;
  for (let i = 1; i <= list.length; i++) if (i === list.length || day(list[i]) !== day(list[from])) {
    out.push(`<h3>${new Date(`${day(list[from])}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" })}</h3>${folds(list.slice(from, i), ref, day(list[from]))}`);
    from = i;
  }
  return out.join("");
}

/** The latest of everything, one card for each video. */
async function recent(env: Env): Promise<Response> {
  const refs = (await env.DB.prepare("SELECT ref, MAX(at) AS at, SUM(kind = 'ai') AS n, SUM(kind = 'ai' AND ok = 0) AS bad, SUM(kind = 'switch') AS switched FROM (SELECT ref, at, kind, ok FROM ai_log ORDER BY at DESC LIMIT 3000) GROUP BY ref ORDER BY at DESC LIMIT 30").all<any>()).results;
  const cards = await Promise.all(refs.map(async (r) => {
    const w = await workOf(env, r.ref);
    return w ? `<div class="item"><div class="body"><a class="t" href="/log/${esc(r.ref)}">${esc(w.title)}</a><br><small>${{ e: "Episode", s: "Show", t: "Explainer" }[r.ref[0] as string]} · ${count(r.n, "AI request")}${r.bad ? `, ${r.bad} ${r.bad === 1 ? "failed try" : "failed tries"}` : ""}${r.switched ? `, another AI took over ${r.switched === 1 ? "once" : `${r.switched} times`}` : ""}<br>Last step ${esc(when(r.at))}</small></div></div>` : "";
  }));
  return page("AIs", "/ais", `${aiTabs("/log")}<p class="lead">Every step of every video, and the AI that did it.</p>${live("recent", cards.join("") ? `<div class="list">${cards.join("")}</div>` : `<p class="muted">Nothing yet. The log starts with the next video that is made.</p>`)}`, { poll: 30 });
}

async function entry(env: Env, id: number): Promise<Response> {
  const r = await env.DB.prepare("SELECT * FROM ai_log WHERE id = ?").bind(id).first<LogRow>();
  const work = r && (await workOf(env, r.ref));
  if (!r || !work) return notFound("/log", "See what the AIs did");
  const w = words(r), near = await env.DB.batch<{ id: number }>([
    env.DB.prepare("SELECT id FROM ai_log WHERE ref = ?1 AND kind <> 'step' AND (at < ?2 OR (at = ?2 AND id < ?3)) ORDER BY at DESC, id DESC LIMIT 1").bind(r.ref, r.at, r.id),
    env.DB.prepare("SELECT id FROM ai_log WHERE ref = ?1 AND kind <> 'step' AND (at > ?2 OR (at = ?2 AND id > ?3)) ORDER BY at, id LIMIT 1").bind(r.ref, r.at, r.id)]);
  const [prev, next] = near.map((n) => n.results[0]?.id), box = (title: string, text = "") => (text ? `<h2>${title}</h2><pre class="full">${esc(pretty(text))}</pre>` : "");
  const gone = !r.kept ? `<p class="muted">The full text is kept for ${KEEP_DAYS} days, so it is gone for this step.</p>` : "";
  return page(w.title, "/ais", `<p><span class="chip ${w.mark === "bad" ? "failed" : w.mark === "now" ? "running" : ""}">${w.state || "Note"}</span></p>${w.line ? `<p>${esc(w.line)}</p>` : ""}
    ${taskDoes(r.task) ? `<p>${esc(taskDoes(r.task))}</p>` : ""}<p class="muted">${esc(work.title)}, ${esc(when(r.at))}, Dhaka time${r.step ? `. Step: ${esc(stepName(r.step))}` : ""}</p>${gone}
    ${box(r.kind === "ai" && r.ok === 0 ? "The exact message" : "Details", r.error)}${box("What it answered", r.answered)}${r.asked ? `<details><summary>What it was asked, word for word</summary><pre class="full">${esc(pretty(r.asked))}</pre></details>` : ""}
    <div class="row">${prev ? `<a class="btn" href="/log/entry/${prev}">‹ Step before</a>` : ""}${next ? `<a class="btn" href="/log/entry/${next}">Step after ›</a>` : ""}</div>`,
    { poll: r.kind === "ai" && r.ok === null && !lost(r) ? 8 : undefined, back: [`/log/${r.ref}`, "The whole log"] });
}

/** An answer in JSON is spread over lines, so a person can read it. */
function pretty(text: string): string {
  if (!/^\s*[[{]/.test(text)) return text;
  try { return JSON.stringify(JSON.parse(text), null, 2); } catch { return text; }
}
