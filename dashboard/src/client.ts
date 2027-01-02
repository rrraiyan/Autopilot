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
  if (improve) {  // Fix scenes: what is chosen so far, uploads, the marks on good scenes; the server checks it all again
    const total = improve.querySelector("[data-total]"), all = (q) => [...improve.querySelectorAll(q)], put = "/videos/" + improve.dataset.improve + "/improve/";
    const some = (n, one, many) => n ? n + " " + (n === 1 ? one : many) : "";
    const sum = () => {
      let usd = 0, moves = 0, changes = 0, frees = 0, swaps = 0;
      all("[data-swap]").forEach((d) => {
        const on = d.querySelector("input[type=radio]:checked"), v = on ? on.value : "", now = d.querySelector("input[value=now]");
        if (now ? v !== "now" : v) swaps++;
        d.querySelector(".iffind input").required = v === "find" && d.querySelector(".iffind input").dataset.must !== undefined;
        d.querySelector(".iffind input").disabled = v !== "find";
        d.querySelector(".ifown input[type=text]").required = v === "own";
        const file = d.querySelector("input[type=file]"), key = d.querySelector(".ifown input[type=hidden]");
        file.setCustomValidity(v === "own" && !key.value ? (d.dataset.busy ? "Wait until the upload has finished." : "Choose a picture or a clip first.") : "");
        d.closest(".shot").querySelectorAll("[data-usd], [data-change]").forEach((x) => { x.disabled = v !== ""; });  // a swapped picture is shown as it is
      });
      all("input[data-usd]").forEach((b) => { if (b.checked && !b.disabled) { usd += Number(b.dataset.usd); moves++; } });
      all("textarea[data-change]").forEach((t) => {
        if (!t.value.trim() || t.disabled) return;
        const how = t.closest("details").querySelector("input[value=paid]");
        if (how ? how.checked : t.dataset.only) { usd += Number(t.dataset.change); changes++; } else frees++;
      });
      const what = [swaps ? some(swaps, "scene", "scenes") + " to change, free" : "", frees ? some(frees, "described change", "described changes") + ", free" : "", some(moves, "moving shot", "moving shots"), some(changes, "paid change", "paid changes")].filter(Boolean).join(", ");
      if (total) total.textContent = what ? what + (moves || changes ? ". Paid part about $" + (Math.ceil(usd * 100 - 1e-9) / 100).toFixed(2) : "") : "Nothing is chosen yet.";
    };
    improve.addEventListener("input", (e) => {
      const box = e.target.closest && e.target.closest("details");
      if (box && e.target.tagName === "TEXTAREA" && e.target.value.trim()) { box.open = true; box.querySelector("summary").textContent = "Change added"; }
      sum();
    });
    improve.addEventListener("invalid", (e) => { const d = e.target.closest("details"); if (d) d.open = true; }, true);  // what is missing must be in sight
    all("input[type=file]").forEach((file) => file.addEventListener("change", async () => {
      const d = file.closest("[data-swap]"), key = d.querySelector(".ifown input[type=hidden]"), note = d.querySelector("[role=status]"), f = file.files[0];
      note.dataset.hint = note.dataset.hint || note.textContent;
      const say = (text, bad) => { note.textContent = text; note.className = bad ? "bad" : "muted"; };
      key.value = "";
      const turn = d.dataset.busy = String(Math.random());  // a second file chosen meanwhile wins
      if (!f) { delete d.dataset.busy; say(note.dataset.hint); sum(); return; }
      sum();
      if (f.size > Number(file.dataset.mb) * 1e6) { delete d.dataset.busy; file.value = ""; say("That file is too large. The most is " + file.dataset.mb + " MB.", true); sum(); return; }
      say("Uploading " + f.name);
      let got = {};
      try { got = await (await fetch(file.dataset.upload, { method: "POST", headers: { "content-type": f.type }, body: f })).json(); } catch { got = { error: "The upload did not go through. Try again." }; }
      if (d.dataset.busy !== turn) return;
      delete d.dataset.busy;
      if (got.key) { key.value = got.key; say("Ready: " + f.name); } else { file.value = ""; say(got.error || "The upload did not go through. Try again.", true); }
      sum();
    }));
    const review = improve.querySelector("[data-review]"), hide = improve.querySelector("[data-hide]"), marks = all("[data-good]");
    const tally = () => { const n = marks.filter((m) => m.checked).length; review.hidden = !n; review.querySelector("[data-count]").textContent = n + " of " + marks.length + " scenes marked good"; if (!n) { improve.classList.remove("hidegood"); hide.setAttribute("aria-pressed", "false"); hide.textContent = "Hide the good ones"; } };
    marks.forEach((m) => m.addEventListener("change", async () => {
      const show = () => { m.closest(".shot").classList.toggle("good", m.checked); tally(); };
      show();
      try { if (!(await fetch(put + "good", { method: "POST", body: new URLSearchParams({ i: m.dataset.good, on: m.checked ? "1" : "" }) })).ok) throw 0; } catch { m.checked = !m.checked; show(); }
    }));
    hide.addEventListener("click", () => { const on = improve.classList.toggle("hidegood"); hide.setAttribute("aria-pressed", String(on)); hide.textContent = on ? "Show them all" : "Hide the good ones"; });
    improve.querySelectorAll("[data-pick]").forEach((b) => b.addEventListener("click", () => {
      all("input[data-can]").forEach((c) => { if (!c.disabled) c.checked = b.dataset.pick === "all" || (b.dataset.pick === "key" && c.dataset.key !== undefined); });
      sum();
    }));
    tally();
    sum();
    // back from the price page: the choices as they were left (uploads stay in the store, so only their names are needed)
    const kept = "fix:" + improve.dataset.improve;
    improve.addEventListener("submit", () => store(kept, [...new FormData(improve)].filter(([, v]) => typeof v === "string")));
    addEventListener("pageshow", (e) => {
      if (e.persisted) return;  // kept whole by the browser; the page is loaded again and comes back here
      const was = store(kept);
      store(kept, null);
      if (!was || !(["back_forward", "reload"].includes(kind) || /[/]improve([/]price)?$/.test(document.referrer))) return;
      all("input[type=checkbox][name]").forEach((c) => { c.checked = was.some(([k]) => k === c.name); });
      was.forEach(([k, v]) => all('[name="' + k + '"]').forEach((x) => {
        if (x.type === "radio") x.checked = x.value === v; else if (x.type !== "checkbox") x.value = v;
        if (v && x.type === "radio" && x.checked && v !== "now" && !k.startsWith("how_")) x.closest("details").open = true;
        if (v && x.tagName === "TEXTAREA") { x.closest("details").open = true; x.closest("details").querySelector("summary").textContent = "Change added"; }
        if (v && k.startsWith("own_")) x.closest("details").querySelector("[role=status]").textContent = "Ready: your file";
      }));
      sum();
    });
  }
  const fixes = document.querySelector("form[data-fixes]");
  if (fixes) {  // Fix scenes on an episode: what is chosen so far, and a word before it is left behind
    const total = fixes.querySelector("[data-total]");
    let unsent = false;
    const sum = () => {
      let scenes = 0, lines = 0;
      fixes.querySelectorAll(".fixscene").forEach((s) => {
        const again = [...s.querySelectorAll("input[type=checkbox]")].find((x) => x.name[0] === "o"), what = [...s.querySelectorAll("textarea")].find((x) => x.name[0] === "c");
        if (what.value.trim() || again.checked) scenes++;
        s.querySelectorAll("[data-fix]").forEach((d) => {
          const t = d.querySelector("textarea"), on = d.querySelector("input[type=checkbox]").checked || d.querySelector("input[type=text]").value.trim() || t.value.trim() && t.value.trim() !== t.dataset.was.trim();
          d.classList.toggle("set", Boolean(on)); d.querySelector("summary").textContent = on ? "This line changes" : "Change this line";
          if (on) lines++;
        });
      });
      unsent = Boolean(scenes || lines);
      total.textContent = unsent ? [scenes ? scenes + (scenes === 1 ? " scene" : " scenes") : "", lines ? lines + (lines === 1 ? " line" : " lines") : ""].filter(Boolean).join(" and ") + " to change. You approve the new version before it goes out." : "Nothing is chosen yet.";
    };
    fixes.addEventListener("input", sum);
    fixes.addEventListener("submit", () => { unsent = false; });
    addEventListener("beforeunload", (e) => { if (unsent) e.preventDefault(); });
    addEventListener("pageshow", sum);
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
