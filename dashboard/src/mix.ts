// The look recipe of a show: what its pictures are made with, on top of its look. The list belongs to the builders
// (src/autopilot/ingredients.json); people pick a ready mix or mix their own, and the engine reads the choice with the next episode.
import BOOK from "../../src/autopilot/ingredients.json";
import { did } from "./activity";
import { Env, now } from "./db";
import { esc, notFound, page, redirect } from "./ui";

export type Mix = Record<string, string | string[]>;
interface Group { key: string; name: string; says: string; needs_3d: boolean; many?: boolean; cost: string; items: { key: string; name: string; says: string }[] }
const GROUPS = BOOK.groups as Group[];
const READY = BOOK.ready as unknown as { key: string; name: string; mix: Mix }[];

const list = (v: unknown): string[] => (Array.isArray(v) ? v : typeof v === "string" && v ? [v] : []);
/** Only what is on the list and what this show's look can do. */
function tidy(raw: Mix, in3d: boolean): Mix {
  const out: Mix = {};
  for (const g of GROUPS) {
    const keys = g.items.map((i) => i.key).filter((k) => list(raw[g.key]).includes(k));
    if (keys.length && (in3d || !g.needs_3d)) out[g.key] = g.many ? keys : keys[0];
  }
  return out;
}
export function mixOf(raw: unknown, in3d = true): Mix {
  try {
    const v = JSON.parse(String(raw || "{}"));
    return v && typeof v === "object" && !Array.isArray(v) ? tidy(v, in3d) : {};
  } catch { return {}; }
}
export const mixWords = (mix: Mix): string => GROUPS.flatMap((g) => g.items.filter((i) => list(mix[g.key]).includes(i.key)).map((i) => i.name)).join(", ") || "Nothing added: the look as it is";

interface Row { slug: string; name: string; level: string; mix: string; kind: string }
const find = (env: Env, slug: string) => env.DB.prepare("SELECT slug, name, level, mix, kind FROM shows WHERE slug = ?").bind(slug).first<Row>();

export async function mixPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await find(env, slug);
  if (!s || s.kind !== "series") return notFound("/projects", "See all shows");
  const in3d = s.level === "model", mix = mixOf(s.mix, in3d), action = `/projects/${esc(slug)}/mix`;
  const groups = GROUPS.filter((g) => in3d || !g.needs_3d);
  const has = (g: Group, k: string) => list(mix[g.key]).includes(k);
  const ready = READY.filter((r) => in3d || !GROUPS.some((g) => g.needs_3d && r.mix[g.key]));
  return page(`${s.name}: look recipe`, "/projects", `<p class="lead">What this show's pictures are made with. Take a ready mix or choose your own. The next video uses it, and finished videos stay as they are.</p>
    <div class="card"><small>Now</small><br><b>${esc(mixWords(mix))}</b></div>
    ${in3d ? "" : `<p class="muted">Light and surfaces aren't offered here: they need a show in the 3D look.</p>`}
    <h2>Ready mixes</h2><form method="post" action="${action}">${ready.map((r) => `<button name="ready" value="${r.key}" class="way"><b>${esc(r.name)}</b><span>${esc(mixWords(r.mix))}</span></button>`).join("")}</form>
    <h2>Mix your own</h2><form method="post" action="${action}">${groups.map((g) => `<h3>${esc(g.name)}</h3><p class="muted">${esc(g.says)} ${esc(g.cost)}</p>${g.many
      ? `<div class="ticks">${g.items.map((i) => `<label title="${esc(i.says)}"><input type="checkbox" name="${g.key}" value="${i.key}"${has(g, i.key) ? " checked" : ""}>${esc(i.name)}</label>`).join("")}</div>`
      : `<select name="${g.key}" aria-label="${esc(g.name)}"><option value="">As it is</option>${g.items.map((i) => `<option value="${i.key}"${has(g, i.key) ? " selected" : ""}>${esc(i.name)}: ${esc(i.says)}</option>`).join("")}</select>`}`).join("")}
    <p><button class="big">Save this mix</button></p></form>
    <form method="post" action="${action}"><button name="ready" value="none">Take everything off</button></form>
    <details class="help"><summary>What no mix can do yet</summary><ul>${BOOK.cannot.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></details>`, { msg, back: [`/projects/${slug}`, s.name] });
}

export async function saveMix(request: Request, env: Env, slug: string, who: string): Promise<Response> {
  const s = await find(env, slug);
  if (!s || s.kind !== "series") return redirect("/projects", "That show is not here.");
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(`/projects/${slug}/mix`, "That did not send. Try again."); }
  const ready = f.get("ready");
  const picked = ready === null ? Object.fromEntries(GROUPS.map((g) => [g.key, f.getAll(g.key).map(String)])) : READY.find((r) => r.key === ready)?.mix ?? {};
  const mix = tidy(picked as Mix, s.level === "model");
  await env.DB.prepare("UPDATE shows SET mix = ?, updated_at = ? WHERE slug = ?").bind(Object.keys(mix).length ? JSON.stringify(mix) : "", now(), slug).run();
  await did(env, `s:${slug}`, who, `Changed the look recipe: ${mixWords(mix)}.`).run();
  return redirect(`/projects/${slug}/mix`, "Saved. The next video uses it. To change a finished one, open it and make its video again.");
}
