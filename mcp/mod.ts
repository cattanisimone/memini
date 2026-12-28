import { ideaService, withIdeas } from "./ideas.mjs";
import { createRemoteJWKSet, importPKCS8, jwtVerify, SignJWT } from "npm:jose@6.1.3";
import { parse as parseYaml } from "npm:yaml@2.8.2";
import { gitReader, installationTokens, normalizeKey } from "./github.mjs";
import { projectTools } from "./projects.mjs";
import { brainTools } from "./service.mjs";
import { makeHandler } from "./handler.mjs";
import { Problem, listSetting } from "./util.mjs";

type Env = (key: string) => string | undefined;
type QueryEncoder = (text:string) => Promise<{embedding?:number[],profile?:string,reason?:string}>;
export function createHandler(getenv: Env, native?:QueryEncoder) {
  function need(name: string) {
    const value = getenv(name);
    if (!value) throw new Error("Missing required configuration: " + name);
    return value;
  }
  const resourceURL=need("BRAIN_MCP_URL");
  const issuer=need("BRAIN_OAUTH_ISSUER");
  const audience=need("BRAIN_OAUTH_AUDIENCE");
  const jwks=createRemoteJWKSet(new URL(need("BRAIN_OAUTH_JWKS_URL")),{timeoutDuration:8000});
  async function authorize(token: string) {
    const {payload}=await jwtVerify(token,jwks,{issuer,audience,
      algorithms:["RS256","PS256","ES256","EdDSA"],requiredClaims:["iss","aud","sub","exp"]});
    if (typeof payload.sub!=="string" || !payload.sub) throw new Error("Invalid subject");
    const claims=typeof payload.scope==="string" ? payload.scope.split(/\s+/) : payload.scp;
    const scopes=Array.isArray(claims) ? claims.filter((s:unknown)=>typeof s==="string") : [];
    return {issuer,subject:payload.sub,scopes};
  }
  function signer(setting: string) {
    let key: ReturnType<typeof importPKCS8> | undefined;
    return async (appID: string) => {
      key ??= importPKCS8(normalizeKey(need(setting)), "RS256");
      const now = Math.floor(Date.now() / 1000);
      return await new SignJWT({}).setProtectedHeader({alg:"RS256"}).setIssuer(appID)
        .setIssuedAt(now-60).setExpirationTime(now+480).sign(await key);
    };
  }
  const mainApp=need("BRAIN_GITHUB_APP_ID"), mainInstall=need("BRAIN_GITHUB_INSTALLATION_ID");
  const issueToken=installationTokens({appID:mainApp, installationID:mainInstall, sign:signer("BRAIN_GITHUB_PRIVATE_KEY")});
  const branch=getenv("BRAIN_GIT_BRANCH") || "main";
  const wiki=gitReader({repo:need("BRAIN_WIKI_REPO"),branch,issueToken,write:false});
  const raw=gitReader({repo:need("BRAIN_RAW_REPO"),branch,issueToken,write:true});
  if (wiki.repo.toLowerCase()===raw.repo.toLowerCase()) throw new Error("Configure distinct raw and wiki repositories.");
  const rest=need("BRAIN_POSTGREST_URL").replace(/\/+$/,"");
  const restToken=need("BRAIN_POSTGREST_TOKEN");
  const apiKey=getenv("BRAIN_POSTGREST_API_KEY");
  const embedURL=getenv("BRAIN_EMBED_URL");
  const embedToken=getenv("BRAIN_EMBED_TOKEN");
  async function embed(text:string) {
    if (!embedURL) {
      if (!native) return {reason:"unconfigured"};
      try { return await native(text); }
      catch(error) {
        if(error instanceof Error && error.name==="RateLimitError") return {reason:"rate_limit"};
        return {reason:error instanceof DOMException && error.name==="TimeoutError" ? "timeout":"unavailable"};
      }
    }
    const headers:Record<string,string>={"Content-Type":"application/json"};
    if (embedToken) headers.Authorization="Bearer "+embedToken;
    try {
      const r=await fetch(embedURL,{method:"POST",headers,body:JSON.stringify({text}),
        redirect:"error",signal:AbortSignal.timeout(10000)});
      if (!r.ok) return {reason:"http_error"};
      const body=await r.json();
      if (!body || typeof body.profile!=="string" || !body.profile || !Array.isArray(body.embedding) ||
        body.embedding.length !== 384 || !body.embedding.every(Number.isFinite) || !body.embedding.some((x:number)=>x!==0))
        return {reason:"invalid_response"};
      return {embedding:body.embedding as number[],profile:body.profile as string};
    } catch(error) {
      return {reason:error instanceof SyntaxError ? "invalid_response" :
        error instanceof DOMException && error.name==="TimeoutError" ? "timeout":"unavailable"};
    }
  }
  async function searchDB(params:Record<string,unknown>,rpc="brain_recall") {
    const headers:Record<string,string>={"Content-Type":"application/json",Authorization:"Bearer "+restToken};
    if (apiKey) headers.apikey=apiKey;
    const r=await fetch(rest+"/rpc/"+rpc,{method:"POST",headers,body:JSON.stringify(params),
      redirect:"error",signal:AbortSignal.timeout(15000)});
    if (!r.ok) {
      if (r.status===400 && params.p_embedding && (await r.json().catch(()=>null))?.message==="Embedding profile mismatch")
        throw Object.assign(new Error("Encoder profile changed."),{code:"profile_mismatch"});
      throw new Problem(503,"Search index unavailable or out of date.");
    }
    return await r.json();
  }
  const ideasRepo=getenv("BRAIN_IDEAS_REPO");
  if (ideasRepo && [raw.repo,wiki.repo].some(repo=>repo.toLowerCase()===ideasRepo.toLowerCase())) {
    throw new Error("Configure distinct Ideas, Raw and Wiki repositories.");
  }
  let projects;
  const projectSettings=["BRAIN_PROJECT_GITHUB_APP_ID","BRAIN_PROJECT_GITHUB_INSTALLATION_ID",
    "BRAIN_PROJECT_GITHUB_PRIVATE_KEY"];
  if (projectSettings.some(name=>getenv(name))) {
    const [appID,installationID]=projectSettings.map(need);
    if (BigInt(appID)===BigInt(mainApp) || BigInt(installationID)===BigInt(mainInstall)) {
      throw Error("Use a separate GitHub App and installation for project reads.");
    }
    const token=installationTokens({appID,installationID,sign:signer(projectSettings[2]),reuse:false});
    projects=projectTools({projectOwner:need("BRAIN_PROJECT_OWNER"),storeIDs:listSetting(getenv("BRAIN_STORE_IDS")),
      excludedRepos:[wiki.repo,raw.repo,...(ideasRepo?[ideasRepo]:[]),...listSetting(getenv("BRAIN_SOURCE_REPO")),
        ...listSetting(getenv("BRAIN_PROJECT_EXCLUDE_REPOS"))],
      installToken:()=>token(null,false),repoToken:(repo:string)=>token(repo,false)});
  }
  // Only hosts that explicitly support background work may run comparisons.
  const runtime=(globalThis as typeof globalThis & {
    EdgeRuntime?: {waitUntil:(work:Promise<void>)=>void}
  }).EdgeRuntime;
  const numeric=getenv("BRAIN_SHADOW_NUMERIC")==="1";
  const synthesis=getenv("BRAIN_SHADOW_SYNTHESIS")==="1";
  let busy=false;
  const shadow=runtime?.waitUntil && (numeric || synthesis) ? {
    numeric,synthesis,
    defer(task:()=>Promise<void>) {
      if(busy) return;
      busy=true;
      const work=Promise.resolve().then(task).catch(()=>{}).finally(()=>{busy=false;});
      runtime.waitUntil(work);
    },
    report:(summary:unknown)=>console.info("brain_search_shadow",summary),
  } : null;
  const service=brainTools({wiki,raw,embed,searchDB,parseYaml,projects,shadow,
    contextDB:(params:Record<string,unknown>)=>searchDB(params,"brain_context"),
    report:(summary:unknown)=>console.info("brain_search",summary),
    forgetWriters:listSetting(getenv("BRAIN_FORGET_WRITERS"))});
  const api=ideasRepo?ideaService({store:gitReader({repo:ideasRepo,branch,issueToken,write:true}),wiki,raw,fetchPage:service.fetch}):null;
  if(api) Object.assign(service,api.tools);
  const handler=makeHandler({resourceURL,innerPath:getenv("BRAIN_MCP_INTERNAL_PATH"),issuer,authorize,service,
    onOutcome:runtime ? (label:string)=>console.info("memini_retrieval_v1 "+label) : undefined,
    synthesisShadow:shadow?.synthesis===true,
    allowedOrigins:listSetting(getenv("BRAIN_ALLOWED_ORIGINS"))});
  return api?withIdeas(handler,api,getenv):handler;
}
