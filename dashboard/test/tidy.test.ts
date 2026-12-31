import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = async (p: string, form: Record<string, string> = {}, from = "") =>
  decodeURIComponent((await worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L, ...(from ? { Referer: from } : {}) }, body: new URLSearchParams(form) }), owner)).headers.get("location") ?? "");
const engine = async (p: string, body?: unknown) =>
  (await worker.fetch(new Request(`${L}${p}`, { method: body ? "POST" : "GET", headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), env)).json() as any;
const setting = (key: string, value: string) => env.DB.prepare("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)").bind(key, value).run();
const topic = async (title: string, profile: string, status: string) =>
  (await env.DB.prepare("INSERT INTO topics (profile, title, source, status, created_at) VALUES (?, ?, 'trend', ?, '2026-12-30T00:00:00Z')").bind(profile, title, status).run()).meta.last_row_id;
const between = (h: string, a: string, b: string) => { const from = h.indexOf(a); expect(from, a).toBeGreaterThan(-1); return h.slice(from, h.indexOf(b, from + a.length)); };

beforeEach(async () => {
  for (const t of ["episodes", "topics", "settings", "runs", "activity", "show_ideas", "ai_choices", "ai_keys"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
});

describe("a topic approved under another subject", () => {
  beforeEach(async () => {
    await topic("Approved geography", "geography", "approved");
    await topic("Suggested geography", "geography", "proposed");
    await topic("Suggested history", "history", "proposed");
    await setting("active_profile", "history");
  });

  it("is still handed to the engine, while suggestions follow the subject", async () => {
    expect((await engine("/api/state")).topics.map((t: any) => t.title).sort()).toEqual(["Approved geography", "Suggested history"]);
  });

  it("is still on the Ideas page, with its subject, like every suggestion", async () => {
    const h = await get("/topics");
    for (const t of ["Approved geography", "Suggested geography", "Suggested history"]) expect(h).toContain(t);
    expect(between(h, "Lined up", "Suggestions")).toContain("Geography");
  });

  it("counts as chosen on Home", async () => {
    await setting("topic_mode", "manual");
    expect(await get("/")).not.toContain("No topic chosen");
  });
});

describe("an explainer run that made nothing", () => {
  it("is told on Home until a topic is lined up", async () => {
    await setting("topic_mode", "auto");
    await env.DB.prepare("INSERT INTO runs (job, last_start, last_end, status, detail) VALUES ('make', '2026-12-30T19:29:00Z', '2026-12-30T19:31:00Z', 'ok', 'No topic chosen for this week')").run();
    expect(await get("/")).toContain("The last explainer run made nothing");
    await topic("Now there is one", "geography", "approved");
    expect(await get("/")).not.toContain("made nothing");
  });
});

describe("the Ideas page", () => {
  it("has each show's ideas beside the explainer ones, and asks for more", async () => {
    await engine("/api/shows/s1", { name: "Show One", status: "ready" });
    await env.DB.prepare("INSERT INTO show_ideas (show, title, pitch, created_at) VALUES ('s1', 'The lost shoe', 'A shoe goes missing.', '2026-12-30T00:00:00Z')").run();
    const h = await get("/topics");
    expect(h).toContain("<h1>Ideas</h1>");
    expect(h).toContain("Show One");
    expect(h).toMatch(/action="\/projects\/s1\/ideas\/\d+\/start"/);
    expect(h.includes('action="/projects/s1/ideas"') || h.includes("on their way")).toBe(true);
  });
});

describe("going back", () => {
  it("every page but Home has a way back, always in the same place", async () => {
    for (const p of ["/projects", "/new", "/calendar", "/results", "/activity", "/library", "/topics", "/ais", "/ais/keys", "/log", "/settings", "/team"]) expect(await get(p), p).toMatch(/<main[^>]*>(<p class="msg"[^]*?<\/p>)?<a class="back"/);
    expect(await get("/")).not.toContain('class="back"');
  });

  it("a button pressed on a list returns to that list", async () => {
    await engine("/api/episodes/a", { stage: "done", status: "awaiting_approval" });
    expect(await post("/episodes/a/approve", {}, `${L}/library?msg=old`)).toMatch(/^\/library\?msg=Approved/);
    const t = await topic("T", "geography", "proposed");
    expect(await post(`/topics/${t}/approve`, {}, `${L}/`)).toMatch(/^\/\?msg=Topic approved/);
    expect(await post(`/topics/${t}/reject`, {}, `${L}/topics/${t}`)).toMatch(/^\/topics\?msg=/);
  });

  it("never follows an address from another site", async () => {
    await engine("/api/episodes/a", { stage: "done", status: "awaiting_approval" });
    expect(await post("/episodes/a/approve", {}, "https://evil.example/x")).toMatch(/^\/episodes\/a\?msg=/);
  });
});

describe("Activity", () => {
  it("folds by show, with the explainers in a fold of their own", async () => {
    for (const s of ["s1", "s2"]) { await engine(`/api/shows/${s}`, { name: `Show ${s}`, status: "ready" }); await engine(`/api/episodes/e-${s}`, { series: s, title: `Episode ${s}`, status: "running" }); }
    await env.DB.prepare("INSERT INTO activity (ref, kind, author, text, created_at) VALUES ('j:make', 'step', 'The cloud', 'No topic chosen for this week', '2026-12-30T00:00:00Z')").run();
    const h = await get("/activity");
    expect([...h.matchAll(/<details class="card fold" data-k="([^"]+)"/g)].map((m) => m[1]).sort()).toEqual(["explainers", "s1", "s2"]);
    expect(between(h, 'data-k="s1"', "</details>")).toContain("Episode s1");
    expect(between(h, 'data-k="s1"', "</details>")).not.toContain("Episode s2");
    expect(between(h, 'data-k="explainers"', "</details>")).toContain("No topic chosen for this week");
  });
});

describe("the AIs pages", () => {
  it("take a model that isn't listed through one small form", async () => {
    const h = await get("/ais");
    expect(h.match(/name="model"/g)).toHaveLength(1);
    expect(h).not.toContain(".typed");
    expect(await post("/ais", { step: "explainer.write", service: "openrouter", model: "some-lab/new-model" })).toContain("Saved.");
    expect(await get("/ais")).toContain('<option value="openrouter:some-lab/new-model" selected>');
    expect(await post("/ais", { step: "explainer.music", service: "deepseek", model: "x" })).toContain("Not saved: DeepSeek can't do");
    expect(await post("/ais", { step: "nope", service: "openrouter", model: "x" })).toContain("Not saved");
  });

  it("keep keys and prices on a page of their own, a row each", async () => {
    await env.DB.prepare("INSERT INTO ai_keys (person, services, seen_at) VALUES ('', '[\"gemini\"]', '2026-12-30T00:00:00Z')").run();
    expect(await get("/ais")).not.toContain("ELEVENLABS_API_KEY");
    const h = await get("/ais/keys");
    expect(between(h, "<b>ElevenLabs</b>", "</div></div>")).toContain("ELEVENLABS_API_KEY_");
    expect(between(h, "<b>Gemini</b>", "</div></div>")).toContain("Connected");
    expect(h).toMatch(/<tr><td>ElevenLabs v4<\/td><td>\$0\.08<\/td>/);
    expect(h).not.toMatch(/sk-|secretsecret/);
  });
});
