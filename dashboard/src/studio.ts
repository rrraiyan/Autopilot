// The front of the dashboard: Home (what needs you, what is being made, what goes out next), Create (start an episode or
// an explainer in one step) and Library (everything made). Explainer data and actions are Raiyan's, reused as they are.
import { Activity, did, roadCard } from "./activity";
import { Env, decide, getSettings, now } from "./db";
import { ART, artOf, budgetHtml, spendHtml, engineNote, EpisodeRow, engineWords, pcStatus, runCard, STATUS_WORDS, wakeQuiet } from "./episodes";
import { makeNow, startShowsEngine } from "./github";
import { attention, JOBS, nextTopic, sel, startTopic, VIDEO_WORDS, videoTitle, whereTopic } from "./pages";
import { pausing } from "./pause";
import { comingPosts, when } from "./posts";
import { runnerOf } from "./runners";
import { BAD_LENGTH, lengthField, lengthOf, lengthWords, reviewField, usualLength } from "./length";
import { showWhere } from "./shows";
import { nextWords } from "./series";
import { nextStep, startStep } from "./story";
import { ASKED, quiet, quietExplainer, signals } from "./signal";
import { subjects } from "./subjects";
import { icon } from "./theme";
import { by, cameFrom, count, esc, form, live, page, redirect, thumb } from "./ui";
import { plain } from "./words";

export async function handleStudio(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const msg = url.searchParams.get("msg") ?? "";
  if (url.pathname === "/" && request.method === "GET") return home(env, msg);
  if (url.pathname === "/activity" && request.method === "GET") return activityPage(env, url.searchParams.get("line") ?? "", Number(url.searchParams.get("page")));
  if (url.pathname === "/library" && request.method === "GET") return library(env, msg);
  if (url.pathname === "/new" && request.method === "GET") return newPage(env, msg, url.searchParams.get("kind") ?? "story", url.searchParams.get("show") ?? "", url.searchParams.get("how") ?? "");
  if (url.pathname === "/new" && request.method === "POST") return start(request, env, who);
  if (url.pathname === "/engine/start" && request.method === "POST") {
    const woken = await wakeQuiet(env, who), started = await startShowsEngine(env), result = started?.message ?? "The cloud can't be started from here yet. It checks for new work by itself every few hours.";
    await did(env, "c:", who, `Asked the cloud to start now. ${result}`, started?.ok === false ? { status: "failed" } : {}).run();
    return redirect(cameFrom(request, "/"), `${result}${woken ? ` ${count(woken, "episode")} that had gone quiet ${woken === 1 ? "goes" : "go"} on.` : ""}`);
  }
  return null;
}

/** What can be chosen for one episode; what is left out is as the show's settings say. */
export interface Choices { length?: string; review?: boolean }

/** A new episode of a show, queued for the writers' room. `research`: its topic is looked up on the web first. `step`: which step of
 *  the show's storyline it is. Returns its id. */
export async function queueEpisode(env: Env, show: string, brief: string, who: string, o: Choices & { research?: boolean; said?: string; step?: number } = {}): Promise<string> {
  const author = by(who);
  const d = new Date();
  const stamp = d.toISOString().slice(2, 19).replace(/[-:T]/g, "").replace(/^(\d{6})(\d{6})$/, "$1-$2");
  const id = `s${stamp}-${crypto.getRandomValues(new Uint8Array(2)).reduce((a, b) => a + b.toString(16).padStart(2, "0"), "")}`;
  const t = now();
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO episodes (id, series, title, stage, status, detail, brief, created_by, run_by, research, step, length, review, created_at, updated_at)
       VALUES (?, ?, ?, 'script', 'queued', 'Waiting for the writers'' room.', ?, ?, ?, ?, ?,
         COALESCE(?, (SELECT length FROM shows WHERE slug = ?), ''), COALESCE(?, (SELECT review FROM shows WHERE slug = ?), 0), ?, ?)`)
      .bind(id, show, brief.split("\n")[0].slice(0, 80), brief, author, runnerOf(who), o.research ? 1 : 0, o.step ?? 0, o.length ?? null, show, o.review === undefined ? null : Number(o.review), show, t, t),
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, 'note', '', 'queued', ?, ?)")
      .bind(id, `started by ${author}`, t),
    did(env, `e:${id}`, who, o.said ?? "Episode started. It's in line for the cloud.", { stage: "script", status: "queued", at: t }),
  ]);
  return id;
}

/** The oldest idea waiting for a show, started as an episode; null when there is none. */
export async function startIdea(env: Env, show: string, who: string, extra = "", o: Choices & { said?: string } = {}): Promise<string | null> {
  const i = await env.DB.prepare("SELECT id, title, pitch FROM show_ideas WHERE show = ? AND status = 'new' ORDER BY id LIMIT 1").bind(show).first<{ id: number; title: string; pitch: string }>();
  if (!i) return null;
  // taken first, so two runs asking at once can't both start it
  if (!(await env.DB.prepare("UPDATE show_ideas SET status = 'used' WHERE id = ? AND status = 'new'").bind(i.id).run()).meta.changes) return null;
  return queueEpisode(env, show, `${i.title}\n${i.pitch}${extra}`, who, o);
}

/** Asks the AI for ideas for a show, the first of which becomes an episode with these choices. False when the show isn't known here. */
export const askAndStart = async (env: Env, show: string, who: string, o: Choices = {}): Promise<boolean> =>
  Boolean((await env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_by = ?1, start_first = ?1, start_with = ?3 WHERE slug = ?2").bind(runnerOf(who), show, JSON.stringify(o)).run()).meta.changes);

// ---------- Create ----------

const HOW: [string, string][] = [["auto", "Automatic: the AI picks"], ["custom", "Custom: I decide"]];
const howField = (how: string, label: string) => `<label>${label}${sel("how", HOW, how === "custom" ? "custom" : "auto")}</label>`;
const storyFields = (length: string, review: string) => `<label class="tick"><input type="checkbox" name="research" value="1" checked>Look it up on the web first</label>
    <p class="muted">For something real, like a trending topic: the AI reads what is going on and writes the episode from it, in your show's own characters.</p>
    <label>Who is in it? <small>empty: the AI picks</small><input type="text" name="cast" maxlength="200" placeholder="Abbu and Rafi"></label>
    <label>Mood or style <small>empty: as the show usually is</small><input type="text" name="mood" maxlength="200" placeholder="Warmer than usual, with a twist at the end"></label>
    ${lengthField("", length)}${reviewField("", review)}`;
/** The next episode of one show, on the show's own page. `beside`: a one-off next to its storyline, so there is always an idea. */
export const nextEpisode = (s: { slug: string; length?: string; review?: number }, beside = false): string => beside ? `<form method="post" action="/new" class="card"><input type="hidden" name="kind" value="story"><input type="hidden" name="show" value="${esc(s.slug)}"><input type="hidden" name="how" value="custom">
    <label style="margin-top:0">Your idea or topic<textarea name="brief" rows="3" maxlength="2000" required placeholder="Eid morning, and nobody can find the keys"></textarea></label>${storyFields(`As usual: ${lengthWords(s.length || usualLength(s.slug))}`, `As usual: ${s.review ? "yes" : "no"}`)}<button>Start the one-off</button></form>` : `<form method="post" action="/new" class="card"><input type="hidden" name="kind" value="story"><input type="hidden" name="show" value="${esc(s.slug)}">
    ${howField("auto", "What should it be about?").replace("<label>", '<label style="margin-top:0">')}<p class="muted ifauto">The AI takes the first idea below, or thinks of a new one.</p>
    <div class="ifcustom"><label>Your idea or topic <small>empty: the AI picks</small><textarea name="brief" rows="3" maxlength="2000" placeholder="A trending topic, or what happens in this one"></textarea></label>${storyFields(`As usual: ${lengthWords(s.length || usualLength(s.slug))}`, `As usual: ${s.review ? "yes" : "no"}`)}</div><button class="big">Start episode</button></form>`;

const explainersOf = (env: Env) => env.DB.prepare(`SELECT t.id, t.title, t.status, v.id AS video, v.updated_at, v.pause, t.resume, CASE WHEN json_valid(v.metadata) THEN json_extract(v.metadata, '$.progress') END AS progress, ${ASKED} AS asked FROM topics t LEFT JOIN videos v ON v.id = (SELECT MAX(id) FROM videos WHERE topic_id = t.id AND status IN ('making','paused')) WHERE t.status = 'making' OR t.status = 'paused' OR (t.status = 'approved' AND t.priority > 0) ORDER BY t.status = 'making' DESC, t.status = 'paused', t.priority DESC LIMIT 12`);
const ideasOf = (env: Env) => env.DB.prepare("SELECT i.id, i.show, i.title, i.pitch, s.name FROM show_ideas i JOIN shows s ON s.slug = i.show WHERE i.status = 'new' AND s.status = 'ready' ORDER BY i.id DESC LIMIT 6");
const ideaCards = (rows: any[]) => `<div class="grid">${rows.map((i) => `<div class="card"><h3>${esc(i.title)}</h3><small>${esc(i.name)}</small><p>${esc(i.pitch)}</p>
  <div class="row">${form(`/projects/${i.show}/ideas/${i.id}/start`, "Make this one", "main")}${form(`/projects/${i.show}/ideas/${i.id}/dismiss`, "Not this one", "quiet")}</div></div>`).join("")}</div>`;

async function newPage(env: Env, msg: string, kind: string, show: string, how: string): Promise<Response> {
  const { options, name } = await subjects(env);
  const [found, ideas] = await env.DB.batch([
    env.DB.prepare(`SELECT s.slug, s.name, s.genre, ${ART("s.slug")} AS art FROM shows s WHERE s.status = 'ready' AND s.kind = 'series' ORDER BY s.updated_at DESC`),
    ideasOf(env),
  ]);
  const shows = found.results as any[];
  if (!shows.length) shows.push({ slug: "bangla-comedy", name: "Bangla comedy", genre: "comedy", art: "" });
  const picked = shows.some((x) => x.slug === show) ? show : shows[0].slug;
  const opt = (k: string, title: string, line: string) => `<label><input type="radio" name="kind" value="${k}"${(kind === "explainer") === (k === "explainer") ? " checked" : ""}><div class="opt"><div class="tx"><b>${title}</b>${line}</div></div></label>`;
  const choices = shows.map((x) => `<label><input type="radio" name="show" value="${esc(x.slug)}"${x.slug === picked ? " checked" : ""}><div class="opt"><div class="thumb">${x.art ? `<img src="${esc(artOf(x.slug, x.art))}" alt="">` : icon("shows")}</div><div class="tx"><b>${esc(x.name)}</b></div></div></label>`).join("");
  return page("Create", "/new", `<p class="lead">Let the AI pick, or decide for yourself. The cloud writes it, voices it and draws it, then you watch it here before anything is posted.</p>
    <form method="post" action="/new">
    <div class="pick">${opt("story", "Episode", "A new story for one of your shows")}${opt("explainer", "Explainer", "One topic, researched and explained")}</div>
    <div class="foryarn"><h2>Which show?</h2><div class="pick three">${choices}</div><a class="btn" href="/projects/new">New show</a></div>
    ${howField(how, "Who decides what it's about?")}
    <p class="muted ifauto"><span class="foryarn">The next step of the show's story. A show without a story gets its next idea, or a new one.</span><span class="forfact">The AI takes the first topic lined up, or its best suggestion.</span></p>
    <div class="ifcustom"><p class="muted">Fill in what you care about. The AI decides whatever you leave empty.</p>
    <label><span class="foryarn">Your idea or topic</span><span class="forfact">What should it explain? <small>Topic on the first line, any notes or links below.</small></span>
    <textarea name="brief" rows="4" maxlength="2000" placeholder="A trending topic, or a sentence or two"></textarea></label>
    <div class="foryarn">${storyFields("As the show usually is", "As the show's settings say")}</div>
    <div class="forfact"><label>Subject${sel("subject", [["", `The usual one: ${name((await getSettings(env)).active_profile)}`], ...options], "")}</label><p><a href="/subjects">Add your own subject</a></p>
    <label>Who it's for <small>empty: as the subject says</small><input type="text" name="audience" maxlength="200" placeholder="Children, beginners, football fans"></label>
    <label>Style <small>empty: as the subject says</small><input type="text" name="style" maxlength="200" placeholder="Calm and serious"></label></div></div>
    <button class="big"><span class="foryarn">Start episode</span><span class="forfact">Start explainer</span></button></form>
    <p class="muted"><a href="/ais">Choose which AI does each step</a></p>
    ${ideas.results.length ? `<h2>Or pick an episode idea</h2>${ideaCards(ideas.results as any[])}` : ""}`, { msg });
}

async function start(request: Request, env: Env, who: string): Promise<Response> {
  let f: FormData;
  try {
    f = await request.formData();
  } catch {
    return redirect("/new", "That did not send. Try again.");
  }
  const kind = String(f.get("kind") ?? "");
  const get = (k: string, n = 200) => String(f.get(k) ?? "").trim().slice(0, n);
  const how = get("how"), brief = how === "auto" ? "" : get("brief", 2000);
  const extra = (...lines: [string, string][]) => (how === "custom" ? lines.filter(([k]) => get(k)).map(([k, label]) => `${label}: ${get(k)}`) : []).join("\n");
  if (!brief && !how) return redirect(`/new?kind=${encodeURIComponent(kind)}`, "Write the idea first.");
  if (kind === "sitcom" || kind === "story") {
    const show = String(f.get("show") ?? "bangla-comedy");
    const known = show === "bangla-comedy" || (await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ? AND status = 'ready' AND kind = 'series'").bind(show).first());
    if (!known) return redirect("/new", "That show is not ready yet.");
    const more = extra(["cast", "Who is in it"], ["mood", "Mood or style"]), tail = more && `\n\n${more}`;
    const length = how === "custom" ? lengthOf(f) : "", asked = how === "custom" ? get("review") : "";
    if (length === null) return redirect(`/new?show=${encodeURIComponent(show)}&how=custom`, BAD_LENGTH);
    const choices: Choices = { ...(length ? { length } : {}), ...(asked ? { review: asked === "1" } : {}) };
    const next = brief ? null : await nextStep(env, show); // a show with a storyline goes on with it
    if (next) {
      const made = await startStep(env, show, who, choices, tail);
      return made ? redirect(`/episodes/${made}`, `Episode added. ${await engineNote(env, who)}`) : redirect(("wait" in next && next.href) || `/projects/${show}`, "wait" in next ? next.wait : nextWords(next));
    }
    const id = brief ? await queueEpisode(env, show, brief + tail, who, { ...choices, research: get("research") === "1" }) : await startIdea(env, show, who, tail, choices);
    if (id) return redirect(`/episodes/${id}`, `Episode added. ${await engineNote(env, who)}`);
    if (tail) return redirect(`/new?show=${encodeURIComponent(show)}&how=custom`, "There is no idea waiting for this show, so write one too, or choose Automatic.");
    if (!(await askAndStart(env, show, who, choices))) return redirect(`/new?show=${encodeURIComponent(show)}&how=custom`, "There is no idea waiting for this show yet. Write one here.");
    await did(env, `s:${show}`, who, "Asked for an episode. The AI thinks of ideas first.").run();
    return redirect(`/projects/${show}`, `The AI is thinking of ideas, and the first one becomes the episode. ${await engineNote(env, who)}`);
  }
  if (kind === "explainer") {
    const picked = how === "auto" ? "" : get("subject"), note = extra(["audience", "Audience"], ["style", "Style"]);
    if (picked && !(await subjects(env)).options.some(([s]) => s === picked)) return redirect("/new?kind=explainer&how=custom", "Pick a subject from the list.");
    if (!brief) {
      const t = await nextTopic(env, picked);
      return t ? redirect(`/topics/${t.id}`, await startTopic(env, t, who, note)) : redirect("/new?kind=explainer&how=custom", "No topic is waiting. Write one here, or approve a suggestion under Ideas.");
    }
    const [first, ...rest] = brief.split("\n");
    const title = first.trim().slice(0, 200);
    const settings = await getSettings(env), subject = picked || settings.active_profile;
    const res = await env.DB.prepare(
      `INSERT OR IGNORE INTO topics (profile, title, source, detail, status, priority, created_at)
       VALUES (?, ?, 'manual', ?, 'approved', (SELECT COALESCE(MAX(priority), 0) + 1 FROM topics), ?)`,
    ).bind(subject, title, rest.join("\n").trim(), now()).run();
    if (!res.meta.changes) {
      const there = await env.DB.prepare("SELECT id FROM topics WHERE profile = ? AND title = ? COLLATE NOCASE").bind(subject, title).first<{ id: number }>();
      return redirect(`/topics/${there?.id}`, "You already have this one. Here is how it stands.");
    }
    const id = Number(res.meta.last_row_id);
    await env.DB.prepare("UPDATE topics SET asked_by = ?, note = ? WHERE id = ?").bind(runnerOf(who), note, id).run();
    await decide(env, "topic", String(id), "approve", "", title, `started from New by ${by(who)}`);
    const result = await makeNow(env, settings.github_ref, id, who);
    await did(env, `t:${id}`, who, result.ok ? "Explainer started." : "Asked to make this one now.").run();
    return redirect(`/topics/${id}`, result.ok ? "Explainer started." : `Explainer saved, first in line. ${result.message}`);
  }
  return redirect("/new", "Pick Episode or Explainer.");
}

// ---------- Home ----------

const explainerButton = (t: any): string => t.status === "making" ? (!t.video ? "" : t.pause ? pausing(t.pause) : `<div class="row">${form(`/videos/${t.video}/pause`, "Pause")}</div>`)
  : t.status === "paused" ? `<div class="row">${form(t.video ? `/videos/${t.video}/continue` : `/topics/${t.id}/now`, "Resume", "main")}</div>`
  : `<div class="row">${t.resume ? (t.video ? form(`/videos/${t.video}/stay`, "Pause") : "") : form(`/topics/${t.id}/pause`, "Pause")}</div>`;

async function home(env: Env, msg: string): Promise<Response> {
  const since = new Date(Date.now() - 30 * 86_400_000).toISOString();
  const [mine, running, making, ideas, building, tally, plans] = await env.DB.batch([
    env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name, (SELECT COUNT(*) FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE status IN ('awaiting_approval','script_ready','stopped','failed') OR (status IN ('approved','rejected') AND EXISTS (SELECT 1 FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval')) ORDER BY CASE status WHEN 'awaiting_approval' THEN 0 ELSE 1 END, updated_at DESC`),
    env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name FROM episodes e WHERE status IN ('queued','running','waiting','paused') ORDER BY updated_at DESC`),
    explainersOf(env),
    ideasOf(env),
    env.DB.prepare("SELECT slug, name, status, detail, run_by, updated_at FROM shows WHERE kind = 'series' AND status <> 'ready' ORDER BY updated_at DESC"),
    env.DB.prepare(`SELECT (SELECT COUNT(*) FROM posts WHERE status IN ('scheduled','uploading') OR (status = 'uploaded' AND slot_at > ?1)) AS planned,
      (SELECT COUNT(*) FROM posts WHERE status = 'uploaded' AND slot_at <= ?1 AND slot_at > ?2) + (SELECT COUNT(*) FROM videos v WHERE status = 'published' AND updated_at > ?2 AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.episode = 'explainer-' || v.id)) AS posted`).bind(now(), since),
    env.DB.prepare("SELECT slug, name, season, season_status, season_error FROM shows WHERE season_status IN ('draft','failed') ORDER BY season_asked DESC"),
  ]);
  const [pc, explainers, posts] = await Promise.all([pcStatus(env), attention(env), comingPosts(env)]);
  const isStuck = (e: EpisodeRow) => ["stopped", "failed"].includes(e.status);
  const waiting = mine.results as unknown as EpisodeRow[];
  const isScript = (e: EpisodeRow) => e.status === "script_ready", scripts = waiting.filter(isScript);
  const review = waiting.filter((e) => !isStuck(e) && !isScript(e)), stuck = waiting.filter(isStuck);
  // what has gone quiet moves from "Being made" to "Needs a hand"
  const chip = (cls: string, words: string) => `<p style="margin:6px 0"><span class="chip ${cls}">${words}</span></p>`;
  const cards = [
    ...(running.results as unknown as EpisodeRow[]).map((e) => ({ silent: quiet(e, pc.signals), failed: false, at: e.status === "running" ? "on" : e.status === "paused" ? "paused" : "line", html: runCard(e, pc) })),
    ...(making.results as any[]).map((t) => {
      const silent = quietExplainer(t, pc.signals), on = t.status === "making", held = t.status === "paused", at = on ? "on" : held ? "paused" : "line";
      return { silent, failed: false, at, html: `<div class="card"><h3><a href="${t.video ? `/videos/${t.video}` : `/topics/${t.id}`}">${esc(t.title)}</a></h3><small>Explainer</small>${silent ? chip("stopped", silent.chip) : chip(on ? "running" : "", on ? "Being made" : held ? "Paused" : "In line")}${roadCard(whereTopic(t.status, t.progress, silent))}${silent ? "" : explainerButton(t)}</div>` };
    }),
    ...(building.results as any[]).map((x) => {
      const silent = quiet(x, pc.signals), failed = x.status === "failed";
      return { silent, failed, at: x.status === "queued" ? "line" : "on", html: `<div class="card"><h3><a href="/projects/${esc(x.slug)}">${esc(x.name)}</a></h3><small>New show</small>${silent ? chip("stopped", silent.chip) : chip(failed ? "failed" : "running", failed ? "Failed" : "Being set up")}${roadCard(showWhere(x, pc))}</div>` };
    }),
  ];
  const moving = cards.filter((c) => !c.silent), silentCards = cards.filter((c) => c.silent).map((c) => c.html).join("");
  const nReview = review.length + explainers.toReview, nMaking = moving.filter((c) => !c.failed && c.at !== "paused").length;
  const { planned, posted } = tally.results[0] as { planned: number; posted: number };

  const plan = (x: any) => `<div class="card"><h3><a href="/projects/${esc(x.slug)}">${esc(x.name)}</a></h3>${x.season_status === "draft" ? `<p><b>${esc(JSON.parse(x.season).title)}.</b> ${esc(JSON.parse(x.season).question)}</p><div class="row"><a class="btn main" href="/projects/${esc(x.slug)}">Read the story</a></div>` : `${chip("failed", "Failed")}<p>The story could not be planned. ${esc(x.season_error)}</p>`}</div>`;
  const plansOf = (status: string) => (plans.results as any[]).filter((x) => x.season_status === status), drafts = plansOf("draft"), unplanned = plansOf("failed").map(plan).join("");

  const title = nReview ? `${count(nReview, "video")} ready to watch` : scripts.length ? `${count(scripts.length, "script")} to read` : drafts.length ? `${count(drafts.length, "story", "stories")} to read` : nMaking ? `${count(nMaking, "thing")} in the making` : "What shall we make next?";
  const s = engineWords(pc);
  const cta = nReview ? `<a class="btn" href="#review">Review ${nReview === 1 ? "it" : "them"}</a> <a class="btn alt" href="/new">Create</a>` : scripts.length ? `<a class="btn" href="${scripts.length === 1 ? `/episodes/${encodeURIComponent(scripts[0].id)}/script` : "#scripts"}">Read ${scripts.length === 1 ? "it" : "them"}</a> <a class="btn alt" href="/new">Create</a>` : drafts.length ? `<a class="btn" href="${drafts.length === 1 ? `/projects/${esc(drafts[0].slug)}` : "#plans"}">Read ${drafts.length === 1 ? "it" : "them"}</a> <a class="btn alt" href="/new">Create</a>` : `<a class="btn" href="/new">Create a video</a>`;
  const hero = `<section class="hero"><h1>${title}</h1><p><span class="live ${s.dot}"></span>${esc(s.text)}</p><div class="row">${cta}${["stuck", "soon"].includes(pc.state) && pc.button ? `<form method="post" action="/engine/start"><button class="btn alt">Start the cloud now</button></form>` : ""}</div></section>
    <div class="flow"><a href="#making"><b>${nMaking}</b>Being made</a><a href="#${nReview || !scripts.length ? "review" : "scripts"}"${nReview + scripts.length ? ' class="hot"' : ""}><b>${nReview + scripts.length}</b>To review</a><a href="/calendar"><b>${planned}</b>Scheduled</a><a href="/results"><b>${posted}</b>Posted, 30 days</a></div>`;

  const these = (at: string) => moving.filter((c) => c.at === at), making2 = these("on").map((c) => c.html).join("");
  const more = (at: string, title: string, line: string) => { const own = these(at); return own.length ? `<details data-k="${at}" open><summary><b>${title}</b> <small>${own.length}</small></summary><p class="muted">${line}</p>${grid(own.map((c) => c.html).join(""))}</details>` : ""; };
  const grid = (x: string) => `<div class="grid">${x}</div>`;
  return page("Home", "/", `${live("top", hero)}
    ${live("work", `${drafts.length ? `<h2 id="plans">Stories waiting for your yes</h2>${grid(drafts.map(plan).join(""))}` : ""}${scripts.length ? `<h2 id="scripts">Scripts to read</h2>${grid(scripts.map((e) => runCard(e, pc)).join(""))}` : ""}<h2 id="review">To review</h2>${review.length || explainers.review ? grid(review.map((e) => runCard(e, pc)).join("") + explainers.review) : `<p class="muted">Nothing waiting for approval. Finished videos land here for you to watch.</p>`}
    ${stuck.length || silentCards || unplanned || explainers.problems ? `<h2>Needs a hand</h2>${grid(stuck.map((e) => runCard(e, pc)).join("") + silentCards + unplanned + explainers.problems)}` : ""}
    <h2 id="making">Being made</h2>${making2 ? grid(making2) : `<p class="muted">Nothing is being made right now.</p>`}
    ${more("line", "Waiting", "One explainer and one episode are made side by side for each person. Two of the same kind go one after the other, so pause the one being made to let the next one start.")}
    ${more("paused", "Paused", "These stay as they are until you press Resume.")}`)}
    ${ideas.results.length ? `<h2>Ideas ready to make</h2>${ideaCards((ideas.results as any[]).slice(0, 3))}` : ""}
    <h2>Going out next</h2>${posts ? `<div class="list">${posts}</div>` : `<p class="muted">Nothing is in the publishing queue. <a href="/calendar#choose">Choose videos to publish</a>.</p>`}
    ${await spendHtml(env)}${await budgetHtml(env)}`, { msg, heading: false, poll: cards.length ? 10 : 60 });
}

// ---------- Activity ----------

// what an entry is about is in the first letter of its ref (see migrations/0013); these are the ones each line of work has
const LINES: [string, string, string][] = [["", "Everything", "escjtr"], ["shows", "Shows", "esc"], ["explainers", "Explainers", "tjr"]];
const PER_PAGE = 100;

/** What should be moving but has gone quiet. It can't write its own line below, so it is shown above them. */
async function quietNow(env: Env, refs: string): Promise<string> {
  const heard = await signals(env), [eps, tops, shows] = await env.DB.batch([
    env.DB.prepare("SELECT id, title, status, detail, run_by, updated_at FROM episodes WHERE status IN ('queued','running','waiting')"), explainersOf(env),
    env.DB.prepare("SELECT slug, name, status, detail, run_by, updated_at FROM shows WHERE kind = 'series' AND status IN ('queued','building','painting')")]);
  const found = [
    ...(refs.includes("e") ? (eps.results as unknown as EpisodeRow[]).map((e) => ({ href: `/episodes/${encodeURIComponent(e.id)}`, title: e.title || e.id, q: quiet(e, heard) })) : []),
    ...(refs.includes("s") ? (shows.results as any[]).map((s) => ({ href: `/projects/${s.slug}`, title: s.name, q: quiet(s, heard) })) : []),
    ...(refs.includes("t") ? (tops.results as any[]).map((t) => ({ href: t.video ? `/videos/${t.video}` : `/topics/${t.id}`, title: t.title, q: quietExplainer(t, heard) })) : [])].filter((x) => x.q);
  return found.length ? `<div class="card"><h3>Needs a look now</h3>${found.map((x) => `<div class="item"><div class="body"><a class="t" href="${esc(x.href)}">${esc(x.title)}</a> <span class="chip stopped">${esc(x.q!.chip)}</span><br>${esc(x.q!.text)} Open it to see what you can do.</div></div>`).join("")}</div>` : "";
}

/** Everything that happened, newest first, with who did it. */
async function activityPage(env: Env, line: string, asked: number): Promise<Response> {
  const [key, , refs] = LINES.find(([k]) => k === line) ?? LINES[0], n = Number.isInteger(asked) && asked > 1 ? Math.min(asked, 10_000) : 1;
  const found = (await env.DB.prepare(`SELECT l.*, CASE substr(ref, 1, 1) WHEN 'e' THEN (SELECT title FROM episodes WHERE id = substr(ref, 3))
      WHEN 's' THEN (SELECT name FROM shows WHERE slug = substr(ref, 3)) WHEN 't' THEN (SELECT title FROM topics WHERE id = CAST(substr(ref, 3) AS INTEGER)) END AS title,
      (SELECT w.name FROM episodes e JOIN shows w ON w.slug = e.series WHERE ref LIKE 'e:%' AND e.id = substr(ref, 3)) AS show_name,
      CASE substr(ref, 1, 1) WHEN 'e' THEN (SELECT series FROM episodes WHERE id = substr(ref, 3)) WHEN 's' THEN substr(ref, 3) END AS show
    FROM (SELECT * FROM (SELECT id, ref, kind, author, status, text, created_at FROM activity WHERE kind <> 'reply'
        UNION ALL SELECT id, 'e:' || episode, 'comment', author, '', text, created_at FROM episode_comments)
      WHERE instr(?1, substr(ref, 1, 1)) ORDER BY created_at DESC, id DESC, kind LIMIT ?2 OFFSET ?3) l ORDER BY created_at DESC, id DESC, kind`)
    .bind(refs, PER_PAGE + 1, (n - 1) * PER_PAGE).all<Activity & { title: string | null; show_name: string | null; show: string | null }>()).results;
  const one = (a: (typeof found)[number]) => {
    const id = a.ref.slice(2), about: Record<string, [string, string, string]> = {
      e: [`/episodes/${encodeURIComponent(id)}`, a.title || id, "Episode"], s: [`/projects/${encodeURIComponent(id)}`, a.title || id, "Show"], c: ["/", "The cloud", "Shows"],
      t: [`/topics/${encodeURIComponent(id)}`, a.title || `Topic ${id}`, "Explainer"], r: ["/comments", "A YouTube reply", "Explainers"], j: ["/topics", JOBS[id] ?? id, "Explainers"] };
    const [href, title, kind] = about[a.ref[0]];
    // entries from before names were kept: a person's own step has none to show, the rest are the cloud's
    const name = a.author || (["owner", "queued"].includes(a.status) ? "" : "The cloud"), who = name.charAt(0).toUpperCase() + name.slice(1);
    const bad = ["failed", "stopped"].includes(a.status) ? "Went wrong" : a.status === "needs_attention" ? "Needs a look" : "";
    return `<div class="item"><span class="when">${esc(when(a.created_at).split(", ")[1])}</span><div class="body"><a class="t" href="${href}">${esc(title)}</a>${bad ? ` <span class="chip failed">${bad}</span>` : ""}<br>${a.kind === "comment" ? `“${esc(a.text)}”` : esc(plain(a.text))}<br><small>${who ? `${esc(who)} · ` : ""}${esc(kind)}</small></div></div>`;
  };
  // a fold for each show and one for the explainers, the one with the latest news first
  const folds = new Map<string, { name: string; n: number; last: string; day: string; rows: string }>();
  for (const a of found.slice(0, PER_PAGE)) {
    const line = "tjr".includes(a.ref[0]), k = line ? "explainers" : a.show || "other", day = when(a.created_at).split(", ")[0];
    const fold = folds.get(k) ?? { name: line ? "Explainers" : (a.ref[0] === "s" ? a.title : a.show_name) || (a.show ?? "The cloud"), n: 0, last: a.created_at, day: "", rows: "" };
    fold.rows += `${day === fold.day ? "" : `<h4>${esc(day)}</h4>`}${one(a)}`;
    folds.set(k, { ...fold, n: fold.n + 1, day });
  }
  const to = (k: string, p: number) => { const q = new URLSearchParams({ ...(k ? { line: k } : {}), ...(p > 1 ? { page: String(p) } : {}) }).toString(); return `/activity${q ? `?${esc(q)}` : ""}`; };
  return page("Activity", "/activity", `<p class="lead">Everything that happened and who did it. Tap a show to open or close it. Times are Dhaka time.</p>
    <div class="scroll">${LINES.map(([k, label]) => `<a class="pill${k === key ? " on" : ""}" href="${to(k, 1)}"${k === key ? ' aria-current="true"' : ""}>${label}</a>`).join("")}</div>
    ${n === 1 ? live("quiet", await quietNow(env, refs)) : ""}
    ${live("feed", [...folds].map(([k, f], i) => `<details class="card fold" data-k="${esc(k)}"${i ? "" : " open"}><summary><b>${esc(f.name)}</b> <small>${count(f.n, "entry", "entries")}, last ${esc(when(f.last))}</small></summary>${f.rows}</details>`).join("") || `<p class="muted">Nothing here yet.</p>`)}
    <div class="row">${n > 1 ? `<a class="btn" href="${to(key, n - 1)}">Newer</a>` : ""}${found.length > PER_PAGE ? `<a class="btn" href="${to(key, n + 1)}">Older</a>` : ""}</div>`, { poll: n === 1 ? 30 : undefined });
}

// ---------- Library ----------

async function library(env: Env, msg: string): Promise<Response> {
  const [eps, vids] = await env.DB.batch([
    env.DB.prepare(`SELECT e.id, e.title, e.status, e.series, e.detail, e.run_by, e.updated_at, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name FROM episodes e ORDER BY updated_at DESC LIMIT 100`),
    env.DB.prepare("SELECT id, slug, status, metadata, updated_at, (SELECT title FROM topics t WHERE t.id = topic_id) AS topic FROM videos ORDER BY id DESC LIMIT 100"),
  ]);
  const heard = await signals(env);
  const item = (href: string, src: string, title: string, kind: string, status: string, words: string) =>
    `<div class="item">${thumb(href, src, title)}<div class="body"><a class="t" href="${href}">${esc(title)}</a><br><small>${esc(kind)}</small><br><span class="chip ${esc(status)}">${esc(words)}</span></div></div>`;
  const items = [
    ...(eps.results as any[]).map((e) => ({ at: String(e.updated_at), html: item(`/episodes/${encodeURIComponent(e.id)}`, artOf(e.series, e.art, e.id), e.title || e.id, e.show_name || e.series || "Episode", quiet(e, heard) ? "stopped" : e.status, quiet(e, heard)?.chip ?? STATUS_WORDS[e.status] ?? e.status) })),
    ...(vids.results as any[]).map((v) => {
      const silent = quietExplainer({ status: v.status, video: v.id, updated_at: v.updated_at }, heard);
      return { at: String(v.updated_at), html: item(`/videos/${v.id}`, "", videoTitle(v), "Explainer", silent ? "stopped" : v.status, silent?.chip ?? VIDEO_WORDS[v.status] ?? v.status) };
    }),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return page("Library", "/library", (items.length ? `<div class="list">${items.map((i) => i.html).join("")}</div>` : `<p class="muted">Nothing made yet. <a href="/new">Create your first video</a>.</p>`), { msg });
}
