// Fix scenes: every scene of a finished episode with its pictures, its voices and a way to change just that. What is asked is kept in
// `fixes` until the engine takes it (src/autopilot/sitcom/kept.py); everything that isn't asked for stays as it is.
import type { Env } from "./db";
import { askRedo, type EpisodeRow } from "./episodes";
import { keptOf, type Kept, type Line, redoable, scenesOf, src } from "./kept";
import { signedUrl } from "./store";
import { count, esc, form, notFound, page, redirect } from "./ui";

export type Fix = { scene: number; change: string } | { line: number; say?: string; text?: string };
const MOST = 40;
const clip = (v: unknown, n: number): string => String(v ?? "").replace(/\s+/g, " ").trim().slice(0, n);
const title = (k: unknown): string => esc(String(k ?? "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()));
export const fixesOf = (v: unknown): Fix[] => { try { const x = JSON.parse(String(v || "[]")); return Array.isArray(x) ? x : []; } catch { return []; } };

/** What is asked for, in words: "change 2 scenes and 1 line". */
export function fixWords(fixes: Fix[]): string {
  const scenes = fixes.filter((f) => "scene" in f).length, lines = fixes.length - scenes;
  return `change ${[scenes ? count(scenes, "scene") : "", lines ? count(lines, "line") : ""].filter(Boolean).join(" and ") || "scenes"}`;
}

/** Each scene's lines with their numbers in the whole episode. */
function numbered(e: EpisodeRow, p: Kept): { place: string; lines: (Line & { n: number })[] }[] {
  let n = 0;
  return scenesOf(e, p).map((s) => ({ place: s.place, lines: s.lines.map((l) => ({ ...l, n: n++ })) }));
}

/** What the form holds that differs from how it is now. */
export function asked(all: ReturnType<typeof numbered>, get: (k: string) => string | null): Fix[] {
  return all.flatMap((s, i): Fix[] => {
    const change = clip(get(`c${i}`), 600);
    return [...(change || get(`o${i}`) ? [{ scene: i, change }] : []), ...s.lines.flatMap((l): Fix[] => {
      const text = clip(get(`t${l.n}`), 400), say = clip(get(`s${l.n}`), 200), other = Boolean(text && text !== clip(l.text, 400));
      return other || say || get(`a${l.n}`) ? [{ line: l.n, ...(other ? { text } : {}), ...(say || !other ? { say } : {}) }] : [];
    })];
  });
}

/** What came of the last change, for the page. "" when there was none. */
export const cameOf = (p: Kept, scene?: number): string => (p.changed ?? []).filter((c) => scene === undefined || c.scene === scene).map((c) =>
  `<div class="hole"><b>Scene ${Number(c.scene) + 1}</b>${c.asked ? ` <small>You asked: ${esc(c.asked)}</small>` : ""}${c.did ? `<br>${esc(c.did)}` : ""}${c.cannot ? `<br><span class="bad">Not done:</span> ${esc(c.cannot)}` : ""}</div>`).join("");

export async function scenesPage(env: Env, id: string, msg: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return notFound("/episodes", "See all episodes");
  const base = `/episodes/${encodeURIComponent(id)}`, p = keptOf(e.parts), all = numbered(e, p), back: [string, string] = [base, e.title || "The episode"];
  if (!redoable(e, p).includes("scenes")) {
    const why = e.resume ? `It is in line to ${fixWords(fixesOf(e.fixes))}. You can change more when that is done.` : e.stage !== "done" ? "Scenes can be changed when the episode is finished."
      : all.length ? "This episode is closed, so its scenes can't be changed." : "This page has no scenes yet. Make one part of the episode again, and they appear here.";
    return page("Fix scenes", "/episodes", `<p class="lead">${esc(why)}</p>`, { msg, back });
  }
  const video = (e.video_key ? await signedUrl(env, e.video_key) : "") || e.video_url;
  const cards = all.map((s, i) => {
    const ls = s.lines, from = ls[0]?.at, next = all[i + 1]?.lines[0]?.at, still = ls.find((l) => l.still);
    const watch = video && from !== undefined ? `<video controls playsinline preload="none"${still ? ` poster="${esc(src(e, still.still))}"` : ""} src="${esc(video)}#t=${from}${next === undefined ? "" : `,${next}`}"></video>` : "";
    const rows = ls.map((l) => `<div class="said">${src(e, l.still) ? `<img src="${esc(src(e, l.still))}" alt="" loading="lazy">` : ""}<div><b>${esc(l.who)}</b>${l.mood ? ` <small>${esc(l.mood)}</small>` : ""}<p>${esc(l.text)}</p>
      ${src(e, l.voice) ? `<audio controls preload="none" src="${esc(src(e, l.voice))}"></audio>` : ""}
      <details data-fix><summary>Change this line</summary><label class="check"><input type="checkbox" name="a${l.n}" value="1"> Say it again</label>
      <label>How should it sound? <small>optional</small><input type="text" name="s${l.n}" maxlength="200" placeholder="Slower, close to tears"></label>
      <label>The words<textarea name="t${l.n}" rows="2" maxlength="400" data-was="${esc(l.text)}">${esc(l.text)}</textarea></label></details></div></div>`).join("");
    return `<section class="card fixscene" id="scene-${i + 1}"><h2>Scene ${i + 1}: ${title(s.place)}</h2>${watch}${cameOf(p, i)}
      <label>What should change in this scene?<textarea name="c${i}" rows="2" maxlength="600" placeholder="Ammu should look scared, and the lights go out at the end"></textarea></label>
      <label class="check"><input type="checkbox" name="o${i}" value="1"> Just play it in another way</label>
      <details><summary>${count(ls.length, "line")}: hear them, or change one</summary>${rows}</details></section>`;
  }).join("");
  const undo = redoable(e, p).includes("before") ? `<details><summary>Go back to the version before</summary><p class="muted">The script and voices from before the last change come back, and the video is drawn from them again. You can switch back the same way.</p><form method="post" action="${base}/redo"><input type="hidden" name="part" value="before"><button>Use the version before</button></form></details>` : "";
  return page("Fix scenes", "/episodes", `<p class="lead">Change one scene or ten, then send them together. What you don't touch stays as it is.</p>
    <details class="help"><summary>What can be changed</summary><ul><li>In a scene: faces, movement, who comes and goes, who holds or hugs, the camera, pauses, the hour, weather, music and sounds.</li><li>In a line: how it is said, and the words.</li><li>Not here: a new scene or place, or how a person looks. Ask for a new script, or change the show.</li></ul></details>
    <form method="post" action="${base}/scenes" data-fixes>${cards}<div class="decide"><p class="muted" data-total role="status">Changed scenes need your approval again.</p><div class="row"><button class="go">Make these changes</button></div></div></form>${undo}`, { msg, back });
}

export async function saveScenes(request: Request, env: Env, id: string, who: string): Promise<Response> {
  const here = `/episodes/${encodeURIComponent(id)}/scenes`, e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return redirect("/episodes", "That episode is not here.");
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(here, "That did not send. Try again."); }
  const fixes = asked(numbered(e, keptOf(e.parts)), (k) => (f.has(k) ? String(f.get(k)) : null));
  if (!fixes.length) return redirect(here, "Nothing is chosen yet. Say what should change in a scene or a line.");
  if (fixes.length > MOST) return redirect(here, `That is ${fixes.length} changes. Send at most ${MOST} at once.`);
  return askRedo(env, e, "scenes", who, fixes);
}
