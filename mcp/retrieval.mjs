import {Problem, limitedText, requireInput} from "./util.mjs";

export function searchOptions(filters) {
  const {context=null,limit=10,mode="hybrid",...options}=filters;
  requireInput((context===null || limitedText(context,256)) && Number.isInteger(limit) &&
    limit>=1 && limit<=50 && ["hybrid","lexical"].includes(mode),"Invalid context, limit or mode.");
  for (const [k,v] of Object.entries(options)) {
    const ok=k==="valid_at" ? typeof v==="string" && /^\d{4}-\d\d-\d\d$/.test(v) && !v.startsWith("0000") &&
        Number.isFinite(Date.parse(v)) && new Date(v).toISOString().slice(0,10)===v :
      k==="include_indexes" ? typeof v==="boolean" :
      k==="group_by" ? ["page","passage"].includes(v) :
      k==="kind" ? ["decision","preference"].includes(v) :
      ["project","type"].includes(k) && limitedText(v,160);
    requireInput(ok,"Unknown or invalid search filter.");
  }
  return {context,limit,mode,options};
}

const footnote=/\[\^([a-zA-Z0-9._:-]+)\]/g;
const definition=/^\[\^([a-zA-Z0-9._:-]+)\]:\s*(\S.*)$/;

// Mirror wiki_index.sections, including repeated Unicode headings and fenced code.
function scan(lines,section) {
  let fence="",start=section===undefined || section===""?0:-1,end=lines.length,level=0;
  const ids=new Set(),defs=new Map(),refs=new Map();
  let ambiguous=false;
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
      if (slug===section && start<0) { start=i; level=h[1].length; }
    }
    const def=line.match(definition);
    if (def) {
      if (defs.has(def[1]) || /^( {4}|\t)/.test(lines[i+1]||"")) ambiguous=true;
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

export function projectPage(text,meta,{view="full",section}) {
  requireInput(["full","compact"].includes(view) &&
    (section===undefined || typeof section==="string" && section.length<=4096),"Invalid view or section.");
  if(view==="full" && section===undefined) return {text};
  const header=text.match(/^---\r?\n[\s\S]*?\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/)?.[0]||"";
  const lines=text.slice(header.length).split(/\r?\n/);
  const {start,end,defs,refs,ambiguous}=scan(lines,section);
  const missing=[...refs.keys()].some(id=>!defs.has(id));
  const hasSources=Array.isArray(meta.sources)?meta.sources.length>0:Boolean(meta.sources);
  if (ambiguous || missing || (hasSources && !refs.size)) {
    return {text,view:"full",fallback_reason:"preserve_provenance",sources_omitted:false};
  }
  const compact=view==="compact";
  const metadata=Object.fromEntries(["id","page_id","title","type","context","classification","status","date"]
    .filter(k=>Object.hasOwn(meta,k)).map(k=>[k,meta[k]]));
  const prefix=compact && header?"---\n"+JSON.stringify(metadata)+"\n---\n":header;
  const body=lines.slice(start,end);
  for (const id of refs.keys()) {
    const i=defs.get(id);
    if(i<start || i>=end) body.push("",lines[i]);
  }
  return {text:prefix+body.join("\n"),view,section,sources_omitted:compact && hasSources};
}
