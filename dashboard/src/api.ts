import { noteStatement } from "./activity";
import { requireEngine } from "./auth";
import { engineImprovement, engineImprovementReport } from "./improve";
import { whereTopic } from "./pages";
import { Env, getSettings, now, setSetting } from "./db";
import { due, engineSubjects, lookFor } from "./subjects";

const json = (data: unknown, status = 200): Response =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const bad = (message: string): Response => json({ error: message }, 400);

const TOPIC_STATUS = ["proposed", "approved", "rejected", "making", "made", "failed"];
const VIDEO_STATUS = ["making", "paused", "needs_attention", "awaiting_approval", "approved", "rejected", "published"];
const REPLY_STATUS = ["none", "drafted", "approved", "rejected", "posting", "posted", "failed"];
const RUN_STATUS = ["started", "ok", "failed"];
const STUCK_RUN = "Run stopped before it finished (timed out or cancelled).";
const STUCK_ISSUE = { check: "run", detail: STUCK_RUN };
// The engine may only move a reply forward; it must never undo what the owner decided on the pages.
const REPLY_MOVES = ["drafted>approved", "approved>posting", "posting>posted", "posting>failed", "approved>approved"];

const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : d);
const num = (v: unknown, d = 0): number => (typeof v === "number" && Number.isFinite(v) ? v : d);
const parseList = (s: string): unknown[] => {
  try {
    const v = JSON.parse(s);
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
};

export async function handleApi(request: Request, env: Env): Promise<Response> {
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  const url = new URL(request.url);
  const path = url.pathname;
  if (request.method === "GET" && path === "/api/state") {
    await sweepStuck(env);
    return state(env);
  }
  if (request.method === "GET" && path === "/api/due") return due(env, url.searchParams.get("slot") ?? "", url.searchParams.get("fixes") === "1");
  let im: RegExpExecArray | null;
  if (request.method === "GET" && (im = /^\/api\/improve\/(\d+)$/.exec(path))) return engineImprovement(env, Number(im[1]));
  if (request.method === "GET" && (im = /^\/api\/videos\/(\d+)$/.exec(path))) return videoSoFar(env, Number(im[1]));
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any;
  try {
    body = await request.json();
  } catch {
    return bad("body must be JSON");
  }
  if (body === null || typeof body !== "object" || Array.isArray(body)) return bad("body must be an object");

  let m: RegExpExecArray | null;
  if (path === "/api/topics") return addTopics(env, body);
  if ((m = /^\/api\/topics\/(\d+)$/.exec(path))) return setTopic(env, Number(m[1]), body);
  if (path === "/api/videos") return newVideo(env, body);
  if ((m = /^\/api\/videos\/(\d+)$/.exec(path))) return updateVideo(env, Number(m[1]), body);
  if (path === "/api/comments") return addComments(env, body);
  if ((m = /^\/api\/comments\/([^/]+)$/.exec(path))) return setComment(env, decodeURIComponent(m[1]), body);
  if (path === "/api/settings") return settings(env, body);
  if ((m = /^\/api\/runs\/([^/]+)$/.exec(path))) return setRun(env, decodeURIComponent(m[1]), body);
  if ((m = /^\/api\/improve\/(\d+)$/.exec(path))) return engineImprovementReport(env, Number(m[1]), body);
  return json({ error: "not found" }, 404);
}

async function state(env: Env): Promise<Response> {
  const settings = await getSettings(env);
  const db = env.DB;
  const cutoff = new Date(Date.now() - 30 * 86400_000).toISOString();
  const today = now().slice(0, 10), look = lookFor(settings);
  const [topics, videos, replies, known, posted, decisions] = await db.batch([
    db
      // an approved topic is made whatever subject is chosen now: the subject only steers new suggestions. One asked for by
      // someone who was removed since is in line like any other
      .prepare("SELECT t.*, (make_now_by LIKE 'invite:%' AND NOT EXISTS (SELECT 1 FROM invites i WHERE 'invite:' || i.name = make_now_by AND i.revoked = 0)) AS asker_gone FROM topics t WHERE status = 'approved' OR (status = 'proposed' AND profile IN (SELECT value FROM json_each(?))) ORDER BY priority DESC, score DESC, id")
      .bind(JSON.stringify(look)),
    db.prepare("SELECT id, youtube_url FROM videos WHERE youtube_url != '' AND updated_at >= ?").bind(cutoff),
    db.prepare(
      `SELECT id, video_id, category, text, reply_status,
        CASE WHEN reply != '' THEN reply ELSE draft END AS reply
       FROM comments WHERE reply_status IN ('approved','drafted') ORDER BY published_at`,
    ),
    db.prepare("SELECT id FROM comments"),
    db.prepare("SELECT COUNT(*) AS n FROM comments WHERE posted_at LIKE ?").bind(`${today}%`),
    // only the explainers' own: the engine learns its video rules from these, and decisions on show episodes would crowd them out
    db.prepare("SELECT * FROM decisions WHERE kind IN ('video','topic','reply') ORDER BY id DESC LIMIT 50"),
  ]);
  return json({
    settings,
    look_for: look,
    subjects: await engineSubjects(env),
    topics: (topics.results as any[]).map(({ asker_gone, ...t }) => (asker_gone ? { ...t, make_now_by: null } : t)),
    videos: videos.results,
    replies: replies.results,
    known_comment_ids: (known.results as { id: string }[]).map((r) => r.id),
    replies_posted_today: (posted.results[0] as { n: number }).n,
    decisions: decisions.results,
  });
}

async function addTopics(env: Env, body: any): Promise<Response> {
  if (!Array.isArray(body.topics)) return bad("topics must be a list");
  const stmts = [];
  for (const t of body.topics) {
    const profile = str(t?.profile).trim();
    const title = str(t?.title).trim();
    if (!profile || !title) continue;
    stmts.push(
      env.DB.prepare(
        "INSERT OR IGNORE INTO topics (profile, title, source, detail, score, created_at) VALUES (?, ?, ?, ?, ?, ?)",
      ).bind(profile, title, str(t.source, "manual"), str(t.detail), num(t.score), now()),
    );
  }
  const results = stmts.length ? await env.DB.batch(stmts) : [];
  return json({ added: results.reduce((n, r) => n + (r.meta.changes ?? 0), 0) });
}

async function setTopic(env: Env, id: number, body: any): Promise<Response> {
  const status = str(body.status);
  if (!TOPIC_STATUS.includes(status)) return bad("unknown status");
  const res =
    typeof body.note === "string"
      ? await env.DB.prepare("UPDATE topics SET status = ?, note = ? WHERE id = ?").bind(status, body.note, id).run()
      : await env.DB.prepare("UPDATE topics SET status = ? WHERE id = ?").bind(status, id).run();
  return res.meta.changes ? json({ ok: true }) : json({ error: "not found" }, 404);
}

/** Marks videos stuck in `making` and runs stuck in `started` as failed, after longer than GitHub lets a job run (5 hours). */
async function sweepStuck(env: Env): Promise<void> {
  const stamp = now();
  const cutoff = new Date(Date.now() - 5.5 * 3600_000).toISOString();
  const stuck = await env.DB.prepare("SELECT id, topic_id, issues FROM videos WHERE status = 'making' AND updated_at < ?")
    .bind(cutoff)
    .all<{ id: number; topic_id: number; issues: string }>();
  const stmts = stuck.results.flatMap((v) => [
    env.DB.prepare("UPDATE videos SET status = 'needs_attention', issues = ?, updated_at = ? WHERE id = ?").bind(
      JSON.stringify([...parseList(v.issues), STUCK_ISSUE]),
      stamp,
      v.id,
    ),
    env.DB.prepare("UPDATE topics SET status = 'failed' WHERE id = ?").bind(v.topic_id),
    noteStatement(env, `t:${v.topic_id}`, "step", "It stopped before it was finished.", { status: "failed" }),
  ]);
  stmts.push(
    env.DB.prepare("UPDATE runs SET status = 'failed', detail = ?, last_end = ? WHERE status = 'started' AND last_start < ?").bind(
      STUCK_RUN,
      stamp,
      cutoff,
    ),
  );
  await env.DB.batch(stmts);
}

async function newVideo(env: Env, body: any): Promise<Response> {
  const topicId = num(body.topic_id, NaN);
  const profile = str(body.profile).trim();
  if (!Number.isInteger(topicId) || !profile) return bad("topic_id and profile are required");
  const stamp = now();
  await sweepStuck(env);
  if (body.continue !== undefined) {  // Continue or Redo the voice: the same video goes on, and keeps what it has until something new replaces it
    const res = await env.DB.prepare("UPDATE videos SET status = 'making', issues = '[]', updated_at = ? WHERE id = ? AND topic_id = ? AND status IN ('needs_attention','awaiting_approval','making','paused')")
      .bind(stamp, num(body.continue, -1), topicId).run();
    if (!res.meta.changes) {  // approved or closed since: nothing to make, and it must not be picked up again
      await env.DB.prepare("UPDATE topics SET status = 'made', make_now_by = NULL, resume = '' WHERE id = ? AND resume <> ''").bind(topicId).run();
      return json({ error: "nothing to go on with" }, 409);
    }
    await env.DB.prepare("UPDATE topics SET status = 'making', make_now_by = NULL, resume = '' WHERE id = ?").bind(topicId).run();
    return json({ id: num(body.continue) });
  }
  const insert = await env.DB.prepare(
    "INSERT INTO videos (topic_id, profile, created_at, updated_at) VALUES (?, ?, ?, ?)",
  )
    .bind(topicId, profile, stamp, stamp)
    .run();
  await env.DB.prepare("UPDATE topics SET status = 'making', make_now_by = NULL, resume = '' WHERE id = ?").bind(topicId).run();
  return json({ id: insert.meta.last_row_id });
}

/** What there is of a video, for an engine that goes on with it. */
async function videoSoFar(env: Env, id: number): Promise<Response> {
  const v = await env.DB.prepare("SELECT status, script, metadata, parts FROM videos WHERE id = ?").bind(id).first<Record<string, string>>();
  const read = (s: string) => { try { return JSON.parse(s) ?? {}; } catch { return {}; } };
  return v ? json({ status: v.status, script: read(v.script), metadata: read(v.metadata), parts: read(v.parts) }) : json({ error: "not found" }, 404);
}

async function updateVideo(env: Env, id: number, body: any): Promise<Response> {
  const row = await env.DB.prepare("SELECT topic_id, status, issues, metadata, files FROM videos WHERE id = ?").bind(id).first<{ topic_id: number; status: string; issues: string; metadata: string; files: string }>();
  if (!row) return json({ error: "not found" }, 404);
  const sets: string[] = [];
  const vals: unknown[] = [];
  const put = (col: string, v: unknown) => {
    sets.push(`${col} = ?`);
    vals.push(v);
  };
  if (typeof body.slug === "string") put("slug", body.slug);
  for (const col of ["issues", "files"]) if (body[col] !== undefined) put(col, JSON.stringify(body[col]));
  for (const col of ["metadata", "script", "parts"]) if (body[col] !== undefined) put(col, JSON.stringify(body[col]));
  if (body.ai_calls !== undefined) put("ai_calls", Math.trunc(num(body.ai_calls)));
  if (body.minutes !== undefined) put("minutes", num(body.minutes));
  if (body.status !== undefined) {
    let status = str(body.status);
    if (!VIDEO_STATUS.includes(status)) return bad("unknown status");
    const issues = body.issues !== undefined ? (Array.isArray(body.issues) ? body.issues : [1]) : parseList(row.issues);
    if (status === "awaiting_approval" && issues.length === 0 && (await getSettings(env)).video_approval === "off") {
      status = "approved";
    }
    put("status", status);
    if (status !== "making") put("pause", ""); // it ended, so there is nothing left to pause
    if (status === "paused") await env.DB.prepare("UPDATE topics SET status = 'paused' WHERE id = ? AND status = 'making'").bind(row.topic_id).run();
  }
  put("updated_at", now());
  await env.DB.prepare(`UPDATE videos SET ${sets.join(", ")} WHERE id = ?`).bind(...vals, id).run();
  // the conversation on the explainer's page gets a line when it reaches a new step, and one when it ends
  const step = (progress: unknown) => whereTopic("making", str(progress)), ended = body.status !== undefined && body.status !== row.status;
  let before: any = {};
  try { before = JSON.parse(row.metadata) ?? {}; } catch { /* nothing yet */ }
  const to = body.metadata?.progress ? step(body.metadata.progress) : null;
  if (ended && body.status !== "making") await noteStatement(env, `t:${row.topic_id}`, "step", body.status === "paused" ? "Paused. What is finished so far is kept." : body.status === "needs_attention" ? (Array.isArray(body.files) ? body.files : parseList(row.files)).some((f: any) => f?.key && /\.mp4$/.test(f.file ?? "")) ? "The video is made, but something needs a look before you approve it." : "It stopped before the video was finished. Its page says why, and how to go on." : "It's ready to watch.", { stage: "5", status: body.status }).run();
  else if (to && (!before.progress || step(before.progress).at !== to.at)) await noteStatement(env, `t:${row.topic_id}`, "step", to.now, { stage: String(to.at), status: "making" }).run();
  return json({ ok: true });
}

async function addComments(env: Env, body: any): Promise<Response> {
  if (!Array.isArray(body.comments)) return bad("comments must be a list");
  const stamp = now();
  const stmts = [];
  for (const c of body.comments) {
    const id = str(c?.id);
    if (!id) continue;
    const draft = str(c.draft);
    stmts.push(
      env.DB.prepare(
        `INSERT OR IGNORE INTO comments (id, video_id, author, text, likes, published_at, category, draft, reply_status, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(
        id,
        Math.trunc(num(c.video_id)),
        str(c.author),
        str(c.text),
        Math.trunc(num(c.likes)),
        str(c.published_at, stamp),
        str(c.category),
        draft,
        draft ? "drafted" : "none",
        stamp,
      ),
    );
  }
  const results = stmts.length ? await env.DB.batch(stmts) : [];
  return json({ added: results.reduce((n, r) => n + (r.meta.changes ?? 0), 0) });
}

async function setComment(env: Env, id: string, body: any): Promise<Response> {
  const status = str(body.reply_status);
  if (!REPLY_STATUS.includes(status)) return bad("unknown reply_status");
  const current = await env.DB.prepare("SELECT reply_status FROM comments WHERE id = ?").bind(id).first<{ reply_status: string }>();
  if (!current) return json({ error: "not found" }, 404);
  if (!REPLY_MOVES.includes(`${current.reply_status}>${status}`)) return json({ error: "conflict" }, 409);
  const stamp = now();
  const sets = ["reply_status = ?", "updated_at = ?"];
  const vals: unknown[] = [status, stamp];
  if (typeof body.reply === "string" && body.reply !== "") {
    sets.push("reply = ?");
    vals.push(body.reply);
  }
  if (status === "posted") {
    sets.push("posted_at = ?");
    vals.push(stamp);
  }
  const res = await env.DB.prepare(`UPDATE comments SET ${sets.join(", ")} WHERE id = ? AND reply_status = ?`)
    .bind(...vals, id, current.reply_status)
    .run();
  if (res.meta.changes && ["posted", "failed"].includes(status)) await noteStatement(env, `r:${id}`, "step", status === "posted" ? "Posted the reply on YouTube." : "The reply could not be posted.", { status }).run();
  return res.meta.changes ? json({ ok: true }) : json({ error: "conflict" }, 409);
}

async function settings(env: Env, body: any): Promise<Response> {
  // A leaked engine token must not be able to turn approvals off: only learned_notes is accepted.
  if (body.key !== "learned_notes" || typeof body.value !== "string") return bad("only learned_notes can be set");
  await setSetting(env, "learned_notes", body.value);
  return json({ ok: true });
}

async function setRun(env: Env, job: string, body: any): Promise<Response> {
  const status = str(body.status);
  if (!RUN_STATUS.includes(status)) return bad("unknown status");
  const stamp = now();
  const detail = str(body.detail);
  if (status === "started") {
    await env.DB.prepare(
      `INSERT INTO runs (job, last_start, status, detail) VALUES (?, ?, ?, ?)
       ON CONFLICT(job) DO UPDATE SET last_start = excluded.last_start, status = excluded.status, detail = excluded.detail`,
    )
      .bind(job, stamp, status, detail)
      .run();
  } else {
    await env.DB.prepare(
      `INSERT INTO runs (job, last_start, last_end, status, detail) VALUES (?, ?, ?, ?, ?)
       ON CONFLICT(job) DO UPDATE SET last_end = excluded.last_end, status = excluded.status, detail = excluded.detail`,
    )
      .bind(job, stamp, stamp, status, detail)
      .run();
    await noteStatement(env, `j:${job}`, "step", detail || (status === "ok" ? "Finished." : "It didn't work."), { status }).run();
  }
  return json({ ok: true });
}
