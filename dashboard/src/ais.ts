// The AIs page: which AI does each step, one dropdown per step. A choice belongs to the person who makes it and counts for
// the work they start, so nobody's Claude is used for someone else. The lists match src/autopilot/choices.py in the engine.
import { Env, now } from "./db";
import { requireRunner, runnerOf } from "./runners";
import { when } from "./posts";
import { esc, page, redirect } from "./ui";

import CATALOG from "../../src/autopilot/ais.json";

interface Model { id: string; name: string; kinds: string[]; free?: boolean; price?: Record<string, number>; source?: string }
interface Provider { name: string; key?: string; kinds: string[]; any_model?: boolean; billing?: string; note?: string }
const MODELS = CATALOG.models as Model[], PROVIDERS = CATALOG.providers as Record<string, Provider>;

// names for AIs the log can mention that no dropdown offers (older models, the engine's own stand-ins)
const OTHER_NAMES: Record<string, string> = {
  "gemini:gemini-3-flash-preview": "Gemini 3 Flash", "gemini:gemini-3.1-flash-lite": "Gemini 3.1 Flash Lite", "gemini:gemini-flash-lite-latest": "Gemini Flash Lite",
  "groq:openai/gpt-oss-120b": "GPT-OSS 120B on Groq",
};
export const AI_NAMES: Record<string, string> = { ...OTHER_NAMES, ...Object.fromEntries(MODELS.map((m) => [m.id, m.name])) };
const providerOf = (ai: string): string => ai.split(":")[0];
export const aiName = (ai: string): string => AI_NAMES[ai] ?? (ai.includes(":") && PROVIDERS[providerOf(ai)] && ai.slice(ai.indexOf(":") + 1)
  ? `${ai.slice(ai.indexOf(":") + 1).replace(/:free$/, "")} (${PROVIDERS[providerOf(ai)].name})` : ai.replace(/^[^:]*:/, "").replace(/:free$/, "") || "an AI");

const options = (kind: string, only?: string[]): string[] => MODELS.filter((m) => m.kinds.includes(kind) && (!only || only.includes(providerOf(m.id)))).map((m) => m.id);
/** What asking an AI costs: nothing, nothing beyond the Claude plan, or money. */
export const billed = (ai: string): "free" | "plan" | "paid" => {
  const m = MODELS.find((x) => x.id === ai), b = PROVIDERS[providerOf(ai)]?.billing;
  return b === "plan" ? "plan" : m?.free || b === "free" || (!m && b === "free_tier") || /:free$/.test(ai) ? "free" : "paid";
};
const isFree = (ai: string): boolean => { const m = MODELS.find((x) => x.id === ai); const b = PROVIDERS[providerOf(ai)]?.billing; return !!m?.free || b === "free" || b === "plan"; };

/** What a paid model costs, in a few words, from the price list (ais.json). */
function priceOf(ai: string): string {
  const p = MODELS.find((m) => m.id === ai)?.price;
  if (!p) return "";
  if (p.in_mtok !== undefined) return `$${p.in_mtok} in, $${p.out_mtok ?? 0} out per million tokens`;
  if (p.per_1k_chars !== undefined) return `$${p.per_1k_chars} per 1,000 characters`;
  if (p.per_minute !== undefined) return `$${p.per_minute} a minute`;
  if (p.per_hour !== undefined) return `$${p.per_hour} an hour`;
  if (p.per_second !== undefined) return `$${p.per_second} a second`;
  if (p.per_image !== undefined) return `$${p.per_image} a picture`;
  if (p.per_image_estimate !== undefined) return `about $${p.per_image_estimate} a picture`;
  return "";
}

/** `usual` is today's setup. `kind` says which AIs can do the step; `only` keeps it to some services. A step without `kind` has
 *  nothing to pick. The same steps are in src/autopilot/choices.py. */
interface Job { id: string; name: string; does: string; usual: string; kind?: string; only?: string[] }
const story = (id: string, name: string, does: string): Job => ({ id, name, does, usual: "claude:opus", kind: "text" });
export const SHOW_JOBS: Job[] = [
  story("show.season", "Plan the story", "Turns your chat into a whole story, suggests the next one when it ends, and keeps the memory of what happened."),
  story("show.write", "Write the script", "Turns your idea into the episode, and rewrites it when the judges want changes."),
  story("show.judge", "Judge the script", "Scores it for humour, plot, language and safety."),
  story("show.check", "Check the story", "Finds holes in the story and fixes them."),
  story("show.direct", "Direct the lines", "Decides how each line is spoken and acted."),
  { id: "show.voice", name: "Speak the lines", does: "Records every character, in the voices of the cast.", usual: "gemini:gemini-3.8-flash-tts", kind: "voice", only: ["gemini"] },
  { id: "show.listen", name: "Listen to the recordings", does: "Hears where each line starts, and catches words that aren't in the script.", usual: "gemini:gemini-3.6-flash", kind: "listen", only: ["gemini"] },
  story("show.shorts", "Pick the Shorts", "Chooses the best moments and writes their titles."),
  story("show.ideas", "Suggest episode ideas", "Reads the show so far and your comments."),
  story("show.create", "Create a new show", "Writes the rules, cast and places.")];
export const EXPLAINER_JOBS: Job[] = [
  { id: "explainer.write", name: "Write the script", does: "Plans and writes the long video and its reels.", usual: "gemini:gemini-helium", kind: "text" },
  { id: "explainer.check", name: "Research and check facts", does: "Plans the research and checks every claim.", usual: "gemini:gemini-3.5-flash-lite", kind: "text" },
  { id: "explainer.pictures", name: "Choose pictures", does: "Looks at every picture and turns down the wrong ones.", usual: "gemini:gemini-3.5-flash-lite", kind: "vision" },
  { id: "explainer.draw", name: "Draw missing pictures", does: "Used when no real photo fits.", usual: "cloudflare:flux-1-schnell", kind: "image" },
  { id: "explainer.voice", name: "Speak the script", does: "One voice reads the whole video.", usual: "gemini:gemini-3.8-flash-tts", kind: "voice" },
  { id: "explainer.timing", name: "Time the captions", does: "Hears when each word is spoken, for captions and cuts.", usual: "groq:whisper-large-v3-turbo", kind: "timing" },
  { id: "explainer.music", name: "Make the music", does: "Without a pick, a free track is found for the video's mood.", usual: "", kind: "music" }];
/** Used only on a finished video's Fix scenes page, where every price is shown before anything is paid. */
export const IMPROVE_JOBS: Job[] = [
  { id: "explainer.video", name: "Make moving shots", does: "Without a pick, the video AI you have a key for is used.", usual: "", kind: "video" },
  { id: "explainer.edit", name: "Change a picture (paid)", does: "Free changes always use the free picture AI. For paid ones, without a pick, the one you have a key for is used.", usual: "", kind: "edit" }];
/** What turns people's comments into rules (rules.ts). */
const RULE_JOBS: Job[] = [
  { id: "learn.rules", name: "Learn from your comments", does: "Reads your comments, reasons and script changes, and writes the rules in the rule book.", usual: "gemini:gemini-3.8-flash", kind: "text" }];
const JOBS = [...SHOW_JOBS, ...EXPLAINER_JOBS, ...IMPROVE_JOBS, ...RULE_JOBS].filter((j) => j.kind);
const optionsOf = (j: Job): string[] => options(j.kind!, j.only);

/** A choice the step can take: one it offers, or a model id typed for a service of the right kind that takes any model. */
export function allowed(j: Job, ai: string): boolean {
  if (optionsOf(j).includes(ai)) return true;
  const p = PROVIDERS[providerOf(ai)], model = ai.slice(ai.indexOf(":") + 1);
  return ai.includes(":") && !!p?.any_model && p.kinds.includes(j.kind!) && (!j.only || j.only.includes(providerOf(ai))) && /^[\w./:@+-]{1,120}$/.test(model);
}

/** The services a person's engine said it has a key for, and when it last said so. */
export async function keysOf(env: Env, person: string): Promise<{ services: string[]; seen: string } | null> {
  const row = await env.DB.prepare("SELECT services, seen_at FROM ai_keys WHERE person = ?").bind(person).first<{ services: string; seen_at: string }>();
  if (!row) return null;
  try { return { services: JSON.parse(row.services), seen: row.seen_at }; } catch { return null; }
}

/** The engine reports which services it has keys for: their names only (catalog.keys_present). */
export async function saveKeys(env: Env, person: string, services: unknown): Promise<void> {
  if (!Array.isArray(services)) return;
  const list = services.filter((s): s is string => typeof s === "string" && s in PROVIDERS).slice(0, 40);
  await env.DB.prepare("INSERT INTO ai_keys (person, services, seen_at) VALUES (?, ?, ?) ON CONFLICT(person) DO UPDATE SET services = excluded.services, seen_at = excluded.seen_at")
    .bind(person, JSON.stringify(list), now()).run();
}

const chosen = async (env: Env, person: string): Promise<Map<string, { ai: string; changed_at: string }>> =>
  new Map((await env.DB.prepare("SELECT job, ai, changed_at FROM ai_choices WHERE person = ?").bind(person).all<{ job: string; ai: string; changed_at: string }>()).results.map((r) => [r.job, r]));

/** The engine asks for the choices of the person it works for. */
export async function handleChoicesApi(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/ais" || request.method !== "GET") return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const choices = Object.fromEntries([...(await chosen(env, me.runner))].map(([job, r]) => [job, r.ai]));
  return new Response(JSON.stringify({ choices }), { headers: { "content-type": "application/json" } });
}

/** Whether any of these steps runs on a paid AI this person picked. */
export const paysFor = async (env: Env, person: string, jobs: Job[]): Promise<boolean> => paidOf(jobs, await chosen(env, person)) > 0;

/** Free AIs that could take over a step whose AI failed: not ones that failed there too, or that this person has no key for. */
export async function swaps(env: Env, person: string, used: Record<string, Record<string, { ok: number; failed: number }>> | undefined, jobs: Job[]): Promise<{ job: string; task: string; ai: string; name: string }[]> {
  if (!used) return [];
  const [mine, keys] = await Promise.all([chosen(env, person), keysOf(env, person)]);
  return jobs.filter((j) => j.kind && Object.values(used[j.id] ?? {}).some((u) => u.failed)).flatMap((j) => optionsOf(j)
    .filter((ai) => isFree(ai) && PROVIDERS[providerOf(ai)]?.billing !== "plan" && !used[j.id][ai]?.failed && ai !== (mine.get(j.id)?.ai ?? j.usual) && (providerOf(ai) === "local" || keys?.services.includes(providerOf(ai)))).slice(0, 3)
    .map((ai) => ({ job: j.id, task: j.name, ai, name: aiName(ai) }))).slice(0, 9);
}
export async function pickAi(env: Env, person: string, job: string, ai: string): Promise<void> {
  const j = JOBS.find((x) => x.id === job);
  if (!j || !allowed(j, ai)) return;
  await env.DB.prepare("INSERT INTO ai_choices (person, job, ai, changed_at) VALUES (?,?,?,?) ON CONFLICT(person, job) DO UPDATE SET ai = excluded.ai, changed_at = excluded.changed_at").bind(person, job, ai, now()).run();
}

export const aiTabs = (path: string): string =>
  `<nav class="scroll" aria-label="In this section">${[["/ais", "Choose the AIs"], ["/ais/keys", "Keys and prices"], ["/log", "What they did"]].map(([h, l]) => `<a class="pill${h === path ? ' on" aria-current="page' : ""}" href="${h}">${l}</a>`).join("")}</nav>`;

function field(j: Job, now: string, keys: string[] | null): string {
  const all = optionsOf(j), typed = now && !all.includes(now) ? now : "";
  const has = (ai: string): boolean => !keys || keys.includes(providerOf(ai)) || providerOf(ai) === "local";
  const kind = (ai: string): string => (PROVIDERS[providerOf(ai)]?.billing === "plan" ? " · your Claude plan" : isFree(ai) ? " · free" : " · paid");
  const label = (ai: string): string => `${aiName(ai)}${kind(ai)}${has(ai) ? "" : " · needs a key"}`;
  const opt = (a: string) => `<option value="${esc(a)}"${a === now ? " selected" : ""}>${esc(label(a))}</option>`;
  const others = all.filter((a) => a !== j.usual);
  const group = (name: string, list: string[]) => (list.length ? `<optgroup label="${esc(name)}">${list.map(opt).join("")}</optgroup>` : "");
  const ready = others.filter((a) => has(a)), waiting = others.filter((a) => !has(a));
  const usual = j.usual ? `${aiName(j.usual)}${kind(j.usual)} (usual)` : j.kind === "video" || j.kind === "edit" ? "Whichever one you have a key for" : "None (usual)";
  const warn = now && !has(now) ? `<small class="bad">Not in use yet: it needs your ${esc(PROVIDERS[providerOf(now)]?.name ?? providerOf(now))} key. Until then the usual AI does this step.</small>` : "";
  return `<label class="ai"><b>${esc(j.name)}</b><small>${esc(j.does)}</small><select name="${j.id}"><option value="">${esc(usual)}</option>${group("Ready to use", ready)}${group("More (needs a key)", waiting)}${typed ? group("Typed by you", [typed]) : ""}</select>${warn}</label>`;
}

/** Services that take any model by its name, for a model the lists don't have. */
const OPEN = Object.entries(PROVIDERS).filter(([, p]) => p.any_model);
const takes = (j: Job, service: string): boolean => PROVIDERS[service].kinds.includes(j.kind!) && (!j.only || j.only.includes(service));

const paidOf = (rows: Job[], mine: Map<string, { ai: string }>): number => rows.filter((j) => { const ai = mine.get(j.id)?.ai; return ai && !isFree(ai); }).length;

export async function handleAis(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  if (url.pathname === "/ais/keys" && request.method === "GET") return keysPage(env, who);
  if (url.pathname !== "/ais") return null;
  const person = runnerOf(who);
  if (request.method === "POST") {
    let f: FormData;
    try { f = await request.formData(); } catch { return redirect("/ais", "That did not send. Try again."); }
    if (f.get("reset") === "1") {
      await env.DB.prepare("DELETE FROM ai_choices WHERE person = ?").bind(person).run();
      return redirect("/ais", "Every step uses the free AIs again.");
    }
    if (f.has("step")) { // a model that isn't listed: checked here, then saved like any other choice
      const j = JOBS.find((x) => x.id === f.get("step")), service = String(f.get("service") ?? "");
      if (!j || !OPEN.some(([n]) => n === service)) return redirect("/ais", "Not saved: pick a step and a service.");
      if (!takes(j, service)) {
        const can = OPEN.filter(([n]) => takes(j, n)).map(([, p]) => p.name);
        return redirect("/ais", `Not saved: ${PROVIDERS[service].name} can't do "${j.name}". ${can.length ? `These can: ${can.join(", ")}.` : "Pick one from its list instead."}`);
      }
      f.set(j.id, `${service}:${String(f.get("model") ?? "").trim()}`);
    }
    const t = now(), sql = [], old = await chosen(env, person);
    for (const j of JOBS) {
      if (!f.has(j.id)) continue;
      const ai = String(f.get(j.id));
      if (ai && !allowed(j, ai)) return redirect("/ais", `Not saved: that AI can't do "${j.name}".`);
      if (ai === (old.get(j.id)?.ai ?? "")) continue;
      sql.push(!ai || ai === j.usual ? env.DB.prepare("DELETE FROM ai_choices WHERE person = ? AND job = ?").bind(person, j.id)
        : env.DB.prepare("INSERT INTO ai_choices (person, job, ai, changed_at) VALUES (?,?,?,?) ON CONFLICT(person, job) DO UPDATE SET ai = excluded.ai, changed_at = excluded.changed_at").bind(person, j.id, ai, t));
    }
    if (sql.length) await env.DB.batch(sql);
    return redirect("/ais", sql.length ? "Saved. It counts from the next step that starts." : "Nothing changed.");
  }
  const [mine, keys] = await Promise.all([chosen(env, person), keysOf(env, person)]), last = [...mine.values()].map((r) => r.changed_at).sort().at(-1);
  const services = keys?.services ?? null;
  const section = (title: string, rows: Job[], open = false) => {
    const paid = paidOf(rows, mine);
    const note = rows === IMPROVE_JOBS ? "paid, priced per shot on each video's page" : paid ? `${paid} paid ${paid === 1 ? "step" : "steps"}` : "all free";
    return `<details class="card fold ais"${open ? " open" : ""}><summary><b>${esc(title)}</b> <small>${note}</small></summary>${rows.map((j) => field(j, mine.get(j.id)?.ai ?? "", services)).join("")}</details>`;
  };
  const paid = paidOf([...SHOW_JOBS, ...EXPLAINER_JOBS, ...RULE_JOBS], mine);
  const state = paid ? `<p class="lead">${paid} ${paid === 1 ? "step uses" : "steps use"} a paid AI; everything else is free. The video's log shows what each step cost.</p>` : `<p class="lead">Everything runs on free AIs. Pick a paid one for a step only where you want better quality: the free one takes over again if it fails.</p>`;
  const reset = paid ? `<form method="post" action="/ais"><input type="hidden" name="reset" value="1"><button>Use the free AIs everywhere</button></form>` : "";
  const known = keys ? `Keys your last run reported ${esc(when(keys.seen))}, Dhaka time: ${named(keys.services) || "none yet"}.` : "None of your runs has reported its keys yet, so every AI is shown as ready. Start any video or episode and this fills in.";
  const steps = (title: string, rows: Job[]) => `<optgroup label="${title}">${rows.filter((j) => j.kind && OPEN.some(([n]) => takes(j, n))).map((j) => `<option value="${j.id}">${esc(j.name)}</option>`).join("")}</optgroup>`;
  return page("AIs", "/ais", `${aiTabs("/ais")}${state}${reset}<p class="muted">${known} <a href="/ais/keys">Add a key</a></p>
    <form method="post" action="/ais">${section("Explainers", EXPLAINER_JOBS, true)}${section("Shows", SHOW_JOBS)}${section("Fix scenes", IMPROVE_JOBS)}${section("Rule book", RULE_JOBS)}
    <button class="big">Save</button></form>
    <details class="card fold"><summary>Advanced: use a model that isn't listed</summary>
      <p class="muted">For a model you found on a service's own site. Pick the step it should do, then copy the model's name exactly as the service writes it.</p>
      <form method="post" action="/ais"><div class="cols"><label>Step<select name="step">${steps("Explainers", EXPLAINER_JOBS)}${steps("Shows", SHOW_JOBS)}${steps("Fix scenes", IMPROVE_JOBS)}${steps("Rule book", RULE_JOBS)}</select></label>
      <label>Service<select name="service">${OPEN.map(([n, p]) => `<option value="${n}"${n === "openrouter" ? " selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
      <label>Model name<input type="text" name="model" required maxlength="120" placeholder="vendor/model"></label></div><button>Use this model</button></form></details>
    <p class="muted"><small>Claude on a plan is used only for work its own person asked for. Characters and places in shows are painted by the one free AI that keeps a face the same from picture to picture. The free AIs have daily limits, and their makers may use what they are sent to improve them.${last ? ` Last changed ${esc(when(last))}, Dhaka time.` : ""}</small></p>`, { msg: url.searchParams.get("msg") ?? "" });
}

const named = (services: string[]): string => services.filter((s) => s !== "local").map((s) => esc(PROVIDERS[s]?.name ?? s)).join(", ");
const DOES: Record<string, string> = { text: "writing", vision: "looking at pictures", voice: "voices", listen: "listening", image: "pictures", edit: "changing pictures", timing: "captions", music: "music", video: "moving shots" };
/** The free services outside the catalog; a pair needs both its keys. */
const FREE: [string, string, string[]][] = [["Pixabay", "photos", ["PIXABAY_API_KEY"]], ["Openverse", "photos", ["OPENVERSE_CLIENT_ID", "OPENVERSE_CLIENT_SECRET"]], ["YouTube", "comments and title research", ["YOUTUBE_API_KEY"]],
  ["Wikimedia", "photos; a contact address", ["WIKIMEDIA_CONTACT"]], ["Modal", "extra computing", ["MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET"]]];
const KINDS: [string, string[], string][] = [["Writing and checking", ["text"], "A token is about three quarters of a word. \u201cReads\u201d is what the AI is given, \u201cwrites\u201d is what it answers."], ["Pictures", ["image", "edit"], ""], ["Voices", ["voice"], ""], ["Captions", ["timing"], ""], ["Music", ["music"], ""], ["Moving shots", ["video"], ""]];

/** Which services this person can use, the exact name each key needs, and what the paid ones charge. */
async function keysPage(env: Env, who: string): Promise<Response> {
  const person = runnerOf(who), keys = await keysOf(env, person), has = (n: string) => Boolean(keys?.services.includes(n));
  const end = person ? person.slice(7).toUpperCase().replace(/[^A-Z0-9]/g, "_") : "YOURNAME";
  const secrets = env.GITHUB_REPO ? `<a href="https://github.com/${esc(env.GITHUB_REPO)}/settings/secrets/actions">the project's secrets page on GitHub</a>` : "the project on GitHub, under Settings, Secrets and variables, Actions";
  const row = (name: string, does: string, names: string[], on: boolean | null) => `<div class="item"><div class="body"><b>${esc(name)}</b> <small>${esc(does)}</small><br>${names.map((k) => `<code>${esc(k)}_${end}</code>`).join("<br>")}</div>${on === null ? "" : `<span class="chip ${on ? "approved" : ""}">${on ? "Connected" : "Not yet"}</span>`}</div>`;
  const list = (rows: string[]) => `<div class="list">${rows.join("")}</div>`;
  const service = ([n, p]: [string, Provider]) => row(p.name, p.kinds.map((k) => DOES[k] ?? k).join(", "), n === "custom" ? [p.key!, "CUSTOM_AI_BASE_URL"] : [p.key!], keys ? has(n) : null);
  const all = Object.entries(PROVIDERS).filter(([, p]) => p.key), paid = all.filter(([, p]) => p.billing === "key"), free = all.filter(([, p]) => p.billing !== "key");
  const cell = (id: string): string => { const each = MODELS.find((x) => x.id === id)?.price?.per_image_estimate; if (each !== undefined) return `<td>about $${each}</td><td>a picture</td>`; const m = /^(about )?(\$[\d.]+) (.+)$/.exec(priceOf(id)); return m ? `<td>${m[1] ?? ""}${m[2]}</td><td>${esc(m[3])}</td>` : `<td>${esc(priceOf(id))}</td><td></td>`; };
  const prices = KINDS.map(([title, kinds, note]) => {
    const rows = MODELS.filter((m) => !isFree(m.id) && priceOf(m.id) && kinds.includes(m.kinds.find((k) => KINDS.some(([, ks]) => ks.includes(k))) ?? "")), tokens = kinds.includes("text");
    if (!rows.length) return "";
    return `<details class="card fold"><summary>${title} <small>${rows.length} ${rows.length === 1 ? "AI" : "AIs"}</small></summary>${note ? `<p class="muted">${note}</p>` : ""}<table><thead><tr><th>AI</th>${tokens ? "<th>Reads a million tokens</th><th>Writes a million tokens</th>" : "<th>Price</th><th>For</th>"}</tr></thead><tbody>${rows.map((m) =>
      `<tr><td>${esc(m.name)}</td>${tokens && m.price?.in_mtok !== undefined ? `<td>$${m.price.in_mtok}</td><td>$${m.price.out_mtok ?? 0}</td>` : cell(m.id)}</tr>`).join("")}</tbody></table></details>`;
  }).join("");
  return page("AIs", "/ais", `${aiTabs("/ais/keys")}<p class="lead">A key lets your videos use a service on your own account. Everything already works on the free ones.</p>
    <div class="card"><h3>Add a key</h3><ol><li>Make the key on the service's own site.</li><li>Open ${secrets} and add a new secret.</li><li>Copy its name from the list below${person ? "" : ", with your own name in place of YOURNAME"}, and paste the key as its value.</li><li>Start any video or episode. The key then shows as connected here.</li></ol><p class="muted">Keys stay on GitHub. They are never sent to this dashboard.</p></div>
    <h2>Paid services</h2>${list(paid.map(service))}
    <h2>Free services</h2><p class="muted">Until you add your own key, the photo, search and OpenRouter ones use the team's shared key, so its daily limit is shared too.</p>${list([...free.map(service), ...FREE.map(([n, d, k]) => row(n, d, k, null))])}
    <h2>What the paid AIs charge</h2>${prices}<p class="muted"><small>From each service's own price page${CATALOG.checked ? `, read on ${esc(CATALOG.checked)}` : ""}. Paid AIs charge the account whose key they use, and the log marks estimates.</small></p>`);
}
