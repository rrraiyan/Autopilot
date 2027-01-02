// One look for every page: a studio app in rickshaw-paint colours. Phone first, with tabs at the thumb; a side menu on
// wide screens. Pure CSS and inline SVG: no fonts or outside images. The one script is our own /app.js; the policy allows no other.

const enc = (svg: string) => `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;

const flower = (x: number, y: number, s: number, fill: string, eye: string) =>
  [0, 72, 144, 216, 288].map((a) => `<ellipse cx="${x}" cy="${y - s * 0.62}" rx="${s * 0.42}" ry="${s * 0.6}" fill="${fill}" transform="rotate(${a} ${x} ${y})"/>`).join("") + `<circle cx="${x}" cy="${y}" r="${s * 0.3}" fill="${eye}"/>`;
const leaf = (x: number, y: number, a: number) => `<path d="M${x} ${y}q8 -9 18 0q-10 9 -18 0z" fill="#0b7a53" transform="rotate(${a} ${x} ${y})"/>`;
/** A painted garland, as on the edge of a rickshaw hood. */
const garland = enc(`<svg xmlns="http://www.w3.org/2000/svg" width="144" height="34" viewBox="0 0 144 34"><path d="M0 17Q18 5 36 17T72 17T108 17T144 17" fill="none" stroke="#0b7a53" stroke-width="2.5"/>${leaf(26, 13, -25)}${leaf(46, 22, 155)}${leaf(98, 13, -25)}${leaf(118, 22, 155)}${flower(0, 17, 14, "#e0246e", "#fff3c4")}${flower(144, 17, 14, "#e0246e", "#fff3c4")}${flower(72, 17, 14, "#1558c0", "#fff3c4")}${flower(36, 17, 7, "#fff", "#d4321c")}${flower(108, 17, 7, "#fff", "#d4321c")}</svg>`);

/** The mark: a play button in a painted flower. */
export const emblem = (size = 34): string =>
  `<svg class="emblem" width="${size}" height="${size}" viewBox="0 0 40 40" aria-hidden="true">${[0, 45, 90, 135, 180, 225, 270, 315].map((a) => `<circle cx="20" cy="7.5" r="6.5" ${a % 90 ? 'class="y" fill="#ffc21a"' : 'fill="#e0246e"'} transform="rotate(${a} 20 20)"/>`).join("")}<circle cx="20" cy="20" r="12" fill="#17130c"/><path d="M16.5 13.8v12.4L26.6 20z" fill="#fff"/></svg>`;

const PATHS: Record<string, string> = {
  home: "M4 11l8-7 8 7v9h-5v-6H9v6H4z", shows: "M4 7h16v13H4zM8 3l4 4 4-4", add: "M12 5v14M5 12h14", calendar: "M4 6h16v14H4zM4 10h16M8 3v5M16 3v5",
  results: "M4 20h16M7 16v-5M12 16V5M17 16V9", library: "M4 5h7v6H4zM13 5h7v6h-7zM4 13h7v6H4zM13 13h7v6h-7z", topics: "M9 18h6M10 21h4M12 3a6 6 0 0 0-3 11v1h6v-1a6 6 0 0 0-3-11z",
  replies: "M4 5h16v11H10l-5 4v-4H4z", team: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM3 20c0-4 3-6 6-6s6 2 6 6M16 4.5a3.5 3.5 0 0 1 0 6M18 14.5c2 .8 3 2.7 3 5.5", ais: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8zM18.5 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z", settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5",
  play: "M8 5v14l11-7z", activity: "M3 12h4l3-8 4 16 3-8h4", menu: "M4 7h16M4 12h16M4 17h16",
};
export const icon = (name: string, fill = false): string =>
  `<svg class="i" viewBox="0 0 24 24" aria-hidden="true" fill="${fill ? "currentColor" : "none"}" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${PATHS[name] ?? ""}"/></svg>`;

export const THEME_CSS = `
:root{color-scheme:light dark;--bg:#fff;--card:#fff;--tint:#f5f4f1;--ink:#17130c;--soft:#655e53;--line:#e4e0d8;--sun:#ffc21a;--red:#c42a15;--green:#0a7049;--pink:#c81a5e;--blue:#1558c0;--onfill:#fff;--shade:0 1px 2px rgba(23,19,12,.06),0 6px 18px rgba(23,19,12,.05)}
@media(prefers-color-scheme:dark){:root{--bg:#131315;--card:#1d1d20;--tint:#26262a;--ink:#f4f2ee;--soft:#b0aca5;--line:#35353a;--red:#ff8a73;--green:#4cd09a;--pink:#ff86b3;--blue:#8db8ff;--onfill:#131315;--shade:none}}
*{box-sizing:border-box;min-width:0}
html{-webkit-text-size-adjust:100%;scroll-padding-top:76px;scroll-padding-bottom:90px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans Bengali","Hind Siliguri",sans-serif;overflow-x:clip}
a{color:var(--blue);text-underline-offset:3px}img,video,svg{max-width:100%}
:focus-visible{outline:3px solid var(--blue);outline-offset:2px}
.i{width:24px;height:24px;flex:none}
main{max-width:1040px;margin:0 auto;padding:20px max(16px,env(safe-area-inset-right)) 120px max(16px,env(safe-area-inset-left))}
.top{position:sticky;top:0;z-index:5;display:flex;align-items:center;justify-content:space-between;padding:8px 16px;background:var(--bg);border-bottom:1px solid var(--line)}
.brand{display:flex;align-items:center;gap:10px;color:var(--ink);text-decoration:none;font-weight:750;font-size:18px;letter-spacing:-.02em}
.top details{margin:0}.top summary{display:flex;align-items:center;gap:6px;padding:10px 0 10px 12px;font-size:15px;list-style:none;color:var(--ink)}.top summary::-webkit-details-marker{display:none}
.sheet{position:absolute;right:12px;top:56px;width:250px;padding:8px;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:0 12px 40px rgba(0,0,0,.22)}
nav a{color:var(--ink);text-decoration:none}
.sheet a,.side a{display:flex;align-items:center;gap:12px;padding:11px 12px;border-radius:10px;font-weight:550}
.sheet a:hover,.side a:hover{background:var(--tint)}.sheet a.on,.side a.on{background:var(--tint);font-weight:700}
.side{display:none}
.tabs{position:fixed;z-index:6;left:0;right:0;bottom:0;display:grid;grid-template-columns:repeat(5,1fr);background:var(--card);border-top:1px solid var(--line);padding:6px 6px max(6px,env(safe-area-inset-bottom))}
.tabs a{display:flex;flex-direction:column;align-items:center;gap:2px;padding:5px 0;font-size:12px;color:var(--soft);font-weight:550}
.tabs a.on{color:var(--ink);font-weight:750}.tabs .make .i{width:48px;height:30px;padding:3px;border-radius:15px;background:var(--sun);color:#17130c;margin-top:-3px}
h1{font-size:clamp(28px,6vw,38px);line-height:1.1;letter-spacing:-.03em;font-weight:780;margin:4px 0 6px;overflow-wrap:anywhere}
h2{font-size:20px;line-height:1.25;letter-spacing:-.015em;font-weight:720;margin:36px 0 12px}
h3{font-size:17px;line-height:1.3;margin:0 0 4px;font-weight:680}h3 a,.t{display:inline-block;padding:2px 0;color:var(--ink);text-decoration:none;font-weight:680;overflow-wrap:anywhere}h3 a:hover,.t:hover{text-decoration:underline}
p{margin:8px 0}small,.muted{color:var(--soft)}small{font-size:14px}.center{text-align:center}.bad{color:var(--red)}.ok{color:var(--green)}.pre{white-space:pre-wrap}
.lead{color:var(--soft);margin:0 0 18px;max-width:62ch}.back{display:flex;width:fit-content;max-width:100%;gap:5px;padding:8px 0;color:var(--soft);text-decoration:none;font-weight:550;font-size:15px}
.msg{margin:0 0 18px;padding:13px 16px;border-radius:12px;background:var(--tint);border:1px solid var(--line);font-weight:550}
.back span{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.msg[role=status]{position:sticky;top:64px;z-index:4;box-shadow:0 8px 24px rgba(0,0,0,.18)}
.msg.warn{border-color:var(--red)}
.hero{position:relative;background:var(--sun);color:#17130c;border-radius:22px;padding:24px 22px 54px;overflow:hidden}
.hero::after{content:"";position:absolute;left:0;right:0;bottom:6px;height:34px;background:${garland} repeat-x center/144px 34px}
.hero h1{max-width:16ch;font-size:clamp(32px,8vw,52px);line-height:1.02}.hero p{margin:8px 0 16px;max-width:48ch;font-size:16px}.hero .btn{background:#17130c;color:#fff;border-color:#17130c}.hero .btn.alt{background:transparent;color:#17130c}
.live{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:8px;background:#0a7049}.live.off{background:none;border:2px solid currentColor}.live.wait{background:#fff;border:2px solid #17130c}.live.on{animation:beat 2s ease-in-out infinite}
@keyframes beat{50%{opacity:.35}}
.flow{display:grid;grid-template-columns:repeat(4,1fr);margin:14px 0 0;border:1px solid var(--line);border-radius:16px;background:var(--card);box-shadow:var(--shade)}
.flow a{padding:12px 4px 11px;text-align:center;color:var(--soft);text-decoration:none;font-size:13px;line-height:1.25;border-left:1px solid var(--line)}.flow a:first-child{border:0}.flow b{display:block;font-size:26px;line-height:1.15;color:var(--ink);letter-spacing:-.03em}.flow .hot b{color:var(--pink)}
.card{margin:0 0 12px;padding:16px;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--shade)}
.grid{display:grid;gap:14px;align-items:start;grid-template-columns:minmax(0,1fr)}.grid .card{margin:0}
.vid{padding:0;overflow:hidden;display:flex;flex-direction:column}.vid .in{padding:14px 16px 16px;display:flex;flex-direction:column;flex:1}.vid .row{margin-top:auto;padding-top:12px}
.thumb{position:relative;display:grid;place-items:center;aspect-ratio:16/9;background:var(--tint);color:var(--ink);overflow:hidden;text-decoration:none}
.thumb img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;object-position:50% 30%}
.thumb .play{position:relative;display:grid;place-items:center;width:58px;height:58px;border-radius:50%;background:var(--sun);color:#17130c;box-shadow:0 4px 16px rgba(0,0,0,.3)}.thumb .play .i{width:28px;height:28px}
.thumb .mark{position:relative;opacity:.9}
.item{display:flex;gap:14px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line)}.item:last-child{border:0}.item .thumb{width:108px;flex:none;border-radius:10px}.item .body{flex:1}.item .thumb .play{display:none}
.list{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:4px 16px;box-shadow:var(--shade)}
.chip{display:inline-block;white-space:nowrap;font-size:13px;line-height:1.3;font-weight:650;padding:3px 10px;border-radius:99px;background:var(--tint);color:var(--ink)}
.chip.awaiting_approval,.chip.script_ready{background:var(--pink);color:var(--onfill)}.chip.stopped,.chip.failed,.chip.needs_attention{background:var(--red);color:var(--onfill)}.chip.approved,.chip.published{background:var(--green);color:var(--onfill)}.chip.running,.chip.making{background:var(--sun);color:#17130c}.chip.rejected{color:var(--soft)}
.steps{display:grid;grid-template-columns:repeat(4,1fr);gap:5px;margin:12px 0 6px}.steps i{height:7px;border-radius:4px;background:var(--line)}.steps .past{background:var(--green)}.steps .now{background:var(--sun);box-shadow:inset 0 0 0 1px rgba(23,19,12,.25)}
.stepline{font-weight:650;font-size:15px;margin:0}
button,.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:46px;padding:10px 18px;font-family:inherit;font-size:16px;line-height:1.2;font-weight:650;color:var(--ink);background:var(--card);border:1px solid var(--soft);border-radius:12px;cursor:pointer;text-decoration:none}
button:hover,.btn:hover{background:var(--tint)}button:active{transform:translateY(1px)}
.btn.main,button.main,.big{background:var(--ink);color:var(--bg);border-color:var(--ink)}.btn.main:hover,button.main:hover,.big:hover,.hero .btn:hover{opacity:.88;background:var(--ink)}.hero .btn:hover{background:#17130c;color:#fff}
button.go{background:var(--green);border-color:var(--green);color:var(--onfill)}button.go:hover{opacity:.88;background:var(--green)}button.no{color:var(--red);border-color:var(--red)}.big{width:100%;min-height:54px;font-size:17px;margin-top:14px}
button.quiet{border-color:transparent;background:transparent;color:var(--soft)}
.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:12px}.row form{margin:0}
.pill{display:inline-flex;align-items:center;min-height:44px;padding:8px 16px;border:1px solid var(--line);border-radius:99px;color:var(--ink);text-decoration:none;font-weight:600;font-size:15px;background:var(--card)}.pill:hover,.pill.on{background:var(--ink);color:var(--bg)}
.scroll{display:flex;gap:8px;overflow-x:auto;margin:0 -16px 18px;padding:2px 16px 6px;scrollbar-width:none}.scroll a{flex:none}nav.scroll{flex-wrap:wrap;padding-top:8px}
label{display:block;font-weight:600;font-size:15px;margin:16px 0 0}label small{font-weight:400}
input[type=text],input[type=number],input[type=password],input[type=time],input[type=date],textarea,select{display:block;width:100%;min-height:48px;margin:6px 0 0;padding:11px 13px;font-family:inherit;font-size:16px;line-height:1.4;color:var(--ink);background:var(--card);border:1px solid var(--soft);border-radius:12px}
textarea{min-height:7em;resize:vertical}form>button{margin-top:14px}form+.card{margin-top:14px}.row form>button,.item form>button{margin-top:0}
.pick{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:8px 0}.pick label{margin:0;cursor:pointer;font-weight:400}.pick input{position:absolute;opacity:0}
.pick .opt{height:100%;border:2px solid var(--line);border-radius:16px;overflow:hidden;background:var(--card)}.pick .opt .tx{padding:12px 14px;font-size:14px;line-height:1.4;color:var(--soft)}.pick .opt b{display:block;font-size:17px;color:var(--ink);overflow-wrap:anywhere}
.pick input:checked+.opt{border-color:var(--ink);box-shadow:0 0 0 1px var(--ink);background:var(--tint)}.pick input:focus-visible+.opt{outline:3px solid var(--blue);outline-offset:2px}
form:has(input[value=explainer]:checked) .foryarn,form:not(:has(input[value=explainer]:checked)) .forfact{display:none}
form:has(option[value=auto]:checked) .ifcustom,form:not(:has(option[value=auto]:checked)) .ifauto,form:not(:has(option[value=custom]:checked)) .ifdays{display:none}
form:not(:has(option[value=own]:checked)) .ifown{display:none}
form:not(:has(option[value=at]:checked)) .ifat,.repeat:not(:has(option[value=pick]:checked)) .ifpick,.repeat:not(:has(option[value=every]:checked)) .ifevery,.repeat:not(:has(option[value=monthly]:checked)) .ifmonthly{display:none}
.own{display:grid;grid-template-columns:1fr 1fr;gap:0 12px;align-items:end}.own>button,.item .own>button{margin-top:10px;justify-self:start}label.tick{color:var(--ink);font-size:16px}@media(max-width:619px){.item .own{grid-template-columns:1fr}}
.help{margin:4px 0 0}.help summary{padding:10px 0;font-size:15px;font-weight:550;color:var(--soft)}
.script{max-width:760px}.line{display:grid;gap:4px;margin:12px 0}.who{overflow-wrap:anywhere}.line textarea,.new textarea{field-sizing:content;min-height:48px;margin:0;line-height:1.6}.line p{margin:0;line-height:1.6}.phone{margin:8px 0 0}
.stage{margin:10px 0;padding-left:12px;border-left:3px solid var(--line);color:var(--soft);font-size:15px}.hole{margin:8px 0 0;padding:10px 12px;border-radius:12px;background:var(--tint);font-size:15px}.hole button{display:flex;margin-top:8px;min-height:44px}.hole button[hidden]{display:none}
.script p button{display:flex;margin-top:8px}.hole.major{border-left:4px solid var(--red)}.stage::first-letter{text-transform:uppercase}.nr{display:inline-block;min-width:18px;font-variant-numeric:tabular-nums}
.add{margin:-6px 0}.add summary{width:fit-content;list-style:none;padding:9px 12px 9px 0;font-size:14px;font-weight:550;color:var(--soft)}.new{display:grid;gap:8px;margin:0 0 12px}.new select{margin:0}
.ticks{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}.ticks label,label.tick{display:flex;align-items:center;gap:10px;min-height:44px;margin:0;font-weight:500}.ticks label{padding:0 14px;border:1px solid var(--line);border-radius:99px}.ticks input,.tick input{width:20px;height:20px;flex:none;margin:0;accent-color:var(--ink)}label.tick{margin-top:12px}
video{display:block;width:100%;max-height:70vh;background:#000;border-radius:16px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.5 ui-monospace,Consolas,monospace;background:var(--tint);padding:14px;border-radius:12px;max-height:52vh;overflow:auto}
details{margin:14px 0}summary{cursor:pointer;padding:12px 0;font-weight:650}code{overflow-wrap:anywhere;font-size:14px}
.fold{padding:4px 16px 14px}.fold>h3,.fold>.cost{margin-top:14px}.fold>summary small{font-weight:400}.fold h4{margin:14px 0 0;font-size:14px;color:var(--soft)}.fold>form{margin:14px 0}.idea{padding:14px 0;border-top:1px solid var(--line)}.part{margin:26px 0 10px}
table{width:100%;border-collapse:collapse}th,td{padding:10px 0;text-align:left;vertical-align:top;border-bottom:1px solid var(--line)}th{font-size:14px;font-weight:600;color:var(--soft)}td+td,th+th{padding-left:14px;font-variant-numeric:tabular-nums}tr:last-child td{border:0}
.decide{position:sticky;bottom:calc(66px + env(safe-area-inset-bottom));z-index:4;margin:16px 0;padding:12px;background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:0 8px 30px rgba(0,0,0,.18)}.decide .row{margin:0}.decide form:first-child{flex:1}.decide form:first-child button{width:100%}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:12px}.gallery.wide{grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}.gallery figure{margin:0;text-align:center;font-size:14px;color:var(--soft);text-transform:capitalize}.gallery img{width:100%;height:190px;object-fit:contain;background:var(--tint);border-radius:14px}.gallery.wide img{height:auto;aspect-ratio:16/9;object-fit:cover}
.short{display:grid;grid-template-columns:minmax(0,1fr);gap:16px}.short video,.short img{width:100%;max-width:210px;margin:auto;aspect-ratio:9/16;object-fit:cover;background:#000}
.comment{padding:10px 0;border-bottom:1px solid var(--line)}.comment p{margin:3px 0 0}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:16px}.facts b{font-size:24px;letter-spacing:-.02em}
.slot{display:grid;grid-template-columns:1.3fr 1fr 1.3fr;gap:8px;margin:0}.slot input,.slot select{padding:10px 8px}
.hero .y,.mark .y{fill:#fff}.thumb:has(.mark){background:var(--sun)}
.when{width:76px;white-space:nowrap;flex:none;font-weight:750;font-variant-numeric:tabular-nums}.bar{height:9px;border-radius:0 4px 4px 0;background:var(--blue);min-width:3px;margin:8px 0 6px}
meter{width:100%;height:12px}.foot{margin-top:48px;color:var(--soft);font-size:14px;text-align:center}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.road{padding:48px 26px 0;margin:4px 0 10px}.lane{position:relative;height:8px;border-radius:4px;background:var(--line)}.lane i{position:absolute;inset:0 auto 0 0;border-radius:4px;background:var(--green)}
.lane b{position:absolute;top:50%;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;background:var(--card);border:3px solid var(--line)}.lane .past{background:var(--green);border-color:var(--green)}.lane .now{background:var(--sun);border-color:var(--ink)}
.rick{position:absolute;bottom:10px;width:58px;margin-left:-29px;transition:left 1.6s ease-in-out}.rick svg{display:block;width:100%;height:auto;overflow:visible}
.road.go .rick svg{animation:bob .5s ease-in-out infinite alternate}.road.go .spin{animation:turn 1.1s linear infinite;transform-box:fill-box;transform-origin:center}.road.stop .rick{filter:grayscale(1)}
@keyframes bob{to{transform:translateY(-1.5px)}}@keyframes turn{to{transform:rotate(360deg)}}@media(prefers-color-scheme:dark){.rick svg{filter:drop-shadow(0 0 .6px #fff3c4) drop-shadow(0 0 .6px #fff3c4) drop-shadow(0 0 .6px #fff3c4)}}
.road ol{position:relative;list-style:none;margin:12px 0 0;padding:0;height:20px}.road li{position:absolute;transform:translateX(-50%);font-size:12px;color:var(--soft);white-space:nowrap}.road .now{color:var(--ink);font-weight:750}
.track{padding:16px 16px 10px}.nowline{font-size:19px;line-height:1.35;font-weight:680;letter-spacing:-.01em;margin:14px 0 6px;overflow-wrap:anywhere}.track details{margin:4px 0}
.stops{list-style:none;margin:0;padding:0}.stops li{position:relative;display:flex;gap:14px;padding:0 0 16px;color:var(--soft)}.stops li:not(:last-child)::before{content:"";position:absolute;left:8px;top:18px;bottom:-4px;width:2px;background:var(--line)}
.stops .dot{flex:none;width:18px;height:18px;margin-top:3px;border-radius:50%;border:3px solid var(--line);background:var(--card)}.stops .past .dot{background:var(--green);border-color:var(--green)}.stops .past::before{background:var(--green)!important}.stops .now .dot{background:var(--sun);border-color:var(--ink)}.stops .past b,.stops .now b{color:var(--ink)}
.tick{display:flex;align-items:center;color:var(--soft);font-size:14px;margin:6px 0}.tick[hidden]{display:none}
.say .offer{border:0;padding:0;margin:10px 0 0}.say{display:flex;gap:10px;margin:0 0 14px;max-width:min(560px,92%)}.say p{margin:0 0 3px;padding:10px 14px;border-radius:4px 16px 16px;background:var(--tint);white-space:pre-wrap;overflow-wrap:anywhere}.say .emblem{flex:none;margin-top:6px}
.say.me{display:block;margin-left:auto;width:fit-content;text-align:right}.say.me p{text-align:left;border-radius:16px 16px 4px;background:var(--sun);color:#17130c}.say.step p{padding:0;background:none;font-weight:600}.say.step{padding-left:14px;border-left:3px solid var(--green)}
.chips{display:flex;flex-wrap:wrap;gap:8px;align-items:end}.chips label{flex-basis:100%;margin:0 0 6px}.chat .chips button{margin:0;border-radius:99px;min-height:44px}.chat .chips{border-top:0;padding-top:4px}.chat label{margin-top:4px}.chat .emblem{align-self:flex-start}
.before{margin:0 0 14px;padding:14px 16px;border-radius:14px;border:1px solid var(--line)}.before h3{margin-top:14px}.before ul{margin:4px 0 0;padding-left:20px}.before li{margin:4px 0}.way{display:block;width:100%;text-align:left;margin:0 0 10px;font-weight:400}.way b,.way span,.way small{display:block}
.card>.idea:first-child{border:0;padding-top:0}
.stops.story p{margin:4px 0;color:var(--ink)}.stops.story .cause{color:var(--soft)}.stops.story details{margin:0}.stops.story summary{padding:6px 0;font-size:14px;color:var(--soft)}.stops.story ul{margin:0 0 8px;padding-left:20px}.stops.story>li>div{flex:1}.stops.story ul li{display:list-item;padding:0 0 4px}.stops.story ul li::before{display:none}.stops.story .head{display:flex;gap:10px;justify-content:space-between;align-items:flex-start}.stops.story a.chip{text-decoration:none}.stops.story .thumb{width:180px;max-width:100%;border-radius:10px;margin:6px 0}
.edit{flex:none;display:inline-flex;align-items:center;min-height:44px;margin:-10px 0;padding:0 4px 0 12px;font-weight:600;font-size:15px}.eyebrow{margin:36px 0 0;font-size:14px;font-weight:650;color:var(--soft)}h2.name{margin:2px 0 4px;font-size:26px;letter-spacing:-.025em}.tall textarea{field-sizing:content;min-height:3.4em}.nowbox{border-color:var(--ink)}.nowbox h2{margin:0}
.talk form{border-top:1px solid var(--line);padding-top:12px}.talk textarea{min-height:3.4em;margin:0}.talk form>button{margin-top:10px}button:disabled{opacity:.55;cursor:default}
.ais .ai{display:block;padding:14px 0;margin:0;border-bottom:1px solid var(--line);font-weight:400}.ais .ai:last-child{border:0}.ai b,.ai small{display:block}.cols{display:grid;gap:0 14px}
.log{list-style:none;margin:0 0 14px;padding:0}.log li{border-bottom:1px solid var(--line)}.log li:last-child{border:0}.log .head{padding:16px 0 6px;font-weight:700;border:0}.log a{display:flex;gap:10px;align-items:baseline;padding:11px 0;color:inherit;text-decoration:none}
.log time{flex:none;width:42px;font-size:13px;color:var(--soft);font-variant-numeric:tabular-nums}.log .dot{flex:none;width:10px;height:10px;border-radius:50%;background:var(--line)}.log .dot.ok{background:var(--green)}.log .dot.bad{background:var(--red)}.log .dot.now,.log .dot.switch{background:var(--sun);box-shadow:0 0 0 1px var(--ink)}
.log .what{flex:1;min-width:0;overflow-wrap:anywhere}.log b{font-weight:600}.log small{display:block}.log em{flex:none;font-style:normal;font-size:13px;font-weight:650}.log em.bad,.tally .bad{color:var(--red)}.tally{list-style:none;margin:0 0 8px;padding:0}.tally li{padding:3px 0}pre.full{max-height:none}
.stages>div{border-bottom:1px solid var(--line)}.stages>div:last-child{border:0}.stages details{margin:0}.stages summary,.stages .bare{display:flex;gap:12px;align-items:center;padding:13px 0;font-weight:400;list-style:none}.stages summary::-webkit-details-marker{display:none}.stages summary::after{content:"";flex:none;width:8px;height:8px;border:solid var(--soft);border-width:0 2px 2px 0;transform:rotate(45deg);margin:0 4px 4px 2px}.stages details[open]>summary::after{transform:rotate(225deg);margin-bottom:-4px}.stages .bare{padding-right:22px}
.stages .dot{flex:none;width:12px;height:12px;border-radius:50%;background:var(--line)}.stages .dot.ok{background:var(--green)}.stages .dot.bad{background:var(--red)}.stages .dot.now{background:var(--sun);box-shadow:0 0 0 1px var(--ink)}.stages .what{flex:1}.stages summary b,.stages .bare b{display:block;font-weight:650}.stages em{flex:none;max-width:38%;font-style:normal;font-size:14px;font-weight:650;text-align:right}.stages em small{display:block;font-weight:400;font-size:13px}.stages em .redo,.stages em small.redo{width:fit-content;margin:3px 0 0 auto;padding:1px 9px;border:1px solid var(--soft);border-radius:99px;color:var(--ink);font-weight:600}.stages h3{margin:14px 0 8px}.stages a.way,.stages form .way{margin:0 0 10px}.stages details[data-stage]{padding-bottom:4px}.fixscene h2{margin:0 0 10px}.fixscene video{width:100%;max-width:640px;border-radius:12px;background:#000}.fixscene .said img{width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:12px}.fixscene textarea{field-sizing:content;min-height:3.4em}[data-fix]{margin:6px 0 0}[data-fix].set>summary{color:var(--green)}.decide [data-total]{margin:0 0 8px}.stages em.bad{color:var(--red)}.stages em.ok{color:var(--green)}
.scenes{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(min(100%,210px),1fr));padding:4px 0 16px}.scene{margin:0}.scene img,.scene .blank{display:grid;place-items:center;width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:12px;background:var(--tint);color:var(--soft);font-size:14px}.scene p{margin:2px 0}.scene figcaption{margin-top:6px;font-size:15px}audio{display:block;width:100%;margin-top:8px}.card form>.way{margin:10px 0 0}.way.main small{color:inherit}
.said{display:grid;gap:8px;padding:14px 0;border-top:1px solid var(--line)}.stages .said img{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:12px;background:var(--tint)}.said p{margin:2px 0}@media(min-width:620px){.said:has(img){grid-template-columns:220px minmax(0,1fr);gap:16px}}.gate{max-width:420px;margin:7vh auto 0;padding:0 16px}.gate .hero{padding:34px 26px 66px}.gate form{margin-top:22px}
.shot img{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;border-radius:12px;margin-bottom:8px}.shot .said{font-size:14px;color:var(--soft);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}.check{display:flex;gap:8px;align-items:center;font-weight:600;margin:8px 0}.check input{width:auto}
.shot .plain{display:grid;place-items:center;aspect-ratio:16/9;border-radius:12px;margin-bottom:8px;background:var(--tint);color:var(--soft);font-size:14px}.shothead{display:flex;align-items:center;gap:8px;min-height:36px}.shothead .check{margin:0 0 0 auto;padding:6px 0;font-size:14px}.shot.good{border-color:var(--green)}.hidegood .shot.good:not(:has(details.swap[open])){display:none}[data-review][hidden]{display:none}[data-review]{align-items:center}
.swap .check{margin:4px 0;padding:4px 0}.swap>div{display:none;gap:8px;margin:0 0 10px 26px}.swap:has(input[value=find]:checked) .iffind,.swap:has(input[value=own]:checked) .ifown{display:grid}.swap input[type=file]{width:100%;font-size:14px}.swap input{margin:0}
@media(min-width:620px){.line,.new{grid-template-columns:120px minmax(0,1fr);gap:4px 16px}.line .who{padding-top:12px}.line p{padding-top:10px}.stage,.add summary{margin-left:136px}.ais .ai{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:0 24px;align-items:center}.ai select{grid-column:2;grid-row:1/span 3;margin:0}.ai b,.ai small{grid-column:1}.cols{grid-template-columns:repeat(3,minmax(0,1fr))}.grid{grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}.short{grid-template-columns:200px minmax(0,1fr)}.pick.three{grid-template-columns:repeat(3,minmax(0,1fr))}.flow a{font-size:15px;padding:16px 8px}.flow b{font-size:32px}.hero{padding:34px 34px 66px}}
@media(min-width:960px){body{padding-left:236px}.top,.tabs{display:none}.side{display:flex;flex-direction:column;position:fixed;left:0;top:0;bottom:0;width:236px;overflow:auto;padding:22px 14px;border-right:1px solid var(--line);background:var(--card)}
.side .brand{padding:0 12px 20px;font-size:20px;font-weight:750}.side hr{width:100%;border:0;border-top:1px solid var(--line);margin:12px 0}.side .make{background:var(--sun);color:#17130c;margin:6px 0;font-weight:700}.side a.make.on{background:var(--sun)}.side .make:hover{opacity:.88}.msg[role=status]{top:12px}main{padding:32px 36px 60px}.decide{bottom:16px}html{scroll-padding-top:20px}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
`;

const MAIN: [string, string, string][] = [["/", "Home", "home"], ["/projects", "Shows", "shows"], ["/new", "Create", "add"], ["/calendar", "Schedule", "calendar"], ["/results", "Results", "results"]];
const MORE: [string, string, string][] = [["/activity", "Activity", "activity"], ["/library", "Library", "library"], ["/rules", "Rule book", "library"], ["/ais", "AIs", "ais"], ["/settings", "Settings", "settings"]];
/** Menu items that hold more than one page, each a tab at the top of it. */
const SECTIONS: Record<string, [string, string][]> = {
  "/results": [["/results", "Results"], ["/comments", "YouTube replies"]],
  "/new": [["/new", "Create"], ["/topics", "Ideas"]],
  "/library": [["/library", "Everything"], ["/episodes", "Episodes"], ["/videos", "Explainers"]],
  "/settings": [["/settings", "Settings"], ["/subjects", "Subjects"], ["/channels", "YouTube channels"], ["/team", "Team"]],
};

/** The menus: tabs and a "More" sheet on phones, a side menu on wide screens. `path` marks the current section. */
export function masthead(path = ""): string {
  const on = (href: string) => (href === "/" ? path === "/" : (SECTIONS[href]?.map(([p]) => p) ?? [href]).some((p) => path === p || path.startsWith(`${p}/`)));
  const a = ([href, label, ic]: [string, string, string]) => `<a href="${href}"${on(href) ? ` class="on${href === "/new" ? " make" : ""}" aria-current="page"` : href === "/new" ? ' class="make"' : ""}>${icon(ic)}${label}</a>`;
  const brand = `<a class="brand" href="/">${emblem(34)}Autopilot</a>`;
  return `<header class="top">${brand}<details><summary>${icon("menu")}More</summary><div class="sheet"><nav>${MORE.map(a).join("")}</nav></div></details></header>
<nav class="side">${brand}${MAIN.map(a).join("")}<hr>${MORE.map(a).join("")}</nav><nav class="tabs">${MAIN.map(a).join("")}</nav>`;
}

/** The tabs of the section a page is in, if it has any. */
export function sectionTabs(path: string): string {
  const tabs = Object.values(SECTIONS).find((s) => s.some(([h]) => h === path));
  return tabs ? `<nav class="scroll" aria-label="In this section">${tabs.map(([h, l]) => `<a class="pill${h === path ? ' on" aria-current="page' : ""}" href="${h}">${l}</a>`).join("")}</nav>` : "";
}

export const CSP =
  "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; media-src 'self' https:; img-src 'self' https: data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'";
