import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const L = "http://localhost", dev: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const text = async (p: string) => (await worker.fetch(new Request(L + p), dev)).text();
const press = async (p: string) => decodeURIComponent((await worker.fetch(new Request(L + p, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(), redirect: "manual" }), dev)).headers.get("location") ?? "").replace(/\+/g, " ");
const engine = async (p: string, body?: unknown) => (await worker.fetch(new Request(L + p, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token" }, body: body === undefined ? undefined : JSON.stringify(body) }), dev)).json() as any;
const one = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).first<any>();
const at = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
const episode = (id: string, status: string, o: { log?: string; stage?: string; age?: number } = {}) => env.DB.prepare("INSERT INTO episodes (id, series, title, stage, status, log, created_at, updated_at) VALUES (?, 'bangla-comedy', ?, ?, ?, ?, 'x', ?)")
  .bind(id, `Title ${id}`, o.stage ?? "voices", status, o.log ?? "cloud: started", at(o.age ?? 1)).run();
async function explainer(title: string, topic: string, video = "") {
  const t = (await env.DB.prepare("INSERT INTO topics (profile, title, source, status, priority, created_at) VALUES ('geography', ?, 'manual', ?, 1, 'x')").bind(title, topic).run()).meta.last_row_id;
  const v = video && (await env.DB.prepare("INSERT INTO videos (topic_id, profile, status, metadata, script, created_at, updated_at) VALUES (?, 'geography', ?, ?, '{}', ?, ?)").bind(t, video, JSON.stringify({ title, progress: "Long video: voicing" }), at(9), at(1)).run()).meta.last_row_id;
  return { t, v };
}
beforeEach(async () => { for (const t of ["videos", "topics", "episodes", "activity", "allowance", "runs", "engine_status"]) await env.DB.prepare(`DELETE FROM ${t}`).run(); });

describe("pausing an episode", () => {
  it("asks the run at work to stop, and only that run", async () => {
    await episode("a", "running"); await episode("b", "running");
    expect(await press("/episodes/a/pause")).toContain("Pausing");
    expect(await text("/episodes/a")).toContain("It stops within about a minute");
    expect(await engine("/api/engine", { detail: "cloud", working: "a" })).toEqual({ ok: true, pause: true });
    expect(await engine("/api/engine", { detail: "cloud", working: "b" })).toEqual({ ok: true });
    expect(await engine("/api/engine", { detail: "cloud", working: "" })).toEqual({ ok: true });
  });
  it("stays paused for hours: not in need of a hand, not quiet, and nothing the engine takes up", async () => {
    await episode("a", "running"); await press("/episodes/a/pause");
    await engine("/api/episodes/a", { status: "paused", detail: "Kept." });
    await env.DB.prepare("UPDATE episodes SET updated_at = ?, resume = 1").bind(at(60 * 72)).run();
    const row = (await engine("/api/episodes")).episodes[0], home = await text("/");
    expect([row.status, row.resume, row.rerun]).toEqual(["paused", 0, 0]);
    expect((await one("SELECT pause FROM episodes")).pause).toBe("");
    expect(home).not.toContain("Stopped, needs you"); expect(home).not.toContain("Gone quiet"); expect(home).not.toContain("hasn't started");
    expect(home).toMatch(/<b>Paused<\/b>[\s\S]*Title a[\s\S]*\/episodes\/a\/resume/);
    expect(await text("/episodes/a")).toContain("Paused here");
  });
  it("is not woken by a report that was already on its way, but a finished video counts", async () => {
    await episode("a", "waiting"); await press("/episodes/a/pause");
    expect((await one("SELECT status FROM episodes")).status).toBe("paused");
    await engine("/api/episodes/a", { status: "running", stage: "voices" });
    expect((await one("SELECT status FROM episodes")).status).toBe("paused");
    expect((await engine("/api/engine", { detail: "cloud", working: "a" })).pause).toBe(true);
    await engine("/api/episodes/a", { status: "awaiting_approval", stage: "done" });
    expect((await one("SELECT status FROM episodes")).status).toBe("awaiting_approval");
  });
  it("one that parks itself while it is pausing ends up paused, not waiting to go on by itself", async () => {
    await episode("a", "running"); await press("/episodes/a/pause");
    await engine("/api/episodes/a", { status: "waiting", detail: "Waiting for a free daily allowance" });
    expect(await one("SELECT status, pause FROM episodes")).toEqual({ status: "paused", pause: "" });
  });
  it("goes on with Resume, and an episode that was never started goes back in line", async () => {
    await episode("a", "paused"); await episode("b", "queued", { log: "", stage: "script" });
    expect(await press("/episodes/a/resume")).toContain("Resumed");
    await press("/episodes/b/pause"); await press("/episodes/b/resume");
    expect((await one("SELECT status FROM episodes WHERE id = 'a'")).status).toBe("waiting");
    expect((await one("SELECT status FROM episodes WHERE id = 'b'")).status).toBe("queued");
    await env.DB.prepare("UPDATE episodes SET updated_at = ?").bind(at(60 * 20)).run();
    expect(await text("/episodes/a")).toContain("Not started"); // a resumed one that nobody takes up is said, like any request
  });
  it("refuses what is not being made", async () => {
    await episode("a", "awaiting_approval");
    expect(await press("/episodes/a/pause")).toContain("nothing to pause");
    expect(await press("/episodes/a/resume")).toContain("not paused");
  });
});

describe("pausing an explainer", () => {
  it("asks the run to stop, keeps its page, and goes on only with Resume, in the same video", async () => {
    const { t, v } = await explainer("Borders", "making", "making");
    expect(await text(`/videos/${v}`)).toContain(`/videos/${v}/pause`);
    expect(await press(`/videos/${v}/pause`)).toContain("Pausing");
    expect(await engine("/api/engine", { run: v, usage: [] })).toEqual({ ok: true, pause: true });
    await engine(`/api/videos/${v}`, { status: "paused", issues: [], parts: { redo: "voice" } });
    await env.DB.prepare("UPDATE videos SET updated_at = ?").bind(at(60 * 72)).run();
    const state = await engine("/api/state"), home = await text("/"), page = await text(`/videos/${v}`);
    expect(state.topics).toEqual([]);
    expect(await one("SELECT v.status, v.pause, t.status AS topic FROM videos v JOIN topics t ON t.id = v.topic_id")).toEqual({ status: "paused", pause: "", topic: "paused" });
    expect(home).not.toContain("Needs a look"); expect(home).toMatch(/<b>Paused<\/b>[\s\S]*Borders/);
    expect(page).toContain("Resume"); expect(page).not.toContain("What happened"); expect(page).not.toContain("Save changes");
    await press(`/videos/${v}/continue`);
    const topic = await one("SELECT status, resume FROM topics WHERE id = ?", t);
    expect(topic.status).toBe("approved"); expect(JSON.parse(topic.resume)).toEqual({ video: v, redo: "voice" });
    expect(await engine("/api/videos", { topic_id: t, profile: "geography", continue: v })).toEqual({ id: v });
    expect((await one("SELECT status FROM videos")).status).toBe("making");
  });
  it("can be paused while it only waits, before and after Resume", async () => {
    const { t } = await explainer("Rivers", "approved");
    await press(`/topics/${t}/pause`);
    expect((await engine("/api/state")).topics).toEqual([]);
    expect(await text(`/topics/${t}`)).toContain("Resume");
    await press(`/topics/${t}/now`);
    expect((await one("SELECT status FROM topics")).status).toBe("approved");
    const b = await explainer("Borders", "paused", "paused");
    await press(`/videos/${b.v}/continue`); await press(`/videos/${b.v}/stay`);
    expect((await one("SELECT status FROM topics WHERE id = ?", b.t)).status).toBe("paused");
  });
});

it("Home tells what is being made, waiting and paused apart", async () => {
  await episode("a", "running"); await episode("b", "queued", { log: "", stage: "script" }); await explainer("Borders", "making", "making"); await explainer("Rivers", "paused", "paused");
  const home = await text("/"), line = home.indexOf("<b>Waiting</b>"), held = home.indexOf("<b>Paused</b>");
  for (const [title, from, to] of [["Title a", 0, line], ["Borders", 0, line], ["Title b", line, held], ["Rivers", held, home.length]] as const) expect(home.slice(from, to)).toContain(title);
  expect(home).toContain("are made side by side");
});
