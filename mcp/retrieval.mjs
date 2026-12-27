import {Problem, digest, limitedText, requireInput, wikiPath} from "./util.mjs";

export function searchOptions(filters) {
  const {context=null,limit=10,mode="hybrid",synthesis_query:alternate,...options}=filters;
  requireInput(alternate===undefined || (limitedText(alternate,512) && !/[\r\n]/.test(alternate)),
    "Expected a short alternate question on one line.");
  requireInput((context===null || limitedText(context,256)) && Number.isInteger(limit) &&
    limit>=1 && limit<=50 && ["hybrid","lexical"].includes(mode),"Invalid context, limit or mode.");
  for (const [k,v] of Object.entries(options)) {
    const ok=k==="valid_at" ? validDay(v) :
      k==="include_indexes" ? typeof v==="boolean" :
      k==="group_by" ? ["page","passage"].includes(v) :
      k==="kind" ? ["decision","preference"].includes(v) :
      ["project","type"].includes(k) && limitedText(v,160);
    requireInput(ok,"Unknown or invalid search filter.");
  }
  return {context,limit,mode,options,alternate};
}

const footnote=/\[\^([a-zA-Z0-9._:-]+)\]/g;
const definition=/^ {0,3}\[\^([a-zA-Z0-9._:-]+)\]:\s*(.*)$/;

// Mirror wiki_index.sections, including repeated Unicode headings and fenced code.
function scan(lines,section,visit) {
  let anchor="";
  let fence="",start=section===undefined || section===""?0:-1,end=lines.length,level=0;
  const ids=new Set(),defs=new Map(),refs=new Map();
  const ambiguous=new Set();
  for (let i=0;i<lines.length;i++) {
    const line=lines[i],mark=line.match(/^ {0,3}(\x60{3,}|~{3,})(.*)$/);
    if (mark) {
      if (!fence) fence=mark[1];
      else if(mark[1][0]===fence[0] && mark[1].length>=fence.length && !mark[2].trim()) fence="";
      continue;
    }
    if (fence) continue;
    const h=line.match(/^ {0,3}(#{1,6})[ \t]+(.+?)\s*$/);
    if (h) {
      if (section!==undefined && start>=0 && (section==="" || h[1].length<=level)) end=Math.min(end,i);
      const base=h[2].replace(/[ \t]+#+$/,"").trim().toLowerCase().replace(/[^ \p{L}\p{M}\p{N}_-]/gu,"").replaceAll(" ","-");
      let slug=base,n=0;
      while(ids.has(slug)) slug=base+"-"+(++n);
      ids.add(slug);
      anchor=slug;
      if (slug===section && start<0) { start=i; level=h[1].length; }
    }
    visit?.(line,i,anchor);
    const def=line.match(definition);
    if (def) {
      if (!def[2] || defs.has(def[1]) || /^( {4}|\t)/.test(lines[i+1]||"")) ambiguous.add(def[1]);
      defs.set(def[1],i);
    } else {
      for (const ref of line.replace(/(\x60+).*?\1/g,"").matchAll(footnote)) {
        if(start>=0 && i<end) refs.set(ref[1],true);
      }
    }
  }
  if(start<0 || start===end) throw new Problem(404,"Section not found at this revision.");
  return {start,end,defs,refs,ambiguous};
}

// Only prune complete, unused, generated Git pins. Handwritten notes, nested
// references, duplicate source keys and code examples retain their original text.
function unusedPins(lines, sources, defs, refs, start, end, base) {
  const remove=new Set();
  if (!Array.isArray(sources)) return remove;
  const pins=new Map(), keep=new Set(refs.keys());
  for (const source of sources) {
    if (typeof source?.id==="string") {
      pins.set(source.id,pins.has(source.id)?null:source.resource);
    }
  }
  for (const i of defs.values()) {
    for (const ref of lines[i].match(definition)[2].matchAll(footnote)) keep.add(ref[1]);
  }
  for (const [id,i] of defs) {
    if (i<start || i>=end || keep.has(id)) continue;
    const url=pins.get(id);
    if (!pinnedSource(url,base) || lines[i]!=="[^"+id+"]: <"+url+">") continue;
    let next=i+1;
    while (next<lines.length && !lines[next].trim()) next++;
    if (!/^( {4}|\t)/.test(lines[next]||"")) remove.add(i);
  }
  return remove;
}

export function projectPage(text,meta,{view="full",section},base) {
  requireInput(["full","compact"].includes(view) &&
    (section===undefined || typeof section==="string" && section.length<=4096),"Invalid view or section.");
  if(view==="full" && section===undefined) return {text};
  const header=text.match(/^---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/)?.[0]||"";
  const lines=text.slice(header.length).split(/\r?\n/);
  const {start,end,defs,refs,ambiguous}=scan(lines,section);
  const missing=[...refs.keys()].some(id=>!defs.has(id));
  const hasSources=Array.isArray(meta.sources)?meta.sources.length>0:Boolean(meta.sources);
  if (ambiguous.size || missing || (hasSources && !refs.size)) {
    return {text,view:"full",fallback_reason:"preserve_provenance",sources_omitted:false};
  }
  const compact=view==="compact";
  const metadata=Object.fromEntries(["id","page_id","title","type","context","classification","status","status_date","assessment","date"]
    .filter(k=>Object.hasOwn(meta,k)).map(k=>[k,meta[k]]));
  const prefix=compact && header?"---\n"+JSON.stringify(metadata)+"\n---\n":header;
  const remove=compact && section!==undefined
    ? unusedPins(lines,meta.sources,defs,refs,start,end,base) : null;
  const selected=lines.slice(start,end);
  const body=remove?.size ? selected.filter((_,i)=>!remove.has(start+i)) : selected;
  for (const id of refs.keys()) {
    const i=defs.get(id);
    if(i<start || i>=end) body.push("",lines[i]);
  }
  return {text:prefix+body.join("\n"),view,section,sources_omitted:compact && hasSources};
}

const dated=/^- \[(decision|preference)\] @valid\[(\d{4}-\d\d-\d\d),(\d{4}-\d\d-\d\d)?\)(?: @supersedes\[#([\p{L}\p{N}_-]+)\])? (.+)$/u;
export function validDay(value) {
  return typeof value==="string" && /^\d{4}-\d\d-\d\d$/.test(value) &&
    !value.startsWith("0000") && Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString().slice(0,10)===value;
}

// Return only a citation explicitly defined on the page and pinned to a Git blob.
function pinnedSource(value,base="https://github.com") {
  const match=typeof value==="string" && value.length<=2048 &&
    value.startsWith(base+"/") &&
    value.slice(base.length+1).match(/^([a-zA-Z0-9-]+\/[a-zA-Z0-9_.-]+)\/blob\/[a-f0-9]{40}\/([^?#\s]+)(?:#L([1-9]\d*)(?:-L([1-9]\d*))?)?$/);
  if (!match) return null;
  const [,repo,encoded,start,end]=match;
  if (end && (end.length<start.length || (end.length===start.length && end<start))) return null;
  try {
    const path=decodeURIComponent(encoded);
    if (/[\\\x00-\x1f\x7f]/.test(path) || path.split("/").some(part=>!part || [".","..",".git"].includes(part))) return null;
    return {repo,path};
  } catch { return null; }
}

// These links cover a single complete indexed body. The caller must still check
// whether a specific statement answers the question and cites the relevant key.
export function passageRefs(row,rawRepo,base) {
  const refs=row.direct_refs, text=row.excerpt;
  if (!rawRepo || !Array.isArray(refs) || !refs.length || refs.length>2 || row.fact ||
      row.path.endsWith("/index.md") || ["index","profile","todo"].includes(row.type) ||
      typeof text!=="string" || /@valid\[|@supersedes\[|<!--|\x60|~~~|\\/.test(text)) return;
  const keys=new Set(Array.from(text.matchAll(footnote),m=>m[1]));
  if(keys.size!==refs.length||text.replace(footnote,"").includes("[^"))return;
  const checked=[];
  for(const entry of refs){
    const {key,resource}=entry??{};
    if(typeof key!=="string"||!/^src-[a-f0-9]{20}$/.test(key)||!keys.delete(key)||
       pinnedSource(resource,base)?.repo!==rawRepo||resource.length>400)return;
    checked.push({key,resource});
  }
  return checked;
}

export function explainPage(text,meta,repo,{claim_id,include_history,valid_at},rawRepo,base) {
  const clean=text.replace(/^---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/,"")
    .replace(/<!--[\s\S]*?(?:-->|$)/g,comment=>comment.replace(/[^\n]+/g," "));
  const lines=clean.split(/\r?\n/), candidates=[], byAnchor=new Map();
  const {defs,ambiguous}=scan(lines,undefined,(line,index,anchor)=>{
    if (!line.startsWith("- [") || line.length>960 || Array.from(line).length>480) return;
    const match=line.match(dated);
    if (!match) return;
    const [,kind,start,end,prior,statement]=match;
    const prose=statement.replace(/(\x60+).*?\1/g,"");
    const keys=[...new Set(Array.from(prose.matchAll(footnote),m=>m[1]))];
    if (!validDay(start) || (end && (!validDay(end) || end<=start)) || !keys.length || !prose.replace(footnote,"").trim()) return;
    const id="L"+(index+1);
    const candidate={claim_id:id,kind,start,end:end||null,anchor,prior,statement,keys};
    byAnchor.set(anchor,byAnchor.has(anchor)?null:candidate);
    candidates.push(candidate);
  });
  const sources=new Map();
  for (const source of Array.isArray(meta.sources)?meta.sources:[meta.sources]) {
    if (source && typeof source.id==="string") {
      sources.set(source.id,sources.has(source.id)?null:source.resource);
    }
  }
  const claims=[];
  let truncated=false,found=false;
  for (const candidate of candidates) {
    if (claim_id && candidate.claim_id!==claim_id) continue;
    found=true;
    // Keep the entire revision available to the history lookup. Only the
    // returned rows are limited by the half-open interval and the page cap.
    if (valid_at && (candidate.start>valid_at || (candidate.end && valid_at>=candidate.end))) continue;
    if (claims.length===24) { truncated=true; break; }
    const {prior,keys,...claim}=candidate;
    const direct_refs=[],premises=[],unresolved=[];
    for (const key of keys) {
      const resource=sources.get(key);
      const pin=key.startsWith("project-")
        ? pinnedSource(resource,"git-local:/") || pinnedSource(resource,"https://github.com")
        : pinnedSource(resource,base);
      const target=defs.has(key)?lines[defs.get(key)].match(definition)[2].trim():"";
      if (ambiguous.has(key) || !pin || (target!==resource && target!=="<"+resource+">")) {
        unresolved.push(key);
      } else if (pin.repo===repo) {
        if (wikiPath(pin.path)) premises.push({key,resource});
        else unresolved.push(key);
      } else if (pin.repo===rawRepo || key.startsWith("project-")) {
        direct_refs.push({key,resource});
      } else unresolved.push(key);
    }
    const row={...claim,direct_refs,premises,unresolved,state:unresolved.length?"unresolved":"cited"};
    if (include_history && prior) {
      const previous=byAnchor.get(prior);
      row.previous=previous && previous.start<claim.start && previous.prior!==claim.anchor
        ? previous.claim_id : null;
    }
    if (JSON.stringify(row).length>16384) throw new Problem(413,"Citation list too large. Use fetch.");
    claims.push(row);
  }
  if (claim_id && !found) throw new Problem(404,"Claim not found at this revision.");
  return {claims,truncated};
}

// A navigation cue within an existing authorized search. RRF is an ordering, not a confidence.
const generic=new Set(("progetto progetti project projects ultima ultime ultimi ultimo latest update aggiornamento aggiornamenti "+
  "decisione decisioni decision decisions idea idee ideas lavoro work stato status note notes come quando dove quale quali "+
  "what when where which about this that please with from della delle degli alla allo sul sulla sulle per che con una the and "+
  "precedente previous current nuova nuovo new team piano plan priorità priority memoria memory ricerca search").split(" "));
function terms(text) {
  return new Set((typeof text==="string"?text.normalize("NFKC").toLowerCase().match(/[\p{L}\p{N}]+/gu):null)
    ?.filter(t=>t.length>=3&&!generic.has(t))??[]);
}
// Strip question framing only for the additional semantic check. Keep the
// original short-title lookup independent of encoder calibration.
const questionWords=new Set((
  "how why who does are was were will would can could should our your their its has had have been before after into "+
  "need then these many much over whom during through between from them most did for out "+
  "chi cosa quanto perché perche devo posso sono del dal dai dei nel nella nelle gli alle uno nei prima dopo quello "+
  "era mia mio tuo dalla quella viene questo "+
  "qué cómo por para los las una dónde que cuándo quién como uma são dos das com onde quando qual quem"
).split(" "));

export function topicMatch(query,rows,relaxed=false) {
  const [first,...rest]=rows;
  if(!first || first.path.endsWith("/index.md") || ["index","profile","todo"].includes(first.type) ||
     /@valid\[|@supersedes\[/.test(first.excerpt))return false;
  const words=[...terms(query)];
  const covers=(tokens,keys)=>keys.every(t=>tokens.has(t));
  const rival=keys=>rest.some(r=>covers(terms([r.title,r.excerpt].join(" ")),keys));
  const excerpt=terms(first.excerpt);
  if(!relaxed && words.length>=2 && words.length<=6 &&
     covers(terms(first.title),words) && covers(excerpt,words))return !rival(words);

  // The SQL ranker alone can attest to the E5 lead over the whole candidate
  // pool. Neither an RRF score nor the absence of rivals in a short list can.
  if(first.topic_support!==true || !rest.length || first.fact || query.length>512 ||
     /["“”«»0-9\r\n]|\b(?:AND|OR|NOT)\b/u.test(query))return false;
  const keys=words.filter(t=>!questionWords.has(t));
  if(keys.length<2 || keys.length>10)return false;
  const matches=keys.filter(t=>excerpt.has(t)).length;
  return matches>=2 && matches>=0.7*keys.length && !rival(keys);
}

// A model is an ordered selection of complete, cited Wiki lines. The recipe
// stores no answers. Bind each slot to its section, surrounding text and Git
// evidence so moving a paragraph cannot silently select its neighbour.
export async function modelSection(text,meta,rawRepo,selector,day,base) {
  const {anchor,lines:offsets}=selector??{};
  if(!limitedText(anchor,256)||!Array.isArray(offsets)||!offsets.length||offsets.length>6||
     !offsets.every((n,i)=>Number.isInteger(n)&&n>0&&(!i||n>offsets[i-1])))return null;
  const header=text.match(/^---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/)?.[0];
  if(!header||!rawRepo||!Array.isArray(meta.sources))return null;
  const body=text.slice(header.length).replace(/<!--[\s\S]*?(?:-->|$)/g,s=>s.replace(/[^\n]+/g," "));
  const lines=body.split(/\r?\n/), headerLines=header.split("\n").length;
  const eligible=new Set();
  let replaced=false, next=Infinity;
  const {start,end,defs,ambiguous}=scan(lines,anchor,(line,index,section)=>{
    if(section===anchor)eligible.add(index);
    else if(eligible.size)next=Math.min(next,index);
    if(line.includes("@supersedes[#"+anchor+"]"))replaced=true;
  });
  if(replaced)return null;
  const evidence=[], quotes=[lines[start]], layout=lines.slice(start,Math.min(end,next));
  for(const n of offsets){
    const i=start+n,line=lines[i];
    if(i>=end||!eligible.has(i)||!line.trim()||/^(?: {4}|\t|#)/.test(line)||
       definition.test(line)||line.length>1600)return null;
    const fact=line.match(dated);
    if(fact){
      if(!validDay(fact[2])||fact[2]>day||fact[3]&&(!validDay(fact[3])||fact[3]<=day))return null;
    }else if(/@valid\[|@supersedes\[|^- \[(decision|preference)\]/.test(line))return null;
    const cited=line.match(/(?:[ \t]+\[\^src-[a-f0-9]{20}\])+[ \t]*$/);
    if(!cited)return null;
    const prose=line.slice(0,cited.index).trim();
    if(!prose||prose.includes("[^")||prose.includes("<!--"))return null;
    const keys=[];
    for(const [,key] of cited[0].matchAll(footnote)){
      const matches=meta.sources.filter(s=>s?.id===key);
      if(matches.length!==1||ambiguous.has(key))return null;
      const resource=matches[0].resource;
      if(pinnedSource(resource,base)?.repo!==rawRepo||lines[defs.get(key)]!=="[^"+key+"]: <"+resource+">")return null;
      evidence.push([key,resource]);
      keys.push(key);
    }
    // Only the wording may change automatically. Keep temporal boundaries,
    // type and previous-claim references part of the reviewed layout.
    layout[n]=[keys,fact?fact.slice(1,5):null];
    quotes.push("L"+(headerLines+i)+" · "+prose);
  }
  return {quotes,hash:await digest(JSON.stringify([layout,evidence]))};
}
