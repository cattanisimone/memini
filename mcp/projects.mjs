import { Problem, digest, hexSHA, limitedBytes, object, requireInput } from "./util.mjs";


const pageSize = 50;
const maxBlob = 128 * 1024;
const maxText = 8 * 1024;
const reservedNames = ["memini-raw", "memini-wiki", "memini-imports"];

const blockedNames = new Set(["archives", "node_modules", "vendor", "private-keys", "private_keys"]);
const secretName = /(^|[._-])(secrets?|credentials?|tokens?|passwords?|passwd|private[-_]?keys?|service[-_]?accounts?|id_(rsa|dsa|ecdsa|ed25519))([._-]|$)|\.(pem|key|p12|pfx|jks|keystore|kdbx|zip|gz|xz|bz2|tgz|tar|7z|rar|png|jpg|jpeg|gif|pdf|exe|dll|so|db|sqlite|sqlite3|dump|bak|pkl)$/i;
const secretContent = /-----BEGIN [^-\r\n]*PRIVATE KEY-----|\b(?:github_pat_[A-Za-z0-9_]{12,}|gh[pousr]_[A-Za-z0-9_]{12,}|sk-(?:ant-|proj-|svcacct-)[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[A-Z0-9]{16})\b/;
const string = {type:"string"};
const integer = {type:"integer", minimum:1};
const schema = (properties, required) => ({type:"object",properties,required,additionalProperties:false});
const annotations = {readOnlyHint:true,destructiveHint:false,idempotentHint:true,openWorldHint:true};
export const projectToolSpecs = [
  {name:"project_list", description:"List read-accessible GitHub projects, 50 repositories per page.",
    inputSchema:schema({page:integer},[]),annotations},
  {name:"project_tree", description:"Browse one project directory. Omit sha to resolve the current default branch. Reuse the returned commit for citations.",
    inputSchema:schema({repo:string,sha:string,path:string,offset:{type:"integer",minimum:0}},["repo"]),annotations},
  {name:"project_history", description:"Inspect up to five recent changes to one file at a pinned commit. Returns commit times and file URLs.",
    inputSchema:schema({repo:string,sha:string,path:string},["repo","sha","path"]),annotations},
  {name:"project_fetch", description:"Read up to 80 lines of a UTF-8 project file at a full commit SHA. Returns an immutable Git citation.",
    inputSchema:schema({repo:string,sha:string,path:string,start_line:integer,end_line:integer},["repo","sha","path"]),annotations}
];

function allowedPath(path,directory) {
  if (typeof path !== "string" || !path || path.length > 1024 || /[\\:\p{Cc}\p{Cf}]/u.test(path)) return false;
  const parts=path.split("/");
  if (parts.length>20) return false;
  const [first,second,third]=parts;
  const kit=[".github",".agents",".claude",".codex"].includes(first);
  if (!parts.every((p,i) => p.length>0 && (!p.startsWith(".") || (kit && i===0)) &&
    !blockedNames.has(p.toLowerCase()) && !secretName.test(p))) return false;
  if (!kit) return true;
  if (first===".github") {
    if (parts.length===1) return directory;
    if (second!=="workflows") return false;
    return parts.length===2 ? directory : parts.length===3 && !directory && /\.ya?ml$/i.test(third);
  }
  if (parts.length===1) return directory;
  if (second!=="skills") return false;
  return parts.length<=3 ? directory : true;
}
// Match Python urllib.parse.quote(path, safe="/") for byte-identical citation IDs.
const encodeSegment = s => encodeURIComponent(s).replace(/[!'()*]/g, c =>
  "%"+c.charCodeAt(0).toString(16).toUpperCase());
const fileHash = async (repo,path) => (await digest(repo.toLowerCase()+"\n"+path)).slice(0,32);
const fileURL = (repo,sha,path) => "https://github.com/"+repo+"/blob/"+sha+"/"+path.split("/").map(encodeSegment).join("/");
const historyQuery = `query ProjectFileHistory($owner:String!,$name:String!,$sha:GitObjectID!,$path:String!) {
  repository(owner:$owner,name:$name) {
    nameWithOwner
    object(oid:$sha) { ... on Commit {
      oid
      history(first:5,path:$path) { nodes {
        oid committedDate file(path:$path) { path mode oid size type }
      } }
    } }
  }
}`;
const isFile = e => e.type==="blob" && ["100644","100755"].includes(e.mode);
const isDir = e => e.type==="tree" && e.mode==="040000";
const notFound = () => new Problem(404,"Project or project resource unavailable.");
const upstream = () => new Problem(503,"Project reader temporarily unavailable.");

/**
 * @param {{projectOwner?:string,storeIDs?:string[],excludedRepos?:string[],installToken:()=>Promise<string>,
 *   repoToken:(repo:string)=>Promise<string>,request?:typeof fetch}} settings
 */
export function projectTools({projectOwner,storeIDs=[],excludedRepos=[],installToken,repoToken,request=fetch}) {
  if (!/^[a-z0-9][a-z0-9-]{0,38}$/i.test(projectOwner || "")) throw Error("Invalid project owner");
  const owner = projectOwner.toLowerCase();
  const reservedIDs = new Set(storeIDs.map(Number));
  const excluded=new Set([...reservedNames.map(n=>owner+"/"+n),...excludedRepos.map(n=>
    n.includes("/") ? n.toLowerCase() : owner+"/"+n.toLowerCase())]);
  function allowedRepo(repo) {
    return typeof repo === "string" && repo.length <= owner.length+101 && /^[a-z0-9-]+\/[a-z0-9_.-]+$/i.test(repo) &&
      repo.split("/")[0].toLowerCase()===owner && ![".",".."].includes(repo.split("/")[1]) && !excluded.has(repo.toLowerCase());
  }
  function allowedMetadata(item) {
    return object(item) && typeof item.owner?.login==="string" && item.owner.login.toLowerCase()===owner &&
      allowedRepo(item.full_name) && Number.isSafeInteger(item.id) && !reservedIDs.has(item.id);
  }
  async function get(endpoint, token, raw=false, query) {
    const response=await request("https://api.github.com"+endpoint,{
      method:query?"POST":"GET",body:query?JSON.stringify(query):undefined,
      redirect:"error",signal:AbortSignal.timeout(10000),headers:{
        ...(query?{"Content-Type":"application/json"}:{}),
        "Accept":raw?"application/vnd.github.raw+json":"application/vnd.github+json",
        "Authorization":"Bearer "+token,"User-Agent":"secondbrain-project-reader",
        "X-GitHub-Api-Version":"2022-11-28"}});
    if (response.status===404 || response.status===409) throw notFound();
    if (!response.ok) throw upstream();
    const bytes=await limitedBytes(response.body,raw?maxBlob:query?16*1024:2*1024*1024,"Project resource exceeds size limit.");
    if (raw) return bytes;
    try { return JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes)); }
    catch { throw upstream(); }
  }
  async function project_list({page=1}) {
    requireInput(Number.isSafeInteger(page) && page>=1 && page<=10000,"Invalid project page.");
    const listing=await get("/installation/repositories?per_page="+pageSize+"&page="+page,await installToken());
    if (!Array.isArray(listing.repositories) || !Number.isSafeInteger(listing.total_count)) throw upstream();
    return {repositories:listing.repositories.filter(allowedMetadata).map(r=>({repo:r.full_name,default_branch:r.default_branch})),
      next_page:page*pageSize<listing.total_count?page+1:null};
  }
  async function revision(repo,requested) {
    requireInput(allowedRepo(repo),"Unavailable project name.");
    if (requested!==undefined) requireInput(hexSHA(requested),"Provide a full lowercase Git commit SHA.");
    const token=await repoToken(repo);
    const base="/repos/"+repo;
    const metadata=await get(base,token);
    if (!allowedMetadata(metadata) || metadata.full_name.toLowerCase()!==repo.toLowerCase()) throw notFound();
    if (metadata.fork && (!metadata.source || !metadata.parent ||
      [metadata.source,metadata.parent].some(r=>!Number.isSafeInteger(r.id) || !r.full_name || reservedIDs.has(r.id) || excluded.has(String(r.full_name).toLowerCase())))) throw notFound();
    const branch=metadata.default_branch;
    if (typeof branch!=="string" || !branch || branch.length>255 || branch.split("/").some(part=>!part||part==="."||part==="..")) throw upstream();
    const head=(await get(base+"/git/ref/heads/"+branch.split("/").map(encodeURIComponent).join("/"),token)).object?.sha;
    if (!hexSHA(head)) throw upstream();
    const sha=requested??head;
    if (sha!==head) {
      // Page two avoids the changed-files patches GitHub includes only on page one.
      const cmp=await get(base+"/compare/"+sha+"..."+head+"?per_page=1&page=2",token);
      if (!["ahead","identical"].includes(cmp.status) || cmp.merge_base_commit?.sha!==sha) throw notFound();
    }
    const commit=await get(base+"/git/commits/"+sha,token);
    if (commit.sha!==sha || !hexSHA(commit.tree?.sha)) throw upstream();
    return {repo:metadata.full_name,base,token,sha,root:commit.tree.sha};
  }
  async function children(rev,oid) {
    const tree=await get(rev.base+"/git/trees/"+oid,rev.token);
    if (tree.sha!==oid || !Array.isArray(tree.tree) || tree.truncated!==false) throw upstream();
    return tree.tree;
  }
  async function lookup(rev,path) {
    let entry={type:"tree",mode:"040000",sha:rev.root};
    for (const name of path ? path.split("/") : []) {
      if (!isDir(entry)) throw notFound();
      entry=(await children(rev,entry.sha)).find(e=>e.path===name);
      if (!entry || !hexSHA(entry.sha) || !(isDir(entry)||isFile(entry))) throw notFound();
    }
    return entry;
  }
  async function project_tree({repo,sha:requested,path="",offset=0}, hidden) {
    requireInput(path===""||allowedPath(path,true),"Unavailable project path.");
    requireInput(Number.isSafeInteger(offset)&&offset>=0&&offset<=100000,"Invalid directory offset.");
    const rev=await revision(repo,requested);
    const dir=await lookup(rev,path);
    if (!isDir(dir)) throw notFound();
    const entries=(await children(rev,dir.sha)).filter(e=>hexSHA(e.sha) &&
      (isDir(e)||(isFile(e) && Number.isSafeInteger(e.size) && e.size>=0 && e.size<=maxBlob)) &&
      typeof e.path==="string" && !e.path.includes("/") && allowedPath(path?path+"/"+e.path:e.path,isDir(e)));
    const visible=[];
    for (const e of entries.slice(offset,offset+pageSize)) {
      if (hidden && isFile(e) && hidden(await fileHash(rev.repo,path?path+"/"+e.path:e.path),e.sha)) continue;
      visible.push({name:e.path,type:isDir(e)?"directory":"file"});
    }
    return {repo:rev.repo,sha:rev.sha,path,entries:visible,next_offset:offset+pageSize<entries.length?offset+pageSize:null};
  }
  async function fileText(rev,file,pathHash,hidden) {
    if (!isFile(file) || !Number.isSafeInteger(file.size) || file.size<0) throw notFound();
    if (hidden?.(pathHash,file.sha)) throw notFound();
    if (file.size>maxBlob) throw new Problem(413,"Project file exceeds 128 KiB.");
    const bytes=await get(rev.base+"/git/blobs/"+file.sha,rev.token,true);
    if (bytes.length!==file.size) throw upstream();
    const prefix=new TextEncoder().encode("blob "+bytes.length+"\0");
    const objectBytes=new Uint8Array(prefix.length+bytes.length);
    objectBytes.set(prefix); objectBytes.set(bytes,prefix.length);
    const oid=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-1",objectBytes)),
      n=>n.toString(16).padStart(2,"0")).join("");
    if (oid!==file.sha) throw upstream();
    let text;
    try { text=new TextDecoder("utf-8",{fatal:true}).decode(bytes); } catch { throw notFound(); }
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/.test(text)||secretContent.test(text)) throw notFound();
    return text;
  }
  async function project_fetch({repo,sha,path,start_line=1,end_line}, hidden) {
    requireInput(hexSHA(sha)&&allowedPath(path,false),"Provide a full Git commit SHA and permitted file path.");
    const end=end_line??start_line+79;
    requireInput(Number.isSafeInteger(start_line)&&start_line>=1&&Number.isSafeInteger(end)&&end>=start_line&&
      end-start_line<80,"Select at most 80 lines, starting at line 1 or later.");
    const rev=await revision(repo,sha);
    const file=await lookup(rev,path);
    const pathHash=await fileHash(rev.repo,path);
    const text=await fileText(rev,file,pathHash,hidden);
    const lines=text.split(/\r?\n/);
    if (lines.at(-1)==="") lines.pop();
    requireInput(start_line<=lines.length,"Requested start line is outside the file.");
    const selected=[];
    let used=0;
    for (const line of lines.slice(start_line-1,end)) {
      const size=new TextEncoder().encode(line).byteLength+(selected.length?1:0);
      if (used+size>maxText) break;
      selected.push(line);
      used+=size;
    }
    if (!selected.length) throw new Problem(413,"The first requested line exceeds 8 KiB.");
    const last=start_line+selected.length-1,excerpt=selected.join("\n");
    const url=fileURL(rev.repo,sha,path)+"#L"+start_line+"-L"+last;
    const id="project-"+pathHash+"-"+file.sha+"-"+(await digest(url)).slice(0,20);
    const origin_ids=["project-file-"+pathHash,"project-blob-"+file.sha];
    return {id,evidence_id:id,origin_ids,repo:rev.repo,sha,path,blob_sha:file.sha,start_line,end_line:last,text:excerpt,url};
  }
  async function project_history({repo,sha,path}, hidden) {
    requireInput(hexSHA(sha)&&allowedPath(path,false),"Provide a full Git commit SHA and permitted file path.");
    const rev=await revision(repo,sha);
    const pathHash=await fileHash(rev.repo,path);
    const anchor=await lookup(rev,path);
    await fileText(rev,anchor,pathHash,hidden);
    const reply=await get("/graphql",rev.token,false,{query:historyQuery,
      variables:{owner,name:rev.repo.split("/")[1],sha,path}});
    const repository=reply?.data?.repository, nodes=repository?.object?.history?.nodes;
    if (reply.errors?.length || repository?.nameWithOwner!==rev.repo ||
      repository?.object?.oid!==sha || !Array.isArray(nodes) || nodes.length>5) throw upstream();
    const seen=new Set(), checkedBlobs=new Set([anchor.sha]), commits=[];
    for (const node of nodes) {
      if (!hexSHA(node?.oid) || seen.has(node.oid) || typeof node.committedDate!=="string" ||
        !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/.test(node.committedDate) ||
        !Number.isFinite(Date.parse(node.committedDate))) throw upstream();
      seen.add(node.oid);
      const entry=node.file;
      if (!entry || entry.path!==path || entry.type!=="blob" || ![0o100644,0o100755].includes(entry.mode) ||
        !hexSHA(entry.oid) || !Number.isSafeInteger(entry.size) || entry.size<0 || entry.size>maxBlob) continue;
      if (!checkedBlobs.has(entry.oid)) {
        const file={type:"blob",mode:entry.mode.toString(8),sha:entry.oid,size:entry.size};
        try { await fileText(rev,file,pathHash,hidden); }
        catch (error) {
          if (error instanceof Problem && error.status===404) continue;
          throw error;
        }
        checkedBlobs.add(entry.oid);
      }
      commits.push({sha:node.oid,date:new Date(node.committedDate).toISOString(),url:fileURL(rev.repo,node.oid,path)});
    }
    return {repo:rev.repo,sha,path,commits};
  }
  return {project_list,project_tree,project_fetch,project_history};
}
