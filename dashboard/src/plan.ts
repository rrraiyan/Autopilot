// When a show's videos may go out: daily, on chosen weekdays, every few days or once a month, always in Dhaka time.
export const DHAKA = 6 * 3600_000; // no summer time in Bangladesh
export const DAY = 86_400_000;
const WEEK = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const HORIZON = 1100; // days looked ahead, enough for a long queue that goes out once a month
export const MOST_TIMES = 12;

/** `days`: daily, weekdays, weekend, weekdays by name ("mon" or "mon,thu"), every (`n` days from `from`) or monthly (`on` the day). */
export interface Slot { days: string; time: string; type: string; n?: number; from?: string; on?: number }
export const REPEATS: [string, string][] = [["daily", "Every day"], ["pick", "On days of the week I choose"], ["every", "Every few days"], ["monthly", "Once a month"], ["weekdays", "Sunday to Thursday"], ["weekend", "Friday and Saturday"]];
export const TYPES: [string, string][] = [["video", "a full video"], ["short", "a Short"], ["any", "anything ready"]];
export const WEEKDAYS: [string, string][] = WEEK.map((k, i) => [k, NAMES[i]]);
export const validDate = (s: unknown): s is string => typeof s === "string" && /^20\d\d-\d\d-\d\d$/.test(s) && !Number.isNaN(Date.parse(s)) && new Date(s).toISOString().startsWith(s);
export const validTime = (s: unknown): s is string => typeof s === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(s);

const whole = (v: unknown, from: number, to: number): boolean => Number.isInteger(v) && Number(v) >= from && Number(v) <= to;
function good(x: any): x is Slot {
  if (!x || typeof x.days !== "string" || !validTime(x.time) || !TYPES.some(([k]) => k === x.type)) return false;
  if (x.days === "every") return whole(x.n, 2, 60) && validDate(x.from);
  if (x.days === "monthly") return whole(x.on, 1, 31);
  return ["daily", "weekdays", "weekend"].includes(x.days) || x.days.split(",").every((d: string) => WEEK.includes(d));
}
export function parseSlots(raw: string | undefined | null): Slot[] {
  try {
    const v = JSON.parse(raw || "[]");
    return Array.isArray(v) ? v.filter(good) : [];
  } catch { return []; }
}

/** Does this time come round on that day? `day` is the day's midnight in Dhaka, read on a UTC clock. */
export function runsOn(s: Slot, day: number): boolean {
  const d = new Date(day), w = d.getUTCDay();
  if (s.days === "daily") return true;
  if (s.days === "weekdays") return w <= 4;
  if (s.days === "weekend") return w >= 5;
  if (s.days === "every") { const gone = Math.round((day - Date.parse(s.from!)) / DAY); return gone >= 0 && gone % s.n! === 0; }
  if (s.days === "monthly") return d.getUTCDate() === Math.min(s.on!, new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate());
  return s.days.split(",").includes(WEEK[w]);
}

/** Every publishing time from `from` for `days` days, soonest first. */
export function slotTimes(slots: Slot[], from: number, days = HORIZON): { at: string; type: string }[] {
  const midnight = Math.floor((from + DHAKA) / DAY) * DAY; // Dhaka midnight, on a UTC clock
  const out: { at: string; type: string }[] = [];
  for (let d = 0; d < days; d++) {
    const day = midnight + d * DAY;
    for (const s of slots) {
      if (!runsOn(s, day)) continue;
      const [h, m] = s.time.split(":").map(Number), t = day + (h * 60 + m) * 60_000 - DHAKA;
      if (t >= from) out.push({ at: new Date(t).toISOString(), type: s.type });
    }
  }
  return out.sort((a, b) => a.at.localeCompare(b.at));
}

const nth = (n: number): string => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] ?? "th"}`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const dayName = (d: Date): string => `${NAMES[d.getUTCDay()]?.slice(0, 3)} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;

export function slotWords(s: Slot): string {
  const days = s.days === "every" ? `Every ${s.n} days from ${dayName(new Date(s.from!))}` : s.days === "monthly" ? `On the ${nth(s.on!)} of every month${s.on! > 28 ? ", or its last day" : ""}`
    : REPEATS.find(([k]) => k === s.days)?.[1] ?? s.days.split(",").map((d) => NAMES[WEEK.indexOf(d)]).join(", ").replace(/, ([^,]+)$/, " and $1");
  return `${days} at ${s.time}: ${TYPES.find(([k]) => k === s.type)![1]}`;
}

/** Dhaka words for a UTC time: "Fri 25 Dec, 20:00". */
export function when(iso: string): string {
  const d = new Date(Date.parse(iso) + DHAKA), p = (n: number) => String(n).padStart(2, "0");
  return `${dayName(d)}, ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}

/** Today's date in Dhaka, as a date box wants it. */
export const today = (): string => new Date(Date.now() + DHAKA).toISOString().slice(0, 10);
/** A Dhaka date and time as UTC, or null when it is not one. */
export const fromDhaka = (date: string, time: string): string | null => (validDate(date) && validTime(time) ? new Date(Date.parse(`${date}T${time}:00Z`) - DHAKA).toISOString() : null);

/** The time box's fields as a Slot, or words saying what is missing. */
export function slotFrom(f: FormData): Slot | string {
  const get = (k: string) => String(f.get(k) ?? ""), repeat = get("repeat"), base = { time: get("time"), type: get("type") };
  const picked = WEEKDAYS.map(([k]) => k).filter((k) => f.has(`on_${k}`)).join(",");
  if (!validTime(base.time)) return "Choose a time of day.";
  if (repeat === "pick" && !picked) return "Tick at least one day of the week.";
  const s = repeat === "every" ? { days: "every", n: Number(get("n")), from: get("from") || today(), ...base } : repeat === "monthly" ? { days: "monthly", on: Number(get("monthday")), ...base } : { days: repeat === "pick" ? picked : repeat, ...base };
  return good(s) ? s : repeat === "every" ? "Every few days needs a number from 2 to 60." : repeat === "monthly" ? "Choose a day of the month, from 1 to 31." : "Choose how often.";
}
