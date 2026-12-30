// The only script in the dashboard, served from /app.js. It keeps a page fresh and shows that a tap was taken; every page also
// works without it. It adds nothing to a page except parts of the same page fetched again from this site.
export const APP_JS = `(() => {
  const main = document.querySelector("main"), every = Number(main && main.dataset.poll) * 1000;
  let busy = false, misses = 0, timer;
  const tick = (text) => document.querySelectorAll(".tick").forEach((t) => { t.hidden = false; t.lastElementChild.textContent = text; });
  const typing = (el) => { const a = document.activeElement; return a && el.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName); };
  const key = (d, i) => d.dataset.k || i;
  const folds = (el) => Object.fromEntries([...el.querySelectorAll("details")].map((d, i) => [key(d, i), d.open]));
  const unfold = (el, was) => el.querySelectorAll("details").forEach((d, i) => { const o = was[key(d, i)]; if (o !== undefined) d.open = o; });
  const swap = (page) => {
    for (const fresh of page.querySelectorAll("[data-live]")) {
      const old = document.getElementById(fresh.id);
      if (!old || typing(old)) continue;
      if (fresh.dataset.v !== undefined ? old.dataset.v === fresh.dataset.v : old.dataset.html === fresh.innerHTML) continue;
      const open = folds(old), ricks = [...old.querySelectorAll(".rick")].map((r) => r.style.left);
      old.dataset.html = fresh.innerHTML;
      if (fresh.dataset.v !== undefined) old.dataset.v = fresh.dataset.v;
      old.innerHTML = fresh.innerHTML;
      if (fresh.id === "where") document.querySelectorAll(".msg[role=status]").forEach((m) => m.remove());
      unfold(old, open);
      old.querySelectorAll(".rick").forEach((r, i) => { const to = r.style.left; if (ricks[i] && ricks[i] !== to) { r.style.left = ricks[i]; r.getBoundingClientRect(); r.style.left = to; } });
    }
  };
  const read = async (r) => {
    if (!r.ok) throw new Error(r.status);
    const there = new URL(r.url);
    if (there.pathname !== location.pathname) { location.replace(there.pathname + there.search); return null; }
    return new DOMParser().parseFromString(await r.text(), "text/html");
  };
  const look = async () => {
    clearTimeout(timer);
    if (!every || document.hidden) return;
    if (!busy) {
      busy = true;
      try { const p = await read(await fetch(location.pathname + location.search, { cache: "no-store" })); if (p) { swap(p); const m = p.querySelector("main"); if (m && !m.dataset.poll) { tick("Up to date"); busy = false; return; } } misses = 0; tick("This page updates by itself"); }
      catch { misses++; tick("Can't reach the dashboard. Trying again."); }
      busy = false;
    }
    timer = setTimeout(look, every * Math.min(6, 1 + misses));
  };
  // Back: to the page the person came from, as they left it. Without the browser's own list of pages the link's address is used.
  const store = (k, v) => { try { if (v === undefined) return JSON.parse(sessionStorage.getItem(k)); sessionStorage.setItem(k, JSON.stringify(v)); } catch { return null; } };
  const nav = window.navigation, here = location.pathname, back = document.querySelector("a.back"), at = () => (nav && nav.currentEntry ? nav.currentEntry.key : "");
  const mark = () => ({ page: here + location.search, y: scrollY, open: main ? folds(main) : {} });
  const put = (was) => { if (main) unfold(main, was.open); const go = () => scrollTo(0, was.y); go(); addEventListener("load", () => setTimeout(go)); };
  const before = () => {
    if (!nav || !nav.currentEntry) return null;
    const list = nav.entries();
    // skipped: this page again (after a button), the pages under it, and signing in
    for (let i = nav.currentEntry.index - 1; i >= 0; i--) { const p = new URL(list[i].url).pathname; if (p !== here && !p.startsWith(here + "/") && p !== "/login") return { key: list[i].key, page: p }; }
    return null;
  };
  if (back) {
    const from = before(), name = from && store("name:" + from.page);
    if (name) back.lastElementChild.textContent = name;
    back.addEventListener("click", (e) => { const to = before(); if (!to || e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); nav.traverseTo(to.key); });
  }
  store("name:" + here, document.title);
  document.querySelectorAll("[data-live]").forEach((el) => { el.dataset.html = el.innerHTML; });
  if (every) { tick("This page updates by itself"); timer = setTimeout(look, every); document.addEventListener("visibilitychange", look); }
  if (new URLSearchParams(location.search).has("msg")) { const u = new URL(location.href); u.searchParams.delete("msg"); history.replaceState(null, "", u); }
  const kind = (performance.getEntriesByType("navigation")[0] || {}).type, left = store("at:" + at()), pressed = store("pressed");
  store("pressed", null);
  if (left && (kind === "back_forward" || kind === "reload")) put(left);
  else if (pressed && pressed.page === here + location.search && !location.hash) put(pressed);
  addEventListener("pagehide", () => store("at:" + at(), mark()));
  document.addEventListener("click", (e) => document.querySelectorAll(".top details[open]").forEach((d) => { if (!d.contains(e.target)) d.open = false; }));
  document.addEventListener("submit", async (e) => {
    const form = e.target, button = e.submitter || form.querySelector("button:not([type=button])");
    if (form.dataset.sent) { e.preventDefault(); return; }
    form.dataset.sent = "1";
    store("pressed", mark());
    const label = button && button.innerHTML;
    const done = () => { delete form.dataset.sent; if (button) { button.disabled = false; button.innerHTML = label; } };
    if (button) setTimeout(() => { if (form.dataset.sent) { button.disabled = true; button.textContent = "One moment"; } });
    if (form.dataset.stay === undefined) { setTimeout(done, 15000); return; }
    e.preventDefault();
    let note = form.querySelector(".sendnote");
    if (!note) { note = document.createElement("p"); note.className = "sendnote bad"; note.setAttribute("role", "status"); form.append(note); }
    note.textContent = "";
    try {
      const p = await read(await fetch(form.getAttribute("action"), { method: "POST", body: new URLSearchParams(new FormData(form)) }));
      if (p) { form.reset(); if (document.activeElement) document.activeElement.blur(); swap(p); const said = document.querySelector("#talk .say:last-child"); if (said) said.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
    } catch { note.textContent = "That did not send. Check your connection and try again."; }
    done();
  });
  const improve = document.querySelector("form[data-improve]");
  if (improve) {  // Improve shots: the running total and the quick picks; the server still repeats the total before anything starts
    const total = improve.querySelector("[data-total]");
    const sum = () => {
      let usd = 0, moves = 0, changes = 0;
      improve.querySelectorAll("input[data-usd]").forEach((b) => { if (b.checked) { usd += Number(b.dataset.usd); moves++; } });
      improve.querySelectorAll("textarea[data-usd]").forEach((t) => { if (t.value.trim()) { usd += Number(t.dataset.usd); changes++; } });
      const what = [moves ? moves + (moves === 1 ? " moving shot" : " moving shots") : "", changes ? changes + (changes === 1 ? " change" : " changes") : ""].filter(Boolean).join(" and ");
      if (total) total.textContent = what ? what + ", about $" + (Math.ceil(usd * 100 - 1e-9) / 100).toFixed(2) : "Tick shots or describe a change to see the total.";
    };
    improve.addEventListener("input", (e) => {
      const box = e.target.closest && e.target.closest("details");
      if (box && e.target.tagName === "TEXTAREA" && e.target.value.trim()) { box.open = true; box.querySelector("summary").textContent = "Change added"; }
      sum();
    });
    improve.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => {
      improve.querySelectorAll("input[data-can]").forEach((c) => { c.checked = b.dataset.pick === "all" || (b.dataset.pick === "key" && c.dataset.key !== undefined); });
      sum();
    }));
    sum();
  }
  // a length box that isn't showing must not hold up its form
  document.addEventListener("click", (e) => { const b = e.target.closest && e.target.closest("button"); if (b && b.form) b.form.querySelectorAll("input[name=seconds]").forEach((i) => { if (!i.offsetParent) i.value = ""; }); }, true);
  const script = document.querySelector("form[data-script]");
  if (script) {  // reading a script: how long it is now, the suggested lines, and a word before unsaved changes are left behind
    const size = document.querySelector("[data-size]");
    let unsaved = false;
    const measure = () => {
      const n = [...script.querySelectorAll("textarea")].reduce((sum, t) => sum + t.value.split(/\\s+/).filter(Boolean).length, 0), s = Math.round(n / Number(size.dataset.size) / 5) * 5;
      size.textContent = n + (n === 1 ? " word, " : " words, ") + (s < 100 ? "about " + s + " seconds" : "about " + Math.floor(s / 60) + " min " + (s % 60) + " s");
    };
    script.addEventListener("input", () => { unsaved = true; measure(); });
    script.addEventListener("submit", () => { unsaved = false; });
    script.querySelectorAll(".use").forEach((b) => {
      b.hidden = false;
      b.addEventListener("click", () => { const t = b.closest(".line").querySelector("textarea"); t.value = b.parentElement.querySelector(".try").textContent; t.dispatchEvent(new Event("input", { bubbles: true })); t.focus(); });
    });
    addEventListener("beforeunload", (e) => { if (unsaved) e.preventDefault(); });
  }
  addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
})();`;

export const appJs = (): Response =>
  new Response(APP_JS, { headers: { "content-type": "text/javascript; charset=utf-8", "cache-control": "no-cache", "x-content-type-options": "nosniff" } });
