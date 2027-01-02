// Every stage of an explainer on its own page: what is done, what it made (to read, hear and see), where it stopped and why, and
// which AI did each step beside the one that was chosen. The engine sends it while it works (src/autopilot/engine/saver.py).
import { lasted } from "./activity";
import { aiName, EXPLAINER_JOBS } from "./ais";
import { signedUrl } from "./store";
import { count, esc, live } from "./ui";
import { plain } from "./words";

interface Used { ok: number; failed: number; why?: string }
interface Sound { file: string; engine: string; voice?: string; seconds?: number; why?: string }
interface Scene { start: number; end: number; said: string; wanted: string; how: string; score?: number; changed?: string; by?: string; file?: string }
export interface Parts {
  stages?: Record<string, { start?: string; end?: string }>; ais?: Record<string, Record<string, Used>>; chosen?: Record<string, string>;
  voice?: Sound; reels_voice?: Sound; takes?: Sound[]; scenes?: Scene[]; sources?: { title: string; url: string }[]; files?: string[]; kit?: boolean; redo?: string;
}
export interface Made { id: number; making: boolean; paused?: boolean; script: any; files: { file: string; role: string; key: string }[]; issues: Issue[]; parts: Parts }
export interface Issue { check?: string; detail?: string }

const list = <T>(v: unknown): T[] => (Array.isArray(v) ? v : []);
const SAFE = /^(?!.*\.\.)[\w./-]{1,120}$/;  // a name the engine sent, before it becomes part of a store key
export const partKey = (id: number, file: unknown): string => (typeof file === "string" && SAFE.test(file) ? `videos/${id}/parts/${file}` : "");
export const partKeys = (id: number, parts: Parts): string[] => list<string>(parts.files).map((f) => partKey(id, f)).filter(Boolean);

// ---------- why it stopped ----------

const SCRIPT_CHECKS = ["claims", "similarity", "limits", "facts", "policy"];
/** The script can be gone on with: it is there, and nothing was found wrong with its words. */
export const scriptStands = (script: any, issues: Issue[]): boolean => list(script?.sections).length > 0 && !issues.some((i) => SCRIPT_CHECKS.includes(String(i?.check)));

const REASONS: [RegExp, string][] = [
  [/VoiceError.*(does not match the script|missing or cut short|words heard)/is, "The voice was recorded, but the check that listens to it turned the recordings down, so it stopped."],
  [/VoiceError.*(429|quota|allowance|daily)/is, "The voice AI's free allowance for the day is used up, so the script couldn't be read aloud."],
  [/VoiceError/i, "None of the voice AIs could read the script aloud, so it stopped."],
  [/every model failed.*daily quota/is, "Every AI that could do this step has used up its free allowance for today."],
  [/every model failed|AllModelsFailed/i, "None of the AIs that could do this step gave an answer."],
  [/picture-relevance model|CLIP/, "The tool that checks pictures couldn't be loaded, so it stopped before using unchecked pictures."],
  [/no model could check pictures/i, "No AI was free to check the pictures, so it stopped before using unchecked ones."],
  [/stopped before it finished/i, "The cloud machine stopped before the video was finished. It may have run out of time."],
  [/upload failed/i, "The video was made, but it couldn't be stored."],
  [/video maker exit/i, "The video maker stopped before it could say why. The log below shows its last steps."],
  [/ffmpeg|CalledProcessError/i, "Putting the picture and sound together failed."],
  [/Timeout|ConnectError|ConnectionError|HTTP 5\d\d/i, "A service it needs didn't answer in time."],
];
/** The same for a job that isn't a video. */
export const plainRun = (detail: string): string => plainIssue({ check: "run", detail });
const WORDS: Record<string, string> = { claims: "A claim in the script isn't backed by its source", similarity: "The script is too close to its sources or to an earlier video", limits: "The script or its details are outside the limits", facts: "A fact in the script looks wrong", policy: "The script may break YouTube's rules" };

/** One problem in plain words. Problems that are sentences already stay as they are. */
export function plainIssue(i: Issue): string {
  const check = String(i?.check ?? ""), detail = String(i?.detail ?? "");
  if (WORDS[check]) return `${WORDS[check]}: ${detail}`;
  if (check === "run" || check === "media") return REASONS.find(([re]) => re.test(detail))?.[1] ?? (/^\w*(Error|Exception|Interrupt|Exit)\b/.test(detail) ? "Something in the program itself broke. It wasn't anything you did." : plain(detail));
  return /^qa:/.test(check) ? plain(detail) : `${check}: ${detail}`;
}
export const issueItems = (issues: Issue[]): string => [...new Set(issues.map(plainIssue))].map((t) => `<li>${esc(t)}</li>`).join("");
/** The exact messages behind the plain ones, for whoever looks into it. */
export function exact(issues: Issue[]): string {
  const hidden = issues.filter((i) => i?.detail && !plainIssue(i).includes(String(i.detail)));
  return hidden.length ? `<details><summary>The exact message</summary><pre>${hidden.map((i) => esc(i.detail)).join("\n")}</pre></details>` : "";
}

// ---------- the stages ----------

const STAGES: [string, string, string][] = [
  ["ais", "Check the AIs", "Sees which AIs answer"], ["sources", "Read the sources", "Finds and reads the pages the facts come from"],
  ["script", "Write the script", "Writes it, then checks every claim"], ["plan", "Plan the pictures", "Describes a picture for every phrase"],
  ["voice", "Record the voice", "Reads the script aloud, then listens to check it"], ["pictures", "Choose the pictures", "Finds a picture for every scene and checks it"],
  ["video", "Put the video together", "Joins pictures, voice, captions and music"], ["reels", "Make the reels", "The short upright videos"]];
export type State = "done" | "now" | "wait" | "stop" | "none";

function states(m: Made): Record<string, State> {
  const p = m.parts, has = (...roles: string[]) => !m.making && m.files.some((f) => roles.includes(f.role)), sections = list<any>(m.script?.sections);
  const done: Record<string, boolean> = {
    sources: list(p.sources).length > 0 || sections.length > 0, script: scriptStands(m.script, m.issues), plan: sections.some((s) => list(s?.shots).length),
    voice: Boolean(p.voice) || has("long"), pictures: list(p.scenes).length > 0 || has("long"), video: has("long"), reels: has("reel", "short") };
  done.ais = Boolean(p.stages?.ais?.end) || Object.values(done).some(Boolean);
  const first = STAGES.find(([k]) => !done[k])?.[0], out: Record<string, State> = {};
  for (const [k] of STAGES) out[k] = done[k] ? "done" : m.making ? (p.stages?.[k]?.start ? "now" : "wait") : k === first && !has("long") ? (m.paused ? "wait" : "stop") : "none";
  return out;
}
export const LABEL: Record<State, string> = { done: "Done", now: "Working now", wait: "Waiting", stop: "Stopped here", none: "Not made" };
export const DOT: Record<State, string> = { done: "ok", now: "now", wait: "", stop: "bad", none: "" };
export const time = (s: number): string => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const engine = (s: Sound): string => aiName(s.engine.includes(":") ? s.engine : `${s.engine === "kokoro" ? "local" : "gemini"}:${s.engine}`);

async function sound(link: (f: string) => Promise<string>, s: Sound, title: string, note = ""): Promise<string> {
  const url = await link(s.file);
  return `<div class="idea"><b>${esc(title)}</b> <small>${esc([engine(s), s.voice, s.seconds ? time(s.seconds) : ""].filter(Boolean).join(", "))}</small>${note ? `<p class="bad">${esc(note)}</p>` : ""}${url ? `<audio controls preload="none" src="${esc(url)}"></audio>` : `<p class="muted">The recording isn't stored any more.</p>`}</div>`;
}

/** What a stage made, to look at. "" when there is nothing yet. */
async function shown(stage: string, m: Made, link: (f: string) => Promise<string>): Promise<string> {
  const p = m.parts, sections = list<any>(m.script?.sections);
  if (stage === "sources") return list<{ title: string; url: string }>(p.sources).length ? `<ul>${p.sources!.map((s) => `<li>${/^https?:\/\//.test(s.url) ? `<a href="${esc(s.url)}" rel="noreferrer">${esc(s.title || s.url)}</a>` : esc(s.title || s.url)}</li>`).join("")}</ul>` : "";
  if (stage === "script") return sections.map((s, i) => {
    const claims = list<any>(s?.claims);
    return `<div class="idea"><b>Part ${i + 1}</b>${s?.heading ? ` <small>${esc(s.heading)}</small>` : ""}<p>${esc(s?.narration)}</p>${claims.length ? `<details><summary>${count(claims.length, "source")}</summary><ul>${claims.map((c) => `<li>${esc(c?.text)}<br><small>${esc(c?.source_url)}<br>&ldquo;${esc(c?.quote)}&rdquo;</small></li>`).join("")}</ul></details>` : ""}</div>`;
  }).join("");
  if (stage === "plan") return sections.some((s) => list(s?.shots).length) ? sections.map((s, i) => `<div class="idea"><b>Part ${i + 1}</b><ol>${list<string>(s?.shots).map((x) => `<li>${esc(x)}</li>`).join("")}</ol></div>`).join("") : "";
  if (stage === "voice") return [p.voice ? await sound(link, p.voice, "The whole video") : "", p.reels_voice ? await sound(link, p.reels_voice, "The reels") : "",
    ...await Promise.all(list<Sound>(p.takes).map((t, i) => sound(link, t, `Turned down, take ${i + 1}`, `Why: ${t.why ?? "it didn't match the script"}`)))].join("");
  if (stage === "pictures") {
    const scenes = await Promise.all(list<Scene>(p.scenes).map(async (s, i) => {
      const url = s.file ? await link(s.file) : "";
      return `<figure class="scene">${url ? `<img src="${esc(url)}" alt="" loading="lazy">` : `<span class="blank">${s.file ? "Not stored any more" : "Title card"}</span>`}<figcaption><b>${i + 1}</b> <small>${time(s.start)} to ${time(s.end)}</small><p>${esc(s.said)}</p><small>Wanted: ${esc(s.wanted)}${s.score !== undefined ? `<br>Fit: ${esc(s.score)} of 10` : ""}${s.by ? `<br>From: ${esc(s.by)}` : ""}</small></figcaption></figure>`;
    }));
    return scenes.length ? `<div class="scenes">${scenes.join("")}</div>` : "";
  }
  if (stage === "reels") return list<any>(m.script?.reels).map((r) => `<div class="idea"><b>${esc(r?.title)}</b><p>${esc([r?.hook, ...list(r?.lines), r?.cliffhanger].filter(Boolean).join(" "))}</p></div>`).join("");
  return "";
}

/** The stages from first to last, each opening to what it made. */
export async function stagesPanel(env: Parameters<typeof signedUrl>[0], m: Made): Promise<string> {
  const now = states(m), link = async (f: string) => { const key = partKey(m.id, f); return key ? signedUrl(env, key) : ""; };
  const rows = await Promise.all(STAGES.map(async ([k, name, does]) => {
    const t = m.parts.stages?.[k], took = t?.start && t.end && now[k] === "done" ? `, took ${lasted(Date.parse(t.end) - Date.parse(t.start))}` : "";
    const state = k === "script" && !m.making && !scriptStands(m.script, m.issues) && list(m.script?.sections).length ? "stop" : now[k];
    const inner = await shown(k, m, link);
    const head = `<span class="dot ${DOT[state]}"></span><span class="what"><b>${name}</b><small>${does}</small></span><em class="${DOT[state]}">${m.paused && state === "wait" ? "Paused here" : LABEL[state]}<small>${took.replace(/^, /, "")}</small></em>`;
    // refreshed only when its content changes, so a recording that is playing isn't cut off
    const sign = [state, m.paused, took, k === "voice" ? [m.parts.voice, m.parts.reels_voice, m.parts.takes] : k === "pictures" ? m.parts.scenes?.length : inner.length];
    return live(`stage-${k}`, inner ? `<details data-stage="${k}"${state === "stop" ? " open" : ""}><summary>${head}</summary>${inner}</details>` : `<div class="bare">${head}</div>`, JSON.stringify(sign));
  }));
  return `<h2 id="stages">Every stage</h2><p class="muted">Tap a stage to see what it made.</p><div class="card stages">${rows.join("")}</div>`;
}

// ---------- the AIs: chosen and used ----------

export function choicesPanel(parts: Pick<Parts, "ais" | "chosen">, jobs = EXPLAINER_JOBS): string {
  if (!parts.ais || !Object.keys(parts.ais).length) return "";
  const chosen = parts.chosen ?? {};
  const rows = jobs.filter((j) => parts.ais![j.id] || chosen[j.id]).map((j) => {
    const all = Object.entries(parts.ais![j.id] ?? {}), did = all.filter(([, u]) => u.ok > 0), not = all.filter(([, u]) => u.why && (u.failed || !u.ok));
    const mine = chosen[j.id], kept = mine && did.some(([ai]) => ai === mine);
    return `<div class="idea"><b>${esc(j.name)}</b><p>${mine ? `You chose <b>${esc(aiName(mine))}</b>.` : "Automatic."} ${did.length ? `Done by ${did.sort((a, b) => b[1].ok - a[1].ok).map(([ai, u]) => `<b>${esc(aiName(ai))}</b> (${count(u.ok, "request")})`).join(", then ")}.` : "No AI has finished this step."}</p>
      ${mine && !kept && did.length ? `<p class="bad">Your choice wasn't used.</p>` : ""}${not.length ? `<ul>${not.map(([ai, u]) => `<li>${esc(aiName(ai))}${u.failed ? ` failed ${u.failed === 1 ? "once" : `${u.failed} times`}` : " was skipped"}: ${esc(u.why)}.${/key/i.test(u.why ?? "") ? ` <a href="/team">Fix the key</a>` : ""}</li>`).join("")}</ul>` : ""}</div>`;
  }).join("");
  return rows ? `<h2>The AIs you chose, and who did the work</h2>${live("choices", `<div class="card">${rows}</div><p class="muted">When an AI fails, the next best free one takes over. <a href="/ais">Change your choices</a></p>`)}` : "";
}
