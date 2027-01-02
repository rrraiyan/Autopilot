import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { asksOf, money, priced } from "../src/improve";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "t", GITHUB_REPO: "o/r" };
const get = async (p: string, e = owner) => worker.fetch(new Request(`${L}${p}`), e);
const text = async (p: string, e = owner) => (await get(p, e)).text();
const post = async (p: string, form: Record<string, string> = {}, e = owner) =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(form) }), e);
const to = (r: Response) => decodeURIComponent(r.headers.get("location") ?? "");
const engine = (p: string, body?: unknown) =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token" }, body: body === undefined ? undefined : JSON.stringify(body) }), env);

const OFFER = {
  video_ai: "Kling 4.5 preview (Higgsfield)", edit_ai: "GPT Image 2.6 Sunburst", edit_usd: 0.1, needs: [],
  rows: [
    { i: 0, start: 0, end: 5, said: "The light still turns.", shows: "a lighthouse", still: true, can_move: true, key: true, why: "opening", weak: false, thumb: "thumbs/0.jpg", seconds: 5, move_usd: 0.35 },
    { i: 1, start: 5, end: 10, said: "Ships came home.", shows: "a harbour", still: true, can_move: true, key: false, why: "", weak: false, thumb: "thumbs/1.jpg", seconds: 5, move_usd: 0.35 },
    { i: 3, start: 14, end: 16, said: "", shows: "a lighthouse", still: true, can_move: false, key: false, why: "", weak: false, thumb: "thumbs/3.jpg" },
  ],
};
const FILES = [{ file: "video.mp4", role: "long", key: "videos/V/video.mp4" }, { file: "improve.tar", role: "kit", key: "videos/V/improve.tar" }, { file: "improve/thumbs", role: "thumbs", key: "videos/V/improve/thumbs", folder: true }];

async function video(offer: any = OFFER): Promise<number> {
  await env.DB.prepare("INSERT INTO topics (id, profile, title, source, status, created_at) VALUES (7, 'history', 'Lighthouses', 'manual', 'made', '2026-12-27')").run();
  const r = await env.DB.prepare("INSERT INTO videos (topic_id, profile, status, metadata, files, created_at, updated_at) VALUES (7, 'history', 'awaiting_approval', ?, '[]', '2026-12-27', '2026-12-27')")
    .bind(JSON.stringify({ title: "Lighthouses", improve: offer })).run();
  const id = Number(r.meta.last_row_id);
  await env.DB.prepare("UPDATE videos SET files = ? WHERE id = ?").bind(JSON.stringify(FILES).replaceAll("/V/", `/${id}/`), id).run();
  return id;
}
const row = async (id: number) => env.DB.prepare("SELECT improve, files FROM videos WHERE id = ?").bind(id).first<any>();

let dispatched: any[] = [];
beforeEach(async () => {
  for (const t of ["topics", "videos", "activity"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  dispatched = [];
  vi.stubGlobal("fetch", async (url: string, init: any) => {
    dispatched.push({ url, body: JSON.parse(init.body) });
    return new Response(null, { status: 204 });
  });
});
afterEach(() => vi.unstubAllGlobals());

describe("Improve shots", () => {
  it("prices only what the offer allows, in whole cents", () => {
    const f = new FormData();
    f.set("move_0", "1");
    f.set("move_3", "1"); // too short to move: dropped
    f.set("change_3", "  add a gull  ");
    const asks = asksOf(f, OFFER as any);
    expect(asks).toEqual([{ i: 0, move: true, change: "" }, { i: 3, move: false, change: "add a gull" }]);
    expect(priced(OFFER as any, asks)).toMatchObject({ moves: 1, changes: 1, unknown: 0 });
    expect(money(priced(OFFER as any, asks).usd)).toBe("$0.45");
    expect(money(0.0001)).toBe("$0.01");
  });

  it("is offered on the finished video and shows each shot with its line and price", async () => {
    const id = await video();
    expect(await text(`/videos/${id}`)).toContain(`href="/videos/${id}/improve"`);
    const html = await text(`/videos/${id}/improve`);
    expect(html).toContain("The light still turns.");
    expect(html).toContain('name="move_0" value="1" data-usd="0.35" data-key');
    expect(html).toContain("Too short to move");
    expect(html).toContain("Describe a change · free");
    expect(html).toContain("GPT Image 2.6 Sunburst · about $0.10");
  });

  it("says which AI is missing instead of offering what can't be made", async () => {
    const id = await video({ ...OFFER, video_ai: "", needs: ["video"], rows: OFFER.rows.map((r) => ({ ...r, move_usd: undefined })) });
    const html = await text(`/videos/${id}/improve`);
    expect(html).toContain("To make moving shots, connect a video AI");
    expect(html).not.toContain('name="move_0"');
  });

  it("repeats the total before anything starts, then starts the cloud on the asker's keys", async () => {
    const id = await video();
    const confirm = await (await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", change_1: "replace the boat with a red car" })).text();
    expect(confirm).toContain("about <b>$0.80</b>, at most <b>$1.60</b>");
    expect(confirm).toContain("change: “replace the boat with a red car” · about $0.10; then make it move · $0.35");
    expect(dispatched).toEqual([]);
    expect((await row(id)).improve).toBe("");
    const r = await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", change_1: "replace the boat with a red car", confirm: "1" });
    expect(to(r)).toContain(`/videos/${id}`);
    expect(dispatched[0].url).toContain("engine-make.yml/dispatches");
    expect(dispatched[0].body.inputs).toEqual({ improve_video: String(id), person: "owner" });
    const job = JSON.parse((await row(id)).improve);
    expect(job).toMatchObject({ status: "asked", round: 1, usd: 0.8, asks: [{ i: 0, move: true, change: "" }, { i: 1, move: true, change: "replace the boat with a red car" }] });
    expect(await text(`/videos/${id}`)).toContain("Being made");
    const asked = await (await engine(`/api/improve/${id}`)).json<any>();
    expect(asked).toMatchObject({ topic_id: 7, profile: "history", round: 1, asks: { shots: job.asks } });
  });

  it("puts the improved video in use, keeps the original, and can go back", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "running", result: {} });
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4` } });
    let files = JSON.parse((await row(id)).files);
    expect(files.filter((f: any) => f.role === "long").map((f: any) => f.key)).toEqual([`videos/${id}/improved-1.mp4`]);
    expect(files.find((f: any) => f.role === "original").key).toBe(`videos/${id}/video.mp4`);
    expect(await text(`/videos/${id}`)).toContain("1 scene changed");
    await post(`/videos/${id}/improve/undo`);
    files = JSON.parse((await row(id)).files);
    expect(files.find((f: any) => f.role === "long").key).toBe(`videos/${id}/video.mp4`);
    expect(await text(`/videos/${id}`)).toContain("Use the improved version");
    await post(`/videos/${id}/improve/use`);
    expect(JSON.parse((await row(id)).files).find((f: any) => f.role === "long").key).toBe(`videos/${id}/improved-1.mp4`);
  });

  it("never takes an engine's key outside this video", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0], key: "videos/999/other.mp4" } });
    expect(JSON.parse((await row(id)).files).find((f: any) => f.role === "long").key).toBe(`videos/${id}/video.mp4`);
  });

  it("starts one job however often the button is pressed", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    const again = await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    expect(to(again)).toContain("already being made");
    expect(dispatched.length).toBe(1);
  });

  it("keeps what an earlier round made at no new cost and replaces only the improved version", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4`, cache_key: `videos/${id}/improve-cache.tar` } });
    expect(await text(`/videos/${id}/improve`)).toContain('name="move_0" value="1" data-usd="0.35" data-key checked');
    const confirm = await (await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1" })).text();
    expect(confirm).toContain("about <b>$0.35</b>");  // shot 0 is kept from before
    expect(confirm).toContain("kept from before, no new cost");
    await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", confirm: "1" });
    expect(JSON.parse((await row(id)).improve).round).toBe(2);
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0, 1], shots: [{ i: 0, move: { status: "made" } }, { i: 1, move: { status: "made" } }], key: `videos/${id}/improved-2.mp4`, cache_key: `videos/${id}/improve-cache.tar` } });
    const files = JSON.parse((await row(id)).files);
    expect(files.filter((f: any) => ["long", "original"].includes(f.role)).map((f: any) => [f.role, f.key])).toEqual([["long", `videos/${id}/improved-2.mp4`], ["original", `videos/${id}/video.mp4`]]);
    expect(files.filter((f: any) => f.role === "cache").length).toBe(1);
    expect(files.some((f: any) => f.key.includes("improved-1"))).toBe(false);  // the replaced version is gone from the list (and from the store when one is set up)
  });

  it("offers a new try when a job died without telling", async () => {
    const id = await video();
    await env.DB.prepare("UPDATE videos SET improve = ? WHERE id = ?").bind(JSON.stringify({ round: 1, status: "running", asks: [{ i: 0, move: true, change: "" }], usd: 0.35, by: "", at: "2026-01-01T00:00:00Z" }), id).run();
    const html = await text(`/videos/${id}`);
    expect(html).toContain("it stopped without finishing");
    expect(html).toContain("Try again");
    expect(to(await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" }))).toContain("Started");
  });

  it("is offered only before the video is approved", async () => {
    const id = await video();
    await env.DB.prepare("UPDATE videos SET status = 'approved' WHERE id = ?").bind(id).run();
    expect(await text(`/videos/${id}`)).not.toContain(`href="/videos/${id}/improve"`);
  });
  it("never deletes the original, even after going back to it and improving again", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4` } });
    await post(`/videos/${id}/improve/undo`, {});
    let files = JSON.parse((await row(id)).files);
    expect(files.find((f: any) => f.role === "long").key).toBe(`videos/${id}/video.mp4`);
    await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0, 1], shots: [{ i: 0, move: { status: "made" } }, { i: 1, move: { status: "made" } }], key: `videos/${id}/improved-2.mp4` } });
    files = JSON.parse((await row(id)).files);
    expect(files.filter((f: any) => ["long", "original"].includes(f.role)).map((f: any) => [f.role, f.key])).toEqual([["long", `videos/${id}/improved-2.mp4`], ["original", `videos/${id}/video.mp4`]]);
    expect(files.some((f: any) => f.key.includes("improved-1"))).toBe(false);
  });

  it("charges again for a part that was not made, and never for one that was", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }, { i: 1, move: { status: "failed" } }], key: `videos/${id}/improved-1.mp4` } });
    const confirm = await (await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1" })).text();
    expect(confirm).toContain("about <b>$0.35</b>");  // shot 1 failed, so it is tried and charged again; shot 0 is kept
  });

  it("tells the engine which parts are kept, so it never pays again for what the page called free", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4`, cache_saved: true } });
    await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", confirm: "1" });
    const asked: any = await (await engine(`/api/improve/${id}`)).json();
    expect(asked.round).toBe(2);
    expect(asked.kept).toEqual([{ i: 0, move: true, change: "" }]);
  });

  it("does not call parts free next time when their store could not be saved", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4`, cache_saved: false } });
    expect(JSON.parse((await row(id)).improve).made).toEqual([]);
    const confirm = await (await post(`/videos/${id}/improve`, { move_0: "1" })).text();
    expect(confirm).toContain("about <b>$0.35</b>");
  });

  it("ignores a late report from an earlier round", async () => {
    const id = await video();
    await env.DB.prepare("UPDATE videos SET improve = ? WHERE id = ?").bind(JSON.stringify({ round: 1, status: "running", asks: [{ i: 0, move: true, change: "" }], usd: 0.35, by: "", at: "2026-01-01T00:00:00Z" }), id).run();
    await post(`/videos/${id}/improve`, { move_1: "1", confirm: "1" });  // round 1 looked stuck, so round 2 was asked
    const r: any = await (await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4` } })).json();
    expect(r.ignored).toBeTruthy();
    const job = JSON.parse((await row(id)).improve);
    expect([job.round, job.status, job.made]).toEqual([2, "asked", []]);
    expect(JSON.parse((await row(id)).files).some((f: any) => f.key.includes("improved-1"))).toBe(false);
  });

  it("starts no job on a video approved in the meantime", async () => {
    const id = await video();
    const html = await (await post(`/videos/${id}/improve`, { move_0: "1" })).text();
    expect(html).toContain("confirm");
    await env.DB.prepare("UPDATE videos SET status = 'approved' WHERE id = ?").bind(id).run();
    expect(to(await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" }))).toContain("only before the video is approved");
    expect(dispatched.length).toBe(0);
  });

  it("ticks only what the last round asked for, though every part made stays free", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [0, 1], shots: [{ i: 0, move: { status: "made" } }, { i: 1, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4` } });
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });  // shot 1 unticked
    await engine(`/api/improve/${id}`, { status: "done", round: 2, result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-2.mp4` } });
    const html = await text(`/videos/${id}/improve`);
    expect(html).toContain('name="move_0" value="1" data-usd="0.35" data-key checked');
    expect(html).not.toContain('name="move_1" value="1" data-usd="0.35" checked');
    expect(to(await post(`/videos/${id}/improve`, { move_0: "1" }))).toContain("Nothing new is chosen");
    expect(to(await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1" }))).toContain("Started");  // ticking shot 1 again brings it back, and costs nothing
    expect(JSON.parse((await row(id)).improve).usd).toBe(0);
  });

  it("prices again, and asks again, for kept parts the engine could not find", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [0], shots: [{ i: 0, move: { status: "made" } }], key: `videos/${id}/improved-1.mp4` } });
    await post(`/videos/${id}/improve`, { move_0: "1", move_1: "1", confirm: "1" });
    await engine(`/api/improve/${id}`, { status: "failed", round: 2, result: { note: "parts made in an earlier round were not found", lost: [0], shots: [] } });
    expect(JSON.parse((await row(id)).improve).made).toEqual([]);
    expect(await (await post(`/videos/${id}/improve`, { move_0: "1" })).text()).toContain("about <b>$0.35</b>");
  });

  it("refuses rejecting a video while its shots are being made", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    expect(to(await post(`/videos/${id}/reject`, { note: "not good" }))).toContain("still being changed");
    expect((await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(id).first<any>()).status).toBe("awaiting_approval");
  });

  it("refuses improving an approved video, and approving while shots are being made", async () => {
    const id = await video();
    await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" });
    expect(to(await post(`/videos/${id}/approve`, {}))).toContain("still being changed");
    await engine(`/api/improve/${id}`, { status: "failed", result: { note: "x" } });
    await env.DB.prepare("UPDATE videos SET status = 'approved' WHERE id = ?").bind(id).run();
    expect(to(await post(`/videos/${id}/improve`, { move_0: "1", confirm: "1" }))).toContain("only before the video is approved");
  });

  const FREE = { ...OFFER, video_ai: "", edit_ai: "", edit_usd: undefined, needs: ["video", "edit"], rows: OFFER.rows.map((r) => ({ ...r, move_usd: undefined })) };

  it("starts a free change at once, with no price, on a video made before free changes existed", async () => {
    const id = await video(FREE);
    const html = await text(`/videos/${id}/improve`);
    expect(html.match(/Describe a change · free/g)?.length).toBe(3);
    expect(html).not.toContain('value="paid"');
    expect(html).not.toContain("cost money");
    expect(to(await post(`/videos/${id}/improve/price`, { change_0: "make the boat red" }))).toContain("Started");
    const asked = await (await engine(`/api/improve/${id}`)).json<any>();
    expect(asked.asks.shots).toEqual([{ i: 0, move: false, change: "make the boat red", free: true }]);
    await engine(`/api/improve/${id}`, { status: "done", round: 1, result: { changed: [0], shots: [{ i: 0, change: { status: "made", note: "" } }], key: `videos/${id}/improved-1.mp4`, cache_key: `videos/${id}/improve-cache.tar` } });
    expect(JSON.parse((await row(id)).improve).made).toEqual([{ i: 0, move: false, change: "make the boat red", free: true }]);
    expect(await text(`/videos/${id}`)).not.toContain("What the AIs charged");
    expect(await text(`/videos/${id}/improve`)).toContain("make the boat red</textarea>");
    expect(to(await post(`/videos/${id}/improve`, { change_0: "make the boat red" }))).toContain("Nothing new is chosen");
  });

  it("prices only the paid part of a mixed choice and keeps who makes what through the price page", async () => {
    const id = await video();
    const confirm = await (await post(`/videos/${id}/improve`, { change_0: "make it red", how_0: "free", move_0: "1", change_1: "make it blue", how_1: "paid" })).text();
    expect(confirm).toContain("about <b>$0.45</b>");
    expect(confirm).toContain("change: “make it red” · free; then make it move · $0.35");
    expect(confirm).toContain('name="how_0" value="free"');
    expect(confirm).toContain('name="how_1" value="paid"');
  });

  it("asks for a price again when a change made free is now wanted from the paid AI", () => {
    const free = [{ i: 0, move: false, change: "make it red", free: true }], paid = [{ i: 0, move: false, change: "make it red" }];
    expect(priced(OFFER as any, paid, free)).toMatchObject({ changes: 1, usd: 0.1 });
    expect(priced(OFFER as any, free, [])).toMatchObject({ changes: 0, usd: 0 });
  });

  it("says a changed clip becomes a still picture", async () => {
    const id = await video({ ...FREE, rows: FREE.rows.map((r) => ({ ...r, still: r.i !== 1 })) });
    expect((await text(`/videos/${id}/improve`)).match(/This scene is a clip/g)?.length).toBe(1);
  });

  it("names the missing key when a person's engine has no free picture AI", async () => {
    await env.DB.prepare("INSERT INTO ai_keys (person, services, seen_at) VALUES ('', '[\"gemini\"]', '2026-12-30T00:00:00Z')").run();
    try {
      const none = await video(FREE), html = await text(`/videos/${none}/improve`);
      expect(html).toContain("add a Cloudflare key for your name");
      expect(html).not.toContain('name="change_0"');
      for (const t of ["topics", "videos"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
      const paid = await text(`/videos/${await video()}/improve`);
      expect(paid).toContain("Describe a change · about $0.10");
      expect(paid).toContain('data-only="1"');
    } finally {
      await env.DB.prepare("DELETE FROM ai_keys").run();
    }
  });
});
