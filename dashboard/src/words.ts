// The engine reports in its own log lines ("voices: stopped (attempt 3); waiting 20 min..."). The pages show these
// plain sentences instead; the exact line stays in the technical log. A line not listed here is shown as it came.
import { esc } from "./ui";

const LINES: [RegExp, string | ((m: RegExpExecArray) => string)][] = [
  [/^run started/i, "Starting."],
  [/^The writers' room not signed in/i, "Claude didn't accept the saved key, so the script couldn't be written."],
  [/^The writers' room failed/i, "The script couldn't be finished. The AIs and the log below show which one failed, and why."],
  [/^The cloud run broke \((\w+)\)/i, (m) => `A step broke off in the middle (${m[1]}). The exact message is below.`],
  [/^prepare: major story holes/i, "The story has holes that need fixing, so no voices were recorded. See the story check on the episode's page."],
  [/^prepare: the claude tool is not signed in/i, "The writer isn't signed in to Claude, so it had to stop."],
  [/^prepare: failed/i, "The story check didn't finish. Trying again in a few minutes."],
  [/^prepare: the dashboard didn't answer/i, "It couldn't check whether you approved the script, so it stopped before recording. Tap Continue."],
  [/^prepare: the script could not be sent/i, "The script couldn't be sent here for you to read, so it stopped before recording. Tap Continue."],
  [/^script: approved on the dashboard; checking/i, "You approved the script. Checking the lines you changed."],
  [/^script: approved on the dashboard/i, "You approved the script. The voices come next."],
  [/^script: could not be shown/i, "The story check is done."],
  [/^script: waits/i, "The script is ready for you to read."],
  [/^voices: all lines ready/i, "All voices are recorded. Drawing the video."],
  [/^voices: a cut failed/i, "One recording didn't come out right. Asking for it again."],
  [/^voices: re-recording/i, "Recording one voice again."],
  [/^voices: cuts keep failing/i, "The recordings kept failing, so it stopped to save the free allowance."],
  [/^voices: stopped .*waiting (\d+) min/i, (m) => `Waiting for the voice service. It tries again by itself in ${m[1]} minutes.`],
  [/^voices: gave up/i, "The voice service failed too many times, so it stopped."],
  [/^paint: gave up/i, "The pictures failed too many times, so it stopped."],
  [/^paint: .*waiting (\d+) min/i, (m) => `Waiting for the picture service. It tries again by itself in ${m[1]} minutes.`],
  [/^shorts: /i, "Picking the best moments for Shorts."],
  [/^render: drawing scene (\d+) of (\d+)/i, (m) => `Drawing scene ${m[1]} of ${m[2]}.`],
  [/^render: failed/i, "Drawing the video failed. The technical log has the details."],
  [/^render: the episode is ready.*could not be finished/i, "The episode is ready, but its Shorts could not be finished."],
  [/^render: (the episode is ready|episode\.mp4 )/i, "The episode is ready."],
  [/^Painting kept failing/i, "The pictures of the cast failed too many times, so it stopped."],
  // what the explainer's engine notes while it works
  [/^searches that failed and were counted as no results: (.+)/i, (m) => { const n = [...m[1].matchAll(/ (\d+)(?=,|$)/g)].reduce((a, x) => a + Number(x[1]), 0); return `${n} picture ${n === 1 ? "search" : "searches"} got no answer (${m[1].replace(/ \d+(?=,|$)/g, "").replace(/\b[a-z]/g, (c) => c.toUpperCase())}), so pictures came from the other libraries.`; }],
  [/^Cloudflare's daily free allocation is used up/i, "The free allowance for drawing AI pictures ran out for the day, so the rest came from picture libraries."],
  [/^no Cloudflare keys set/i, "No Cloudflare key is saved, so no AI pictures were drawn."],
  [/^the limit of (\d+) new AI pictures/i, (m) => `${m[1]} AI pictures were drawn, which is the most for one video. The rest came from picture libraries.`],
  [/^AI pictures failed twice/i, "Drawing AI pictures failed twice, so it waits a little before trying again."],
  [/^no (\S+) model answered the check/i, "No AI answered the first test. It goes on and tries them all anyway."],
  [/^the best (\S+) model \((.+?)\) did not answer/i, (m) => `${m[2]}, the first choice, didn't answer the first test, so another AI does its work.`],
  [/^Openverse/i, "The Openverse picture library limited how much could be searched."],
  [/^the shared library/i, "The library of saved pictures and music couldn't be opened, so other sources were used."],
  [/^(free-licence music search|music lookup failed)/i, "The search for free music found nothing that fits."],
  [/^no music track found/i, "No free music was found, so the video has no music."],
  [/^the music track .* could not be mixed/i, "The music couldn't be added, so the video has none."],
  [/^the data graphic '(.+?)'/i, (m) => `The chart "${m[1]}" was left out or couldn't be drawn. A normal picture is shown there.`],
  [/^(.*)picture judge (stopped|reached its limit)/i, "The AI that checks the pictures stopped early, so the later pictures weren't checked."],
  [/^(\d+) of (\d+) pictures unjudged/i, (m) => `${m[1]} of ${m[2]} pictures weren't checked by an AI.`],
  [/^(\d+) rejected picture/i, (m) => `${m[1]} pictures didn't fit well, and nothing better was found.`],
  [/^(\d+) picture\(s\) had no readable thumbnail/i, (m) => `${m[1]} pictures couldn't be checked.`],
  [/^(the picture director failed|\d+ of \d+ parts had a bad reply)/i, "The AI that plans the pictures failed on some parts, so those keep their first plan."],
  [/^picture scoring failed/i, "Some pictures couldn't be scored, so they were chosen by matching words."],
  [/^the edit pass failed/i, "The second edit of the script failed, so the first version is used."],
  [/^the fact repair failed/i, "The facts that didn't pass couldn't be corrected."],
  [/^the concept plan failed/i, "The story plan failed, so the script was written without one."],
  [/^the research plan gave no questions/i, "No research questions were planned, so sources were searched by the topic alone."],
  [/^(the narration ends at|the loudness pass failed)/i, "The voice may be a little louder or quieter than YouTube's usual level."],
  [/^section (\d+) could not be sped up/i, (m) => `Part ${m[1]} is read at a slightly different speed.`],
  [/^(\d+) shots fell back to a picture shown again or from the topic bank \((\d+) in the long video, (\d+) in the reels/i, (m) => `${m[1]} scenes show a repeated or general picture, because too few fitting ones were found (${m[2]} in the long video, ${m[3]} in the reels). You can swap them under Fix scenes.`],
  [/^(\d+) shot\(s\) are plain cards/i, (m) => `${m[1]} scenes show a plain card, because no fitting picture was found. You can swap them under Fix scenes.`],
  // lines written down before the wording was made plainer
  [/^It finished, but something needs a look before you approve it/i, "It ended, but something needs a look first."],
];

export function plain(detail: string): string {
  const line = String(detail ?? "").trim().replace(/^(video|reel_\d+|short_\d+)\.mp4: /i, (_, f) => `${f === "video" ? "Long video" : f.replace("_", " ").replace(/^./, (c: string) => c.toUpperCase())}: `)
    .replace(/ ?\(([\w-]+)\.(?:png|jpe?g|webp|mp4)\)/g, " ($1)").replace(/ \(on screen: [^)]*\)/, "").replace(/picture ([\w-]+)\.(?:png|jpe?g|webp) is used/, "the same picture ($1) is used");
  for (const [re, words] of LINES) {
    const m = re.exec(line);
    if (m) return typeof words === "string" ? words : words(m);
  }
  return line;
}

// ---------- the steps of the log ----------

/** What a step is, for someone who never saw the inside of this: its name, and a sentence that says what it is for. */
const TASKS: [RegExp, string | ((m: RegExpExecArray) => string), string][] = [
  [/^(Checking that it answers)$/, "Test whether this AI is free", "Free AIs are often busy or closed for the day. Each gets a tiny question first, and only those that answer are used."],
  [/^Checking$/, "Check facts and sources", "An AI compares what the script says with the pages it came from."],
  [/^Looking at pictures$/, "Choose the best picture", "An AI looks at a few pictures and picks the one that fits the sentence. \"null\" in the answer means that none of them fit."],
  [/^Draw (\d+) Short\(s\)$/, (m) => `Draw ${m[1]} Short${m[1] === "1" ? "" : "s"}`, "The chosen moments are drawn again as upright videos."],
  [/^Write the script$/, "Write the script", "An AI writes the whole script."],
  [/^Rewrite the script$/, "Rewrite the script", "The writer goes over the script again with the judges' remarks."],
  [/^Judge the script: (.+)$/, (m) => `Judge the script: ${m[1]}`, "An AI reads the script as a strict judge of this one thing and gives it a score."],
  [/^Check the story$/, "Check the story", "An AI looks for anything in the story that doesn't add up, and repairs it."],
  [/^Direct the lines$/, "Direct the actors", "An AI decides how each line is said: the mood, the pace, the pauses."],
  [/^Speak the lines$/, "Record the voice", "A voice AI reads the words aloud."],
  [/^Listen to the recordings$/, "Check the recording", "An AI listens to the recording and writes down what it hears, to find wrong or missing words."],
  [/^Hear when each word is spoken$/, "Time the words", "Finds when each word is said, so the pictures and captions come at the right moment."],
  [/^Pick the Shorts$/, "Pick the Shorts", "An AI chooses the moments that work best as Shorts."],
  [/^Suggest episode ideas$/, "Think of episode ideas", "An AI suggests what could happen next in the show."],
  [/^Dress the scenes$/, "Set up the scenes", "Puts every person and object where the scene needs them."],
  [/^Draw the episode$/, "Draw the episode", "The computer draws every picture of the video and adds the sound."],
  [/^(Draw|Paint) a picture$/, "Draw a picture", "A picture AI makes a new picture."],
  [/^Look the topic up$/, "Look the topic up", "Reads the web about the topic, so the episode is about what is really going on."],
  [/^Plan the season$/, "Plan the storyline", "An AI plans the episodes of the whole season."], [/^Plan the season again$/, "Improve the storyline", "The plan is written again with the story editor's remarks."],
  [/^Judge the season$/, "Judge the storyline", "An AI reads the plan as a strict story editor and gives it a score."],
  [/^Check the facts$/, "Check the facts", "An AI looks for anything in the script that is wrong."], [/^Repair the facts that failed$/, "Correct the facts", "The sentences that didn't pass the fact check are written again."],
  [/^Check YouTube's rules$/, "Check YouTube's rules", "An AI looks for anything that YouTube doesn't allow."],
  [/^Describe the pictures of (.+)$/, (m) => `Plan the pictures of ${m[1]}`, "An AI describes what should be on screen while each sentence is spoken."]];
const taskOf = (task: string) => { for (const [re, name, does] of TASKS) { const m = re.exec(task); if (m) return { name: typeof name === "string" ? name : name(m), does }; } return { name: task, does: "" }; };
export const taskName = (task: string): string => taskOf(task).name;
export const taskDoes = (task: string): string => taskOf(task).does;

const STEPS: [RegExp, string | ((m: RegExpExecArray) => string)][] = [
  [/^Checking which AI models answer/, "Find out which AIs are free right now"], [/^Research: planning/, "Plan the research"], [/^Research: reading/, "Read the sources"],
  [/^Script: planning/, "Plan the story"], [/^Script: writing/, "Write the script"], [/^Script: edit/, "Edit the script"], [/^Script: checking/, "Check the script"],
  [/^Pictures: /, "Plan the pictures"], [/^Long video: voic/, "Record the voice"], [/^Long video: choosing/, "Choose the pictures"], [/^Long video: the picture judge/, "Check the pictures"], [/^Long video: render/, "Put the long video together"],
  [/^Reels: voic/, "Record the reels"], [/^Reels: choosing/, "Choose the pictures of the reels"], [/^Reels: render/, "Put the reels together"]];
export function stepName(step: string): string {
  for (const [re, words] of STEPS) { const m = re.exec(step); if (m) return typeof words === "string" ? words : words(m); }
  return taskName(step);
}

/** Why one request to an AI failed, from the exact message; what to do about it is on the pages, this only says what it was. */
export function whyFailed(error: string): string {
  const t = error.toLowerCase();
  if (!t) return "";
  if (t.includes("key isn't complete")) return "the saved key isn't complete";
  if (/\b401\b|authenticat|invalid (api|bearer)|api key not valid/.test(t)) return "its key was refused";
  if (/not logged in|not connected/.test(t)) return "no key is saved for it";
  if (/daily|quota|usage limit|hit your|credit/.test(t)) return "its free allowance is used up";
  if (/time(d )?out/.test(t)) return "it took too long to answer";
  if (/\b(429|503)\b|high demand|overloaded/.test(t)) return "it was too busy";
  if (/\b(403|404)\b/.test(t)) return "it isn't available any more";
  if (/\b5\d\d\b|connect/.test(t)) return "the service had a problem";
  if (/json|no text|no audio|bad reply/.test(t)) return "its answer couldn't be used";
  return "";
}

// ---------- reports the engine writes in Markdown ----------

const REPORT: [RegExp, string][] = [[/^# Logic check$/, ""], [/^## Pass (\d+): 0 major, 0 minor$/, "## Round $1: nothing wrong was found"], [/^## Pass (\d+): (\d+) major, (\d+) minor$/, "## Round $1: $2 big and $3 small problems"],
  [/^## Lines changed$/, "## Lines that were changed"], [/^- \*\*major\*\*, lines \[(.*?)\]/, "- **Big**, lines $1"], [/^- \*\*minor\*\*, lines \[(.*?)\]/, "- **Small**, lines $1"], [/^- staging \(for a person to fix\)/, "- For a person to look at"], [/^\*\*Through-line:\*\*/, "**The story in one sentence:**"],
  [/^\*\*Panel result:\*\* (.+?)\. \*\*Owner sign-off needed:\*\* (yes|no)\./, "**Result:** $1. **Touches a sensitive subject:** $2."], [/^## Final panel notes$/, "## What each judge said"],
  [/^- retold as:/, "- How the story came across:"], [/: (\d+)\/10, pass$/, ": $1 out of 10, passed"], [/: (\d+)\/10, fix$/, ": $1 out of 10, needs work"], [/^Best moment \((\w+)\):/, "**Best moment** ($1):"]];
const JUDGES: Record<string, string> = { viewer: "A first-time viewer", hook_plot: "Opening and plot", bangla_ear: "How the Bangla sounds", continuity: "Fits the story so far", humour: "Humour", humor: "Humour", logic: "Logic", safety: "Safety", dialogue: "Dialogue" };
/** A report as headings, lists and paragraphs instead of raw Markdown. Everything in it is escaped. */
export function readable(text: string): string {
  const safe = (s: string) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>"), out: string[] = [];
  // the script itself has its own page, and a judge's short name means nothing to a reader
  const lines = text.replace(/^## Script\s+```[^]*?```$/m, "").split("\n").map((l) => REPORT.reduce((x, [re, to]) => x.replace(re, to), l.trimEnd()).replace(/^(## |\*\*Best moment\*\* \()(\w+)(?=:|\):)/, (x, a, b) => (JUDGES[b] ? a + JUDGES[b] : x)).replace(/^_(.+)_$/, "$1"));
  let list = false, columns: string[] = [];
  const shut = () => { if (list) out.push("</ul>"); list = false; };
  lines.forEach((l, i) => {
    const head = /^#+ (.*)$/.exec(l), item = /^\s*[-*] (.*)$/.exec(l), cells = /^\|(.+)\|$/.exec(l);
    if (item || cells) {
      if (cells && /^[\s|:-]+$/.test(l)) return;
      const row = cells?.[1].split("|").map((c) => c.trim()) ?? [];
      if (cells && !columns.length) { columns = row.map((c) => JUDGES[c] ?? c); return; }
      if (!list) out.push("<ul>");
      list = true;
      out.push(`<li>${safe(item ? item[1] : row.map((c, n) => `${columns[n] ?? ""} ${c.replace(/ pass$/, " (passed)").replace(/ fix$/, " (needs work)")}`.trim()).join(", "))}</li>`);
      return;
    }
    shut();
    // a heading with nothing under it says nothing
    if (head) { const next = lines.slice(i + 1).find((x) => x.trim()); if (next !== undefined && (!/^#/.test(next) || /^Round/.test(head[1]))) out.push(`<p><b>${safe(head[1])}</b></p>`); }
    else if (l.trim()) out.push(`<p>${safe(l.trim())}</p>`);
  });
  shut();
  return out.join("");
}
