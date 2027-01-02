// A series is one long story told in chains of about eight episodes. This is that story on the series' own page: what happened in the
// stories before, the one that is being made, and the next, which the writers suggest when this one ends. Every part that isn't made
// yet can be rewritten here by hand, or changed by the writers (story.ts keeps the plan and its order).
import { Activity, did } from "./activity";
import { Env } from "./db";
import { when } from "./posts";
import { ART, artOf, engineNote, EngineState, EpisodeRow, runCard, STATUS_WORDS } from "./episodes";
import { arcsOf, askSeason, isMade, Made, madeOf, Next, nextStep, Season, seasonOf, Step, StoryRow } from "./story";
import { esc, form, live, notFound, page, redirect, thumb } from "./ui";

export const SIZES = [6, 8, 10, 12];
const sizes = (n: number): string => `<label>How many episodes?<select name="size">${SIZES.map((x) => `<option${x === n ? " selected" : ""}>${x}</option>`).join("")}</select></label>`;
const range = (s: Season): string => `episodes ${s.episodes[0].n} to ${s.episodes[s.episodes.length - 1].n}`;
const finished = (m?: Made): boolean => ["awaiting_approval", "approved"].includes(m?.status ?? "");

// ---------- the story as it is read ----------

const up = (x: string): string => x.charAt(0).toUpperCase() + x.slice(1);
const threadsAt = (s: Season, n: number): string[] => s.threads.flatMap((t) => t.opens === n ? [`Planted here: ${t.what}. It pays off in episode ${t.pays}.`] : t.pays === n ? [`Pays off: ${t.what}. ${up(t.how ?? "")}`] : t.grows?.includes(n) ? [`Comes back: ${t.what}`] : []);
const answersAt = (s: Season, n: number): string[] => s.episodes.flatMap((e) => (e.leaves?.answered === n ? [`Answers what episode ${e.n} left open: ${e.leaves.question}`] : []));
const line = (label: string, text?: string): string => (text ? `<p><b>${label}</b> ${esc(text)}</p>` : "");

/** One episode of a story: what really happened once it is made, until then what is planned. `edit`: where it can be rewritten. */
function part(s: Season, e: Step, m: (Made & { art?: string }) | undefined, slug: string, next: number, edit: string): string {
  const there = isMade(m), memory = there && m!.memory ? JSON.parse(m!.memory) : null, href = there ? `/episodes/${encodeURIComponent(m!.id)}` : "";
  const list = (label: string, x?: string[]) => (x?.length ? `<p><b>${label}</b></p><ul>${x.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : "");
  const more = memory ? `${line("It was planned like this:", e.pitch)}${list("Changed for good:", memory.changed)}${list("Still hanging:", memory.open)}${list("Planned, but not in the episode:", memory.missed)}` : "";
  const seen = [...answersAt(s, e.n), ...threadsAt(s, e.n)], done = finished(m);
  return `<li class="${done ? "past" : there || e.n === next ? "now" : ""}" id="e${e.n}"><span class="dot"></span><div>
    <div class="head"><h3>${href ? `<a href="${href}">` : ""}${e.n}. ${esc(e.title)}${href ? "</a>" : ""}</h3>${there ? `<a class="chip ${esc(m!.status)}" href="${href}">${esc(STATUS_WORDS[m!.status] ?? m!.status)}</a>` : edit ? `<a class="edit" href="${edit}/${e.n}" aria-label="Edit episode ${e.n}">Edit</a>` : ""}</div>
    ${m?.art?.startsWith("s/") && done ? thumb(href, artOf(slug, m.art, m.id), `Open episode ${e.n}`) : ""}
    <p class="cause">${e.when ? `${esc(e.when)}. ` : ""}${esc(e.because)}</p><p>${esc(memory?.happened ?? e.pitch)}</p>${memory ? "" : line("What changes:", e.changes)}${e.leaves ? line("Leaves people asking:", `${e.leaves.question} (Answered in episode ${e.leaves.answered}.)`) : ""}
    ${more || seen.length ? `<details data-k="e${e.n}"><summary>${memory ? "More about it" : "What the viewer should notice"}</summary>${more}${seen.length ? `<ul>${seen.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : ""}</details>` : ""}</div></li>`;
}

const about = (s: Season): string => `<p><small>What it is really about</small><br><b>${esc(s.heart)}</b></p>
  <p><small>${esc(s.lead.name)} wants</small><br>${esc(s.lead.wants)}</p><p><small>But needs</small><br>${esc(s.lead.needs)}</p><p><small>And wrongly believes</small><br>${esc(s.lead.believes)}</p>
  ${(s.people ?? []).map((p) => `<p><small>${esc(p.name)}</small><br>Wants ${esc(p.wants)}. Hides: ${esc(p.hides)}. Changes: ${esc(p.changes)}.</p>`).join("")}<p><small>How it ends</small><br>${esc(s.ending)}</p>`;
const parts = (s: Season, all: Map<number, Made>, slug: string, next = 0, edit = ""): string => `<ol class="stops story">${s.episodes.map((e) => part(s, e, all.get(e.n), slug, next, edit)).join("")}</ol>`;

/** How the story stands, in a sentence. */
export const nextWords = (next: Next): string => "step" in next ? `Next is episode ${next.step.n}, ${next.step.title}.` : "wait" in next ? next.wait : next.approved ? "This story is complete. The writers suggest the next one with the cloud's next run." : "Every episode of this story is made. Once you approve them all, the writers suggest the next story by themselves.";

type Row = StoryRow & { status: string; premise?: string; season_asked?: string; season_length?: number; season_next?: number; next_wish?: string };

/** The whole story of a series that has one, for its page: now, before, this one, and what comes after. */
export async function tale(env: Env, s: Row, pc: EngineState, rows: Activity[]): Promise<{ html: string; told: string }> {
  const base = `/projects/${esc(s.slug)}/story`, season = seasonOf(s), past = await arcsOf(env, s.slug), next = (await nextStep(env, s.slug))!;
  const all = await madeOf(env, s.slug, ART("episodes.series", "episodes.id")), wanted = s.season_status === "wanted", draft = s.season_status === "draft", failed = s.season_status === "failed";
  const other = Boolean(s.season_next), no = past.length + 1, at = "step" in next ? next.step.n : 0, begun = season?.episodes.some((e) => isMade(all.get(e.n))) ?? false, n = season?.episodes.filter((e) => finished(all.get(e.n))).length ?? 0, over = "over" in next || (n > 0 && n === season!.episodes.length);

  // now: the one thing to do
  const busy = "wait" in next && next.episode ? await env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT COUNT(*) FROM shorts x WHERE x.episode = e.id AND x.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE id = ?`).bind(next.episode).first<EpisodeRow>() : null;
  const toWatch = season ? season.episodes.filter((e) => all.get(e.n)?.status === "awaiting_approval") : [];
  const watch = toWatch.length ? `<p>${toWatch.length === 1 ? "Still to approve: episode" : "Still to approve: episodes"} ${toWatch.map((e) => `<a href="/episodes/${encodeURIComponent(all.get(e.n)!.id)}">${e.n}</a>`).join(", ")}.</p>` : "";
  const box = (title: string, text: string, row = "") => `<section class="card nowbox"><h2>${title}</h2>${text}${row ? `<div class="row">${row}</div>` : ""}</section>`;
  const now = wanted ? box(other ? (season && !begun ? "The writers are thinking of a different story" : season ? "The writers are thinking of the next story" : "The writers are planning the story") : season ? "The writers are changing the story" : "The writers are planning the story",
      `<p>They plan every episode, a story editor looks for holes, and they fix them. It comes with the cloud's next run, and this page updates by itself.</p>${s.season_note ? `<p class="muted pre">You asked: ${esc(s.season_note)}</p>` : ""}`)
    : failed ? box("The writers could not plan it", `<p class="bad">${esc(up(s.season_error).replace(/\.$/, ""))}.</p>`, form(`${base}/again`, "Try again", "main") + (season && !(other && begun) ? form(`${base}/keep`, "Keep the story as it was") : ""))
    : "step" in next ? box(`Next: episode ${at}, ${esc(next.step.title)}`, `<p>${esc(next.step.pitch)}</p>${s.status === "ready" ? "" : `<p class="muted">It can start once the cast is painted.</p>`}${watch}`, (s.status === "ready" ? form(`${base}/next`, `Make episode ${at}`, "main") : "") + (season?.episodes.some((e) => e.n === at) ? `<a class="btn" href="${base}/edit/${at}">Edit it first</a>` : ""))
    : busy ? `<p class="nowline">${esc((next as { wait: string }).wait)}</p>${runCard(busy, pc)}`
    : draft ? box(past.length ? "Here is the next story" : "Here is your story", `<p>Read it below. Change what you like, and nothing is made before your yes.</p>`)
    : "over" in next ? box("This story is complete", `<p>${esc(nextWords(next))}</p>${watch}`, `<a class="btn main" href="#after">Suggest it now</a>`) : "";

  const before = past.map((p, i) => `<details class="card fold" id="story${i + 1}" data-k="story${i + 1}"><summary>Story ${i + 1}: ${esc(p.title)} <small>${range(p)}</small></summary><p class="lead">${esc(p.question)}</p>${parts(p, all, s.slug, at)}<details data-k="about${i + 1}"><summary>What it was about</summary>${about(p)}</details></details>`).join("");

  let mine = "";
  if (season) {
    const edit = wanted || (!draft && "over" in next) ? "" : `${base}/edit`, asks = draft ? season.asks ?? [] : [], ideas = draft ? season.bolder ?? [] : [], low = draft && season.editor && !season.editor.passed;
    const change = wanted || failed || "over" in next ? "" : `<h2 id="change">${draft ? "Something not right?" : "Change what comes next"}</h2><form method="post" action="${base}/change" class="card">
      ${asks.map((q, i) => `<label>${esc(q.question)} <small>I assumed: ${esc(q.assumed)}</small><input type="text" name="ask${i}" maxlength="400" placeholder="Leave empty if that is fine"></label>`).join("")}
      <label>${asks.length ? "Anything else?" : "Tell the writers"}<textarea name="note" rows="3" maxlength="2000" placeholder="She should find out before the wedding, not after"></textarea></label><button>Send to the writers</button>
      <p class="muted">They change that, and everything it breaks elsewhere.${begun ? " Episodes already made stay as they are." : ""}${draft ? "" : " You read the new plan before anything more is made."}</p></form>
      ${draft ? `<details class="card fold" data-k="other"><summary>Suggest a different story</summary><form method="post" action="${base}/other"><label>What should it be about instead? <small>optional</small><textarea name="note" rows="2" maxlength="1000" placeholder="Something lighter. Let the sister lead."></textarea></label>${sizes(season.episodes.length)}<button>Think of another one</button></form></details>` : ""}`;
    const bolder = ideas.length ? `<h2>Bolder, if you like</h2><div class="card">${ideas.map((b, i) => `<div class="idea"><p><b>${esc(b.idea)}</b><br>${esc(b.why)}</p><form method="post" action="${base}/change"><input type="hidden" name="bold" value="${i}"><button>Build this in</button></form></div>`).join("")}</div>` : "";
    const fresh2 = [...(season.new?.characters ?? []).map((c) => `<p><b>${esc(c.name)}</b>, ${esc(c.who)}. ${esc(c.look)}</p>`), ...(season.new?.places ?? []).map((w) => `<p><b>${esc(w.key.replaceAll("_", " "))}</b>, a place. ${esc(w.look)}</p>`)];
    mine = `<section id="story"><p class="eyebrow">Story ${no} · ${range(season)}${draft ? " · suggested" : ""}</p><h2 class="name">${esc(season.title)}</h2><p class="lead">${esc(season.question)}</p>
      ${draft ? "" : `<div class="lane" role="img" aria-label="${n} of ${season.episodes.length} made"><i style="width:${Math.round((100 * n) / season.episodes.length)}%"></i></div><p class="muted">${n} of ${season.episodes.length} made</p>`}
      <details class="card fold" data-k="about"${draft ? " open" : ""}><summary>What this story is about, and how it ends</summary>${about(season)}${edit ? `<p><a class="btn" href="${edit}">Edit this</a></p>` : ""}</details>
      ${fresh2.length && draft ? `<section class="card"><h3>New in this story</h3>${fresh2.join("")}<p class="muted">They are made for the first episode that needs them.</p></section>` : ""}
      ${parts(season, all, s.slug, at, edit)}
      ${low ? `<details class="card fold"><summary>The story editor still has doubts: ${season.editor!.score} out of 10</summary><ul>${(season.editor!.notes ?? []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul></details>` : ""}
      ${draft ? `<div class="decide"><div class="row">${form(`${base}/yes`, "Yes, this is our story", "go")}<a class="btn" href="#change">Change it</a></div></div>` : ""}${bolder}${change}</section>`;
  }
  const after = !season || wanted || failed || draft ? "" : `<section id="after"><p class="eyebrow">Story ${no + 1} · ${over ? "next" : "later"}</p><h2 class="name">What comes after</h2><form method="post" action="${base}/${over ? "season" : "wish"}" class="card">
      <p style="margin-top:0">${over ? "The writers start from how this story really ended, and suggest the next one." : "When this story ends, the writers suggest the next one by themselves. It starts from how this one really ended, and waits for your yes."}</p>
      <label>Do you already know something you want in it? <small>optional</small><textarea name="note" rows="2" maxlength="1000" placeholder="A new job in another city">${esc(s.next_wish)}</textarea></label>${sizes(s.season_length ?? 8)}<button${over ? ' class="main"' : ""}>${over ? "Suggest the next story" : "Keep this for later"}</button></form></section>`;

  const links = [...past.map((p, i) => [`#story${i + 1}`, `${i + 1}. ${p.title} ✓`]), ...(season ? [["#story", `${no}. ${season.title}${!draft && over ? " ✓" : ""}`]] : []), ...(after ? [["#after", "What comes after"]] : []), ["#updates", "Updates"]];
  const last = rows.filter((a) => a.kind !== "reply").pop();
  const v = [s.season_status, s.season_asked, s.season.length, ...[...all.values()].map((m) => `${m.step}${m.id}${m.status}${m.memory.length}`)].join("|");
  return { html: `${live("now", now)}<nav class="scroll" aria-label="The whole story">${links.map(([h, l]) => `<a class="pill" href="${h}">${esc(l)}</a>`).join("")}</nav>${last ? live("last", `<p class="muted"><b>Latest:</b> ${esc(last.text)} <small>${esc(when(last.created_at))}</small></p>`) : ""}${live("tale", `${before}${mine}${after}`, v)}`,
    told: s.talk ? `<details class="card fold"><summary>What you told the writers at the start</summary><p class="pre">${esc(s.talk.replace(/^Asked: /gm, "").replace(/^Answer: /gm, "→ "))}</p></details>` : "" };
}

/** Everything that happened to the story: what was done here, and the turning points of its episodes. */
export const updatesOf = async (env: Env, slug: string): Promise<Activity[]> =>
  (await env.DB.prepare(`SELECT * FROM (SELECT a.id, a.ref, a.kind, a.author, a.stage, a.status, CASE WHEN e.id IS NULL THEN a.text ELSE 'Episode ' || e.step || ': ' || a.text END AS text, a.created_at
      FROM activity a LEFT JOIN episodes e ON a.ref = 'e:' || e.id WHERE a.ref = 's:' || ?1
        OR (a.ref IN (SELECT 'e:' || id FROM episodes WHERE series = ?1 AND step > 0) AND (a.kind = 'comment' OR (a.kind = 'step' AND a.status IN ('queued','script_ready','awaiting_approval','failed','stopped','owner'))))
      ORDER BY a.id DESC LIMIT 200) ORDER BY id`).bind(slug).all<Activity>()).results;

// ---------- rewriting by hand ----------

type Field = { key: string; label: string; help?: string; max: number; rows?: number; get: (s: Season) => string; set: (s: Season, v: string) => void };
const stepFields = (n: number, season: Season): Field[] => {
  const at = (s: Season) => s.episodes.find((e) => e.n === n)!;
  const asks: Field[] = at(season).leaves ? [{ key: "leaves", label: "The question it leaves people with", help: `Episode ${at(season).leaves!.answered} answers it.`, max: 400, rows: 2, get: (s) => at(s).leaves!.question, set: (s, v) => { at(s).leaves!.question = v; } }] : [];
  return [...([["title", "Title", "", 80], ["when", "When it happens", "Counted from the episode before, like: the same evening.", 160], ["because", "Why it happens", "What in the episode before leads to this one.", 600, 2], ["pitch", "What happens", "", 1200, 5], ["changes", "What is different for good afterwards", "", 600, 2], ["feels", "What the viewer feels at the end", "", 160]] as [keyof Step, string, string, number, number?][])
    .map(([key, label, help, max, rows]) => ({ key, label, help, max, rows, get: (s: Season) => String(at(s)[key] ?? ""), set: (s: Season, v: string) => { (at(s) as any)[key] = v; } })), ...asks];
};
const storyFields = (s: Season): Field[] => [
  ...([["title", "Title", "", 80], ["question", "The question people keep watching to answer", "", 400, 2], ["heart", "What it is really about", "One true thing about people. The episodes show it, and nobody says it.", 500, 2], ["ending", "How it ends", "", 1200, 4]] as ["title" | "question" | "heart" | "ending", string, string, number, number?][])
    .map(([key, label, help, max, rows]) => ({ key, label, help, max, rows, get: (x: Season) => x[key], set: (x: Season, v: string) => { x[key] = v; } })),
  ...([["wants", "wants"], ["needs", "needs, without seeing it"], ["believes", "wrongly believes"]] as ["wants" | "needs" | "believes", string][]).map(([key, label]) => ({ key: `lead-${key}`, label: `${s.lead.name} ${label}`, max: 500, rows: 2, get: (x: Season) => x.lead[key], set: (x: Season, v: string) => { x.lead[key] = v; } })),
  ...(s.people ?? []).flatMap((p, i) => (["wants", "hides", "changes"] as const).map((key) => ({ key: `p${i}-${key}`, label: `${p.name} ${key}`, max: 500, rows: 2, get: (x: Season) => x.people![i][key], set: (x: Season, v: string) => { x.people![i][key] = v; } }))),
];
/** What can be edited: the newest story, and in it the episodes that aren't made. A reason when it can't. */
async function editing(env: Env, slug: string, n: number): Promise<{ s: Row; season: Season; fields: Field[] } | { no: string }> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ? AND kind = 'series'").bind(slug).first<Row>(), season = s && seasonOf(s);
  if (!s || !season) return { no: "There is no story to edit yet." };
  if (s.season_status === "wanted") return { no: "The writers are working on the story right now. Edit it when they are done." };
  if (!n) return { s, season, fields: storyFields(season) };
  if (!season.episodes.some((e) => e.n === n)) return { no: `Episode ${n} is not in the story that is being made.` };
  if (isMade((await madeOf(env, slug)).get(n))) return { no: `Episode ${n} is already made or being made, so its plan can't change. Open the episode to work on it.` };
  return { s, season, fields: stepFields(n, season) };
}

export async function editPage(env: Env, slug: string, n: number, msg: string): Promise<Response> {
  const e = await editing(env, slug, n), home = `/projects/${slug}`;
  if ("no" in e) return (await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?").bind(slug).first()) ? redirect(home, e.no) : notFound("/projects", "See all shows");
  const field = (f: Field) => `<label>${esc(f.label)}${f.help ? ` <small>${esc(f.help)}</small>` : ""}${f.rows ? `<textarea name="${f.key}" rows="${f.rows}" maxlength="${f.max}"${f.key === "feels" ? "" : " required"}>${esc(f.get(e.season))}</textarea>` : `<input type="text" name="${f.key}" maxlength="${f.max}"${["feels", "when"].includes(f.key) && !f.get(e.season) ? "" : " required"} value="${esc(f.get(e.season))}">`}</label>`;
  const seen = n ? [...answersAt(e.season, n), ...threadsAt(e.season, n)] : [], who = n ? e.season.episodes.find((x) => x.n === n)! : null;
  return page(n ? `Edit episode ${n}` : "Edit the story", "/projects", `<p class="lead">${n ? `From ${esc(e.season.title)}. Its writers follow what you write here.` : "The writers of every episode still to come read this."}</p>
    <form method="post" action="/projects/${esc(slug)}/story/edit${n ? `/${n}` : ""}" class="card tall">${e.fields.map(field).join("")}
      <div class="row"><button class="main">Save</button><button name="fit" value="1">Save, and let the writers fit the rest</button></div>
      <p class="muted">The second button asks the writers to keep your words and repair whatever they break in the other episodes. You read the new plan before anything more is made.</p></form>
    ${seen.length ? `<section class="card"><h3>What the viewer should notice in it</h3><ul>${seen.map((t) => `<li>${esc(t)}</li>`).join("")}</ul><p class="muted">If your change removes one of these, let the writers fit the rest.</p></section>` : ""}
    ${who?.cast?.length ? `<p class="muted">In it: ${esc(who.cast.join(", "))}${who.places?.length ? `, at ${esc(who.places.join(", ").replaceAll("_", " "))}` : ""}. To change who or where, ask the writers on the story's page, because they know who can be drawn.</p>` : ""}`, { msg, back: [home, e.s.name] });
}

export async function saveEdit(request: Request, env: Env, slug: string, n: number, who: string): Promise<Response> {
  const e = await editing(env, slug, n), home = `/projects/${slug}`, here = `${home}/story/edit${n ? `/${n}` : ""}`;
  if ("no" in e) return redirect(home, e.no);
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(here, "That did not send. Try again."); }
  const changed: string[] = [];
  for (const x of e.fields) {
    const v = String(f.get(x.key) ?? "").replace(/\r\n?/g, "\n").trim().slice(0, x.max), was = x.get(e.season);
    if (v === was.trim()) continue;
    if (!v && x.key !== "feels") return redirect(here, `"${x.label}" can't be empty. Nothing was saved.`);
    x.set(e.season, v);
    changed.push(x.key === "title" ? `title, now "${v}"` : x.label.charAt(0).toLowerCase() + x.label.slice(1));
  }
  const what = n ? `episode ${n}` : "the story", mine = e.season.episodes.find((x) => x.n === n), fit = Boolean(f.get("fit"));
  if (mine && e.season.episodes.some((x) => x !== mine && x.title.trim().toLowerCase() === mine.title.trim().toLowerCase())) return redirect(here, "Another episode already has that title. Nothing was saved.");
  if (!changed.length && !fit) return redirect(home, "Nothing was changed.", n ? `#e${n}` : "#story");
  if (mine && changed.length) mine.own = true;
  // only on top of what was read: a change made meanwhile by the writers or someone else is not lost
  const r = await env.DB.prepare("UPDATE shows SET season = ? WHERE slug = ? AND season = ? AND season_status <> 'wanted'").bind(JSON.stringify(e.season), slug, e.s.season).run();
  if (!r.meta.changes) return redirect(here, "The story was changed meanwhile. Look again and redo your change.");
  if (changed.length) await did(env, `s:${slug}`, who, `Rewrote ${what} by hand: ${changed.join("; ")}.`).run();
  if (!fit) return redirect(home, "Saved. The writers will follow it.", n ? `#e${n}` : "#story");
  const note = `The owner rewrote ${what} by hand${changed.length ? ` (${changed.join("; ")})` : ""}. Keep those words as they are, and repair whatever they break in the other episodes and the threads.`;
  await env.DB.batch([askSeason(env, slug, who, note), did(env, `s:${slug}`, who, "Asked the writers to fit the rest of the story to it.")]);
  return redirect(home, `Saved, and sent to the writers. ${await engineNote(env, who)}`);
}
