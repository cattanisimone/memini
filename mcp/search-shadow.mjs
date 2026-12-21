// Read-only experiments. A candidate list stays inside the evaluator and can
// never become the MCP response or acquire direct citation privileges.
import {object, wikiPath} from "./util.mjs";

const months = "January February March April May June July August September October November December".split(" ");
const italian = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split(" ");
const monthNames = new Set([...italian, ...months.map(m=>m.toLowerCase())]);
const literal = q => /["“”«»\r\n]|\b(?:AND|OR|NOT)\b|(?:^|\s)['‘][^'’\n]+['’](?=\s|$|[?.!])/u.test(q);
const synthesis = row => /^wiki\/concepts\/synthesis-[a-f0-9]{24}\.md$/.test(row.path);

export function referenceVariants(query) {
  if (!/\d/u.test(query) || literal(query) || query.length>512) return [];
  const tokens=query.match(/[\p{L}\p{N}_]+(?:[-–.\/][\p{L}\p{N}_]+)*/gu) ?? [];
  if (tokens.length<4) return [];
  const keep=tokens.filter((w,i)=>/\d/.test(w) || monthNames.has(w.toLowerCase()) ||
    (i>0 && /^\p{Lu}/u.test(w) && w.length>1));
  if (keep.length===tokens.length ||
      !keep.some(w=>/\p{L}/u.test(w) && !monthNames.has(w.toLowerCase()))) return [];
  const translated=keep.map(w=>months[italian.indexOf(w.toLowerCase())] ?? w);
  return [...new Set([keep.join(" "),translated.join(" ")])];
}

function unique(rows,limit) {
  const seen=new Set();
  return rows.filter(r=>!seen.has(r.path) && seen.add(r.path)).slice(0,limit);
}

export function referenceRanking(lists,limit) {
  const merged=[];
  for(let i=0;i<limit;i++) for(const list of lists) if(list[i]) merged.push(list[i]);
  return unique(merged,limit);
}

// Pure ranking shared with the regression replay. The first two stay fixed.
export function synthesisRanking(rows,second,limit) {
  if(limit<3 || rows.length<2 || rows.slice(0,3).some(synthesis)) return {rows,source:"unchanged"};
  const local=rows.slice(3,5).find(synthesis);
  if(!local && !second) return {rows,source:"lookup"};
  const candidate=local ?? second.slice(0,3).find(synthesis);
  if(!candidate) return {rows,source:"absent"};
  return {rows:unique([...rows.slice(0,2),candidate,...rows.slice(2)],limit),
    source:local?"local":"alternate",candidate};
}

function plan({params,data,diagnostics,alternate,shadow}) {
  const {p_query:q,p_filters:f,p_limit:limit}=params;
  if (diagnostics.requested_mode!=="hybrid" || limit<1 || !data.metadata_ready ||
      f.kind || f.valid_at || f.include_indexes || f.group_by==="passage" || literal(q)) return;
  if(shadow.numeric && !data.results.length && diagnostics.fallback_reason==="exact_query") {
    const variants=referenceVariants(q);
    if(variants.length) return {arm:"numeric",variants};
  }
  if(shadow.synthesis && alternate && alternate.trim()!==q.trim() && !literal(alternate) &&
     !/\d/.test(q+alternate) && limit>=3 && data.relaxed===true &&
     diagnostics.mode==="hybrid" && !diagnostics.fallback_reason && params.p_profile) {
    return {arm:"synthesis",variants:[alternate]};
  }
}

export function observeSearch(input) {
  const {shadow,params,data,searchDB,embed,verify,current}=input;
  if(!shadow?.defer) return;
  const experiment=plan(input);
  if(!experiment) return;
  const {arm,variants}=experiment;
  // A busy or unavailable scheduler simply declines the comparison.
  try { shadow.defer(async()=>{
    const start=performance.now();
    let calls=0, encodings=0, count=0, outcome="discarded";
    async function lookup(q,vector) {
      calls++;
      const v=await searchDB({...params,p_query:q,p_embedding:vector?JSON.stringify(vector.embedding):null,
        p_profile:vector?.profile??null});
      if(v?.wiki_sha!==data.wiki_sha || v.metadata_ready!==true || !Array.isArray(v.results) ||
         v.results.length>params.p_limit || v.results.some(r=>!object(r)||!wikiPath(r.path)||
           r.wiki_sha!==data.wiki_sha || (params.p_context!==null && r.context!==params.p_context) ||
           (params.p_filters.type && r.type!==params.p_filters.type))) throw Error("snapshot");
      return v.results;
    }
    try {
      if(arm==="numeric") {
        const lists=[];
        for(const q of variants) lists.push(await lookup(q,null));
        const rows=referenceRanking(lists,params.p_limit);
        count=rows.length;
        outcome=!count?"absent":variants[0].includes(" ")?"candidates":"single_reference";
      } else {
        let rank=synthesisRanking(data.results,null,params.p_limit);
        if(rank.source==="lookup") {
          encodings++;
          const vector=await embed(variants[0]);
          if(!vector?.embedding || vector.profile!==params.p_profile) throw Error("profile");
          rank=synthesisRanking(data.results,await lookup(variants[0],vector),params.p_limit);
        }
        if(rank.candidate && !await verify(rank.candidate)) throw Error("metadata");
        count=rank.rows.length;
        outcome=rank.source;
      }
      if(!await current()) outcome="discarded";
    } catch { outcome="discarded"; }
    // Never log questions, IDs, paths, scores, vectors, excerpts or errors.
    try { shadow.report({arm,outcome,lookups:calls,encodings,
      result_count:outcome==="discarded"?0:count,baseline_count:data.results.length,
      position:["local","alternate"].includes(outcome)?3:0,
      baseline_ms:input.elapsed,shadow_ms:Math.round(performance.now()-start)}); } catch {}
  }); } catch {}
}
