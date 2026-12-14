import { initialize, vocabulary, tokenize, profile } from "./encoder.mjs";

const utf8=new TextEncoder();
const get=(name:string)=>Deno.env.get(name);
const asset=(file:string)=>Deno.readFile(new URL("./assets/"+file,import.meta.url));
const reject=(status:number)=>new Response(null,{status,headers:{"Cache-Control":"no-store"}});
const answer=(data:unknown)=>Response.json(data,{headers:{"Cache-Control":"no-store"}});
const region=get("SB_REGION")??"unknown";

async function load() {
  const [vocab,encoder]=await Promise.all([
    asset("vocab.bin").then(vocabulary),
    Promise.all([asset("encoder.wasm"),asset("core.bin")]).then(([a,b])=>initialize(a,b)),
  ]);
  return {vocab,encoder};
}
let cache:ReturnType<typeof load>|undefined;
async function lookup(ids:number[]) {
  const url=get("BRAIN_POSTGREST_URL")!.replace(/\/+$/,"")+"/rpc/brain_e5_words";
  const res=await fetch(url,{method:"POST",signal:AbortSignal.timeout(2500),redirect:"error",
    headers:{Authorization:"Bearer "+get("BRAIN_POSTGREST_TOKEN"),apikey:get("BRAIN_POSTGREST_API_KEY")!,
      "Content-Type":"application/json"},body:JSON.stringify({p_ids:ids})});
  if(!res.ok) throw Error("word lookup");
  const rows=await res.json();
  if(!Array.isArray(rows)||rows.length!==ids.length) throw Error("incomplete rows");
  const out=new Uint8Array(rows.length*388);
  for(let i=0;i<rows.length;i++){
    const raw=atob(rows[i]);
    if(raw.length!==388) throw Error("invalid row");
    for(let j=0;j<388;j++) out[i*388+j]=raw.charCodeAt(j);
  }
  return out;
}

async function authorized(request:Request,body:string) {
  const stamp=request.headers.get("x-brain-time")??"";
  const mac=request.headers.get("x-brain-signature")??"";
  const token=get("BRAIN_POSTGREST_TOKEN");
  if(!token || !/^\d{13}$/.test(stamp) || Math.abs(Date.now()-Number(stamp))>60000 ||
     !/^[a-f0-9]{64}$/.test(mac)) return false;
  const key=await crypto.subtle.importKey("raw",utf8.encode(token),{name:"HMAC",hash:"SHA-256"},false,["verify"]);
  return crypto.subtle.verify("HMAC",key,Uint8Array.from(mac.match(/../g)!,x=>parseInt(x,16)),
    utf8.encode("memini-e5/v1\n"+stamp+"\n"+body));
}

Deno.serve(async request=>{
  const path=new URL(request.url).pathname.replace(/^\/memini-e5(?=\/|$)/,"");
  if(request.method==="GET" && path==="/health") return answer({status:"ok",profile,region,precision:"q6/q8"});
  if(request.method!=="POST" || !["/embed","/probe"].includes(path)) return reject(404);
  if(!request.body || !(Number(request.headers.get("Content-Length"))>0 &&
      Number(request.headers.get("Content-Length"))<=8192)) return reject(413);
  const body=await request.text();
  let text:string;
  if(path==="/probe"){
    // The deploy job may run one fixed synthetic example with a short-lived random proof.
    const expected=JSON.parse(new TextDecoder().decode(await asset("check.json")));
    const hash=await crypto.subtle.digest("SHA-256",utf8.encode(body));
    if(Date.now()>expected.until || btoa(String.fromCharCode(...new Uint8Array(hash)))!==expected.digest)
      return reject(401);
    text="Come chiedo un rimborso se il treno arriva in ritardo?";
  } else {
    if(!await authorized(request,body)) return reject(401);
    try { text=JSON.parse(body).text; } catch {return reject(400);}
  }
  if(typeof text!=="string"||!text.trim()||text.length>512) return reject(422);
  let stage="load";
  try{
    const {vocab,encoder}=await (cache??=load());
    const ids=tokenize(text,vocab);
    if(!ids) return reject(422);
    stage="lookup";
    const words=await lookup(ids);
    stage="encode";
    const embedding=encoder(words);
    return answer({profile,embedding,precision:"q6/q8"});
  }catch{
    if(stage==="load") cache=undefined;
    console.error("E5 inference failed",stage);
    return reject(503);
  }
});
