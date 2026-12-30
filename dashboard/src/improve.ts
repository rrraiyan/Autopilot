// Improve shots: after the free video is made, a person ticks shots to make move or describes a change to a picture, sees the
// price, confirms it, and the cloud makes only those and rebuilds the video. The original stays, so the change can be undone.
import { did } from "./activity";
import { Env, getSettings, now } from "./db";
import { dispatchImprove } from "./github";
import { deleteKeys, signedUrl } from "./store";
import { engineSubjects } from "./subjects";
import { count, esc, form as button, live, notFound, page, redirect } from "./ui";

interface Row { i: number; start: number; end: number; said: string; shows: string; still: boolean; can_move: boolean; key: boolean; why: string; weak: boolean; thumb: string; seconds?: number; move_usd?: number | null }
interface Offer { rows: Row[]; video_ai?: string; edit_ai?: string; edit_usd?: number | null; needs?: string[] }
interface FileEntry { file: string; role: string; key: string; folder?: boolean }
interface Ask { i: number; move: boolean; change: string }
export interface Improvement {
  round: number; status: string; asks: Ask[]; usd: number; by: string; at: string; result?: any; using?: "improved" | "original";
  made?: Ask[];       // the parts made and stored so far, which a later round reuses at no cost
  original?: string;  // the key of the first video, which is never deleted
  previous?: string;  // the key of the improved video this round replaces
}

const MAX_CHANGE = 300;
const jsonOr = <T>(s: unknown, fallback: T): T => {
  try {
    const v = JSON.parse(String(s ?? ""));
    return v ?? fallback;
  } catch {
    return fallback;
  }
};
const clock = (s: number): string => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
/** Money a person approves: whole cents, never fractions of one. */
export const money = (usd: number): string => `$${(Math.ceil(usd * 100 - 1e-9) / 100).toFixed(2)}`;
const WHY: Record<string, string> = { opening: "The opening", closing: "The ending", section: "A part begins", weak: "Weakest picture" };

export function offerOf(metadata: string): Offer | null {
  const o = jsonOr<any>(metadata, {}).improve;
  return o && Array.isArray(o.rows) ? (o as Offer) : null;
}
const OPEN = ["awaiting_approval", "needs_attention"];  // improve before approving, so what is approved is what goes out
const STALE_MS = 6 * 3600_000;  // longer than GitHub lets a job run: a job still "asked" or "running" after this has died
export const improvementOf = (v: any): Improvement | null => {
  const x = jsonOr<any>(v.improve, null);
  if (!x || typeof x !== "object" || !x.status) return null;
  if (["asked", "running"].includes(x.status) && Date.now() - Date.parse(x.at) > STALE_MS) return { ...x, status: "failed", result: { ...(x.result ?? {}), note: "it stopped without finishing" } };
  return x as Improvement;
};
const same = (a: Ask, b: Ask): boolean => a.i === b.i && a.move === b.move && a.change === b.change;
const GOOD = ["made", "unchecked"];
/** The parts an engine report says were made: a change, and a move, each only if it came out. */
export function madeOf(asks: Ask[], shots: any[]): Ask[] {
  const out: Ask[] = [];
  for (const a of asks) {
    const o = (Array.isArray(shots) ? shots : []).find((s) => s && s.i === a.i) ?? {};
    const change = a.change && GOOD.includes(o.change?.status) ? a.change : "";
    const move = a.move && GOOD.includes(o.move?.status) && (!a.change || Boolean(change));
    if (change || move) out.push({ i: a.i, move, change: a.change && move ? a.change : change });
  }
  return out;
}
const union = (a: Ask[], b: Ask[]): Ask[] => [...a.filter((x) => !b.some((y) => same(x, y))), ...b];
/** What earlier rounds made and stored, which the next round keeps at no cost. */
export const kept = (job: Improvement | null): Ask[] => job?.made ?? [];
const keptChange = (a: Ask, before: Ask[]): boolean => Boolean(a.change) && before.some((b) => b.i === a.i && b.change === a.change && (b.move ? true : Boolean(b.change)));
const keptMove = (a: Ask, before: Ask[]): boolean => a.move && before.some((b) => b.i === a.i && b.move && b.change === a.change);

/** What the asks cost, from the offer's own prices: moving shots by the video AI's quote, changes by the picture AI's. */
export function priced(offer: Offer, asks: Ask[], before: Ask[] = []): { usd: number; most: number; moves: number; changes: number; unknown: number } {
  const rows = new Map(offer.rows.map((r) => [r.i, r]));
  let usd = 0, moves = 0, changes = 0, unknown = 0;
  for (const a of asks) {
    const r = rows.get(a.i);
    if (!r) continue;
    if (a.move && !keptMove(a, before)) {  // a part made in an earlier round is kept: no new charge
      moves++;
      if (typeof r.move_usd === "number") usd += r.move_usd;
      else unknown++;
    }
    if (a.change && !keptChange(a, before) && !keptMove(a, before)) {
      changes++;
      if (typeof offer.edit_usd === "number") usd += offer.edit_usd;
      else unknown++;
    }
  }
  // a shot the judge turns down is made once more, which the AI charges for again: the most it can cost is twice
  return { usd: Math.round(usd * 10000) / 10000, most: Math.round(usd * 2 * 10000) / 10000, moves, changes, unknown };
}

/** The asks in a submitted form, kept to what the offer allows: moving only shots that can move with a known price. */
export function asksOf(f: FormData, offer: Offer): Ask[] {
  const out: Ask[] = [];
  for (const r of offer.rows) {
    const move = f.get(`move_${r.i}`) === "1" && r.can_move && typeof r.move_usd === "number";
    const change = typeof offer.edit_usd === "number" ? String(f.get(`change_${r.i}`) ?? "").trim().slice(0, MAX_CHANGE) : "";
    if (move || change) out.push({ i: r.i, move, change });
  }
  return out;
}

/** The card on the video's page that leads to Improve shots, or the state of the last improvement. */
export async function improveCard(env: Env, v: any): Promise<string> {
  const offer = offerOf(v.metadata), done = improvementOf(v);
  if (!offer || !OPEN.includes(v.status)) return "";  // improve before approving, so what is approved is what goes out
  if (done && ["asked", "running"].includes(done.status)) {
    return live("improving", `<div class="card"><h3>Improving shots</h3><p><span class="chip running">Being made</span> ${esc(count(done.asks.length, "shot"))}, about ${esc(money(done.usd))}. The new version appears here when it is ready.</p></div>`);
  }
  if (done && done.status === "done") {
    const r = done.result ?? {}, made = Array.isArray(r.changed) ? r.changed.length : 0, kept = (r.shots ?? []).filter((s: any) => !hasNew(s));
    const unchecked = (r.shots ?? []).filter((s: any) => s?.move?.status === "unchecked" || s?.change?.status === "unchecked").length;
    const undo = r.key ? (done.using === "original" ? button(`/videos/${v.id}/improve/use`, "Use the improved version") : button(`/videos/${v.id}/improve/undo`, "Use the original video")) : "";
    return `<div class="card"><h3>${made ? `${esc(count(made, "shot"))} improved` : "No shot could be improved"}</h3>${made ? `<p>${done.using === "original" ? "You are watching the original video." : "The video above is the new version. Watch it before you approve."}${unchecked ? ` ${esc(count(unchecked, "shot"))} could not be checked by an AI, so look at ${unchecked === 1 ? "it" : "them"} closely.` : ""}</p>` : `<p>The video is unchanged.${r.note ? ` ${esc(plain(r.note))}.` : ""}</p>`}<p class="muted"><small>What the AIs charged is in the log below. A shot that was made and then turned down is still charged by the AI that made it.</small></p>${kept.length ? `<details><summary>${esc(count(kept.length, "shot"))} kept the picture</summary><ul>${kept.map((s: any) => `<li>${esc(reasonOf(s))}</li>`).join("")}</ul></details>` : ""}<div class="row">${undo}<a class="btn" href="/videos/${v.id}/improve">Improve more shots</a></div></div>`;
  }
  const failed = done && done.status === "failed" ? `<p class="bad">The last try stopped: ${esc(plain(done.result?.note ?? "it did not finish"))}. The video is unchanged; anything already made is kept and is not paid for again.</p>` : "";
  return `<div class="card"><h3>Improve shots <small>optional, before you approve</small></h3><p>Turn pictures into short moving shots, or describe a change to a picture. You see the price before anything is paid, and any shot that fails keeps its picture.</p>${failed}<a class="btn main" href="/videos/${v.id}/improve">${failed ? "Try again" : "Improve shots"}</a></div>`;
}

/** An engine's note in plain words: the known causes named, anything else as it came, short. */
const plain = (note: string): string => String(note).replace(/\s*\([^)]*exit[^)]*\)/g, "").replace(/MediaError:?\s*/g, "").slice(0, 200);
const hasNew = (s: any): boolean => ["made", "unchecked"].includes(s?.move?.status) || ["made", "unchecked"].includes(s?.change?.status);
const reasonOf = (s: any): string => {
  const parts = [s?.change ? `the change: ${s.change.note || s.change.status}` : "", s?.move ? `moving it: ${s.move.note || s.move.status}` : "", s?.note ?? ""].filter(Boolean);
  return `Shot ${Number(s?.i) + 1}: ${parts.join("; ") || "not made"}`;
};

async function thumbs(env: Env, files: FileEntry[], rows: Row[]): Promise<Map<number, string>> {
  const folder = files.find((f) => f.role === "thumbs" && f.key);
  const out = new Map<number, string>();
  if (!folder) return out;
  await Promise.all(rows.map(async (r) => {
    if (r.thumb) out.set(r.i, await signedUrl(env, `${folder.key}/${r.thumb.replace(/^thumbs\//, "")}`));
  }));
  return out;
}

export async function improvePage(env: Env, id: number, msg: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  if (!v) return notFound();
  const offer = offerOf(v.metadata), files = jsonOr<FileEntry[]>(v.files, []), back: [string, string] = [`/videos/${id}`, "The video"];
  const kit = files.some((f) => f.role === "kit" && f.key);
  if (!offer || !kit) return page("Improve shots", "/videos", `<p class="lead">This video can't be improved here: it was made before this was possible, or its files were not stored.</p>`, { msg, back });
  if (!OPEN.includes(v.status)) return redirect(`/videos/${id}`, "Shots can be improved only before the video is approved.");
  const busy = improvementOf(v);
  if (busy && ["asked", "running"].includes(busy.status)) return redirect(`/videos/${id}`, "These shots are being made. The new version appears here when it is ready.");
  const pics = await thumbs(env, files, offer.rows), before = kept(busy);
  // ticked: what the last round asked for and is kept; a part unticked last time stays unticked, though it is still kept free
  const ticked = busy?.asks?.length ? before.filter((b) => busy.asks.some((a) => a.i === b.i && a.change === b.change && (a.move || !b.move))) : before;
  const moved = new Set(ticked.filter((a) => a.move).map((a) => a.i)), changed = new Map(ticked.filter((a) => a.change).map((a) => [a.i, a.change]));
  const canMove = Boolean(offer.video_ai), canChange = typeof offer.edit_usd === "number";
  const needs = [
    !canMove ? `To make moving shots, connect a video AI: add a Higgsfield key for your name (see <a href="/ais">AIs</a>). Until then you can still describe changes.` : "",
    !canChange ? `To describe changes to a picture, connect a picture AI: an OpenAI or fal.ai key for your name.` : "",
  ].filter(Boolean);
  const tiles = offer.rows.map((r) => {
    const priceKnown = typeof r.move_usd === "number";
    const tag = r.key ? `<span class="chip">${esc(WHY[r.why] ?? "Key moment")}</span>` : r.weak ? `<span class="chip">Weak picture</span>` : "";
    const at = `the shot at ${clock(r.start)}`;
    const moveLine = !r.can_move ? `<small class="muted">${r.end - r.start < 3 ? "Too short to move" : "Too long for the video AI to move"}${canChange ? "; it can be changed." : "."}</small>`
      : !canMove ? "" : !priceKnown ? `<small class="muted">The video AI did not quote a price, so this can't be ticked.</small>`
      : `<label class="check"><input type="checkbox" name="move_${r.i}" value="1" data-usd="${Number(r.move_usd)}"${r.key ? " data-key" : ""}${moved.has(r.i) ? " checked" : ""} data-can aria-label="Make ${esc(at)} move, ${esc(money(r.move_usd as number))}">Make it move · ${esc(money(r.move_usd as number))}</label>`;
    const typed = changed.get(r.i) ?? "";
    const change = canChange ? `<details${typed ? " open" : ""}><summary>${typed ? "Change added" : `Describe a change · about ${esc(money(offer.edit_usd as number))}`}</summary><textarea name="change_${r.i}" rows="2" maxlength="${MAX_CHANGE}" data-usd="${Number(offer.edit_usd)}" aria-label="A change to ${esc(at)}" placeholder="For example: replace the tree with a red car">${esc(typed)}</textarea>${r.can_move ? `<small class="muted">Ticked to move as well, it moves from the changed picture.</small>` : ""}</details>` : "";
    const pic = pics.get(r.i);
    return `<div class="card shot">${pic ? `<img src="${esc(pic)}" alt="${esc(`Picture at ${clock(r.start)}: ${r.shows}`)}" loading="lazy">` : ""}<p><b>${esc(clock(r.start))}</b> ${tag}</p>${r.said ? `<p class="said">&ldquo;${esc(r.said)}&rdquo;</p>` : ""}${moveLine}${change}</div>`;
  }).join("");
  const picks = canMove ? `<div class="row"><button type="button" data-pick="key" title="The opening, the ending, each part's first shot and the weakest pictures">Key moments</button><button type="button" data-pick="all">Every shot that can move</button><button type="button" data-pick="none">Untick all</button></div><p class="muted"><small>Key moments: the opening, the ending, each part's first shot and the weakest pictures.</small></p>` : "";
  const body = `<p class="lead">Your video is already finished. Tick shots to turn into short moving clips, or describe a change to a picture. Only what you choose changes, and anything that fails keeps its picture.</p>${before.length ? `<p class="muted">Everything you improved before is kept at no new cost, even if you untick it now. What your last round asked for is ticked.</p>` : ""}
${needs.map((n) => `<p class="msg">${n}</p>`).join("")}
<form method="post" action="/videos/${id}/improve" data-improve>${picks}<div class="grid">${tiles}</div>
<div class="decide"><p data-total aria-live="polite">Tick shots or describe a change to see the total.</p><div class="row"><button class="main">Check the price</button></div>
<p class="muted"><small>Prices are the services' own quotes or price lists, charged to your own ${esc([offer.video_ai, offer.edit_ai].filter(Boolean).join(" and ") || "AI")} account. You see the exact total before anything starts.</small></p></div></form>`;
  return page("Improve shots", "/videos", body, { msg, back });
}

/** The asks on the form: first a page that repeats the total, then (confirm=1) they are saved and the cloud starts. */
export async function improveSubmit(env: Env, id: number, f: FormData, who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  if (!v) return notFound();
  const offer = offerOf(v.metadata);
  if (!offer) return redirect(`/videos/${id}`, "This video can't be improved here.");
  if (!OPEN.includes(v.status)) return redirect(`/videos/${id}`, "Shots can be improved only before the video is approved.");
  const busy = improvementOf(v);
  if (busy && ["asked", "running"].includes(busy.status)) return redirect(`/videos/${id}`, "These shots are already being made.");
  const asks = asksOf(f, offer), before = kept(busy);
  if (!asks.length) return redirect(`/videos/${id}/improve`, "Tick a shot or describe a change first.");
  const cost = priced(offer, asks, before);
  if (!cost.moves && !cost.changes && asks.every((a) => before.some((b) => same(a, b))) && before.every((b) => asks.some((a) => same(a, b)))) return redirect(`/videos/${id}/improve`, "Nothing new is ticked.");
  if (f.get("confirm") !== "1") {
    const hidden = asks.map((a) => `${a.move ? `<input type="hidden" name="move_${a.i}" value="1">` : ""}${a.change ? `<input type="hidden" name="change_${a.i}" value="${esc(a.change)}">` : ""}`).join("");
    const what = [cost.moves ? count(cost.moves, "moving shot") : "", cost.changes ? count(cost.changes, "picture change") : ""].filter(Boolean).join(" and ");
    const rows = new Map(offer.rows.map((r) => [r.i, r]));
    const lines = asks.map((a) => {
      const r = rows.get(a.i)!, oldMove = keptMove(a, before), oldChange = oldMove || keptChange(a, before);
      const parts = [a.change ? `change: “${a.change}” · ${oldChange ? "kept from before, no new cost" : `about ${money(offer.edit_usd as number)}`}` : "",
        a.move ? `make it move · ${oldMove ? "kept from before, no new cost" : money(r.move_usd as number)}` : ""].filter(Boolean).join("; then ");
      return `<li><b>${esc(clock(r.start))}</b> ${esc(parts)}</li>`;
    }).join("");
    return page("Confirm the price", "/videos", `<p class="lead">${esc(what)}: about <b>${esc(money(cost.usd))}</b>, at most <b>${esc(money(cost.most))}</b>, charged to your own AI accounts.</p>
<ul>${lines}</ul>
<p class="muted">At most is when every shot needs its second try: a shot the judge turns down is made once more with a corrected prompt, and the AI charges for both. A shot that still fails keeps its picture. These prices are for the moving shots and picture changes; if a paid AI is picked to direct or judge them on the AIs page, its calls are added on top and shown in the video's log.</p>
<form method="post" action="/videos/${id}/improve">${hidden}<input type="hidden" name="confirm" value="1"><button class="main">Make these, about ${esc(money(cost.usd))}</button></form>
<a class="btn" href="/videos/${id}/improve">Change the choice</a>`, { back: [`/videos/${id}/improve`, "Improve shots"] });
  }
  const round = (busy?.round ?? 0) + 1;
  const files = jsonOr<FileEntry[]>(v.files, []);
  const original = busy?.original ?? files.find((f) => f.role === "original")?.key ?? files.find((f) => f.role === "long")?.key;
  const previous = busy?.status === "done" ? (busy.result?.key ?? busy.previous) : busy?.previous;
  const job: Improvement = { round, status: "asked", asks, usd: cost.usd, by: who, at: now(), made: before, original, previous, using: busy?.using };
  // one job at a time: a second tap, a second tab or a resent form finds this one already asked and starts nothing
  const saved = await env.DB.prepare(`UPDATE videos SET improve = ?, updated_at = ? WHERE id = ? AND improve = ? AND status IN (${OPEN.map(() => "?").join(", ")})`).bind(JSON.stringify(job), now(), id, v.improve ?? "", ...OPEN).run();
  if (!saved.meta.changes) return redirect(`/videos/${id}`, "These shots are already being made.");
  const started = await dispatchImprove(env, (await getSettings(env)).github_ref, id, who);
  await did(env, `t:${v.topic_id}`, who, `Asked for ${count(asks.length, "improved shot")}, about ${money(cost.usd)} (at most ${money(cost.most)}).`).run();
  if (!started.ok) {
    await env.DB.prepare("UPDATE videos SET improve = ? WHERE id = ?").bind(JSON.stringify({ ...job, status: "failed", result: { note: started.message } }), id).run();
    return redirect(`/videos/${id}`, `Not started: ${started.message} Nothing was charged.`);
  }
  return redirect(`/videos/${id}`, "Started. The new version appears here when it is ready.");
}

/** Switch the video's long file between the improved version and the original; both stay stored. */
export async function improveUse(env: Env, id: number, which: "improved" | "original", who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  const job = v ? improvementOf(v) : null;
  const improved = job && job.status === "done" ? job.result?.key ?? job.previous : job?.previous;
  if (!v || !job || !improved || ["asked", "running"].includes(job.status) || !OPEN.includes(v.status)) return redirect(`/videos/${id}`, "There is no improved version to switch to.");
  const files = jsonOr<FileEntry[]>(v.files, []);
  const original = job.original ?? files.find((f) => f.role === "original")?.key;
  if (!original || !files.some((f) => f.key === improved) || !files.some((f) => f.key === original)) return redirect(`/videos/${id}`, "There is no improved version to switch to.");
  const use = which === "improved" ? improved : original;
  // roles move by key: the original is always found by its own key, so no later round can mistake it for an improved version
  const swapped = files.map((f) => (f.key === improved || f.key === original ? { ...f, role: f.key === use ? "long" : f.key === original ? "original" : "older" } : f));
  await env.DB.prepare("UPDATE videos SET files = ?, improve = ?, updated_at = ? WHERE id = ?").bind(JSON.stringify(swapped), JSON.stringify({ ...job, using: which }), now(), id).run();
  await did(env, `t:${v.topic_id}`, who, which === "original" ? "Went back to the original video." : "Switched to the improved video.").run();
  return redirect(`/videos/${id}`, which === "original" ? "The original video is back. The improved one is kept." : "The improved video is in use again.");
}

/** For the engine: what was asked on one video. */
export async function engineImprovement(env: Env, id: number): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  const job = v ? improvementOf(v) : null;
  if (!v || !job) return Response.json({ error: "not found" }, { status: 404 });
  // kept: the parts the page priced as already made, which the engine must find in its store or stop before paying anything
  return Response.json({ topic_id: v.topic_id, profile: v.profile, round: job.round, asks: { shots: job.asks }, kept: job.made ?? [], files: jsonOr(v.files, []), subjects: await engineSubjects(env) });
}

/** From the engine: how the improvement went. "done" with a key puts the new long video first and keeps the original. */
export async function engineImprovementReport(env: Env, id: number, body: any): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  const job = v ? improvementOf(v) : null;
  if (!v || !job) return Response.json({ error: "not found" }, { status: 404 });
  const status = String(body.status ?? "");
  if (!["running", "done", "failed"].includes(status)) return Response.json({ error: "unknown status" }, { status: 400 });
  const result = body.result && typeof body.result === "object" ? body.result : {};
  // a late report from an earlier round (one the page already showed as stopped) must not touch the round asked since
  if (body.round !== undefined && Number(body.round) !== job.round) return Response.json({ ok: true, ignored: "an earlier round" });
  if (!["asked", "running"].includes(job.status) && status === "running") return Response.json({ ok: true, ignored: "already ended" });
  let files = jsonOr<FileEntry[]>(v.files, []);
  const original = job.original ?? files.find((f) => f.role === "original")?.key ?? files.find((f) => f.role === "long")?.key;
  const fresh = status === "done" && typeof result.key === "string" && result.key.startsWith(`videos/${id}/`) && result.key !== original;
  if (fresh && OPEN.includes(v.status)) {
    const name = result.key.split("/").pop();
    // the first video is found by its own key and is never deleted; only the improved version this round replaces is
    const gone = job.previous && job.previous !== original && job.previous !== result.key ? job.previous : "";
    files = [{ file: name, role: "long", key: result.key }, ...files.filter((f) => f.key !== result.key && f.key !== gone)
      .map((f) => (f.role === "long" || f.role === "original" ? { ...f, role: f.key === original ? "original" : "older" } : f))];
    if (gone) await deleteKeys(env, [gone]);
  }
  if (typeof result.cache_key === "string" && result.cache_key === `videos/${id}/improve-cache.tar` && !files.some((f) => f.key === result.cache_key)) {
    files = [...files, { file: "improve-cache.tar", role: "cache", key: result.cache_key }];
  }
  // parts the engine could not find in its store are no longer free: the next round prices them and asks again
  const lost = Array.isArray(result.lost) ? result.lost.map(Number) : [];
  const made = status !== "running" && result.cache_saved !== false && Array.isArray(result.shots) ? union(job.made ?? [], madeOf(job.asks, result.shots)) : job.made ?? [];
  await env.DB.prepare("UPDATE videos SET improve = ?, files = ?, updated_at = ? WHERE id = ?")
    .bind(JSON.stringify({ ...job, status, result, original, made: made.filter((a) => !lost.includes(a.i)),
      // the wait for a stuck job counts from when it started running, not from when it was queued
      at: status === "running" ? now() : job.at,
      using: fresh && OPEN.includes(v.status) ? "improved" : job.using }), JSON.stringify(files), now(), id).run();
  if (status !== "running") await did(env, `t:${v.topic_id}`, "", status === "done" ? (result.key ? `${count((result.changed ?? []).length, "shot")} improved.` : "No shot could be improved; the video is unchanged.") : `Improving shots stopped: ${String(result.note ?? "")}`).run();
  return Response.json({ ok: true });
}

/** Every stored key of a video's improvements, for deleting its files: the kit, the small pictures, the improved videos. */
export function improveKeys(v: any): string[] {
  const files = jsonOr<FileEntry[]>(v.files, []), offer = offerOf(v.metadata);
  const folder = files.find((f) => f.role === "thumbs" && f.key);
  return folder && offer ? offer.rows.filter((r) => r.thumb).map((r) => `${folder.key}/${r.thumb.replace(/^thumbs\//, "")}`) : [];
}

export const deleteImproveKeys = (env: Env, v: any): Promise<string[]> => deleteKeys(env, improveKeys(v));
