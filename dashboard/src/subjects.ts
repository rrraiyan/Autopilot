// What explainers are about and when they are made: the owner's own subjects beside the built-in ones, and the days.
import { Env, getSettings, now, setSetting } from "./db";
import { nextWaiting } from "./improve";
import { runnerName } from "./runners";
import { slugify } from "./shows";
import { esc, form, page, redirect } from "./ui";

/** The subjects the engine has a folder for (profiles/). */
export const BUILT_IN = ["geography", "history", "science"];
export interface Subject { slug: string; name: string; about: string; audience: string; style: string; hidden: number }
const cap = (x: string): string => x.replace(/^./, (c) => c.toUpperCase());

export const ownSubjects = async (env: Env): Promise<Subject[]> => (await env.DB.prepare("SELECT * FROM subjects ORDER BY created_at").all<Subject>()).results;
/** For the engine: removed ones too, since a topic already lined up is still made. */
export const engineSubjects = async (env: Env) => (await ownSubjects(env)).map(({ slug, name, about, audience, style }) => ({ slug, name, about, audience, style }));

/** The subjects that can be picked, and the name of any, removed ones included. */
export async function subjects(env: Env): Promise<{ options: [string, string][]; name: (slug: string) => string }> {
  const own = await ownSubjects(env), names = new Map(own.map((s) => [s.slug, s.name]));
  return { options: [...BUILT_IN.map((s): [string, string] => [s, cap(s)]), ...own.filter((s) => !s.hidden).map((s): [string, string] => [s.slug, s.name])], name: (slug) => names.get(slug) ?? cap(slug) };
}

// ---------- days ----------

export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const USUAL: Record<string, string> = { 1: "any", 3: "any", 5: "any" };
/** The date in Dhaka and its weekday, 1 Monday to 7 Sunday. */
export function dhaka(): { date: string; day: string } {
  const d = new Date(Date.now() + 6 * 3600_000);
  return { date: d.toISOString().slice(0, 10), day: String(d.getUTCDay() || 7) };
}

/** Weekday to "any" (the next in line) or a subject. Days without an explainer are left out. */
export function planOf(settings: Record<string, string>): Record<string, string> {
  try { return settings.explainer_days ? JSON.parse(settings.explainer_days) : USUAL; } catch { return USUAL; }
}
export const listed = (x: string[]): string => (x.length > 1 ? `${x.slice(0, -1).join(", ")} and ${x[x.length - 1]}` : x[0] ?? "");
/** "every Monday, Wednesday and Friday (Science)", or "" when there are no days. */
export function planWords(settings: Record<string, string>, name: (slug: string) => string): string {
  const days = Object.entries(planOf(settings)).map(([d, s]) => `${DAY_NAMES[Number(d) - 1]}${s === "any" ? "" : ` (${name(s)})`}`);
  return days.length ? `every ${listed(days)}` : "";
}
/** The subjects new topics are looked for: the chosen one, and any with a day of its own. */
export const lookFor = (settings: Record<string, string>): string[] => [...new Set([settings.active_profile, ...Object.values(planOf(settings)).filter((s) => s !== "any")])];

/** GET /api/due: what the explainer job should make now. "day": the day's own. "ask": one asked for by hand, first asked first. */
export async function due(env: Env, slot: string, fixes = false): Promise<Response> {
  const none = { make: false, topic_id: null, person: "", subject: "" };
  if (slot === "day") {
    const subject = planOf(await getSettings(env))[dhaka().day];
    return Response.json(subject ? { ...none, make: true, subject: subject === "any" ? "" : subject } : none);
  }
  if (fixes) {  // scenes to change in a finished explainer; only an engine that knows about them asks for these
    const fix = await nextWaiting(env);
    if (fix) return Response.json({ ...none, make: true, person: fix.person, improve_video: fix.id });
  }
  // the one tried longest ago goes first, so a request that can't start (its person's keys are missing) can't hold up the others
  const t = await env.DB.prepare(`SELECT id, make_now_by FROM topics WHERE status = 'approved' AND make_now_by IS NOT NULL
    AND (make_now_by = '' OR EXISTS (SELECT 1 FROM invites i WHERE 'invite:' || i.name = make_now_by AND i.revoked = 0)) ORDER BY make_now_tried, priority, id LIMIT 1`).first<{ id: number; make_now_by: string }>();
  if (t) await env.DB.prepare("UPDATE topics SET make_now_tried = ? WHERE id = ?").bind(now(), t.id).run();
  return Response.json(t ? { ...none, make: true, topic_id: t.id, person: runnerName(t.make_now_by).toLowerCase() || "owner" } : none);
}

// ---------- the page ----------

const FIELDS = (s?: Subject) => `<label${s ? "" : ' style="margin-top:0"'}>Name<input type="text" name="name" required maxlength="60" value="${esc(s?.name ?? "")}" placeholder="e.g. Food history"></label>
  <label>What it covers<textarea name="about" rows="3" maxlength="600" placeholder="Where well-known dishes come from and how they travelled">${esc(s?.about ?? "")}</textarea></label>
  <label>Who it's for <small>empty: curious general viewers</small><input type="text" name="audience" maxlength="200" value="${esc(s?.audience ?? "")}" placeholder="Home cooks and food lovers"></label>
  <label>Style <small>empty: warm, lively and clear</small><textarea name="style" rows="2" maxlength="400" placeholder="Light and funny, with a surprising fact early on">${esc(s?.style ?? "")}</textarea></label>`;

export async function handleSubjects(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url), m = /^\/subjects(?:\/(own-[a-z0-9-]+)(\/remove)?)?$/.exec(url.pathname);
  if (!m) return null;
  if (request.method === "GET") return m[1] ? null : subjectsPage(env, url.searchParams.get("msg") ?? "");
  if (request.method !== "POST") return null;
  let f: FormData;
  try { f = await request.formData(); } catch { f = new FormData(); } // a button alone sends nothing
  const all = await ownSubjects(env), old = all.find((s) => s.slug === m[1]);
  if (m[1] && !old) return redirect("/subjects", "That subject is not here.");
  if (old && m[2]) return remove(env, old);
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
  const name = get("name", 60), same = (x: string) => x.toLowerCase() === name.toLowerCase();
  if (!name) return redirect("/subjects", "A subject needs a name.");
  const twin = all.find((s) => same(s.name) && s.slug !== m[1]);
  if (BUILT_IN.some(same) || (twin && (!twin.hidden || old))) return redirect("/subjects", `You already have a subject called ${name}.`);
  let slug = old?.slug ?? twin?.slug ?? `own-${slugify(name)}`;
  if (!old && !twin) for (let i = 2; all.some((s) => s.slug === slug); i++) slug = `own-${slugify(name)}-${i}`;
  await env.DB.prepare(`INSERT INTO subjects (slug, name, about, audience, style, created_at) VALUES (?,?,?,?,?,?)
    ON CONFLICT(slug) DO UPDATE SET name = excluded.name, about = excluded.about, audience = excluded.audience, style = excluded.style, hidden = 0`)
    .bind(slug, name, get("about", 600), get("audience", 200), get("style", 400), now()).run();
  return redirect("/subjects", old ? `${name} saved.` : `${name} added.`);
}

async function remove(env: Env, s: Subject): Promise<Response> {
  const settings = await getSettings(env), plan = planOf(settings);
  await env.DB.prepare("UPDATE subjects SET hidden = 1 WHERE slug = ?").bind(s.slug).run();
  if (settings.active_profile === s.slug) await setSetting(env, "active_profile", BUILT_IN[0]);
  if (Object.values(plan).includes(s.slug)) await setSetting(env, "explainer_days", JSON.stringify(Object.fromEntries(Object.entries(plan).map(([d, x]) => [d, x === s.slug ? "any" : x]))));
  return redirect("/subjects", `${s.name} removed. Topics already lined up are still made.`);
}

async function subjectsPage(env: Env, msg: string): Promise<Response> {
  const own = (await ownSubjects(env)).filter((s) => !s.hidden);
  return page("Subjects", "/subjects", `<p class="lead">What your explainers can be about. Add your own beside the three that come with it. The AI keeps to what you write here, and decides whatever you leave empty.</p>
    <h2>Yours</h2>${own.map((s) => `<details class="card fold" data-k="${esc(s.slug)}"><summary><b>${esc(s.name)}</b>${s.about ? ` <small>${esc(s.about)}</small>` : ""}</summary>
      <form method="post" action="/subjects/${esc(s.slug)}">${FIELDS(s)}<button class="main">Save</button></form>${form(`/subjects/${s.slug}/remove`, "Remove this subject", "quiet")}</details>`).join("") || `<p class="muted">None yet.</p>`}
    <form method="post" action="/subjects" class="card"><h3>Add a subject</h3>${FIELDS()}<button class="big">Add subject</button></form>
    <h2>Built in</h2><p>${BUILT_IN.map((s) => `<span class="chip">${cap(s)}</span>`).join(" ")}</p>
    <p class="muted">Choose which subject gets new suggestions, and which day each one is made, in <a href="/settings#explainers">Settings</a>.</p>`, { msg });
}
