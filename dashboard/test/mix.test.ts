// The look recipe of a show: offered by what its look can do, saved only from the list, and handed to the engine with an episode.
import { env } from "cloudflare:workers";
import { beforeEach, expect, it } from "vitest";
import worker from "../src/index";
import { mixOf, mixWords } from "../src/mix";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string, data: [string, string][]) => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);
const engine = (p: string, body?: unknown) =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }), owner);
const saved = async (slug: string) => mixOf((await env.DB.prepare("SELECT mix FROM shows WHERE slug = ?").bind(slug).first<{ mix: string }>())!.mix);

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM shows").run();
  await env.DB.prepare("DELETE FROM episodes").run();
  for (const [slug, level] of [["solid", "model"], ["drawn", ""]]) {
    await engine(`/api/shows/${slug}`, { name: slug, genre: "comedy", status: "ready" });
    await env.DB.prepare("UPDATE shows SET level = ? WHERE slug = ?").bind(level, slug).run();
  }
});

it("a 3D show can mix everything, and the engine gets the mix with its episode", async () => {
  expect(await get("/projects/solid/mix")).toContain("Golden hour");
  await post("/projects/solid/mix", [["light", "golden"], ["surface", "clay"], ["camera", "grain"], ["camera", "blur"], ["colour", "made_up"], ["style", ""]]);
  const mix = { light: "golden", surface: "clay", camera: ["blur", "grain"] };
  expect(await saved("solid")).toEqual(mix);
  expect(await get("/projects/solid")).toContain('href="/projects/solid/mix"');
  await engine("/api/episodes/s1", { title: "One", series: "solid" });
  expect(((await (await engine("/api/episodes/s1")).json()) as any).mix).toEqual(mix);
});

it("a drawn show isn't offered light or surfaces, and can't be given them", async () => {
  const html = await get("/projects/drawn/mix");
  expect(html).not.toContain("Golden hour");
  expect(html).not.toContain("Clay film");
  expect(html).toContain("Comic book");
  await post("/projects/drawn/mix", [["light", "golden"], ["colour", "mono"]]);
  expect(await saved("drawn")).toEqual({ colour: "mono" });
});

it("a ready mix fills everything in, and it can be taken off again", async () => {
  await post("/projects/solid/mix", [["ready", "detective"]]);
  expect(mixWords(await saved("solid"))).toBe("One hard lamp, Black and white, Film grain, Dark edges, Cinema bars");
  await post("/projects/solid/mix", [["ready", "none"]]);
  expect(await saved("solid")).toEqual({});
});
