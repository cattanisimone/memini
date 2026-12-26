// Render the local owner surface in isolation from the host dashboard.
(() => {
  "use strict";
  const css = `
:host{color-scheme:light;--bg:white;--side:#f9f9fa;--fg:#191a1d;--sub:#61656d;--border:#e4e6ea;--strong:#cfd3da;--soft:#f4f5f7;--hi:#ebecf0;--blue:#284acd;--fill:#395dd9;--wash:#eff4ff;--edge:#c9d6ff;--green:#087455;--amber:#966000;--purple:#7051b1;--red:#b63439;--gray:#929db4;--mono:'SFMono-Regular',Consolas,'Liberation Mono',monospace}

:host-context(.dark){color-scheme:dark;--bg:#151618;--side:#111214;--fg:#f0f0f3;--sub:#adb2bd;--border:#31343a;--strong:#464951;--soft:#202227;--hi:#2c2e34;--blue:#a6bcff;--fill:#88a5ff;--wash:#1b263f;--edge:#344a7d;--green:#65d5b3;--amber:#f7c369;--purple:#c3a6ff;--red:#ff8c8c;--gray:#778295}

*{box-sizing:border-box}

:host{display:block;margin:0;background:var(--bg);color:var(--fg);font:400 16px/1.45 -apple-system,BlinkMacSystemFont,"Inter","Segoe UI",Arial,sans-serif;font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}

button,input,select{font:inherit;color:inherit;background:none;border:0;padding:0;min-width:0}
button,select{cursor:pointer}
button{text-align:inherit}
button:disabled{cursor:default}

button:focus-visible,select:focus-visible,summary:focus-visible{outline:2px solid var(--blue);outline-offset:3px}

h1,h2,h3,p,pre{margin:0}
h1{font-size:29px;font-weight:650;letter-spacing:-.04em}
h2{font-size:24px;line-height:1.28;letter-spacing:-.035em;font-weight:630}
h3{font-size:17px;line-height:1.35;letter-spacing:-.02em;font-weight:620}
p{line-height:1.55}

code,pre,.mono,kbd{font-family:var(--mono)}
code{font-size:.91em}
b,strong{font-weight:600}
.i{width:18px;height:18px;flex-shrink:0;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round;vertical-align:middle}

.flex,.between,.btn,.navitem,.tabs button,.badge,.theme button,.find,.ico,.link,.drop,.legend>span{display:flex;align-items:center;gap:8px}
.wrap{flex-wrap:wrap}
.between{justify-content:space-between}
.grow{flex:1;min-width:0}
.dim,.meta,.cap,.hint{color:var(--sub)}
.meta{font-size:14px}
.hint{font-size:13px}
.cap{font:500 12px/1.5 var(--mono);letter-spacing:.065em;text-transform:uppercase}
.green{color:var(--green)}
.amber{color:var(--amber)}
.blue{color:var(--blue)}
.red{color:var(--red)}
.strong{font-weight:600}
.num{font-family:var(--mono);font-size:13px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.gap{gap:14px}
.mt{margin-top:16px}
.small{font-size:14px}
.subline{margin-top:6px;color:var(--sub);font-size:15px;max-width:73ch}

.btn,.drop{border:1px solid var(--strong);border-radius:7px;min-height:36px;font-size:14px;font-weight:500;justify-content:center;line-height:1.35;flex-shrink:0;background:var(--bg);padding:7px 12px}

.btn:hover,.theme button:hover,.icon:hover,.drop:hover,.entry:hover{background:var(--soft)}
.btn .i,.drop .i,.link .i{width:16px;height:16px}
.icon{display:inline-grid;place-items:center;padding:7px;border-radius:6px;color:var(--sub)}
.primary{background:var(--blue);border-color:transparent;color:var(--bg);font-weight:600}
.primary:hover{background:color-mix(in srgb,var(--blue) 80%,var(--fg))}
.danger{color:white;background:#ad3035;border-color:#ad3035}
.danger:hover{background:#87232a}

.drop{position:relative;padding:0;min-height:0}
.drop select{appearance:none;display:block;width:100%;height:34px;padding:0 31px 0 11px;background:transparent;outline-offset:1px;border-radius:6px}
.drop option{background:var(--bg)}
.drop .i{position:absolute;right:9px;pointer-events:none;color:var(--sub)}
.link{font-weight:550;color:var(--blue);font-size:14px}
.link:hover{text-decoration:underline}

.top{padding:23px 0 13px}
.top .btn{gap:9px}
.top h1{line-height:1.3}
.tabs{display:flex;align-items:stretch;gap:26px;border-bottom:1px solid var(--border);position:relative}
.tabs button{padding:11px 1px 13px;border-bottom:2px solid transparent;color:var(--sub);font-size:15px;margin-bottom:-1px;font-weight:500}
.tabs button:hover{color:var(--fg)}
.tabs button[aria-pressed=true]{color:var(--fg);border-color:var(--blue);font-weight:600}
.count{min-width:21px;text-align:center;padding:1px 5px;background:var(--soft);color:var(--sub);font-size:12px;border-radius:5px}
.tabs [aria-pressed=true] .count{background:var(--wash);color:var(--blue)}
.count.pending{color:var(--amber);background:color-mix(in srgb,var(--amber) 11%,var(--bg))}

.dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:currentColor;flex-shrink:0}
.badge{gap:6px;font-size:13px;letter-spacing:0;font-weight:530;white-space:nowrap;border-radius:5px;padding:3px 8px;background:color-mix(in srgb,currentColor 8%,transparent)}
.badge .i{width:14px;height:14px}

.board{display:grid;grid-template-columns:clamp(282px,29%,386px) minmax(0,1fr);min-height:calc(100dvh - 124px)}

.list{padding:21px 16px 25px 0;border-right:1px solid var(--border)}
.find{color:var(--sub);border:1px solid var(--strong);border-radius:7px;padding:9px 10px;font-size:14px}
.find:focus-within{border-color:var(--blue)}
.find input{outline:none;width:100%;color:var(--fg);font-size:15px}
.find input::placeholder{color:var(--sub)}
kbd{font-size:12px;line-height:18px;min-width:19px;text-align:center;border:1px solid var(--border);border-radius:4px;padding-inline:4px}

.listcap{padding:22px 4px 10px}
.entry{display:flex;align-items:flex-start;gap:11px;text-align:left;width:100%;padding:15px 11px;border:1px solid transparent;position:relative;border-radius:8px;margin-bottom:4px}
.entry[aria-current]{border-color:var(--edge);background:var(--wash)}
.entry[aria-current] strong{color:var(--blue)}
.entry strong{font-size:15.5px;letter-spacing:-.015em}
.entry .hint{display:block;margin:4px 0 0;line-height:1.4;font-size:14px}
.entry small{font-size:12px;display:flex;gap:5px;align-items:center;font-weight:550;margin-top:7px}
.entry small .i{height:13px;width:13px}
.ico{justify-content:center;flex:none;width:35px;height:35px;border-radius:8px;background:color-mix(in srgb,currentColor 9%,transparent)}
.ico .i{width:20px;height:20px}

.detail{min-width:0;padding:24px 0 38px clamp(20px,2.6vw,46px)}
.detail>.between{align-items:flex-start}
.detail .ico{width:45px;height:45px;border-radius:11px}
.detail .ico .i{width:25px;height:25px}
.summary{color:var(--sub);font-size:16px;margin-top:12px}
.slug{font-weight:600}
.promo{background:var(--wash);border:1px solid var(--edge);border-radius:9px;padding:16px 17px;gap:16px;margin-top:21px}
.promo h3{font-size:16px;color:var(--blue);font-weight:620;letter-spacing:-.01em}
.promo p{font-size:14px;line-height:1.48;margin-top:4px}
.promo>.i{color:var(--blue);align-self:flex-start;margin-top:1px;width:22px;height:22px}
.promo .btn{font-size:14px}
.block{margin-top:27px}
.section-title{padding-bottom:10px;border-bottom:1px solid var(--border);gap:10px}
.section-title .drop{border-color:var(--border)}
.section-title .drop select{height:30px;font-size:13px}

.outcomes{display:grid;grid-template-columns:1.15fr 1.4fr 1.1fr 1fr;margin:18px 0 16px}
.metric+.metric{border-left:1px solid var(--border);padding-left:clamp(14px,2.2vw,40px)}
.metric b{font-size:27px;font-weight:550;letter-spacing:-.035em;line-height:1.3}
.metric .meta{gap:6px;margin-bottom:5px}
.metric .hint{margin-left:7px}
.unit{display:inline-block;width:9px;height:9px;border-radius:2px;flex-shrink:0}
.ribbon{display:flex;gap:3px;width:100%;height:26px;margin:0 0 11px}
.ribbon i{flex:1;min-width:0;border-radius:2.5px}
.measure{display:grid;grid-template-columns:120px minmax(55px,1fr) 64px 93px;align-items:center;gap:12px;font-size:14px;margin:14px 0}
.measure span:nth-last-child(-n+2){text-align:right}
.measure.head{color:var(--sub);font-size:13px}
.track{height:10px;background:var(--soft);border-radius:3px;overflow:hidden}
.track div{height:100%;border-radius:3px;background:var(--gray)}
.legend{font-size:14px;display:flex;gap:12px 20px;flex-wrap:wrap;color:var(--sub)}
.instructions{margin-top:23px}

details{border-bottom:1px solid var(--border);font-size:14px}
summary{cursor:pointer;list-style:none;padding:14px 0;font-weight:550;display:flex;gap:8px;align-items:center;justify-content:space-between}
summary::-webkit-details-marker{display:none}
summary::after{content:'+';font-size:19px;font-weight:400;color:var(--sub)}
details[open] summary::after{content:'−'}
details p,details .copy{margin:0 0 14px;line-height:1.55;color:var(--sub)}
.quiet{padding:17px 18px;font-size:14px;line-height:1.6;border:1px solid var(--border);background:var(--side);border-radius:7px;color:var(--sub)}
.quiet strong{color:var(--fg)}

.page{padding:26px 0 50px;max-width:1240px;margin:auto}
.page>header{margin-bottom:25px}
.split{display:grid;grid-template-columns:1.6fr 1fr;gap:clamp(22px,3vw,48px)}
.split>*{min-width:0}
.split aside{border-left:1px solid var(--border);padding-left:24px}
.diff,pre{font:14px/1.6 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--border);border-radius:8px;overflow:hidden}
.diff div{padding:7px 12px 7px 35px;position:relative}
.diff div:before{content:attr(data-sign);position:absolute;left:13px}
.add{background:color-mix(in srgb,var(--green) 8%,var(--bg));color:var(--green)}
.del{background:color-mix(in srgb,var(--red) 8%,var(--bg));color:var(--red)}
.diff .context{color:var(--sub)}
.diff .file{padding:9px 12px;background:var(--soft);font-size:13px;border-bottom:1px solid var(--border)}
.evidence{padding:14px 0;border-bottom:1px solid var(--border);font-size:14px}
.evidence .hint{margin-top:5px}

.actions{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:22px}
.actions .btn{min-height:40px}
.cardline{padding:16px 0;border-bottom:1px solid var(--border)}
.cardline .i{flex:none}
.scaffold{display:grid;grid-template-columns:minmax(255px,.86fr) minmax(0,2fr);gap:36px}
.runrow{align-items:flex-start;display:flex;gap:12px;width:100%;padding:14px 11px;border:1px solid transparent;margin-bottom:5px;border-radius:8px}
.runrow[aria-current]{background:var(--wash);border-color:var(--edge)}
.runrow:hover{background:var(--soft)}
.runrow .i{margin-top:2px}
.runrow time{font-weight:600;font-size:14px}
.flow{border-left:1px solid var(--strong);margin:20px 0 0 10px}
.step{position:relative;padding:0 0 22px 25px}
.step:last-child{padding-bottom:0}
.step>.i{position:absolute;left:-11px;top:-1px;height:22px;width:22px;background:var(--bg)}
.step p{margin:4px 0 0;font-size:14px;color:var(--sub)}
.target{display:grid;grid-template-columns:1.3fr 1fr .95fr 1.85fr;align-items:center;gap:15px;padding:20px 0;border-bottom:1px solid var(--border)}
.target.head{padding:12px 0;color:var(--sub);font-size:13px}
.target p{font-size:14px;color:var(--sub)}
.target .badge{justify-self:start}

dialog{background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:14px;padding:0;width:min(600px,94vw);max-height:92dvh;box-shadow:0 24px 88px #0212382b}
dialog::backdrop{background:#07112b55}
dialog header{padding:17px 22px;border-bottom:1px solid var(--border);position:sticky;z-index:1;top:0;background:var(--bg)}
dialog h2{font-size:20px}
.modalbody{padding:21px 24px 25px}
pre{padding:13px;background:var(--side);font-size:13px}

.mobile,.back{display:none}
@media(max-width:1100px){.board{grid-template-columns:250px minmax(0,1fr)}
.entry{gap:8px;padding:12px 8px}
.list{padding-right:10px}
.entry .hint{font-size:13px}
.entry .ico{width:29px;height:29px}
.entry .ico .i{width:17px;height:17px}
.metric .meta{font-size:13px}
.promo{flex-wrap:wrap;gap:10px}
.promo>.i{display:none}
.promo .grow{min-width:250px}
.promo .btn{padding:6px 9px}
.measure{grid-template-columns:94px minmax(54px,1fr) 55px 69px;gap:8px}
.metric .hint{display:block;margin-left:0}
.measure.head,.measure{font-size:13px}
.split{grid-template-columns:minmax(0,1.35fr) minmax(0,1fr)}
}

@media(max-width:950px){.mobile{display:inline-flex}
.top{padding:16px 0 10px}
.split{display:block}
.split aside{border:0;padding:0;margin-top:23px}
.target{grid-template-columns:1fr .7fr 1fr}
.target p{grid-column:1/-1}
.target.head span:last-child{display:none}
}

@media(max-width:780px){.board,.scaffold{display:block}
.board .detail,.board.open .list{display:none}
.board.open .detail{display:block}
.list{border:0;padding-right:0}
.detail{padding:16px 0 35px}
.back{display:inline-flex;margin-bottom:18px}
.tabs{gap:18px}
.tabs button{font-size:14px;white-space:nowrap}
.entry .ico{width:36px;height:36px}
.entry .ico .i{width:21px;height:21px}
.entry .hint{font-size:14px}
.runlist{display:flex;overflow:auto;gap:8px;margin-bottom:16px}
.runrow{min-width:200px;border-color:var(--border)}
.page{padding-top:20px}
.entry{padding:13px}
.scaffold>.runlist{scroll-snap-type:x proximity}
.runrow{scroll-snap-align:start}
.schedule{display:none}
.promo{flex-wrap:nowrap}
.promo .grow{min-width:0}
.metric .hint{display:inline-block}
.ribbon{gap:2px}
}

@media(max-width:570px){main{padding:0 14px}
.top h1{font-size:24px}
.top .btn{padding:7px 9px}
.top .flex{gap:5px}
.top .icon{padding:3px}
.drop .i{right:6px}
.top .btn .mode-label,.opt{display:none}
.tabs{justify-content:space-between;gap:4px}
.tabs button{font-size:13px;gap:4px;padding:9px 0 11px}
.count{padding:0 3px;min-width:15px;font-size:11px}
.detail .ico{display:none}
.detail h2,.page h2{font-size:21px}
.detail .btn{padding:6px 9px}
.summary{font-size:15px}
.promo{flex-wrap:wrap;padding:14px}
.promo .grow{min-width:100%}
.metric .hint{display:none}
.outcomes{grid-template-columns:1fr 1.15fr 1fr 1fr}
.metric .meta{font-size:12px;gap:4px}
.metric+.metric{padding-left:8px}
.metric b{font-size:23px}
.metric .unit{width:7px;height:7px}
.block{margin-top:22px}
.section-title h3{font-size:16px}
.section-title .drop{max-width:146px}
.measure{grid-template-columns:85px 1fr 44px 59px;gap:5px;font-size:12.5px}
.measure.head{font-size:12px}
.target{grid-template-columns:1fr 1fr;padding:16px 0;gap:8px}
.target.head{display:none}
.target .version{order:1;grid-column:1/-1}
.target p{order:2}
.target .badge{justify-self:end}
.btn{min-height:38px}
.modalbody{padding:16px}
.diff{font-size:13px}
.subline{font-size:14px}
.page>header{align-items:flex-start}
.top .icon .i{height:21px;width:21px}
.badge{font-size:12px}
.actions .btn{flex-grow:1}
.cap{font-size:11px}
.detail .btn .i{width:15px;height:15px}
}

@media(max-width:383px){.tabs button{font-size:12px}
.tabs .count:not(.pending),.btn .mobilehide{display:none}
.top .btn{gap:5px;font-size:13px}
.top h1{font-size:22px}
.metric .meta{display:block}
.unit{margin-right:3px}
.detail .between h2{font-size:19px}
.badge{padding-inline:5px}
}

.shortlabel{display:none}
@media (max-width:1180px){.widelabel{display:none}
.shortlabel{display:inline}
}
@media(max-width:570px){.metric .meta{gap:4px}
}
@media(max-width:365px){.metric .meta{font-size:11.5px}
.tabs{gap:2px}
.tabs button{font-size:11.8px}
}
.metric .meta{line-height:1.45}


:host{overflow-wrap:anywhere; min-width:0}

:host([dark]){color-scheme:dark;color-scheme:dark;--bg:#151618;--side:#111214;--fg:#f0f0f3;--sub:#adb2bd;--border:#31343a;--strong:#464951;--soft:#202227;--hi:#2c2e34;--blue:#a6bcff;--fill:#88a5ff;--wash:#1b263f;--edge:#344a7d;--green:#65d5b3;--amber:#f7c369;--purple:#c3a6ff;--red:#ff8c8c;--gray:#778295}

.entry .hint{display:-webkit-box;overflow:hidden;-webkit-line-clamp:2;-webkit-box-orient:vertical}

.outcomes{row-gap:12px}
.metric:nth-child(5){border-left:0;padding:0}

:host .ribbon{height:18px}
.target .badge,.runrow .badge{white-space:normal}

.runrow .between{flex-wrap:wrap}
.metric .meta{min-height:2em}

@media(max-width:600px){.top{gap:4px}
.top .flex{gap:5px}
.tabs{gap:4px;flex-wrap:wrap}
.metric .meta{flex-wrap:wrap}
.detail .btn{font-size:13px}
.measure .num{font-size:12px}
}

`;
  const icons = {
    skills: "M4 4h6v6H4zM4 14h6v6H4zM14 14h6v6h-6zM17 2v9M12.5 6.5h9",
    menu: "M3 6h18M3 12h18M3 18h18",
    panel: "M4 4h16v16H4zM10 4v16",
    search: "M17 17l4 4M18 10.5A7.5 7.5 0 1 1 3 10.5a7.5 7.5 0 1 1 15 0",
    sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M19 5l-1 1M6 18l-1 1M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
    moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z",
    down: "M6 9l6 6 6-6",
    lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 15v2",
    settings:
      "M4 7h8m4 0h4M4 17h3m4 0h9M16 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M11 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    workflow: "M3 4h7v7H3zM14 13h7v7h-7zM6.5 11v4.5a1 1 0 0 0 1 1H14M14 6h6M17 3v6",
    release:
      "M6 4v16M6 14c0-6 12 0 12-7M8 4a2 2 0 1 1-4 0 2 2 0 1 1 4 0M8 20a2 2 0 1 1-4 0 2 2 0 1 1 4 0M20 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    compare: "M6 3v18m0-16h10l-3-3m0 6 3-3M18 12v9m0-3H9l3 3m0-6-3 3",
    trace: "M4 10V4h6M14 4h6v6M20 14v6h-6M10 20H4v-6M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
    tools: "M4 6l8-4 8 4-8 4zM4 6v11l8 5 8-5V6M12 10v12M8 4l8 4v4",
    code: "M8 6l-6 6 6 6m8-12 6 6-6 6M14 4l-4 16",
    spark:
      "M10 3c1.4 7 2 8 9 9-7 1-7.6 2-9 9-1.4-7-2-8-9-9 7-1 7.6-2 9-9zM19 2v5m-2.5-2.5h5m-2 12v4m-2-2h4",
    check: "M5 12l4 4 10-10",
    ok: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
    x: "M5 5l14 14M5 19 19 5",
    clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
    back: "M15 6l-6 6 6 6",
    reset: "M4 10a8 8 0 1 1 1 7M4 4v6h6",
    git: "M5 4h5v5H5zM15 15h5v5h-5zM7 9v8h8M10 6h7v9",
    pc: "M3 4h18v13H3zM8 21h8m-4-4v4",
    cloud: "M7 18a4.5 4.5 0 0 1-1-9 6.5 6.5 0 0 1 12-.2A4.6 4.6 0 0 1 18 18H7z",
    minus: "M5 12h14",
    stop: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9l6 6m-6 0 6-6",
  };
  const ic = (k, cl = "") =>
    `<svg class="i ${cl}" viewBox="0 0 24 24" aria-hidden="true">${icons[k].startsWith("<") ? icons[k] : '<path d="' + icons[k] + '"/>'}</svg>`;
  const btn = (a, t, c = "btn", i = "") =>
    `<button class="${c}" data-a="${a}">${i ? ic(i) : ""}${t}</button>`;
  const ib = (a, t, i, cl = "") =>
    `<button class="icon ${cl}" data-a="${a}" aria-label="${t}" title="${t}">${ic(i)}</button>`;
  const badge = (t, c = "green", i = "") =>
    `<span class="badge ${c}">${i ? ic(i) : '<i class="dot"></i>'}${t}</span>`;
  const drop = (name, labels, idx, aria, cls = "") =>
    `<label class="drop ${cls}"><select data-kind="${name}" aria-label="${aria}">${labels.map((v, i) => `<option value="${i}" ${i === idx ? "selected" : ""}>${v}</option>`).join("")}</select>${ic("down")}</label>`;
  const h = (s, a = "") => `<div class="section-title between wrap"><h3>${s}</h3>${a}</div>`;

  const escape = (s) =>
    String(s ?? "").replace(
      /[<>&"']/g,
      (ch) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" })[ch],
    );
  const labels = {
    off: "Disattivato",
    observe: "Osserva",
    review: "Revisione",
    auto: "Auto",
    ready: "Pronta",
    approved: "Approvata",
    rejected: "Rifiutata",
    unchanged: "Invariata",
    withdraw: "Ritiro di sicurezza",
    insufficient: "Dati insufficienti",
    failed: "Test falliti",
    recheck: "Da riconfermare",
    create: "Nuova skill",
    retire: "Ritiro",
    improve: "Miglioramento",
    simplify: "Semplificazione",
    verified: "File verificati",
    enabled: "Abilitato",
    disabled: "Disabilitato",
    unavailable: "Verifica non riuscita",
    unobserved: "Non rilevato",
    reported: "Dichiarato",
    expired: "Settimana conclusa",
    changed: "Pacchetto o versione cambiati",
    paused: "Rilascio sospeso",
    protected: "Skill protetta",
  };
  const fmt = (x) =>
    labels[x] instanceof Function ? "—" : escape(Object.hasOwn(labels, x) ? labels[x] : x);
  const stamp = (x) =>
    x && !isNaN(Date.parse(x))
      ? escape(new Date(x).toLocaleString("it-IT", { dateStyle: "medium", timeStyle: "short" }))
      : "—";
  const pct = (x) => Math.round(x * 100) + "%";
  const total = (a) => a.reduce((a, b) => a + b, 0);
  const kpi = {
    first_pass: "Al primo colpo",
    corrected: "Correzioni",
    failed: "Fallimenti",
    missed: "Mancate",
    false_trigger: "Improprie",
    unknown: "Ignote",
  };
  function outcome(r) {
    if (r.delivery?.published) return badge("Pubblicata", "green", "check");
    if (r.blocked) return badge(fmt(r.blocked), "dim", "lock");
    if (r.status === "review") return badge("Da rivedere", "amber", "clock");
    return badge(
      r.status === "observe" ? "Nessuna pubblicazione" : fmt(r.status),
      r.status === "failed" ? "red" : "dim",
      "clock",
    );
  }
  function stats(r) {
    if (!r?.scores) return '<p class="quiet mt">Nessun confronto disponibile per questa versione.</p>';
    const names = { without: "Senza skill", current: "Attuale", candidate: "Proposta" };
    const rows = ["without", "current", "candidate"].filter((k) => r.scores[k]);
    const table = rows
      .map((k, i) => {
        const results = r.scores[k],
          vals = r.tokens?.[k];
        const median =
          vals?.length === 3 && vals.every(Number.isFinite)
            ? [...vals].sort((a, b) => a - b)[1].toLocaleString("it-IT")
            : "—";
        return `<div class="measure"><span>${names[k]}</span><div class="track"><div style="width:${pct(total(results) / 30)};background:${{ without: "var(--gray)", current: "var(--fill)", candidate: "var(--green)" }[k]}"></div></div><span>${total(results)}/30</span><span class="num">${median}</span></div>`;
      })
      .join("");
    const rowsTest = [0, 1, 2]
      .map(
        (j) =>
          `<p>Prova ${j + 1} · ${rows.map((k) => names[k] + " " + Number(r.scores[k][j]) + "/10").join(" · ")}</p>`,
      )
      .join("");
    return `<div class="measure head"><span>Variante</span><span>Risposte corrette</span><span>Totale</span><span>Token¹</span></div>${table}
 <div class="hint">¹ Mediana per prova. Sei casi pertinenti e quattro fuori ambito, ripetuti tre volte.</div>
 <details><summary>Metodo e risultati · ${Number(r.violations)} violazioni</summary>${rowsTest}<p>${saving(r)} I test simulati misurano il comportamento prima del rilascio. Gli esiti d’uso richiedono osservazioni separate.</p></details>`;
  }
  function saving(r) {
    return Number.isFinite(r.token_saving)
      ? "Variazione mediana dei token " +
          (r.token_saving < 0 ? "+" : r.token_saving > 0 ? "−" : "") +
          pct(Math.abs(r.token_saving)) +
          "."
      : "Consumo di token non disponibile.";
  }
  function counts(usage, client) {
    const data = Object.entries(usage)
      .filter(([n]) => !client || client === n)
      .map(([, u]) => u);
    return Object.keys(kpi).map((k) => total(data.map((v) => Number(v[k] || 0))));
  }
  function glyph(i) {
    const icon = `<span class="ico" style="color:var(--${["blue", "green", "purple", "amber"][i % 4]})">${ic(["workflow", "release", "trace", "compare"][i % 4])}</span>`;
    return icon;
  }
  const tabs = ["Catalogo", "Revisione", "Esecuzioni", "Distribuzione"];
  const modeText = {
    auto: "Pubblica solo procedure preapprovate che superano le prove. Testi liberi e ritiri richiedono revisione.",
    review: "Tutte le modifiche passano dalla revisione.",
    observe: "Verifica gli episodi senza eseguire i test né pubblicare.",
    off: "Il worker salta le esecuzioni. Il calendario rimane configurato.",
  };

  class SkillsView extends HTMLElement {
    constructor() {
      super();
      this.root = this.attachShadow({ mode: "open" });
      this.tab = 0;
      this.idx = 0;
      this.run = 0;
      this.query = "";
      this.client = 0;
      this.open = false;
      this.notice = "";
      this.error = "";
      this.busy = false;
      this.root.addEventListener("click", (e) => {
        const target = e.target.closest("button[data-a]");
        if (target) this.act(target.dataset.a);
      });
      this.root.addEventListener("input", (e) => {
        if (e.target.id === "query") {
          this.query = e.target.value;
          this.$("#items").innerHTML = this.items();
        }
      });
      this.root.addEventListener("change", (e) => {
        const k = e.target.dataset.kind,
          i = Number(e.target.value);
        if (k === "client") {
          this.client = i;
          this.$("#usage").innerHTML = this.usage();
          this.$("[data-kind=client]").focus({ preventScroll: true });
        }
        if (k === "mode") this.$("#explain").textContent = modeText[this.data.modes[i]];
      });
      this.root.addEventListener("keydown", (e) => {
        e.stopPropagation();
        if (
          this.tab ||
          this.$("dialog[open]") ||
          e.ctrlKey ||
          e.altKey ||
          e.metaKey ||
          e.target.matches("select")
        )
          return;
        const indexes = this.list();
        if (e.target.id === "query") {
          if (e.key === "Enter" && indexes.length) this.act("skill" + indexes[0]);
          return;
        }
        if (e.key === "/" && this.$("#query")?.offsetWidth) {
          e.preventDefault();
          this.$("#query").focus();
        }
        if (["j", "k"].includes(e.key) && indexes.length) {
          let i = indexes.indexOf(this.idx);
          this.act(
            "skill" +
              indexes[
                Math.max(0, Math.min(indexes.length - 1, i < 0 ? 0 : i + (e.key === "j" ? 1 : -1)))
              ],
          );
        }
      });
    }
    $(q) {
      return this.root.querySelector(q);
    }
    connectedCallback() {
      this.toggleAttribute("dark", document.documentElement.classList.contains("dark"));
      if(this.root.childElementCount) return;
      if (!this.data && !this.busy) this.request({ action: "read" });
      else this.render();
    }
    async request(payload) {
      if (this.busy) return;
      this.busy = true;
      this.error = "";
      this.notice = "";
      this.render();
      try {
        const res = await fetch("/api/skills", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Brain-Review": "1" },
          body: JSON.stringify(payload),
          signal: AbortSignal.timeout(20000),
        });
        if (!res.ok)
          throw Error(
            {
              403: "Accesso riservato ai dispositivi del proprietario.",
              409: "Dati cambiati o non validi. Aggiorna prima di riprovare.",
              423: "Worker occupato. Riprova tra poco.",
            }[res.status] || "Dati non disponibili. Verifica lo stato del worker.",
          );
        const next = await res.json();
        const name = this.data?.catalog?.[this.idx]?.name;
        this.data = next;
        this.idx = Math.max(0, next.catalog?.findIndex((x) => x.name === name) ?? 0);
        this.run = 0;
        this.client = 0;
        this.notice =
          {
            approve: "Approvata. La pubblicazione è un passaggio separato.",
            reject: "Proposta rifiutata. Il catalogo resta invariato.",
            publish:
              "Pubblicazione richiesta. Aggiorna per controllare la ricevuta e poi la distribuzione.",
            settings: "Preferenze salvate per i prossimi cicli.",
          }[payload.action] || "";
      } catch (e) {
        this.error =
          e.name === "Error"
            ? e.message
            : "Connessione interrotta. Aggiorna per verificare lo stato prima di riprovare.";
        this.data = null;
      } finally {
        this.busy = false;
        this.render();
      }
    }
    get pending() {
      return this.data.runs.find((r) => r.week === this.data.week && r.status === "review");
    }
    get review() {
      return this.data.runs.find(
        (r) => r.week === this.data.week && ["review", "rejected", "approved"].includes(r.status),
      );
    }
    render() {
      const d = this.data;
      let markup = `<header class="between top wrap"><h1>Skills</h1><div class="flex gap wrap">${d?.configured ? `<span class="meta schedule">${escape(d.schedule)}</span><button class="btn" data-a="settings">${ic("settings")}<span class="mode-label">Extractor ·</span><strong>${fmt(d.mode)}</strong></button>` : ""}${this.busy ? "" : ib("reload", "Aggiorna", "reset")}</div></header>`;
      if (this.error) markup += `<p role="alert" class="quiet red">${escape(this.error)}</p>`;
      else if (this.busy) markup += '<p class="quiet" role="status">Aggiornamento in corso…</p>';
      else if (!d?.configured)
        markup += '<p class="quiet">Skill Extractor non configurato su questo host.</p>';
      else {
        markup += `<nav class="tabs" aria-label="Skills">${tabs.map((t, i) => `<button data-a="tab${i}" aria-pressed="${this.tab === i}">${t}${i === 0 ? '<span class="count">' + d.catalog.length + "</span>" : i === 1 && this.pending ? '<span class="count pending">1</span>' : ""}</button>`).join("")}</nav>${this.notice ? '<p role="status" class="quiet mt">' + escape(this.notice) + "</p>" : ""}`;
        markup += [
          () => this.catalog(),
          () => this.reviewPage(),
          () => this.history(),
          () => this.delivery(),
        ][this.tab]();
      }
      this.toggleAttribute("dark", document.documentElement.classList.contains("dark"));
      this.root.innerHTML = `<style>${css}</style>${markup}<dialog aria-labelledby="sk-heading"></dialog>`;
      if (this.$("#query")) this.$("#query").value = this.query;
      if (this.tab === 2)
        this.$(".runrow[aria-current]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    list() {
      return this.data.catalog
        .map((_, i) => i)
        .filter((i) => {
          let s = this.data.catalog[i];
          return (s.name + " " + description(s)).toLowerCase().includes(this.query.toLowerCase().trim());
        });
    }
    items() {
      return (
        this.list()
          .map((i) => {
            const s = this.data.catalog[i];
            return `<button class="entry" data-a="skill${i}" ${i === this.idx ? 'aria-current="true"' : ""}>${glyph(i)}<span class="grow"><strong>${escape(s.name)}</strong><span class="hint">${escape(description(s))}</span>${s.protected ? '<small class="dim">' + ic("lock") + "Protetta</small>" : ""}${this.pending?.name === s.name ? '<small class="amber">Da rivedere</small>' : ""}</span></button>`;
          })
          .join("") || '<p class="quiet">Nessuna skill trovata.</p>'
      );
    }
    catalog() {
      const d = this.data,
        s = d.catalog[this.idx];
      return `<div class="board ${this.open ? "open" : ""}"><aside class="list"><label class="find">${ic("search")}<input type="search" id="query" placeholder="Cerca una skill" aria-label="Cerca una skill" autocomplete="off"><kbd>/</kbd></label><div class="between listcap"><span class="cap">Catalogo locale</span><span class="num dim">${version(d.version)}</span></div><div id="items">${this.items()}</div>
 <div class="cardline between hint">${btn("tab3", "Distribuzione", "link", "git")}<span><kbd>J</kbd> <kbd>K</kbd> Scorri</span></div></aside>
 <article class="detail">${btn("back", "Catalogo", "link back", "back")}${s ? this.detail(s) : '<p class="quiet">Il catalogo è vuoto.</p>'}</article></div>`;
    }
    detail(s) {
      let proposal = this.review?.name === s.name ? this.review : null;
      let tested = proposal?.scores
        ? proposal
        : this.data.runs.find((r) => r.name === s.name && r.scores && r.matches);
      return `<div class="between gap wrap"><div class="flex gap">${glyph(this.idx)}<div><div class="flex wrap"><h2>${escape(s.name)}</h2>${badge("In catalogo")}</div><div class="hint">${s.protected ? "Manuale · Protetta" : "SKILL.md · " + version(this.data.version)}</div></div></div>${btn("source", "SKILL.md", "btn", "code")}</div>
 <p class="summary">${escape(description(s))}</p>
 ${proposal ? `<div class="flex promo">${ic("spark")}<div class="grow"><h3>${fmt(proposal.operation)} · ${statusText(proposal)}</h3><p>${saving(proposal)}</p></div>${btn("tab1", this.pending ? "Esamina proposta" : "Vedi decisione", "btn primary")}</div>` : s.protected ? '<div class="quiet mt">Skill protetta. Gli aggiornamenti richiedono una modifica manuale al catalogo.</div>' : ""}
 <section id="usage" class="block">${this.usage()}</section>
 <section class="block">${h("Test comparativi", tested ? btn("week" + this.data.runs.indexOf(tested), escape(tested.week), "link", "clock") : "")}${stats(tested)}</section>
 <div class="block">${h("Distribuzione del plugin", btn("tab3", "Dettagli", "link"))}<div class="legend mt">${this.data.clients.map((x) => `<span>${ic("pc")}${escape(x.name)} · ${version(x.version)} · ${fmt(x.result)}</span>`).join("") || "Nessuna verifica ricevuta."}</div></div>`;
    }
    usage() {
      const usage = this.data.catalog[this.idx].usage;
      const clients = ["Tutti i client", ...Object.keys(usage).sort()];
      const head = h(
        "Esiti d’uso",
        clients.length > 1 ? drop("client", clients.map(escape), this.client, "Filtra per client") : "",
      );
      const values = counts(usage, this.client ? clients[this.client] : null),
        n = total(values);
      if (!n)
        return (
          head +
          '<div class="quiet mt"><strong>Nessun dato d’uso disponibile.</strong><br>Occorrono osservazioni associate a questa versione della skill. L’assenza di dati non indica zero utilizzi.</div>'
        );
      const colors = ["var(--fill)", "#e3a442", "#d76165", "var(--purple)", "var(--red)", "var(--gray)"];
      const bars = values
        .map((v, i) => (v ? `<i style="flex:${Number(v)};background:${colors[i]}"></i>` : ""))
        .join("");
      const metrics = values
        .map((v, i) =>
          !v && i > 2
            ? ""
            : `<div class="metric"><div class="meta flex"><i class="unit" style="background:${colors[i]}"></i>${Object.values(kpi)[i]}</div><b>${v}</b><span class="hint">${pct(v / n)}</span></div>`,
        )
        .join("");
      return (
        head +
        `<div class="outcomes"><div class="metric"><div class="meta">Esiti totali</div><b>${n}</b></div>${metrics}</div><div class="ribbon" aria-hidden="true">${bars}</div><div class="between wrap hint"><span>Attività distinte attribuite alla versione attuale</span>${btn("coverage", "Copertura", "link")}</div>`
      );
    }
    reviewPage() {
      const r = this.review;
      if (!r)
        return `<section class="page"><h2>Nessuna proposta da rivedere</h2><p class="subline">Le proposte sono valide nella settimana di generazione. Le decisioni precedenti restano nello storico.</p><div class="actions">${btn("tab2", "Vedi esecuzioni", "btn", "clock")}</div></section>`;
      const ev = r.evidence || [],
        done = r.delivery.published;
      const diff = r.diff
        ?.map(
          (line) =>
            `<div class="${line[0] === "+" ? "add" : line[0] === "-" ? "del" : "context"}" data-sign="${line[0] === "+" ? "+" : line[0] === "-" ? "−" : ""}">${escape(line.substring(1))}</div>`,
        )
        .join("");
      const allowed = !r.blocked && !done && r.digest;
      const action =
        allowed && r.status === "review"
          ? btn("approve", "Approva modifica", "btn primary", "check") +
            btn("reject", "Rifiuta", "btn red")
          : allowed && r.status === "approved" && this.data.dispatch
            ? btn("publish", "Richiedi pubblicazione", "btn primary", "git")
            : "";
      return `<article class="page"><header class="between wrap"><div class="flex wrap"><h2>${fmt(r.operation)} · ${escape(r.name)}</h2>${outcome(r)}</div>${btn("week" + this.data.runs.indexOf(r), "Esecuzione", "btn", "clock")}</header>
 <div class="split"><div>${h("Modifica proposta", r.text ? btn("candidate", "File completo", "link", "code") : "")}
 ${diff ? `<div class="diff mt"><div class="file">SKILL.md</div>${diff}</div>` : '<p class="quiet mt">Nessuna modifica in attesa disponibile.</p>'}
 <div class="block">${h("Test comparativi")}${stats(r)}</div></div>
 <aside>${h("Decisione", '<span class="mono hint">' + escape(r.week) + "</span>")}<div class="cardline"><h3 class="green flex">${ic("ok")}Test superati</h3><p class="subline">${saving(r)} ${r.operation === "retire" ? "Il ritiro richiede due valutazioni equivalenti consecutive." : ""}</p></div>
 <div class="actions">${action}</div><p class="hint mt">${done ? "Pubblicazione registrata. Controlla la distribuzione per client." : r.blocked ? "Operazione non disponibile. " + fmt(r.blocked) : r.status === "approved" ? "Approvazione registrata. Pubblicazione non ancora confermata." : r.status === "rejected" ? "La stessa proposta non sarà ripresentata." : "L’approvazione salva la decisione per questo contenuto. La pubblicazione resta separata."}</p>
 <div class="block">${h("Episodi di supporto", ev.length ? `<span class="hint">${ev.filter((t) => t.success).length} confermati su ${ev.length}</span>` : "")}
 ${ev.map((v, i) => `<div class="evidence"><div class="between"><b>Episodio ${i + 1}</b><span class="${v.success ? "green" : "amber"}">${v.success ? "Confermato" : "Inconclusivo"}</span></div><div class="hint">${v.detail ? "Wiki e dettaglio Raw" : "Solo Wiki"}</div></div>`).join("")}
 <p class="hint mt">Le fonti e le trascrizioni restano sul dispositivo.</p></div></aside></div></article>`;
    }
    history() {
      const { runs, schedule, week } = this.data,
        r = runs[this.run];
      let title = `<header class="between wrap"><div><h2>Skill Extractor</h2><p class="subline">${escape(schedule || "Calendario gestito dall’host")} · ${escape(week)}</p></div>${btn("settings", "Impostazioni", "btn", "settings")}</header>`;
      if (!r)
        return `<section class="page">${title}<div class="quiet">Nessuna esecuzione registrata. Il controllo di installazione non genera una valutazione.</div></section>`;
      const same = this.data.catalog.findIndex((s) => s.name === r.name);
      const steps = [
        [
          "Lettura delle fonti",
          Number(r.episodes) +
            " episodi distinti negli ultimi 30 giorni. Dettagli Raw consultati · " +
            escape(r.raw_count ?? "—"),
        ],
        [
          r.operation
            ? fmt(r.operation) + " · " + escape(r.name)
            : r.status === "withdraw"
              ? "Ritiro"
              : "Nessuna proposta",
          r.status === "withdraw"
            ? escape(r.withdraw.join(", "))
            : "Modalità " + fmt(r.mode) + " · " + Number(r.calls) + " chiamate al modello",
        ],
        [
          "Valutazione",
          r.passed === true
            ? "Prove superate. " + saving(r)
            : r.passed === false
              ? "Criteri di rilascio non soddisfatti."
              : r.status === "insufficient"
                ? "Servono almeno 3 episodi distinti e 2 esiti positivi."
                : "Nessun confronto registrato.",
        ],
        [
          "Pubblicazione",
          r.delivery.published
            ? "Revisione " +
              escape(r.delivery.revision?.slice(0, 10)) +
              " · " +
              stamp(r.delivery.checked_at)
            : "Nessuna pubblicazione confermata.",
        ],
      ];
      return `<article class="page">${title}<div class="scaffold"><div class="runlist">${runs.map((v, i) => `<button class="runrow" data-a="run${i}" ${this.run === i ? 'aria-current="true"' : ""}><div class="grow"><div class="between"><strong>${escape(v.week)}</strong>${outcome(v)}</div><span class="meta">${escape(v.name || "Skill Extractor")}</span></div></button>`).join("")}</div>
 <div>${h(stamp(r.at), outcome(r))}<div class="flow">${steps.map(([t, desc], i) => `<div class="step">${ic(["trace", "workflow", "compare", "git"][i])}<strong>${t}</strong><p>${desc}</p></div>`).join("")}</div>
 <div class="actions">${this.review === r ? btn("tab1", "Vedi revisione", "btn primary") : ""}${same >= 0 ? btn("skill" + same, "Apri skill", "btn") : ""}${r.delivery.published ? btn("tab3", "Distribuzione", "link") : ""}</div>${r.scores ? stats(r) : ""}</div></div></article>`;
    }
    delivery() {
      const d = this.data;
      return `<article class="page"><header><h2>Distribuzione</h2><p class="subline">Ultima verifica per client. La presenza nel catalogo non garantisce l’installazione.</p></header>
 <div class="between cardline wrap"><div class="flex gap">${ic("git")}<h3>Catalogo locale</h3></div><span class="mono small">${version(d.version)} · ${d.catalog.length} skill</span></div>
 <div class="target head"><span>Client</span><span>Versione</span><span>Riscontro</span><span>Ultima osservazione</span></div>
 ${d.clients.map((c) => `<div class="target"><div class="strong flex">${ic("pc")}${escape(c.name)}</div><span class="version mono small">${version(c.version)}</span>${badge(fmt(c.result), c.version && d.version !== c.version ? "amber" : c.result === "verified" ? "green" : "dim")}<p>${stamp(c.at)}${c.version && d.version !== c.version ? " · Versione diversa dal catalogo" : ""}</p></div>`).join("") || '<p class="quiet mt">Nessuna verifica ricevuta dai client.</p>'}
 <details class="mt"><summary>Come leggere i riscontri</summary><p>File verificati indica un confronto con il pacchetto al momento dell’installazione. Abilitato indica la presenza nell’elenco del client in quel momento. Una versione sconosciuta richiede una verifica separata.</p></details></article>`;
    }
    show(title, html) {
      let m = this.$("dialog");
      m.innerHTML = `<header class="between"><h2 id="sk-heading">${escape(title)}</h2>${ib("close", "Chiudi", "x")}</header><div class="modalbody">${html}</div>`;
      m.showModal();
    }
    settings() {
      const d = this.data;
      this.show(
        "Impostazioni di Skill Extractor",
        `<div class="between cardline wrap"><strong>Modalità</strong>${drop("mode", d.modes.map(fmt), d.modes.indexOf(d.mode), "Modalità di rilascio")}</div><p class="small dim mt" id="explain">${modeText[d.mode]}</p><div class="between cardline wrap"><strong>Frequenza</strong><span class="meta">${escape(d.schedule || "Gestita dall’host")}</span></div><div class="cardline between wrap"><strong>Wiki</strong><span class="meta">Sola lettura · ultimi 30 giorni</span></div><div class="cardline between wrap"><strong>Dettagli Raw</strong>${d.allowRaw ? drop("raw", ["Esclusi", "Sola lettura"], Number(d.raw), "Accesso a Raw") : "Esclusi"}</div>
 <p class="hint mt">Solo fonti configurate sull’host. I dettagli selezionati possono essere inviati al modello. Le preferenze si applicano dal prossimo ciclo.</p>
 <details class="mt"><summary>Procedure preapprovate</summary><div class="copy">${d.topics.map(escape).join(" · ") || "Nessuna"}</div></details><div class="actions">${btn("save", "Salva impostazioni", "btn primary") + btn("close", "Annulla")}</div>`,
      );
    }
    act(a) {
      if (this.busy) return;
      if (a === "reload") return this.request({ action: "read" });
      if (a === "close") return this.$("dialog").close();
      if (a === "settings") return this.settings();
      const d = this.data,
        r = this.review;
      if (a === "save")
        return this.request({
          action: "settings",
          config: d.config,
          mode: d.modes[this.$("[data-kind=mode]").selectedIndex],
          raw: this.$("[data-kind=raw]")?.value === "1",
        });
      if (a === "source" || a === "candidate")
        return this.show(
          "SKILL.md · " + (a === "candidate" ? "Proposta" : "In catalogo"),
          "<pre>" + escape(a === "candidate" ? r.text : d.catalog[this.idx].text) + "</pre>",
        );
      if (a === "coverage")
        return this.show(
          "Copertura delle osservazioni",
          `<p>Ogni attività conta una volta per client e versione. Le percentuali si riferiscono agli esiti ricevuti. La raccolta è facoltativa.</p>${Object.entries(
            d.catalog[this.idx].usage,
          )
            .map(
              ([n, u]) =>
                `<div class="between cardline"><b>${escape(n)}</b><span>${total(Object.values(u))} osservazioni</span></div>`,
            )
            .join(
              "",
            )}<p class="hint mt">Mancate e improprie indicano errori di attivazione. Ignote indica attività senza esito classificato.</p>`,
        );
      if (["approve", "reject", "publish"].includes(a)) {
        const title = {
          approve: "Approvare la modifica?",
          reject: "Rifiutare la proposta?",
          publish: "Richiedere la pubblicazione?",
        };
        const desc = {
          approve:
            "Registra il consenso per questa esatta versione. La pubblicazione richiederà un’altra conferma.",
          reject: "L’estrattore ignorerà le proposte identiche. Il catalogo resta invariato.",
          publish:
            "Il worker controllerà le fonti e il catalogo prima di pubblicare su Git. I client potranno ricevere la modifica.",
        };
        return this.show(
          title[a],
          `<p>${desc[a]}</p><div class="cardline between wrap"><b>${escape(r.name)}</b><span class="num">${escape(r.week)} · ${escape(r.digest.slice(0, 12))}</span></div><div class="actions">${btn("commit-" + a, "Conferma", "btn " + (a === "reject" ? "danger" : "primary"))}${btn("close", "Annulla")}</div>`,
        );
      }
      if (a.startsWith("commit-"))
        return this.request({ action: a.slice(7), week: r.week, digest: r.digest });
      if (a.startsWith("tab")) {
        this.tab = Number(a.slice(3));
        this.open = false;
      }
      if (a === "back") this.open = false;
      if (a.startsWith("skill")) {
        this.tab = 0;
        this.idx = Number(a.slice(5));
        this.open = true;
        this.client = 0;
        if (!this.list().includes(this.idx)) this.query = "";
      }
      if (a.startsWith("run")) this.run = Number(a.slice(3));
      if (a.startsWith("week")) {
        this.tab = 2;
        this.run = Number(a.slice(4));
      }
      this.notice = "";
      this.render();
      this.closest("main")?.scrollTo(0, 0);
      const target = this.$('[data-a="' + a + '"]');
      if (target?.offsetWidth) target.focus({ preventScroll: true });
    }
  }
  function statusText(r) {
    return r.delivery?.published
      ? "Pubblicata"
      : r.blocked
        ? fmt(r.blocked)
        : r.status === "review"
          ? "Da rivedere"
          : fmt(r.status);
  }
  function version(v) {
    return v ? "v" + escape(v) : "—";
  }
  function description(s) {
    return (s.text.match(/^description:\s*(.+)$/m)?.[1] || s.name).replace(/^"|"$/g, "");
  }
  customElements.define("memini-skills", SkillsView);
})();
