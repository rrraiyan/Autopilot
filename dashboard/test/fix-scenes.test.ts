import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const L = "http://localhost", dev: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "", GITHUB_REPO: "" };
const raw = (p: string, init: RequestInit = {}) => worker.fetch(new Request(L + p, { redirect: "manual", ...init }), dev);
const text = async (p: string) => (await (await raw(p)).text()).replace(/&#39;/g, "'").replace(/&quot;/g, '"');
const press = async (p: string, form: Record<string, string> = {}) => decodeURIComponent((await raw(p, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(form) })).headers.get("location") ?? "");
const engine = async (p: string, body?: unknown) => (await raw(p, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token" }, body: body === undefined ? undefined : JSON.stringify(body) })).json() as Promise<any>;
const one = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).first<any>();
const run = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).run();
const PARTS = { scenes: [
  { place: "living_room", lines: [{ n: 0, who: "Abbu", key: "abbu", text: "One  two", voice: "voices/000.wav", seconds: 2, still: "stills/000.jpg", at: 0 }, { n: 1, who: "Ammu", key: "ammu", text: "Three", at: 2.3 }] },
  { place: "roof", lines: [{ n: 2, who: "Abbu", key: "abbu", text: "Four", at: 6.5 }] }],
  changed: [{ scene: 1, asked: "darker", did: "It is night now.", cannot: "The moon can't move." }] };
const SCRIPT = { v: "1", title: "T", notes: [], scenes: [{ place: "roof", room: [], lines: [{ n: 0, who: "Abbu", text: "One", room: [] }] }] };
const episode = (status = "awaiting_approval", parts: unknown = PARTS) =>
  run("INSERT INTO episodes (id, series, title, stage, status, detail, brief, parts, video_url, step, review, script_ok, created_at, updated_at) VALUES ('e1', 's1', 'First', 'done', ?, '', 'An idea', ?, 'https://v.example/e1.mp4', 3, 1, 1, 'x', 'x')", status, JSON.stringify(parts));
const asked = async () => (await engine("/api/episodes/e1")).fixes;

beforeEach(async () => { for (const t of ["episodes", "posts", "shorts", "activity", "decisions", "shows"]) await run(`DELETE FROM ${t}`); });

describe("fix scenes of an episode", () => {
  it("shows each scene to watch, each line to hear, and what came of the last change", async () => {
    await episode();
    const html = await text("/episodes/e1/scenes");
    expect(html).toContain("https://v.example/e1.mp4#t=0,6.5");
    expect(html).toContain("https://v.example/e1.mp4#t=6.5\"");
    expect(html).toContain("/episodes/e1/kept/voices/000.wav");
    expect(html).toContain("You asked: darker");
    expect(html).toContain("The moon can't move.");
    const page = await text("/episodes/e1");
    expect(page).toContain("/episodes/e1/scenes#scene-2");
    expect(page).toContain("It is night now.");
    expect(page.match(/class="redo">Redo</g)!.length).toBe(8); // six steps and two scenes
  });

  it("sends only what was asked for, all of it at once, and asks for approval again", async () => {
    await episode("approved");
    await run("INSERT INTO posts (show, episode, n, type, slot_at, created_at, updated_at) VALUES ('s1', 'e1', 0, 'video', '2099-01-01T00:00:00Z', '', '')");
    // the words come back as they were shown: a space more or less is no change
    const to = await press("/episodes/e1/scenes", { c0: " more\n fear ", t0: "One two", t1: "Three", s1: "angrier", o1: "1", t2: "Five" });
    expect(to).toContain("Asked to change 2 scenes and 2 lines.");
    expect(await asked()).toEqual([{ scene: 0, change: "more fear" }, { line: 1, say: "angrier" }, { scene: 1, change: "" }, { line: 2, text: "Five" }]);
    expect(await one("SELECT status, resume, redo, script_ok FROM episodes")).toEqual({ status: "awaiting_approval", resume: 1, redo: "scenes", script_ok: 1 });
    expect(await one("SELECT COUNT(*) AS n FROM posts")).toEqual({ n: 0 });
    expect(await text("/episodes/e1")).toContain("In line to change 2 scenes and 2 lines");
    expect(await text("/episodes/e1/scenes")).not.toContain("<textarea");
    await engine("/api/episodes/e1", { resume_taken: true, status: "running" });
    expect(await asked()).toEqual([]);
  });

  it("asks for nothing when nothing was chosen, and never for an episode that is closed", async () => {
    await episode();
    expect(await press("/episodes/e1/scenes", { c0: " ", t0: "One two", t1: "", t2: "Four" })).toContain("Nothing is chosen yet");
    expect(await press("/episodes/e1/redo", { part: "scenes" })).toContain("can't be made again right now");
    await run("UPDATE episodes SET status = 'rejected'");
    expect(await press("/episodes/e1/scenes", { c0: "x" })).toContain("can't be made again right now");
    expect((await one("SELECT resume FROM episodes")).resume).toBe(0);
  });

  it("keeps a person's yes to the script when only the lines they changed come back", async () => {
    await episode();
    await engine("/api/episodes/e1", { script: SCRIPT, script_stays: true });
    expect(await one("SELECT script_ok, script <> '' AS there FROM episodes")).toEqual({ script_ok: 1, there: 1 });
    await engine("/api/episodes/e1", { script: SCRIPT });
    expect((await one("SELECT script_ok FROM episodes")).script_ok).toBe(0);
  });

  it("goes back to the version before only when there is one", async () => {
    await episode();
    expect(await press("/episodes/e1/redo", { part: "before" })).toContain("can't be made again");
    await run("UPDATE episodes SET parts = ?", JSON.stringify({ ...PARTS, before: true }));
    expect(await text("/episodes/e1/scenes")).toContain("Use the version before");
    expect(await press("/episodes/e1/redo", { part: "before" })).toContain("Asked to bring back the version before");
  });
});

describe("the other steps", () => {
  it("has the script read again after a new story check, for a person who reads scripts first", async () => {
    await episode();
    await press("/episodes/e1/redo", { part: "check" });
    expect(await one("SELECT redo, script_ok FROM episodes")).toEqual({ redo: "check", script_ok: 0 });
  });

  it("writes a new script as a new episode of the same step, and leaves the finished one alone", async () => {
    await episode("approved");
    expect(await press("/episodes/e1/script/again", { note: "Abbu loses the money" })).toContain("A new script is asked for");
    const rows = (await env.DB.prepare("SELECT id, status, step, brief FROM episodes ORDER BY created_at DESC").all<any>()).results;
    expect(rows.map((r) => [r.status, r.step]).sort()).toEqual([["approved", 3], ["queued", 3]]);
    expect(rows.find((r) => r.status === "queued").brief).toContain("Abbu loses the money");
  });

  it("holds an approved Short back while its episode is made again", async () => {
    await episode();
    await run("INSERT INTO shows (slug, name, genre, kind, status, created_at, updated_at) VALUES ('s1', 'S', 'comedy', 'series', 'ready', '', '')");
    await run("INSERT INTO shorts (episode, n, title, status, stamp, updated_at) VALUES ('e1', 1, 'A', 'approved', 'a', '')");
    await run("INSERT INTO posts (show, episode, n, type, slot_at, place, fixed, cut, created_at, updated_at) VALUES ('s1', 'e1', 1, 'short', ?, 1, 1, 'a', '', '')", new Date(Date.now() + 3600_000).toISOString());
    const due = async () => (await engine("/api/posts?shows=s1")).due.length;
    expect(await due()).toBe(1);
    await press("/episodes/e1/redo", { part: "drawing" });
    expect(await due()).toBe(0);
    await engine("/api/episodes/e1", { resume_taken: true, status: "running", stage: "voices" });
    expect(await due()).toBe(0);
    await run("UPDATE episodes SET status = 'paused' WHERE id = 'e1'");
    expect(await due()).toBe(0);
    await run("UPDATE episodes SET status = 'running' WHERE id = 'e1'");
    await engine("/api/episodes/e1", { stage: "done", status: "awaiting_approval" });
    expect(await due()).toBe(1);
  });
});
