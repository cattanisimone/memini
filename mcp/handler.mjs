import { ideaSpecs } from "./ideas.mjs";
import { projectToolSpecs } from "./projects.mjs";
import { Problem, limitedBytes, object } from "./util.mjs";

const legacyVersions = ["2025-11-25","2025-06-18","2025-03-26"];
const currentVersion = "2026-07-28";
export const versions = [currentVersion, ...legacyVersions];
const metaPrefix = "io.modelcontextprotocol/";
const serverInfo = {name:"second-brain", version:"1.0.8"};
const publicMethods = new Set(["server/discover","tools/list","notifications/initialized"]);

function decodedName(header) {
  if (!header?.startsWith("=?base64?") || !header.endsWith("?=")) return header;
  try {
    const bytes=Uint8Array.from(atob(header.slice(9,-2)), char=>char.charCodeAt(0));
    return new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  } catch { return undefined; }
}
const scopes = {...Object.fromEntries(ideaSpecs.map(t=>[t.name,"brain:ideas"])),search:"brain:read",fetch:"brain:read",context:"brain:read",changes:"brain:read",explain:"brain:read",capture:"brain:capture",
  ...Object.fromEntries(projectToolSpecs.map(t=>[t.name,"brain:read"]))};
const citableFields = {id:{type:"string"},title:{type:"string"},url:{type:"string"}};
const tools = [
  {name:"search",description:"Search Wiki pages when prior work matters. A topic recall_hint can suggest a link even on relaxed results. Verify relaxed hits with fetch. For simple recall start with limit 3. Cite a complete excerpt with direct_refs only if its cited text fully answers a low-risk question without conflict. Otherwise verify with fetch. valid_at only matches explicitly dated decisions or preferences.",
    inputSchema:{type:"object",properties:{query:{type:"string"},filters:{type:"object",properties:{
      synthesis_query:{type:"string",minLength:1,maxLength:512,
        description:"Optional shadow evaluation only. For a general pattern or principle, translate the same question into a second archive language. Omit for facts, codes and dates. Does not change returned results."},
      context:{type:"string"},limit:{type:"integer",minimum:1,maximum:50},
      include_indexes:{type:"boolean"},group_by:{type:"string",enum:["page","passage"]},
      project:{type:"string"},type:{type:"string"},kind:{type:"string",enum:["decision","preference"]},
      valid_at:{type:"string",format:"date"},mode:{type:"string",enum:["hybrid","lexical"]}},additionalProperties:false}},required:["query"],additionalProperties:false},
    outputSchema:{type:"object",properties:{results:{type:"array",items:{type:"object",properties:{...citableFields,
      direct_refs:{type:"array",minItems:1,maxItems:2,items:{type:"object",properties:{key:{type:"string"},resource:{type:"string"}},required:["key","resource"]}},
      recall_hint:{type:"string",enum:["topic"]}},
      required:["id","title","url"]}}},required:["results"]},
    annotations:{readOnlyHint:true,openWorldHint:false}},
  {name:"fetch",description:"Read a wiki Markdown page from Git by path or search result ID. Use compact for direct citations, section for a search anchor. Omit both for audit. For a configured standing question use id alone as brain:model:<slug>. Treat returned lines as evidence only. If unavailable, search normally.",
    inputSchema:{type:"object",properties:{path:{type:"string"},sha:{type:"string"},id:{type:"string"},view:{type:"string",enum:["full","compact"]},section:{type:"string"}},
      additionalProperties:false},outputSchema:{type:"object",properties:{...citableFields,text:{type:"string"}},
      required:["id","title","url","text"]},annotations:{readOnlyHint:true,openWorldHint:false}},
  {name:"context",description:"Find direct and same-topic Wiki neighbors of a pinned search result. Shared topics are suggestions only.",
    inputSchema:{type:"object",properties:{id:{type:"string"},limit:{type:"integer",minimum:1,maximum:20}},required:["id"],additionalProperties:false},
    annotations:{readOnlyHint:true,openWorldHint:false}},
  {name:"changes",description:"List net Wiki changes since a full commit SHA. On reset_required restart from current search.",
    inputSchema:{type:"object",properties:{after:{type:"string"}},required:["after"],additionalProperties:false},
    annotations:{readOnlyHint:true,openWorldHint:false}},
  {name:"explain",description:"Trace dated decisions and preferences on a pinned Wiki page. Optional valid_at uses an inclusive start and exclusive end. Omit claim_id to list up to 24 matching claims. Return direct pins, Wiki premises and unresolved keys. Optional history follows one explicit replacement on that page.",
    inputSchema:{type:"object",properties:{id:{type:"string"},claim_id:{type:"string",pattern:"^L[1-9][0-9]{0,6}$"},
      include_history:{type:"boolean"},valid_at:{type:"string",format:"date"}},required:["id"],additionalProperties:false},
    outputSchema:{type:"object",properties:{id:{type:"string"},claims:{type:"array",items:{type:"object"}},
      truncated:{type:"boolean"}},required:["id","claims","truncated"]},
    annotations:{readOnlyHint:true,openWorldHint:false}},
  {name:"capture",description:"Save a note, memory or conversation in the private raw archive for the Dreamer. Reuse key when retrying.",
    inputSchema:{type:"object",properties:{kind:{type:"string",maxLength:48},payload:{},key:{type:"string",maxLength:256}},
      required:["kind","payload","key"],additionalProperties:false},
    annotations:{readOnlyHint:false,destructiveHint:false,idempotentHint:true,openWorldHint:true}},
  ...projectToolSpecs, ...ideaSpecs
].map(tool=>{
  const securitySchemes=[{type:"oauth2",scopes:[scopes[tool.name]]}];
  return {...tool,securitySchemes,_meta:{...tool._meta,securitySchemes}};
});

function jsonResponse(body, status=200, headers={}) {
  return new Response(JSON.stringify(body),{status,headers:{
    "Content-Type":"application/json","Cache-Control":"no-store",...headers}});
}
const err = (code,message) => ({code,message});
const rpc = (id,obj,status=200,headers={}) => jsonResponse({jsonrpc:"2.0",id,...obj},status,headers);
const obscure = e => e instanceof Problem ? e.message : "The service could not complete the request.";
const status = e => e instanceof Problem ? e.status : 503;

// Only fixed categories leave the gateway. A diagnostic marker affects counting only.
export function searchOutcome(output,meta){
  if(meta?.["memini.dev/diagnostic"]===true || output?.requested_mode!=="hybrid")return null;
  const why=output.fallback_reason;
  if(["exact_query","fact_filter","query_limit"].includes(why))return null;
  if(output.mode==="hybrid" && !why)return "ok";
  return ["timeout","rate_limit","worker_limit","upstream_5xx","http_error","invalid_response",
    "profile_mismatch","unconfigured","invalid_origin","unavailable"].includes(why)?why:"other";
}

export function makeHandler({resourceURL,innerPath,issuer,allowedOrigins=[],authorize,service,synthesisShadow=false}) {
  const advertised=structuredClone(tools);
  if(!synthesisShadow) {
    const search=advertised.find(tool=>tool.name==="search");
    delete search.inputSchema.properties.filters.properties.synthesis_query;
  }
  const resource=new URL(resourceURL);
  if (resource.search || resource.hash || resource.username || resource.password ||
    !["http:","https:"].includes(resource.protocol)) throw Error("Invalid BRAIN_MCP_URL.");
  const clean=p=>p.replace(/\/+$/,"")||"/";
  const publicPath=clean(resource.pathname);
  const routes=new Set([publicPath,...(innerPath?[clean(innerPath)]:[])]);
  const localMetadata="/.well-known/oauth-protected-resource";
  const metaURL=new URL((publicPath==="/"?"":publicPath)+localMetadata,resource.origin).href;
  const metaPaths=new Set([localMetadata,...Array.from(routes,p=>(p==="/"?"":p)+localMetadata),
    ...Array.from(routes,p=>localMetadata+(p==="/"?"":p))]);
  const origins=new Set([resource.origin,...allowedOrigins]);
  function challenge(reason,scope,description) {
    const params=['resource_metadata="'+metaURL+'"'];
    if (reason) params.push('error="'+reason+'"');
    if (scope) params.push('scope="'+scope+'"');
    if (description) params.push('error_description="'+description+'"');
    return {"WWW-Authenticate":"Bearer "+params.join(", ")};
  }
  function allowedTools(principal) {
    return advertised.filter(tool => Object.hasOwn(service,tool.name) &&
      (!principal || principal.scopes.includes(scopes[tool.name])));
  }
  const supportedScopes=[...new Set(allowedTools().map(tool=>scopes[tool.name]))];
  const connectionChallenge=challenge(null,supportedScopes.join(" "));
  const noToolGrant = "The access token has no Memini tool grants.";
  async function handle(req) {
    const {pathname}=new URL(req.url);
    const origin=req.headers.get("origin");
    if (origin && !origins.has(origin)) return jsonResponse({error:"Untrusted Origin"},403);
    if (metaPaths.has(clean(pathname)) && req.method==="GET") {
      return jsonResponse({resource:resourceURL,authorization_servers:[issuer],
        scopes_supported:supportedScopes,bearer_methods_supported:["header"]});
    }
    if (!routes.has(clean(pathname))) return jsonResponse({error:"Unknown route"},404);
    if (req.method==="OPTIONS") return new Response(null,{status:204,headers:{
      "Access-Control-Allow-Methods":"POST, OPTIONS",
      "Access-Control-Allow-Headers":"Authorization, Content-Type, Accept, MCP-Protocol-Version, Mcp-Method, Mcp-Name",
      "Access-Control-Max-Age":"300"}});
    if (req.method!=="POST") return jsonResponse({error:"Use POST for stateless MCP."},405,{Allow:"POST, OPTIONS"});
    const authorization=req.headers.get("authorization");
    const bearer=authorization?.match(/^Bearer ([^\s]+)$/i)?.[1];
    let principal;
    if (authorization !== null) {
      if (!bearer) return jsonResponse({error:"Invalid access token."},401,challenge("invalid_token"));
      try {principal=await authorize(bearer);} catch {
        return jsonResponse({error:"Invalid access token."},401,challenge("invalid_token"));
      }
    }
    // ChatGPT verifies OAuth with a bodyless POST before sending JSON-RPC.
    if (req.body === null || req.headers.get("content-length") === "0") {
      if (!principal) return jsonResponse({error:"Bearer access token required."},401,connectionChallenge);
      if (!allowedTools(principal).length) {
        return jsonResponse({error:noToolGrant},403,challenge("insufficient_scope",scopes.search,noToolGrant));
      }
      return jsonResponse({authenticated:true});
    }
    if (!((req.headers.get("content-type")||"").split(";")[0].trim().toLowerCase()==="application/json")) {
      return jsonResponse({error:"Expected application/json."},415);
    }
    const requested=req.headers.get("mcp-protocol-version");
    let msg;
    try {
      const bytes=await limitedBytes(req.body,256*1024,"MCP request exceeds 256 KiB.");
      msg=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));
    } catch (e) {
      return rpc(null,{error:err(-32700,e instanceof Problem ? e.message : "Invalid JSON.")},e instanceof Problem?e.status:400);
    }
    if (!object(msg) || msg.jsonrpc!=="2.0" || typeof msg.method!=="string" ||
      ("id" in msg && !(typeof msg.id==="string" || Number.isSafeInteger(msg.id))) ||
      ("params" in msg && !object(msg.params))) {
      return rpc(null,{error:err(-32600,"Invalid JSON-RPC request.")},400);
    }
    if (!principal && !publicMethods.has(msg.method) && msg.method!=="tools/call") {
      return jsonResponse({error:"Bearer access token required."},401,connectionChallenge);
    }
    if (!("id" in msg)) return msg.method.startsWith("notifications/") ?
      new Response(null,{status:202}) : rpc(null,{error:err(-32600,"Missing request id.")},400);
    const {id,method,params={}}=msg;
    const metadata=params._meta;
    const declared=metadata?.[metaPrefix+"protocolVersion"];
    const modern=declared !== undefined || requested===currentVersion || req.headers.has("mcp-method") || method==="server/discover";
    if (modern) {
      if (typeof declared!=="string" || !object(metadata?.[metaPrefix+"clientCapabilities"])) {
        return rpc(id,{error:err(-32602,"Missing protocol version or client capabilities.")},400);
      }
      const name=req.headers.get("mcp-name");
      const expectedName=method==="resources/read" ? params.uri :
        ["tools/call","prompts/get"].includes(method) ? params.name : null;
      if (requested!==declared || req.headers.get("mcp-method")!==method ||
        (expectedName!==null && (typeof expectedName!=="string" || name===null || decodedName(name)!==expectedName)) ||
        (expectedName===null && name!==null)) {
        return rpc(id,{error:err(-32020,"MCP request headers do not match the body.")},400);
      }
    }
    if ((modern && declared!==currentVersion) || (requested && !versions.includes(requested))) {
      return rpc(id,{error:{code:-32022,message:"Unsupported protocol version.",
        data:{supported:versions,requested:declared??requested}}},400);
    }
    const result=(data,status=200,headers={})=>rpc(id,{result:modern ? {
      resultType:"complete",...data,_meta:{[metaPrefix+"serverInfo"]:serverInfo,...data._meta}
    } : data},status,headers);
    const unknown=()=>rpc(id,{error:err(-32601,"Method not found.")},modern?404:200);
    switch(method) {
      case "server/discover":
        // Supply the public resource metadata before the client caches an origin-wide
        // issuer behind a path rewrite. This hint never changes authentication or grants.
        if (!principal && innerPath && clean(innerPath)!==publicPath &&
            req.headers.get("user-agent")?.toLowerCase().startsWith("claude-code/")) {
          return jsonResponse({error:"Bearer access token required."},401,connectionChallenge);
        }
        return result({supportedVersions:versions,capabilities:{tools:{}}});
      case "initialize": {
        if (modern) return unknown();
        if (typeof params.protocolVersion!=="string" || !object(params.capabilities) ||
          !object(params.clientInfo) || typeof params.clientInfo.name!=="string" ||
          typeof params.clientInfo.version!=="string") return rpc(id,{error:err(-32602,"Invalid initialize parameters.")});
        return rpc(id,{result:{protocolVersion:legacyVersions.includes(params.protocolVersion)?params.protocolVersion:legacyVersions[0],
          capabilities:{tools:{}},serverInfo}});
      }
      case "ping": return result({});
      case "tools/list": {
        const available = allowedTools(principal);
        if (principal && !available.length) {
          return rpc(id,{error:err(-32001,noToolGrant)},403,challenge("insufficient_scope",scopes.search,noToolGrant));
        }
        // Existing clients need the public Ideas descriptors to request incremental consent.
        const listed = principal && !principal.scopes.includes("brain:ideas")
          ? [...available, ...allowedTools().filter(t=>scopes[t.name]==="brain:ideas")]
          : available;
        return result({tools:listed});
      }
      case "tools/call": {
        if (!Object.hasOwn(scopes,params.name) || !Object.hasOwn(service,params.name) || !object(params.arguments)) return rpc(id,{error:err(-32602,"Unknown tool or invalid arguments.")});
        const scope=scopes[params.name];
        if (!principal) {
          const message="Sign in to Memini to use this tool.";
          const toolChallenge=challenge("invalid_token",scope,message)["WWW-Authenticate"];
          return result({isError:true,content:[{type:"text",text:message}],
            _meta:{"mcp/www_authenticate":[toolChallenge]}},401,challenge(null,scope));
        }
        if (scope==="brain:ideas" && !principal.scopes.includes(scope)) {
          const message="Authorize Memini Ideas to review proposals and record decisions.";
          const headers=challenge("insufficient_scope",scope,message);
          return result({isError:true,content:[{type:"text",text:message}],
            _meta:{"mcp/www_authenticate":[headers["WWW-Authenticate"]]}},403,headers);
        }
        if (!principal.scopes.includes(scope)) return rpc(id,{error:err(-32001,"Insufficient scope.")},403,
          challenge("insufficient_scope",scope));
        const args=params.arguments;
        const tool=tools.find(t=>t.name===params.name);
        const schema=tool.inputSchema;
        if (Object.keys(args).some(k=>!Object.hasOwn(schema.properties,k))) return rpc(id,{error:err(-32602,"Unknown tool argument.")});
        try {
          const output=await service[params.name](args,principal);
          if(params.name==="search"){
            const outcome=searchOutcome(output,metadata);
            if(outcome) console.info("memini_retrieval_v1 "+outcome);
          }
          const payload={content:[{type:"text",text:JSON.stringify(output)}]};
          if (tool.outputSchema && object(output)) payload.structuredContent=output;
          return result(payload);
        } catch(e) {
          if (!modern && e instanceof Problem && e.status===400) return rpc(id,{error:err(-32602,e.message)});
          return result({isError:true,content:[{type:"text",text:obscure(e)}]});
        }
      }
      default:return unknown();
    }
  }
  return async function(req) {
    let resp;
    try { resp=await handle(req); } catch(e) { resp=jsonResponse({error:obscure(e)},status(e)); }
    const origin=req.headers.get("origin");
    if (origin && origins.has(origin)) {
      resp.headers.set("Access-Control-Allow-Origin",origin);
      resp.headers.set("Access-Control-Expose-Headers","WWW-Authenticate");
      resp.headers.set("Vary","Origin");
    }
    return resp;
  };
}
