// The rule book: what people said about earlier videos, turned into short rules the next one is written by. One book per show,
// and one for the explainers. People's words wait in `heard`; the engine (src/autopilot/engine/learn.py) reads them and sends
// rules back. Only signed-in people are heard here: nothing a stranger writes on YouTube reaches this table.
import { did, noteStatement } from "./activity";
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { when } from "./posts";
import { by, cameFrom, count, esc, form, notFound, page, redirect } from "./ui";

export const EXPLAINERS = "explainers";
/** The most rules in use in one book. More would contradict each other, and a writer given too many follows none well. */
export const MOST = 12;
const PER_READ = 60, LONGEST = 240, SCORED = 3, FELL = 1;
const STEPS: Record<string, string> = { script: "Script", voice: "Voices", pictures: "Pictures", acting: "Acting" };
type Kind = "comment" | "good" | "bad" | "rejected" | "again" | "edit" | "title";

interface Rule { id: number; book: string; step: string; text: string; status: string; source: string; author: string; ref: string; because: string; replaced_by: number; doubt: string; since: string }
const json = (data: unknown, status = 200): Response => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const tidy = (v: unknown, n = LONGEST): string => String(v ?? "").replace(/\s+/g, " ").trim().slice(0, n);

/** Keeps something a person said until the learning step reads it. */
export const hear = (env: Env, book: string, ref: string, who: string, kind: Kind, text: string): D1PreparedStatement =>
  env.DB.prepare("INSERT INTO heard (book, ref, author, kind, text, created_at, read_at) VALUES (?1, ?2, ?3, ?4, ?5, ?6, CASE WHEN ?5 = '' THEN ?6 ELSE '' END)")
    .bind(book, ref, by(who), kind, text.trim().slice(0, 2000), now());

const IN_USE = "SELECT * FROM rules WHERE book = ? AND status = 'on' AND step = 'script' ORDER BY id";
const inUse = async (env: Env, book: string): Promise<Rule[]> => (await env.DB.prepare(IN_USE).bind(book).all<Rule>()).results;

/** The rules in use, a line each. */
export const ruleLines = async (env: Env, book: string): Promise<string> => (await inUse(env, book)).map((r) => r.text).join("\n");

/** Writes down which rules a video is written with, and returns them. */
export async function takeRules(env: Env, book: string, ref: string): Promise<string[]> {
  const rules = await inUse(env, book), t = now();
  await env.DB.batch([env.DB.prepare("DELETE FROM rules_used WHERE ref = ?").bind(ref),
    ...rules.map((r) => env.DB.prepare("INSERT INTO rules_used (ref, rule, text, used_at) VALUES (?, ?, ?, ?)").bind(ref, r.id, r.text, t))]);
  return rules.map((r) => r.text);
}

/** What the judges gave a new script. When three in a row written with a rule score clearly lower than the three before it, the rule is questioned. */
export async function scored(env: Env, id: string, series: string, score: unknown): Promise<void> {
  if (typeof score !== "number" || !(score >= 0 && score <= 10)) return;
  await env.DB.prepare("UPDATE episodes SET score = ? WHERE id = ?").bind(score, id).run();
  const mean = (x: { score: number }[]) => x.reduce((a, r) => a + r.score, 0) / x.length;
  for (const r of (await inUse(env, series)).filter((x) => !x.doubt)) {
    const [after, before] = (await env.DB.batch<{ score: number }>([
      env.DB.prepare("SELECT e.score FROM episodes e JOIN rules_used u ON u.ref = 'e:' || e.id WHERE u.rule = ? AND u.used_at >= ? AND e.score IS NOT NULL ORDER BY u.used_at DESC LIMIT ?").bind(r.id, r.since, SCORED),
      env.DB.prepare("SELECT score FROM episodes WHERE series = ? AND score IS NOT NULL AND created_at < ? ORDER BY created_at DESC LIMIT ?").bind(series, r.since, SCORED)])).map((x) => x.results);
    if (after.length < SCORED || before.length < SCORED || mean(before) - mean(after) < FELL) continue;
    await env.DB.prepare("UPDATE rules SET doubt = ? WHERE id = ? AND doubt = ''").bind(`The judges gave the last three scripts ${mean(after).toFixed(1)} on average, and ${mean(before).toFixed(1)} before this rule. It may be chance, or another rule.`, r.id).run();
  }
}

// ---------- the engine's side ----------

const NAMED = `SELECT h.id, h.kind, h.text, h.ref, h.author, COALESCE(NULLIF(e.title, ''), t.title, '') AS about FROM heard h
  LEFT JOIN episodes e ON h.ref = 'e:' || e.id LEFT JOIN topics t ON h.ref = 't:' || t.id`;

/** GET /api/rules[?book=]: the books with words nobody has read yet. POST /api/rules/<book>: the rules made of them.
 *  POST /api/rules/<book>/take: the rules an episode is written with. */
export async function handleRulesApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url), m = /^\/api\/rules(?:\/([a-z0-9][a-z0-9-]{0,60})(\/take)?)?$/.exec(url.pathname);
  if (!m) return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  if (request.method === "GET" && !m[1]) return json({ books: await unread(env, url.searchParams.get("book") ?? "") });
  if (request.method !== "POST" || !m[1]) return json({ error: "not found" }, 404);
  let body: any;
  try { body = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "body must be an object" }, 400);
  if (m[2]) return /^e:[A-Za-z0-9._-]{1,80}$/.test(String(body.ref)) ? json({ rules: await takeRules(env, m[1], body.ref) }) : json({ error: "bad ref" }, 400);
  return learned(env, m[1], body);
}

async function unread(env: Env, only: string) {
  const books = (await env.DB.prepare(`SELECT h.book, COALESCE(s.name, h.book) AS name, COALESCE(s.genre, '') AS genre FROM heard h LEFT JOIN shows s ON s.slug = h.book
    WHERE h.read_at = '' AND (?1 = '' OR h.book = ?1) GROUP BY h.book ORDER BY h.book`).bind(only).all<{ book: string; name: string; genre: string }>()).results;
  return Promise.all(books.map(async (b) => {
    const [heard, rules] = await env.DB.batch([
      env.DB.prepare(`${NAMED} WHERE h.book = ? AND h.read_at = '' ORDER BY h.id LIMIT ?`).bind(b.book, PER_READ),
      env.DB.prepare("SELECT id, step, text, status, source FROM rules WHERE book = ? AND replaced_by = 0 ORDER BY id DESC LIMIT 80").bind(b.book)]);
    return { ...b, most: MOST, heard: (heard.results as any[]).map(({ ref, author, ...h }) => h), rules: rules.results };
  }));
}

async function learned(env: Env, book: string, body: any): Promise<Response> {
  const ids = (v: unknown): number[] => (Array.isArray(v) ? v.filter((x): x is number => Number.isInteger(x)) : []);
  const add: any[] = Array.isArray(body.add) ? body.add.slice(0, MOST) : [], doubt: any[] = Array.isArray(body.doubt) ? body.doubt.slice(0, MOST) : [];
  const t = now(), read = ids(body.heard).slice(0, PER_READ);
  const words = new Map((await env.DB.prepare(`${NAMED} WHERE h.book = ? AND h.read_at = '' AND h.id IN (SELECT value FROM json_each(?))`).bind(book, JSON.stringify(read)).all<any>()).results.map((h) => [h.id, h]));
  // marked first: of two runs that read the same words, only one may make rules of them
  const mine = await env.DB.prepare("UPDATE heard SET read_at = ? WHERE book = ? AND read_at = '' AND id IN (SELECT value FROM json_each(?))").bind(t, book, JSON.stringify(read)).run();
  if (!mine.meta.changes) return json({ error: "already read" }, 409);
  const all = (await env.DB.prepare("SELECT * FROM rules WHERE book = ?").bind(book).all<Rule>()).results;
  const known = new Set(all.map((r) => r.text.toLowerCase())), gone = new Set<number>();
  let on = all.filter((r) => r.status === "on" && r.step === "script").length, made = 0;
  for (const a of add) {
    const text = tidy(a?.text), step = String(a?.step ?? "script"), from = words.get(a?.because);
    // a rule has to come from something a person said; one without that is the AI's own idea
    if (text.length < 8 || !(step in STEPS) || !from || known.has(text.toLowerCase())) continue;
    known.add(text.toLowerCase());
    const olds = ids(a.replaces).map((id) => all.find((r) => r.id === id && r.status === "on" && r.step === step && !gone.has(id))).filter((r): r is Rule => Boolean(r));
    const own = olds.some((r) => r.source === "typed"), free = olds.length;
    const status = own || (step === "script" && on - free >= MOST) ? "waiting" : "on";
    const id = Number((await env.DB.prepare("INSERT INTO rules (book, step, text, status, author, ref, because, since, created_at) VALUES (?,?,?,?,?,?,?,?,?)")
      .bind(book, step, text, status, from.author, from.ref, tidy(from.text, 300), t, t).run()).meta.last_row_id);
    made++;
    if (status === "on") {
      if (step === "script") on += 1 - free;
      for (const r of olds) { gone.add(r.id); await env.DB.prepare("UPDATE rules SET status = 'off', replaced_by = ?, doubt = '' WHERE id = ?").bind(id, r.id).run(); }
    }
    await noteStatement(env, `s:${book}`, "step", `${status === "on" ? "Learned a rule" : "Suggests a rule"}: ${text}`, { author: "The rule book" }).run();
  }
  for (const d of doubt) if (Number.isInteger(d?.id) && !gone.has(d.id) && tidy(d?.why)) await env.DB.prepare("UPDATE rules SET doubt = ? WHERE id = ? AND book = ? AND status = 'on'").bind(tidy(d.why), d.id, book).run();
  return json({ added: made });
}

// ---------- the pages ----------

const linkOf = (ref: string): string => { const id = encodeURIComponent(ref.slice(2)); return ref.startsWith("e:") ? `/episodes/${id}` : ref.startsWith("t:") ? `/topics/${id}` : ""; };
const bookName = async (env: Env, book: string): Promise<string | null> =>
  book === EXPLAINERS ? "Explainers" : (await env.DB.prepare("SELECT name FROM shows WHERE slug = ?").bind(book).first<{ name: string }>())?.name ?? null;

export async function handleRules(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url), msg = url.searchParams.get("msg") ?? "", post = request.method === "POST";
  if (url.pathname === "/rules" && !post) return books(env, msg);
  let f = new FormData();
  if (post && url.pathname.startsWith("/rules/")) { try { f = await request.formData(); } catch { return redirect("/rules", "That did not send. Try again."); } }
  if (url.pathname === "/rules/verdict" && post) return verdict(request, env, f, who);
  const m = /^\/rules\/([a-z0-9][a-z0-9-]{0,60})(?:\/(add|\d+))?$/.exec(url.pathname);
  if (!m) return null;
  const name = await bookName(env, m[1]);
  if (name === null) return notFound("/rules", "See all rule books");
  if (!post) return m[2] ? redirect(`/rules/${m[1]}`) : book(env, m[1], name, msg);
  if (!m[2]) return notFound("/rules", "See all rule books");
  return change(env, m[1], m[2], f, who);
}

async function books(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare(`SELECT b.slug, b.name, (SELECT COUNT(*) FROM rules r WHERE r.book = b.slug AND r.status = 'on' AND r.step = 'script') AS n,
      (SELECT COUNT(*) FROM rules r WHERE r.book = b.slug AND (r.status = 'waiting' OR (r.status = 'on' AND r.doubt <> ''))) AS ask, (SELECT COUNT(*) FROM heard h WHERE h.book = b.slug AND h.read_at = '') AS unread
    FROM (SELECT slug, name, 0 AS last FROM shows WHERE kind = 'series' UNION ALL SELECT '${EXPLAINERS}', 'Explainers', 1) b ORDER BY b.last, b.name`).all<any>()).results;
  return page("Rule book", "/rules", `<p class="lead">What the writers have learned from you. Your comments, reasons and script changes become short rules, and every new script is written and judged by them.</p>
    <div class="list">${rows.map((b) => `<div class="item"><div class="body"><a class="t" href="/rules/${esc(b.slug)}">${esc(b.name)}</a><br><small>${b.n ? `${count(b.n, "rule")} in use` : "No rules yet"}${b.unread ? ` · ${count(b.unread, "note")} not read yet` : ""}</small></div>${b.ask ? `<span class="chip awaiting_approval">${b.ask} to decide</span>` : ""}</div>`).join("")}</div>`, { msg });
}

async function book(env: Env, slug: string, name: string, msg: string): Promise<Response> {
  const [all, wait] = await env.DB.batch([env.DB.prepare("SELECT * FROM rules WHERE book = ? ORDER BY id DESC LIMIT 200").bind(slug),
    env.DB.prepare("SELECT COUNT(*) AS n FROM heard WHERE book = ? AND read_at = ''").bind(slug)]);
  const rules = all.results as unknown as Rule[], unreadN = (wait.results[0] as { n: number }).n;
  const act = (r: Rule, what: string, label: string, cls = "") => `<form method="post" action="/rules/${esc(slug)}/${r.id}"><button name="do" value="${what}"${cls ? ` class="${cls}"` : ""}>${label}</button></form>`;
  const from = (r: Rule) => {
    const link = linkOf(r.ref), said = r.because ? `${r.author ? esc(r.author) : "You"} said: \u201c${esc(r.because)}\u201d` : r.source === "typed" ? `Written by ${esc(r.author || "you")}` : "From before the rule book";
    return `<small>${said}${link ? ` · <a href="${link}">see where</a>` : ""} · ${esc(when(r.since))}</small>`;
  };
  const edit = (r: Rule) => `<details><summary>Change the words</summary><form method="post" action="/rules/${esc(slug)}/${r.id}"><label>The rule<textarea name="text" rows="2" required minlength="8" maxlength="${LONGEST}">${esc(r.text)}</textarea></label><button name="do" value="edit">Save</button></form></details>`;
  const card = (r: Rule, buttons: string, extra = "") => `<div class="card"><p style="margin-top:0"><b>${esc(r.text)}</b></p>${extra}${from(r)}<div class="row">${buttons}</div>${r.status === "on" ? edit(r) : ""}</div>`;
  const on = rules.filter((r) => r.status === "on" && r.step === "script"), asks = rules.filter((r) => r.status === "waiting"), later = rules.filter((r) => r.status === "on" && r.step !== "script"), off = rules.filter((r) => r.status === "off");
  const doubted = on.filter((r) => r.doubt), fine = on.filter((r) => !r.doubt), thing = slug === EXPLAINERS ? "explainer" : "episode";
  const unread = unreadN ? `<p class="msg">${count(unreadN, "note")} from you ${unreadN === 1 ? "hasn't" : "haven't"} been read yet. They are read once a day${slug === EXPLAINERS ? "" : ", and before the next episode is written"}.</p>` : "";
  return page(`Rules for ${name}`, "/rules", `<p class="lead">${on.length} of at most ${MOST} rules in use. The writer and the judges get them for every new ${thing}.</p>${unread}
    ${doubted.length ? `<h2>Still right?</h2>${doubted.map((r) => card(r, act(r, "off", "Switch off", "no") + act(r, "keep", "Keep it"), `<p class="bad">${esc(r.doubt)}</p>`)).join("")}` : ""}
    ${asks.length ? `<h2>Suggested, waiting for you</h2><p class="muted">These would go against a rule you wrote, or the book is full.</p>${asks.map((r) => card(r, act(r, "on", "Use it", "main") + act(r, "off", "No, thanks", "quiet"))).join("")}` : ""}
    <h2>In use</h2>${fine.map((r) => card(r, act(r, "off", r.source === "typed" ? "Switch off" : "Undo", "quiet"))).join("") || (doubted.length ? "" : `<p class="muted">None yet. Say how the last ${thing} came out, or write a rule yourself.</p>`)}
    <details class="card fold"${on.length ? "" : " open"}><summary>Write a rule yourself</summary><form method="post" action="/rules/${esc(slug)}/add"><label>The rule <small>one line, in any language</small><textarea name="text" rows="2" required minlength="8" maxlength="${LONGEST}" placeholder="End on the biggest laugh, never on a moral"></textarea></label><button class="main">Add it</button></form></details>
    ${later.length ? `<h2>Kept for later</h2><p class="muted">About voices, pictures or acting. Nothing follows these yet; they are kept so your notes aren't lost.</p>${later.map((r) => card(r, act(r, "off", "Remove", "quiet"), `<p><span class="chip">${STEPS[r.step] ?? esc(r.step)}</span></p>`)).join("")}` : ""}
    ${off.length ? `<details class="card fold"><summary>Switched off <small>${off.length}</small></summary>${off.map((r) => `<div class="item"><div class="body">${esc(r.text)}${r.replaced_by ? "<br><small>Replaced by a newer rule</small>" : ""}</div>${act(r, "on", "Use it again", "quiet")}</div>`).join("")}</details>` : ""}`,
    { msg, back: ["/rules", "Rule book"] });
}

async function change(env: Env, slug: string, which: string, f: FormData, who: string): Promise<Response> {
  const back = `/rules/${slug}`, t = now(), what = String(f.get("do") ?? ""), text = tidy(f.get("text"));
  const tell = (x: string) => did(env, `s:${slug}`, who, x).run();
  const full = `Not done: ${MOST} rules are the most at once. Switch one off first.`;
  const room = `(SELECT COUNT(*) FROM rules WHERE book = '${slug}' AND status = 'on' AND step = 'script') < ${MOST}`;  // slug is letters, digits and dashes (the address checks it)
  if (which === "add") {
    if (text.length < 8) return redirect(back, "Write the rule in a few words first.");
    const r = await env.DB.prepare(`INSERT INTO rules (book, text, source, author, since, created_at) SELECT ?, ?, 'typed', ?, ?, ? WHERE ${room}`).bind(slug, text, by(who), t, t).run();
    if (!r.meta.changes) return redirect(back, full);
    await tell(`Wrote a rule: ${text}`);
    return redirect(back, "Added. It counts from the next script.");
  }
  const r = await env.DB.prepare("SELECT * FROM rules WHERE id = ? AND book = ?").bind(Number(which), slug).first<Rule>();
  if (!r) return redirect(back, "That rule is not here any more.");
  if (what === "edit") {
    if (text.length < 8) return redirect(back, "Write the rule in a few words first.");
    if (text === r.text) return redirect(back, "Nothing was changed.");
    await env.DB.prepare("UPDATE rules SET text = ?, source = 'typed', author = ?, because = '', ref = '', doubt = '', since = ? WHERE id = ?").bind(text, by(who), t, r.id).run();
    await tell(`Changed a rule to: ${text}`);
    return redirect(back, "Saved. It counts from the next script.");
  }
  if (what === "keep") {
    await env.DB.prepare("UPDATE rules SET doubt = '', since = ? WHERE id = ?").bind(t, r.id).run();
    return redirect(back, "Kept.");
  }
  if (what === "on") {
    if (r.status === "on") return redirect(back, "It is in use already.");
    const done = await env.DB.prepare(`UPDATE rules SET status = 'on', replaced_by = 0, doubt = '', since = ? WHERE id = ?${r.step === "script" ? ` AND ${room}` : ""}`).bind(t, r.id).run();
    if (!done.meta.changes) return redirect(back, full);
    await tell(`Switched a rule on: ${r.text}`);
    return redirect(back, "In use from the next script.");
  }
  if (what === "off") {
    await env.DB.batch([env.DB.prepare("UPDATE rules SET status = 'off', doubt = '' WHERE id = ?").bind(r.id),
      // undoing a rule brings back the ones it took the place of
      env.DB.prepare("UPDATE rules SET status = 'on', replaced_by = 0, since = ? WHERE replaced_by = ? AND status = 'off'").bind(t, r.id)]);
    await tell(`${r.status === "waiting" ? "Turned down a rule" : "Switched a rule off"}: ${r.text}`);
    return redirect(back, "Switched off. You can bring it back below.");
  }
  return redirect(back);
}

// ---------- how a finished video came out ----------

const SAID: Record<string, string> = { good: "It came out well", bad: "It needs to be better" };

/** "How did it come out?" on a finished video. It teaches the writers, and has nothing to do with approving or publishing. */
export async function verdictCard(env: Env, slug: string, ref: string): Promise<string> {
  const [last, used] = await env.DB.batch([env.DB.prepare("SELECT kind, text, author, created_at FROM heard WHERE ref = ? AND kind IN ('good','bad') ORDER BY id DESC LIMIT 1").bind(ref),
    env.DB.prepare("SELECT text FROM rules_used WHERE ref = ? ORDER BY rule").bind(ref)]);
  const v = last.results[0] as { kind: string; text: string; author: string; created_at: string } | undefined, rules = used.results as { text: string }[];
  return `<section class="card" id="verdict"><h3 style="margin-top:0">How did it come out?</h3>${v ? `<p>${SAID[v.kind]}${v.text ? `: \u201c${esc(v.text)}\u201d` : "."} <small>${esc(v.author)}, ${esc(when(v.created_at))}</small></p>` : ""}
    <p class="muted">This only teaches the writers. It doesn't approve or publish anything.</p>
    <form method="post" action="/rules/verdict"><input type="hidden" name="ref" value="${esc(ref)}"><label>${v ? "Say it again, or say more" : "What was good, or what should be different?"}<textarea name="text" rows="2" maxlength="2000" placeholder="The ending was the best part. Abbu talks too much before the joke."></textarea></label>
    <div class="row"><button name="verdict" value="good" class="go">It came out well</button><button name="verdict" value="bad" class="no">It should be better</button></div></form>
    ${rules.length ? `<details><summary>Written with ${count(rules.length, "rule")}</summary><ul>${rules.map((r) => `<li>${esc(r.text)}</li>`).join("")}</ul></details>` : ""}<p><small><a href="/rules/${esc(slug)}">See the rule book</a></small></p></section>`;
}

async function verdict(request: Request, env: Env, f: FormData, who: string): Promise<Response> {
  const ref = String(f.get("ref") ?? ""), kind = String(f.get("verdict") ?? ""), text = String(f.get("text") ?? "").trim().slice(0, 2000);
  const e = ref.startsWith("e:") ? await env.DB.prepare("SELECT series FROM episodes WHERE id = ?").bind(ref.slice(2)).first<{ series: string }>() : null;
  const t = ref.startsWith("t:") ? await env.DB.prepare("SELECT id FROM topics WHERE id = ?").bind(Number(ref.slice(2)) || 0).first() : null;
  const slug = e ? e.series : t ? EXPLAINERS : "";
  if (!slug || !(kind in SAID)) return redirect("/rules", "That didn't arrive complete. Try again on the video's page.");
  const back = cameFrom(request, linkOf(ref), "/rules");
  if (kind === "bad" && !text) return redirect(back, "Say what should be different, so the writers can learn from it.", "#verdict");
  await env.DB.batch([hear(env, slug, ref, who, kind as Kind, text), did(env, ref, who, `${SAID[kind]}.${text ? ` ${text}` : ""}`)]);
  return redirect(back, text ? "Thank you. It is read within a day or so, and can become a rule." : "Thank you. Say what was good, and the writers can repeat it.", "#verdict");
}
