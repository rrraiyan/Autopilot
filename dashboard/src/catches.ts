// What a show will cost in time and free allowance, told before it starts, so its owner can decide. Nothing here is guessed:
// times come from finished episodes on this dashboard or from a measured run in looks.json, and what nobody has timed is called that.
import LOOKS from "../../src/autopilot/looks.json";
import { lasted } from "./activity";
import { Env } from "./db";
import { fullVoiceOnly, languageName } from "./languages";
import { lengthWords, usualLength } from "./length";
import { count } from "./ui";

/** How good a show can look. The list belongs to the builders (src/autopilot/looks.json); only what is ready is offered. */
export interface Level { key: string; name: string; says: string; ready: boolean; setup_minutes: number | null; episode_minutes: number | null; measured: string; catches: string[]; faster: string[] }
const LEVELS: Level[] = LOOKS.levels;
export const readyLevels = (all = LEVELS): Level[] => all.filter((l) => l.ready);
export const levelOf = (key: string, all = LEVELS): Level => readyLevels(all).find((l) => l.key === key) ?? readyLevels(all)[0];

/** Free voice requests: about how many a day, and how many one episode takes (the same figures as in length.ts). */
const VOICE_DAY = 10;
const voicesFor = (length: string): [number, number] => { const top = Number((length || "120-180").split("-")[1]); return top <= 90 ? [3, 4] : top <= 180 ? [5, 6] : [8, 9]; };
const RUN = 345; // minutes one turn of the cloud may last (.github/workflows/shows-engine.yml)

/** `level`: null for a show from before looks were picked, which keeps the look it has. */
export interface Plan { language: string; level: Level | null; length: string; days: string; size: number; isNew: boolean }
/** What is known from real work here. `took`: minutes from start to ready of the latest episodes, pauses included, newest first. */
export interface Known { spoken: boolean; took: number[]; busy: { name: string; days: string; length: string }[] }
export interface Catches { time: string; worth: string; good: boolean; catches: string[]; faster: string[] }

export async function known(env: Env, language: string, runner: string, slug = ""): Promise<Known> {
  const [spoken, took, busy] = await env.DB.batch([
    env.DB.prepare("SELECT 1 FROM episodes e JOIN shows s ON s.slug = e.series WHERE s.language = ? AND e.status = 'approved' LIMIT 1").bind(language),
    // one that waited for its script to be read, or stopped for a person, says nothing about the cloud
    env.DB.prepare(`SELECT MIN(CASE WHEN a.status = 'running' THEN a.created_at END) AS began, MIN(CASE WHEN a.status = 'awaiting_approval' THEN a.created_at END) AS ready
      FROM activity a JOIN episodes e ON a.ref = 'e:' || e.id WHERE a.kind = 'step' AND e.stage = 'done'
      GROUP BY e.id HAVING began < ready AND SUM(a.status IN ('script_ready','stopped','failed')) = 0 ORDER BY ready DESC LIMIT 5`),
    env.DB.prepare("SELECT slug, name, auto_days AS days, length FROM shows WHERE auto_days <> '' AND auto_by = ? AND slug <> ?").bind(runner, slug),
  ]);
  return { spoken: spoken.results.length > 0, took: (took.results as { began: string; ready: string }[]).map((r) => (Date.parse(r.ready) - Date.parse(r.began)) / 60_000), busy: (busy.results as any[]).map((b) => ({ ...b, length: b.length || usualLength(b.slug) })) };
}

const time = (minutes: number): string => lasted(minutes * 60_000);

export function catchesOf(p: Plan, k: Known): Catches {
  const { level } = p, days = p.days ? p.days.split(",") : [], [low, high] = voicesFor(p.length), catches: string[] = [], faster: string[] = [];
  const range = k.took.length ? [Math.min(...k.took), Math.max(...k.took)] : [];
  const here = range.length ? `The last ${count(k.took.length, "episode")} finished here took ${time(range[0]) === time(range[1]) ? time(range[0]) : `${time(range[0])} to ${time(range[1])}`} from start to ready, pauses included.` : "";
  const how = !level ? (here ? "" : "No episode has been finished and timed here yet, so I can't promise a time. The first one will tell.")
    : level.episode_minutes !== null ? `An episode of 2 to 3 minutes takes about ${time(level.episode_minutes)} in this look. How I know: ${level.measured}.`
    : `Nobody has timed a whole episode in this look yet, so I can't promise a time.${here ? "" : " The first episode will tell."}`;
  const setup = !p.isNew || !level ? "" : level.setup_minutes !== null ? ` Painting or building the cast and places takes about ${time(level.setup_minutes)}, once.` : " Setting up the cast and places comes first, once. That isn't timed either.";

  // is it worth it?
  const need = (d: string) => k.busy.filter((b) => b.days.split(",").includes(d)).reduce((n, b) => n + voicesFor(b.length)[1], days.includes(d) ? high : 0);
  const worst = Math.max(high, ...days.map(need)), long = level !== null && level.episode_minutes !== null && level.episode_minutes > RUN;
  const others = k.busy.filter((b) => days.some((d) => b.days.split(",").includes(d))).map((b) => b.name);
  const good = !long && worst <= VOICE_DAY;
  const worth = long ? `I wouldn't yet. One episode takes longer than the ${time(RUN)} the cloud may work in one go, so it stops and carries on, again and again.`
    : worst > VOICE_DAY ? `Not at this pace. On some days your shows together need up to ${worst} voice requests, and about ${VOICE_DAY} a day are free. Episodes would wait for the next day and pile up.`
    : worst > 7 ? `Yes, but it is tight. It can use up to ${worst} of the roughly ${VOICE_DAY} free voice requests on one day, so one retake too many moves the rest to the next day.`
    : `Yes. It needs ${low} or ${high} of the roughly ${VOICE_DAY} free voice requests a day, which leaves room for retakes.`;
  if (others.length) catches.push(`${others.join(" and ")} ${others.length === 1 ? "is" : "are"} made on some of the same days, from the same free allowance.`);

  catches.push(...(level?.catches ?? []));
  if (!k.spoken) catches.push(`No episode in ${languageName(p.language)} has been approved here yet. Let someone who grew up with it watch the first one: the voices and the jokes are untested.`);
  if (fullVoiceOnly(p.language)) catches.push(`Only the fuller of the two free voices speaks ${languageName(p.language)}, so there is no spare when it runs out for the day.`);
  catches.push("The cloud looks for work every few hours and can be late, so an episode may start hours after you ask.");

  if (high > 4) faster.push(`Make episodes of 60 to 90 seconds: 3 or 4 voice requests instead of ${low} or ${high}, and less to draw.`);
  if (days.length > 3) faster.push("Make three a week instead of every day. You keep up with watching them, and the writers can learn from your comments.");
  faster.push(...(level?.faster ?? []));
  faster.push("Say yes or no to the storyline early. Changing a plan costs minutes; changing finished episodes means making them again.");
  return { time: [how, here].filter(Boolean).join(" ") + setup, worth, good, catches, faster };
}

/** One line for a level where it is picked. */
export const levelWords = (l: Level): string => (l.episode_minutes === null ? "time per episode: not measured yet" : `about ${time(l.episode_minutes)} per episode`);
export const planWords = (p: Plan): string => `${p.size} episodes of ${lengthWords(p.length || "120-180")}, in ${languageName(p.language)}${p.level ? `, ${p.level.name.toLowerCase()} look` : ""}`;
