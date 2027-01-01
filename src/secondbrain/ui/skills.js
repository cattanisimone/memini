// Render the local owner surface in isolation from the host dashboard.
(() => {
  "use strict";
  const css = `
/* Colors, type and review dimensions come from the control room across the shadow root. */
:host{display:flex;flex-direction:column;flex:1;min-width:0;color:var(--ink);font:inherit;overflow-wrap:anywhere}
*{box-sizing:border-box}
button,input,select{font:inherit;color:inherit;background:none;border:0;border-radius:0;margin:0;padding:0;min-width:0}
button,select{cursor:pointer}
button{text-align:inherit}
button:disabled{opacity:.48;cursor:default}
:is(button,select,summary):focus-visible{outline:2px solid var(--atlas-focus);outline-offset:2px}
h1,h2,h3,p,pre{margin:0}
h1{font-size:24px;line-height:1.2;font-weight:650;letter-spacing:-.035em}
h2{font-size:20px;line-height:1.3;font-weight:650;letter-spacing:-.025em}
h3{font-size:15px;line-height:1.4;font-weight:650;letter-spacing:-.02em}
p{line-height:1.55}
code,pre,.mono,kbd,.num{font-family:var(--mono)}
b,strong,.strong{font-weight:600}
.i{width:16px;height:16px;flex-shrink:0;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round;vertical-align:middle}
.flex,.between,.btn,.tabs button,.badge,.find,.link,.drop,.legend>span{display:flex;align-items:center;gap:8px}
.wrap{flex-wrap:wrap}
.between{justify-content:space-between}
.grow{flex:1;min-width:0}
.dim,.meta,.cap,.hint{color:var(--muted)}
.meta,.hint,.small,.num{font-size:12px}
.cap{font:500 10px/1.4 var(--mono);letter-spacing:.07em;text-transform:uppercase}
.green{color:var(--ok)}
.amber{color:var(--warn)}
.red{color:var(--danger)}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.gap{gap:12px}
.mt{margin-top:14px}
.subline{margin-top:6px;color:var(--muted);max-width:73ch}

.btn,.drop{border:1px solid var(--line);min-height:var(--review-control);font-size:12px;font-weight:500;justify-content:center;gap:6px;background:var(--paper);padding:5px 10px}
.btn:hover:not(:disabled),.drop:hover{background:var(--soft);border-color:var(--edge-dim)}
.icon{display:inline-grid;place-items:center;min-width:var(--review-control);min-height:var(--review-control);color:var(--muted)}
.icon:hover{background:var(--soft);color:var(--ink)}
.btn.primary{background:var(--ink);border-color:var(--ink);color:var(--paper)}
.btn.primary:hover:not(:disabled){background:color-mix(in srgb,var(--ink) 86%,var(--paper));border-color:transparent}
.btn.danger{color:var(--paper);background:var(--danger);border-color:var(--danger)}
.btn.danger:hover:not(:disabled){background:color-mix(in srgb,var(--danger) 86%,var(--ink));border-color:transparent}
.drop{position:relative;padding:0;min-width:0}
.drop select{appearance:none;display:block;width:100%;height:calc(var(--review-control) - 2px);padding:0 29px 0 10px;outline-offset:1px}
.drop option{background:var(--paper)}
.drop .i{position:absolute;right:8px;pointer-events:none;color:var(--muted)}
.link{font-weight:500;color:var(--measure)}
.link:hover{text-decoration:underline}

.top{padding:var(--review-header)}
.tabs{display:flex;gap:var(--review-gap);border-bottom:1px solid var(--line);flex-wrap:wrap}
.tabs button{gap:7px;padding:8px 0 11px;border-bottom:2px solid transparent;color:var(--muted)}
.tabs button:hover{color:var(--ink)}
.tabs button[aria-pressed=true]{color:var(--ink);border-color:var(--atlas-focus);font-weight:600}
.count{min-width:20px;text-align:center;padding:1px 5px;background:var(--soft);font-size:11px}
.tabs [aria-pressed=true] .count{background:var(--sel);color:var(--ink)}
.count.pending{color:var(--warn);background:color-mix(in srgb,var(--warn) 10%,var(--paper))}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:currentColor;flex-shrink:0}
.badge{gap:6px;font-size:12px;font-weight:500;white-space:nowrap}
.badge .i{width:14px;height:14px}

.board{display:grid;grid-template-columns:var(--review-columns);flex:1}
.list{min-width:0;padding:16px 14px 0 0;border-right:1px solid var(--line)}
.find{color:var(--muted);border:1px solid var(--line);min-height:var(--review-control);padding:5px 10px}
.find:focus-within{border-color:var(--atlas-focus);box-shadow:inset 0 0 0 1px var(--atlas-focus)}
.find input{outline:none;width:100%;color:var(--ink)}
.find input::placeholder{color:var(--muted);opacity:1}
kbd{font-size:11px;text-align:center;border:1px solid var(--line);padding:1px 5px}
.listcap{padding:16px 0 8px}
.entry,.runrow{display:flex;align-items:flex-start;gap:10px;text-align:left;width:100%;padding:12px;border-bottom:1px solid var(--line)}
.entry:hover,.runrow:hover{background:var(--soft)}
.entry[aria-current],.runrow[aria-current]{background:var(--sel);box-shadow:var(--review-selection)}
.entry:focus-visible,.runrow:focus-visible{outline-offset:-2px}
.entry strong{font-size:14px;letter-spacing:-.01em}
.entry .hint{display:-webkit-box;overflow:hidden;-webkit-line-clamp:2;-webkit-box-orient:vertical;line-height:1.55;margin-top:4px}
.entry small{font-size:12px;display:flex;gap:5px;align-items:center;font-weight:500;margin-top:6px}
.entry small .i{height:13px;width:13px}
.entry>.i{margin-top:2px;color:var(--muted)}
.entry[aria-current]>.i{color:var(--ink)}
.detail{min-width:0;padding:16px 0 20px clamp(20px,2.1vw,36px)}
.detail>.between{align-items:flex-start}
.summary{color:var(--muted);font-size:14px;margin-top:10px}
.promo{--signal:var(--warn);background:color-mix(in srgb,var(--signal) 6%,var(--paper));border-left:3px solid var(--signal);padding:12px 14px;gap:12px;margin-top:16px}
.promo.done{--signal:var(--muted)}
.promo h3{font-size:13px;color:var(--signal);letter-spacing:0}
.promo p{font-size:12px;margin-top:4px}
.promo>.i{color:var(--signal);align-self:flex-start;margin-top:1px}
.block{margin-top:22px}
.section-title{padding-bottom:8px;border-bottom:1px solid var(--ink);gap:10px}

.outcomes{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));row-gap:12px;margin:14px 0}
.metric:not(:nth-child(4n+1)){border-left:1px solid var(--line);padding-left:clamp(10px,1.3vw,24px)}
.metric b{font-size:24px;font-weight:600;letter-spacing:-.035em;line-height:1.3}
.metric .meta{gap:6px;margin-bottom:5px;align-items:center;flex-wrap:wrap}
.metric .hint{margin-left:7px}
.unit{display:inline-block;width:8px;height:8px;flex-shrink:0}
.ribbon{display:flex;gap:2px;width:100%;height:14px;margin-bottom:9px}
.ribbon i{flex:1;min-width:0}
.measure{display:grid;grid-template-columns:110px minmax(55px,1fr) 64px 93px;align-items:center;gap:12px;margin:12px 0}
.measure span:nth-last-child(-n+2){text-align:right}
.measure.head{color:var(--muted);font-size:12px}
.track{height:10px;background:var(--soft);overflow:hidden}
.track div{height:100%}
.legend{font-size:12px;display:flex;gap:12px 20px;flex-wrap:wrap;color:var(--muted)}
details{border-bottom:1px solid var(--line)}
summary{cursor:pointer;list-style:none;padding:12px 0;font-weight:550;display:flex;gap:8px;align-items:center;justify-content:space-between}
summary::-webkit-details-marker{display:none}
summary::after{content:'+';font-size:17px;font-weight:400;color:var(--muted)}
details[open] summary::after{content:'−'}
details p,details .copy{margin:0 0 14px;line-height:1.55;color:var(--muted)}
.quiet{padding:12px 14px;line-height:1.55;border:1px solid var(--line);background:var(--surface);color:var(--muted)}
.quiet strong{color:var(--ink)}
.quiet.red{color:var(--danger);border-left:3px solid}

.page{width:100%;padding:18px 0 24px}
.page>header{margin-bottom:20px}
.split{display:grid;grid-template-columns:1.6fr 1fr;gap:clamp(22px,3vw,48px)}
.split>*{min-width:0}
.split aside{border-left:1px solid var(--line);padding-left:24px}
.diff,pre{font:13px/1.55 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere;border:1px solid var(--line);overflow:hidden}
.diff div{padding:7px 12px 7px 35px;position:relative}
.diff div:before{content:attr(data-sign);position:absolute;left:13px}
.add{background:color-mix(in srgb,var(--ok) 8%,var(--paper));color:var(--ok)}
.del{background:color-mix(in srgb,var(--danger) 8%,var(--paper));color:var(--danger)}
.diff .context{color:var(--muted)}
.diff .file{padding:9px 12px;background:var(--soft);font-size:12px;border-bottom:1px solid var(--line)}
.evidence,.cardline{padding:12px 0;border-bottom:1px solid var(--line)}
.evidence .hint{margin-top:5px}
.actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-top:16px}
.scaffold{display:grid;grid-template-columns:minmax(255px,.86fr) minmax(0,2fr);gap:30px}
.runrow .between{flex-wrap:wrap}
.runrow .i{margin-top:2px}
.flow{border-left:1px solid var(--line);margin:18px 0 0 10px}
.step{position:relative;padding:0 0 20px 24px}
.step:last-child{padding-bottom:0}
.step>.i{position:absolute;left:-10px;top:-1px;height:20px;width:20px;background:var(--paper)}
.step p{margin:4px 0 0;color:var(--muted)}
.target{display:grid;grid-template-columns:1.3fr 1fr .95fr 1.85fr;align-items:center;gap:14px;padding:14px 0;border-bottom:1px solid var(--line)}
.target.head{padding:10px 0;color:var(--muted);font-size:12px}
.target p{color:var(--muted)}
.target .badge,.runrow .badge{white-space:normal}

dialog{background:var(--paper);color:var(--ink);border:1px solid var(--line);border-radius:0;padding:0;width:min(560px,94vw);max-height:92dvh;box-shadow:0 12px 35px #0002}
dialog::backdrop{background:#0005}
dialog header{padding:14px 18px;border-bottom:1px solid var(--line);position:sticky;z-index:1;top:0;background:var(--paper);gap:8px}
dialog h2{font-size:16px}
.modalbody{padding:16px 18px 20px}
pre{padding:12px;background:var(--rail)}

.mobile,.back,.shortlabel{display:none}
@media(max-width:1180px){
  .widelabel{display:none}
  .shortlabel{display:inline}
  .metric .hint{display:block;margin-left:0}
  .promo{flex-wrap:wrap;gap:10px}
  .promo>.i{display:none}
  .promo .grow{min-width:min(100%,210px)}
  .measure{grid-template-columns:90px minmax(48px,1fr) 50px 66px;gap:8px}
  .split{grid-template-columns:minmax(0,1.35fr) minmax(0,1fr)}
}
@media(max-width:950px){
  .mobile{display:inline-flex}
  .split{display:block}
  .split aside{border:0;padding:0;margin-top:22px}
  .target{grid-template-columns:1fr .7fr 1fr}
  .target p{grid-column:1/-1}
  .target.head span:last-child{display:none}
}
@media(max-width:875px){
  .board,.scaffold{display:block}
  .board .detail,.board.open .list{display:none}
  .board.open .detail{display:block}
  .list{border:0;padding-right:0}
  .detail{padding:14px 0 20px}
  .back{display:inline-flex;margin-bottom:14px}
  .tabs button{font-size:12px;white-space:nowrap}
  .count{min-width:15px}
  .runlist{display:flex;overflow:auto;gap:8px;margin-bottom:16px;scroll-snap-type:x proximity}
  .runrow{min-width:200px;border:1px solid var(--line);scroll-snap-align:start}
  .schedule{display:none}
  .metric .hint{display:inline-block}
}
@media(max-width:760px){
  .top,.top .flex{gap:6px}
  .tabs{justify-content:space-between}
  .tabs button{min-height:40px;gap:4px}
  .find input{font-size:16px}
  .link{min-height:32px}
  .entry{padding-inline:10px}
}
@media(max-width:570px){
  .top .btn .mode-label,.opt{display:none}
  .tabs{gap:4px}
  .count{padding:0 3px}
  .promo .grow{min-width:100%}
  .metric .hint{display:none}
  .outcomes{grid-template-columns:1fr 1.2fr 1fr 1fr}
  .metric .meta{gap:4px}
  .metric:not(:nth-child(4n+1)){padding-left:6px}
  .metric b{font-size:21px}
  .unit{width:7px;height:7px}
  .section-title .drop{max-width:146px}
  .measure{grid-template-columns:79px 1fr 40px 56px;gap:5px;font-size:12px}
  .target{grid-template-columns:1fr 1fr;gap:8px}
  .target.head{display:none}
  .target .version{order:1;grid-column:1/-1}
  .target p{order:2}
  .target .badge{justify-self:end}
  .modalbody{padding:14px}
  .page>header{align-items:flex-start}
  .actions .btn{flex-grow:1}
}
@media(max-width:400px){
  .tabs .count:not(.pending),.btn .mobilehide{display:none}
  .metric .meta{display:block;font-size:11px}
  .unit{margin-right:3px}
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
    refresh: "M20 6v5h-5M4 18v-5h5M5 9a8 8 0 0 1 14-2l1 4M4 13l1 4a8 8 0 0 0 14-2",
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
    native: "Originale", imported: "Importata", adapted: "Adattata", composite: "Combinata",
    engineering: "Richiede revisione tecnica", license: "Licenza non verificata", audit: "Verifica non superata",
    size: "Limite di dimensione", conflict: "Conflitto di aggiornamento", drift: "Versione modificata",
    dependency: "Dipendenza mancante", integrity: "Contenuto non verificato", missing: "Sorgente rimossa",
    format: "Formato incompatibile", restricted: "Esclusa", pending: "Prima scansione in attesa",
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
  function provenance(row) {
    if (!row?.kind) return "";
    return `<div class="block"><h3>${fmt(row.kind)}${row.refresh ? " · Aggiornamento" : ""}</h3>
      ${(row.origins || []).map(p => `<p class="hint mt" style="overflow-wrap:anywhere">${escape(p.repo)} · ${escape(p.license)} · ${escape(p.commit.slice(0, 10))}<br>${escape(p.path)}</p>`).join("")}</div>`;
  }
  function comparison(row) {
    const blocked = row.blocked_sources || [], tested = row.comparison || [];
    if (!tested.length && !blocked.length) return "";
    return `<section class="block"><h3>Alternative valutate</h3>
      ${tested.map(c => `<div class="cardline between wrap"><strong>${fmt(c.kind)} ${escape(c.origins.map(p => p.repo).join(" + "))}</strong>
      <span class="hint">${c.passed ? "Idonea" : "Esclusa"} · ${escape(c.scores.join(" / "))} su 10 · ${Number(c.improved)} miglioramenti ripetuti</span></div>`).join("")}
      ${blocked.length ? `<details class="mt"><summary>Da verificare · ${blocked.length}</summary>${blocked.map(b => `<p class="hint" style="overflow-wrap:anywhere">${escape(b.name || b.repo)} ${escape(b.path)} · ${fmt(b.reason)}</p>`).join("")}</details>` : ""}</section>`;
  }
  function sourceList(d) {
    if (!d.registry?.length) return "";
    return `<section class="block"><h3>Fonti del Curator</h3>
      <p class="subline">Ricerca locale. Ogni proposta deve superare i controlli di licenza, sicurezza e utilità.</p>
      ${d.registry.map(s => `<div class="cardline between wrap"><strong style="overflow-wrap:anywhere;min-width:0">${escape(s.repo)}</strong>
      <span class="hint">${s.status === "ok" ? Number(s.count) + (s.repo === "skills.sh" ? " repository" : " skill rilevate") : fmt(s.status)} · ${s.automatic ? "Auto consentito" : "Revisione"}</span></div>`).join("")}</section>`;
  }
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
  function staticCheck({ static_check: check }) {
    if (!check) return "";
    const verdicts = { loads: "compatibile", degraded: "copertura parziale", not_loaded: "scarto previsto" };
    const detail = check.status === "unavailable"
      ? "Verifica non disponibile."
      : [
          "Codex " + (verdicts[check.clients?.codex] || "non verificato"),
          "Claude Code " + (verdicts[check.clients?.["claude-code"]] || "non verificato"),
          Number(check.errors) + " errori e " + Number(check.warnings) + " avvisi",
          check.heading && "Titolo H1 facoltativo assente",
          check.duplicate && "Chiave YAML duplicata",
        ].filter(Boolean).join(" · ");
    return `<p class="hint"><strong>SkillEvaluator · controllo statico</strong><br>${escape(detail)}<br>Esito informativo. Il caricamento effettivo richiede una prova sul client.</p>`;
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
        return `<div class="measure"><span>${names[k]}</span><div class="track"><div style="width:${pct(total(results) / 30)};background:${{ without: "var(--baseline)", current: "var(--measure)", candidate: "var(--ok)" }[k]}"></div></div><span>${total(results)}/30</span><span class="num">${median}</span></div>`;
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
        if (!next.catalog?.length) {
          this.open = false;
          this.query = "";
        }
        this.idx = Math.max(0, next.catalog?.findIndex((x) => x.name === name) ?? 0);
        this.run = 0;
        this.client = 0;
        this.notice =
          {
            outcome: "Esito registrato per questa versione.",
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
      let markup = `<header class="between top wrap"><h1>Skills</h1><div class="flex gap wrap">${d?.configured ? `<span class="meta schedule">${escape(d.schedule)}</span><button class="btn" data-a="settings">${ic("settings")}<span class="mode-label">Extractor ·</span><strong>${fmt(d.mode)}</strong></button>` : ""}${this.busy ? "" : btn("reload", "Aggiorna", "btn", "refresh")}</div></header>`;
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
            return `<button class="entry" data-a="skill${i}" ${i === this.idx ? 'aria-current="true"' : ""}>${ic("workflow")}<span class="grow"><strong>${escape(s.name)}</strong><span class="hint">${escape(description(s))}</span>${s.protected ? '<small class="dim">' + ic("lock") + "Protetta</small>" : ""}${this.pending?.name === s.name ? '<small class="amber">Da rivedere</small>' : ""}</span></button>`;
          })
          .join("") || '<p class="quiet">Nessuna skill trovata.</p>'
      );
    }
    catalog() {
      const d = this.data,
        s = d.catalog[this.idx];
      if (!d.catalog.length)
        return `<section class="page"><h2>Nessuna skill in catalogo</h2>
 <p class="subline">Il catalogo può restare vuoto. Una nuova skill deve migliorare i risultati su attività ricorrenti.</p>
 <div class="mt">${this.pending ? btn("tab1", "Esamina proposta", "btn", "spark") : btn("tab2", "Vedi esecuzioni")} ${d.registry?.length ? btn("tab3", "Vedi fonti", "link") : ""}</div></section>`;
      return `<div class="board ${this.open ? "open" : ""}"><aside class="list"><label class="find">${ic("search")}<input type="search" id="query" placeholder="Cerca una skill" aria-label="Cerca una skill" autocomplete="off"><kbd>/</kbd></label><div class="between listcap"><span class="cap">Catalogo locale</span><span class="num dim">${version(d.version)}</span></div><div id="items">${this.items()}</div>
 <div class="cardline between hint">${btn("tab3", "Distribuzione", "link", "git")}<span><kbd>J</kbd> <kbd>K</kbd> Scorri</span></div></aside>
 <article class="detail">${btn("back", "Catalogo", "link back", "back")}${this.detail(s)}</article></div>`;
    }
    detail(s) {
      let proposal = this.review?.name === s.name ? this.review : null;
      let tested = proposal?.scores
        ? proposal
        : this.data.runs.find((r) => r.name === s.name && r.scores && r.matches);
      return `<div class="between gap wrap"><div class="flex gap"><div><div class="flex wrap"><h2>${escape(s.name)}</h2>${badge("In catalogo")}</div><div class="hint">${s.protected ? "Manuale · Protetta" : "SKILL.md · " + version(this.data.version)}</div></div></div>${btn("source", "SKILL.md", "btn", "code")}</div>
 <p class="summary">${escape(description(s))}</p>
 ${proposal ? `<div class="flex promo${this.pending ? "" : " done"}">${ic("spark")}<div class="grow"><h3>${fmt(proposal.operation)} · ${statusText(proposal)}</h3><p>${saving(proposal)}</p></div>${btn("tab1", this.pending ? "Esamina proposta" : "Vedi decisione", "btn primary")}</div>` : s.protected ? '<div class="quiet mt">Skill protetta. Gli aggiornamenti richiedono una modifica manuale al catalogo.</div>' : ""}
 ${provenance(s)}
 <section id="usage" class="block">${this.usage()}</section>
 ${Object.entries(s.impact || {}).map(([client, v]) => `<p class="hint">Al primo tentativo · ${escape(client)} · ${Number(v.current[0])}/${Number(v.current[1])} ora, ${Number(v.prior[0])}/${Number(v.prior[1])} nella versione precedente osservata.</p>`).join("")}
 ${s.content ? btn("feedback", "Registra esito", "btn") : ""}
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
      const colors = ["var(--measure)", "var(--warn)", "var(--danger)", "var(--mineral-slate)", "var(--mineral-rose)", "var(--baseline)"];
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
 ${staticCheck(r)}${provenance(r)}${comparison(r)}
 ${Object.entries(r.attachments || {}).map(([id, text]) => `<details class="mt"><summary>Riferimento · ${escape(id.slice(0, 10))}</summary><pre>${escape(text)}</pre></details>`).join("")}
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
      let title = `<header class="between wrap"><div><h2>Skill Curator</h2><p class="subline">${escape(schedule || "Calendario gestito dall’host")} · ${escape(week)}</p></div>${btn("settings", "Impostazioni", "btn", "settings")}</header>`;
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
          r.operation === "create" && Number.isInteger(r.improved_cases)
            ? `${r.passed ? "Prove superate" : "Prove non superate"}. Miglioramento ripetuto in ${r.improved_cases} casi su 6. Minimo richiesto 2, senza regressioni o errori di attivazione.`
            : r.passed === true
            ? "Prove superate. " + saving(r)
            : r.passed === false
              ? "Criteri di rilascio non soddisfatti."
              : r.status === "insufficient"
                ? r.operation === "create"
                  ? "Servono 3 attività distinte con la stessa decisione specifica e almeno 2 benefici o difficoltà documentate."
                  : "Servono almeno 3 episodi distinti e 2 esiti positivi."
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
 ${staticCheck(r)}${provenance(r)}${comparison(r)}
 <div class="actions">${this.review === r ? btn("tab1", "Vedi revisione", "btn primary") : ""}${same >= 0 ? btn("skill" + same, "Apri skill", "btn") : ""}${r.delivery.published ? btn("tab3", "Distribuzione", "link") : ""}</div>${r.scores ? stats(r) : ""}</div></div></article>`;
    }
    delivery() {
      const d = this.data;
      return `<article class="page"><header><h2>Distribuzione</h2><p class="subline">Ultima verifica per client. La presenza nel catalogo non garantisce l’installazione.</p></header>
 <div class="between cardline wrap"><div class="flex gap">${ic("git")}<h3>Catalogo locale</h3></div><span class="mono small">${version(d.version)} · ${d.catalog.length} skill</span></div>
 <div class="target head"><span>Client</span><span>Versione</span><span>Riscontro</span><span>Ultima osservazione</span></div>
 ${d.clients.map((c) => `<div class="target"><div class="strong flex">${ic("pc")}${escape(c.name)}</div><span class="version mono small">${version(c.version)}</span>${badge(fmt(c.result), c.version && d.version !== c.version ? "amber" : c.result === "verified" ? "green" : "dim")}<p>${stamp(c.at)}${c.version && d.version !== c.version ? " · Versione diversa dal catalogo" : ""}</p></div>`).join("") || '<p class="quiet mt">Nessuna verifica ricevuta dai client.</p>'}
 ${sourceList(d)}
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
        "Impostazioni di Skill Curator",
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
      if (a === "feedback") {
        this.task = Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, "0")).join("");
        return this.show("Registra esito", `<p class="hint">Una sola segnalazione per attività e versione. Nessun testo della conversazione viene salvato.</p>
          <div class="cardline between wrap">Client ${drop("observed-client", ["Codex", "Claude Code", "Claude.ai", "Altro"], 0, "Client osservato")}</div>
          <div class="cardline between wrap">Esito ${drop("observed-result", Object.values(kpi), 0, "Esito osservato")}</div>
          <div class="actions">${btn("submit-outcome", "Registra", "btn primary")}</div>`);
      }
      if (a === "submit-outcome") {
        const s = d.catalog[this.idx];
        return this.request({action: "outcome", name: s.name, content: s.content, task: this.task,
          client: ["codex", "claude-code", "claude-web", "other"][this.$("[data-kind=observed-client]").selectedIndex],
          result: Object.keys(kpi)[this.$("[data-kind=observed-result]").selectedIndex]});
      }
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
