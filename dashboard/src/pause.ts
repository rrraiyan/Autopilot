// Pause and Resume, for episodes and explainers. A run at work is asked to stop and does so at its next sign of life, which is
// within a minute; what is only in line is paused at once. Paused work is never stopped, silent or failed, and nothing but
// Resume starts it again.
import type { Env } from "./db";
import { esc } from "./ui";

export const PAUSED = "Paused. Everything finished so far is kept, and nothing happens until you press Resume.";
/** The detail of an episode that was resumed and waits for the cloud. */
export const RESUMED = "You pressed Resume. The cloud takes it up at its next turn.";
const SLOW = 5 * 60_000;

/** Whether the engine should stop what it says it is working on. */
export async function pauseAsked(env: Env, table: "episodes" | "videos", id: unknown): Promise<boolean> {
  return Boolean(await env.DB.prepare(`SELECT 1 FROM ${table} WHERE id = ? AND (pause <> '' OR status = 'paused')`).bind(id).first());
}

/** In place of the button once Pause was pressed on a run at work. */
export const pausing = (since: string): string => `<p><span class="chip">Pausing</span> <small>${esc(Date.now() - Date.parse(since) > SLOW
  ? "This takes longer than usual. It may be at a step that can't be cut short. If it finishes first, nothing is lost."
  : "It stops within about a minute, and then the next one in line can start.")}</small></p>`;

/** What a pause costs, said before it is pressed. `at`: the step it is on, as on its road. */
export const costs = (kind: "episode" | "explainer", at: number): string => kind === "episode"
  ? ["", "The script isn't finished, so the writing starts again when you resume.", "The script is kept. The story check starts again.", "The script and every finished recording are kept.", "The script and the voices are kept. The drawing starts again."][at] ?? ""
  : ["", "Nothing is finished yet, so it starts from the beginning when you resume.", "The script isn't finished, so it starts from the beginning when you resume.", "The script is kept. The pictures are planned again.", "The script and every finished recording are kept. Choosing pictures and putting the video together start again."][at] ?? "";
