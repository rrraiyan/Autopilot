import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { plain, readable, stepName, taskName, whyFailed } from "../src/words";

// storage that answers nothing real: only the signed links are looked at
const L = "http://localhost", dev: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "", GITHUB_REPO: "" };
const raw = (p: string, init: RequestInit = {}) => worker.fetch(new Request(L + p, { redirect: "manual", ...init }), dev);
const text = async (p: string) => (await (await raw(p)).text()).replace(/&#39;/g, "'");
const press = async (p: string, form: Record<string, string> = {}) => decodeURIComponent((await raw(p, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(form) })).headers.get("location") ?? "");
const engine = (p: string, body?: unknown, person = "") => raw(p, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token", ...(person ? { "X-Person": person } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
const one = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).first<any>();
const run = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).run();
const ago = (mins: number) => new Date(Date.now() - mins * 60_000).toISOString();
const PARTS = {
  stages: { script: { start: "2027-01-01T22:00:00Z", end: "2027-01-01T22:10:00Z" }, check: { start: "2027-01-01T22:10:00Z", end: "2027-01-01T22:11:00Z" }, voices: { start: "2027-01-01T22:11:00Z" } },
  ais: { "show.write": { "claude:opus": { ok: 0, failed: 2, why: "its key was refused" }, "gemini:gemini-helium": { ok: 1, failed: 0 } } }, chosen: { "show.write": "claude:opus" },
  scenes: [{ place: "living_room", lines: [{ who: "Abbu", key: "abbu", text: "কে খাইসে <cake>?", voice: "voices/000.wav", seconds: 2, still: "stills/000.jpg" }, { who: "Ammu", key: "ammu", text: "Ami na", voice: "../../secret.wav" }] }],
  takes: [{ file: "turned-down/abbu-1.wav", who: "abbu", why: "a word was missing" }],
};
const episode = (id: string, status: string, stage: string, mins = 1, parts: unknown = "", by = "") =>
  run("INSERT INTO episodes (id, series, title, stage, status, detail, brief, parts, run_by, created_at, updated_at) VALUES (?, 's1', 'First salary', ?, ?, '', 'An idea', ?, ?, ?, ?)", id, stage, status, parts ? JSON.stringify(parts) : "", by, ago(600), ago(mins));

beforeEach(async () => {
  for (const t of ["ai_log", "allowance", "engine_status", "episodes", "topics", "videos", "invites", "activity", "posts", "shorts"]) await run(`DELETE FROM ${t}`);
  await run("INSERT INTO invites (name, key_hash, created_at) VALUES ('rai', 'x', '')");
});

describe("an episode's page", () => {
  it("shows every stage and every scene, and never links outside the episode's own files", async () => {
    await episode("e1", "stopped", "voices", 1, PARTS);
    const html = await text("/episodes/e1");
    expect(html).toMatch(/Write the script<\/b>[\s\S]{0,200}Done/);
    expect(html).toMatch(/Record the voices<\/b>[\s\S]{0,200}Stopped here/);
    expect(html).toMatch(/Draw the video<\/b>[\s\S]{0,200}Not made/);
    expect(html).toContain("Scene 1: Living room");
    expect(html).toContain("&lt;cake&gt;");
    expect(html).toContain("/episodes/e1/kept/voices/000.wav");
    expect(html).toContain("a word was missing");
    expect(html).toContain("Your choice wasn't used.");
    expect(html).not.toContain("secret.wav");
  });

  it("gives files only under their own names", async () => {
    await episode("e1", "stopped", "voices", 1, PARTS);
    for (const bad of ["voices/..%2F..%2Fx.wav", "voices/x.exe", "other/000.wav"]) expect((await raw(`/episodes/e1/kept/${bad}`)).status).toBe(404);
  });

  it("takes the parts only from the run that works on it", async () => {
    await episode("e1", "running", "voices");
    expect((await engine("/api/episodes/e1/parts", PARTS, "rai")).status).toBe(404);
    expect((await engine("/api/episodes/e1/parts", { scenes: "no" })).status).toBe(400);
    expect((await engine("/api/episodes/e1/parts", PARTS)).status).toBe(200);
    expect(JSON.parse((await one("SELECT parts FROM episodes")).parts).scenes).toHaveLength(1);
  });

  it("asks for one part again, only one that was made", async () => {
    await episode("e1", "stopped", "voices", 1, PARTS);
    const html = await text("/episodes/e1");
    expect(html).toContain("Record Abbu's voice again");
    expect(html).not.toContain("Draw the video again");
    expect(await press("/episodes/e1/redo", { part: "drawing" })).toContain("can't be made again right now");
    expect(await press("/episodes/e1/redo", { part: "voices:abbu" })).toContain("Asked to record Abbu's voice again");
    const e = (await (await engine("/api/episodes")).json() as any).episodes[0];
    expect([e.resume, e.redo]).toEqual([1, "voices:abbu"]);
    await engine("/api/episodes/e1", { resume_taken: true, status: "running" });
    expect(await one("SELECT resume, redo FROM episodes")).toEqual({ resume: 0, redo: "" });
  });

  it("offers every part of a finished episode, also one whose page was never told what it made, and an approved one", async () => {
    await episode("e1", "approved", "done");
    await run("INSERT INTO posts (show, episode, n, type, slot_at, created_at, updated_at) VALUES ('s1', 'e1', 0, 'video', '2099-01-01T00:00:00Z', '', ''), ('s1', 'e1', 1, 'short', '2099-01-02T00:00:00Z', '', '')");
    const html = await text("/episodes/e1");
    for (const t of ["Record all the voices again", "Add the movement and music again", "Draw the video again", "Make the Shorts again", "Check the story again", "Write a new script"]) expect(html).toContain(t);
    expect(html.indexOf("Redo a step")).toBeLessThan(html.indexOf("Every stage"));
    expect(await press("/episodes/e1/redo", { part: "pictures" })).toContain("Asked to add the movement and music again");
    expect(await one("SELECT status, resume, redo FROM episodes")).toEqual({ status: "awaiting_approval", resume: 1, redo: "pictures" });
    expect((await env.DB.prepare("SELECT n FROM posts").all()).results).toEqual([{ n: 1 }]); // the old version never goes out; an approved Short keeps its place, held back
    expect(await text("/episodes/e1")).toContain("In line to add the movement and music again");
    expect(await text("/episodes/e1")).not.toContain("/episodes/e1/approve");
    expect(await press("/episodes/e1/approve")).toContain("about to be made again");
  });

  it("can keep the version that was finished before a new try failed", async () => {
    await episode("e1", "failed", "render", 1, PARTS);
    expect(await press("/episodes/e1/keep")).toContain("no earlier version");
    await run("UPDATE episodes SET video_key = 'episodes/e1/v.mp4'");
    expect(await text("/episodes/e1")).toContain("Keep the earlier version");
    await press("/episodes/e1/keep");
    expect(await one("SELECT stage, status FROM episodes")).toEqual({ stage: "done", status: "awaiting_approval" });
  });
});

describe("an episode whose cloud run ended without a word", () => {
  it("is explained on its page and goes on with Continue, without waiting for the cloud to notice", async () => {
    await episode("e1", "running", "script", 17);
    const html = await text("/episodes/e1");
    expect(html).toContain("What happened");
    expect(html).toContain("No reason was given.");
    expect(html).toContain("/episodes/e1/continue");
    expect(html).not.toContain("hasn't started");
    expect(html).toContain("It stopped before its first step");
    expect(await press("/episodes/e1/continue")).toContain("Continue asked");
    expect(await one("SELECT status, resume FROM episodes")).toEqual({ status: "stopped", resume: 1 });
  });

  it("goes on with Start the cloud now too, and the Activity page says what came of it", async () => {
    await episode("e1", "running", "script", 17);
    await episode("e2", "running", "script", 2);
    expect(await text("/activity")).toMatch(/Needs a look now[\s\S]*First salary[\s\S]*Gone quiet/);
    expect(await press("/engine/start")).toContain("1 episode that had gone quiet goes on");
    expect((await env.DB.prepare("SELECT id, resume FROM episodes ORDER BY id").all()).results).toEqual([{ id: "e1", resume: 1 }, { id: "e2", resume: 0 }]);
    expect(await text("/activity")).toContain("Asked the cloud to start now. The cloud can't be started from here yet.");
  });

  it("is not hidden behind another episode of the same person that is still at work", async () => {
    await episode("e1", "running", "script", 17);
    await engine("/api/engine", { detail: "cloud", working: "e1", usage: [] });
    await run("UPDATE allowance SET updated_at = ? WHERE source = 'at:e1'", ago(17));
    await engine("/api/engine", { detail: "cloud", working: "e2", usage: [{ label: "x", used: 1, limit: 2, resets: ago(-60) }] });
    expect(await text("/episodes/e1")).toContain("Gone quiet");
  });
});

describe("an explainer that went quiet while it was being made", () => {
  const explainer = async (mins: number) => {
    const t = (await run("INSERT INTO topics (profile, title, source, status, created_at) VALUES ('geography', 'The town border', 'manual', 'making', 'x')")).meta.last_row_id;
    const script = { sections: [{ heading: "A", narration: "The border runs through town.", shots: ["A map"], claims: [] }] };
    const v = (await run("INSERT INTO videos (topic_id, profile, slug, status, script, created_at, updated_at) VALUES (?, 'geography', 'the-town-border', 'making', ?, ?, ?)", t, JSON.stringify(script), ago(60), ago(mins))).meta.last_row_id;
    await run("INSERT INTO allowance (person, source, usage, updated_at) VALUES ('', ?, '[]', ?)", `run:${v}`, ago(mins));
    return { t, v };
  };
  it("is explained and goes on", async () => {
    const { t, v } = await explainer(20), html = await text(`/videos/${v}`);
    expect(html).toContain("What happened");
    expect(html).toContain("No reason was given.");
    expect(await press(`/videos/${v}/continue`)).not.toContain("already in line");
    expect((await one("SELECT status FROM videos")).status).toBe("needs_attention");
    expect(JSON.parse((await one("SELECT resume FROM topics WHERE id = ?", t)).resume)).toEqual({ video: v, redo: "" });
  });
  it("is left alone while it still answers", async () => {
    const { v } = await explainer(2);
    expect(await text(`/videos/${v}`)).not.toContain("What happened");
    expect(await press(`/videos/${v}/continue`)).toContain("already in line or being made");
  });
  it("goes by its topic until it has a title", async () => {
    await explainer(2);
    for (const p of ["/videos", "/library"]) { const html = await text(p); expect(html).toContain("The town border"); expect(html).not.toContain("the-town-border"); }
  });
});

describe("a show", () => {
  it("says why ideas failed, and tries a failed set-up again", async () => {
    await run("DELETE FROM shows WHERE slug = 'ng'");
    await run("INSERT INTO shows (slug, name, genre, kind, status, detail, ideas_wanted, created_at, updated_at) VALUES ('ng', 'Night Guard', 'horror', 'series', 'ready', '', 1, '', ?)", ago(1));
    expect((await engine("/api/shows/ng/ideas", { failed: "every AI was too busy" })).status).toBe(200);
    expect(await text("/projects/ng")).toContain("every AI was too busy");
    expect(await press("/projects/ng/again")).toContain("nothing to try again");
    await run("UPDATE shows SET status = 'failed', detail = 'Painting kept failing.' WHERE slug = 'ng'");
    expect(await text("/projects/ng")).toContain("/projects/ng/again");
    await press("/projects/ng/again");
    expect((await one("SELECT status FROM shows WHERE slug = 'ng'")).status).toBe("queued");
    await run("DELETE FROM shows WHERE slug = 'ng'");
  });
});

describe("the log in plain words", () => {
  const entry = (i: number, o: object) => ({ uid: `entry-${String(i).padStart(6, "0")}`, at: new Date(Date.now() - 60_000 + i).toISOString(), kind: "ai", step: "Long video: choosing a picture for every phrase", task: "Looking at pictures", provider: "gemini", model: "gemini-3.5-flash-lite", seconds: 3, ok: true, ...o });
  it("makes one line of a job done many times, says why a try failed, and doesn't worry about the price of free AIs", async () => {
    await episode("e1", "running", "script");
    expect((await engine("/api/log", { ref: "e:e1", entries: [...Array(8)].map((_, i) => entry(i, i === 3 ? { ok: false, error: "HTTP 503 overloaded" } : {})) })).status).toBe(200);
    for (const p of ["/episodes/e1", "/log/e:e1"]) {
      const html = await text(p);
      expect(html).toContain("Choose the pictures <small>8 steps");
      expect(html).toContain("Choose the best picture, 8 times");
      expect(html).toContain("It failed because it was too busy.");
      expect(html).toContain("No extra cost");
      expect(html).not.toContain("cost not known");
    }
    expect(await text("/")).not.toContain("Spent on paid AIs");
  });
  it("turns the engine's own words into plain ones", () => {
    expect(plain("searches that failed and were counted as no results: met museum 12")).toBe("12 picture searches got no answer (Met Museum), so pictures came from the other libraries.");
    expect(plain("reel_2.mp4: the same picture (france.png) shows twice in a row at 0:17.")).toBe("Reel 2: the same picture (france) shows twice in a row at 0:17.");
    expect(plain("render: episode.mp4 and the reels are ready in out\\ep01-v4")).toBe("The episode is ready.");
    expect(stepName("Script: writing (writer model)")).toBe("Write the script");
    expect(taskName("Draw 1 Short(s)")).toBe("Draw 1 Short");
    expect(taskName("Something new")).toBe("Something new");
    expect(whyFailed("Invalid bearer token 401")).toBe("its key was refused");
  });
  it("shows a report without its Markdown, and escapes what is in it", () => {
    const html = readable("# Logic check\n\n## Pass 1: 1 major, 0 minor\n- **major**, lines [3]: <b>He</b> knows\n\n## Lines changed\n\n**Through-line:** She wins.");
    expect(html).toBe("<p><b>Round 1: 1 big and 0 small problems</b></p><ul><li><b>Big</b>, lines 3: &lt;b&gt;He&lt;/b&gt; knows</li></ul><p><b>Lines that were changed</b></p><p><b>The story in one sentence:</b> She wins.</p>");
    const judges = readable("# T (claude)\n\n| Round | viewer | logic | Average |\n|---|---|---|---|\n| 1 | 7 fix | 9 pass | 8.0 |\n\n## Script\n\n```\nsecret lines\n```\n\n## Final panel notes\n\n## viewer: 7/10, fix\n- unclear");
    expect(judges).toContain("Round 1, A first-time viewer 7 (needs work), Logic 9 (passed), Average 8.0");
    expect(judges).toContain("A first-time viewer: 7 out of 10, needs work");
    expect(judges).not.toContain("secret lines");
  });
});
