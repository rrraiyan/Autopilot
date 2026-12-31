// The owner reads and changes a script before it is voiced, and picks how long an episode is.
import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { lengthOf } from "../src/length";

const L = "http://localhost", owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = async (p: string, form: Record<string, string> = {}) =>
  decodeURIComponent((await worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(form) }), owner)).headers.get("location") ?? "");
const call = (p: string, body?: unknown) =>
  worker.fetch(new Request(`${L}${p}`, { method: body ? "POST" : "GET", headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), env);
const engine = async (p: string, body?: unknown) => (await call(p, body)).json() as any;
const last = () => env.DB.prepare("SELECT * FROM episodes ORDER BY rowid DESC LIMIT 1").first<any>();
const E = "/episodes/ep1", S = `${E}/script`, API = "/api/episodes/ep1";

const line = (n: number, who: string, text: string, more = {}) => ({ n, who, text, mood: "neutral", outside: false, before: "", after: "", room: ["Tahsin", "Ammu"], ...more });
const script = (more = {}) => ({ v: "v1", title: "পাঁচশো টাকা", flags: [], notes: [] as any[], scenes: [{ place: "living_room", room: ["Tahsin"], lines: [
  line(0, "Tahsin", "আমার পাঁচশো টাকা কই?"), line(1, "Ammu", "কীসের টাকা?", { before: "Ammu comes in", after: "1 s of silence" }),
  line(2, "Tahsin", "এই message টা দেখো।", { phone: { from: "Abbu", text: "টাকা আমি নিসি" } })] }], ...more });
const send = (more = {}, status = "script_ready") => engine(API, { series: "bangla-comedy", title: "পাঁচশো টাকা", stage: "logic", status, detail: "The script is ready for you to read.", script: script(more) });

beforeEach(async () => {
  vi.useRealTimers();
  for (const t of ["episodes", "shows", "show_ideas", "activity", "decisions"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("INSERT INTO shows (slug, name, genre, language, premise, status, created_at, updated_at) VALUES ('ghost', 'Ghost', 'horror', 'bangla', 'p', 'ready', '2026-01-01', '2026-01-01')").run();
});

describe("reading a script", () => {
  it("is asked for on Home and shows every line with what is seen around it", async () => {
    await send();
    const home = await get("/");
    expect(home).toContain("1 script to read");
    expect(home).toContain(`href="${S}"`);
    expect(await get(E)).toContain("Read the script");
    const html = await get(S);
    for (const x of ["কীসের টাকা?", "Ammu comes in", "1 s of silence", "টাকা আমি নিসি", "Living room", "10 words, about 5 seconds", "Approve and voice it"]) expect(html).toContain(x);
  });
  it("saves changes without approving, and the engine gets them only as saved", async () => {
    await send();
    expect(await post(S, { rev: "v1.0", do: "save", title: "নতুন নাম", t0: "টাকা কোথায়?", t1: "", t2: "এই message টা দেখো।", p2: "আমি না", w2: "Ammu", a2: "আচ্ছা <b>" })).toContain("isn't voiced until you approve");
    const x = await engine(API);
    expect(x).toMatchObject({ status: "script_ready", script_ok: 0, resume: 0 });
    expect(x.script).toMatchObject({ v: "v1", title: "নতুন নাম", rev: 1 });
    expect(x.script.scenes[0].lines.map((l: any) => [l.n, l.who, l.text])).toEqual([[0, "Tahsin", "টাকা কোথায়?"], [2, "Tahsin", "এই message টা দেখো।"], [null, "Ammu", "আচ্ছা <b>"]]);
    expect(x.script.scenes[0].lines[1].phone).toEqual({ from: "Abbu", text: "আমি না" });
    const html = await get(S);
    expect(html).toContain("আচ্ছা &lt;b&gt;");
    expect(await post(S, { rev: "v1.0", do: "save", t0: "পুরনো" })).toContain("changed since you opened it");
    expect(await post(S, { rev: "v1.1", do: "save" })).toContain("Nothing was changed");
  });
  it("approving sends it on, and it can still be changed until the cloud takes it", async () => {
    await send();
    expect(await post(S, { rev: "v1.0", do: "approve", t0: "হ্যালো" })).toMatch(/^\/episodes\/ep1\?msg=Script approved\. .*4 to 13 hours/);
    expect(await engine(API)).toMatchObject({ status: "waiting", resume: 1, script_ok: 1 });
    expect(await get("/")).not.toContain("script to read");
    expect(await post(S, { rev: "v1.1", do: "save", t0: "আবার" })).toContain("still approved");
    await engine(API, { resume_taken: true, status: "running" });
    expect(await engine(API)).toMatchObject({ script_ok: 1, resume: 0 });
    expect(await post(S, { rev: "v1.2", do: "save", t0: "দেরি" })).toContain("already taken");
    expect(await get(S)).not.toContain("<textarea");
  });
  it("an approved script can be cancelled and is then not made", async () => {
    await send();
    await post(S, { rev: "v1.0", do: "approve" });
    expect(await get(S)).toContain(`${E}/cancel`);
    expect(await post(`${E}/cancel`)).toContain("Cancelled");
    expect(await engine(API)).toMatchObject({ status: "rejected", resume: 0 });
  });
  it("marks problems at their line with a suggestion, and can go ahead anyway", async () => {
    await send({ notes: [{ lines: [1, 2], problem: "Ammu already knows about the money.", major: true, try: [{ line: 2, text: "ভালো কথা" }] }] });
    const html = await get(S);
    expect(html).toContain("found 1 problem");
    expect(html).toContain("ভালো কথা");
    expect(await post(S, { rev: "v1.0", do: "as_is" })).toContain("Script approved");
    expect((await engine(API)).script_ok).toBe(2);
  });
  it("a stopped episode can be fixed in the script; Continue takes the saved lines along", async () => {
    await send({}, "stopped");
    expect(await get(E)).toContain("Change the script");
    await post(S, { rev: "v1.0", do: "save", t0: "ঠিক আছে" });
    await post(`${E}/continue`);
    expect(await engine(API)).toMatchObject({ resume: 1, script_ok: 1 });
  });
  it("a new version has to be approved again, and a fresh start clears the old one", async () => {
    await send();
    await post(S, { rev: "v1.0", do: "approve" });
    await send({ v: "v2" });
    expect(await engine(API)).toMatchObject({ status: "script_ready", script_ok: 0 });
    await engine(API, { stage: "script", status: "running" });
    expect((await engine(API)).script).toBeNull();
    expect((await call(API, { script: { v: "x", scenes: [], notes: [] } })).status).toBe(400);
  });
  it("can't be left without lines", async () => {
    await send();
    expect(await post(S, { rev: "v1.0", do: "approve", t0: "", t1: "", t2: "" })).toContain("at least one line");
    expect((await engine(API)).status).toBe("script_ready");
  });
  it("can be written again from the same idea with the same choices", async () => {
    await post("/new", { kind: "story", show: "ghost", how: "custom", brief: "A ghost pays rent", length: "30-45", review: "1", research: "1" });
    const first = await last();
    await engine(`/api/episodes/${first.id}`, { stage: "logic", status: "script_ready", script: script() });
    await env.DB.prepare("UPDATE episodes SET id = 'old' WHERE id = ?").bind(first.id).run();
    expect(await post("/episodes/old/script/again", { note: "আরও মজার" })).toContain("A new script is asked for");
    const next = await last();
    expect(next).toMatchObject({ status: "queued", length: "30-45", review: 1, research: 1, script: "" });
    expect(next.brief).toMatch(/^A ghost pays rent[^]*আরও মজার/);
    expect((await engine("/api/episodes/old")).status).toBe("rejected");
  });
  it("a script that wasn't held is there to read only", async () => {
    await send({}, "running");
    expect(await get(E)).toContain(S);
    expect(await get(S)).not.toContain("<textarea");
  });
});

describe("length and reading first", () => {
  const make = (more: Record<string, string>) => post("/new", { kind: "story", show: "ghost", how: "custom", brief: "Idea", ...more });
  it("nothing chosen leaves everything as it was", async () => {
    await post("/new", { kind: "story", show: "bangla-comedy", brief: "Idea" });
    expect(await last()).toMatchObject({ length: "", review: 0 });
  });
  it("takes a listed length or a typed one, and refuses nonsense", async () => {
    await make({ length: "240-300" });
    expect((await last()).length).toBe("240-300");
    await make({ length: "own", seconds: "100" });
    const e = await last();
    expect(e.length).toBe("85-115");
    expect(await get(`/episodes/${e.id}`)).toContain("about 100 seconds");
    for (const seconds of ["", "5", "9000", "abc"]) expect(await make({ length: "own", seconds })).toContain("Type a length");
    const f = new FormData(); f.set("length", "1-2; rm");
    expect(lengthOf(f)).toBe("");
  });
  it("a show's own settings are used unless one episode says otherwise", async () => {
    const settings = { name: "Ghost", episodes: "manual", length: "own", seconds: "200", review: "1" };
    expect(await post("/projects/ghost/settings", settings)).toContain("Saved");
    expect(await get("/projects/ghost")).toContain("As usual: about 200 seconds");
    await make({ length: "", review: "" });
    expect(await last()).toMatchObject({ length: "170-230", review: 1 });
    await make({ length: "60-90", review: "0" });
    expect(await last()).toMatchObject({ length: "60-90", review: 0 });
    expect(await post("/projects/ghost/settings", { ...settings, seconds: "7" })).toContain("Not saved");
  });
  it("the choices stay with an episode that waits for its idea", async () => {
    await post("/new", { kind: "story", show: "ghost", how: "custom", length: "30-45", review: "1" });
    await engine("/api/shows/ghost/ideas", { ideas: [{ title: "T", pitch: "P" }] });
    expect(await last()).toMatchObject({ title: "T", length: "30-45", review: 1 });
  });
  it("an unread script holds up the automatic days", async () => {
    await env.DB.prepare("UPDATE shows SET auto_days = '1,2,3,4,5,6,7'").run();
    await env.DB.prepare("INSERT INTO show_ideas (show, title, pitch, why, created_at) VALUES ('ghost','T','P','','x')").run();
    await engine(API, { series: "ghost", stage: "logic", status: "script_ready", script: script() });
    const n = async () => (await env.DB.prepare("SELECT COUNT(*) AS n FROM episodes").first<any>()).n;
    await engine("/api/shows");
    expect(await n()).toBe(1);
    await env.DB.prepare("UPDATE episodes SET status = 'approved'").run();
    await engine("/api/shows");
    expect(await n()).toBe(2);
  });

  it("a script nobody approved still has to be read when it is started over; an approved one does not", async () => {
    await env.DB.prepare("DELETE FROM episodes").run();
    const add = (id: string, review: number, ok: number) => env.DB.prepare("INSERT INTO episodes (id, series, title, review, script_ok, created_at, updated_at) VALUES (?, 'ghost', 'T', ?, ?, 'x', 'x')").bind(id, review, ok).run();
    await add("a", 1, 0); await add("b", 1, 1); await add("c", 0, 0);
    for (const id of ["a", "b", "c"]) await engine(`/api/episodes/${id}-r2`, { status: "running", stage: "logic" });
    const rows = (await env.DB.prepare("SELECT id, review FROM episodes WHERE id LIKE '%-r2' ORDER BY id").all<any>()).results;
    expect(rows.map((r) => r.review)).toEqual([1, 0, 0]);
  });
});
