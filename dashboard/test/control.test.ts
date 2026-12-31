// What the owner decides by hand: subjects, days, requests, and topics to look up.
import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
  for (const t of ["episodes", "topics", "videos", "settings", "runs", "activity", "subjects"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
});
const days = (d: Record<string, string>) => post("/settings", Object.fromEntries([["days_mode", "custom"], ...[1, 2, 3, 4, 5, 6, 7].map((n) => [`day${n}`, d[n] ?? ""])]));
const on = (day: string) => vi.setSystemTime(new Date(day));
const food = { name: "Food history", about: "Where dishes come from", audience: "Home cooks", style: "Light and funny" };

describe("your own subjects", () => {
  it("are added beside the three, can be picked everywhere, and reach the engine with their words", async () => {
    expect(await post("/subjects", food)).toBe("/subjects?msg=Food history added.");
    const page = await get("/subjects");
    for (const x of ["Geography", "History", "Science", "Food history", "Home cooks"]) expect(page).toContain(x);
    for (const p of ["/settings", "/topics", "/new?kind=explainer"]) expect(await get(p), p).toMatch(/<option value="own-food-history"[^>]*>Food history</);
    await post("/topics/add", { title: "Who invented biryani?", subject: "own-food-history" });
    await post("/new", { kind: "explainer", brief: "Why rice travels", subject: "own-food-history" });
    const state = await engine("/api/state");
    expect(state.topics.map((t: any) => t.profile)).toEqual(["own-food-history", "own-food-history"]);
    expect(state.subjects).toEqual([{ slug: "own-food-history", ...food }]);
    expect(await get("/topics")).toContain("Food history");
  });
  it("can be changed and removed, and a topic already lined up is still made", async () => {
    await post("/subjects", food);
    await post("/subjects/own-food-history", { ...food, style: "Serious" });
    await post("/topics/add", { title: "Salt", subject: "own-food-history" });
    await setting("active_profile", "own-food-history");
    await days({ 2: "own-food-history" });
    expect(await post("/subjects/own-food-history/remove")).toContain("removed");
    expect(await get("/settings")).not.toContain('value="own-food-history"');
    const state = await engine("/api/state");
    expect([state.subjects[0].style, state.topics.length, state.settings.active_profile, state.look_for]).toEqual(["Serious", 1, "geography", ["geography"]]);
    await post("/subjects", food); // the same name again brings it back
    expect(await get("/settings")).toContain('value="own-food-history"');
  });
  it("need a name of their own", async () => {
    expect(await post("/subjects", { name: " " })).toContain("name");
    expect(await post("/subjects", { name: "History" })).toContain("already");
    await post("/subjects", food);
    expect(await post("/subjects", food)).toContain("already");
    expect(await post("/subjects", { name: "\u0996\u09be\u09ac\u09be\u09b0" })).toContain("added"); // a name with no Latin letters
    expect(await post("/topics/add", { title: "X", subject: "nonsense" })).toContain("subject");
    expect((await engine("/api/state")).topics).toEqual([]);
  });
});

describe("the days explainers are made", () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"] }); });
  afterEach(() => { vi.useRealTimers(); });
  const due = (slot = "day") => engine(`/api/due?slot=${slot}`);
  it("are Monday, Wednesday and Friday until changed", async () => {
    for (const [day, make] of [["2027-01-04", true], ["2027-01-05", false], ["2027-01-06", true], ["2027-01-08", true], ["2027-01-10", false]] as const) {
      on(`${day}T06:00:00Z`);
      expect((await due()).make, day).toBe(make);
    }
    on("2027-01-04T07:23:00Z");
    expect((await due("ask")).make).toBe(false); // the checks for requests never start the day's own video
  });
  it("can each be off, or have a subject, and the page says when the next one is", async () => {
    on("2027-01-04T07:00:00Z");
    await days({ 2: "science", 7: "any" });
    expect(await get("/settings")).toMatch(/name="day2"[^]*?<option value="science" selected>/);
    expect(await get("/topics")).toContain("Tuesday");
    expect((await engine("/api/state")).look_for).toEqual(["geography", "science"]);
    on("2027-01-05T06:00:00Z");
    expect(await due()).toMatchObject({ make: true, subject: "science" });
    on("2027-01-04T06:00:00Z");
    expect((await due()).make).toBe(false);
    await post("/settings", { days_mode: "off" });
    on("2027-01-05T06:00:00Z");
    expect((await due()).make).toBe(false);
    expect(await get("/topics")).toContain("only when you ask");
    expect(await post("/settings", { days_mode: "custom", day1: "cooking" })).toContain("Not saved");
    await post("/settings", { days_mode: "auto" });
    expect(await get("/topics")).toContain("Monday, Wednesday and Friday");
  });
  it("don't hold up a request: the next check makes it, on the keys of whoever asked", async () => {
    on("2027-01-05T03:00:00Z");
    expect(await post("/new", { kind: "explainer", brief: "Tides" })).toContain("every few hours");
    const [t] = (await engine("/api/state")).topics;
    expect(await due("ask")).toEqual({ make: true, topic_id: t.id, person: "owner", subject: "" });
    await env.DB.prepare("UPDATE topics SET make_now_by = 'invite:Rai'").run();
    expect((await due("ask")).make).toBe(false); // nobody by that name
    await env.DB.prepare("INSERT OR IGNORE INTO invites (name, key_hash, created_at) VALUES ('Rai', 'h', 'x')").run();
    expect((await due("ask")).person).toBe("rai");
    await engine("/api/videos", { topic_id: t.id, profile: t.profile });
    expect((await due("ask")).make).toBe(false); // asked once, made once
  });
  it("takes turns, so one that can't start doesn't hold up the others; a removed person's is made on its day", async () => {
    on("2027-01-05T03:00:00Z");
    await env.DB.prepare("INSERT OR IGNORE INTO invites (name, key_hash, created_at) VALUES ('Rai', 'h', 'x')").run();
    await post("/new", { kind: "explainer", brief: "Tides" });
    await env.DB.prepare("UPDATE topics SET make_now_by = 'invite:Rai'").run();
    await post("/new", { kind: "explainer", brief: "Moons" });
    const [a, b] = (await env.DB.prepare("SELECT id FROM topics ORDER BY id").all<{ id: number }>()).results.map((t) => t.id);
    expect((await due("ask")).topic_id).toBe(a);
    on("2027-01-05T06:00:00Z");
    expect((await due("ask")).topic_id).toBe(b);
    on("2027-01-05T09:00:00Z");
    expect((await due("ask")).topic_id).toBe(a);
    expect(await get(`/topics/${a}`)).toContain("own keys, which haven");
    await env.DB.prepare("UPDATE invites SET revoked = 1").run();
    expect((await due("ask")).topic_id).toBe(b);
    expect(await get(`/topics/${a}`)).not.toContain("starts this one then");
    const waits = Object.fromEntries((await engine("/api/state")).topics.map((t: any) => [t.id, t.make_now_by]));
    expect(waits).toEqual({ [a]: null, [b]: "" });  // the day's run takes only what nobody waits for
  });
  it("a topic only lined up is not a request", async () => {
    on("2027-01-05T03:00:00Z");
    await post("/topics/add", { title: "Tides" });
    expect((await due("ask")).make).toBe(false);
  });
});

describe("a topic for a show's next episode", () => {
  it("is looked up when asked, and the page shows what was found", async () => {
    expect(await get("/new")).toContain('name="research"');
    await post("/new", { kind: "story", show: "bangla-comedy", brief: "The new metro fare", research: "1" });
    await post("/new", { kind: "story", show: "bangla-comedy", brief: "Abbu loses his glasses" });
    const eps = (await engine("/api/episodes")).episodes;
    const of = (b: string) => eps.find((e: any) => e.brief === b);
    expect([of("The new metro fare").research, of("Abbu loses his glasses").research]).toEqual([1, 0]);
    const id = of("The new metro fare").id;
    await engine(`/api/episodes/${id}`, { status: "running", facts: [{ fact: "Fares rise in <January>", source: "https://news.example/a" }, { fact: "No link", source: "javascript:alert(1)" }] });
    const page = await get(`/episodes/${id}`);
    expect(page).toContain("What it looked up");
    expect(page).toContain("Fares rise in &lt;January&gt;");
    expect(page).toContain('href="https://news.example/a"');
    expect(page).not.toContain("javascript:");
    await engine(`/api/episodes/${id}`, { status: "running", facts: [] });
    expect(await get(`/episodes/${id}`)).toContain("found nothing");
  });
});

describe("Create: automatic or custom", () => {
  const idea = (title: string) => env.DB.prepare("INSERT INTO show_ideas (show, title, pitch, status, created_at) VALUES ('s1', ?, 'Pitch.', 'new', 'x')").bind(title).run();
  beforeEach(async () => {
    await env.DB.prepare("DELETE FROM show_ideas").run();
    await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
    await env.DB.prepare("INSERT INTO shows (slug, name, genre, status, created_at, updated_at) VALUES ('s1','Show one','comedy','ready','x','x')").run();
  });
  const episodes = async () => (await engine("/api/episodes")).episodes;

  it("automatic is chosen first and asks for nothing", async () => {
    const page = await get("/new");
    expect(page).toMatch(/<select name="how">\s*<option value="auto" selected>Automatic/);
    expect(page).not.toMatch(/<textarea name="brief"[^>]*required/); // it is out of sight until Custom is picked
  });
  it("automatic starts the show's next idea", async () => {
    await idea("Traffic jam");
    expect(await post("/new", { kind: "story", show: "s1", how: "auto" })).toContain("/episodes/");
    expect((await episodes()).map((e: any) => [e.brief, e.research])).toEqual([["Traffic jam\nPitch.", 0]]);
    expect((await env.DB.prepare("SELECT status FROM show_ideas").first<any>()).status).toBe("used");
  });
  it("without an idea it asks for some, and the first one becomes the episode", async () => {
    expect(await post("/new", { kind: "story", show: "s1", how: "auto" })).toContain("idea");
    expect(await episodes()).toEqual([]);
    expect((await engine("/api/shows")).shows.find((s: any) => s.slug === "s1").ideas_wanted).toBe(1);
    await engine("/api/shows/s1/ideas", { ideas: [{ title: "First", pitch: "P1." }, { title: "Second", pitch: "P2." }] });
    expect((await episodes()).map((e: any) => e.brief)).toEqual(["First\nP1."]);
    await engine("/api/shows/s1/ideas", { ideas: [{ title: "Third", pitch: "P3." }] });
    expect(await episodes()).toHaveLength(1); // only the one that was asked for
  });
  it("custom takes what is written and leaves the rest to the AI", async () => {
    await post("/new", { kind: "story", show: "s1", how: "custom", brief: "Metro fare", research: "1", cast: "Abbu and Rafi", mood: "" });
    const [e] = await episodes();
    expect(e.brief).toBe("Metro fare\n\nWho is in it: Abbu and Rafi");
    await topic("Old map", "history", "proposed");
    await post("/new", { kind: "explainer", how: "custom", brief: "", subject: "history", audience: "Children", style: "" });
    const t = await env.DB.prepare("SELECT * FROM topics").first<any>();
    expect([t.title, t.status, t.make_now_by, t.note]).toEqual(["Old map", "approved", "", "Audience: Children"]);
    await post("/new", { kind: "explainer", how: "custom", brief: "Tides", subject: "", audience: "", style: "Calm" });
    expect((await env.DB.prepare("SELECT profile, note FROM topics WHERE title = 'Tides'").first<any>())).toEqual({ profile: "geography", note: "Style: Calm" });
  });
  it("automatic explainers take the next in line, and say so when there is none", async () => {
    expect(await post("/new", { kind: "explainer", how: "auto" })).toContain("No topic");
    await topic("Suggested", "geography", "proposed");
    await topic("Lined up", "history", "approved");
    await post("/new", { kind: "explainer", how: "auto" });
    expect((await env.DB.prepare("SELECT title FROM topics WHERE make_now_by IS NOT NULL").first<any>()).title).toBe("Lined up");
  });
});

describe("a show's own days", () => {
  beforeEach(async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    await env.DB.prepare("DELETE FROM show_ideas").run();
    await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
    await env.DB.prepare("INSERT INTO shows (slug, name, genre, status, created_at, updated_at) VALUES ('s1','Show one','comedy','ready','x','x')").run();
    for (const n of [1, 2]) await env.DB.prepare("INSERT INTO show_ideas (show, title, pitch, status, created_at) VALUES ('s1', ?, 'P.', 'new', 'x')").bind(`Idea ${n}`).run();
  });
  afterEach(() => { vi.useRealTimers(); });
  const look = async () => { await engine("/api/shows"); return (await engine("/api/episodes")).episodes.length; };
  const save = (x: Record<string, string>) => post("/projects/s1/settings", { name: "Show one", ...x });

  it("are off: nothing is made until someone starts it", async () => {
    on("2027-01-04T06:00:00Z");
    expect(await get("/projects/s1/settings")).toMatch(/<option value="manual" selected>/);
    expect(await look()).toBe(0);
  });
  it("start one episode on each chosen day, and it still waits for approval", async () => {
    on("2027-01-04T06:00:00Z");
    await save({ episodes: "auto", ep1: "1", ep4: "1" });
    expect(await look()).toBe(1);
    expect(await look()).toBe(1); // the same day again
    on("2027-01-05T06:00:00Z");
    expect(await look()).toBe(1);
    on("2027-01-07T06:00:00Z");
    expect(await look()).toBe(1); // Monday's is still being made
    const [e] = (await engine("/api/episodes")).episodes;
    await engine(`/api/episodes/${e.id}`, { stage: "done", status: "awaiting_approval" });
    expect(await look()).toBe(2);
    expect((await env.DB.prepare("SELECT status FROM episodes WHERE id = ?").bind(e.id).first<any>()).status).toBe("awaiting_approval");
    on("2027-01-11T06:00:00Z");
    await save({ episodes: "manual", ep1: "1" });
    await env.DB.prepare("UPDATE episodes SET status = 'approved'").run();
    expect(await look()).toBe(2);
  });
  it("need a day, and run on the keys of whoever turned them on", async () => {
    on("2027-01-04T06:00:00Z");
    expect(await save({ episodes: "auto" })).toContain("day");
    await save({ episodes: "auto", ep1: "1" });
    await env.DB.prepare("UPDATE shows SET auto_by = 'invite:rai' WHERE slug = 's1'").run();
    expect(await look()).toBe(0); // the owner's run leaves it alone
  });
});
