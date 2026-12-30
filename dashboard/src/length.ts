// How long an episode is, and whether its script is read before it is voiced: the same two choices on Create, on a show's page
// and in its settings. A length is kept as the seconds it may last, "60-90"; '' is what the show's writers are used to.
import { esc } from "./ui";

const LENGTHS: [string, string][] = [["30-45", "30 to 45 seconds"], ["60-90", "60 to 90 seconds"], ["120-180", "2 to 3 minutes"], ["240-300", "4 to 5 minutes"]];
const SHORTEST = 30, LONGEST = 300;
/** What a show's writers are used to (src/autopilot/writers_room.py). */
export const usualLength = (show: string): string => (show === "bangla-comedy" ? "60-90" : "120-180");

export function lengthWords(length: string): string {
  const [low, high] = length.split("-").map(Number);
  return LENGTHS.find(([k]) => k === length)?.[1] ?? `about ${(low + high) / 2} seconds`;
}

/** The dropdown, with a box for a length of one's own. `usual`: what the first choice says. */
export function lengthField(current: string, usual: string): string {
  const own = current !== "" && !LENGTHS.some(([k]) => k === current), [low, high] = current.split("-").map(Number);
  const option = (k: string, l: string, on: boolean) => `<option value="${k}"${on ? " selected" : ""}>${esc(l)}</option>`;
  return `<label>How long is an episode?<select name="length">${option("", usual, !current)}${LENGTHS.map(([k, l]) => option(k, l, k === current)).join("")}${option("own", "Custom: I type it", own)}</select></label>
    <label class="ifown">Seconds, ${SHORTEST} to ${LONGEST}<input type="number" name="seconds" min="${SHORTEST}" max="${LONGEST}" inputmode="numeric" placeholder="100" value="${own ? (low + high) / 2 : ""}"></label>
    <details class="help"><summary>What a longer episode costs</summary><p class="muted">Estimates. You have about 10 free voice requests a day, and drawing takes longer too.</p>
    <table><tr><th>Length</th><th>Voice requests</th></tr><tr><td>Up to 90 seconds</td><td>3 or 4</td></tr><tr><td>2 to 3 minutes</td><td>5 or 6</td></tr><tr><td>4 to 5 minutes</td><td>8 or 9, nearly a whole day's</td></tr></table></details>`;
}

/** The length picked in a form; null when the typed one makes no sense. */
export function lengthOf(f: FormData): string | null {
  const v = String(f.get("length") ?? "");
  if (v !== "own") return LENGTHS.some(([k]) => k === v) ? v : "";
  const n = Math.round(Number(f.get("seconds"))), d = Math.round(n * 0.15);
  return n >= SHORTEST && n <= LONGEST ? `${n - d}-${n + d}` : null;
}
export const BAD_LENGTH = `Type a length of ${SHORTEST} to ${LONGEST} seconds, or pick one from the list.`;

/** `usual`: the wording of "as the show does"; without it there are only yes and no. */
export function reviewField(current: string, usual = ""): string {
  const all: [string, string][] = [...(usual ? [["", usual] as [string, string]] : []), ["0", "No: carry on by itself"], ["1", "Yes: wait until I've read it"]];
  return `<label>Do you want to read the script first?<select name="review">${all.map(([k, l]) => `<option value="${k}"${k === current ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></label>
    <p class="muted">Yes: it stops before any voice is recorded, so you can change the lines. After you approve, the cloud carries on at its next check, which can take 4 to 13 hours.</p>`;
}
