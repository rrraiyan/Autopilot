// Fixing scenes of a finished explainer: free swaps, uploads, marks, credits that follow, and requests kept when GitHub is not connected.
import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { creditsRoom, recredit } from "../src/credits";

const L = "http://localhost";
const S3 = { S3_ENDPOINT: "https://s3.example", S3_BUCKET: "b", S3_REGION: "auto", S3_ACCESS_KEY_ID: "k", S3_SECRET_ACCESS_KEY: "s" };
const owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "t", GITHUB_REPO: "o/r", ...S3 };
const alone: any = { ...owner, GITHUB_TOKEN: undefined, GITHUB_REPO: undefined };
const text = async (p: string, e = owner) => (await worker.fetch(new Request(`${L}${p}`), e)).text();
const post = async (p: string, form: Record<string, string> = {}, e = owner) =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(form) }), e);
const send = (id: number, i: number | string, body: string, type = "image/jpeg", extra: Record<string, string> = {}) =>
  worker.fetch(new Request(`${L}/videos/${id}/improve/file?i=${i}`, { method: "POST", headers: { Origin: L, "content-type": type, "content-length": String(body.length), ...extra }, body }), owner);
const to = (r: Response) => decodeURIComponent(r.headers.get("location") ?? "");
const engine = async (p: string, body?: unknown): Promise<any> =>
  (await worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token" }, body: body === undefined ? undefined : JSON.stringify(body) }), owner)).json();

const R = (i: number, start: number, more: object = {}) => ({ i, start, end: start + 5, said: `Line ${i}.`, shows: "a lighthouse", still: true, can_move: false, key: false, why: "", weak: false, thumb: `thumbs/${i}.jpg`, ...more });
const OFFER = { video_ai: "", edit_ai: "", needs: ["video", "edit"], rows: [R(0, 0), R(1, 5), R(3, 14, { card: true, thumb: "", weak: true })] };
const BEFORE = "Footage:\nAnn (CC BY 4.0) - https://x/a\nBo (CC BY 4.0) - https://x/b", AFTER = "Footage:\nBo (CC BY 4.0) - https://x/b\nCy (CC BY 4.0) - https://x/c";
const DESCRIPTION = `About lighthouses.\n\nSources:\nhttps://s/1\n\n${BEFORE}\n\nMusic: Calm`;

async function video(more: Record<string, unknown> = {}): Promise<number> {
  await env.DB.prepare("INSERT INTO topics (id, profile, title, source, status, created_at) VALUES (7, 'history', 'Lighthouses', 'manual', 'made', '2026-12-27')").run();
  const r = await env.DB.prepare("INSERT INTO videos (topic_id, profile, status, metadata, files, created_at, updated_at) VALUES (7, 'history', 'awaiting_approval', ?, '[]', '2026-12-27', '2026-12-27')")
    .bind(JSON.stringify({ title: "Lighthouses", description: DESCRIPTION, improve: OFFER, ...more })).run();
  const id = Number(r.meta.last_row_id);
  await env.DB.prepare("UPDATE videos SET files = ? WHERE id = ?").bind(JSON.stringify([{ file: "video.mp4", role: "long", key: `videos/${id}/video.mp4` }, { file: "reel_1.mp4", role: "reel", key: `videos/${id}/reel_1.mp4` }, { file: "improve.tar", role: "kit", key: `videos/${id}/improve.tar` }, { file: "improve/thumbs", role: "thumbs", key: `videos/${id}/improve/thumbs`, folder: true }]), id).run();
  return id;
}
const row = async (id: number): Promise<any> => {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();
  return { ...v, job: v.improve ? JSON.parse(v.improve) : null, files: JSON.parse(v.files), meta: JSON.parse(v.metadata), ok: JSON.parse(v.shots_ok) };
};
const done = (id: number, round: number, swaps: number[], extra: object = {}) => engine(`/api/improve/${id}`, { status: "done", round, result: {
  changed: swaps, shots: swaps.map((i) => ({ i, swap: { status: "made", note: "" } })), key: `videos/${id}/improved-${round}.mp4`, cache_saved: true, cache_key: `videos/${id}/improve-cache.tar`,
  thumbs: Object.fromEntries(swaps.map((i) => [i, `videos/${id}/improve/new/${round}-${i}.jpg`])), credits: { before: BEFORE, after: AFTER, add: ["Cy (CC BY 4.0) - https://x/c"] }, ...extra } });

let calls: { url: string; method: string; body?: any }[] = [];
let store = 200;
beforeEach(async () => {
  for (const t of ["topics", "videos", "activity", "invites"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  calls = [];
  store = 200;
  vi.stubGlobal("fetch", async (input: any, init: any = {}) => {
    const req = input instanceof Request ? input : null, url = req?.url ?? String(input), method = init.method ?? req?.method ?? "GET";
    const body = url.includes("s3.example") ? method === "PUT" ? await new Response(init.body).text() : undefined : JSON.parse(init.body);
    calls.push({ url, method, body });
    return new Response(null, { status: url.includes("s3.example") ? (method === "DELETE" ? 204 : store) : 204 });
  });
});
afterEach(() => vi.unstubAllGlobals());
const github = () => calls.filter((c) => c.url.includes("api.github.com"));

describe("Fix scenes", () => {
  it("needs no paid AI: every scene can be swapped, a plain one too, and what can't be changed is said", async () => {
    const id = await video(), html = await text(`/videos/${id}/improve`);
    expect(html.match(/data-swap/g)?.length).toBe(3);
    expect(html).toContain("No picture was found");
    expect(html).toContain("The Reels and Shorts keep the pictures they have.");
    expect(html).not.toContain("data-usd");
    expect(html).not.toContain("charged to your own");
  });

  it("starts a free swap at once, with no price page, and hands it to the engine", async () => {
    const id = await video();
    expect(to(await post(`/videos/${id}/improve`, { swap_0: "find", words_0: " storm  <b>waves ", swap_1: "", swap_3: "find", words_3: "old harbour" }))).toContain("Started");
    expect(github().length).toBe(1);
    const asked = await engine(`/api/improve/${id}`);
    expect(asked.asks.shots).toEqual([{ i: 0, move: false, change: "", swap: { kind: "find", words: "storm b waves", n: 1 } }, { i: 3, move: false, change: "", swap: { kind: "find", words: "old harbour", n: 1 } }]);
    expect(asked.credits_room).toBe(5000 - DESCRIPTION.length + BEFORE.length);
    expect(await text(`/videos/${id}`)).not.toContain("$0.00");
  });

  it("says what is missing instead of dropping it", async () => {
    const id = await video();
    expect(to(await post(`/videos/${id}/improve`, { swap_0: "own" }))).toContain("For the scene at 0:00, upload a file");
    expect(to(await post(`/videos/${id}/improve`, { swap_3: "find" }))).toContain("For the scene at 0:14, write what to look for");
    expect(to(await post(`/videos/${id}/improve`, { swap_1: "find", words_1: "ঝড়" }))).toContain("in English");
    expect(to(await post(`/videos/${id}/improve`, {}))).toContain("Nothing is chosen yet");
    expect((await row(id)).job).toBe(null);
  });

  it("puts the new video, picture and credits in use, and back again with one press", async () => {
    const id = await video();
    await post(`/videos/${id}/improve/good`, { i: "0", on: "1" });
    await post(`/videos/${id}/improve/good`, { i: "1", on: "1" });
    await post(`/videos/${id}/improve`, { swap_0: "find" });
    await done(id, 1, [0]);
    let v = await row(id);
    expect(v.meta.description).toBe(DESCRIPTION.replace(BEFORE, AFTER));
    expect(v.ok).toEqual([1]);  // the changed scene has to be looked at again
    const html = await text(`/videos/${id}/improve`);
    expect(html).toContain("/improve/new/1-0.jpg");
    expect(html).toContain('name="swap_0" value="now" checked');
    await post(`/videos/${id}/improve/undo`);
    expect((await row(id)).meta.description).toBe(DESCRIPTION);
    expect(await text(`/videos/${id}/improve`)).not.toContain("/improve/new/1-0.jpg");
    await post(`/videos/${id}/improve/use`);
    expect((await row(id)).meta.description).toBe(DESCRIPTION.replace(BEFORE, AFTER));
  });

  it("asks for yet another picture, keeps one, or puts the first one back", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { swap_0: "find", swap_1: "find" });
    await done(id, 1, [0, 1]);
    expect(to(await post(`/videos/${id}/improve`, { swap_0: "now", swap_1: "now" }))).toContain("Nothing new is chosen");
    await post(`/videos/${id}/improve`, { swap_0: "now", swap_1: "find" });
    let asked = await engine(`/api/improve/${id}`);
    expect(asked.asks.shots.map((a: any) => a.swap.n)).toEqual([1, 2]);
    expect(asked.kept.length).toBe(2);
    await done(id, 2, [0, 1]);
    let v = await row(id);
    expect(v.files.filter((f: any) => f.role === "thumb").map((f: any) => f.key)).toEqual([`videos/${id}/improve/new/2-0.jpg`, `videos/${id}/improve/new/2-1.jpg`]);
    expect(calls.filter((c) => c.method === "DELETE").map((c) => new URL(c.url).pathname).sort()).toEqual([`/b/videos/${id}/improve/new/1-0.jpg`, `/b/videos/${id}/improve/new/1-1.jpg`, `/b/videos/${id}/improved-1.mp4`]);
    await post(`/videos/${id}/improve`, { swap_0: "", swap_1: "now" });
    asked = await engine(`/api/improve/${id}`);
    expect(asked.asks.shots).toMatchObject([{ i: 1, swap: { n: 2 } }]);
    await done(id, 3, [1]);
    expect(to(await post(`/videos/${id}/improve`, { swap_0: "", swap_1: "" }))).toContain("That is the original video");
  });

  it("takes an upload into this video's own folder and uses it with its credit", async () => {
    const id = await video();
    const { key } = await (await send(id, 1, "picture-bytes")).json<any>();
    expect(key).toMatch(new RegExp(`^videos/${id}/own/1-[0-9a-f-]{36}\\.jpg$`));
    expect(calls[0]).toMatchObject({ method: "PUT", body: "picture-bytes" });
    expect((await row(id)).files.find((f: any) => f.role === "own").key).toBe(key);
    await post(`/videos/${id}/improve`, { swap_1: "own", own_1: key, credit_1: "Our own photo" });
    expect((await engine(`/api/improve/${id}`)).asks.shots).toEqual([{ i: 1, move: false, change: "", swap: { kind: "own", key, credit: "Our own photo" } }]);
    expect((await send(id, 1, "x")).status).toBe(409);  // not while the scenes are being made
  });

  it("refuses files it can't use, and keys that are not this video's", async () => {
    const id = await video();
    expect((await send(id, 1, "<svg/>", "image/svg+xml")).status).toBe(415);
    expect((await send(id, 99, "x")).status).toBe(404);
    expect((await send(id, "", "x")).status).not.toBe(200);
    expect((await send(id, 1, "x", "image/png", { "content-length": "90000000" })).status).toBe(413);
    store = 500;
    expect((await send(id, 1, "x")).status).toBe(502);
    expect((await row(id)).files.some((f: any) => f.role === "own")).toBe(false);
    expect(to(await post(`/videos/${id}/improve`, { swap_1: "own", own_1: "videos/999/own/1-a.jpg", credit_1: "me" }))).toContain("upload a file");
  });

  it("an uploaded clip is not taken for the video, and goes when the video goes", async () => {
    const id = await video();
    const { key } = await (await send(id, 1, "clip", "video/mp4")).json<any>();
    expect((await text(`/videos/${id}`)).match(/<video /g)?.length).toBe(2);
    await post(`/videos/${id}/reject`, { note: "no" });
    expect(calls.some((c) => c.method === "DELETE" && c.url.includes(key))).toBe(true);
  });

  it("waits for the cloud's own check when GitHub is not connected, is handed out once, and can be called off", async () => {
    const id = await video();
    expect(to(await post(`/videos/${id}/improve`, { swap_0: "find" }, alone))).toContain("Saved. The cloud looks for requests by itself");
    expect(await text(`/videos/${id}`)).toContain("Call it off");
    expect((await engine("/api/due?slot=ask")).make).toBe(false);  // an engine from before this would make a new explainer instead
    await post(`/videos/${id}/improve/cancel`);
    expect((await row(id)).improve).toBe("");
    await post(`/videos/${id}/improve`, { swap_0: "find" }, alone);
    expect(await engine("/api/due?slot=ask&fixes=1")).toMatchObject({ make: true, improve_video: id, topic_id: null, person: "owner" });
    expect((await engine("/api/due?slot=ask&fixes=1")).make).toBe(false);
    expect(to(await post(`/videos/${id}/improve/cancel`))).toContain("already started");
    await done(id, 1, [0]);
    expect((await row(id)).job).toMatchObject({ status: "done", using: "improved" });
  });

  it("does not give up on a request that is still waiting, and passes over someone who was removed", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { swap_0: "find" }, alone);
    const job = (await row(id)).job;
    await env.DB.prepare("UPDATE videos SET improve = ? WHERE id = ?").bind(JSON.stringify({ ...job, at: "2026-01-01T00:00:00Z", by: "invite:Gone" }), id).run();
    expect(await text(`/videos/${id}`)).toContain("In line");
    expect((await engine("/api/due?slot=ask&fixes=1")).make).toBe(false);
  });

  it("marks scenes as good one by one", async () => {
    const id = await video();
    await Promise.all(["0", "1", "3"].map((i) => post(`/videos/${id}/improve/good`, { i, on: "1" })));
    await post(`/videos/${id}/improve/good`, { i: "1", on: "1" });
    await post(`/videos/${id}/improve/good`, { i: "0", on: "" });
    expect((await row(id)).ok.sort()).toEqual([1, 3]);
    expect((await post(`/videos/${id}/improve/good`, { i: "2", on: "1" })).status).toBe(404);
    expect(await text(`/videos/${id}/improve`)).toContain('data-good="3" checked');
  });

  const swapped = async (id: number, extra: object = {}) => { await post(`/videos/${id}/improve`, { swap_1: "find" }); await done(id, 1, [1], extra); };
  const saved = (html: string) => html.match(/name="description_was" value="([^"]*)"/)![1].replace(/\n/g, "\r\n");  // as a browser sends it

  it("keeps the credits right after the title was edited, whatever the browser does to line ends", async () => {
    const id = await video(), was = saved(await text(`/videos/${id}`));
    await post(`/videos/${id}/edit`, { title: "New", description: was, description_was: was, tags: "" });
    expect((await row(id)).meta).toMatchObject({ title: "New", description: DESCRIPTION });
    await env.DB.prepare("UPDATE videos SET metadata = json_set(metadata, '$.description', ?)").bind(DESCRIPTION.replace(/\n/g, "\r\n")).run();  // saved by the version before this one
    await swapped(id);
    expect((await row(id)).meta.description).toBe(DESCRIPTION.replace(BEFORE, AFTER));
    await post(`/videos/${id}/improve/undo`);
    expect((await row(id)).meta.description).toBe(DESCRIPTION);
  });

  it("a page opened before the change can't bring the old credits back", async () => {
    const id = await video(), was = saved(await text(`/videos/${id}`));
    await swapped(id);
    await post(`/videos/${id}/edit`, { title: "New", description: was, description_was: was, tags: "" });
    expect((await row(id)).meta).toMatchObject({ title: "New", description: DESCRIPTION.replace(BEFORE, AFTER) });
    expect(await (await post(`/videos/${id}/edit`, { title: "Newer", description: `Mine. ${was}`, description_was: was, tags: "" })).text()).toMatch(/Not saved[^]*Mine\. About/);
    expect((await row(id)).meta).toMatchObject({ title: "New", description: DESCRIPTION.replace(BEFORE, AFTER) });
    const newest = saved(await text(`/videos/${id}`));
    await post(`/videos/${id}/edit`, { title: "New", description: `Mine. ${newest}`, description_was: newest, tags: "" });
    expect((await row(id)).meta.description).toBe(`Mine. ${DESCRIPTION.replace(BEFORE, AFTER)}`);
  });

  it("an older video keeps a credit that other scenes share when the change is undone", async () => {
    const id = await video(), shared = "Bo (CC BY 4.0) - https://x/b", fresh = "Cy (CC BY 4.0) - https://x/c";
    await swapped(id, { credits: { add: [shared, fresh] } });
    expect((await row(id)).meta.description).toContain(`${BEFORE}\n${fresh}`);
    await post(`/videos/${id}/improve/undo`);
    expect((await row(id)).meta.description).toBe(DESCRIPTION);
    await post(`/videos/${id}/improve/use`);
    await post(`/videos/${id}/improve`, { swap_1: "find" });
    await done(id, 2, [1], { credits: { add: ["Di (CC0) - https://x/d"] } });
    expect((await row(id)).meta.description).toContain(`${BEFORE}\nDi (CC0) - https://x/d\n\nMusic`);
    expect((await row(id)).meta.description).not.toContain("Cy");
  });

  it("approves only the version that was on the page", async () => {
    const id = await video();
    await swapped(id);
    expect(to(await post(`/videos/${id}/approve`, { version: `videos/${id}/video.mp4` }))).toContain("Not approved yet");
    expect(await text(`/videos/${id}`)).toContain(`name="version" value="videos/${id}/improved-1.mp4"`);
    expect(to(await post(`/videos/${id}/approve`, { version: `videos/${id}/improved-1.mp4` }))).toContain("Approved");
  });

  it("can be approved after a job that died without a word", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { swap_1: "find" });
    expect(to(await post(`/videos/${id}/approve`))).toContain("still being changed");
    await env.DB.prepare("UPDATE videos SET improve = json_set(improve, '$.at', '2026-01-01T00:00:00Z')").run();
    expect(to(await post(`/videos/${id}/approve`))).toContain("Approved");
    expect((await row(id)).status).toBe("approved");
    await done(id, 1, [1]);  // it comes back to life: the approved video stays as it was approved
    const now = await row(id);
    expect(now.files[0].key).toBe(`videos/${id}/video.mp4`);
    expect(now.meta.description).toBe(DESCRIPTION);
  });

  it("says why a scene kept its picture, by its time", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { swap_1: "find" });
    await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [], shots: [{ i: 1, swap: { status: "failed", note: "no other fitting picture was found" } }] } });
    const html = await text(`/videos/${id}`);
    expect(html).toContain("No scene could be changed");
    expect(html).toContain("The scene at 0:05: no other fitting picture was found");
    expect((await row(id)).meta.description).toBe(DESCRIPTION);
  });
});

describe("credits in the description", () => {
  it("replaces only the credits", () => {
    expect(recredit(DESCRIPTION, BEFORE, AFTER)).toBe(DESCRIPTION.replace(BEFORE, AFTER));
    expect(recredit(recredit(DESCRIPTION, BEFORE, AFTER), AFTER, BEFORE)).toBe(DESCRIPTION);
  });
  it("keeps text edited by hand and adds what is owed", () => {
    const edited = DESCRIPTION.replace("Ann", "Anna");
    const next = recredit(edited, BEFORE, AFTER);
    expect(next).toContain("Anna (CC BY 4.0)");
    expect(next).toContain("https://x/b\nCy (CC BY 4.0) - https://x/c\n\nMusic");
  });
  it("adds a list where there was none, and takes it away again", () => {
    const line = "Cy (CC BY 4.0) - https://x/c", next = recredit("Hello.", "", line);
    expect(next).toBe(`Hello.\n\nFootage:\n${line}`);
    expect(recredit(next, line, "")).toBe("Hello.");
    expect(recredit(recredit(DESCRIPTION, "", line), line, "").replace(/\n+/g, "\n")).toBe(DESCRIPTION.replace(/\n+/g, "\n"));
  });
  it("never takes a list that only starts the same for the old one", () => {
    expect(recredit("Footage:\nA - 1\nB - 2", "Footage:\nA - 1", "Footage:\nC - 3")).toContain("B - 2");
    expect(recredit("a $& b", "", "x $& y")).toContain("x $& y");
  });
  it("leaves room for the rest of the text", () => {
    expect(creditsRoom("")).toBe(4998);
    expect(creditsRoom("x".repeat(6000))).toBe(200);
  });
});
