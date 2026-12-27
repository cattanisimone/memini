import { Problem, digest, hexSHA, json, limitedText, object, parseForget, requireInput, wikiPath } from "./util.mjs";

import {explainPage, modelSection, passageRefs, projectPage, searchOptions, topicMatch, validDay} from "./retrieval.mjs";

import {observeSearch} from "./search-shadow.mjs";

const sizeLimit = 1024 * 1024;
function checkedBase(value) {
  if (value === undefined || value === "https://github.com" || value === "https://github.com/") return "https://github.com";
  const match=typeof value==="string" && value.match(/^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})\/git\/?$/);
  if (!match || Number(match[1])>65535) throw new Error("Invalid source URL base");
  return value.replace(/\/$/,"");
}
// Strip only a recognized question frame. Keep the entire reference and any
// supplied title words. No stemming, partial numeric match or embedding call.
function referenceQuestion(input) {
  const text=input.trim();
  if(text.length>180 || /\b(?:AND|OR|NOT)\b/.test(text)) return null;
  const intro=/^(?:(?:che )?cosa sai di|parlami di|qual è lo stato di|what do you know about|tell me about|what is the status of|¿?qué sabes de|o que sabes sobre|o que você sabe sobre) +/iu;
  if(!intro.test(text)) return null;
  const subject=text.replace(intro,"").replace(/[?.!?]+$/u,"").trim();
  return /^[a-z]{1,10}-?[0-9]{1,10}(?:\.[0-9]{1,6}){0,3}(?: +[\p{L}]{2,32}){0,6}$/iu.test(subject)?subject:null;
}

function frontmatter(markdown, parseYaml) {
  const match = markdown.match(/^---\r?\n([\s\S]*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/);
  if (!match) return {};
  try {
    const data = parseYaml(match[1]);
    if (data === null) return {};
    if (!object(data)) throw Error();
    return data;
  } catch { throw new Problem(503,"Cannot verify document metadata."); }
}
function blocked(entries,path,meta,markdown) {
  if (!entries.length) return false;
  function collect(value, result = new Set()) {
    if (typeof value === "string") result.add(value);
    else if (Array.isArray(value)) value.forEach(v=>collect(v,result));
    else if (object(value)) Object.values(value).forEach(v=>collect(v,result));
    return result;
  }
  const sources = collect(meta.sources);
  const depends = collect(meta.depends_on);
  return entries.some(e =>
    e.paths.some(p => path === p || sources.has(p) || depends.has(p)) ||
    e.page_ids.some(id => meta.id === id || meta.page_id === id || depends.has(id)) ||
    e.evidence_ids.some(id => sources.has(id) || markdown.includes(id))
  );
}

export function brainTools({wiki,raw,embed,searchDB,contextDB,shadow,report=(_summary)=>{},parseYaml,projects,forgetWriters = [],sourceBase="https://github.com"}) {
  const origin=checkedBase(sourceBase);
  const sourcePage=(repo,path,sha) =>
    origin + "/" + repo + "/blob/" + sha + "/" + path.split("/").map(encodeURIComponent).join("/");
  let cachedPolicy;
  async function policy() {
    const sha = await wiki.head();
    if (cachedPolicy?.sha === sha) return cachedPolicy;
    const bytes = await wiki.read(".brain/forget.json",sha);
    cachedPolicy = {sha,hash:await digest(bytes ?? new Uint8Array()),entries:parseForget(bytes)};
    return cachedPolicy;
  }
  async function stillCurrent(expected) {
    if (await wiki.head() === expected.sha) return true;
    if ((await policy()).hash !== expected.hash) {
      throw new Problem(503,"The current forgetting policy changed. Retry.");
    }
  }

  async function fetchPage(args, explanation) {
    let path=args.path, sha=args.sha;
    if (args.id !== undefined) {
      requireInput(path === undefined && sha === undefined && typeof args.id === "string",
        "Use either id or path/sha.");
      const sep=args.id.indexOf(":");
      if (sep === 40 && hexSHA(args.id.slice(0,40))) {
        sha=args.id.slice(0,40); path=args.id.slice(41);
      } else path=args.id;
    }
    requireInput(wikiPath(path) && (sha === undefined || hexSHA(sha)),"Expected wiki/*.md and optionally a full commit SHA.");
    const active = await policy();
    sha ??= active.sha;
    if (sha !== active.sha && active.entries.length > 0) {
      throw new Problem(409,"Historical fetch is unavailable while forgetting directives are active.");
    }
    const seen = new Set();
    let redirects;
    for (let i=0;i<16;i++) {
      if (seen.has(path)) throw new Problem(409,"Invalid redirect cycle.");
      seen.add(path);
      if (active.entries.some(e => e.paths.includes(path))) throw new Problem(404,"Page not found.");
      const bytes=await wiki.read(path,sha,sizeLimit);
      if (bytes !== null) {
        const text=new TextDecoder("utf-8",{fatal:true}).decode(bytes);
        const meta=frontmatter(text,parseYaml);
        if (blocked(active.entries,path,meta,text)) throw new Problem(404,"Page not found.");
        if (explanation) {
          const result=explainPage(text,meta,wiki.repo,explanation,raw?.repo,origin);
          await stillCurrent(active);
          return {id:sha+":"+path,...result};
        }
        await stillCurrent(active);
        const title=typeof meta.title==="string" ? meta.title :
          (text.match(/^#\s+(.+)$/m)?.[1] || path);
        return {id:sha+":"+path,title,...projectPage(text,meta,args,origin),url:sourcePage(wiki.repo,path,sha),path,sha};
      }
      if (!redirects) {
        const rawRedirects=await wiki.read(".brain/redirects.json",sha);
        if (!rawRedirects) break;
        const obj=json(rawRedirects);
        if (obj.version !== 1 || !object(obj.paths)) throw new Problem(503,"Unrecognized redirect registry.");
        redirects=obj.paths;
      }
      const next = Object.hasOwn(redirects,path) ? redirects[path] : null;
      if (!next) break;
      if (!wikiPath(next)) throw new Problem(503,"Invalid redirect target.");
      path=next;
    }
    throw new Problem(404,"Page not found.");
  }

  async function explain(args) {
    const {id,claim_id,include_history,valid_at}=args;
    requireInput(typeof id==="string" && id[40]===":" && hexSHA(id.slice(0,40)) && wikiPath(id.slice(41)) &&
      (claim_id===undefined || (typeof claim_id==="string" && /^L[1-9]\d{0,6}$/.test(claim_id))) &&
      (valid_at===undefined || validDay(valid_at)) &&
      (include_history===undefined || typeof include_history==="boolean"),"Expected a pinned Wiki ID, optional claim selector and optional ISO day.");
    return fetchPage({id},args);
  }

  // Explicit read only. One pinned snapshot, no model invocation, index
  // request, background writer or content cache. Never return a partial view.
  async function mentalModel(id) {
    const active=await policy();
    const unavailable=()=>new Problem(409,"Model unavailable or needs review. Use ordinary Wiki search.");
    const bytes=await wiki.read(".brain/mental-models.json",active.sha,32768);
    if(!bytes)throw unavailable();
    const file=json(bytes),key=id.slice("brain:model:".length);
    if(file?.version!==1||!object(file.models)||!Object.hasOwn(file.models,key))throw unavailable();
    const model=file.models[key];
    if(!object(model)||!limitedText(model.context,128)||!Array.isArray(model.pages)||
       !model.pages.length||model.pages.length>3)throw unavailable();
    const day=new Date().toISOString().slice(0,10), seen=new Set(), output=[];
    let first;
    for(const page of model.pages){
      if(!object(page)||!wikiPath(page.path)||page.path.split("/").length>5||
         !limitedText(page.id,256)||seen.has(page.id)||!Array.isArray(page.sections)||
         !page.sections.length||page.sections.length>4||
         active.entries.some(e=>e.paths.includes(page.path)||e.page_ids.includes(page.id)))throw unavailable();
      seen.add(page.id);
      const data=await wiki.read(page.path,active.sha,128*1024);
      if(!data)throw unavailable();
      const text=new TextDecoder("utf-8",{fatal:true}).decode(data);
      const meta=frontmatter(text,parseYaml);
      if(meta.id!==page.id||meta.context!==model.context||
         !["active","current",undefined].includes(meta.status)||
         (meta.depends_on!==undefined&&(!Array.isArray(meta.depends_on)||meta.depends_on.length))||
         blocked(active.entries,page.path,meta,text))throw unavailable();
      const url=sourcePage(wiki.repo,page.path,active.sha);
      first??=url;
      output.push(url);
      for(const section of page.sections){
        let part;
        try { part=await modelSection(text,meta,raw?.repo,section,day,origin); }
        catch(error) {
          if(error instanceof Problem && error.status===404)throw unavailable();
          throw error;
        }
        if(!part||part.hash!==section.hash)throw unavailable();
        output.push(...part.quotes);
      }
    }
    const text=output.join("\n");
    if(text.length>5000||!await stillCurrent(active)||day!==new Date().toISOString().slice(0,10))throw unavailable();
    return {id,title:"Mental model · "+key,url:first,text};
  }

  // Older ChatGPT schema snapshots accept only a query and a page ID.
  // These explicit read variants share the native handlers and policy checks.
  async function fetchRead(args) {
    if(typeof args.id!=="string" || !args.id.startsWith("brain:")) return fetchPage(args);
    if(/^brain:model:[a-z][a-z0-9-]{0,47}$/.test(args.id)){
      requireInput(Object.keys(args).length===1,"Use a model ID alone.");
      return mentalModel(args.id);
    }
    const match=/^brain:(compact|context|changes):([a-f0-9]{40})(?::(wiki\/[^\r\n]*?\.md)(?:#([^\r\n]*))?)?$/u.exec(args.id);
    requireInput(match && Object.keys(args).length===1 && args.id.length<=6300,"Invalid Brain read ID.");
    const [,op,sha,path,section]=match;
    if(op==="compact"){
      requireInput(wikiPath(path),"Expected a pinned page.");
      return fetchPage({path,sha,view:"compact",section});
    }
    const graph=op==="context";
    requireInput(graph?!!contextDB && wikiPath(path) && section===undefined:!!wiki.compare && path===undefined,
      "Unsupported read or invalid reference.");
    const result=graph?await context({id:sha+":"+path}):await changes({after:sha});
    const url=graph?sourcePage(wiki.repo,path,sha):origin+"/"+wiki.repo+"/commit/"+result.wiki_sha;
    return {id:args.id,title:graph?"Wiki context":"Wiki changes",url,text:JSON.stringify(result)};
  }

  async function search(args) {
    const started=performance.now();
    let {query,filters={}}=args;
    if(typeof query==="string" && query.startsWith("brain:filters ")){
      const cut=query.indexOf("\n");
      requireInput(cut>14 && cut<1024 && object(filters),"Expected one filter line followed by a question.");
      let extra;
      try { extra=JSON.parse(query.slice(14,cut)); } catch { throw new Problem(400,"Invalid filters JSON."); }
      requireInput(object(extra) && Object.keys(extra).every(k=>
        ["project","type","kind","valid_at","include_indexes","group_by"].includes(k) && !Object.hasOwn(filters,k)),
        "Pass context, limit and mode in filters and do not repeat keys.");
      filters={...filters,...extra};
      query=query.slice(cut+1);
    }
    requireInput(limitedText(query,4000) && object(filters),"Expected query and optional filters.");
    const {context,limit,mode,options,alternate}=searchOptions(filters);
    const active=await policy();
    const precise=/[0-9"“”]/.test(query);
    // Page vectors describe whole passages, never an isolated dated assertion.
    const dated=Boolean(options.kind || options.valid_at);
    const vector=mode==="hybrid" && !precise && !dated ? await embed(query) : null;
    const params={p_query:query,p_embedding:vector?.embedding ? JSON.stringify(vector.embedding):null,
      p_profile:vector?.profile??null,p_limit:limit,p_context:context,p_forget_hash:active.hash,p_filters:options};
    let reason=mode==="hybrid" && !vector?.embedding ? (precise?"exact_query":dated?"fact_filter":vector?.reason||"unavailable"):undefined;
    let data;
    try { data=await searchDB(params); }
    catch (err) {
      if(!params.p_embedding || err?.code!=="profile_mismatch") throw err;
      reason="profile_mismatch";
      data=await searchDB({...params,p_embedding:null,p_profile:null});
    }
    let recovered=false;
    if(precise && !dated && !options.include_indexes && options.group_by!=="passage" &&
       data?.wiki_sha===active.sha && data.metadata_ready===true &&
       Array.isArray(data.results) && data.results.length===0) {
      const subject=referenceQuestion(query);
      if(subject) {
        const retry=await searchDB({...params,p_query:subject});
        if(retry?.wiki_sha!==data.wiki_sha) throw new Problem(409,"Refresh the search after an index change.");
        data=retry;
        recovered=true;
      }
    }
    let rows=Array.isArray(data)?data:data?.results;
    if (!Array.isArray(rows) || (!Array.isArray(data) && !hexSHA(data.wiki_sha)) ||
        rows.some(r=>!object(r)||!wikiPath(r.path)||!hexSHA(r.wiki_sha)||
          (data.wiki_sha && r.wiki_sha!==data.wiki_sha))) throw new Problem(503,"Invalid search response.");
    const current=await stillCurrent(active);
    const diagnostics={requested_mode:mode,mode:vector?.embedding && !reason?"hybrid":"lexical",
      fallback_reason:reason,relaxed:recovered||data.relaxed===true,metadata_ready:data.metadata_ready};
    report({...diagnostics,result_count:rows.length});
    if(shadow && current && data.wiki_sha===active.sha && data.metadata_ready===true) {
      observeSearch({shadow,params,data,diagnostics,alternate,searchDB,embed,
        elapsed:Math.round(performance.now()-started),
        current:()=>stillCurrent(active),
        verify:async row=>{
          if(active.entries.some(entry=>entry.paths.includes(row.path))) return false;
          const bytes=await wiki.read(row.path,active.sha,sizeLimit);
          if(!bytes) return false;
          const text=new TextDecoder("utf-8",{fatal:true}).decode(bytes);
          const meta=frontmatter(text,parseYaml);
          return row.path==="wiki/concepts/synthesis-"+meta.reflection_topic+".md" &&
            meta.id==="synthesis-"+meta.reflection_topic && meta.type==="concept" &&
            [undefined,"current","active"].includes(meta.status) && meta.context===row.context &&
            /^[a-f0-9]{64}$/.test(meta.reflection_version) && /^[a-f0-9]{64}$/.test(meta.reflection_stamp) &&
            Array.isArray(meta.depends_on) && new Set(meta.depends_on).size>=2 &&
            meta.depends_on.every(id=>limitedText(id,512)) &&
            Array.isArray(meta.sources) && meta.sources.length>=2 &&
            !blocked(active.entries,row.path,meta,text);
        }});
    }
    const currentHybrid=current&&data.wiki_sha===active.sha&&diagnostics.mode==="hybrid"&&
      data.metadata_ready===true&&!dated&&!precise&&options.group_by!=="passage"&&!options.include_indexes;
    // Relaxed matches can help navigation, never the direct citation shortcut.
    const complete=currentHybrid&&data.relaxed===false;
    if (current && !dated && !precise) {
      // Preserve direct historical access. Keep inactive reminders behind current answers.
      const inactive = r => r.type==="todo" && /^\[todo:(done|cancelled|satisfied|withdrawn|historical)\]/.test(r.excerpt);
      rows = rows.slice().sort((a,b)=>Number(inactive(a))-Number(inactive(b)));
    }
    const hint=currentHybrid&&limit>=3&&typeof data.relaxed==="boolean"&&topicMatch(query,rows,data.relaxed);
    return {...diagnostics,wiki_sha:data.wiki_sha??rows[0]?.wiki_sha,results:rows.map((r,i)=>({
      direct_refs:complete&&i<3?passageRefs(r,raw?.repo,origin):undefined,
      ...(hint&&i===0?{recall_hint:"topic"}:{}),
      id:r.wiki_sha+":"+r.path,title:r.title,url:sourcePage(wiki.repo,r.path,r.wiki_sha),
      path:r.path,sha:r.wiki_sha,section:r.anchor,excerpt:r.excerpt,context:r.context,score:r.score,
      type:r.type,fact:r.fact,
      compact_id:"brain:compact:"+r.wiki_sha+":"+r.path+(r.anchor?"#"+r.anchor:""),
      ...(contextDB?{context_id:"brain:context:"+r.wiki_sha+":"+r.path}:{})
    }))};
  }

  async function context({id,limit=8}) {
    requireInput(typeof id==="string" && hexSHA(id.slice(0,40)) && id[40]===":" && wikiPath(id.slice(41)) &&
      Number.isInteger(limit) && limit>0 && limit<=20,"Expected a revision-pinned page ID and limit 1..20.");
    const active=await policy(),sha=id.slice(0,40);
    if(active.entries.length && active.sha!==sha) throw new Problem(409,"Refresh the search before reading context.");
    const data=await contextDB({p_path:id.slice(41),p_sha:sha,p_forget_hash:active.hash,p_limit:limit});
    await stillCurrent(active);
    if(data?.state==="revision_mismatch" && hexSHA(data.wiki_sha))
      return {state:data.state,wiki_sha:data.wiki_sha,related:[]};
    if(data?.state==="missing") throw new Problem(404,"Page not found.");
    if(data?.state!=="ready" || data.wiki_sha!==sha || !Array.isArray(data.related) ||
      data.related.length>limit || data.related.some(r=>!wikiPath(r?.path) || typeof r.title!=="string"))
      throw new Problem(503,"Invalid context response.");
    return {state:"ready",wiki_sha:sha,related:data.related.map(({path,title,reason,relation})=>({
      id:sha+":"+path,title,path,reason,url:sourcePage(wiki.repo,path,sha),
      ...(["links_to","linked_from"].includes(reason) && ["part_of","instance_of","related_to"].includes(relation) ? {relation} : {})
    }))};
  }

  async function changes({after}) {
    requireInput(hexSHA(after),"Expected a full Wiki commit SHA.");
    const active=await policy();
    const reset={state:"reset_required",wiki_sha:active.sha,changes:[]};
    if(active.entries.length) return reset;
    let files=[];
    if(after!==active.sha) {
      const earlier=await wiki.read(".brain/forget.json",after).catch(error=>{
        if(error.status===404) return undefined;
        throw error;
      });
      if(earlier===undefined || await digest(earlier??new Uint8Array())!==active.hash) return reset;
      files=await wiki.compare(after,active.sha);
    }
    await stillCurrent(active);
    if(!Array.isArray(files)) return reset;
    return {state:"ready",wiki_sha:active.sha,changes:files.filter(f=>wikiPath(f.filename))
      .map(f=>({path:f.filename,status:f.status,...(f.status==="renamed" && wikiPath(f.previous_filename)?
        {from:f.previous_filename}:{})}))};
  }

  async function capture(args,principal) {
    const {kind,key,payload}=args;
    requireInput(typeof kind==="string" && /^[a-z][a-z0-9_-]{0,47}$/.test(kind) &&
      limitedText(key,256) && payload!==undefined,"Expected kind, payload and idempotency key.");
    function checkData(value,depth) {
      requireInput(depth <= 48,"Payload exceeds the nesting limit.");
      if (Array.isArray(value)) { value.forEach(v=>checkData(v,depth+1)); return; }
      if (!object(value)) return;
      for (const [k,v] of Object.entries(value)) {
        if (k === "attachments" && Array.isArray(v)) {
          requireInput(v.every(a => object(a) &&
            Object.keys(a).every(field => ["id","name","filename","url","uri","mime_type","size","description"].includes(field)) &&
            ![a.url,a.uri].some(u=>typeof u==="string" && u.toLowerCase().startsWith("data:"))),
            "Attachments may only contain metadata and links.");
        }
        checkData(v,depth+1);
      }
    }
    checkData(payload,0);
    const writer=await digest(principal.issuer+"\n"+principal.subject);
    if (kind==="forget") {
      if (!forgetWriters.includes(writer)) throw new Problem(403,"Writer cannot submit a forgetting directive.");
      const fields=["evidence_ids","page_ids","paths"];
      requireInput(object(payload) && Object.keys(payload).every(k=>fields.includes(k)) &&
        fields.every(k=>payload[k]===undefined || (Array.isArray(payload[k]) && payload[k].length<=128 &&
          payload[k].every(v=>k==="paths"?wikiPath(v):limitedText(v,2048)))) &&
        fields.some(k=>payload[k]?.length),"Provide stable references for the forgetting directive.");
    }
    return await raw.capture(writer,kind,key,payload);
  }
  const base={search,fetch:fetchRead,capture,explain,...(contextDB?{context}:{}),...(wiki.compare?{changes}:{})};
  if (!projects) return base;
  async function gatedProject(read,args) {
    const active=await policy();
    const files=new Set(), blobs=new Set();
    for (const directive of active.entries) {
      for (const id of directive.evidence_ids) {
        const citation=/^project-([a-f0-9]{32})-([a-f0-9]{40})-[a-f0-9]{20}$/.exec(id);
        if (citation) { files.add(citation[1]); blobs.add(citation[2]); }
        if (/^project-file-[a-f0-9]{32}$/.test(id)) files.add(id.slice(13));
        if (/^project-blob-[a-f0-9]{40}$/.test(id)) blobs.add(id.slice(13));
        if (/^project-[a-f0-9]{20}$/.test(id)) {
          throw new Problem(409,"Cannot resolve an opaque project forgetting directive.");
        }
      }
    }
    const hidden=files.size || blobs.size ? (file,blob)=>files.has(file)||blobs.has(blob) : undefined;
    const result=await read(args,hidden);
    await stillCurrent(active);
    return result;
  }
  return {...base,project_list:projects.project_list,
    project_history:args=>gatedProject(projects.project_history,args),
    project_tree:args=>gatedProject(projects.project_tree,args),
    project_fetch:args=>gatedProject(projects.project_fetch,args)};
}
