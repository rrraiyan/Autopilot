// Fix scenes: a person looks through a finished explainer scene by scene, marks the good ones, and swaps the picture of any
// other for one the engine finds or one they upload, or describes a small change to it ("make the car red"), all free. With a paid
// AI connected they can also make a picture move, or have the change made by that AI, after seeing the price. The cloud makes only what was asked and rebuilds the video. The original stays, so
// everything can be undone.
import { did } from "./activity";
import { keysOf } from "./ais";
import { creditsRoom, recredit } from "./credits";
import { Env, getSettings, now } from "./db";
import { dispatchImprove } from "./github";
import { deleteKeys, putObject, signedUrl } from "./store";
import { runnerOf } from "./runners";
import { engineSubjects } from "./subjects";
import { by, count, esc, form as button, live, notFound, page, redirect } from "./ui";

interface Row { i: number; start: number; end: number; said: string; shows: string; still: boolean; can_move: boolean; key: boolean; why: string; weak: boolean; thumb: string; seconds?: number; move_usd?: number | null; card?: boolean }
interface Offer { rows: Row[]; video_ai?: string; edit_ai?: string; edit_usd?: number | null; needs?: string[] }
interface FileEntry { file: string; role: string; key: string; folder?: boolean }
/** Another picture for a scene: one the engine finds (`n` counts the tries, so asking again gives yet another), or an upload. */
type Swap = { kind: "find"; words: string; n: number } | { kind: "own"; key: string; credit: string };
/** `free`: the change is made by the free picture AI, never by the paid one. */
interface Ask { i: number; move: boolean; change: string; free?: boolean; swap?: Swap }
interface Credits { before?: string; after?: string; add?: string[] }
export interface Improvement {
  round: number; status: string; asks: Ask[]; usd: number; by: string; at: string; result?: any; using?: "improved" | "original";
  made?: Ask[];       // the parts made and stored so far, which a later round reuses at no cost
  original?: string;  // the key of the first video, which is never deleted
  previous?: string;  // the key of the improved video this round replaces
  shown?: { asks: Ask[]; thumbs: Record<string, string>; credits?: Credits };  // what is in the improved video there is now
  waits?: boolean;    // GitHub could not be told at once: the cloud's own check starts it (subjects.ts, due)
  was?: string;       // while it waits: what was here before, for calling it off
}

const MAX_CHANGE = 300, MAX_WORDS = 100, MAX_CREDIT = 200;
export const UPLOAD_MB = 80;  // under the 100 MB a request may be
const UPLOADS = 60;  // files kept for one video
const TYPES: Record<string, string> = { "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "video/mp4": "mp4", "video/quicktime": "mov", "video/webm": "webm" };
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
  if (["asked", "running"].includes(x.status) && !x.waits && Date.now() - Date.parse(x.at) > STALE_MS) return { ...x, status: "failed", result: { ...(x.result ?? {}), note: "it stopped without finishing" } };
  return x as Improvement;
};
const sameSwap = (a?: Swap, b?: Swap): boolean => a?.kind === b?.kind && (a?.kind === "find" ? a.words === (b as any).words && a.n === (b as any).n : a?.kind === "own" ? a.key === (b as any).key && a.credit === (b as any).credit : true);
const sameChange = (a: Ask, b: Ask): boolean => a.change === b.change && Boolean(a.free) === Boolean(b.free);
const same = (a: Ask, b: Ask): boolean => a.i === b.i && a.move === b.move && sameChange(a, b) && sameSwap(a.swap, b.swap);
const alike = (a: Ask[], b: Ask[]): boolean => a.length === b.length && a.every((x) => b.some((y) => same(x, y)));
const GOOD = ["made", "unchecked"];
/** The parts an engine report says were made: a change, and a move, each only if it came out. */
export function madeOf(asks: Ask[], shots: any[]): Ask[] {
  const out: Ask[] = [];
  for (const a of asks) {
    const o = (Array.isArray(shots) ? shots : []).find((s) => s && s.i === a.i) ?? {};
    if (a.swap) {
      if (GOOD.includes(o.swap?.status)) out.push({ i: a.i, move: false, change: "", swap: a.swap });
      continue;
    }
    const change = a.change && GOOD.includes(o.change?.status) ? a.change : "";
    const move = a.move && GOOD.includes(o.move?.status) && (!a.change || Boolean(change));
    if (change || move) out.push({ i: a.i, move, change: a.change && move ? a.change : change, ...(a.free ? { free: true } : {}) });
  }
  return out;
}
const union = (a: Ask[], b: Ask[]): Ask[] => [...a.filter((x) => !b.some((y) => same(x, y))), ...b];
/** What earlier rounds made and stored, which the next round keeps at no cost. */
export const kept = (job: Improvement | null): Ask[] => job?.made ?? [];
const keptChange = (a: Ask, before: Ask[]): boolean => Boolean(a.change) && before.some((b) => b.i === a.i && sameChange(a, b));
const keptMove = (a: Ask, before: Ask[]): boolean => a.move && before.some((b) => b.i === a.i && b.move && sameChange(a, b));

/** The picture a scene was given and shows now, if any. */
const swapNow = (job: Improvement | null, i: number): Swap | undefined => (job?.shown?.asks ?? job?.made ?? []).filter((a) => a.i === i && a.swap).pop()?.swap;
const uploadsOf = (v: any): string[] => jsonOr<FileEntry[]>(v.files, []).filter((x) => x.role === "own" && x.key).map((x) => x.key);

/** What the asks cost, from the offer's own prices: moving shots by the video AI's quote, changes by the picture AI's; free changes cost nothing. */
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
    if (a.change && !a.free && !keptChange(a, before) && !keptMove(a, before)) {
      changes++;
      if (typeof offer.edit_usd === "number") usd += offer.edit_usd;
      else unknown++;
    }
  }
  // a shot the judge turns down is made once more, which the AI charges for again: the most it can cost is twice
  return { usd: Math.round(usd * 10000) / 10000, most: Math.round(usd * 2 * 10000) / 10000, moves, changes, unknown };
}

/** The asks in a submitted form, kept to what the offer allows: moving only shots that can move with a known price, and only
 *  files uploaded for this video. A swapped picture is shown as it is, so the same scene is not also moved or changed. */
export function asksOf(f: FormData, offer: Offer, job: Improvement | null = null, uploads: string[] = []): Ask[] {
  const out: Ask[] = [];
  const line = (k: string, n: number) => String(f.get(k) ?? "").replace(/[<>\s]+/g, " ").trim().slice(0, n);  // YouTube refuses < and >
  for (const r of offer.rows) {
    const pick = f.get(`swap_${r.i}`), put = (swap: Swap) => out.push({ i: r.i, move: false, change: "", swap });
    if (pick === "now") {
      const now = swapNow(job, r.i);
      if (now) { put(now); continue; }
    } else if (pick === "find") {
      const words = line(`words_${r.i}`, MAX_WORDS);
      if (words ? /[a-z]{3}/i.test(words) : !r.card) { put({ kind: "find", words, n: 1 + Math.max(0, ...[...(job?.asks ?? []), ...(job?.made ?? [])].map((a) => (a.i === r.i && a.swap?.kind === "find" ? a.swap.n : 0))) }); continue; }
    } else if (pick === "own") {
      const key = String(f.get(`own_${r.i}`) ?? ""), credit = line(`credit_${r.i}`, MAX_CREDIT);
      if (credit && uploads.includes(key)) { put({ kind: "own", key, credit }); continue; }
    }
    if (r.card) continue;
    const move = f.get(`move_${r.i}`) === "1" && r.can_move && typeof r.move_usd === "number";
    const change = String(f.get(`change_${r.i}`) ?? "").trim().slice(0, MAX_CHANGE);
    const free = Boolean(change) && (typeof offer.edit_usd !== "number" || f.get(`how_${r.i}`) === "free");
    if (move || change) out.push({ i: r.i, move, change, ...(free ? { free } : {}) });
  }
  return out;
}

/** The card on the video's page that leads to Fix scenes, or the state of the last improvement. */
export async function improveCard(env: Env, v: any): Promise<string> {
  const offer = offerOf(v.metadata), done = improvementOf(v);
  if (!offer || !OPEN.includes(v.status)) return "";  // improve before approving, so what is approved is what goes out
  if (done && ["asked", "running"].includes(done.status)) {
    const cost = done.usd ? `, about ${esc(money(done.usd))}` : "";
    return live("improving", `<div class="card"><h3>Fixing scenes</h3>${done.waits ? `<p><span class="chip">In line</span> ${esc(count(done.asks.length, "scene"))}${cost}. ${WAITS}</p>${button(`/videos/${v.id}/improve/cancel`, "Call it off", "quiet")}` : `<p><span class="chip running">Being made</span> ${esc(count(done.asks.length, "scene"))}${cost}. The whole video is put together again, so this takes a while. The new version appears here when it is ready.</p>`}</div>`);
  }
  if (done && done.status === "done") {
    const r = done.result ?? {}, rows = offer.rows, made = r.key && Array.isArray(r.changed) ? r.changed.length : 0, kept = (r.shots ?? []).filter((s: any) => !hasNew(s));
    const unchecked = (r.shots ?? []).filter((s: any) => s?.move?.status === "unchecked" || s?.change?.status === "unchecked" || s?.swap?.status === "unchecked").length, paid = done.asks.some((a) => a.move || (a.change && !a.free));
    const undo = r.key ? (done.using === "original" ? button(`/videos/${v.id}/improve/use`, "Use the improved version") : button(`/videos/${v.id}/improve/undo`, "Use the original video")) : "";
    return `<div class="card"><h3>${made ? `${esc(count(made, "scene"))} changed` : "No scene could be changed"}</h3>${made ? `<p>${done.using === "original" ? "You are watching the original video." : "The video above is the new version. Watch it before you approve."}${r.credits ? " The picture credits in the description follow the version you use." : ""}${unchecked ? ` ${esc(count(unchecked, "scene"))} could not be checked by an AI, so look at ${unchecked === 1 ? "it" : "them"} closely.` : ""}</p>` : `<p>The video is unchanged.${r.note ? ` ${esc(plain(r.note))}.` : ""}</p>`}${paid ? `<p class="muted"><small>What the AIs charged is in the log below. A shot that was made and then turned down is still charged by the AI that made it.</small></p>` : ""}${kept.length ? `<details open><summary>${esc(count(kept.length, "scene"))} kept the picture</summary><ul>${kept.map((s: any) => `<li>${esc(reasonOf(s, rows))}</li>`).join("")}</ul></details>` : ""}<div class="row">${undo}<a class="btn" href="/videos/${v.id}/improve">Fix more scenes</a></div></div>`;
  }
  const failed = done && done.status === "failed" ? `<p class="bad">The last try stopped: ${esc(plain(done.result?.note ?? "it did not finish"))}. The video is unchanged; anything already made is kept and is not paid for again.</p>` : "";
  return `<div class="card"><h3>Fix scenes <small>optional, before you approve</small></h3><p>Close, but not quite? Look through the scenes and swap any picture or clip, or describe a small change to one, free. The words, the voice and every other scene stay as they are.</p>${failed}<a class="btn main" href="/videos/${v.id}/improve">${failed ? "Try again" : "Look through the scenes"}</a></div>`;
}

/** An engine's note in plain words: the known causes named, anything else as it came, short. */
const plain = (note: string): string => String(note).replace(/\s*\([^)]*exit[^)]*\)/g, "").replace(/MediaError:?\s*/g, "").slice(0, 200);
const WAITS = "The cloud looks for requests by itself every few hours and starts this one then.";
const hasNew = (s: any): boolean => GOOD.includes(s?.swap?.status) || ["made", "unchecked"].includes(s?.move?.status) || ["made", "unchecked"].includes(s?.change?.status);
const reasonOf = (s: any, rows: Row[]): string => {
  const row = rows.find((r) => r.i === Number(s?.i));
  const parts = [s?.swap ? s.swap.note || s.swap.status : "", s?.change ? `the change: ${s.change.note || s.change.status}` : "", s?.move ? `moving it: ${s.move.note || s.move.status}` : "", s?.note ?? ""].filter(Boolean);
  return `The scene at ${clock(row?.start ?? 0)}: ${parts.join("; ") || "not made"}`;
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

export async function improvePage(env: Env, id: number, msg: string, who = ""): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  if (!v) return notFound();
  const offer = offerOf(v.metadata), files = jsonOr<FileEntry[]>(v.files, []), back: [string, string] = [`/videos/${id}`, "The video"];
  const kit = files.some((f) => f.role === "kit" && f.key);
  if (!offer || !kit) return page("Fix scenes", "/videos", `<p class="lead">This video's scenes can't be changed here: it was made before this was possible, or its files were not stored.</p>`, { msg, back });
  if (!OPEN.includes(v.status)) return redirect(`/videos/${id}`, "Scenes can be changed only before the video is approved.");
  const busy = improvementOf(v);
  if (busy && ["asked", "running"].includes(busy.status)) return redirect(`/videos/${id}`, "These scenes are being made. The new version appears here when it is ready.");
  const pics = await thumbs(env, files, offer.rows), before = kept(busy);
  // a changed scene shows its new picture while the changed video is the one in use
  if (busy?.using === "improved") await Promise.all(Object.entries(busy.shown?.thumbs ?? {}).map(async ([i, key]) => { const link = await signedUrl(env, key); if (link) pics.set(Number(i), link); }));
  const good = new Set(jsonOr<number[]>(v.shots_ok, []));
  // ticked: what the last round asked for and is kept; a part unticked last time stays unticked, though it is still kept free
  const ticked = busy?.asks?.length ? before.filter((b) => busy.asks.some((a) => a.i === b.i && sameChange(a, b) && (a.move || !b.move))) : before;
  const moved = new Set(ticked.filter((a) => a.move).map((a) => a.i)), changed = new Map(ticked.filter((a) => a.change).map((a) => [a.i, a]));
  const canMove = Boolean(offer.video_ai), canPay = typeof offer.edit_usd === "number";
  // free changes need a Cloudflare key; until this person's engine has said which keys it has, they are offered
  const keys = await keysOf(env, runnerOf(who)), canFree = !keys || keys.services.includes("cloudflare"), canChange = canFree || canPay;
  const needs = [
    !canMove ? `To make moving shots, connect a video AI: add a Higgsfield key for your name (see <a href="/ais">AIs</a>).` : "",
    !canFree ? `To describe changes to a picture for free, add a Cloudflare key for your name (see <a href="/ais/keys">Keys and prices</a>).` : "",
    !canPay ? `For larger or harder changes, a paid picture AI can be connected as well: an OpenAI or fal.ai key for your name.` : "",
  ].filter(Boolean);
  const tiles = offer.rows.map((r) => {
    const priceKnown = typeof r.move_usd === "number";
    const tag = r.key ? `<span class="chip">${esc(WHY[r.why] ?? "Key moment")}</span>` : r.weak ? `<span class="chip">Weak picture</span>` : "";
    const at = `the shot at ${clock(r.start)}`;
    const moveLine = r.card || (!r.can_move && !canMove && !canChange) ? "" : !r.can_move ? !canMove ? "" : `<small class="muted">${r.end - r.start < 3 ? "Too short to move" : "Too long for the video AI to move"}${canChange ? "; it can be changed." : "."}</small>`
      : !canMove ? "" : !priceKnown ? `<small class="muted">The video AI did not quote a price, so this can't be ticked.</small>`
      : `<label class="check"><input type="checkbox" name="move_${r.i}" value="1" data-usd="${Number(r.move_usd)}"${r.key ? " data-key" : ""}${moved.has(r.i) ? " checked" : ""} data-can aria-label="Make ${esc(at)} move, ${esc(money(r.move_usd as number))}">Make it move · ${esc(money(r.move_usd as number))}</label>`;
    const was = changed.get(r.i), typed = was?.change ?? "", usd = canPay ? money(offer.edit_usd as number) : "", free = canFree && !(was && !was.free);
    const change = canChange && !r.card ? `<details${typed ? " open" : ""}><summary>${typed ? "Change added" : `Describe a change · ${canFree ? "free" : `about ${esc(usd)}`}`}</summary><textarea name="change_${r.i}" rows="2" maxlength="${MAX_CHANGE}" data-change="${canPay ? Number(offer.edit_usd) : ""}"${canFree ? "" : " data-only=\"1\""} aria-label="A change to ${esc(at)}" placeholder="For example: make the car red">${esc(typed)}</textarea>${canFree && canPay ? `<label class="check"><input type="radio" name="how_${r.i}" value="free"${free ? " checked" : ""}>Free AI</label><label class="check"><input type="radio" name="how_${r.i}" value="paid"${free ? "" : " checked"}>${esc(offer.edit_ai || "Paid AI")} · about ${esc(usd)}</label>` : ""}${r.still ? "" : `<small class="muted">This scene is a clip. Changed, it becomes a still picture with a slow camera move.</small>`}${r.can_move && canMove ? `<small class="muted">Ticked to move as well, it moves from the changed picture.</small>` : ""}</details>` : "";
    const pic = pics.get(r.i), now = swapNow(busy, r.i), n = r.i, long = Math.ceil(r.end - r.start);
    const radio = (value: string, label: string, on: boolean) => `<label class="check"><input type="radio" name="swap_${n}" value="${value}"${on ? " checked" : ""}>${label}</label>`;
    const swap = `<details class="swap" data-swap><summary>${now ? "New picture" : r.card ? "Give it a picture" : "Swap the picture"}</summary>
      ${now ? radio("now", "Keep the new one", true) : ""}${radio("", now ? "Put the first one back" : r.card ? "Leave it plain" : "Keep it", !now)}
      ${radio("find", now || !r.card ? "Find another one" : "Find one", false)}<div class="iffind"><input type="text" name="words_${n}" maxlength="${MAX_WORDS}" pattern=".*[A-Za-z]{3}.*" title="Search words in English" aria-label="What to look for at ${clock(r.start)}" placeholder="${r.card ? "What to show, in English" : "What to show, in English. Empty: same idea"}"${r.card ? " data-must" : ""}></div>
      ${radio("own", "Use my own", false)}<div class="ifown"><input type="file" accept="${Object.keys(TYPES).join(",")}" data-upload="/videos/${id}/improve/file?i=${n}" data-mb="${UPLOAD_MB}" aria-label="Your picture or clip for ${clock(r.start)}"><input type="hidden" name="own_${n}"><small class="muted" role="status">A picture, or a clip of at least ${long} seconds. Its sound is not used.</small><input type="text" name="credit_${n}" maxlength="${MAX_CREDIT}" data-must aria-label="Who made it" placeholder="Who made it, for the credits"></div></details>`;
    return `<div class="card shot${good.has(n) ? " good" : ""}">${pic ? `<img src="${esc(pic)}" alt="${esc(`Picture at ${clock(r.start)}: ${r.shows}`)}" loading="lazy">` : r.card ? `<div class="plain">No picture was found</div>` : ""}<div class="shothead"><b>${esc(clock(r.start))}</b> ${tag}<label class="check"><input type="checkbox" data-good="${n}"${good.has(n) ? " checked" : ""} aria-label="${esc(at)} is good">Good</label></div>${r.said ? `<p class="said">&ldquo;${esc(r.said)}&rdquo;</p>` : ""}${swap}${moveLine}${change}</div>`;
  }).join("");
  const picks = canMove ? `<h2>Moving shots</h2><div class="row"><button type="button" data-pick="key" title="The opening, the ending, each part's first shot and the weakest pictures">Key moments</button><button type="button" data-pick="all">Every shot that can move</button><button type="button" data-pick="none">Untick all</button></div><p class="muted"><small>Key moments: the opening, the ending, each part's first shot and the weakest pictures.</small></p>` : "";
  const paid = canMove || canPay, others = files.filter((x) => ["reel", "short"].includes(x.role)).length;
  const body = `<p class="lead">Leave the scenes you like, and swap the picture of any other or describe a small change to it, free. The words, the voice and every other scene stay the same, and a scene that fails keeps its picture.</p>
<details><summary>What can't be changed here</summary><p>The words and the voice are one recording mixed with the music, so changing a sentence means making the explainer again. Maps and charts are drawn from the facts, so they are not listed. A clip can be swapped, but a change inside it while it moves can't be made.${others ? " The Reels and Shorts keep the pictures they have." : ""}</p>${needs.map((n) => `<p>${n}</p>`).join("")}</details>${paid && before.some((b) => b.move || b.change) ? `<p class="muted">Everything you improved before is kept at no new cost, even if you untick it now. What your last round asked for is ticked.</p>` : ""}
<form method="post" action="/videos/${id}/improve/price" data-improve="${id}">${picks}<p class="row" data-review hidden><span data-count></span><button type="button" data-hide aria-pressed="false">Hide the good ones</button></p><div class="grid">${tiles}</div>
<div class="decide"><div class="row"><button class="main">Make these changes</button><span data-total aria-live="polite">Nothing is chosen yet.</span></div></div>${paid ? `<p class="muted"><small>${canPay ? "Moving shots and changes made by the paid AI cost money" : "Moving shots cost money"}: the prices are the services' own quotes or price lists, charged to your own ${esc([offer.video_ai, offer.edit_ai].filter(Boolean).join(" and "))} account. You see the exact total before anything starts.</small></p>` : ""}</form>`;
  return page("Fix scenes", "/videos", body, { msg, back });
}

/** The asks on the form: first a page that repeats the total, then (confirm=1) they are saved and the cloud starts. */
export async function improveSubmit(env: Env, id: number, f: FormData, who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  if (!v) return notFound();
  const offer = offerOf(v.metadata);
  if (!offer) return redirect(`/videos/${id}`, "This video's scenes can't be changed here.");
  if (!OPEN.includes(v.status)) return redirect(`/videos/${id}`, "Scenes can be changed only before the video is approved.");
  const busy = improvementOf(v);
  if (busy && ["asked", "running"].includes(busy.status)) return redirect(`/videos/${id}`, "These scenes are already being made.");
  const asks = asksOf(f, offer, busy, uploadsOf(v)), before = kept(busy);
  // a swap that was picked but not filled in is said, not dropped in silence
  const empty = offer.rows.find((r) => ["find", "own"].includes(String(f.get(`swap_${r.i}`))) && !asks.some((a) => a.i === r.i && a.swap));
  if (empty) return redirect(`/videos/${id}/improve`, f.get(`swap_${empty.i}`) === "own" ? `For the scene at ${clock(empty.start)}, upload a file and write who made it.` : `For the scene at ${clock(empty.start)}, write what to look for in English.`);
  const shown = busy?.status === "done" ? busy.shown?.asks ?? madeOf(busy.asks, busy.result?.shots) : [];
  if (!asks.length) return redirect(`/videos/${id}/improve`, shown.length ? "That is the original video. Use the button on the video's page to go back to it." : "Nothing is chosen yet. Swap a picture or describe a change first.");
  const cost = priced(offer, asks, before);
  if (!cost.moves && !cost.changes && busy?.using !== "original" && alike(asks, shown)) return redirect(`/videos/${id}/improve`, "Nothing new is chosen.");
  if (f.get("confirm") !== "1" && (cost.moves || cost.changes)) {  // free fixes start at once: they can be undone
    const field = (k: string, value: string) => `<input type="hidden" name="${k}" value="${esc(value)}">`;
    const hidden = asks.map((a) => a.swap ? ["swap", "words", "own", "credit"].map((k) => field(`${k}_${a.i}`, String(f.get(`${k}_${a.i}`) ?? ""))).join("") : `${a.move ? `<input type="hidden" name="move_${a.i}" value="1">` : ""}${a.change ? `<input type="hidden" name="change_${a.i}" value="${esc(a.change)}">${field(`how_${a.i}`, a.free ? "free" : "paid")}` : ""}`).join("");
    const what = [cost.moves ? count(cost.moves, "moving shot") : "", cost.changes ? count(cost.changes, "picture change") : ""].filter(Boolean).join(" and ");
    const rows = new Map(offer.rows.map((r) => [r.i, r]));
    const lines = asks.map((a) => {
      const r = rows.get(a.i)!, oldMove = keptMove(a, before), oldChange = oldMove || keptChange(a, before);
      const parts = [a.swap ? `${a.swap.kind === "own" ? "your own picture" : "another picture"} · free` : "", a.change ? `change: “${a.change}” · ${a.free ? "free" : oldChange ? "kept from before, no new cost" : `about ${money(offer.edit_usd as number)}`}` : "",
        a.move ? `make it move · ${oldMove ? "kept from before, no new cost" : money(r.move_usd as number)}` : ""].filter(Boolean).join("; then ");
      return `<li><b>${esc(clock(r.start))}</b> ${esc(parts)}</li>`;
    }).join("");
    return page("Confirm the price", "/videos", `<p class="lead">${esc(what)}: about <b>${esc(money(cost.usd))}</b>, at most <b>${esc(money(cost.most))}</b>, charged to your own AI accounts.</p>
<ul>${lines}</ul>
<p class="muted">At most is when every shot needs its second try: a shot the judge turns down is made once more with a corrected prompt, and the AI charges for both. A shot that still fails keeps its picture. These prices are for the moving shots and picture changes; if a paid AI is picked to direct or judge them on the AIs page, its calls are added on top and shown in the video's log.</p>
<form method="post" action="/videos/${id}/improve">${hidden}<input type="hidden" name="confirm" value="1"><button class="main">Make these, about ${esc(money(cost.usd))}</button></form>
<a class="btn" href="/videos/${id}/improve">Change the choice</a>`, { back: [`/videos/${id}/improve`, "Fix scenes"] });
  }
  const round = (busy?.round ?? 0) + 1;
  const files = jsonOr<FileEntry[]>(v.files, []);
  const original = busy?.original ?? files.find((f) => f.role === "original")?.key ?? files.find((f) => f.role === "long")?.key;
  const previous = busy?.status === "done" ? (busy.result?.key ?? busy.previous) : busy?.previous;
  const job: Improvement = { round, status: "asked", asks, usd: cost.usd, by: who, at: now(), made: before, original, previous, using: busy?.using, shown: busy?.shown };
  // one job at a time: a second tap, a second tab or a resent form finds this one already asked and starts nothing
  const saved = await env.DB.prepare(`UPDATE videos SET improve = ?, updated_at = ? WHERE id = ? AND improve = ? AND status IN (${OPEN.map(() => "?").join(", ")})`).bind(JSON.stringify(job), now(), id, v.improve ?? "", ...OPEN).run();
  if (!saved.meta.changes) return redirect(`/videos/${id}`, "These scenes are already being made.");
  const started = await dispatchImprove(env, (await getSettings(env)).github_ref, id, who);
  await did(env, `t:${v.topic_id}`, who, `Asked to change ${count(asks.length, "scene")}${cost.usd ? `, about ${money(cost.usd)} (at most ${money(cost.most)})` : ""}.`).run();
  if (!started.ok) {  // kept for the cloud's own check, as an explainer asked for by hand is
    await env.DB.prepare("UPDATE videos SET improve = ? WHERE id = ? AND improve = ?").bind(JSON.stringify({ ...job, waits: true, was: v.improve ?? "" }), id, JSON.stringify(job)).run();
    return redirect(`/videos/${id}`, `Saved. ${WAITS}`);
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
  const texts = job.using === which ? v.metadata : described(v.metadata, (old) => recredit(old, creditsOf(job, job.using !== "original"), creditsOf(job, which === "improved")));
  const saved = await env.DB.prepare("UPDATE videos SET files = ?, improve = ?, metadata = ?, updated_at = ? WHERE id = ? AND improve = ? AND files = ? AND metadata = ? AND status = ?")
    .bind(JSON.stringify(swapped), JSON.stringify({ ...job, using: which }), texts, now(), id, v.improve, v.files, v.metadata, v.status).run();
  if (!saved.meta.changes) return redirect(`/videos/${id}`, "This video changed just now. Look at it again first.");
  await did(env, `t:${v.topic_id}`, who, which === "original" ? "Went back to the original video." : "Switched to the improved video.").run();
  return redirect(`/videos/${id}`, which === "original" ? "The original video is back. The improved one is kept." : "The improved video is in use again.");
}

/** The credits of the improved video, or of the original. */
const creditsOf = (job: Improvement, improved: boolean): string => {
  const c = job.shown?.credits;
  return !c ? "" : improved ? c.after ?? (c.add ?? []).join("\n") : c.before ?? "";
};
/** The video's texts with its description changed. Saved in the same step as the files, so the two always belong together. */
function described(metadata: string, change: (old: string) => string): string {
  const meta = jsonOr<any>(metadata, {});
  return typeof meta.description === "string" ? JSON.stringify({ ...meta, description: change(meta.description) }) : metadata;
}

/** Calls off a request the cloud has not picked up yet. */
export async function improveCancel(env: Env, id: number, who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>(), job = v ? improvementOf(v) : null;
  if (!v || !job?.waits) return redirect(`/videos/${id}`, "It has already started.");
  const done = await env.DB.prepare("UPDATE videos SET improve = ?, updated_at = ? WHERE id = ? AND improve = ?").bind(job.was ?? "", now(), id, v.improve).run();
  if (!done.meta.changes) return redirect(`/videos/${id}`, "It has already started.");
  await did(env, `t:${v.topic_id}`, who, "Called off the scene changes.").run();
  return redirect(`/videos/${id}`, "Called off. The video is as it was.");
}

/** The next request that waits for the cloud's own check, handed out once. Someone who was removed is passed over. */
export async function nextWaiting(env: Env): Promise<{ id: number; person: string } | null> {
  const rows = (await env.DB.prepare(`SELECT id, improve FROM videos WHERE status IN (${OPEN.map(() => "?").join(", ")}) AND improve LIKE '%"waits":true%' ORDER BY updated_at`).bind(...OPEN).all<any>()).results;
  for (const v of rows) {
    const job = improvementOf(v);
    if (!job?.waits || job.status !== "asked") continue;
    if (job.by.startsWith("invite:") && !(await env.DB.prepare("SELECT 1 FROM invites WHERE name = ? AND revoked = 0").bind(job.by.slice(7)).first())) continue;
    const { waits, was, ...rest } = job;
    const taken = await env.DB.prepare("UPDATE videos SET improve = ? WHERE id = ? AND improve = ?").bind(JSON.stringify({ ...rest, at: now() }), v.id, v.improve).run();
    if (taken.meta.changes) return { id: v.id, person: by(job.by).toLowerCase() };
  }
  return null;
}

const answer = (data: unknown, status = 200): Response => Response.json(data, { status, headers: { "cache-control": "no-store" } });

/** A person's own picture or clip for one scene, sent as the request's body and passed straight to the file store. */
export async function improveUpload(request: Request, env: Env, id: number): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  const i = Number(new URL(request.url).searchParams.get("i") || "x"), offer = v ? offerOf(v.metadata) : null, job = v ? improvementOf(v) : null;
  if (!v || !offer?.rows.some((r) => r.i === i)) return answer({ error: "That scene is not here." }, 404);
  if (!OPEN.includes(v.status) || ["asked", "running"].includes(job?.status ?? "")) return answer({ error: "This video can't be changed right now." }, 409);
  const ext = TYPES[(request.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase()], size = Number(request.headers.get("content-length"));
  if (!ext) return answer({ error: "Send a JPG, PNG or WebP picture, or an MP4, MOV or WebM clip." }, 415);
  if (!request.body || !(size > 0)) return answer({ error: "That file is empty." }, 400);
  if (size > UPLOAD_MB * 1e6) return answer({ error: `That file is too large. The most is ${UPLOAD_MB} MB.` }, 413);
  if (uploadsOf(v).length >= UPLOADS) return answer({ error: "This video already has as many uploads as it can keep." }, 409);
  const key = `videos/${id}/own/${i}-${crypto.randomUUID()}.${ext}`;
  if (!(await putObject(env, key, request.body, size, request.headers.get("content-type")!))) return answer({ error: "The file store did not take it. Try again." }, 502);
  // listed with the video's files, so it is deleted with them
  const kept = await env.DB.prepare(`UPDATE videos SET files = json_insert(files, '$[#]', json(?)) WHERE id = ? AND improve = ? AND status IN (${OPEN.map(() => "?").join(", ")})`)
    .bind(JSON.stringify({ file: key.split("/").pop(), role: "own", key }), id, v.improve ?? "", ...OPEN).run();
  if (!kept.meta.changes) {
    await deleteKeys(env, [key]);
    return answer({ error: "This video was changed in the meantime. Load the page again." }, 409);
  }
  return answer({ key });
}

/** Marks one scene as good, or takes the mark away. */
export async function improveGood(env: Env, id: number, f: FormData): Promise<Response> {
  const i = Number(f.get("i") || "x"), v = await env.DB.prepare("SELECT metadata FROM videos WHERE id = ?").bind(id).first<any>();
  if (!v || !offerOf(v.metadata)?.rows.some((r) => r.i === i)) return answer({ error: "That scene is not here." }, 404);
  await env.DB.prepare(`UPDATE videos SET shots_ok = (SELECT json_group_array(x) FROM (SELECT value AS x FROM json_each(shots_ok) WHERE value != ?1${f.get("on") === "1" ? " UNION ALL SELECT ?1" : ""})) WHERE id = ?2`).bind(i, id).run();
  return answer({ ok: true });
}

/** For the engine: what was asked on one video. */
export async function engineImprovement(env: Env, id: number): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  const job = v ? improvementOf(v) : null;
  if (!v || !job) return Response.json({ error: "not found" }, { status: 404 });
  // kept: the parts the page priced as already made, which the engine must find in its store or stop before paying anything
  return Response.json({ topic_id: v.topic_id, profile: v.profile, round: job.round, asks: { shots: job.asks }, kept: job.made ?? [],
    credits_room: creditsRoom(String(jsonOr<any>(v.metadata, {}).description ?? "")), files: jsonOr(v.files, []), subjects: await engineSubjects(env) });
}

/** From the engine: how the improvement went. "done" with a key puts the new long video first and keeps the original. */
export async function engineImprovementReport(env: Env, id: number, body: any, tries = 5): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  const job = v ? improvementOf(v) : null;
  if (!v || !job) return Response.json({ error: "not found" }, { status: 404 });
  const status = String(body.status ?? "");
  if (!["running", "done", "failed"].includes(status)) return Response.json({ error: "unknown status" }, { status: 400 });
  const result = body.result && typeof body.result === "object" ? body.result : {};
  // a late report from an earlier round (one the page already showed as stopped) must not touch the round asked since
  if (body.round !== undefined && Number(body.round) !== job.round) return Response.json({ ok: true, ignored: "an earlier round" });
  if (!["asked", "running"].includes(job.status) && status === "running") return Response.json({ ok: true, ignored: "already ended" });
  let files = jsonOr<FileEntry[]>(v.files, []), shown = job.shown, drop: string[] = [], texts = v.metadata, fresher: number[] = [];
  const original = job.original ?? files.find((f) => f.role === "original")?.key ?? files.find((f) => f.role === "long")?.key;
  const fresh = status === "done" && typeof result.key === "string" && result.key.startsWith(`videos/${id}/`) && result.key !== original;
  if (fresh && OPEN.includes(v.status)) {
    const name = result.key.split("/").pop();
    // the first video is found by its own key and is never deleted; only the improved version this round replaces is
    const gone = job.previous && job.previous !== original && job.previous !== result.key ? job.previous : "";
    files = [{ file: name, role: "long", key: result.key }, ...files.filter((f) => f.key !== result.key && f.key !== gone)
      .map((f) => (f.role === "long" || f.role === "original" ? { ...f, role: f.key === original ? "original" : "older" } : f))];
    // the small pictures of the version this round replaces go with it
    const small = Object.entries(result.thumbs && typeof result.thumbs === "object" ? result.thumbs : {}).filter(([i, key]) => /^\d+$/.test(i) && typeof key === "string" && key.startsWith(`videos/${id}/improve/new/`)) as [string, string][];
    const old = files.filter((f) => f.role === "thumb" && !small.some(([, key]) => key === f.key)).map((f) => f.key);
    files = [...files.filter((f) => f.role !== "thumb"), ...small.map(([, key]) => ({ file: key.split("/").pop()!, role: "thumb", key }))];
    let credits: Credits | undefined = result.credits && typeof result.credits === "object" ? result.credits : undefined;
    const good = madeOf(job.asks, result.shots), was = job.shown?.asks ?? [];
    // a scene that looks different now has to be looked at again
    fresher = [...good.filter((a) => !was.some((b) => same(a, b))), ...was.filter((b) => !good.some((a) => a.i === b.i))].map((a) => a.i);
    const from = creditsOf(job, job.using === "improved");
    texts = described(v.metadata, (now) => {
      if (credits?.add && credits.after === undefined) {  // an older video: only new lines, so remember which of them really were new
        const first = from ? recredit(now, from, "") : now, have = new Set(first.split(/\r?\n/).map((l) => l.trim()));
        credits = { add: credits.add.filter((l) => !have.has(String(l).trim())) };
        return recredit(first, "", credits.add!.join("\n"));
      }
      // the first swap: the credits it replaces are the ones the video was made with
      return recredit(now, from || credits?.before || "", credits?.after ?? (from && job.shown?.credits?.before || ""));
    });
    shown = { asks: good, thumbs: Object.fromEntries(small), credits };
    drop = [gone, ...old].filter(Boolean);
  }
  if (typeof result.cache_key === "string" && result.cache_key === `videos/${id}/improve-cache.tar` && !files.some((f) => f.key === result.cache_key)) {
    files = [...files, { file: "improve-cache.tar", role: "cache", key: result.cache_key }];
  }
  // parts the engine could not find in its store are no longer free: the next round prices them and asks again
  const lost = Array.isArray(result.lost) ? result.lost.map(Number) : [];
  // a swap whose store was not saved stays listed: the engine then says it is gone, and never shows another picture in silence
  const made = status !== "running" && Array.isArray(result.shots) ? union(job.made ?? [], madeOf(job.asks, result.shots).filter((a) => a.swap || result.cache_saved !== false)) : job.made ?? [];
  // one step, and only on the video as it was read: whatever was tapped or saved meanwhile is looked at again first
  const saved = await env.DB.prepare(`UPDATE videos SET improve = ?, files = ?, metadata = ?, shots_ok = (SELECT json_group_array(value) FROM json_each(shots_ok) WHERE value NOT IN (SELECT value FROM json_each(?))), updated_at = ?
    WHERE id = ? AND improve = ? AND files = ? AND metadata = ? AND status = ?`)
    .bind(JSON.stringify({ ...job, status, result, original, shown, made: made.filter((a) => !lost.includes(a.i)),
      // the wait for a stuck job counts from when it started running, not from when it was queued
      at: status === "running" ? now() : job.at,
      using: fresh && OPEN.includes(v.status) ? "improved" : job.using }), JSON.stringify(files), texts, JSON.stringify(fresher), now(), id, v.improve, v.files, v.metadata, v.status).run();
  if (!saved.meta.changes) return tries > 1 ? engineImprovementReport(env, id, body, tries - 1) : Response.json({ error: "this video kept changing" }, { status: 409 });
  if (drop.length) await deleteKeys(env, drop);  // only once nothing points at them any more
  if (status !== "running") await did(env, `t:${v.topic_id}`, "", status === "done" ? (result.key ? `${count((result.changed ?? []).length, "scene")} changed.` : "No scene could be changed; the video is as it was.") : `Changing scenes stopped: ${String(result.note ?? "")}`).run();
  return Response.json({ ok: true });
}

/** Every stored key of a video's improvements, for deleting its files: the kit, the small pictures, the improved videos. */
export function improveKeys(v: any): string[] {
  const files = jsonOr<FileEntry[]>(v.files, []), offer = offerOf(v.metadata);
  const folder = files.find((f) => f.role === "thumbs" && f.key);
  return folder && offer ? offer.rows.filter((r) => r.thumb).map((r) => `${folder.key}/${r.thumb.replace(/^thumbs\//, "")}`) : [];
}

export const deleteImproveKeys = (env: Env, v: any): Promise<string[]> => deleteKeys(env, improveKeys(v));
