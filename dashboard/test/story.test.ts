import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import { catchesOf, Level, readyLevels } from "../src/catches";
import worker from "../src/index";
import { nextStep, seasonFromEngine } from "../src/story";
import LANGUAGES from "../../src/autopilot/languages.json";

const L = "http://localhost", owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string, data: Record<string, string> = {}) => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);
const engine = (p: string, body?: unknown, person = "") => worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST",
  headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json", ...(person ? { "X-Person": person } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) }), env);
const at = (r: Response) => new URL(r.headers.get("location")!, L);
const show = (slug: string) => env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<any>();
const episodes = async () => (await env.DB.prepare("SELECT * FROM episodes ORDER BY created_at, id").all<any>()).results;

const season = (first = 1, n = 4) => ({
  title: "The Empty Plate", heart: "People hide what hurts to spare the ones it will hurt most.", question: "Who finds out first?", ending: "Everyone knew.", number: 1,
  lead: { name: "Rafi", wants: "to look successful", needs: "to be known", believes: "love is a prize" },
  people: [{ name: "Mina", wants: "the truth", hides: "her own job", changes: "from judge to ally" }],
  threads: [{ id: "t1", what: "the blue envelope", opens: first, grows: [first + 1], pays: first + n - 1, how: "it was empty all along" }],
  episodes: Array.from({ length: n }, (_, i) => ({ n: first + i, title: `Step ${first + i}`, pitch: `Pitch ${first + i}.`, because: `Cause ${first + i}.`, changes: `Change ${first + i}.`, feels: "uneasy", cast: ["Rafi"], places: ["room"] })),
  asks: [{ question: "Is the job really gone?", assumed: "Yes" }], bolder: [{ idea: "Tell one episode backwards", why: "The lie looks different from its end." }], editor: { score: 8, passed: true, notes: [] },
});
const memory = { happened: "Rafi hid the envelope.", changed: ["Mina suspects"], knows: [{ who: "Mina", what: "there is an envelope" }], secrets: [], open: [], details: [], callbacks: [], missed: [] };
async function ready(slug = "rafi", o: Record<string, string> = {}) {
  await engine(`/api/shows/${slug}`, { name: "Rafi", genre: "comedy", status: "ready" });
  await env.DB.prepare("UPDATE shows SET season = ?, season_status = 'approved', auto_days = ?, ideas_wanted = 0 WHERE slug = ?").bind(JSON.stringify(season()), o.days ?? "", slug).run();
}
const finished = (id: string) => engine(`/api/episodes/${id}`, { stage: "done", status: "awaiting_approval", memory });

beforeEach(async () => {
  for (const t of ["shows", "episodes", "show_ideas", "story_chats", "activity", "invites"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
});

/** Answers the whole chat; '' skips. Returns where the chat is. */
async function chat(answers: Record<string, string>, language = "tamil"): Promise<string> {
  let path = at(await post("/projects/new/chat", { q: "genre", answer: "comedy", language })).pathname;
  for (const [q, answer] of Object.entries(answers)) path = at(await post(path, { q, answer })).pathname;
  return path;
}
const ALL = { lead: "Rafi, a night guard", want: "his sister's pride", against: "", hides: "he lost the job", people: "", feel: "Hope", rules: "", level: "painted", size: "6 episodes", days: "One a week", name: "" };

describe("the chat before a show", () => {
  it("asks one question at a time, tells the catches, and makes a show whose season gets planned", async () => {
    expect(await get("/projects/new")).toContain("What kind of story is it");
    const path = await chat(ALL), page = await get(path);
    for (const words of ["How long it takes", "Is it worth it?", "The catches", "What would make it quicker", "No episode in Tamil has been approved here yet", "Nobody has timed a whole episode in this look"]) expect(page).toContain(words);
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM shows").first<any>()).n).toBe(0);
    const to = at(await post(`${path}/done`, { length: "60-90" }));
    const s = await env.DB.prepare("SELECT * FROM shows").first<any>();
    expect(to.pathname).toBe(`/projects/${s.slug}/story`);
    expect([s.name, s.language, s.status, s.season_status, s.season_length, s.auto_days, s.length, s.level]).toEqual(["New comedy show", "tamil", "queued", "wanted", 6, "5", "60-90", "painted"]);
    expect(s.talk).toContain("Answer: Comedy, in Tamil");
    expect(s.talk).toContain("Answer: he lost the job");
    expect(s.talk).toContain("Answer: (you decide)");
    expect(s.premise).toContain("Hides: he lost the job");
    expect(await get(to.pathname)).toContain("The writers are planning your season.");
    expect(at(await post(`${path}/done`)).searchParams.get("msg")).toContain("That chat is over"); // a second tap makes no second show
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM shows").first<any>()).n).toBe(1);
  });

  it("goes back one answer, needs the ones it needs, and can't be finished early", async () => {
    const path = await chat({ lead: "Rafi" });
    expect(at(await post(path, { q: "size", answer: "400 episodes" })).searchParams.get("msg")).toContain("Pick how many");
    expect(at(await post(path, { q: "lead", answer: "" })).searchParams.get("msg")).toContain("I need this one");
    expect(at(await post(`${path}/done`)).searchParams.get("msg")).toContain("One more question");
    await post(`${path}/back`);
    const page = await get(path);
    expect(page).toContain("Who is it about?");
    expect(page).not.toContain("more than anything");
  });

  it("lets the writers decide the rest, but still asks what only a person can say", async () => {
    const path = await chat({ lead: "Rafi" });
    await post(`${path}/rest`);
    expect(await get(path)).toContain("How good should it look");
    await post(path, { q: "level", answer: "toon" });
    expect(await get(path)).toContain("How often should an episode be made");
    await post(path, { q: "days", answer: "Every day" });
    await post(`${path}/done`);
    const s = await env.DB.prepare("SELECT * FROM shows").first<any>();
    expect([s.season_length, s.auto_days, s.level]).toEqual([8, "1,2,3,4,5,6,7", "toon"]);
  });

  it("shows what people write as text, never as part of the page", async () => {
    expect(await get(await chat({ lead: "<script>alert(1)</script>" }))).not.toContain("<script>alert");
  });

  it("gives a show that exists its storyline, without asking what is known, and leaves its name and language", async () => {
    await engine("/api/shows/old-one", { name: "Old one", genre: "drama", language: "hindi", status: "ready" });
    expect(await get("/projects/old-one")).toContain("This show has no storyline yet");
    const path = at(await post("/projects/old-one/story/chat")).pathname, page = await get(path);
    expect(page).toContain("What should the main character of Old one want");
    expect(page).not.toContain("which language");
    for (const [q, answer] of Object.entries({ want: "x", against: "", hides: "", people: "", feel: "", rules: "", size: "8 episodes", days: "Only when I say" })) await post(path, { q, answer });
    await post(`${path}/done`);
    const s = await show("old-one");
    expect([s.name, s.language, s.status, s.season_status, s.level]).toEqual(["Old one", "hindi", "ready", "wanted", ""]);
  });
});

describe("the catches", () => {
  const level: Level = { ...readyLevels()[0], catches: [], faster: [] }, plan = { language: "bangla", level, length: "240-300", days: "1,2,3,4,5,6,7", size: 8, isNew: true };
  it("says when a pace can't be kept on the free allowance, and counts the other shows", () => {
    expect(catchesOf(plan, { spoken: true, took: [], busy: [] }).good).toBe(true);
    const c = catchesOf(plan, { spoken: true, took: [], busy: [{ name: "Rafi", days: "5", length: "60-90" }] });
    expect([c.good, c.worth.includes("up to 13"), c.catches[0].includes("Rafi is made on some of the same days")]).toEqual([false, true, true]);
  });
  it("gives a time only when there is one, and warns of a look that outlasts a run of the cloud", () => {
    expect(catchesOf(plan, { spoken: true, took: [], busy: [] }).time).toContain("can't promise");
    expect(catchesOf(plan, { spoken: true, took: [80, 95], busy: [] }).time).toContain("took 1 hour 20 min to 1 hour 35 min");
    const c = catchesOf({ ...plan, level: { ...level, episode_minutes: 600, measured: "a test run" } }, { spoken: true, took: [], busy: [] });
    expect([c.good, c.worth.startsWith("I wouldn't yet")]).toEqual([false, true]);
  });
  it("does not tell a show that exists about a look it was never given", () => {
    const c = catchesOf({ ...plan, level: null, isNew: false }, { spoken: true, took: [80], busy: [] });
    expect([c.time.startsWith("The last 1 episode"), c.catches.length]).toEqual([true, 1]);
  });
  it("uses only finished episodes that never waited for a person as its measure", async () => {
    for (const [id, waited] of [["a", false], ["b", true]] as const) {
      await env.DB.prepare("INSERT INTO episodes (id, series, stage, status, created_at, updated_at) VALUES (?, 'x', 'done', 'approved', 'x', 'x')").bind(id).run();
      for (const [status, time] of [["running", "10:00"], ...(waited ? [["script_ready", "11:00"]] : []), ["awaiting_approval", waited ? "19:00" : "11:20"]])
        await env.DB.prepare("INSERT INTO activity (ref, kind, status, text, created_at) VALUES (?, 'step', ?, '', ?)").bind(`e:${id}`, status, `2026-12-26T${time}:00.000Z`).run();
    }
    expect(await get(await chat(ALL))).toContain("The last 1 episode finished here took 1 hour 20 min");
  });
});

describe("the season", () => {
  it("arrives as a draft, names a nameless show, and nothing is made before the yes", async () => {
    await post(`${await chat(ALL)}/done`);
    const slug = (await env.DB.prepare("SELECT slug FROM shows").first<any>()).slug;
    expect(((await (await engine("/api/shows")).json()) as any).shows[0].season_wanted).toBe(1);
    const told: any = await (await engine(`/api/shows/${slug}/context`)).json();
    expect([told.season, told.season_length, told.talk.includes("night guard")]).toEqual([null, 6, true]);
    expect((await engine(`/api/shows/${slug}/season`, { season: season(), asked: told.season_asked })).status).toBe(200);
    await engine(`/api/shows/${slug}`, { status: "ready" });
    expect((await show(slug)).ideas_wanted).toBe(0);
    expect((await show(slug)).name).toBe("The Empty Plate");
    const page = await get(`/projects/${slug}/story`);
    for (const words of ["Waiting", "Yes, this is our story", "Is the job really gone?", "Tell one episode backwards", "Why it happens: Cause 2.", "Plants: the blue envelope"].slice(1)) expect(page).toContain(words);
    expect(await get("/")).toContain("Storylines waiting for your yes");
    expect(at(await post(`/projects/${slug}/story/next`)).searchParams.get("msg")).toContain("waiting for your yes");
    expect((await episodes()).length).toBe(0);
    const go = at(await post(`/projects/${slug}/story/yes`)); // it has a day to be made on, so the first one starts at once
    expect((await episodes()).map((e) => [e.step, e.title, `/episodes/${e.id}`])).toEqual([[1, "Step 1", go.pathname]]);
  });

  it("refuses a plan that is not one, and keeps waiting when a newer wish came in meanwhile", async () => {
    await ready();
    expect(seasonFromEngine({ ...season(), episodes: [] })).toBeNull();
    expect(seasonFromEngine({ ...season(), ending: "" })).toBeNull();
    expect((await engine("/api/shows/rafi/season", { season: { title: "x" } })).status).toBe(400);
    await post("/projects/rafi/story/change", { note: "Mina finds out later" });
    const first = (await show("rafi")).season_asked;
    await new Promise((r) => setTimeout(r, 5));
    await post("/projects/rafi/story/change", { bold: "0" });
    await engine("/api/shows/rafi/season", { season: season(), asked: first });
    const s = await show("rafi");
    expect([s.season_status, s.season_note]).toEqual(["wanted", "Mina finds out later\nTell one episode backwards"]);
    await engine("/api/shows/rafi/season", { failed: "the AI is out", asked: s.season_asked });
    expect(await get("/projects/rafi/story")).toContain("the AI is out");
    await post("/projects/rafi/story/again");
    expect((await show("rafi")).season_note).toContain("Mina finds out later");
  });

  it("shows who and where is new before the yes, and refuses half a person", async () => {
    await ready();
    const fresh = { characters: [{ name: "Shirin <Khala>", who: "his aunt", look: "maroon sari" }], places: [{ key: "roof_top", look: "washing lines" }] };
    expect(seasonFromEngine({ ...season(), new: { characters: [{ name: "Shirin" }] } })).toBeNull();
    await env.DB.prepare("UPDATE shows SET season = ?, season_status = 'draft' WHERE slug = 'rafi'").bind(seasonFromEngine({ ...season(), new: fresh })).run();
    const page = await get("/projects/rafi/story");
    for (const words of ["New in this season", "Shirin &lt;Khala&gt;", "his aunt", "roof top"]) expect(page).toContain(words);
    await env.DB.prepare("UPDATE shows SET season = ? WHERE slug = 'rafi'").bind(JSON.stringify(season())).run();
    expect(await get("/projects/rafi/story")).not.toContain("New in this season");
  });

  it("is planned on the keys of whoever asked", async () => {
    await ready();
    await env.DB.prepare("INSERT INTO invites (name, key_hash, created_at) VALUES ('Mitu', 'h', 'x')").run();
    await env.DB.prepare("UPDATE shows SET season_status = 'wanted', season_by = 'invite:Mitu'").run();
    const wanted = async (who: string) => ((await (await engine("/api/shows", undefined, who)).json()) as any).shows[0].season_wanted;
    expect([await wanted(""), await wanted("Mitu")]).toEqual([0, 1]);
    expect((await engine("/api/shows/rafi/season", { season: season(), asked: "" }, "Mitu")).status).toBe(200);
    await env.DB.prepare("UPDATE shows SET season_by = ''").run();
    expect((await engine("/api/shows/rafi/season", { season: season(), asked: "" }, "Mitu")).status).toBe(403);
  });
});

describe("the episodes of a season", () => {
  it("are made in order, each one only after the one before is known", async () => {
    await ready();
    await post("/projects/rafi/story/next");
    const [one] = await episodes();
    expect(((await (await engine(`/api/episodes/${one.id}`)).json()) as any).step).toBe(1);
    expect(at(await post("/projects/rafi/story/next")).searchParams.get("msg")).toContain("Episode 1 is still being made");
    expect(at(await post("/new", { kind: "story", show: "rafi", how: "auto" })).pathname).toBe(`/episodes/${one.id}`);
    await engine(`/api/episodes/${one.id}`, { status: "script_ready", stage: "logic" });
    expect(await nextStep(env, "rafi")).toMatchObject({ href: `/episodes/${one.id}/script` });
    await finished(one.id);
    await new Promise((r) => setTimeout(r, 5));
    await post("/new", { kind: "story", show: "rafi", how: "auto" });
    expect((await episodes()).map((e) => e.step)).toEqual([1, 2]);
    expect(await get("/projects/rafi/story")).toContain("Rafi hid the envelope.");
    const told: any = await (await engine("/api/shows/rafi/context")).json();
    expect(told.episodes.map((e: any) => [e.step, e.memory?.knows[0].who])).toEqual([[1, "Mina"], [2, undefined]]);
  });

  it("forget an episode that starts from nothing or is rejected, and make that step again", async () => {
    await ready();
    await post("/projects/rafi/story/next");
    const [one] = await episodes();
    expect((await engine(`/api/episodes/${one.id}`, { memory: { happened: 3 } })).status).toBe(400);
    await finished(one.id);
    await engine(`/api/episodes/${one.id}-r2`, { series: "rafi", stage: "script", status: "running" });
    expect((await episodes()).map((e) => e.step)).toEqual([1, 1]);
    await engine(`/api/episodes/${one.id}`, { stage: "script", status: "running" });
    expect((await episodes()).find((e) => e.id === one.id).memory).toBe("");
    await env.DB.prepare("DELETE FROM episodes WHERE id = ?").bind(`${one.id}-r2`).run();
    await finished(one.id);
    await post(`/episodes/${one.id}/reject`);
    expect((await show("rafi")).ideas_wanted).toBe(0);
    expect(await nextStep(env, "rafi")).toMatchObject({ step: { n: 1 } });
  });

  it("start by themselves on the show's days, wait for a person without losing the day, and ask for the next season at the end", async () => {
    await ready("rafi", { days: "1,2,3,4,5,6,7" });
    await env.DB.prepare("UPDATE shows SET season_status = 'draft'").run();
    await engine("/api/shows");
    expect([(await episodes()).length, (await show("rafi")).auto_last]).toEqual([0, ""]);
    await env.DB.prepare("UPDATE shows SET season_status = 'approved'").run();
    await engine("/api/shows");
    await engine("/api/shows");
    expect((await episodes()).map((e) => e.step)).toEqual([1]);
    for (let n = 2; n <= 4; n++) await env.DB.prepare("INSERT INTO episodes (id, series, step, stage, status, created_at, updated_at) VALUES (?, 'rafi', ?, 'done', 'approved', 'x', 'x')").bind(`e${n}`, n).run();
    await env.DB.prepare("UPDATE episodes SET status = 'approved'").run();
    await env.DB.prepare("UPDATE shows SET auto_last = ''").run();
    await engine("/api/shows");
    expect((await show("rafi")).season_status).toBe("wanted");
  });

  it("leave a one-off beside the story", async () => {
    await ready();
    await post("/new", { kind: "story", show: "rafi", how: "custom", brief: "Eid morning" });
    expect((await episodes()).map((e) => [e.step, e.title])).toEqual([[0, "Eid morning"]]);
    expect(await nextStep(env, "rafi")).toMatchObject({ step: { n: 1 } });
  });
});

it("every language has all it needs, once", () => {
  const all = LANGUAGES.languages;
  expect(new Set(all.map((l) => l.key)).size).toBe(all.length);
  expect(all.every((l) => l.key && l.name && l.native && l.code && l.script)).toBe(true);
});
