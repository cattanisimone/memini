// Run with 'deno test mcp/mcp.test.mjs' or 'node --test mcp/mcp.test.mjs'.
import test from "node:test";
import contract from "../tests/fixtures/citation_contract.json" with {type:"json"};
import assert from "node:assert/strict";
import {makeHandler} from "./handler.mjs";
import {brainTools} from "./service.mjs";
import {gitReader} from "./github.mjs";
import {modelSection} from "./retrieval.mjs";
import {digest} from "./util.mjs";

const head = "a".repeat(40), old = "b".repeat(40);
const enc = text => new TextEncoder().encode(text);
const principal = {issuer:"https://identity.test",subject:"user",scopes:["brain:read","brain:capture"]};
const base = "https://brain.test/mcp";
const config={resourceURL:base,innerPath:"/internal",issuer:principal.issuer,
  authorize:async token => {
    if (token === "reader") return {...principal,scopes:["brain:read"]};
    if (token === "capture-only") return {...principal,scopes:["brain:capture"]};
    if (token === "identity-only") return {...principal,scopes:["openid","profile"]};
    if (token === "writer") return principal;
    throw Error("not a token");
  }};

function rpc(body,{token="reader",headers={},url=base,method="POST"}={}) {
  const options={method,headers:{"Content-Type":"application/json",Accept:"application/json, text/event-stream",...headers}};
  if (token) options.headers.Authorization="Bearer "+token;
  if (method === "POST") options.body=JSON.stringify(body);
  return new Request(url,options);
}
function service({files={},calls=[],embed=async()=>null,searchDB=async()=>[],
  forgetWriters=[],parseYaml=()=>({}),getHead=async()=>head}={}) {
  return brainTools({wiki:{repo:"owner/wiki",head:getHead,read:async(path,sha)=>{
    calls.push([path,sha]); const value=files[path]; return value===undefined?null:enc(value);
  }},raw:{repo:"owner/raw",capture:async(...a)=>a},embed,searchDB,parseYaml,forgetWriters});
}
const message=(method,params={})=>({id:1,jsonrpc:"2.0",method,params});

test("discovery is public; initialize and tools honor bearer scopes and trusted origins",async()=>{
  const handler=makeHandler({...config,service:service()});
  const noToken=await handler(rpc(message("ping"),{token:null}));
  assert.equal(noToken.status,401);
  const challenge=noToken.headers.get("WWW-Authenticate");
  assert.match(challenge,/resource_metadata=/);
  assert.match(challenge,/scope="brain:read brain:capture"/);
  const metadata=await (await handler(new Request(challenge.match(/resource_metadata="([^"]+)"/)[1]))).json();
  assert.equal(metadata.resource,base);
  assert.deepEqual(metadata.authorization_servers,[principal.issuer]);
  assert.deepEqual(metadata.scopes_supported,["brain:read","brain:capture"]);
  const list=await (await handler(rpc(message("tools/list")))).json();
  assert.deepEqual(list.result.tools.map(t=>t.name),["search","fetch","explain"]);
  assert.equal((await handler(rpc(message("ping"),{headers:{Origin:"https://foreign.test"}}))).status,403);
  const init=await (await handler(rpc(message("initialize",{
    protocolVersion:"unknown",clientInfo:{name:"test",version:"0"},capabilities:{}
  })))).json();
  assert.equal(init.result.protocolVersion,"2025-11-25");
  assert.equal((await handler(rpc({method:"notifications/initialized",jsonrpc:"2.0"}))).status,202);
  assert.equal((await handler(rpc(message("tools/call",{name:"capture",arguments:{}})))).status,403);
  assert.equal((await handler(rpc(message("ping"),{headers:{"MCP-Protocol-Version":"unsupported"}}))).status,400);
  assert.equal((await handler(rpc(message("ping"),{url:"https://internal/internal"}))).status,200);
});

test("discovery by Claude Code behind a rewritten path advertises the public issuer",async()=>{
  const version="2026-07-28", prefix="io.modelcontextprotocol/";
  const discover=(settings,agent,token=null)=>makeHandler({...settings,service:service()})(rpc(
    message("server/discover",{_meta:{[prefix+"protocolVersion"]:version,[prefix+"clientCapabilities"]:{}}}),
    {token,headers:{"MCP-Protocol-Version":version,"Mcp-Method":"server/discover","User-Agent":agent}}));
  const agent="claude-code/1.0";
  const initial=await discover(config,agent);
  assert.equal(initial.status,401);
  assert.ok(initial.headers.get("WWW-Authenticate").includes(base+"/.well-known/oauth-protected-resource"));
  assert.equal((await discover({...config,innerPath:"/mcp"},agent)).status,200);
  assert.equal((await discover(config,agent,"reader")).status,200);
  assert.equal((await discover(config,"other/1")).status,200);
});

test("OAuth connection confirmation requires at least one usable tool grant",async()=>{
  const handler=makeHandler({...config,service:service()});
  const probe=headers=>handler(new Request(base,{method:"POST",headers:{Accept:"*/*","Content-Length":"0",...headers}}));
  const missing=await probe();
  assert.equal(missing.status,401);
  assert.match(missing.headers.get("WWW-Authenticate"),/^Bearer resource_metadata="[^"]+", scope="brain:read brain:capture"$/);
  const both=await (await handler(rpc(message("tools/list"),{token:"writer"}))).json();
  assert.deepEqual(both.result.tools.map(tool=>tool.name),["search","fetch","explain","capture"]);
  const invalid=await probe({Authorization:"Bearer invalid"});
  assert.equal(invalid.status,401);
  assert.match(invalid.headers.get("WWW-Authenticate"),/error="invalid_token"/);
  const valid=await probe({Authorization:"Bearer reader"});
  assert.equal(valid.status,200);
  assert.deepEqual(await valid.json(),{authenticated:true});
  assert.equal((await probe({Authorization:"Bearer capture-only"})).status,200);
  const writerList=await handler(rpc(message("tools/list"),{token:"capture-only"}));
  assert.deepEqual((await writerList.json()).result.tools.map(tool=>tool.name),["capture"]);
  for (const response of [
    await probe({Authorization:"Bearer identity-only"}),
    await handler(rpc(message("tools/list"),{token:"identity-only"}))
  ]) {
    assert.equal(response.status,403);
    assert.match(response.headers.get("WWW-Authenticate"),/error="insufficient_scope", scope="brain:read"/);
  }
  const nonJson=await handler(new Request(base,{method:"POST",body:"not JSON"}));
  assert.equal(nonJson.status,415);
});

test("OAuth tools are discoverable before login but cannot access data until authorized",async()=>{
  const calls=[];
  const handler=makeHandler({...config,service:{
    search:async({query})=>{calls.push(query);return {results:[]};},
    fetch:async()=>{calls.push("fetch");return {id:"id",title:"Wiki",text:"private",url:"https://wiki.test/"};},
    capture:async()=>{calls.push("capture");return {created:true};}
  }});
  const init=await handler(rpc(message("initialize",{
    protocolVersion:"2025-11-25",clientInfo:{name:"client",version:"0"},capabilities:{}
  }),{token:null}));
  assert.equal(init.status,401);
  assert.equal(init.headers.get("WWW-Authenticate"),
    `Bearer resource_metadata="${base}/.well-known/oauth-protected-resource", scope="brain:read brain:capture"`);
  assert.equal((await handler(rpc({method:"notifications/initialized",jsonrpc:"2.0"},{token:null}))).status,202);
  const list=await (await handler(rpc(message("tools/list"),{token:null}))).json();
  assert.deepEqual(list.result.tools.map(tool=>tool.name),["search","fetch","capture"]);
  for (const tool of list.result.tools) {
    const scope=tool.name==="capture" ? "brain:capture" : "brain:read";
    assert.deepEqual(tool.securitySchemes,[{type:"oauth2",scopes:[scope]}]);
    assert.deepEqual(tool._meta.securitySchemes,tool.securitySchemes);
    const response=await handler(rpc(message("tools/call",{name:tool.name,arguments:{}}),{token:null}));
    assert.equal(response.status,401);
    const transportChallenge=response.headers.get("WWW-Authenticate");
    assert.equal(transportChallenge,`Bearer resource_metadata="${base}/.well-known/oauth-protected-resource", scope="${scope}"`);
    const {result}=await response.json();
    assert.equal(result.isError,true);
    const [challenge]=result._meta["mcp/www_authenticate"];
    assert.ok(challenge.includes('scope="'+scope+'"'));
    assert.match(challenge,/error="invalid_token".*error_description="/);
  }
  assert.deepEqual(calls,[]);
  const result=await (await handler(rpc(message("tools/call",{name:"fetch",arguments:{id:"id"}})))).json();
  assert.equal(result.result.structuredContent.text,"private");
  assert.deepEqual(JSON.parse(result.result.content[0].text),result.result.structuredContent);
  assert.deepEqual(calls,["fetch"]);
});

test("fetch follows versioned redirects, supplies immutable URLs, rejects traversal",async()=>{
  const calls=[];
  const svc=service({files:{".brain/redirects.json":JSON.stringify({version:1,paths:{"wiki/old.md":"wiki/new.md"}}),
    "wiki/new.md":"# New\nDocument"},calls});
  const result=await svc.fetch({path:"wiki/old.md"});
  assert.equal(result.title,"New");
  assert.equal(result.path,"wiki/new.md");
  assert.ok(result.url.includes(head));
  assert.deepEqual(await svc.fetch({id:result.id}),result);
  await assert.rejects(svc.fetch({path:"wiki/../.brain/secret.md"}),/Expected wiki/);
  await assert.rejects(svc.fetch({path:"raw/file.md"}),/Expected wiki/);
  assert.ok(calls.every(c=>c[1]===head));
});

test("forget policy is read before historical fetch; affected current documents and directives are hidden",async()=>{
  const manifest=JSON.stringify({version:1,entries:[{id:"f",paths:[],page_ids:[],evidence_ids:["evidence-1"]}]});
  const svc=service({files:{".brain/forget.json":manifest,"wiki/x.md":"---\nsources: [evidence-1]\n---\ntext"},
    parseYaml:()=>({sources:["evidence-1"]})});
  await assert.rejects(svc.fetch({path:"wiki/x.md",sha:old}),/Historical/);
  await assert.rejects(svc.fetch({path:"wiki/x.md"}),/not found/);
  await assert.rejects(svc.fetch({path:".brain/forget.json"}),/Expected wiki/);
  await assert.rejects(service({files:{".brain/forget.json":"{}"}}).search({query:"x"}),/registry/);
});

test("search passes current registry hash and encoder profile, supports an explicit lexical fallback",async()=>{
  const probes=[];
  const row={path:"wiki/project.md",wiki_sha:head,title:"Demo",excerpt:"Evidence.",context:"work",anchor:"demo",score:0.71};
  const svc=service({embed:async()=>({embedding:[0.5,-0.5],profile:"e5"}),
    searchDB:async p=>{probes.push(p);return [row];}});
  const hybrid=await svc.search({query:"cerca",filters:{context:"work",limit:3}});
  assert.equal(hybrid.mode,"hybrid");
  assert.equal(hybrid.results[0].id,head+":wiki/project.md");
  assert.equal(probes[0].p_forget_hash,await digest(new Uint8Array()));
  assert.equal(probes[0].p_context,"work");
  assert.equal(probes[0].p_embedding,"[0.5,-0.5]");
  assert.equal(probes[0].p_profile,"e5");
  const lexical=await svc.search({query:"find",filters:{mode:"lexical"}});
  assert.equal(lexical.mode,"lexical");
  assert.equal(probes[1].p_embedding,null);
  await assert.rejects(svc.search({query:"",filters:{limit:300}}),/Expected query/);
});

test("capture path follows verified identity; a forgetting instruction requires trusted writer",async()=>{
  const writer=await digest(principal.issuer+"\n"+principal.subject);
  const args={kind:"note",key:"retry-me",payload:{title:"Example"}};
  assert.deepEqual(await service().capture(args,principal),[writer,"note","retry-me",args.payload]);
  const forget={kind:"forget",key:"forget-a",payload:{page_ids:["a"]}};
  await assert.rejects(service().capture(forget,principal),/cannot submit/);
  assert.equal((await service({forgetWriters:[writer]}).capture(forget,principal))[0],writer);
  await assert.rejects(service().capture({...args,payload:{attachments:[{data:"binary"}]}},principal),/metadata/);
});

test("Raw and Ideas require confirmed private storage before sending content",async()=>{
  for (const metadata of [{private:false}, {}, {private:"true"}, null]) {
    const requests=[];
    const git=gitReader({repo:"owner/archive",branch:"main",write:true,issueToken:async()=>"fixture",
      request:async(url,options)=>{
        requests.push([url,options.method??"GET",options.body,options.redirect]);
        return Response.json(metadata,{status:metadata===null?503:200});
      }});
    await assert.rejects(git.capture("writer","note","one",{text:"example"}),/Private repository required/);
    await assert.rejects(git.commit(head,{"catalog.json":"[]"},"one"),/Private repository required/);
    assert.deepEqual(requests,Array(2).fill(["https://api.github.com/repos/owner/archive","GET",undefined,"error"]));
  }
});

test("Git capture retries a contested create, converges on identical content and rejects key reuse",async()=>{
  const objects=new Map();
  let current=old, conflict=true;
  const response=(data,code=200)=>new Response(JSON.stringify(data),{status:code});
  const request=async (url,options)=>{
    const u=new URL(url), p=u.pathname.replace("/repos/owner/raw","");
    if (p==="") return response({private:true});
    if (p==="/git/ref/heads/main") return response({object:{sha:current}});
    if (p==="/commits") return response([{sha:head}]);
    if (p.startsWith("/git/commits/")) return response({tree:{sha:"1".repeat(40)}});
    if (p.startsWith("/git/trees/")) {
      const t=p.split("/").pop();
      let segments=objects.size ? [...objects.keys()][0].split("/") : [];
      const index=Number(t[0])-1;
      return response({tree:index<segments.length?[{path:segments[index],mode:index===3?"100644":"040000",
        type:index===3?"blob":"tree",sha:String(index+2).repeat(40)}]:[]});
    }
    if (p.startsWith("/git/blobs/")) return new Response([...objects.values()][0]);
    if (p.startsWith("/contents/") && options.method==="PUT") {
      if (conflict) { conflict=false;return response({},409); }
      const body=JSON.parse(options.body),path=p.slice("/contents/".length);
      assert.equal(body.sha,undefined);
      assert.equal(body.branch,"main");
      objects.set(path,Uint8Array.from(atob(body.content),c=>c.charCodeAt(0)));
      current=head; return response({commit:{sha:head}},201);
    }
    throw Error("Unexpected route: "+p);
  };
  const git=gitReader({repo:"owner/raw",branch:"main",issueToken:async()=>"token",request,write:true});
  const first=await git.capture("a","note","k",{z:2,a:1});
  assert.equal(first.created,true);
  current = "c".repeat(40); // Another writer moves the branch after the original commit.
  const again=await git.capture("a","note","k",{a:1,z:2});
  assert.equal(again.created,false);
  assert.equal(again.evidence_id,first.evidence_id);
  assert.equal(again.sha,first.sha);
  await assert.rejects(git.capture("a","note","k",{a:2}),/different content/);
  assert.equal(objects.size,1);
});

test("per-request MCP supports direct calls, discovery, mirrored routing metadata and version negotiation",async()=>{
  const handler=makeHandler({...config,service:{...service(),fetch:async()=>({text:"example"})}});
  const version="2026-07-28", prefix="io.modelcontextprotocol/";
  const send=(method,values={},headers={},v=version,token="reader")=>{
    const params={_meta:{[prefix+"protocolVersion"]:v,[prefix+"clientCapabilities"]:{}},...values};
    return handler(rpc(message(method,params),{token,headers:{"MCP-Protocol-Version":v,"Mcp-Method":method,...headers}}));
  };
  const publicDiscovery=await send("server/discover",{},{},version,null);
  assert.equal(publicDiscovery.status,200);
  const discover=await publicDiscovery.json();
  assert.equal(discover.result.resultType,"complete");
  assert.ok(discover.result.supportedVersions.includes(version));
  assert.equal(discover.result._meta[prefix+"serverInfo"].name,"second-brain");
  assert.equal((await (await send("tools/list")).json()).result.tools.length,3);
  const call={name:"fetch",arguments:{path:"wiki/index.md"}};
  const valid=await send("tools/call",call,{"Mcp-Name":"=?base64?ZmV0Y2g=?="});
  assert.equal(JSON.parse((await valid.json()).result.content[0].text).text,"example");
  const invalid=await send("tools/call",call,{"Mcp-Name":"capture"});
  assert.equal(invalid.status,400);
  assert.equal((await invalid.json()).error.code,-32020);
  assert.equal((await send("tools/list",{_meta:{}})).status,400);
  const refused=await send("server/discover",{},{},"2100-01-01");
  assert.equal(refused.status,400);
  assert.ok((await refused.json()).error.data.supported.includes(version));
  assert.equal((await send("not/implemented")).status,404);
});

test("an inaccessible Git tree fails closed when looking up the current forget registry",async()=>{
  const wiki=gitReader({repo:"owner/wiki",branch:"main",issueToken:async()=>"token",request:async url=>{
    if (url.endsWith("/git/commits/"+head)) return Response.json({tree:{sha:old}});
    return new Response(null,{status:404});
  }});
  await assert.rejects(wiki.read(".brain/forget.json",head),/GitHub tree unavailable/);
});

import {ideaService,withIdeas} from "./ideas.mjs";
test("only the opted-in Ideas worker gets bounded feedback from a visible dismissal",async()=>{
  const token=await digest("Bearer fixture");
  let status="dismissed", enabled=false, revoked=false;
  const api={tools:{idea_fetch:async({id})=>{
    if(revoked)throw new Error("no longer visible");
    return {id,status,events:[{action:"dismiss",feedback:"old"},{action:"dismiss",feedback:"a".repeat(900)},
                              {action:"comment",feedback:"private"}]};
  }}};
  const gateway=withIdeas(()=>null,api,name=>name==="BRAIN_IDEATOR_FEEDBACK"?(enabled?"1":"0"):token);
  const read=(role,method="dismissal")=>gateway(new Request(base,{method:"POST",
    headers:{"x-brain-ideas":role,authorization:"Bearer fixture"},body:JSON.stringify({method,args:{id:"a".repeat(32)}})}));
  assert.equal((await read("worker")).status,403);
  enabled=true;
  assert.equal((await read("ui")).status,403);
  assert.equal((await read("worker","idea_fetch")).status,403);
  assert.deepEqual(await (await read("worker")).json(),{feedback:"a".repeat(480)});
  status="pending";
  assert.deepEqual(await (await read("worker")).json(),{feedback:""});
  revoked=true;
  assert.equal((await read("worker")).ok,false);
});

test("Ideas isolate generation, deduplicate, require current versions, and repair interrupted acceptance",async()=>{
  const files={}, sent=new Set();
  let rev=0, interrupted=true,forget=null;
  const store={head:()=>rev,read:path=>files[path],commit(base,docs){
    assert.equal(base,rev++);for(const [p,data] of Object.entries(docs))files[p]=enc(data);
  }};
  const api=ideaService({store,wiki:{head:()=>head,read:()=>forget},fetchPage:()=>({text:"ok"}),
    raw:{capture(actor,kind,key){if(interrupted)throw Error("offline");sent.add(key);}}});
  const data={title:"Idea",purpose:"practical",proposal:"propose",category:"synergy",first_step:"try",value:"test",
    sources:["wiki/a.md","wiki/b.md"],revision:head,
    checks:Object.fromEntries(["value","feasibility","premises","novelty"].map(k=>[k,{pass:true,reason:"checked"}]))};
  const {id}=await api.publish(data);
  assert.equal((await api.publish(data)).duplicate,true);
  const event={id,key:"one",version:0,feedback:"ok"};
  const hash=await digest("Bearer worker");
  const machine=withIdeas(()=>null,api,()=>hash);
  assert.equal((await machine(new Request(base,{method:"POST",headers:{"x-brain-ideas":"worker",authorization:"Bearer worker"},body:JSON.stringify({method:"idea_accept",args:event})}))).status,403);
  const first=await api.tools.idea_comment(event,principal);
  assert.deepEqual(await api.tools.idea_comment(event,principal),first);
  await assert.rejects(api.tools.idea_comment({...event,feedback:"different"},principal),/Conflicting/);
  const commented=await api.tools.idea_fetch({id});
  assert.equal(commented.status,"pending");
  assert.equal(commented.events.length,1);
  await assert.rejects(api.tools.idea_accept({...event,key:"two"},principal));
  assert.equal(sent.size,0);
  const accept={id,key:"two",version:1};
  await assert.rejects(api.tools.idea_accept(accept,principal),/offline/);
  interrupted=false;
  await api.tools.idea_accept(accept,principal);
  assert.equal(sent.size,1);
  assert.equal((await api.tools.idea_fetch({id})).events.length,2);
  const second=await api.publish({...data,title:"Another idea"});
  const review={id:second.id,version:0};
  for (const [action,extra,status] of [
    ["defer",{until:"2099-01-01T00:00:00Z"},"deferred"],
    ["mark_notified",{},"deferred"],
    ["dismiss",{},"dismissed"],
  ]) {
    const args={...review,key:action,...extra};
    const decide=api.tools["idea_"+action];
    const result=await decide(args,principal);
    const writes=rev;
    assert.deepEqual(await decide(args,principal),result);
    assert.equal(rev,writes);
    const item=await api.tools.idea_fetch({id:review.id});
    assert.equal(item.events.length,++review.version);
    assert.equal(item.status,status);
    if(action==="defer")assert.equal(item.until,new Date(extra.until).toISOString());
    if(action==="mark_notified")assert.ok(item.notified_at);
  }
  assert.equal(sent.size,1);
  forget=enc("changed");
  assert.equal((await api.tools.ideas_list({status:"all"})).total,0);
});

test("One Ideas grant covers the whole review surface, separately from Wiki and capture",async()=>{
  const {tools}=ideaService({});
  const handler=makeHandler({...config,service:{...service(),...tools},
    authorize:async token=>({...principal,scopes:token==="ideas"?["brain:ideas"]:principal.scopes})});
  const list=async token=>(await (await handler(rpc(message("tools/list"),{token}))).json()).result.tools;
  const granted=await list("ideas");
  assert.deepEqual(granted.map(t=>t.name).sort(),Object.keys(tools).sort());
  assert.equal(granted.length,7);
  for(const tool of granted){
    assert.deepEqual(tool.securitySchemes,[{type:"oauth2",scopes:["brain:ideas"]}]);
    const denied=await handler(rpc(message("tools/call",{name:tool.name,arguments:{}}),{token:"writer"}));
    assert.equal(denied.status,403);
    const challenge=denied.headers.get("WWW-Authenticate");
    assert.match(challenge,/error="insufficient_scope"/);
    assert.match(challenge,/scope="brain:ideas"/);
    assert.match(challenge,/error_description=".+"/);
    const {result}=await denied.json();
    assert.equal(result.isError,true);
    assert.deepEqual(result._meta["mcp/www_authenticate"],[challenge]);
  }
  const visible=await list("writer");
  assert.deepEqual(visible.map(t=>t.name).sort(),["search","fetch","explain","capture",...Object.keys(tools)].sort());
  assert.deepEqual(visible.filter(t=>Object.hasOwn(tools,t.name)),granted);
});

test("Ideas discovery never authorizes a call and disappears when disabled", async()=>{
  const names=Object.keys(ideaService({}).tools);
  let calls=0;
  const stubs=Object.fromEntries(names.map(name=>[name,async()=>{calls++;return {};}]));
  const enabled=makeHandler({...config,service:{...service(),...stubs}});
  const disabled=makeHandler({...config,service:service()});
  for(const token of ["reader","capture-only"]){
    for(const handler of [enabled,disabled]){
      const res=await handler(rpc(message("tools/list"),{token}));
      const listed=(await res.json()).result.tools.map(t=>t.name);
      assert.deepEqual(listed.filter(name=>names.includes(name)).sort(),handler===enabled?[...names].sort():[]);
      assert.equal(listed.includes("capture"),token==="capture-only");
      assert.equal(listed.includes("search"),token==="reader");
    }
    for(const name of names){
      const res=await enabled(rpc(message("tools/call",{name,arguments:{}}),{token}));
      assert.equal(res.status,403);
      assert.equal((await res.json()).result.structuredContent,undefined);
    }
  }
  assert.equal((await enabled(rpc(message("tools/list"),{token:"identity-only"}))).status,403);
  assert.equal(calls,0);
});

test("compact fetch preserves pinned citation definitions and duplicate section anchors",async()=>{
  const text="---\nsources: [private-metadata]\n---\n# Main\n## Città\nFirst\n~~~\n## Città\n~~~\n## Città\nSecond [^s]\n### Details\nMore\n## Next\nOther\n[^s]: <https://example.test/1>\n";
  const svc=service({files:{"wiki/a.md":text},parseYaml:()=>({title:"Main",sources:["private-metadata"]})});
  const id=head+":wiki/a.md";
  assert.equal((await svc.fetch({id})).text,text);
  const result=await svc.fetch({id,section:"città-1",view:"compact"});
  assert.equal(result.id,id);
  assert.equal(result.sources_omitted,true);
  assert.match(result.text,/Second \[\^s\][\s\S]*More[\s\S]*\[\^s\]: <https/);
  assert.doesNotMatch(result.text,/First|Other|private-metadata/);
  assert.equal((await svc.fetch({id,section:"next",view:"compact"})).text,text);
  await assert.rejects(svc.fetch({id,section:"gone",view:"compact"}),/Section not found/);
});

test("projection checks the entire page before reducing it and fails safe for broken references",async()=>{
  const text="---\nsources: [x]\n---\n# Note\nA [^missing]\n";
  const files={"wiki/a.md":text},parseYaml=()=>({sources:["x"]});
  const args={id:"wiki/a.md",section:"note",view:"compact"};
  assert.equal((await service({files,parseYaml}).fetch(args)).fallback_reason,"preserve_provenance");
  files[".brain/forget.json"]=JSON.stringify({version:1,entries:[{id:"f",page_ids:[],paths:[],evidence_ids:["x"]}]});
  await assert.rejects(service({files,parseYaml}).fetch(args),/not found/);
});

test("search reports actual mode, forwards bounded filters and keeps exact references strict",async()=>{
  let sends=0;
  const calls=[];
  const svc=service({embed:async()=>{sends++;return {reason:"timeout"};},
    searchDB:async p=>{calls.push(p);return {wiki_sha:head,relaxed:true,metadata_ready:true,results:[]};}});
  const filters={project:"sample",kind:"decision",valid_at:"2024-02-29",group_by:"passage",include_indexes:true};
  const r=await svc.search({query:"Quale progetto?",filters});
  assert.equal(r.fallback_reason,"fact_filter");
  assert.equal(sends,0);
  assert.equal((await svc.search({query:"Quale progetto?"})).fallback_reason,"timeout");
  assert.equal(r.mode,"lexical");
  assert.equal(r.requested_mode,"hybrid");
  assert.equal(r.relaxed,true);
  assert.deepEqual(calls[0].p_filters,filters);
  for(const query of ['"name here"',"X2.3"]) assert.equal((await svc.search({query})).fallback_reason,"exact_query");
  for(const filters of [{valid_at:"2025-02-29"},{include_indexes:"true"},{group_by:"bad"},{unknown:1}])
    await assert.rejects(svc.search({query:"term",filters}),/filter/);
  assert.equal(sends,1);
});

test("a profile mismatch retries once without vectors, other RPC errors are never bypassed",async()=>{
  let n=0;
  const svc=service({embed:async()=>({embedding:[1],profile:"other"}),searchDB:async p=>{
    n++;
    if(p.p_embedding) throw Object.assign(new Error("different"),{code:"profile_mismatch"});
    assert.equal(p.p_profile,null);
    return {wiki_sha:head,results:[]};
  }});
  assert.equal((await svc.search({query:"sample"})).fallback_reason,"profile_mismatch");
  assert.equal(n,2);
  await assert.rejects(service({searchDB:async()=>{throw new Error("stale policy");}}).search({query:"x"}),/stale policy/);
});

test("context requires matching revisions and changes returns only safe Wiki paths",async()=>{
  const wiki={repo:"example/wiki",head:async()=>head,read:async()=>null,compare:async()=>[
    {filename:"wiki/a.md",status:"renamed",previous_filename:".brain/private.md",patch:"hidden"},
    {filename:".brain/ledger.json",status:"added"}]};
  const svc=brainTools({wiki,contextDB:async p=>{
    assert.equal(p.p_forget_hash,await digest(new Uint8Array()));
    if(p.p_sha!==head) return {state:"revision_mismatch",wiki_sha:head};
    return {state:"ready",wiki_sha:head,related:[{title:"B",path:"wiki/b.md",reason:"links_to"}]};
  }});
  assert.equal((await svc.context({id:head+":wiki/a.md"})).related[0].id,head+":wiki/b.md");
  assert.equal((await svc.context({id:old+":wiki/a.md"})).state,"revision_mismatch");
  await assert.rejects(svc.context({id:"wiki/a.md"}),/revision-pinned/);
  assert.deepEqual((await svc.changes({after:old})).changes,[{path:"wiki/a.md",status:"renamed"}]);
  wiki.compare=async()=>null;
  assert.equal((await svc.changes({after:old})).state,"reset_required");
  wiki.read=async()=>enc(JSON.stringify({version:1,entries:[{id:"f",paths:["wiki/a.md"],page_ids:[],evidence_ids:[]}]}));
  const blocked=brainTools({wiki,contextDB:async()=>assert.fail()});
  assert.equal((await blocked.changes({after:old})).state,"reset_required");
  await assert.rejects(blocked.context({id:old+":wiki/a.md"}),/Refresh/);
});

test("comparison restarts on a fork or a saturated GitHub file list",async()=>{
  for (const [status,count,ok] of [["diverged",1,false],["ahead",300,false],["ahead",2,true]]) {
    const git=gitReader({repo:"example/wiki",branch:"main",issueToken:async()=>"token",request:async url=>{
      assert.match(url,/compare\/[a-f0-9]{40}\.\.\.[a-f0-9]{40}\?per_page=1$/);
      return Response.json({status,merge_base_commit:{sha:old},files:Array(count).fill({filename:"wiki/a.md"})});
    }});
    assert.equal(Array.isArray(await git.compare(old,head)),ok);
  }
});

test("schema-compatible reads use the original read grant, filters and policy",async()=>{
  let last;
  const files={"wiki/demo.md":"# Example\nProof [^ref]\n## Part\nJust this [^ref]\n# Other\nHidden\n[^ref]: cited"};
  const svc=brainTools({wiki:{repo:"owner/wiki",head:async()=>head,compare:async()=>[],
      read:async p=>files[p]?enc(files[p]):null},
    searchDB:async p=>{last=p;return [{path:"wiki/demo.md",wiki_sha:head,title:"Demo",anchor:"part"}]},
    contextDB:async()=>({state:"ready",wiki_sha:head,related:[]}),embed:async()=>null});
  const search=await svc.search({query:'brain:filters {"group_by":"passage","project":"abc"}\nread',filters:{context:"work",limit:1}});
  assert.equal(last.p_context,"work");
  assert.equal(last.p_query,"read");
  assert.deepEqual(last.p_filters,{group_by:"passage",project:"abc"});
  const [hit]=search.results;
  const compact=await svc.fetch({id:hit.compact_id});
  assert.equal(compact.text,(await svc.fetch({id:hit.id,section:"part",view:"compact"})).text);
  assert.match(compact.text,/cited/);
  assert.doesNotMatch(compact.text,/Hidden/);
  assert.deepEqual(JSON.parse((await svc.fetch({id:hit.context_id})).text),await svc.context({id:hit.id}));
  assert.deepEqual(JSON.parse((await svc.fetch({id:"brain:changes:"+head})).text),await svc.changes({after:head}));
  const handler=makeHandler({...config,service:svc});
  const call=message("tools/call",{name:"fetch",arguments:{id:hit.context_id}});
  assert.equal((await handler(rpc(call,{token:"capture-only"}))).status,403);
  for(const key of ["context","limit","__proto__","mode","bogus"])
    await assert.rejects(svc.search({query:'brain:filters {"'+key+'":true}\nquestion'}));
  await assert.rejects(svc.fetch({id:hit.compact_id,sha:head}));
  await assert.rejects(svc.fetch({id:"brain:compact:"+head+":wiki/../private.md"}));
  await assert.rejects(svc.fetch({id:"brain:capture:"+head}));
  files[".brain/forget.json"]=JSON.stringify({version:1,entries:[{id:"f",paths:["wiki/demo.md"],page_ids:[],evidence_ids:[]}]});
  const restricted=service({files});
  await assert.rejects(restricted.fetch({id:hit.compact_id}),/not found/);
  await assert.rejects(restricted.fetch({id:hit.context_id}));
});

test("context retains typed navigation and leaves ordinary links unchanged",async()=>{
  const wiki={repo:"example/wiki",head:async()=>head,read:async()=>null};
  const svc=brainTools({wiki,contextDB:async()=>({state:"ready",wiki_sha:head,related:[
    {title:"Plan",path:"wiki/plan.md",reason:"links_to",relation:"instance_of"},
    {title:"Event",path:"wiki/event.md",reason:"linked_from",relation:"part_of"},
    {title:"Other",path:"wiki/other.md",reason:"shared_topic",relation:"related_to"},
    {title:"Old",path:"wiki/old.md",reason:"links_to"}
  ]})});
  const r=await svc.context({id:head+":wiki/a.md"});
  assert.deepEqual(r.related.map(x=>x.relation),["instance_of","part_of",undefined,undefined]);
  assert.ok(!("relation" in r.related[3]));
});

function explanationFixture({body, extra=[], getHead, ledger, calls=[]}={}) {
  const resource="https://github.com/owner/raw/blob/"+old+"/mcp/example/capture.json#L2-L4";
  const premise="https://github.com/owner/wiki/blob/"+old+"/wiki/plan.md";
  const sources=[{id:"s",resource},{id:"page",resource:premise},
    ...Array.from({length:22},(_,i)=>({id:"indirect-"+i,resource:resource+"-extra-"+i})),...extra];
  const text="---\nprivate: NOT-FOR-OUTPUT\n---\n"+(body??[
    "## Winter","- [decision] @valid[2025-01-01,2025-02-01) Wait. [^page]",
    "## Spring","- [preference] @valid[2025-02-01,) @supersedes[#winter] Go ahead. [^s]",
    "Outside the claim. [^page]", "[^s]: <"+resource+">","[^page]: <"+premise+">"
  ].join("\n"));
  const svc=service({files:{"wiki/choices.md":text,...(ledger?{".brain/forget.json":ledger}:{})},
    parseYaml:()=>({id:"choice",sources}),getHead,calls});
  return {svc,id:head+":wiki/choices.md",resource,premise};
}

test("explain scopes direct pins to the dated line and keeps same-page history opt-in",async()=>{
  const calls=[];
  const {svc,id,resource,premise}=explanationFixture({calls});
  const result=await svc.explain({id});
  assert.equal(result.claims.length,2);
  const [first,second]=result.claims;
  assert.equal(first.end,"2025-02-01");
  assert.equal(second.end,null);
  assert.equal(second.kind,"preference");
  assert.deepEqual(first.premises,[{key:"page",resource:premise}]);
  assert.deepEqual(second.direct_refs,[{key:"s",resource}]);
  assert.equal(second.previous,undefined);
  assert.doesNotMatch(JSON.stringify(result),/indirect-|Outside the claim|NOT-FOR-OUTPUT/);
  const one=await svc.explain({id,claim_id:second.claim_id,include_history:true});
  assert.equal(one.claims.length,1);
  assert.equal(one.claims[0].previous,first.claim_id);
  assert.ok(calls.every(([path])=>[".brain/forget.json","wiki/choices.md"].includes(path)));
});

test("explain ignores invalid dates, fenced examples, HTML comments and ordinary prose",async()=>{
  const fake="- [decision] @valid[2025-01-01,) Example. [^s]";
  const {svc,id}=explanationFixture({body:["~~~",fake,"~~~","<!--",fake,"-->",
    fake.replace("01-01","02-30"),fake.replace("01-01,)","01-02,2025-01-01)"),
    "Plain text. [^s]","[^s]: <https://example.test/>"].join("\n")});
  assert.deepEqual((await svc.explain({id})).claims,[]);
});

test("explain refuses unsupported pins, duplicate IDs and definitions",async()=>{
  const {resource}=explanationFixture();
  const line="- [decision] @valid[2025-01-01,) Wait. [^s]\n";
  const def="[^s]: <"+resource+">";
  for(const opts of [{body:line},{body:line+def+"\n"+def},{body:line+"[^s]: <https://example.test>"},
    {body:line+def,extra:[{id:"s",resource:"other"}]}]){
    const {svc,id}=explanationFixture(opts);
    const [claim]=(await svc.explain({id})).claims;
    assert.equal(claim.state,"unresolved");
    assert.deepEqual(claim.direct_refs,[]);
    assert.deepEqual(claim.unresolved,["s"]);
  }
});

test("explain requires the pinned Wiki ID and current disclosure checks",async()=>{
  const {svc,id}=explanationFixture();
  for(const args of [{id:"wiki/choices.md"},{id:head+":.brain/choices.md"},{id,include_history:1},
    {id,claim_id:"../other"},{id,claim_id:"L9999"}]) await assert.rejects(svc.explain(args));
  const ledger=JSON.stringify({version:1,entries:[{id:"f",page_ids:[],paths:[],evidence_ids:["indirect-7"]}]});
  const hidden=explanationFixture({ledger}).svc;
  await assert.rejects(hidden.explain({id}),/not found/i);
  await assert.rejects(hidden.explain({id:old+":wiki/choices.md"}),/Historical/);
  let count=0;
  const changing=brainTools({wiki:{repo:"owner/wiki",head:async()=>++count===1?head:old,
    read:async(path,sha)=>path===".brain/forget.json"?(sha===head?null:enc(ledger)):enc("# Page")}});
  await assert.rejects(changing.explain({id}),/policy changed/);
});

test("explain advertises a read grant and enforces it at invocation",async()=>{
  const {svc,id}=explanationFixture();
  const handler=makeHandler({...config,service:svc});
  const list=await (await handler(rpc(message("tools/list")))).json();
  const spec=list.result.tools.find(t=>t.name==="explain");
  assert.deepEqual(spec.securitySchemes,[{type:"oauth2",scopes:["brain:read"]}]);
  assert.equal(spec.annotations.readOnlyHint,true);
  const call=message("tools/call",{name:"explain",arguments:{id}});
  assert.equal((await handler(rpc(call,{token:"capture-only"}))).status,403);
  const ok=await (await handler(rpc(call))).json();
  assert.equal(ok.result.structuredContent.claims[1].state,"cited");
});

test("explain bounds listings and keeps duplicate headings addressable",async()=>{
  const {resource}=explanationFixture();
  const body=Array.from({length:25},(_,i)=>"## Snow\n- [decision] @valid[2025-01-01,) Plan "+i+" [^s]").join("\n")+
    "\n[^s]: <"+resource+">";
  const {svc,id}=explanationFixture({body});
  const first=await svc.explain({id});
  assert.equal(first.claims.length,24);
  assert.equal(first.truncated,true);
  assert.equal(first.claims[1].anchor,"snow-1");
  const next=await svc.explain({id,claim_id:"L50"});
  assert.equal(next.claims.length,1);
  assert.equal(next.claims[0].anchor,"snow-24");
  assert.equal(next.truncated,false);
});

test("explain never resolves a branch, relative traversal or a page with conflicting definitions",async()=>{
  const {resource}=explanationFixture();
  for (const value of [resource.replace(old,"main"),resource.replace("mcp","%2e%2e"),resource+"?token=bad",
    resource.replace("https://github.com","https://example.test")]) {
    const svc=service({files:{"wiki/a.md":"---\nid: a\n---\n- [decision] @valid[2025-01-01,) Example. [^s]\n[^s]: <"+value+">"},
      parseYaml:()=>({sources:[{id:"s",resource:value}]})});
    const result=await svc.explain({id:head+":wiki/a.md"});
    assert.equal(result.claims[0].state,"unresolved");
    assert.ok(!JSON.stringify(result).includes(value));
  }
});

test("explain preserves a final definition beside a managed boundary comment",async()=>{
  const {resource}=explanationFixture();
  const body=["<!-- dreamer:begin -->","- [decision] @valid[2025-01-01,) Example. [^s]",
    "[^s]: <"+resource+">","<!-- dreamer:end -->"].join("\n");
  const {svc,id}=explanationFixture({body});
  const [claim]=(await svc.explain({id})).claims;
  assert.equal(claim.state,"cited");
  assert.equal(claim.claim_id,"L2");
  assert.deepEqual(claim.direct_refs,[{key:"s",resource}]);
});

for(const example of contract.cases) {
  test("citation contract / "+example.name, async()=>{
    const pins={...contract.pins,trees:"🌳".repeat(410)};
    const body=example.body.replace(/[{]([\w-]+)[}]/g,(_,name)=>pins[name]);
    const sources=example.sources.map(([id,key])=>({id,resource:pins[key],evidence_id:"sample"}));
    const calls=[];
    const svc=service({files:{"wiki/contract.md":"---\nid: contract\n---\n"+body},
      parseYaml:()=>({sources}),calls});
    const result=await svc.explain({id:head+":wiki/contract.md"});
    assert.deepEqual(calls.map(([path])=>path),[".brain/forget.json","wiki/contract.md"]);
    assert.equal(result.claims.length,example.expected===null ? 0 : 1);
    if(!result.claims.length) return;
    const claim=result.claims[0], found={};
    for (const {key,resource} of claim.direct_refs) {
      assert.equal(resource,sources.find(s=>s.id===key).resource);
      found[key]="external";
    }
    for (const {key} of claim.premises) found[key]="premise";
    for (const key of claim.unresolved) found[key]="unresolved";
    assert.equal(claim.unresolved.length+claim.direct_refs.length+claim.premises.length,
      Object.keys(example.expected).length);
    assert.deepEqual(found,example.expected);
    assert.equal(claim.state,claim.unresolved.length?"unresolved":"cited");
  });
}

for(const example of contract.history) {
  test("claim history / "+example.name, async()=>{
    const calls=[],body=example.body+"\n[^s]: <"+contract.pins.raw+">";
    const {svc,id}=explanationFixture({body,calls});
    const {claims}=await svc.explain({id,include_history:true});
    const current=claims.find(c=>c.anchor==="now");
    const previous=example.expected && claims.find(c=>c.anchor===example.expected).claim_id;
    assert.equal(current.previous,previous);
    assert.deepEqual(calls.map(([path])=>path),[".brain/forget.json","wiki/choices.md"]);
  });
}

for(const [day,expected] of [
  ["2024-12-31",[]],["2025-01-01",["L2"]],["2025-01-31",["L2"]],
  ["2025-02-01",["L4"]],["2028-02-29",["L4"]]
]) {
  test("as-of / "+day,async()=>{
    const calls=[];
    const {svc,id}=explanationFixture({calls});
    const result=await svc.explain({id,valid_at:day,include_history:true});
    assert.deepEqual(result.claims.map(c=>c.claim_id),expected);
    if(expected[0]==="L4") assert.equal(result.claims[0].previous,"L2");
    assert.equal(result.truncated,false);
    assert.deepEqual(calls.map(([path])=>path),[".brain/forget.json","wiki/choices.md"]);
  });
}

test("as-of / reject invalid days before reading",async()=>{
  const calls=[];
  const {svc,id}=explanationFixture({calls});
  for(const valid_at of [false,null,20250101,"2025-02-29","2025-01-01T00:00Z","0000-01-01",""]) {
    await assert.rejects(svc.explain({id,valid_at}),e=>e.status===400);
  }
  assert.deepEqual(calls,[]);
});

test("as-of / distinguish a known inactive selector from an unknown one",async()=>{
  const {svc,id}=explanationFixture();
  const valid_at="2025-02-01";
  assert.deepEqual((await svc.explain({id,valid_at,claim_id:"L2"})).claims,[]);
  await assert.rejects(svc.explain({id,valid_at,claim_id:"L99"}),e=>e.status===404);
});

test("as-of / preserve both overlapping intervals without inferring an end",async()=>{
  const {resource}=explanationFixture();
  const body=["## A","- [decision] @valid[2025-01-01,) Wait. [^s]",
    "## B","- [decision] @valid[2025-02-01,) @supersedes[#a] Begin. [^s]","[^s]: <"+resource+">"].join("\n");
  const {svc,id}=explanationFixture({body});
  const result=await svc.explain({id,valid_at:"2025-02-14"});
  assert.deepEqual(result.claims.map(c=>c.claim_id),["L2","L4"]);
});

test("as-of / filter before the 24 row cap and retain unresolved evidence",async()=>{
  const body=[...Array(24).fill("- [decision] @valid[2024-01-01,2025-01-01) Closed. [^s]"),
    "- [decision] @valid[2025-01-01,) Current. [^missing]"].join("\n");
  const {svc,id}=explanationFixture({body});
  const all=await svc.explain({id});
  assert.equal(all.truncated,true);
  const result=await svc.explain({id,valid_at:"2025-01-02"});
  assert.equal(result.truncated,false);
  assert.deepEqual(result.claims.map(c=>c.claim_id),["L25"]);
  assert.deepEqual(result.claims[0].unresolved,["missing"]);
});

test("as-of / unfiltered calls retain the complete timeline",async()=>{
  const {svc,id}=explanationFixture();
  assert.deepEqual((await svc.explain({id})).claims.map(c=>c.claim_id),["L2","L4"]);
});

test("as-of / discover and invoke with the ordinary read grant",async()=>{
  const {svc,id}=explanationFixture();
  const handler=makeHandler({...config,service:svc});
  const list=await (await handler(rpc(message("tools/list")))).json();
  const spec=list.result.tools.find(t=>t.name==="explain");
  assert.deepEqual(spec.inputSchema.properties.valid_at,{type:"string",format:"date"});
  assert.deepEqual(spec.inputSchema.required,["id"]);
  const call=message("tools/call",{name:"explain",arguments:{id,valid_at:"2025-02-01"}});
  const ok=await (await handler(rpc(call))).json();
  assert.deepEqual(ok.result.structuredContent.claims.map(c=>c.claim_id),["L4"]);
});

test("dated response size / retrieve the current line without a second page read",async()=>{
  const {resource}=explanationFixture();
  const body=[...Array(24).fill("- [decision] @valid[2024-01-01,2025-01-01) Closed. [^s]"),
    "- [decision] @valid[2025-01-01,) Current. [^s]","[^s]: <"+resource+">"].join("\n");
  // Compare two cold readers so neither benefits from a cached policy.
  const before=[],after=[];
  const {svc,id}=explanationFixture({body,calls:before});
  const filtered=explanationFixture({body,calls:after});
  const all=await svc.explain({id});
  const selected=await filtered.svc.explain({id,valid_at:"2025-01-02"});
  assert.deepEqual(after,before);
  assert.deepEqual(before.map(([path])=>path),[".brain/forget.json","wiki/choices.md"]);
  assert.equal(all.claims.length,24);
  assert.equal(all.truncated,true);
  assert.deepEqual(selected.claims.map(c=>[c.claim_id,c.state]),[["L25","cited"]]);
  assert.ok(enc(JSON.stringify(selected)).length<enc(JSON.stringify(all)).length/10);
});

test("Ideas separate purpose from category, preserve old decisions and never promote hypotheses to tasks",async()=>{
  const files={},notes=[],reads=[];
  const store={head:()=>head,read:path=>files[path],commit(base,docs){
    for(const [p,data] of Object.entries(docs))files[p]=enc(data);
  }};
  const api=ideaService({store,wiki:{head:()=>head,read:()=>null},fetchPage:({path})=>{
    reads.push(path);return {text:"ok"};
  },raw:{capture(actor,kind,key,payload){notes.push(payload.text)}}});
  const gate={pass:true,reason:"checked"};
  const common={premises:gate,value:gate,novelty:gate};
  const data={title:"Reflect",purpose:"exploratory",proposal:"An analogy",category:"automation",
    first_step:"What if we reversed the order?",value:"New perspective",revision:head,
    sources:["wiki/a.md","wiki/b.md"],checks:{...common,perspective:gate}};
  await assert.rejects(api.publish({...data,purpose:"unknown"}),/purpose/);
  await assert.rejects(api.publish({...data,purpose:"practical"}),/Invalid proposal/);
  await assert.rejects(api.publish({...data,first_step:"Run it."}),/reflection/);
  const {id,status}=await api.publish(data);
  assert.equal(status,"pending");
  assert.deepEqual(reads,data.sources);
  assert.equal((await api.tools.ideas_list({})).items[0].purpose,"exploratory");
  assert.equal((await api.tools.idea_fetch({id})).purpose,"exploratory");
  assert.equal(notes.length,0);
  await api.tools.idea_accept({id,key:"reason",version:0},principal);
  assert.match(notes[0],/Hypothesis only/);
  assert.ok(notes[0].includes(data.first_step));
  for (const [title,failed] of [["Prerequisites","feasibility"],["Evidence","premises"]]){
    const result=await api.publish({...data,title,purpose:"practical",first_step:"Measure",
      checks:{...common,feasibility:gate,[failed]:{pass:false,reason:"Missing"}}});
    assert.equal(result.status,"filtered");
    await assert.rejects(api.tools.idea_accept({id:result.id,key:"blocked",version:0},principal),/closed/);
  }
  assert.equal((await api.tools.ideas_list({})).total,0);
  const legacy=await api.publish({...data,title:"Archive"});
  const path="ideas/"+legacy.id+".json",item=JSON.parse(new TextDecoder().decode(files[path]));
  delete item.purpose;
  item.checks.priority=item.checks.perspective;delete item.checks.perspective;
  files[path]=enc(JSON.stringify(item));
  await api.tools.idea_accept({id:legacy.id,key:"old",version:0},principal);
  assert.match(notes[1],/^Approved opportunity only/);
  assert.equal((await api.tools.idea_fetch({id:legacy.id})).purpose,undefined);
});

test("One current and distinctive topic can be offered from a normal search without another call",async()=>{
  const hit={path:"wiki/relay.md",wiki_sha:head,type:"concept",title:"Aurora relay",
    excerpt:"The Aurora relay moved uphill.",context:"field",anchor:"radio",score:0.0001};
  const other={...hit,title:"Dock",path:"wiki/dock.md",excerpt:"Aurora port authority."};
  async function check({query="Aurora relay",rows=[hit,other],filters={},data={},embed=true,advance=false}={}){
    let lookups=0,encodes=0,heads=0;
    const files=[];
    const svc=service({calls:files,getHead:async()=>++heads>1&&advance?old:head,
      embed:async()=>{encodes++;return embed?{embedding:[1],profile:"e5"}:null},
      searchDB:async()=>{lookups++;return {wiki_sha:head,relaxed:false,metadata_ready:true,results:rows,...data}}});
    const result=await svc.search({query,filters});
    assert.equal(lookups,1);
    assert.ok(encodes<=1);
    assert.ok(files.every(([path])=>path===".brain/forget.json"));
    assert.deepEqual(result.results.map(r=>r.path),rows.map(r=>r.path));
    return result.results.filter(r=>r.recall_hint==="topic").map(r=>r.path);
  }
  assert.deepEqual(await check(),[hit.path]);
  assert.deepEqual(await check({rows:[hit,other,{...other,path:"wiki/boat.md"}],filters:{limit:3}}),[hit.path]);
  const italian={...hit,title:"Orario traghetto",excerpt:"Orario del traghetto estivo."};
  assert.deepEqual(await check({query:"Orario traghetto",rows:[italian]}),[hit.path]);
  for (const options of [
    {rows:[]},{query:"relay"},{query:"progetto Aurora"},{query:"Aurora relay 2026"},
    {rows:[other,hit]},{rows:[{...hit,type:"profile"}]},{rows:[{...hit,score:999,excerpt:"No overlap"}]},
    {rows:[hit,{...other,title:hit.title}]},{rows:[hit,{...other,excerpt:hit.excerpt}]},
    {rows:[{...hit,excerpt:hit.excerpt+" @valid[2025-01-01,)"}]},
    {rows:[{...hit,wiki_sha:old}],data:{wiki_sha:old}},{advance:true},{data:{relaxed:true}},
    {data:{metadata_ready:false}},{embed:false},{filters:{mode:"lexical"}},
    {filters:{limit:1},rows:[hit]},{filters:{group_by:"passage"}},{filters:{include_indexes:true}}
  ])assert.deepEqual(await check(options),[]);
});

test("A clear vector lead and matching passage can suggest navigation on a relaxed question",async()=>{
  const question="When can I prune the apple trees?";
  const key="src-"+"a".repeat(20);
  const first={wiki_sha:head,path:"wiki/orchard.md",title:"Winter notes",type:"concept",
    excerpt:"Prune dormant apple trees after frost. [^"+key+"]",topic_support:true,
    direct_refs:[{key,resource:"https://github.com/owner/raw/blob/"+old+"/orchard.md"}]};
  const other={wiki_sha:head,path:"wiki/relay.md",title:"Radio",type:"concept",excerpt:"Dawn slot."};
  async function check({query=question,hit={},rival=other,data={},filters={},advanced=false,offline=false}={}) {
    let calls=0,encodes=0,heads=0;
    const rows=[{...first,...hit},...(rival?[rival]:[])];
    const api=service({getHead:async()=>++heads>1&&advanced?old:head,
      embed:async()=>{encodes++;return offline?null:{embedding:[1],profile:"fixture"};},
      searchDB:async()=>{calls++;return {wiki_sha:head,metadata_ready:true,relaxed:true,results:rows,...data};}});
    const response=await api.search({query,filters});
    assert.equal(calls,1);
    assert.ok(encodes<=1);
    assert.deepEqual(response.results.map(r=>r.path),rows.map(r=>r.path));
    for(const r of response.results){
      assert.ok(!("topic_support" in r));
      if(response.relaxed)assert.equal(r.direct_refs,undefined);
    }
    return response.results.filter(r=>r.recall_hint==="topic").map(r=>r.path);
  }
  assert.deepEqual(await check(),[first.path]);
  assert.deepEqual(await check({data:{relaxed:false}}),[first.path]);
  assert.deepEqual(await check({query:"Dove sono le batterie di ricambio?",
    hit:{excerpt:"Le batterie di ricambio sono nel cassetto."}}),[first.path]);
  for (const options of [
    {hit:{topic_support:undefined}},{hit:{topic_support:"true"}},{hit:{topic_support:false,score:999}},
    {rival:null},{rival:{...other,excerpt:"Prune apple trees in spring."}},
    {hit:{excerpt:"Prune apple branches."}},{hit:{excerpt:"Prune apple trees @valid[2025-01-01,)"}},
    {hit:{type:"profile"}},{hit:{type:"todo"}},{hit:{path:"wiki/orchard/index.md"}},
    {hit:{fact:{kind:"decision"}}},{query:"apple"},{query:"apple AND trees"},{query:'"apple trees"'},
    {query:"apple trees 2026"},{advanced:true},{offline:true},{data:{metadata_ready:false}},
    {data:{relaxed:undefined}},{filters:{mode:"lexical"}},{filters:{limit:2}},
    {filters:{include_indexes:true}},{filters:{group_by:"passage"}},{filters:{kind:"decision"}},
    {filters:{valid_at:"2026-03-01"}}
  ])assert.deepEqual(await check(options),[]);
});

test("Only complete pins on the first three current strict results can save a fetch",async()=>{
  const key="src-"+"a".repeat(20),resource="https://github.com/owner/raw/blob/"+old+"/notes/a.md#L1-L3";
  const hit={path:"wiki/relay.md",wiki_sha:head,type:"concept",title:"Aurora relay",
    excerpt:"The Aurora relay moved uphill. [^"+key+"]",direct_refs:[{key,resource,extra:"omit"}]};
  async function check({row={},data={},query="Aurora relay",filters={},advance=false,fallback=false}={}){
    let lookups=0,heads=0;
    const calls=[];
    const svc=service({calls,getHead:async()=>++heads>1&&advance?old:head,
      embed:async()=>fallback?null:{embedding:[1],profile:"e5"},
      searchDB:async()=>{lookups++;return {wiki_sha:head,relaxed:false,metadata_ready:true,
        results:Array.from({length:4},(_,i)=>({...hit,path:"wiki/relay"+i+".md",...row})),...data}}});
    const result=await svc.search({query,filters});
    assert.equal(lookups,1);
    assert.ok(calls.every(([path])=>path===".brain/forget.json"));
    assert.equal(result.results[3].direct_refs,undefined);
    return result.results[0].direct_refs;
  }
  assert.deepEqual(await check(),[{key,resource}]);
  for(const args of [{advance:true},{fallback:true},{data:{relaxed:true}},{data:{metadata_ready:false}},
    {filters:{mode:"lexical"}},{filters:{group_by:"passage"}},{filters:{include_indexes:true}},
    {query:"relay 2026"},{row:{fact:{}}},{row:{type:"todo"}},{row:{direct_refs:[]}},
    {row:{excerpt:hit.excerpt+" [^other]"}},{row:{direct_refs:[{key,resource},{key,resource}]}},
    ...["main", "other", "path"].map(v=>({row:{direct_refs:[{key,resource:v==="main"?resource.replace(old,"main"):
      v==="other"?resource.replace("owner/raw","owner/other"):resource.replace("notes","%2e%2e")} ]}}))
  ])assert.equal(await check(args),undefined);
});

const modelFile=".brain/mental-models.json", modelID="brain:model:station";
const sourceKey="src-"+"a".repeat(20);
const pin="https://github.com/owner/raw/blob/"+old+"/observations.md#L1-L5";
const modelMeta={id:"tower",context:"station",sources:[{id:sourceKey,resource:pin}]};
const notice="Check the wind before leaving.";
const modelDoc=(words=notice)=>"---\nid: tower\n---\n# Safety\n\n"+words+" [^"+sourceKey+"]\n\n"+
  "## Other\nOther work.\n\n[^"+sourceKey+"]: <"+pin+">\n";
const modelPath="wiki/tower.md";

async function setupModel(words=notice){
  const files={[modelPath]:modelDoc(words)},meta=structuredClone(modelMeta);
  const selector={anchor:"safety",lines:[2]};
  const result=await modelSection(files[modelPath],meta,"owner/raw",selector,"2026-03-01");
  selector.hash=result.hash;
  const page={path:modelPath,id:meta.id,sections:[selector]};
  const station={context:meta.context,pages:[page]};
  const calls=[];
  function build(options={}){
    files[modelFile]=JSON.stringify({version:1,models:{station}});
    return service({files,calls,parseYaml:()=>meta,
      embed:()=>assert.fail("no encoding"),searchDB:()=>assert.fail("no database search"),...options});
  }
  return {files,meta,station,page,selector,build,calls};
}

test("A mental model returns current complete Wiki lines with revision and line numbers",async()=>{
  const {files,build,calls}=await setupModel();
  let sha=head;
  const svc=build({getHead:async()=>sha});
  const result=await svc.fetch({id:modelID});
  assert.equal(result.text,result.url+"\n# Safety\nL6 · "+notice);
  assert.equal(result.url,"https://github.com/owner/wiki/blob/"+head+"/"+modelPath);
  assert.deepEqual(calls.map(c=>c[0]),[".brain/forget.json",modelFile,modelPath]);
  files[modelPath]=modelDoc("Never leave in high wind.").replace("Other work.","Changed elsewhere.");
  sha=old;
  const updated=await svc.fetch({id:modelID});
  assert.match(updated.text,/Never leave/);
  assert.ok(!updated.text.includes(notice)&&updated.url.includes(old));
  assert.ok(!updated.text.includes("Other work")&&!updated.text.includes(pin));
});

test("Multiple reviewed pages share one snapshot and cannot yield a partial answer",async()=>{
  const {files,station,page,build,calls}=await setupModel();
  const next="wiki/hut.md";
  station.pages.push({...page,path:next,id:"hut"});
  files[next]=modelDoc("Carry water.").replace("id: tower","id: hut");
  const svc=build({parseYaml:s=>({...modelMeta,id:s.split(": ")[1]})});
  const result=await svc.fetch({id:modelID});
  assert.ok(result.text.includes(notice)&&result.text.includes("Carry water."));
  assert.ok(calls.every(c=>c[1]===head));
  assert.equal(result.text.split("/blob/"+head+"/").length,3);
  delete files[next];
  await assert.rejects(svc.fetch({id:modelID}),/review/);
});

test("Model reads refuse lost evidence, drift, alternate contexts and ambiguous citations",async t=>{
  const cases={
    "removed page":({files})=>delete files[modelPath],
    "missing heading":({files})=>files[modelPath]=modelDoc().replace("# Safety","# Plans"),
    "inserted text":({files})=>files[modelPath]=modelDoc().replace("## Other","Conflicting direction.\n## Other"),
    "uncited":({files})=>files[modelPath]=modelDoc().replace(" [^"+sourceKey+"]",""),
    "changed target":({files,meta})=>{
      const other=pin.replace(old,head);
      files[modelPath]=modelDoc().replace(pin,other);
      meta.sources[0].resource=other;
    },
    "wrong owner":({meta})=>meta.sources[0].resource=pin.replace("owner/raw","other/raw"),
    "duplicate metadata":({meta})=>meta.sources.push(meta.sources[0]),
    "duplicate definition":({files})=>files[modelPath]+="[^"+sourceKey+"]: <"+pin+">",
    "wrong ID":({meta})=>meta.id="different",
    "different context":({meta})=>meta.context="external",
    "retired":({meta})=>meta.status="retired",
    "indirect":({meta})=>meta.depends_on=["other"],
    "expired":({files})=>files[modelPath]=modelDoc("- [decision] @valid[2000-01-01,2001-01-01) "+notice),
    "superseded elsewhere":({files})=>files[modelPath]+="\n- [decision] @valid[2020-01-01,) @supersedes[#safety] Cancel. [^"+sourceKey+"]",
    "altered offsets":({selector})=>selector.lines=[2,2],
    "invalid path":({page})=>page.path="wiki/../secret.md",
    "too many pages":({station,page})=>station.pages=Array(4).fill(page)
  };
  for(const [name,mutate] of Object.entries(cases))await t.test(name,async()=>{
    const s=await setupModel();
    mutate(s);
    await assert.rejects(s.build().fetch({id:modelID}),/review/);
  });
});

test("A reviewed dated slot expires on its exclusive UTC end date",async()=>{
  const words="- [preference] @valid[2026-03-01,2026-04-01) "+notice;
  const {files,meta,selector}=await setupModel(words);
  for(const day of ["2026-02-28","2026-04-01"])
    assert.equal(await modelSection(files[modelPath],meta,"owner/raw",selector,day),null);
  const current=await modelSection(files[modelPath],meta,"owner/raw",selector,"2026-03-01");
  assert.equal(current.hash,selector.hash);
  assert.match(current.quotes[1],/preference/);
});

test("Forget directives, Git races, missing configuration and invalid arguments fail closed",async()=>{
  const {files,build}=await setupModel();
  for(const field of ["paths","page_ids","evidence_ids"]){
    const row={id:"f",paths:[],page_ids:[],evidence_ids:[]};
    row[field]=[field==="paths"?modelPath:field==="page_ids"?"tower":sourceKey];
    files[".brain/forget.json"]=JSON.stringify({version:1,entries:[row]});
    await assert.rejects(build().fetch({id:modelID}),/review/);
  }
  delete files[".brain/forget.json"];
  let heads=0;
  await assert.rejects(build({getHead:async()=>++heads===1?head:old}).fetch({id:modelID}),/review/);
  await assert.rejects(service().fetch({id:modelID}),/review/);
  await assert.rejects(build().fetch({id:"brain:model:constructor"}),/review/);
  await assert.rejects(build().fetch({id:modelID,sha:old}),/alone/);
  await assert.rejects(build().fetch({id:"brain:model:../raw"}),/Invalid/);
});

test("Model discovery and reads use only the existing read-scoped fetch",async()=>{
  const {build,calls}=await setupModel();
  const handler=makeHandler({...config,service:build()});
  const tools=await (await handler(rpc(message("tools/list")))).json();
  const fetchSpec=tools.result.tools.find(t=>t.name==="fetch");
  assert.match(fetchSpec.description,/brain:model:/);
  const call=message("tools/call",{name:"fetch",arguments:{id:modelID}});
  const denied=await handler(rpc(call,{token:"capture-only"}));
  assert.equal(denied.status,403);
  assert.equal(calls.length,0);
  const result=await (await handler(rpc(call))).json();
  assert.ok(result.result.structuredContent.text.includes(notice));
});

test("reference questions retry only an empty current lexical result with identical scope",async()=>{
  const calls=[];
  const row={path:"wiki/radio.md",wiki_sha:head,title:"Polar radio",context:"field",score:1};
  const svc=service({embed:async()=>assert.fail("no vectors"),searchDB:async p=>{
    calls.push(p);
    return {wiki_sha:head,metadata_ready:true,results:p.p_query==="R4.2 Polar Radio"?[row]:[]};
  }});
  const result=await svc.search({query:"Che cosa sai di R4.2 Polar Radio?",
    filters:{project:"station",type:"concept",context:"field",limit:3}});
  assert.equal(result.results[0].path,row.path);
  assert.equal(result.mode,"lexical");
  assert.equal(result.relaxed,true);
  assert.equal(result.results[0].direct_refs,undefined);
  assert.equal(calls.length,2);
  assert.deepEqual(calls[1],{...calls[0],p_query:"R4.2 Polar Radio"});
  for(const query of ["R4.2",'What do you know about "R4.2"?',"Tell me about R4.2 OR B5",
                      "Tell me about 2019","Tell me about R4.2 and R5","Tell me about R4.2-rc",
                      "Tell me about R4.2 on 2025-01-01"]) {
    calls.length=0;
    await svc.search({query});
    assert.equal(calls.length,1,query);
  }
  for(const filters of [{kind:"decision"},{valid_at:"2020-12-01"},{group_by:"passage"},{include_indexes:true}]){
    calls.length=0;
    await svc.search({query:"Tell me about R4.2",filters});
    assert.equal(calls.length,1);
  }
});

test("reference question preserves original hits and refuses to mix revisions",async()=>{
  const query="Tell me about B-74";
  let calls=0;
  const svc=service({searchDB:async()=>({wiki_sha:head,metadata_ready:true,
    results:[{path:"wiki/a.md",wiki_sha:head,score:++calls}]})});
  assert.equal((await svc.search({query})).relaxed,false);
  assert.equal(calls,1);
  const changing=service({searchDB:async p=>({wiki_sha:p.p_query===query?head:old,metadata_ready:true,results:[]})});
  await assert.rejects(changing.search({query}),/index change/);
});

import {referenceRanking, referenceVariants, synthesisRanking} from "./search-shadow.mjs";

const topic="a1".repeat(12), subject="wiki/concepts/synthesis-"+topic+".md";
const prompt="Which constraints matter across field surveys?";
const variant="Quali vincoli contano in più campagne di ricerca?";
const sample=i=>({path:i==="S"?subject:"wiki/notes/page-"+i+".md",wiki_sha:head,
  context:"survey",type:"concept",title:"Example",excerpt:"Test passage"});
function comparison({initial=[1,2,3],other=["S",2],numeric=true,synthesis=true,
  active=true,forgotten=[],metadata={},skip=false,mutate=r=>r,profile="demo",fail=false,relaxed=true}={}) {
  const events=[],queue=[],calls=[],embeddings=[],reads=[];
  let rev=head;
  const meta={id:"synthesis-"+topic,reflection_topic:topic,reflection_version:"8".repeat(64),
    reflection_stamp:"9".repeat(64),type:"concept",context:"survey",depends_on:["field-a","field-b"],
    sources:[{id:"case-a"},{id:"case-b"}],...metadata};
  const svc=brainTools({wiki:{repo:"sample/wiki",head:async()=>rev,
    read:async(path,sha)=>{
      reads.push([path,sha]);
      if(path===".brain/forget.json") return enc(JSON.stringify({version:1,entries:forgotten}));
      return skip?null:enc("---\ncontent: test\n---\nBody");
    }},
    parseYaml:()=>meta,
    embed:async q=>{embeddings.push(q);return {profile:embeddings.length===1?"demo":profile,embedding:[1]};},
    searchDB:async p=>{
      calls.push(p);
      if(fail&&calls.length>1) throw Error("error containing private terms");
      const data={wiki_sha:head,metadata_ready:true,relaxed,
        results:(calls.length===1?initial:other).map(sample)};
      return calls.length===1?data:mutate(data);
    },shadow:active?{numeric,synthesis,defer:f=>queue.push(f),report:d=>events.push(d)}:null});
  return {svc,queue,events,calls,embeddings,reads,change(){rev=old;}};
}
const synthesisRequest={query:prompt,filters:{synthesis_query:variant,context:"survey",type:"concept",project:"orchard",limit:5}};
const datedQuestion="Che cosa è successo al sensore Station il 12 luglio 2025?";

test("search discovery publishes the optional translation only for participating hosts",async()=>{
  for(const enabled of [false,true,false]){
    const handle=makeHandler({...config,service:service(),synthesisShadow:enabled});
    const response=await (await handle(rpc(message("tools/list")))).json();
    const search=response.result.tools.find(t=>t.name==="search");
    assert.equal(search.inputSchema.properties.filters.properties.synthesis_query?.maxLength,enabled?512:undefined);
    assert.deepEqual(search.securitySchemes[0].scopes,["brain:read"]);
  }
  for(const synthesis_query of [42,"","a\nb","x".repeat(513)]) {
    await assert.rejects(service().search({query:prompt,filters:{synthesis_query}}),/alternate/);
  }
});

test("secondary search is deferred, bounded, scoped and invisible to the caller",async()=>{
  const base=comparison({active:false});
  const expected=await base.svc.search(synthesisRequest);
  assert.equal(base.queue.length,0);
  const c=comparison();
  const actual=await c.svc.search(synthesisRequest);
  assert.deepEqual(actual,expected);
  assert.equal(c.calls.length,1);
  assert.equal(c.queue.length,1);
  assert.equal(c.events.length,0);
  await c.queue[0]();
  assert.deepEqual(actual,expected);
  assert.deepEqual(c.embeddings,[prompt,variant]);
  assert.equal(c.calls.length,2);
  assert.deepEqual(c.calls[1],{...c.calls[0],p_query:variant});
  assert.deepEqual(c.calls[0].p_filters,{type:"concept",project:"orchard"});
  assert.deepEqual(c.reads.at(-1),[subject,head]);
  const [event]=c.events;
  assert.equal(event.position,3);
  assert.equal(event.outcome,"alternate");
  assert.deepEqual(Object.keys(event).sort(),["arm","baseline_count","baseline_ms","encodings","lookups",
    "outcome","position","result_count","shadow_ms"]);
  assert.ok(!JSON.stringify(event).includes("survey"));
});

test("top two stay fixed and local synthesis avoids a second embedding",async()=>{
  for(const initial of [[1,2,"S"],[1,2,3,4,"S"]]){
    const c=comparison({initial});
    const result=await c.svc.search(synthesisRequest);
    await c.queue[0]();
    assert.equal(c.embeddings.length,1);
    assert.equal(c.calls.length,1);
    assert.equal(c.events[0].outcome,initial.length===5?"local":"unchanged");
    assert.deepEqual(result.results.map(r=>r.path),initial.map(i=>sample(i).path));
    const replay=synthesisRanking(initial.map(sample),null,5);
    assert.deepEqual(replay.rows.slice(0,3).map(r=>r.path),[1,2,"S"].map(i=>sample(i).path));
    assert.equal(new Set(replay.rows.map(v=>v.path)).size,initial.length);
  }
  assert.equal(synthesisRanking([sample(1)],["S"].map(sample),3).source,"unchanged");
  assert.equal(synthesisRanking([1,2,3].map(sample),[4,5,6,"S"].map(sample),3).source,"absent");
});

test("ignore stale, erased, unavailable or out-of-scope candidates",async()=>{
  for(const option of [{profile:"changed"},{fail:true},{skip:true},{metadata:{reflection_version:"invalid"}},
    {metadata:{reflection_stamp:null}},{metadata:{depends_on:["only"]}},{metadata:{sources:[]}},
    {metadata:{context:"wrong"}},{metadata:{status:"archived"}},
    {forgotten:[{id:"remove",page_ids:["field-b"],paths:[],evidence_ids:[]}]},
    {mutate:r=>({...r,metadata_ready:false})},{mutate:r=>({...r,wiki_sha:old})},
    {mutate:r=>({...r,results:[{...sample("S"),wiki_sha:old}]})},
    {mutate:r=>({...r,results:[{...sample("S"),context:"elsewhere"}]})},{moved:true}]) {
    const c=comparison(option);
    const original=await c.svc.search(synthesisRequest);
    if(option.moved)c.change();
    await c.queue[0]();
    assert.equal(c.events[0].outcome,"discarded");
    assert.equal(c.events[0].result_count,0);
    assert.equal(original.results[2].path,sample(3).path);
    assert.doesNotMatch(JSON.stringify(c.events),/private terms/);
  }
});

test("no expansion on literal, filtered, disabled or strict searches",async()=>{
  for(const [query,filters,options] of [
    [prompt,{},{}],[prompt,{synthesis_query:variant},{synthesis:false}],
    [prompt,{synthesis_query:variant},{relaxed:false}],
    [prompt,{synthesis_query:variant,limit:2},{}],[prompt,{synthesis_query:prompt},{}],
    [datedQuestion,{}, {numeric:false}],[datedQuestion,{mode:"lexical"},{}],
    [datedQuestion,{kind:"decision"},{}],[datedQuestion,{valid_at:"2025-01-01"},{}],
    [datedQuestion,{include_indexes:true},{}],[datedQuestion,{group_by:"passage"},{}],
    ['Did "Station" change in 2025?',{},{}],["Year 2025 AND Station?",{},{}],
    ["Qual è il costo del 12 maggio 2025?",{},{}],["AX-123",{},{}]]) {
    const c=comparison({initial:[],...options});
    await c.svc.search({query,filters});
    assert.equal(c.queue.length,0,query);
  }
});

test("numeric recovery preserves date and code, joins distinct ranks, never changes empty results",async()=>{
  assert.deepEqual(referenceVariants("Dove sono i risultati di QA-99.3 del 12 luglio 2025?"),
    ["QA-99.3 12 luglio 2025","QA-99.3 12 July 2025"]);
  const c=comparison({initial:[],other:[1,2]});
  const actual=await c.svc.search({query:datedQuestion,filters:{limit:3,context:"survey"}});
  await c.queue[0]();
  assert.deepEqual(actual.results,[]);
  assert.equal(actual.fallback_reason,"exact_query");
  assert.deepEqual(c.embeddings,[]);
  assert.deepEqual(c.calls.slice(1).map(p=>p.p_query),["Station 12 luglio 2025","Station 12 July 2025"]);
  for(const p of c.calls) assert.deepEqual(p,{...c.calls[0],p_query:p.p_query,p_embedding:null,p_profile:null});
  assert.equal(c.events[0].lookups,2);
  assert.equal(c.events[0].result_count,2);
  assert.deepEqual(referenceRanking([[1,2,3],[2,4,5]].map(l=>l.map(sample)),4),[1,2,4,3].map(sample));
  const ok=comparison({initial:[1]});
  await ok.svc.search({query:datedQuestion});
  assert.equal(ok.queue.length,0);
});

test("count only eligible searches and bound production labels",async()=>{
  const {searchOutcome}=await import("./handler.mjs");
  const ok={requested_mode:"hybrid",mode:"hybrid"};
  assert.equal(searchOutcome(ok),"ok");
  assert.equal(searchOutcome(ok,{"memini.dev/diagnostic":true}),null);
  assert.equal(searchOutcome({requested_mode:"lexical",mode:"lexical"}),null);
  const fallback=why=>searchOutcome({...ok,mode:"lexical",fallback_reason:why});
  for(const reason of ["exact_query","fact_filter","query_limit"])assert.equal(fallback(reason),null);
  for(const reason of ["rate_limit","worker_limit","timeout","upstream_5xx","profile_mismatch"])
    assert.equal(fallback(reason),reason);
  assert.equal(fallback("private text"),"other");
});

test("only the hosted observer records ordinary search outcomes",async()=>{
  const counts=[];
  const handler=makeHandler({...config,onOutcome:value=>counts.push(value),
    service:{search:async()=>({requested_mode:"hybrid",mode:"hybrid",results:[]})}});
  for(const diagnostic of [true,false]){
    const response=await handler(rpc({jsonrpc:"2.0",id:1,method:"tools/call",
      params:{name:"search",arguments:{query:"buoy"},_meta:{"memini.dev/diagnostic":diagnostic}}}));
    assert.equal(response.status,200);
  }
  assert.deepEqual(counts,["ok"]);
});
