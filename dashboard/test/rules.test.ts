import { env } from "cloudflare:test";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { difference } from "../src/script";

const site = { ...env, DEV_NO_AUTH: "1" } as any;
const call = (path: string, init: RequestInit = {}) => worker.fetch(new Request(`http://localhost${path}`, { redirect: "manual", ...init }), site);
const text = async (path: string) => (await call(path)).text();
const post = (path: string, f: Record<string, string>) => call(path, { method: "POST", headers: { Origin: "http://localhost" }, body: new URLSearchParams(f) });
const said = async (r: Response) => decodeURIComponent((r.headers.get("location") ?? "").replace(/\+/g, " "));
const engine = (path: string, body?: unknown) => call(path, { method: body ? "POST" : "GET", headers: { Authorization: "Bearer engine-secret-token" }, ...(body ? { body: JSON.stringify(body) } : {}) });
const books = async (only = "") => (await (await engine(`/api/rules${only ? `?book=${only}` : ""}`)).json<any>()).books;
const rules = async (where = "1=1") => (await env.DB.prepare(`SELECT * FROM rules WHERE ${where} ORDER BY id`).all<any>()).results;
const write = (t: string, book = "s1") => post(`/rules/${book}/add`, { text: t });
const feed = async (t: string, ref = "e:e1", book = "s1") =>
  Number((await env.DB.prepare("INSERT INTO heard (book, ref, author, kind, text, created_at) VALUES (?, ?, 'Rai', 'comment', ?, '2027-01-01')").bind(book, ref, t).run()).meta.last_row_id);

beforeEach(async () => {
  await env.DB.batch(["heard", "rules", "rules_used", "episodes", "shows", "activity"].map((t) => env.DB.prepare(`DELETE FROM ${t}`)));
  await env.DB.prepare("INSERT INTO shows (slug, name, genre, status, created_at, updated_at) VALUES ('s1', 'Tea House', 'comedy', 'ready', '', '')").run();
  await env.DB.prepare("INSERT INTO episodes (id, title, series, stage, status, created_at, updated_at) VALUES ('e1', 'The cake', 's1', 'done', 'awaiting_approval', '2026-12-30', '')").run();
});

describe("what people say", () => {
  it("waits for the learning step, and a question or an approval teaches nothing by itself", async () => {
    await post("/episodes/e1/comment", { text: "Abbu talks too much" });
    await post("/projects/s1/comment", { text: "Shorter titles please" });
    const [b] = await books();
    expect(b).toMatchObject({ book: "s1", name: "Tea House", most: 12 });
    expect(b.heard.map((h: any) => [h.kind, h.text, h.about])).toEqual([["comment", "Abbu talks too much", "The cake"], ["comment", "Shorter titles please", ""]]);
    await post("/episodes/e1/approve", {});
    expect((await books())[0].heard).toHaveLength(2);
  });

  it("how it came out is kept apart from approving, and a bad one needs its reason", async () => {
    expect(await text("/episodes/e1")).toContain("How did it come out?");
    expect(await said(await post("/rules/verdict", { ref: "e:e1", verdict: "bad", text: " " }))).toContain("Say what should be different");
    expect(await books()).toEqual([]);
    await post("/rules/verdict", { ref: "e:e1", verdict: "bad", text: "The ending is a moral" });
    await post("/rules/verdict", { ref: "e:e1", verdict: "good", text: "" }); // nothing to learn from without a reason
    expect((await books())[0].heard.map((h: any) => h.kind)).toEqual(["bad"]);
    expect(await text("/episodes/e1")).toContain("It came out well");
    expect(await env.DB.prepare("SELECT status FROM episodes").first()).toEqual({ status: "awaiting_approval" });
    expect((await post("/rules/verdict", { ref: "e:nope", verdict: "good" })).headers.get("location")).toContain("/rules");
  });

  it("a script change is told line by line", () => {
    const line = (n: number | null, t: string) => ({ n, who: "Abbu", text: t });
    const s = (title: string, ...l: any[]) => ({ v: "1", title, notes: [], scenes: [{ place: "x", room: [], lines: l }] });
    expect(difference(s("A", line(0, "Hi"), line(1, "Go")), s("B", line(0, "Hello"), line(null, "New")))).toBe(
      'Title: "A" became "B"\nAbbu: "Hi" became "Hello"\nAbbu, removed: "Go"\nAbbu, added: "New"');
    expect(difference(s("A", line(0, "Hi")), s("A", line(0, "Hi")))).toBe("");
  });
});

describe("the engine", () => {
  it("needs its token", async () => {
    expect((await call("/api/rules")).status).toBe(401);
  });

  it("makes rules of what was said, once", async () => {
    const id = await feed("Abbu talks too much");
    const body = { heard: [id], add: [{ step: "script", text: "Give Abbu at most two lines before the first joke.", because: id }, { step: "script", text: "An idea of its own, from nobody.", because: 999 }, { step: "acting", text: "People look at whoever speaks.", because: id }] };
    expect(await (await engine("/api/rules/s1", body)).json()).toEqual({ added: 2 });
    expect((await engine("/api/rules/s1", body)).status).toBe(409);
    expect(await books()).toEqual([]);
    const page = await text("/rules/s1");
    expect(page).toContain("Give Abbu at most two lines before the first joke.");
    expect(page).toContain("Rai said: \u201cAbbu talks too much\u201d");
    expect(page).toContain('href="/episodes/e1"');
    expect(page).toContain("1 of at most 12 rules in use");
    expect(page).toContain("Kept for later");
    expect(await text("/projects/s1")).toContain('href="/rules/s1"');
  });

  it("never brings a switched-off rule back, and undoing a rule restores the one it replaced", async () => {
    const a = await feed("one"), old = "End every scene on a laugh.", better = "End every episode on its biggest laugh.";
    await engine("/api/rules/s1", { heard: [a], add: [{ step: "script", text: old, because: a }] });
    const [{ id }] = await rules(), b = await feed("two");
    await engine("/api/rules/s1", { heard: [b], add: [{ step: "script", text: better, because: b, replaces: [id] }] });
    expect((await rules("status = 'on'")).map((r) => r.text)).toEqual([better]);
    const [newer] = await rules("status = 'on'");
    await post(`/rules/s1/${newer.id}`, { do: "off" });
    expect((await rules("status = 'on'")).map((r) => r.text)).toEqual([old]);
    const c = await feed("three");
    await engine("/api/rules/s1", { heard: [c], add: [{ step: "script", text: better.toUpperCase(), because: c }] });
    expect(await rules()).toHaveLength(2);
  });

  it("asks before it goes against a rule a person wrote, or past twelve", async () => {
    await write("Titles are four words at most");
    const [{ id }] = await rules(), a = await feed("longer titles");
    await engine("/api/rules/s1", { heard: [a], add: [{ step: "script", text: "Titles may be six words long.", because: a, replaces: [id] }] });
    expect((await rules("status = 'waiting'")).map((r) => r.text)).toEqual(["Titles may be six words long."]);
    for (let i = 0; i < 11; i++) await write(`Rule number ${i} of many`);
    expect(await said(await write("One more than fits"))).toContain("12 rules are the most");
    const b = await feed("more");
    await engine("/api/rules/s1", { heard: [b], add: [{ step: "script", text: "A thirteenth rule for the book.", because: b }] });
    expect(await rules("status = 'on'")).toHaveLength(12);
    expect(await rules("status = 'waiting'")).toHaveLength(2);
    expect(await text("/rules")).toContain("2 to decide");
  });

  it("writes an episode with the rules in use, and the explainers with theirs", async () => {
    await write("Start in the middle of a quarrel");
    expect(await (await engine("/api/rules/s1/take", { ref: "e:e1" })).json()).toEqual({ rules: ["Start in the middle of a quarrel"] });
    expect(await text("/episodes/e1")).toMatch(/Written with 1 rule<.*Start in the middle of a quarrel/s);
    await write("Say the number first", "explainers");
    expect((await (await engine("/api/state")).json<any>()).settings.learned_notes).toBe("Say the number first");
    expect((await engine("/api/rules/s1/take", { ref: "x" })).status).toBe(400);
  });

  it("questions a rule when three scripts in a row score lower with it", async () => {
    for (let i = 0; i < 3; i++) await env.DB.prepare("INSERT INTO episodes (id, title, series, stage, status, score, created_at, updated_at) VALUES (?, '', 's1', 'done', 'posted', 8.5, ?, '')").bind(`b${i}`, `2026-12-0${i + 1}`).run();
    await write("Nobody says a funny thing");
    for (let i = 0; i < 3; i++) {
      await env.DB.prepare("INSERT INTO episodes (id, title, series, stage, status, created_at, updated_at) VALUES (?, '', 's1', 'script', 'running', '2099-01-01', '')").bind(`n${i}`).run();
      await engine("/api/rules/s1/take", { ref: `e:n${i}` });
      expect((await rules())[0].doubt).toBe("");
      await engine(`/api/episodes/n${i}`, { score: 6.5 });
    }
    expect((await rules())[0].doubt).toContain("6.5 on average, and 8.5 before");
    expect(await text("/rules/s1")).toContain("Still right?");
    await post(`/rules/s1/${(await rules())[0].id}`, { do: "keep" });
    expect((await rules())[0].doubt).toBe("");
  });
});

describe("the page", () => {
  it("lets a person reword a rule, which makes it theirs", async () => {
    const a = await feed("x");
    await engine("/api/rules/s1", { heard: [a], add: [{ step: "script", text: "Be funnier than before.", because: a }] });
    const [{ id }] = await rules();
    await post(`/rules/s1/${id}`, { do: "edit", text: "A joke <b>every</b> third line" });
    expect((await rules())[0]).toMatchObject({ source: "typed", status: "on" });
    expect(await text("/rules/s1")).toContain("A joke &lt;b&gt;every&lt;/b&gt; third line");
    await post(`/rules/other/${id}`, { do: "off" });
    await post(`/rules/explainers/${id}`, { do: "off" }); // not in that book
    expect((await rules())[0].status).toBe("on");
  });

  it("lists every show and the explainers", async () => {
    const h = await text("/rules");
    expect(h).toContain("Tea House");
    expect(h).toContain('href="/rules/explainers"');
    expect((await call("/rules/nope")).status).toBe(404);
  });
});
