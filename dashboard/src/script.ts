// The script of an episode: read it, change the lines, and approve it before any voice is recorded. The engine sends it with
// what a reader needs and puts the changes back into its own copy (src/autopilot/sitcom/owner.py), so only words and lines are
// changed here. A line that is emptied is removed; a line that is added has n = null until the engine has taken it in.
import { did } from "./activity";
import { Env, now } from "./db";
import { engineNote, EpisodeRow } from "./episodes";
import { usualLength } from "./length";
import { hear } from "./rules";
import { queueEpisode } from "./studio";
import { by, count, esc, form, notFound, page, redirect } from "./ui";

export interface Line { n: number | null; who: string; text: string; mood?: string; outside?: boolean; before?: string; after?: string; room?: string[]; phone?: { from: string; text: string } }
interface Note { lines: number[]; problem: string; major: boolean; try: { line: number; text: string }[] }
/** `rev` goes up with every save, so a page left open in another tab can't write over newer changes. */
export interface Script { v: string; title: string; flags?: string[]; scenes: { place: string; room: string[]; lines: Line[] }[]; notes: Note[]; rev?: number; edited?: boolean }

const MAX = 200_000; // characters of JSON
const clip = (v: unknown, n = 400): string => String(v ?? "").replace(/\s+/g, " ").trim().slice(0, n);

/** The script from the engine, if it has the shape this page shows. */
export function fromEngine(x: any): string | null {
  const ok = x && typeof x.v === "string" && Array.isArray(x.notes) && Array.isArray(x.scenes) && x.scenes.length > 0
    && x.scenes.every((s: any) => Array.isArray(s?.room) && Array.isArray(s?.lines) && s.lines.every((l: any) => Number.isInteger(l?.n) && typeof l.who === "string" && typeof l.text === "string" && Array.isArray(l.room)));
  const text = ok ? JSON.stringify(x) : "";
  return text && text.length <= MAX ? text : null;
}
export const scriptOf = (e: { script?: string }): Script | null => (e.script ? JSON.parse(e.script) : null);

/** Approved, but the cloud hasn't come for it yet. */
export const approvedWaiting = (e: EpisodeRow): boolean => e.status === "waiting" && Boolean(e.resume && e.script_ok);
/** Until a voice is recorded the script can be changed, unless the cloud is at work on it. */
export const editable = (e: EpisodeRow): boolean => Boolean(e.script) && ["script", "logic"].includes(e.stage) && (["script_ready", "stopped", "failed"].includes(e.status) || approvedWaiting(e));

/** The story check counts lines from 0, the page from 1. */
const numbers = (x: string): string => x.replace(/\blines? \d+(?:(?:, and |, | and | to | or |[-–])\d+)*/gi, (m) => m.replace(/\d+/g, (d) => String(Number(d) + 1)));

const lines = (s: Script): Line[] => s.scenes.flatMap((x) => x.lines);
const words = (s: Script): number => lines(s).reduce((n, l) => n + l.text.split(/\s+/).filter(Boolean).length, 0);
/** Words a second with the pauses, as the writers' own limits have it. */
const pace = (show: string): number => (usualLength(show) === "60-90" ? 1.85 : 2.2);
function lasts(n: number, rate: number): string {
  const s = Math.round(n / rate / 5) * 5;
  return s < 100 ? `about ${s} seconds` : `about ${Math.floor(s / 60)} min ${s % 60} s`;
}

export async function scriptPage(env: Env, id: string, msg: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>(), s = e && scriptOf(e);
  if (!e || !s) return notFound(e ? `/episodes/${encodeURIComponent(id)}` : "/episodes", e ? "Back to the episode" : "See all episodes");
  const base = `/episodes/${encodeURIComponent(id)}`, can = editable(e), rate = pace(e.series), n = words(s);
  const major = s.notes.some((x) => x.major), loose = s.notes.filter((x) => !x.lines.length);
  const said = (x: Note, line?: number, text = "") => {
    const t = x.try.find((y) => y.line === line && y.text !== text); // not once it has been used
    return `<div class="hole${x.major ? " major" : ""}"><b>${x.major ? "Problem" : "Small thing"}</b> ${esc(numbers(x.problem))}${t && can ? `<br><small>It could say:</small> <span class="try">${esc(t.text)}</span> <button type="button" class="use" hidden>Use this</button>` : ""}</div>`;
  };
  let i = -1;
  const row = (l: Line) => {
    i++;
    const nr = l.n === null ? "" : `<small class="nr">${l.n + 1}</small> `;
    const stage = (x?: string) => (x ? `<p class="stage">${esc(x)}</p>` : ""), who = `${esc(l.who)}${l.outside ? " <small>from outside</small>" : ""}`;
    // each problem is told once, at the first line it is about
    const notes = l.n === null ? "" : s.notes.filter((x) => x.lines.length && Math.min(...x.lines) === l.n).map((x) => said(x, l.n!, l.text)).join("")
      + s.notes.filter((x) => x.lines.length && Math.min(...x.lines) !== l.n && x.try.some((y) => y.line === l.n)).map((x) => said(x, l.n!, l.text)).join("");
    const text = can ? `<textarea name="t${i}" aria-label="${esc(l.who)}, line ${i + 1}" rows="${Math.max(1, Math.ceil(l.text.length / 42))}" maxlength="400">${esc(l.text)}</textarea>` : `<p>${esc(l.text)}</p>`;
    const phone = l.phone ? `<label class="phone"><small>On the phone screen, from ${esc(l.phone.from)}</small>${can ? `<input type="text" name="p${i}" maxlength="120" value="${esc(l.phone.text)}">` : `<br>${esc(l.phone.text)}`}</label>` : "";
    const add = can && l.room?.length ? `<details class="add"><summary>+ Add a line</summary><div class="new"><select name="w${i}" aria-label="Who says it">${l.room.map((w) => `<option>${esc(w)}</option>`).join("")}</select><textarea name="a${i}" aria-label="The new line" rows="1" maxlength="400" placeholder="What they say"></textarea></div></details>` : "";
    return `${stage(l.before)}<div class="line"><b class="who">${nr}${who}</b><div>${text}${phone}${notes}</div></div>${stage(l.after)}${add}`;
  };
  const scenes = s.scenes.map((x, k) => `<h2>${s.scenes.length > 1 ? `Scene ${k + 1}: ` : ""}${esc(clip(x.place).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()))}</h2>${x.room.length ? `<p class="stage">${esc(x.room.join(", "))} in the room</p>` : ""}${x.lines.map(row).join("")}`).join("");
  const size = `<p class="lead"><span data-size="${rate}">${count(n, "word")}, ${lasts(n, rate)}</span></p>`;
  const flags = s.flags?.length ? `<p class="msg">It touches ${esc(s.flags.join(", "))}. Read it with that in mind before you approve.</p>` : "";
  const problems = major ? `<p class="msg warn">The story check found ${count(s.notes.filter((x) => x.major).length, "problem")} it left for you.${s.notes.length > loose.length ? " Look for the red mark beside the line." : ""}</p>` : "";
  const top = `${flags}${problems}${loose.map((x) => said(x)).join("")}`;
  if (!can) {
    const why = e.status === "rejected" ? "This episode is closed." : ["queued", "running", "waiting"].includes(e.status) ? "The cloud is working with this script, so it can't be changed now." : e.stage === "done" ? "This is the script it was made from." : "The voices are already being recorded from this script, so it can't be changed.";
    return page(s.title || "Script", "/episodes", `${size}<p class="muted">${why}</p><div class="script">${scenes}</div>`, { msg, back: [base, e.title || "The episode"] });
  }
  const go = major ? `<button class="go" name="do" value="approve">Check, then voice it</button>` : `<button class="go" name="do" value="approve">Approve and voice it</button>`;
  return page("Read the script", "/episodes", `${size}${approvedWaiting(e) ? `<p class="msg">You approved this script. Until the cloud comes for it, you can still change it.</p>` : ""}${top}
    <p class="muted">Change any line. Empty a line to remove it. Changed lines are checked once for story holes, but your words are never rewritten.</p>
    <form method="post" action="${base}/script" class="script" data-script><input type="hidden" name="rev" value="${esc(`${s.v}.${s.rev ?? 0}`)}">
    <label>Title<input type="text" name="title" required maxlength="100" value="${esc(s.title)}"></label>${scenes}
    <div class="decide"><div class="row"><button name="do" value="save">Save</button>${go}</div></div>${major ? `<p class="muted">Happy with it despite the marks? <button name="do" value="as_is">Voice it as it is</button></p>` : ""}</form>
    <h2>Not what you wanted?</h2><details><summary>Ask for a different script</summary><form method="post" action="${base}/script/again"><label>What should be different? <small>optional</small><textarea name="note" rows="2" maxlength="1000" placeholder="Make Abbu the one who loses the money"></textarea></label><button>Write a new script</button></form><p class="muted">The same idea is written again as a new episode. This one is closed.</p></details>
    ${e.status === "script_ready" || approvedWaiting(e) ? form(`${base}/${e.status === "waiting" ? "cancel" : "reject"}`, "Drop this episode", "no") : ""}`, { msg, back: [base, e.title || "The episode"] });
}

/** The script with what the form holds. */
export function changed(s: Script, get: (k: string) => string | null): Script {
  let i = -1, touched = false;
  const scenes = s.scenes.map((x) => ({ ...x, lines: x.lines.flatMap((l) => {
    i++;
    const text = clip(get(`t${i}`) ?? l.text), added = clip(get(`a${i}`)), who = get(`w${i}`) ?? "", out: Line[] = [];
    const phone = l.phone && { ...l.phone, text: clip(get(`p${i}`) ?? l.phone.text, 120) };
    if (text !== l.text || phone?.text !== l.phone?.text) touched = true;
    if (text) out.push({ ...l, text, ...(phone ? { phone } : {}) });
    if (added && l.room?.includes(who)) { touched = true; out.push({ n: null, who, text: added, room: l.room }); }
    return out;
  }) }));
  const title = clip(get("title"), 100) || s.title;
  return touched || title !== s.title ? { ...s, title, scenes, rev: (s.rev ?? 0) + 1, edited: true } : s;
}

/** What a person changed in a script, line by line, for the rule book. */
export function difference(old: Script, s: Script): string {
  const kept = new Map(lines(s).filter((l) => l.n !== null).map((l) => [l.n, l])), had = new Set(lines(old).filter((l) => l.n === null).map((l) => l.text));
  const out = lines(old).filter((l) => l.n !== null).flatMap((l) => { const x = kept.get(l.n); return !x ? [`${l.who}, removed: "${l.text}"`] : x.text !== l.text ? [`${l.who}: "${l.text}" became "${x.text}"`] : []; });
  return [...(old.title !== s.title ? [`Title: "${old.title}" became "${s.title}"`] : []), ...out, ...lines(s).filter((l) => l.n === null && !had.has(l.text)).map((l) => `${l.who}, added: "${l.text}"`)].join("\n");
}

export async function saveScript(request: Request, env: Env, id: string, who: string): Promise<Response> {
  const base = `/episodes/${encodeURIComponent(id)}`, here = `${base}/script`;
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>(), old = e && scriptOf(e);
  if (!e || !old) return redirect("/episodes", "That script is not here.");
  if (!editable(e)) return redirect(here, "Not saved: the cloud has already taken this script.");
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(here, "That did not send. Try again."); }
  if (f.get("rev") !== `${old.v}.${old.rev ?? 0}`) return redirect(here, "Not saved: the script changed since you opened it. This is the newest one.");
  const s = changed(old, (k) => (f.has(k) ? String(f.get(k)) : null)), text = JSON.stringify(s), t = now();
  if (!lines(s).length) return redirect(here, "Not saved: a script needs at least one line.");
  if (text.length > MAX) return redirect(here, "Not saved: the script is too long.");
  // the WHERE keeps a cloud run that picked it up a moment ago from getting half of it
  const write = (set: string, ...v: unknown[]) => env.DB.prepare(`UPDATE episodes SET script = ?, title = ?, updated_at = ?${set} WHERE id = ? AND status = ? AND script = ?`).bind(text, s.title, t, ...v, id, e.status, e.script).run();
  const what = f.get("do"), tell = (x: string) => did(env, `e:${id}`, who, x, { stage: e.stage, status: "owner", at: t }).run();
  const learn = async () => { const d = difference(old, s); if (d) await hear(env, e.series, `e:${id}`, who, "edit", d).run(); };
  if (what !== "approve" && what !== "as_is") {
    if (s === old) return redirect(here, "Nothing was changed.");
    if (!(await write("")).meta.changes) return redirect(here, "Not saved: the cloud has just taken this script.");
    await learn();
    await tell("Changed the script.");
    return redirect(here, approvedWaiting(e) ? "Saved. It's still approved." : "Saved. It isn't voiced until you approve it.");
  }
  const said = "You approved the script. The voices come next.";
  const r = await write(", script_ok = ?, resume = 1, status = 'waiting', stage = 'logic', detail = ?", what === "as_is" ? 2 : 1, said);
  if (!r.meta.changes) return redirect(here, "Not saved: the cloud has just taken this script.");
  await env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, 'approve', ?, 'script', ?, ?)").bind(id, e.status, `script approved by ${by(who)}`, t).run();
  await learn();
  await tell(what === "as_is" ? "Approved the script as it is." : "Approved the script.");
  return redirect(base, `Script approved. ${await engineNote(env, e.run_by || "owner")}`);
}

/** The same idea written again, as a new episode; this one is closed. */
export async function writeAgain(request: Request, env: Env, id: string, who: string): Promise<Response> {
  const here = `/episodes/${encodeURIComponent(id)}/script`, e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  const finished = e?.stage === "done" && ["awaiting_approval", "approved"].includes(e.status);  // it stays beside the new one
  if (!e || !editable(e) && !finished) return redirect(e ? here : "/episodes", "The cloud has already taken this script, so it can't be written again now.");
  let note = "";
  try { note = clip((await request.formData()).get("note"), 1000); } catch { /* no note */ }
  const t = now();
  const r = finished ? null : await env.DB.prepare("UPDATE episodes SET status = 'rejected', detail = 'Set aside for a new script.', resume = 0, script_ok = 0, updated_at = ? WHERE id = ? AND status = ? AND updated_at = ?").bind(t, id, e.status, e.updated_at).run();
  if (r && !r.meta.changes) return redirect(here, "The cloud has just taken this script, so it can't be written again now.");
  await env.DB.batch([did(env, `e:${id}`, who, "Asked for a different script.", { stage: e.stage, status: "owner", at: t }),
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, ?, ?, ?, ?, ?)").bind(id, finished ? "edit" : "reject", e.status, finished ? e.status : "rejected", `new script asked by ${by(who)}${note ? `: ${note}` : ""}`, t)]);
  if (note) await hear(env, e.series, `e:${id}`, who, "again", note).run();
  const old = `An earlier script for this idea, "${e.title}", ${finished ? "was made, and another is wanted" : "was turned down"}.${note ? ` What should be different: ${note}` : " Tell it in a different way."}`;
  const next = await queueEpisode(env, e.series, `${(e.brief || e.title).slice(0, 2800)}\n\n${old}`, who, { research: Boolean(e.research), length: e.length ?? "", review: Boolean(e.review), step: e.step });
  return redirect(`/episodes/${next}`, `A new script is asked for. ${await engineNote(env, who)}`);
}
