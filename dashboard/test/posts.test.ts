import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { enqueue } from "../src/posts";
import { parseSlots, slotTimes, slotWords, when } from "../src/plan";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string, data: Record<string, string> = {}) => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);
const engine = (method: string, p: string, body?: unknown, token = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method, headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), env);
const rows = async () => (await env.DB.prepare("SELECT * FROM posts ORDER BY slot_at").all<any>()).results;
const SLOTS = [{ days: "daily", time: "13:00", type: "short" }, { days: "daily", time: "21:00", type: "short" }, { days: "fri", time: "20:00", type: "video" }];
const short = (stamp = "a") => ({ title: "S", stamp, seconds: 20 });
const to = (res: Response) => decodeURIComponent(res.headers.get("location")!);
const piece = (n: number) => ({ show: "com", episode: "ep", n, title: "S", cut: "a", approved: true });
const soon = (mins: number) => new Date(Date.now() + mins * 60_000).toISOString();

beforeEach(async () => {
  for (const t of ["posts", "shorts", "episodes", "shows", "allowance", "channels"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("INSERT INTO shows (slug, name, genre, language, premise, status, created_at, updated_at, slots, yt_channel) VALUES ('com', 'Com', 'comedy', 'bangla', 'p', 'ready', 'x', 'x', ?, 'Mine')").bind(JSON.stringify(SLOTS)).run();
  await engine("POST", "/api/episodes/ep", { title: "Ep", series: "com", stage: "done", status: "awaiting_approval" });
  for (const n of [1, 2, 3]) await engine("POST", `/api/episodes/ep/shorts/${n}`, short());
});

describe("slots", () => {
  it("are Dhaka times, in order, on the right weekdays", () => {
    const from = Date.parse("2026-12-24T08:00:00Z"); // Thursday 14:00 in Dhaka: today's 13:00 has gone
    expect(slotTimes(SLOTS, from, 2).map((x) => x.at)).toEqual(["2026-12-24T15:00:00.000Z", "2026-12-25T07:00:00.000Z", "2026-12-25T14:00:00.000Z", "2026-12-25T15:00:00.000Z"]);
    expect(when("2026-12-25T14:00:00.000Z")).toBe("Fri 25 Dec, 20:00");
    // 01:00 in Dhaka on Friday is still Thursday in UTC
    expect(slotTimes([{ days: "fri", time: "01:00", type: "any" }], Date.parse("2026-12-24T00:00:00Z"), 3).map((x) => x.at)).toEqual(["2026-12-24T19:00:00.000Z"]);
  });
});

describe("approving", () => {
  it("gives each video its own slot of the right kind", async () => {
    await post("/episodes/ep/shorts/approve-all");
    await post("/episodes/ep/approve");
    const r = await rows();
    expect(r).toHaveLength(4);
    expect(new Set(r.map((x) => x.slot_at)).size).toBe(4);
    expect(r.filter((x) => x.type === "video").map((x) => when(x.slot_at))[0]).toMatch(/^Fri .*20:00$/);
    expect(r.filter((x) => x.type === "short").map((x) => x.n)).toEqual([1, 2, 3]);
    await post("/episodes/ep/shorts/1/approve", { title: "S" }); // twice: no second post
    expect(await rows()).toHaveLength(4);
  });

  it("two at the same moment never share a slot", async () => {
    await Promise.all([1, 2, 3].map((n) => enqueue(env as any, piece(n))));
    expect(new Set((await rows()).map((x) => x.slot_at)).size).toBe(3);
  });

  it("rejecting or a new cut takes it off; no slot of its kind says so", async () => {
    await post("/episodes/ep/shorts/approve-all");
    await post("/episodes/ep/shorts/1/reject");
    await engine("POST", "/api/episodes/ep/shorts/2", short("b"));
    expect((await rows()).map((x) => x.n)).toEqual([3]);
    await env.DB.prepare("UPDATE shows SET slots = '[]'").run();
    const res = await post("/episodes/ep/approve");
    expect(to(res)).toContain("no publishing time");
    expect(await get("/calendar")).toContain('value="ep#0"');
  });

  it("moves in the queue, comes out and goes back in", async () => {
    await post("/episodes/ep/shorts/approve-all");
    const order = async () => (await rows()).map((x) => x.n), id = async (n: number) => (await rows()).find((x) => x.n === n).id, times = (await rows()).map((x) => x.slot_at);
    await post(`/calendar/${await id(3)}/first`);
    expect(await order()).toEqual([3, 1, 2]);
    await post(`/calendar/${await id(1)}/down`);
    expect(await order()).toEqual([3, 2, 1]);
    expect((await rows()).map((x) => x.slot_at)).toEqual(times); // the times stay, the videos move
    await post(`/calendar/${await id(3)}/off`);
    expect((await rows()).map((x) => [x.n, x.slot_at])).toEqual([[2, times[0]], [1, times[1]]]); // the rest move up
    await post("/calendar/pick", { item: "ep#3", how: "next" });
    expect(await order()).toEqual([2, 1, 3]);
    expect(to(await post("/calendar/pick", { item: "ep#0", how: "next" }))).toContain("Approve it first"); // never approved
  });
});

describe("approving is not publishing", () => {
  it("without a channel nothing joins the queue, and choosing one later publishes nothing old", async () => {
    await env.DB.prepare("UPDATE shows SET yt_channel = ''").run();
    await env.DB.prepare("INSERT INTO channels (id, title, token, created_at, updated_at) VALUES ('UCaaaaaaaa', 'Mine', 'x', 'x', 'x')").run();
    expect(to(await post("/episodes/ep/approve"))).toContain("isn't going on YouTube");
    await post("/channels/use", { show: "com", channel: "UCaaaaaaaa", publish: "auto" });
    expect(await rows()).toHaveLength(0);
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    expect((await rows()).map((x) => x.n)).toEqual([1]); // approved from now on: joins by itself
  });

  it("a show set to by hand, or the button that says so, leaves it out", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S", hold: "1" });
    await post("/calendar/times/com", { do: "mode", publish: "pick" });
    await post("/episodes/ep/shorts/2/approve", { title: "S" });
    expect(await rows()).toHaveLength(0);
    expect(await get("/episodes/ep")).toContain("It goes there only if you choose so");
  });

  it("a place nobody picked is never handed to the uploader", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S", hold: "1" });
    await env.DB.prepare("INSERT INTO posts (show, episode, n, type, slot_at, created_at, updated_at) VALUES ('com', 'ep', 1, 'short', ?, 'x', 'x')").bind(soon(60)).run(); // as older pages wrote it
    expect(((await (await engine("GET", "/api/posts?shows=com")).json()) as any).due).toEqual([]);
    expect(await rows()).toHaveLength(0);
  });
});

describe("publishing by hand", () => {
  const due = async () => ((await (await engine("GET", "/api/posts?shows=com,explainers")).json()) as any).due;
  beforeEach(async () => { await post("/calendar/times/com", { do: "mode", publish: "pick" }); await post("/episodes/ep/shorts/approve-all"); });

  it("now: handed over at once, whatever the queue holds", async () => {
    await post("/calendar/pick", { item: "ep#2", how: "next" });
    expect(to(await post("/calendar/pick", { item: "ep#3", how: "now" }))).toContain("to publish now");
    expect((await due()).filter((x: any) => x.go_now).map((x: any) => x.n)).toEqual([3]);
  });

  it("at a time of its own, which the queue leaves free; a past time is refused", async () => {
    expect(to(await post("/calendar/pick", { item: "ep#1", how: "at", date: "2020-01-01", time: "10:00" }))).toContain("still ahead");
    await post("/calendar/pick", { item: "ep#1", how: "at", date: "2040-02-03", time: "13:00" });
    expect((await rows())[0]).toMatchObject({ slot_at: "2040-02-03T07:00:00.000Z", fixed: 1 });
    await post(`/calendar/${(await rows())[0].id}/queue`);
    expect((await rows())[0].slot_at < "2040").toBe(true);
  });

  it("needs a channel, and a time that passed long ago is asked about instead of sent", async () => {
    await env.DB.prepare("UPDATE shows SET yt_channel = ''").run();
    expect(to(await post("/calendar/pick", { item: "ep#1", how: "now" }))).toContain("Choose a YouTube channel");
    await env.DB.prepare("UPDATE shows SET yt_channel = 'Mine'").run();
    await post("/calendar/pick", { item: "ep#1", how: "now" });
    await env.DB.prepare("UPDATE posts SET slot_at = ?").bind(soon(-13 * 60)).run();
    expect(await due()).toEqual([]);
    expect(await get("/calendar")).toContain("Choose a new time");
  });

  it("one that was moved after the uploader looked is not taken at the old time", async () => {
    await post("/calendar/pick", { item: "ep#1", how: "now" });
    const [p] = await due();
    await post(`/calendar/${p.id}/at`, { date: "2040-01-01", time: "10:00" });
    expect((await engine("POST", `/api/posts/${p.id}`, { status: "uploading", slot_at: p.slot_at })).status).toBe(409);
  });
});

describe("explainers", () => {
  const files = (v = "a") => JSON.stringify([{ file: "video.mp4", role: "long", key: `videos/4/${v}.mp4` }, { file: "reel_1.mp4", role: "reel", key: "videos/4/reel_1.mp4" }, { file: "script.json", role: "script", key: "videos/4/script.json" }]);
  const due = async () => ((await (await engine("GET", "/api/posts?shows=explainers")).json()) as any).due;
  beforeEach(async () => {
    await env.DB.prepare("INSERT INTO shows (slug, name, genre, language, status, created_at, updated_at, kind, slots, yt_channel) VALUES ('explainers', 'Explainers', 'explainer', 'english', 'ready', 'x', 'x', 'explainers', ?, 'Facts')").bind(JSON.stringify([{ days: "daily", time: "18:00", type: "video" }])).run();
    await env.DB.prepare("INSERT INTO topics (id, profile, title, source, status, created_at) VALUES (9, 'history', 'T', 'manual', 'made', 'x')").run();
    await env.DB.prepare("INSERT INTO videos (id, topic_id, profile, status, metadata, files, created_at, updated_at) VALUES (4, 9, 'history', 'awaiting_approval', ?, ?, 'x', 'x')")
      .bind(JSON.stringify({ title: "Concrete", description: "Sources", tags: ["old rome"], altered_or_synthetic: true, reels: { made: [{ file: "reel_1.mp4", title: "The secret" }] } }), files()).run();
  });

  it("can be given a channel, and an approved one takes the explainers' next time", async () => {
    await env.DB.prepare("UPDATE shows SET yt_channel = '' WHERE slug = 'explainers'").run();
    await env.DB.prepare("INSERT INTO channels (id, title, token, created_at, updated_at) VALUES ('UCaaaaaaaa', 'Facts', 'x', 'x', 'x')").run();
    expect(await get("/channels")).toContain("Explainers posts to");
    await post("/channels/use", { show: "explainers", channel: "UCaaaaaaaa", publish: "auto" });
    await post("/videos/4/approve");
    expect((await rows()).map((x) => [x.episode, x.n, when(x.slot_at).slice(-5)])).toEqual([["explainer-4", 0, "18:00"]]); // no time is set for its Reel, so that waits
    expect(await get("/calendar")).toContain("The secret");
  });

  it("uploads the approved file with its texts, then counts as published with its link", async () => {
    await post("/videos/4/approve", { hold: "1" });
    await post("/calendar/pick", { item: "explainer-4#0", how: "now" });
    const [p] = await due();
    expect(p).toMatchObject({ title: "Concrete", description: "Sources", tag_list: ["old rome"], synthetic: true, file_key: "videos/4/a.mp4", go_now: true });
    await engine("POST", `/api/posts/${p.id}`, { status: "uploading", slot_at: p.slot_at });
    expect(to(await post("/videos/4/reject", { note: "no" }))).toContain("being uploaded"); // its files are in use
    await engine("POST", `/api/posts/${p.id}`, { status: "uploaded", youtube_id: "abcdef12345" });
    expect(await env.DB.prepare("SELECT status, youtube_url FROM videos").first()).toEqual({ status: "published", youtube_url: "https://youtu.be/abcdef12345" });
    expect(await get("/videos/4")).toContain('value="explainer-4#1"'); // its Reel can still go out
  });

  it("a version nobody approved for publishing is not sent", async () => {
    await post("/videos/4/approve", { hold: "1" });
    await post("/calendar/pick", { item: "explainer-4#0", how: "now" });
    await env.DB.prepare("UPDATE videos SET files = ?").bind(files("b")).run();
    expect(await due()).toEqual([]);
    expect((await rows())[0]).toMatchObject({ status: "failed", error: expect.stringContaining("changed after") });
  });
});

describe("publishing times", () => {
  const at = (s: any, from: string, days: number) => slotTimes([{ time: "20:00", type: "any", ...s }], Date.parse(from), days).map((x) => when(x.at));
  it("every few days, once a month with its last day, and chosen weekdays", () => {
    expect(at({ days: "every", n: 2, from: "2027-01-03" }, "2027-01-01T00:00:00Z", 7)).toEqual(["Sun 3 Jan, 20:00", "Tue 5 Jan, 20:00", "Thu 7 Jan, 20:00"]);
    expect(at({ days: "monthly", on: 31 }, "2027-01-15T00:00:00Z", 60)).toEqual(["Sun 31 Jan, 20:00", "Sun 28 Feb, 20:00"]);
    expect(at({ days: "mon,thu" }, "2027-01-01T00:00:00Z", 8)).toEqual(["Mon 4 Jan, 20:00", "Thu 7 Jan, 20:00"]);
    expect(slotWords({ days: "mon,thu", time: "20:00", type: "short" })).toBe("Monday and Thursday at 20:00: a Short");
    expect(parseSlots('[{"days":"every","n":1,"from":"2027-01-03","time":"20:00","type":"any"},{"days":"soon","time":"20:00","type":"any"},{"days":"monthly","time":"20:00","type":"any"}]')).toEqual([]);
  });

  it("are added and removed on their own page, and the queue follows", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    for (const x of SLOTS.slice(0, 2)) await post("/calendar/times/com", { do: "remove", slot: JSON.stringify(x) });
    expect((await rows())[0].slot_at).toMatch(/^none/);
    expect(await get("/calendar")).toContain("No time yet");
    expect(to(await post("/calendar/times/com", { do: "add", repeat: "pick", time: "09:00", type: "short" }))).toContain("Tick at least one day");
    await post("/calendar/times/com", { do: "add", repeat: "monthly", monthday: "5", time: "09:00", type: "short" });
    expect(when((await rows())[0].slot_at)).toMatch(/ 5 \w+, 09:00$/);
    expect(await get("/calendar/times/com")).toContain("On the 5th of every month at 09:00: a Short");
  });
});

describe("names", () => {
  it("a show and an episode are renamed from their own pages", async () => {
    await post("/projects/com/rename", { name: "New name" });
    expect(await env.DB.prepare("SELECT name, settings_dirty FROM shows").first()).toEqual({ name: "New name", settings_dirty: 1 });
    await post("/episodes/ep/texts", { title: "Better title" });
    expect(await get("/episodes/ep")).toContain("Better title</h1>");
    await engine("POST", "/api/episodes/ep/shorts", { count: 3, episode: { title: "AI title", description: "AI words" } });
    expect(await env.DB.prepare("SELECT post_title, post_description FROM episodes").first()).toEqual({ post_title: "Better title", post_description: "AI words" });
  });
});

describe("the uploader", () => {
  const due = async () => (await (await engine("GET", "/api/posts?shows=com")).json()) as any;
  it("needs the token, and gets only approved videos of the next day", async () => {
    expect((await engine("GET", "/api/posts?shows=com", undefined, "no")).status).toBe(401);
    await post("/episodes/ep/shorts/approve-all");
    const r = await rows();
    await env.DB.batch([env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(60), r[0].id), env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(90), r[1].id), env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(3000), r[2].id)]);
    await env.DB.prepare("UPDATE shorts SET status = 'awaiting_approval' WHERE n = 2").run();
    const d = await due();
    expect(d.due.map((x: any) => [x.n, x.title, x.stamp, x.genre])).toEqual([[1, "S", "a", "comedy"]]);
    expect(((await (await engine("GET", "/api/posts?shows=")).json()) as any).due).toEqual([]);
  });

  it("missed slots move on, one per slot, instead of going out together", async () => {
    await post("/episodes/ep/shorts/approve-all");
    for (const [i, x] of (await rows()).entries()) await env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(-600 - i), x.id).run();
    await due();
    const r = await rows();
    expect(r.every((x) => x.slot_at > new Date().toISOString())).toBe(true);
    expect(new Set(r.map((x) => x.slot_at)).size).toBe(3);
  });

  it("a video can be taken once; then it cannot be moved or rejected away", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const id = (await rows())[0].id;
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploaded", youtube_id: "abcdef12345" })).status).toBe(409);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploading" })).status).toBe(200);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploading" })).status).toBe(409);
    expect(to(await post(`/calendar/${id}/off`))).toContain("already on its way");
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploaded", youtube_id: "\"><script>" })).status).toBe(400);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploaded", youtube_id: "abcdef12345" })).status).toBe(200);
    const res = await post("/episodes/ep/shorts/1/reject");
    expect(decodeURIComponent(res.headers.get("location")!)).toContain("YouTube Studio");
    expect(await get("/calendar")).toContain("https://youtu.be/abcdef12345");
  });

  it("an upload cut off is failed, not repeated by itself", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const id = (await rows())[0].id;
    await engine("POST", `/api/posts/${id}`, { status: "uploading" });
    await env.DB.prepare("UPDATE posts SET updated_at = ?").bind(soon(-180)).run();
    expect((await due()).due).toEqual([]);
    expect(await get("/")).toContain("Check YouTube Studio");
    await post(`/calendar/${id}/queue`);
    expect((await rows())[0].status).toBe("scheduled");
  });

  it("shows the channel, a sign-in problem, and results", async () => {
    await engine("POST", "/api/youtube/com", { channel: "Meeting & Friends" });
    expect(await get("/projects/com")).toContain("Meeting &amp; Friends ✓");
    await engine("POST", "/api/youtube/com", { problem: "Sign in again" });
    expect(await get("/calendar")).toContain("Sign in again");
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const id = (await rows())[0].id;
    await env.DB.prepare("UPDATE posts SET status = 'uploaded', youtube_id = 'abcdef12345', slot_at = ?").bind(soon(-60)).run();
    await engine("POST", `/api/posts/${id}`, { stats: { views: 1234, minutes: 90, avg_pct: 61.4, subs: 3 } });
    await engine("POST", `/api/posts/${id}`, { stats: { views: 1300 } });
    const html = await get("/results");
    for (const x of ["1,300", "1.5", "61%"]) expect(html).toContain(x);
  });

  it("results reach the ideas writer, and the budget meter shows what is left", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    await env.DB.prepare("UPDATE posts SET status = 'uploaded', views = 500, avg_pct = 71.6").run();
    const ctx = (await (await engine("GET", "/api/shows/com/context")).json()) as any;
    expect(ctx.episodes[0].results).toBe('Short "S": 500 views, 72% watched');
    await engine("POST", "/api/engine", { usage: [{ label: "Voice requests", used: 4, limit: 10, resets: soon(60) }, { label: "Old", used: 9, limit: 10, resets: soon(-60) }] });
    const html = await get("/");
    expect(html).toContain("<b>6</b> of about 10 left");
    expect(html).toContain("<b>10</b> of about 10 left"); // that day is over
  });
});
