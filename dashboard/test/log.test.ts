import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { sessionCookie } from "../src/password";

const KEY = "teammate rai";
const L = "http://localhost", owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const team: any = { ...env, GITHUB_TOKEN: "", DASHBOARD_PASSWORD: "correct horse", SESSION_SECRET: "s".repeat(40) };
const get = (p: string, e = owner, cookie = "") => worker.fetch(new Request(`${L}${p}`, { headers: { Cookie: cookie } }), e);
const text = async (p: string, e = owner, cookie = "") => (await get(p, e, cookie)).text();
const post = (p: string, form: Record<string, string>, e = owner, cookie = "") => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L, Cookie: cookie }, body: new URLSearchParams(form) }), e);
// a teammate's run uses the shared engine token and names its person (X-Person); KEY stands for teammate rai's run
const engine = (p: string, body?: unknown, key = "engine-secret-token") => {
  const person = key === KEY ? "rai" : "", token = key === KEY ? "engine-secret-token" : key;
  return worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: `Bearer ${token}`, ...(person ? { "X-Person": person } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) }), env as any);
};
const to = (r: Response) => decodeURIComponent(r.headers.get("location") ?? "");
let n = 0;
const line = (o: Record<string, unknown> = {}) => ({ uid: `entry-${String(++n).padStart(6, "0")}`, at: new Date(Date.now() - 60_000 + n).toISOString(), kind: "ai", task: "Write the script", provider: "claude", model: "opus", seconds: 75, ok: true, asked: "Write <b>it</b>", answered: '{"title":"Phone"}', ...o });
const rai = async () => (await sessionCookie(team, new URL(L), `i${(await env.DB.prepare("SELECT id FROM invites").first<any>()).id}`)).split(";")[0];
const choices = async (key?: string) => ((await (await engine("/api/ais", undefined, key)).json()) as any).choices;

beforeEach(async () => {
  for (const t of ["ai_log", "ai_choices", "ai_keys", "episodes", "topics", "videos", "invites", "activity"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  for (const [id, by] of [["ep1", ""], ["ep2", "invite:rai"]]) await env.DB.prepare("INSERT INTO episodes (id, series, title, stage, status, run_by, created_at, updated_at) VALUES (?, 's1', 'The phone', 'script', 'running', ?, '2026-12-26T10:00:00Z', '2026-12-26T10:00:00Z')").bind(id, by).run();
  await env.DB.prepare("INSERT INTO invites (name, key_hash, created_at) VALUES ('rai', 'x', '')").run();
});

describe("the cost log", () => {
  it("shows each step's cost and the running total, marks estimates, and says when a cost isn't known", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [
      line({ provider: "openai", model: "gpt-6.2-sol", usd: 0.0123, estimated: true, used: { in: 1000, out: 300 } }),
      line({ provider: "openrouter", model: "x/y", usd: 0.5, estimated: false }),
      line({ provider: "deepseek", model: "chat", usd: null, estimated: true }),
      line({ provider: "gemini", model: "gemini-helium", usd: 0, estimated: false })] });
    const page = await text("/episodes/ep1");
    expect(page).toContain("$0.51 so far");
    expect(page).toContain("1 request with a cost the service didn't say");
    const all = await text("/log/e:ep1");
    expect(all).toContain("$0.0123 (estimate)");
    expect(all).toContain("$0.50");
    expect(all).toContain("cost not known");
    const home = await text("/");
    expect(home).toContain("Spent on paid AIs");
    expect(home).toContain("<b>$0.51</b>");
    const row = await env.DB.prepare("SELECT used, person FROM ai_log WHERE provider = 'openai'").first<any>();
    expect(JSON.parse(row.used)).toEqual({ in: 1000, out: 300 });
    expect(row.person).toBe("");
  });

  it("lets a teammate log their own explainer, not the owner's", async () => {
    const mine = await env.DB.prepare("INSERT INTO topics (title, profile, source, status, asked_by, created_at) VALUES ('A', 'p', 'manual', 'approved', '', '') RETURNING id").first<any>();
    const theirs = await env.DB.prepare("INSERT INTO topics (title, profile, source, status, asked_by, created_at) VALUES ('B', 'p', 'manual', 'approved', 'invite:rai', '') RETURNING id").first<any>();
    expect((await engine("/api/log", { ref: `t:${theirs.id}`, entries: [line()] }, KEY)).status).toBe(200);
    expect((await engine("/api/log", { ref: `t:${mine.id}`, entries: [line()] }, KEY)).status).toBe(403);
  });

  it("logs a teammate's paid calls while they improve the owner's explainer, and only while that runs", async () => {
    const mine = await env.DB.prepare("INSERT INTO topics (title, profile, source, status, asked_by, created_at) VALUES ('A', 'p', 'manual', 'made', '', '') RETURNING id").first<any>();
    const job = (status: string) => JSON.stringify({ round: 1, status, asks: [], usd: 0, by: "invite:rai", at: new Date().toISOString() });
    await env.DB.prepare("INSERT INTO videos (topic_id, profile, status, improve, created_at, updated_at) VALUES (?, 'p', 'awaiting_approval', ?, '', '')").bind(mine.id, job("running")).run();
    expect((await engine("/api/log", { ref: `t:${mine.id}`, entries: [line({ usd: 0.35 })] }, KEY)).status).toBe(200);
    await env.DB.prepare("UPDATE videos SET improve = ?").bind(job("done")).run();
    expect((await engine("/api/log", { ref: `t:${mine.id}`, entries: [line()] }, KEY)).status).toBe(403);
  });
});

describe("the log", () => {
  it("shows who did what on the episode's page, every step on its own page, and the full text of one", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [line(), line({ ok: false, error: "status 429", answered: "", provider: "claude", model: "opus" }),
      line({ kind: "switch", was: "claude:opus", provider: "gemini", model: "gemini-3.8-flash", note: "its allowance is used up", ok: null }), line({ kind: "work", task: "Draw the episode", provider: "", model: "", seconds: 700 })] });
    const page = await text("/episodes/ep1");
    expect(page).toContain("Who did what");
    expect(page).toContain("2 requests");
    const all = await text("/log/e:ep1");
    expect(all).toContain("Gemini 3.8 Flash took over");
    expect(all).toContain("Claude Opus was doing &quot;Write the script&quot;, but its allowance is used up.");
    expect(all).toContain("Done by the computer, no AI, 12 minutes");
    expect(all).toContain('data-poll="8"');
    const one = await text(/\/log\/entry\/\d+/.exec(all)![0]);
    expect(one).toContain("Write &lt;b&gt;it&lt;/b&gt;");
    expect(one).toContain("&quot;title&quot;: &quot;Phone&quot;");
    expect(await text("/log")).toContain("2 AI requests, 1 failed try, another AI took over once");
  });

  it("shows an AI at work, then its result, and keeps an entry sent twice once", async () => {
    const begun = line({ ok: null, seconds: null, asked: "", answered: "" }), done = { ...begun, ok: true, seconds: 5, answered: "done" };
    await engine("/api/log", { ref: "e:ep1", entries: [begun] });
    expect(await text("/log/e:ep1")).toContain("Working now");
    await engine("/api/log", { ref: "e:ep1", entries: [done] });
    await engine("/api/log", { ref: "e:ep1", entries: [begun, done] });
    expect(await text("/log/e:ep1")).not.toContain("Working now");
    expect((await env.DB.prepare("SELECT ok, answered FROM ai_log").all()).results).toEqual([{ ok: 1, answered: "done" }]);
  });

  it("says so when an AI never reported back", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [line({ ok: null, seconds: null, at: new Date(Date.now() - 3600_000).toISOString() })] });
    expect(await text("/log/e:ep1")).toContain("Never finished");
  });

  it("clears the long texts after 90 days and keeps the line", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [line({ at: "2026-01-01T00:00:00Z" })] });
    expect(await env.DB.prepare("SELECT asked, answered, kept, task FROM ai_log").first()).toEqual({ asked: "", answered: "", kept: 0, task: "Write the script" });
  });

  it("takes entries only from an engine, and from a teammate's only for their own work", async () => {
    expect((await engine("/api/log", { ref: "e:ep1", entries: [line()] }, "wrong")).status).toBe(401);
    expect((await engine("/api/log", { ref: "e:ep1", entries: [line()] }, KEY)).status).toBe(403);
    expect((await engine("/api/log", { ref: "t:1", entries: [line()] }, KEY)).status).toBe(403);
    expect((await engine("/api/log", { ref: "e:ep2", entries: [line()] }, KEY)).status).toBe(200);
    for (const bad of [{ ref: "x:1", entries: [line()] }, { ref: "e:ep1", entries: [] }, { ref: "e:ep1", entries: [line({ kind: "odd" })] }]) expect((await engine("/api/log", bad)).status).toBe(400);
  });

  it("needs a sign-in to read", async () => {
    expect(await text("/log/e:ep1", team)).not.toContain("The phone");
    expect((await get("/log/e:nothing")).status).toBe(404);
    expect((await get("/log/entry/999999")).status).toBe(404);
  });
});

describe("choosing the AIs", () => {
  it("starts from today's setup, saves a choice for the engine and goes back", async () => {
    expect(await choices()).toEqual({});
    expect(await text("/ais")).toContain('<option value="">Claude Opus · your Claude plan (usual)</option>');
    expect(to(await post("/ais", { "show.write": "gemini:gemini-helium", "show.judge": "" }))).toContain("Saved.");
    expect(await choices()).toEqual({ "show.write": "gemini:gemini-helium" });
    expect(await text("/ais")).toContain('<option value="gemini:gemini-helium" selected>');
    await post("/ais", { "show.write": "" });
    expect(await choices()).toEqual({});
  });

  it("refuses an AI that is not offered for the step", async () => {
    expect(to(await post("/ais", { "show.voice": "claude:opus" }))).toContain("Not saved");
    expect(await choices()).toEqual({});
  });

  it("keeps each person's choices to their own work, explainers included", async () => {
    const theirs = await text("/ais", team, await rai());
    expect(theirs).toContain("explainer.write");
    await post("/ais", { "show.write": "claude:haiku", "explainer.write": "claude:opus" }, team, await rai());
    expect(await choices()).toEqual({});
    expect(await choices(KEY)).toEqual({ "show.write": "claude:haiku", "explainer.write": "claude:opus" });
  });

  it("offers paid AIs with their price, takes a typed model for an open service, and refuses one of the wrong kind", async () => {
    const page = await text("/ais");
    expect(page).toContain('<optgroup label="Ready to use">');
    expect(page).toContain("ElevenLabs v4 · paid</option>");
    expect(await text("/ais/keys")).toContain("<tr><td>ElevenLabs v4</td><td>$0.08</td><td>per 1,000 characters</td></tr>");  // the exact price
    expect(page).toContain('name="explainer.video"');
    expect(to(await post("/ais", { step: "explainer.write", service: "openrouter", model: "some-lab/new-model" }))).toContain("Saved.");
    expect(await choices()).toEqual({ "explainer.write": "openrouter:some-lab/new-model" });
    expect(await text("/ais")).toContain('<optgroup label="Typed by you"><option value="openrouter:some-lab/new-model" selected>');
    expect(to(await post("/ais", { "explainer.write": "elevenlabs:eleven_v4" }))).toContain("Not saved");
    expect(to(await post("/ais", { "show.voice": "elevenlabs:eleven_v4" }))).toContain("Not saved"); // the cast speaks in Gemini voices
    expect(to(await post("/ais", { step: "explainer.write", service: "openrouter", model: "bad model;drop" }))).toContain("Not saved");
  });

  it("marks the AIs a person's engine has no key for, from the services it reports", async () => {
    await engine("/api/engine", { run: 7, usage: [], keys: ["gemini", "elevenlabs", "local", "not-a-service"] });
    const page = await text("/ais");
    expect(page).toContain("ElevenLabs v4 · paid</option>");
    expect(page).toContain("GPT-6.2 Sol · paid · needs a key");
    expect(page).toContain('<optgroup label="More (needs a key)">');
    expect(page).toContain("Keys your last run reported");
    expect(page).not.toContain("not-a-service");
  });

  it("remembers who asked for an explainer, so the owner's Claude is never used for a teammate's", async () => {
    await post("/new", { kind: "explainer", brief: "Mine" });
    const cookie = await rai();
    await post("/new", { kind: "explainer", brief: "Theirs" }, team, cookie);
    await post("/topics/add", { title: "Theirs too" }, team, cookie);
    await engine("/api/topics", { topics: [{ profile: "geography", title: "From trends" }] });
    const rows = (await env.DB.prepare("SELECT title, asked_by FROM topics ORDER BY id").all<any>()).results;
    expect(rows.map((r) => [r.title, r.asked_by])).toEqual([["Mine", ""], ["Theirs", "invite:rai"], ["Theirs too", "invite:rai"], ["From trends", null]]);
    await post(`/topics/${(await env.DB.prepare("SELECT id FROM topics WHERE title = 'From trends'").first<any>()).id}/approve`, {}, team, cookie);
    expect((await env.DB.prepare("SELECT asked_by FROM topics WHERE title = 'From trends'").first<any>()).asked_by).toBe("invite:rai");
  });
});

describe("the AIs page made simple", () => {
  it("says plainly what is paid, warns on a pick without its key and goes back to free in one tap", async () => {
    const owner: any = { ...env, DEV_NO_AUTH: "1" };
    const go = (p: string, form?: Record<string, string>) =>
      worker.fetch(new Request(`http://localhost${p}`, form ? { method: "POST", headers: { Origin: "http://localhost" }, body: new URLSearchParams(form) } : {}), owner);
    expect(await (await go("/ais")).text()).toContain("Everything runs on free AIs.");
    await go("/ais", { "explainer.voice": "elevenlabs:eleven_v4" });
    await env.DB.prepare("INSERT INTO ai_keys (person, services, seen_at) VALUES ('', '[\"gemini\"]', '2026-12-27T00:00:00Z') ON CONFLICT(person) DO UPDATE SET services = excluded.services").run();
    const page = await (await go("/ais")).text();
    expect(page).toContain("1 step uses a paid AI");
    expect(page).toContain("Not in use yet: it needs your ElevenLabs key.");
    expect(page).toContain("Use the free AIs everywhere");
    await go("/ais", { reset: "1" });
    expect(await (await go("/ais")).text()).toContain("Everything runs on free AIs.");
  });

  it("keeps the log of a teammate's second attempt at the same topic", async () => {
    const t = (await env.DB.prepare("INSERT INTO topics (profile, title, source, status, asked_by, created_at) VALUES ('geography', 'T', 'manual', 'making', 'invite:rai', 'x')").run()).meta.last_row_id;
    await env.DB.prepare("INSERT INTO videos (topic_id, profile, status, created_at, updated_at) VALUES (?, 'geography', 'needs_attention', 'x', 'x')").bind(t).run();
    const res = await engine("/api/log", { ref: `t:${t}`, entries: [line()] }, KEY);
    expect(res.status).toBe(200);
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM ai_log WHERE ref = ?").bind(`t:${t}`).first<any>()).n).toBe(1);
  });
});
