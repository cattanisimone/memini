import { Problem, canonical, digest, encoded, hexSHA, json, limitedBytes, object } from "./util.mjs";

const encodePath = path => path.split("/").map(encodeURIComponent).join("/");
const gh = "https://api.github.com";
const agent = "memini/1";
const repoPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9_.-]+$/;

export function gitReader({repo, branch, issueToken, request = fetch, write = false}) {
  if (!repoPattern.test(repo) || !branch || /[?#\s]/.test(branch)) throw Error("Invalid GitHub repository configuration.");
  async function api(endpoint, options = {}, raw = false) {
    const headers = {
      Accept: raw ? "application/vnd.github.raw+json" : "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": agent, Authorization: "Bearer " + await issueToken(repo, write)
    };
    if (options.body) headers["Content-Type"] = "application/json";
    return await request(gh + "/repos/" + repo + endpoint, { ...options, headers,
      redirect: "error", signal: AbortSignal.timeout(20000) });
  }
  async function head() {
    const r = await api("/git/ref/heads/" + encodePath(branch));
    if (!r.ok) throw new Problem(503, "GitHub branch unavailable.");
    const sha = (await r.json()).object?.sha;
    if (!hexSHA(sha)) throw new Problem(503, "Invalid GitHub ref.");
    return sha;
  }
  const roots = new Map();
  async function read(path, sha, max = 1024 * 1024) {
    if (!hexSHA(sha)) throw new Problem(400, "A full commit SHA is required.");
    let tree = roots.get(sha);
    if (!tree) {
      const commit = await api("/git/commits/" + sha);
      if (commit.status === 404) throw new Problem(404, "Revision not found.");
      if (!commit.ok) throw new Problem(503, "GitHub revision unavailable.");
      tree = (await commit.json()).tree?.sha;
      if (!hexSHA(tree)) throw new Problem(503, "Invalid GitHub tree.");
      if (roots.size >= 32) roots.delete(roots.keys().next().value);
      roots.set(sha, tree);
    }
    const names = path.split("/");
    for (let i=0; i<names.length; i++) {
      // Git tree entries expose symlink/submodule modes; the Contents API follows symlinks.
      const listing = await api("/git/trees/" + tree);
      if (!listing.ok) throw new Problem(503, "GitHub tree unavailable.");
      const data = await listing.json();
      if (data.truncated || !Array.isArray(data.tree)) throw new Problem(503, "Incomplete Git tree.");
      const entry = data.tree.find(e => e.path === names[i]);
      if (!entry) return null;
      if (!hexSHA(entry.sha)) throw new Problem(503, "Invalid tree entry.");
      if (i < names.length - 1) {
        if (entry.type !== "tree") throw new Problem(503, "Unsupported path entry.");
        tree = entry.sha;
      } else {
        if (entry.type !== "blob" || !["100644","100755"].includes(entry.mode)) {
          throw new Problem(503, "Unsupported document type.");
        }
        if (entry.size > max) throw new Problem(413, "Document exceeds size limit.");
        const blob = await api("/git/blobs/" + entry.sha, {}, true);
        if (!blob.ok) throw new Problem(503, "GitHub blob unavailable.");
        return await limitedBytes(blob.body, max);
      }
    }
    return null;
  }

  async function requirePrivate() {
    const response = await api("");
    if (!response.ok || (await response.json())?.private !== true) {
      throw new Problem(503, "Private repository required.");
    }
  }
  async function capture(writer, kind, key, payload) {
    if (!write) throw new Problem(403, "Repository is read-only.");
    await requirePrivate();
    const id = await digest(key);
    const evidence = "mcp/" + writer + "/" + id;
    const path = evidence + "/capture.json";
    const record = {version:1, evidence_id:evidence, writer, key_hash:id, kind, payload,
      created_at:new Date().toISOString()};
    const body = JSON.stringify({branch, message:"Capture " + kind + " " + id.slice(0,12),
      content:encoded(new TextEncoder().encode(JSON.stringify(record, null, 2) + "\n"))});
    for (let attempt = 0; attempt < 5; attempt++) {
      const current = await head();
      const prior = await read(path, current);
      if (prior) {
        const previous = json(prior);
        if (!object(previous) || previous.evidence_id !== evidence || previous.kind !== kind ||
          previous.writer !== writer || canonical(previous.payload) !== canonical(payload)) {
          throw new Problem(409, "That key already identifies different content.");
        }
        // An unrelated subsequent capture moves HEAD but must not change this receipt.
        const params = new URLSearchParams({sha:current,path,per_page:"1"});
        const history = await api("/commits?" + params);
        if (!history.ok) throw new Problem(503, "GitHub capture history unavailable.");
        const last = (await history.json())[0]?.sha;
        if (!hexSHA(last)) throw new Problem(503, "Original capture commit unavailable.");
        return {evidence_id:evidence,path,sha:last,created:false};
      }
      // Omitting the blob SHA means create-only, including during a concurrent retry.
      const result = await api("/contents/" + encodePath(path), {method:"PUT",body});
      if (result.ok) {
        const sha = (await result.json()).commit?.sha;
        if (!hexSHA(sha)) throw new Problem(503, "GitHub commit not confirmed.");
        return {evidence_id:evidence,path,sha,created:true};
      }
      if (![409,422].includes(result.status)) throw new Problem(503, "GitHub capture failed.");
    }
    throw new Problem(503, "Concurrent writers are active. Retry with the same key.");
  }
  async function commit(parent,documents,id){
    if(!write)throw new Problem(403,"Read only.");
    async function send(path,body,method="POST"){
      const r=await api(path,{method,body:JSON.stringify(body)});
      if(!r.ok)throw new Problem([409,422].includes(r.status)?409:503,"Idea write failed. Retry with same key.");
      return r.json();
    }
    await requirePrivate();
    const tree=Object.entries(documents).map(([path,content])=>({path,content,mode:"100644",type:"blob"}));
    const root=await api("/git/commits/"+parent);
    if(!root.ok)throw new Problem(503,"Cannot resolve base.");
    const next=await send("/git/trees",{base_tree:(await root.json()).tree.sha,tree});
    const result=await send("/git/commits",{tree:next.sha,parents:[parent],message:"Record proposal event "+id});
    await send("/git/refs/heads/"+encodePath(branch),{sha:result.sha,force:false},"PATCH");
  }
  async function compare(base,tip) {
    if(!hexSHA(base) || !hexSHA(tip)) throw new Problem(400,"Expected two revisions.");
    const r=await api("/compare/"+base+"..."+tip+"?per_page=1");
    if([404,409,422].includes(r.status)) return null;
    if(!r.ok) throw new Problem(503,"Wiki comparison unavailable.");
    const result=json(await limitedBytes(r.body,8*1024*1024));
    if(result.status!=="ahead" || result.merge_base_commit?.sha!==base ||
       !Array.isArray(result.files) || result.files.length>=300) return null;
    return result.files;
  }
  return {repo,head,read,capture,commit,compare};
}

// Prefix PKCS#1 bytes with the ASN.1 PrivateKeyInfo wrapper required by Web Crypto.
function der(tag, bytes) {
  let n = bytes.length;
  const length = [];
  if (n < 128) length.push(n);
  else {
    while (n > 0) { length.unshift(n % 256); n = Math.floor(n / 256); }
    length.unshift(128 + length.length);
  }
  return Uint8Array.from([tag, ...length, ...bytes]);
}
export function normalizeKey(pem) {
  const clean = pem.replaceAll("\\n","\n").trim();
  if (clean.startsWith("-----BEGIN PRIVATE KEY-----")) return clean;
  if (!clean.startsWith("-----BEGIN RSA PRIVATE KEY-----")) throw Error("Expected GitHub App RSA PEM.");
  const rsa = Uint8Array.from(atob(clean.replace(/-----[^-]+-----|\s+/g,"")), c => c.charCodeAt(0));
  const alg = [0x30,0x0d,0x06,0x09,0x2a,0x86,0x48,0x86,0xf7,0x0d,0x01,0x01,0x01,0x05,0x00];
  const wrapped = der(0x30,[0x02,0x01,0x00,...alg,...der(0x04,rsa)]);
  return "-----BEGIN PRIVATE KEY-----\n" + encoded(wrapped) + "\n-----END PRIVATE KEY-----";
}
export function installationTokens({appID, installationID, sign, request = fetch, reuse = true}) {
  if (!/^[0-9]+$/.test(appID) || !/^[0-9]+$/.test(installationID)) throw Error("Expected numeric GitHub App identifiers.");
  const cache = new Map();
  return async function issueToken(repo, write) {
    if (repo === null && write) throw Error("The project catalogue is read-only.");
    const grant = repo === null ? {permissions:{metadata:"read"}} :
      {repositories:[repo.split("/")[1]], permissions:{contents:write?"write":"read"}};
    const key = repo + ":" + write;
    const token = cache.get(key);
    if (token && token.expires > Date.now() + 120000) return token.value;
    const r = await request(gh + "/app/installations/" + installationID + "/access_tokens", {
      method:"POST", headers:{Authorization:"Bearer " + await sign(appID),
        Accept:"application/vnd.github+json", "User-Agent":agent, "Content-Type":"application/json",
        "X-GitHub-Api-Version":"2022-11-28"},
      redirect:"error", signal:AbortSignal.timeout(15000),
      body:JSON.stringify(grant)
    });
    if (!r.ok) throw new Problem(503, "GitHub installation unavailable.");
    const data = await r.json();
    if (typeof data.token !== "string" || !data.token.length) throw new Problem(503, "GitHub token unavailable.");
    if (reuse) {
      if (cache.size >= 128) cache.delete(cache.keys().next().value);
      cache.set(key,{value:data.token,expires:Date.parse(data.expires_at)});
    }
    return data.token;
  };
}
