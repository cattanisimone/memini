import { Problem, digest, hexSHA, json, limitedText, object, parseForget, requireInput, wikiPath } from "./util.mjs";

const sizeLimit = 1024 * 1024;
const githubPage = (repo,path,sha) =>
  "https://github.com/" + repo + "/blob/" + sha + "/" + path.split("/").map(encodeURIComponent).join("/");
function frontmatter(markdown, parseYaml) {
  const match = markdown.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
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

export function brainTools({wiki,raw,embed,searchDB,parseYaml,projects,forgetWriters = []}) {
  let cachedPolicy;
  async function policy() {
    const sha = await wiki.head();
    if (cachedPolicy?.sha === sha) return cachedPolicy;
    const bytes = await wiki.read(".brain/forget.json",sha);
    cachedPolicy = {sha,hash:await digest(bytes ?? new Uint8Array()),entries:parseForget(bytes)};
    return cachedPolicy;
  }
  async function stillCurrent(expected) {
    if (await wiki.head() === expected.sha) return;
    if ((await policy()).hash !== expected.hash) {
      throw new Problem(503,"The current forgetting policy changed. Retry.");
    }
  }

  async function fetchPage(args) {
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
        await stillCurrent(active);
        const title=typeof meta.title==="string" ? meta.title :
          (text.match(/^#\s+(.+)$/m)?.[1] || path);
        return {id:sha+":"+path,title,text,url:githubPage(wiki.repo,path,sha),path,sha};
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

  async function search(args) {
    const {query,filters={}}=args;
    requireInput(limitedText(query,4000) && object(filters),"Expected query and optional filters.");
    requireInput(Object.keys(filters).every(k=>["context","limit","mode"].includes(k)),"Unknown search filter.");
    const {context=null,limit=10,mode="hybrid"}=filters;
    requireInput((context===null || limitedText(context,256)) && Number.isInteger(limit) &&
      limit>=1 && limit<=50 && ["hybrid","lexical"].includes(mode),"Invalid context, limit or mode.");
    const active=await policy();
    const vector=mode==="hybrid" ? await embed(query) : null;
    const rows=await searchDB({p_query:query,p_embedding:vector ? JSON.stringify(vector.embedding):null,
      p_profile:vector ? vector.profile:null,p_limit:limit,p_context:context,p_forget_hash:active.hash});
    if (!Array.isArray(rows) || rows.some(r=>!object(r)||!wikiPath(r.path)||!hexSHA(r.wiki_sha))) {
      throw new Problem(503,"Invalid search response.");
    }
    await stillCurrent(active);
    return {mode:vector ? "hybrid":"lexical",results:rows.map(r=>({
      id:r.wiki_sha+":"+r.path,title:r.title,url:githubPage(wiki.repo,r.path,r.wiki_sha),
      path:r.path,sha:r.wiki_sha,section:r.anchor,excerpt:r.excerpt,context:r.context,score:r.score
    }))};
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
  if (!projects) return {search,fetch:fetchPage,capture};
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
  return {search,fetch:fetchPage,capture,project_list:projects.project_list,
    project_history:args=>gatedProject(projects.project_history,args),
    project_tree:args=>gatedProject(projects.project_tree,args),
    project_fetch:args=>gatedProject(projects.project_fetch,args)};
}
