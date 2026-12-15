import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {projectTools} from "./projects.mjs";
import {brainTools} from "./service.mjs";
import {makeHandler} from "./handler.mjs";
import {installationTokens} from "./github.mjs";

const owner="example-owner", repo=owner+"/example", main="a".repeat(40), old="b".repeat(40),
  detached="c".repeat(40), root="1".repeat(40), docs="2".repeat(40);
const path="docs/R&D (!).md", source="First\r\nRiga due\r\nThird\r\n";
const sha256=s=>createHash("sha256").update(s).digest("hex");
const blobID=s=>createHash("sha1").update("blob "+Buffer.byteLength(s)+"\0").update(s).digest("hex");
const blob=blobID(source);
const file=(path,content,mode="100644")=>({path,type:"blob",mode,sha:blobID(content),size:Buffer.byteLength(content)});
const dir=(path,sha)=>({path,type:"tree",mode:"040000",sha});
const baseMeta={id:1234,owner:{login:owner},full_name:repo,default_branch:"release/docs",fork:false};

function fixture({meta=baseMeta,content=source,missing=false,truncated=false,blobBody=content,history,kits=false,otherBlobs={}}={}) {
  const calls=[],tokens=[],files=[
    file("R&D (!).md",content),file("another.md",content),file("credentials.json","secret"),
    file("shortcut",content,"120000"),{path:"child",type:"commit",mode:"160000",sha:main}
  ];
  const directories={[root]:[dir("docs",docs),dir(".git",docs),dir("archives",docs),
    file(".env",content),file("token.txt",content),file("cert.pem",content)],
  [docs]:files};
  if (kits) {
    const kit="3".repeat(40), skills="4".repeat(40), name="5".repeat(40),
      workflows="6".repeat(40), github="7".repeat(40);
    directories[root].push(...[".agents",".claude",".codex"].map(p=>dir(p,kit)),dir(".github",github));
    directories[github]=[dir("workflows",workflows),file("settings.json",content)];
    directories[workflows]=[file("ci.yml",content),file("hook.sh",content),dir("nested",name),file("token.yaml",content)];
    directories[kit]=[dir("skills",skills),file("settings.json",content),dir("hooks",name)];
    directories[skills]=[dir("memory",name),file("loose.md",content)];
    directories[name]=[file("SKILL.md",content),file(".env",content),file("secrets.json",content)];
  }
  const api=async(url,options)=>{
    const u=new URL(url), p=u.pathname, git="/repos/"+repo+"/git/";
    assert.equal(u.origin,"https://api.github.com");
    if (p==="/graphql") {
      assert.equal(options.method,"POST"); assert.equal(options.redirect,"error");
      assert.equal(options.headers.Authorization,"Bearer repo-read");
      const payload=JSON.parse(options.body); assert.match(payload.query,/^query ProjectFileHistory/);
      assert.match(payload.query,/history\(first:5,path:\$path\)/);
      assert.doesNotMatch(payload.query,/mutation|message|author|email|patch|diff/i);
      assert.deepEqual(payload.variables,{owner,name:"example",sha:main,path});
      calls.push("/graphql");
      return Response.json(history);
    }
    assert.equal(options.method,"GET");
    assert.equal(options.redirect,"error"); assert.ok(options.signal);
    calls.push(p+u.search);
    if (p==="/installation/repositories") {
      assert.equal(options.headers.Authorization,"Bearer catalogue");
      assert.deepEqual([...u.searchParams],[["per_page","50"],["page","1"]]);
      return Response.json({total_count:53,repositories:[meta,
        {...meta,id:801,full_name:owner+"/renamed-raw"}, {...meta,full_name:owner+"/memini-wiki"},
        {...meta,full_name:owner+"/extra-archive"},{...meta,full_name:"other/example",owner:{login:"other"}}]});
    }
    assert.equal(options.headers.Authorization,"Bearer repo-read");
    if (missing) return new Response(null,{status:404});
    if (p==="/repos/"+repo) return Response.json(meta);
    if (p===git+"ref/heads/release/docs") return Response.json({object:{sha:main}});
    if (p.startsWith("/repos/"+repo+"/compare/")) {
      assert.equal(u.searchParams.get("page"),"2"); assert.equal(u.searchParams.get("per_page"),"1");
      return Response.json({status:p.includes(old)?"ahead":"diverged",merge_base_commit:{sha:old}});
    }
    if (p===git+"commits/"+main || p===git+"commits/"+old) return Response.json({sha:p.slice(-40),tree:{sha:root}});
    if (p.startsWith(git+"trees/")) return Response.json({sha:p.slice(-40),truncated,tree:directories[p.slice(-40)]});
    if (p.startsWith(git+"blobs/") && Object.hasOwn(otherBlobs,p.slice(-40))) return new Response(otherBlobs[p.slice(-40)]);
    if (p===git+"blobs/"+blobID(content)) {
      assert.equal(options.headers.Accept,"application/vnd.github.raw+json");
      return new Response(blobBody);
    }
    throw Error("Unexpected synthetic Git endpoint "+p);
  };
  const projects=projectTools({projectOwner:owner,storeIDs:[801,802,803],excludedRepos:[owner+"/extra-archive"],installToken:async()=>"catalogue",
    repoToken:async target=>{tokens.push(target);return "repo-read";},request:api});
  return {projects,calls,tokens};
}

test("catalogue, tree and immutable line citation carry only scoped bounded results",async()=>{
  const {projects,calls,tokens}=fixture();
  assert.deepEqual(await projects.project_list({}),{repositories:[{repo,default_branch:"release/docs"}],next_page:2});
  const tree=await projects.project_tree({repo});
  assert.deepEqual(tree,{repo,sha:main,path:"",entries:[{name:"docs",type:"directory"}],next_offset:null});
  const listed=await projects.project_tree({repo,sha:main,path:"docs"});
  assert.deepEqual(listed.entries.map(e=>e.name),["R&D (!).md","another.md"]);
  const item=await projects.project_fetch({repo,sha:old,path,start_line:2,end_line:80});
  const url="https://github.com/"+repo+"/blob/"+old+"/docs/R%26D%20%28%21%29.md#L2-L3";
  const hash=sha256(repo+"\n"+path).slice(0,32),id="project-"+hash+"-"+blob+"-"+sha256(url).slice(0,20);
  assert.deepEqual(item,{id,evidence_id:id,origin_ids:["project-file-"+hash,"project-blob-"+blob],
    repo,sha:old,path,blob_sha:blob,start_line:2,end_line:3,text:"Riga due\nThird",url});
  assert.ok(calls.some(p=>p.includes("/compare/"))); assert.ok(tokens.every(t=>t===repo));
});

test("rejects foreign/memory repositories, restricted paths and unsafe Git objects before blob access",async()=>{
  const {projects,calls}=fixture();
  for (const target of [owner+"/memini-raw",owner+"/MEMINI-IMPORTS",owner+"/extra-archive",
    "stranger/project","https://api.example/other","example-owner/.."]) {
    await assert.rejects(projects.project_fetch({repo:target,sha:main,path}));
  }
  for(const name of ["docs/../README.md",".git/config","docs/.env","docs/api-token.json","docs/private.pem","docs/privateKey.json","docs/cache.sqlite","docs/file\u202e.md",
    "archives/source.json","docs\\name","x".repeat(1025),("x/").repeat(21)+"y","docs/shortcut","docs/child"]) {
    await assert.rejects(projects.project_fetch({repo,sha:main,path:name}));
  }
  await assert.rejects(projects.project_fetch({repo,sha:"main",path}));
  await assert.rejects(projects.project_fetch({repo,sha:detached,path}));
  assert.ok(!calls.some(p=>p.includes("/git/blobs/")));
  for(const meta of [{...baseMeta,id:802},{...baseMeta,full_name:owner+"/renamed"},
    {...baseMeta,fork:true,source:{id:803,full_name:owner+"/moved"},parent:baseMeta}]) {
    const f=fixture({meta}); await assert.rejects(f.projects.project_fetch({repo,sha:main,path}));
    assert.ok(!f.calls.some(p=>p.includes("/git/blobs/")));
  }
  await assert.rejects(fixture({missing:true}).projects.project_fetch({repo,sha:main,path}));
  await assert.rejects(fixture({truncated:true}).projects.project_tree({repo}));
});

test("validates range, upstream body size, content type and known credential markers",async()=>{
  const {projects}=fixture();
  for(const opts of [{start_line:0},{start_line:4},{start_line:2,end_line:1},{end_line:81}]) {
    await assert.rejects(projects.project_fetch({repo,sha:main,path,...opts}));
  }
  for(const content of ["a".repeat(8193),"a".repeat(128*1024+1),"\0binary","-----BEGIN OPENSSH PRIVATE KEY-----\nsample",
    "x\ngh"+"p_"+"q".repeat(32)]) {
    await assert.rejects(fixture({content}).projects.project_fetch({repo,sha:main,path}));
  }
  const window=await fixture({content:"first\n"+"x".repeat(8192)}).projects.project_fetch({repo,sha:main,path});
  assert.equal(window.text,"first"); assert.equal(window.end_line,1);
  for(const blobBody of ["different byte count","X".repeat(Buffer.byteLength(source)),new Uint8Array(Buffer.byteLength(source)).fill(255)]) {
    await assert.rejects(fixture({blobBody}).projects.project_fetch({repo,sha:main,path}));
  }
});

function gated(projects,ids,getHead=async()=>main) {
  return brainTools({projects,wiki:{head:getHead,read:async()=>new TextEncoder().encode(JSON.stringify({
    version:1,entries:ids.length?[{id:"f",paths:[],page_ids:[],evidence_ids:ids}]:[]}
  ))},raw:{},embed:async()=>null,searchDB:async()=>[],parseYaml:()=>({})});
}
test("a forgotten project citation hides revisions, ranges and aliases before reading file content",async()=>{
  const {projects}=fixture(), first=await projects.project_fetch({repo,sha:old,path,start_line:1,end_line:1});
  for(const id of [first.id,...first.origin_ids]) {
    const state=fixture(),service=gated(state.projects,[id]);
    await assert.rejects(service.project_fetch({repo,sha:main,path,start_line:2,end_line:2}));
    const listing=await service.project_tree({repo,path:"docs"});
    assert.ok(!listing.entries.some(e=>e.name==="R&D (!).md"));
    if(id!==first.origin_ids[0]) await assert.rejects(service.project_fetch({repo,sha:main,path:"docs/another.md"}));
    assert.ok(!state.calls.some(p=>p.includes("/git/blobs/")));
  }
  await assert.rejects(gated(projects,["project-"+"a".repeat(20)]).project_tree({repo}));
  let reads=0;
  const changing=brainTools({projects,wiki:{head:async()=>++reads===1?old:main,
    read:async(_,s)=>s===old?null:new TextEncoder().encode(JSON.stringify({version:1,entries:[{
      id:"f",paths:[],page_ids:[],evidence_ids:[first.id]}]}))}});
  await assert.rejects(changing.project_fetch({repo,sha:main,path}),/policy changed/);
});

test("the project MCP surface requires brain:read and exposes no project mutation",async()=>{
  const {projects,calls}=fixture();
  const handler=makeHandler({resourceURL:"https://brain.example/mcp",issuer:"test",
    authorize:async token=>({scopes:[token]}),service:gated(projects,[])});
  const send=(scope,method,params={})=>handler(new Request("https://brain.example/mcp",{method:"POST",
    headers:{"Content-Type":"application/json","Authorization":"Bearer "+scope},body:JSON.stringify({jsonrpc:"2.0",id:1,method,params})}));
  const r=await (await send("brain:read","tools/list")).json();
  assert.deepEqual(r.result.tools.map(t=>t.name),["search","fetch","explain","project_list","project_tree","project_history","project_fetch"]);
  assert.ok(r.result.tools.slice(-4).every(t=>t.annotations.readOnlyHint));
  const w=await (await send("brain:capture","tools/list")).json();
  assert.deepEqual(w.result.tools.map(t=>t.name),["capture"]);
  const blocked=await send("brain:capture","tools/call",{name:"project_fetch",arguments:{repo,sha:main,path}});
  assert.equal(blocked.status,403); assert.equal(calls.length,0);
});

test("separately cached token grants are downscoped and the catalog cannot write",async()=>{
  const grants=[];
  const issue=installationTokens({appID:"8",installationID:"9",sign:async()=>"fixture-signature",request:async(url,opt)=>{
    assert.equal(url,"https://api.github.com/app/installations/9/access_tokens");
    assert.equal(opt.method,"POST"); assert.equal(opt.headers.Authorization,"Bearer fixture-signature");
    grants.push(JSON.parse(opt.body)); return Response.json({token:"synthetic",expires_at:"2999-01-01T00:00:00Z"});
  }});
  await issue(null,false); await issue(repo,false); await issue(repo,false);
  assert.deepEqual(grants,[{permissions:{metadata:"read"}},{repositories:["example"],permissions:{contents:"read"}}]);
  await assert.rejects(issue(null,true));
});

test("path history publishes bounded verified activity times without diff or message contents",async()=>{
  const textBefore="Revision one", secret="-----BEGIN PRIVATE KEY-----";
  const point=(oid,file)=>({oid:oid.repeat(40),committedDate:"2026-03-10T12:15:00Z",file,
    message:"untrusted secret commit message",author:{email:"not-returned@example.test"}});
  const entry=(content,mode=0o100644)=>({path,mode,type:"blob",oid:blobID(content),size:Buffer.byteLength(content)});
  const nodes=[point("a",entry(source)),point("b",entry(textBefore)),point("d",entry(secret)),
    point("e",entry(source,0o120000)),point("f",null)];
  const data=nodes=>({data:{repository:{nameWithOwner:repo,object:{oid:main,history:{nodes}}}}});
  const opts={history:data(nodes),otherBlobs:{[blobID(textBefore)]:textBefore,[blobID(secret)]:secret}};
  const {projects}=fixture(opts), result=await gated(projects,[]).project_history({repo,sha:main,path});
  assert.deepEqual(result,{repo,sha:main,path,commits:[main,old].map(sha=>({sha,date:"2026-03-10T12:15:00.000Z",
    url:"https://github.com/"+repo+"/blob/"+sha+"/docs/R%26D%20%28%21%29.md"}))});
  const blocked=fixture(opts), out=await gated(blocked.projects,["project-blob-"+blobID(textBefore)])
    .project_history({repo,sha:main,path});
  assert.deepEqual(out.commits.map(x=>x.sha),[main]);
  assert.ok(!blocked.calls.some(p=>p.endsWith("/blobs/"+blobID(textBefore))));
  const unavailable=fixture(opts);
  await assert.rejects(gated(unavailable.projects,["project-blob-"+blob]).project_history({repo,sha:main,path}));
  assert.ok(!unavailable.calls.includes("/graphql"));
  for (const history of [data([...nodes,nodes[0]]),data([nodes[0],nodes[0]]),{errors:[{message:"hidden"}]},
    data([{...nodes[0],committedDate:"not a timestamp"}])]) {
    await assert.rejects(fixture({...opts,history}).projects.project_history({repo,sha:main,path}));
  }
});

test("project-authored workflows and agent skills are browsable below explicit roots only",async()=>{
  const {projects}=fixture({kits:true});
  const list=async path=>(await projects.project_tree({repo,sha:main,path})).entries.map(e=>e.name);
  assert.deepEqual(await list(".github"),["workflows"]);
  assert.deepEqual(await list(".github/workflows"),["ci.yml"]);
  assert.equal((await projects.project_fetch({repo,sha:main,path:".github/workflows/ci.yml"})).blob_sha,blob);
  for (const dir of [".agents",".claude",".codex"]) {
    assert.deepEqual(await list(dir),["skills"]); assert.deepEqual(await list(dir+"/skills"),["memory"]);
    assert.deepEqual(await list(dir+"/skills/memory"),["SKILL.md"]);
    assert.equal((await projects.project_fetch({repo,sha:main,path:dir+"/skills/memory/SKILL.md"})).blob_sha,blob);
  }
  for(const name of [".github",".github/workflows",".github/workflows/hook.sh",".github/workflows/nested/x.yaml",
    ".github/settings.json",".agents/skills/loose.md",".claude/settings.json",".codex/hooks/file",
    ".agents/skills/memory/.env","docs/.github/workflows/sample.yml",".codex/skills/memory/secrets.json"]) {
    await assert.rejects(projects.project_fetch({repo,sha:main,path:name}));
    await assert.rejects(projects.project_history({repo,sha:main,path:name}));
  }
});