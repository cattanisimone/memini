// Real stateless MCP handler and services over loopback. All stores are disposable.
import {createServer} from "node:http";
import {makeHandler} from "../../mcp/handler.mjs";
import {brainTools} from "../../mcp/service.mjs";
import {ideaService} from "../../mcp/ideas.mjs";
import {canonical, digest, Problem} from "../../mcp/util.mjs";

const sha = "a".repeat(40), path = "wiki/buoy.md";
const bytes = text => new TextEncoder().encode(text);
const wiki = {
  repo:"aurora/wiki", head:async()=>sha,
  read:async p=>p.startsWith("wiki/") ? bytes("# Aurora\n- [decision] @valid[2026-01-01,) Sample at dawn [^station]\n") : null,
  compare:async()=>[{filename:path,status:"modified"}]
};
const records = new Map();
const raw = {repo:"aurora/raw",async capture(writer,kind,key,payload) {
  const evidence_id = "mcp/"+writer+"/"+await digest(key);
  const created = !records.has(evidence_id);
  const record = canonical({kind,payload});
  if (!created && records.get(evidence_id)!==record) throw new Problem(409,"Key conflict");
  records.set(evidence_id,record);
  return {evidence_id,path:evidence_id+"/capture.json",sha,created};
}};
const issuer = "https://issuer.example.test", subject = "operator";
const service = brainTools({
  wiki,raw,embed:async()=>null,forgetWriters:[await digest(issuer+"\n"+subject)],
  searchDB:async p=>({wiki_sha:sha,results:[{path,title:"Aurora",wiki_sha:sha,excerpt:p.p_query,context:p.p_context}]}),
  contextDB:async p=>({state:p.p_sha===sha?"ready":"revision_mismatch",wiki_sha:sha,
    related:[{title:"Radio",path:"wiki/radio.md",reason:"links_to",relation:"part_of"}]})
});
const files = new Map();
const store = {head:async()=>sha,read:async p=>files.get(p)??null,
  commit:async(_,updates)=>Object.entries(updates).forEach(([k,v])=>files.set(k,bytes(v)))};
const ideas = ideaService({store,wiki,raw,fetchPage:service.fetch});
await ideas.publish({title:"Radio review",purpose:"practical",value:"Avoid overlap",first_step:"Compare schedules",
  proposal:"Compare the slots",category:"synergy",revision:sha,sources:[path,"wiki/radio.md"],
  checks:Object.fromEntries(["premises","value","novelty","feasibility"].map(k=>[k,{pass:true,reason:"OK"}]))});
Object.assign(service,ideas.tools);
const base = "https://aurora.example.test/mcp";
const handler = makeHandler({resourceURL:base,issuer,service,authorize:async token=>{
  if (!["reader","operator"].includes(token)) throw Error("Unknown token");
  return {issuer,subject,scopes:token==="reader"?["brain:read"]:["brain:read","brain:capture","brain:ideas"]};
}});
const server = createServer(async(req,res)=>{
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const response = await handler(new Request(new URL(req.url,base),{
    method:req.method,headers:req.headers,body:Buffer.concat(chunks)}));
  res.writeHead(response.status,Object.fromEntries(response.headers));
  res.end(Buffer.from(await response.arrayBuffer()));
});
server.listen(0,"127.0.0.1",()=>console.log("http://127.0.0.1:"+server.address().port+"/mcp"));
