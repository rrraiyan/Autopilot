// An episode on its own page, in the same layout as an explainer (stages.ts): what happened, every stage, and every scene with
// each line's picture and recording. The engine sends it while it works (src/autopilot/sitcom/kept.py); the files are in the
// private storage and are linked only when the browser asks for one.
import { lasted } from "./activity";
import type { EpisodeRow } from "./episodes";
import { scriptOf } from "./script";
import { signedUrl } from "./store";
import type { Env } from "./db";
import { DOT, LABEL, Parts, State, time } from "./stages";
import { count, esc, form, live } from "./ui";
import { plain, readable } from "./words";

interface Line { n?: number; who: string; text: string; mood?: string; voice?: string; key?: string; seconds?: number; still?: string }
interface Take { file: string; who: string; why: string }
export interface Kept extends Omit<Parts, "scenes" | "takes"> { scenes?: { place: string; lines: Line[] }[]; takes?: Take[]; judges?: string }

const list = <T>(v: unknown): T[] => (Array.isArray(v) ? v : []);
export const keptOf = (v: unknown): Kept => { try { const p = JSON.parse(String(v || "{}")); return p && typeof p === "object" && !Array.isArray(p) ? p : {}; } catch { return {}; } };
const FILE = /^(voices|stills|turned-down)\/(?!.*\.\.)[\w.-]{1,120}\.(wav|jpg)$/;
const MAX = 600_000; // characters of JSON

/** What the engine sent, ready to be stored; null if it isn't that. */
export function partsFrom(body: unknown): string | null {
  const ok = body && typeof body === "object" && !Array.isArray(body) && ["scenes", "takes"].every((k) => (body as any)[k] === undefined || Array.isArray((body as any)[k]));
  const text = ok ? JSON.stringify(body) : "";
  return text && text.length <= MAX ? text : null;
}

/** One recording or picture of an episode: a short-lived link to the private storage. Null when the name is not one of its own. */
export async function keptFile(env: Env, id: string, file: string): Promise<Response | null> {
  const url = FILE.test(file) ? await signedUrl(env, `shows/out/${id}/${file}`) : "";
  return url ? new Response(null, { status: 302, headers: { location: url, "cache-control": "private, max-age=600" } }) : null;
}
const src = (e: EpisodeRow, file?: string): string => (file && FILE.test(file) ? `/episodes/${encodeURIComponent(e.id)}/kept/${file}` : "");

// ---------- the stages ----------

const STAGES: [string, string, string][] = [
  ["script", "Write the script", "Written from the idea, then scored by the judges"], ["check", "Check the story", "Looks for holes in the story and fixes them"],
  ["voices", "Record the voices", "Records every line, then listens to check it"], ["pictures", "Get the pictures ready", "The places and people of this episode"],
  ["drawing", "Draw the video", "Draws and moves every scene, and adds the sound"], ["shorts", "Make the Shorts", "Picks the best moments"]];

/** Which stage the episode is in. Episodes made before the stages were kept only know their rough step. */
function current(e: EpisodeRow, p: Kept): number {
  const t = p.stages ?? {};
  if (e.stage === "done") return 6;
  if (e.stage !== "render") return { script: 0, logic: 1, voices: 2 }[e.stage] ?? 0;
  return t.drawing?.end ? 5 : t.drawing?.start || !t.pictures?.start || t.pictures.end ? 4 : 3;
}

function states(e: EpisodeRow, p: Kept, silent: boolean, shorts: number): Record<string, State> {
  const at = current(e, p), out: Record<string, State> = {};
  const here: State = silent || ["stopped", "failed", "rejected"].includes(e.status) ? "stop" : e.status === "running" ? "now" : "wait";
  STAGES.forEach(([k], i) => {
    const t = p.stages?.[k];
    if (i === 5 && at === 6) out[k] = t?.end || shorts ? "done" : t?.start ? "stop" : "none";
    else out[k] = i < at || (i > at && t?.end) ? "done" : i === at ? here : ["queued", "running", "waiting", "paused", "script_ready"].includes(e.status) && !silent ? "wait" : "none";
  });
  return out;
}

const names = (k: string): string => esc(k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()));

/** What a stage made, to look at. "" when there is nothing yet. */
function shown(stage: string, e: EpisodeRow, p: Kept, extra: { facts: string; shorts: number }): string {
  const lines = list<{ lines: Line[] }>(p.scenes).flatMap((s) => list<Line>(s.lines)), spoken = lines.filter((l) => l.voice);
  if (stage === "script") return [e.script ? `<p><a href="/episodes/${encodeURIComponent(e.id)}/script">Read the whole script</a></p>` : lines.length ? `<p>${count(lines.length, "line")} in ${count(p.scenes!.length, "scene")}. Every scene is below.</p>` : "",
    p.judges ? `<details><summary>What the judges said</summary>${readable(p.judges)}</details>` : "", extra.facts].join("");
  if (stage === "check") return e.logic_report ? readable(e.logic_report) : "";
  if (stage === "voices") {
    const by = new Map<string, number[]>();
    for (const l of spoken) by.set(l.who, [...(by.get(l.who) ?? []), l.seconds ?? 0]);
    return `${by.size ? `<ul>${[...by].map(([who, s]) => `<li><b>${esc(who)}</b> ${count(s.length, "line")}, ${time(s.reduce((a, b) => a + b, 0))}</li>`).join("")}</ul><p class="muted">Each line plays in its scene below.</p>` : ""}${list<Take>(p.takes).map((t, i) =>
      `<div class="idea"><b>Turned down, recording ${i + 1}</b> <small>${names(String(t.who))}</small><p class="bad">Why: ${esc(t.why || "it didn't match the script")}</p>${src(e, t.file) ? `<audio controls preload="none" src="${esc(src(e, t.file))}"></audio>` : ""}</div>`).join("")}`;
  }
  if (stage === "shorts" && extra.shorts) return `<p><a href="#shorts">${count(extra.shorts, "Short")} below</a></p>`;
  return "";
}

/** The stages from first to last, then every scene, each opening to what it holds. */
export function keptPanel(e: EpisodeRow, p: Kept, silent: boolean, extra: { facts: string; shorts: number }): string {
  const now = states(e, p, silent, extra.shorts);
  const rows = STAGES.map(([k, name, does]) => {
    const t = p.stages?.[k], state = now[k], took = t?.start && t.end && state === "done" ? `took ${lasted(Date.parse(t.end) - Date.parse(t.start))}` : "";
    const inner = shown(k, e, p, extra), label = state === "wait" && k === STAGES[Math.min(5, current(e, p))][0] && e.status === "paused" ? "Paused here" : LABEL[state];
    const head = `<span class="dot ${DOT[state]}"></span><span class="what"><b>${name}</b><small>${does}</small></span><em class="${DOT[state]}">${label}<small>${took}</small></em>`;
    return live(`stage-${k}`, inner ? `<details data-stage="${k}"${state === "stop" ? " open" : ""}><summary>${head}</summary>${inner}</details>` : `<div class="bare">${head}</div>`, `${label}${took}${inner.length}`);
  }).join("");
  return `<h2 id="stages">Every stage</h2><p class="muted">Tap a stage to see what it made.</p><div class="card stages">${rows}</div>${scenes(e, p)}`;
}

function scenes(e: EpisodeRow, p: Kept): string {
  const all: { place: string; lines: Line[] }[] = list<any>(p.scenes).length ? p.scenes! : list<any>(scriptOf(e)?.scenes);
  if (!all.length) return "";
  const rows = all.map((s, i) => {
    const ls = list<Line>(s.lines), made = ls.filter((l) => l.voice).length, drawn = ls.filter((l) => l.still).length, secs = ls.reduce((n, l) => n + (l.seconds ?? 0), 0);
    const inner = ls.map((l) => `<div class="said">${src(e, l.still) ? `<img src="${esc(src(e, l.still))}" alt="" loading="lazy">` : ""}<div><b>${esc(l.who)}</b>${l.mood ? ` <small>${esc(l.mood)}</small>` : ""}<p>${esc(l.text)}</p>${src(e, l.voice) ? `<audio controls preload="none" src="${esc(src(e, l.voice))}"></audio>` : ""}</div></div>`).join("");
    const note = [count(ls.length, "line"), secs ? time(secs) : "", made ? (made === ls.length ? "all recorded" : `${made} recorded`) : "", drawn ? "drawn" : ""].filter(Boolean).join(", ");
    return live(`scene-${i}`, `<details data-scene="${i}"><summary><span class="what"><b>Scene ${i + 1}: ${names(String(s.place ?? ""))}</b><small>${note}</small></span></summary>${inner}</details>`, `${made}.${drawn}.${inner.length}`);
  }).join("");
  return `<h2 id="scenes">Every scene</h2><p class="muted">Tap a scene to read, hear and see each line.</p><div class="card stages">${rows}</div>`;
}

// ---------- what happened, and the ways on ----------

export const REDO = /^(voices|voices:[\w-]{1,40}|pictures|drawing|shorts)$/;
const ASKED_FOR: Record<string, string> = { voices: "record all the voices again", pictures: "add the movement and music again", drawing: "draw the video again", shorts: "make the Shorts again" };
export const redoWords = (what: string): string => ASKED_FOR[what] ?? `record ${what.slice(7).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())}'s voice again`;

/** The parts that can be made again without touching the rest. Nothing before there is a checked script. */
export function redoable(e: EpisodeRow, p: Kept): string[] {
  if (!["stopped", "failed", "awaiting_approval", "approved"].includes(e.status) || e.resume || e.rerun) return [];
  const done = e.stage === "done", spoken = list<{ lines: Line[] }>(p.scenes).flatMap((s) => list<Line>(s.lines)).filter((l) => l.voice), drawn = done || Boolean(p.stages?.drawing?.end);
  // a finished episode has every part, also one made before its page was told about them
  return [...(spoken.length || done ? ["voices", ...[...new Set(spoken.map((l) => l.key).filter((k): k is string => Boolean(k && REDO.test(`voices:${k}`))))].map((k) => `voices:${k}`)] : []), ...(drawn ? ["pictures", "drawing", "shorts"] : [])];
}

const DOES: Record<string, string> = { voices: "Keeps the script. The video is drawn again to fit.", pictures: "Keeps the script and the voices. Chooses anew who walks, hugs or holds something, the music, the weather and what fills the screen, then draws the video.", drawing: "Keeps the script, the voices, the movement and the music.", shorts: "Keeps the episode as it is." };
const way = (action: string, name: string, does: string, main = false, value = "") =>
  `<form method="post" action="${action}">${value ? `<input type="hidden" name="part" value="${esc(value)}">` : ""}<button class="way${main ? " main" : ""}"><b>${esc(name)}</b><small>${esc(does)}</small></button></form>`;
export function redoFold(e: EpisodeRow, p: Kept, open = false): string {
  const can = redoable(e, p), base = `/episodes/${encodeURIComponent(e.id)}/redo`, title = (w: string) => redoWords(w).replace(/^./, (c) => c.toUpperCase());
  return can.length ? `<details${open ? " open" : ""} id="again"><summary>Make one part again</summary>${can.map((w) => way(base, title(w), DOES[w] ?? "Keeps the script and everyone else's voice. The video is drawn again to fit.", false, w)).join("")}</details>` : "";
}

const RUN = /https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+/g;
/** GitHub's own log of the run that did the work, from the episode's technical log. */
export const runLink = (log: string): string => { const url = (log.match(RUN) ?? []).at(-1); return url ? `<p><a href="${esc(url)}" target="_blank" rel="noopener noreferrer">The cloud's own log of this run, on GitHub</a></p>` : ""; };

/** Why an episode stopped, in plain words, the exact message behind them, and every way on. */
export function happened(e: EpisodeRow, p: Kept, silent: string, canEdit: boolean): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`, stopped = ["stopped", "failed"].includes(e.status);
  if (!stopped && !silent) return "";
  const why = silent ? `${silent} No reason was given.` : plain(e.detail) || "It stopped without saying why. The stages below show how far it got.";
  const tail = e.log.trim().split("\n").slice(-12).join("\n"), hasScript = Boolean(p.scenes?.length || e.script), old = Boolean(e.video_key);
  const go = e.resume ? `<p><span class="chip running">${e.redo ? `In line to ${esc(redoWords(e.redo))}` : "Continue asked"}</span></p>`
    : `${canEdit ? `<a class="btn main" href="${base}/script">Change the script</a>` : ""}${way(`${base}/continue`, "Continue", hasScript ? "Goes on from where it stopped. Keeps the script and every recording that passed." : "No script was saved yet, so it starts with the writing.", !canEdit)}${old ? way(`${base}/keep`, "Keep the earlier version", "The video that was finished before is still here. Nothing new is made.") : ""}${redoFold(e, p)}`;
  return `<section class="card" id="happened"><h2 style="margin-top:0">What happened</h2><ul><li>${esc(why)}</li></ul>${/\bkey\b|signed in/i.test(why) ? `<p><a href="/team">Fix the key</a></p>` : ""}
    ${hasScript && !e.resume ? `<p>The script is finished and safe.</p>` : ""}${tail ? `<details><summary>The exact message</summary><pre>${esc(tail)}</pre>${runLink(e.log)}</details>` : ""}${go}${!e.resume && stopped ? form(`${base}/reject`, "Drop it", "quiet") : ""}</section>`;
}
