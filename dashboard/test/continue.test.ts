import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { plainIssue } from "../src/stages";

const L = "http://localhost", dev: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const text = async (p: string) => (await worker.fetch(new Request(L + p), dev)).text();
const press = async (p: string) => (await worker.fetch(new Request(L + p, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(), redirect: "manual" }), dev)).headers.get("location") ?? "";
const engine = async (p: string, body?: unknown) => {
  const res = await worker.fetch(new Request(L + p, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token" }, body: body === undefined ? undefined : JSON.stringify(body) }), dev);
  return { status: res.status, body: (await res.json()) as any };
};
const one = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).first<any>();
const VOICE = [{ check: "run", detail: "video maker exit 1: VoiceError: no voice could read it. gemini: the recording does not match the script (91% of words heard)" }];
const SCRIPT = { sections: [{ heading: "A border", narration: "The border runs through town.", shots: ["A map of the town"], claims: [{ text: "C", source_url: "https://src.example/a", quote: "q" }] }] };
const PARTS = {
  stages: { sources: { start: "2027-01-01T21:28:00Z", end: "2027-01-01T21:30:00Z" }, voice: { start: "2027-01-01T21:40:00Z", end: "2027-01-01T21:50:00Z" } },
  ais: { "explainer.write": { "claude:haiku": { ok: 0, failed: 4, why: "the key was refused" }, "gemini:gemini-helium": { ok: 2, failed: 0 } } }, chosen: { "explainer.write": "claude:haiku" },
  sources: [{ title: "Town <hall>", url: "https://src.example/a" }, { title: "Odd", url: "javascript:alert(1)" }],
  takes: [{ file: "take_1.mp3", engine: "gemini", why: "91% of the words were heard" }], files: ["take_1.mp3", "../../other/secret.mp3"],
};
async function video(status: string, o: { issues?: unknown; script?: object; parts?: object; files?: unknown; topic?: string } = {}) {
  const t = (await env.DB.prepare("INSERT INTO topics (profile, title, source, status, created_at) VALUES ('geography', 'The town border' || (SELECT CASE COUNT(*) WHEN 0 THEN '' ELSE ' ' || COUNT(*) END FROM topics), 'manual', ?, 'x')").bind(o.topic ?? "failed").run()).meta.last_row_id;
  const v = (await env.DB.prepare("INSERT INTO videos (topic_id, profile, status, metadata, files, issues, script, parts, created_at, updated_at) VALUES (?, 'geography', ?, '{}', ?, ?, ?, ?, '2027-01-01T21:28:00Z', '2027-01-01T21:51:00Z')")
    .bind(t, status, JSON.stringify(o.files ?? []), JSON.stringify(o.issues ?? VOICE), JSON.stringify(o.script ?? SCRIPT), o.parts === undefined ? JSON.stringify(PARTS) : JSON.stringify(o.parts)).run()).meta.last_row_id;
  return { t, v };
}
beforeEach(async () => { for (const t of ["videos", "topics", "activity", "ai_log"]) await env.DB.prepare(`DELETE FROM ${t}`).run(); });

describe("the page of a run that stopped", () => {
  it("says why in plain words, keeps the exact message, and shows where it stopped", async () => {
    const { v } = await video("needs_attention"), page = await text(`/videos/${v}`);
    expect(page).toContain("the check that listens to it turned the recordings down");
    expect(page).toContain("The exact message");
    expect(page).toContain("The town border");
    expect(page).toMatch(/Record the voice<\/b>[\s\S]{0,200}Stopped here/);
    expect(page).toMatch(/Write the script<\/b>[\s\S]{0,200}Done/);
    expect(page).toMatch(/Choose the pictures<\/b>[\s\S]{0,200}Not made/);
  });
  it("plays a recording that was turned down and says why, and never links outside the video's own files", async () => {
    const { v } = await video("needs_attention"), page = await text(`/videos/${v}`);
    expect(page).toContain(`videos/${v}/parts/take_1.mp3`);
    expect(page).toContain("91% of the words were heard");
    expect(page).not.toContain("secret.mp3");
    expect(page).not.toContain('href="javascript:');
    expect(page).toContain("Town &lt;hall&gt;");
  });
  it("shows the AI that was chosen beside the one that did the work", async () => {
    const { v } = await video("needs_attention"), page = await text(`/videos/${v}`);
    expect(page).toContain("Your choice wasn't used.");
    expect(page).toContain("the key was refused");
    expect(page).toContain("failed 4 times");
  });
  it("shows a run from before the stages were kept", async () => {
    const { v } = await video("needs_attention");
    await env.DB.prepare("UPDATE videos SET parts = '' WHERE id = ?").bind(v).run();
    const page = await text(`/videos/${v}`);
    expect(page).toContain("The border runs through town.");
    expect(page).toContain("/continue");
  });
  it("keeps a message it doesn't know, and a check's own sentence", () => {
    expect(plainIssue({ check: "run", detail: "something new" })).toBe("something new");
    expect(plainIssue({ check: "qa:black", detail: "Black picture at 0:12" })).toBe("Black picture at 0:12");
  });
});

describe("continue and redo the voice", () => {
  for (const [way, redo] of [["continue", ""], ["voice", "voice"]]) it(`${way} goes on with the same video`, async () => {
    const { t, v } = await video("needs_attention");
    await press(`/videos/${v}/${way}`);
    const topic = await one("SELECT * FROM topics WHERE id = ?", t);
    expect(topic.status).toBe("approved");
    expect(topic.priority).toBeGreaterThan(0);
    expect(JSON.parse(topic.resume)).toEqual({ video: v, redo });
    const waiting = await text(`/videos/${v}`);
    expect(waiting).toContain("It goes on soon");
    expect(waiting).not.toContain(`/videos/${v}/continue`);
    expect((await engine("/api/state")).body.topics.find((x: any) => x.id === t).resume).toBe(topic.resume);
    expect((await engine(`/api/videos/${v}`)).body).toEqual({ status: "needs_attention", script: SCRIPT, metadata: {}, parts: PARTS });
    expect((await engine("/api/videos", { topic_id: t, profile: "geography", continue: v })).body.id).toBe(v);
    expect(await one("SELECT status, issues, script FROM videos WHERE id = ?", v)).toEqual({ status: "making", issues: "[]", script: JSON.stringify(SCRIPT) });
    expect(await one("SELECT status, resume FROM topics WHERE id = ?", t)).toEqual({ status: "making", resume: "" });
    expect((await one("SELECT COUNT(*) AS n FROM videos")).n).toBe(1);
  });
  it("isn't offered when the script itself has a problem", async () => {
    const { t, v } = await video("needs_attention", { issues: [{ check: "facts", detail: "Wrong year" }] });
    const page = await text(`/videos/${v}`);
    expect(page).not.toContain(`/videos/${v}/continue`);
    expect(page).toContain(`/videos/${v}/again`);
    await press(`/videos/${v}/continue`);
    expect((await one("SELECT status FROM topics WHERE id = ?", t)).status).toBe("failed");
  });
  it("can be called off, and the finished video stays waiting for approval", async () => {
    const { t, v } = await video("awaiting_approval", { issues: [], topic: "made", files: [{ file: "l.mp4", role: "long", key: `videos/1/l.mp4` }] });
    await press(`/videos/${v}/voice`);
    expect(await text(`/videos/${v}`)).not.toContain(`/videos/${v}/approve`);
    await press(`/videos/${v}/stay`);
    expect(await one("SELECT status, resume FROM topics WHERE id = ?", t)).toEqual({ status: "made", resume: "" });
    expect((await one("SELECT status FROM videos WHERE id = ?", v)).status).toBe("awaiting_approval");
    expect(await text(`/videos/${v}`)).toContain(`/videos/${v}/approve`);
  });
  it("starting again makes a new video and keeps this one", async () => {
    const { t, v } = await video("needs_attention");
    await press(`/videos/${v}/again`);
    expect(await one("SELECT status, resume FROM topics WHERE id = ?", t)).toEqual({ status: "approved", resume: "" });
    expect((await engine("/api/videos", { topic_id: t, profile: "geography" })).body.id).not.toBe(v);
    expect((await one("SELECT status FROM videos WHERE id = ?", v)).status).toBe("needs_attention");
  });
  it("refuses a video of another topic, and one that was decided on since", async () => {
    const a = await video("needs_attention"), b = await video("approved", { topic: "approved" });
    expect((await engine("/api/videos", { topic_id: b.t, profile: "geography", continue: a.v })).status).toBe(409);
    await env.DB.prepare("UPDATE topics SET resume = ? WHERE id = ?").bind(JSON.stringify({ video: b.v, redo: "" }), b.t).run();
    expect((await engine("/api/videos", { topic_id: b.t, profile: "geography", continue: b.v })).status).toBe(409);
    expect(await one("SELECT status, resume FROM topics WHERE id = ?", b.t)).toEqual({ status: "made", resume: "" });
  });
  it("leaves Home once it waits to go on", async () => {
    const { v } = await video("needs_attention");
    expect(await text("/")).toContain("See what happened");
    await press(`/videos/${v}/continue`);
    expect(await text("/")).not.toContain("See what happened");
  });
  it("needs the engine's token to read a video", async () => {
    const { v } = await video("needs_attention");
    expect((await worker.fetch(new Request(`${L}/api/videos/${v}`), dev)).status).toBe(401);
  });
});
