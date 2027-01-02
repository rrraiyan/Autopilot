import type { Env } from "./db";
import { runnerOf } from "./runners";
import { by } from "./ui";

export interface DispatchResult {
  ok: boolean;
  message: string;
}

const OWN_CHECK = "The cloud looks for requests by itself every few hours and starts this one then.";

/** Asks for one explainer now. When GitHub can't be told at once, the request is kept for the cloud's own check (/api/due). */
export async function makeNow(env: Env, ref: string, topicId: number, who: string): Promise<DispatchResult> {
  const result = await dispatch(env, ref, topicId, who);
  await env.DB.prepare("UPDATE topics SET make_now_by = ?, make_now_tried = '' WHERE id = ?").bind(result.ok ? null : runnerOf(who), topicId).run();
  return result;
}

/** Starts the on-demand video workflow for one topic, on the keys of whoever asked. Never throws; the page shows `message`. */
export async function dispatch(env: Env, ref: string, topicId: number, who: string): Promise<DispatchResult> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
    return { ok: false, message: OWN_CHECK };
  }
  try {
    const res = await fetch(
      `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/engine-make.yml/dispatches`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.GITHUB_TOKEN}`,
          Accept: "application/vnd.github+json",
          "User-Agent": "youtube-autopilot-dashboard",
          "content-type": "application/json",
        },
        body: JSON.stringify({ ref, inputs: { topic_id: String(topicId), person: by(who).toLowerCase() } }),
      },
    );
    if (!res.ok) return { ok: false, message: `GitHub refused the request (status ${res.status}). ${OWN_CHECK}` };
    return { ok: true, message: "Started. The video will appear here when it is ready." };
  } catch {
    return { ok: false, message: `Could not reach GitHub. ${OWN_CHECK}` };
  }
}

/** Starts the cloud job that makes the shots asked for on a video's Fix scenes page, on the asker's own keys. */
export async function dispatchImprove(env: Env, ref: string, videoId: number, who: string): Promise<DispatchResult> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return { ok: false, message: "GitHub is not connected to the dashboard, so the cloud can't be started from here." };
  try {
    const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/engine-make.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "youtube-autopilot-dashboard", "content-type": "application/json" },
      body: JSON.stringify({ ref, inputs: { improve_video: String(videoId), person: by(who).toLowerCase() } }),
    });
    return res.ok ? { ok: true, message: "Started." } : { ok: false, message: `GitHub refused the request (status ${res.status}).` };
  } catch {
    return { ok: false, message: "Could not reach GitHub." };
  }
}

/** Starts the cloud job that uploads what is due to YouTube. It makes nothing, so it never waits for a video being made. */
export async function startPublisher(env: Env): Promise<{ ok: boolean }> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return { ok: false };
  try {
    return { ok: (await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/publish.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "youtube-autopilot-dashboard", "content-type": "application/json" },
      body: JSON.stringify({ ref: "main" }),
    })).ok };
  } catch { return { ok: false }; }
}

/** Starts the cloud engine for shows, which does whatever is waiting here. Null when GitHub is not connected. Never throws. */
export async function startShowsEngine(env: Env): Promise<DispatchResult | null> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return null;
  const waits = "The request is saved and waits for the cloud's next check.";
  try {
    const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/shows-engine.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "youtube-autopilot-dashboard", "content-type": "application/json" },
      body: JSON.stringify({ ref: "main" }),
    });
    return res.ok ? { ok: true, message: "The cloud is starting. It takes a few minutes to show here." } : { ok: false, message: `The cloud could not be started (status ${res.status}). ${waits}` };
  } catch {
    return { ok: false, message: `GitHub could not be reached. ${waits}` };
  }
}
