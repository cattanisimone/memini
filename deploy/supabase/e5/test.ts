import assert from "node:assert/strict";
import {nativeQuery} from "../functions/memini-mcp/native.ts";
import {tokenize, vocabulary, initialize} from "../functions/memini-e5/encoder.mjs";

Deno.test("E5 request is signed and bound to the exact body, no bearer forwarded", async()=>{
  const text="Quale abbonamento?", token="fixture-only";
  const origin=new URL("https://supabase.co");
  origin.hostname="example."+origin.hostname;
  const request=async (url:string | URL | Request,options?:RequestInit)=>{
    assert.equal(url,origin.origin+"/functions/v1/memini-e5/embed");
    assert.equal(options?.redirect,"error");
    const headers=new Headers(options?.headers);
    assert.equal(headers.has("authorization"),false);
    assert(!JSON.stringify(options).includes(token));
    const utf8=new TextEncoder();
    const key=await crypto.subtle.importKey("raw",utf8.encode(token),{name:"HMAC",hash:"SHA-256"},false,["verify"]);
    const stamp=headers.get("x-brain-time");
    const mac=Uint8Array.from(headers.get("x-brain-signature")!.match(/../g)!,x=>parseInt(x,16));
    const signed="memini-e5/v1\n"+stamp+"\n"+JSON.stringify({text});
    assert(await crypto.subtle.verify("HMAC",key,mac,utf8.encode(signed)));
    assert(!await crypto.subtle.verify("HMAC",key,mac,utf8.encode(signed+"x")));
    return new Response(null,{status:546});
  };
  assert.equal((await nativeQuery(text,origin.origin,token,request)).reason,"worker_limit");
  assert.equal((await nativeQuery(text,"https://other.invalid",token,request)).reason,"invalid_origin");
  assert.equal((await nativeQuery("x".repeat(513),origin.origin,token,request)).reason,"query_limit");
});

Deno.test("packed worker matches the pinned multilingual reference",async()=>{
  const root=Deno.args[0];
  const file=(name:string)=>Deno.readFile(root+"/"+name);
  const table=await vocabulary(await file("vocab.bin"));
  const wasm=await file("encoder.wasm"),core=await file("core.bin");
  const {instance}=await WebAssembly.instantiate(wasm,{env:{exp:Math.exp}});
  assert((instance.exports.memory as WebAssembly.Memory).buffer.byteLength<32*1024*1024);
  await assert.rejects(()=>initialize(wasm,core.subarray(1)),/layout/);
  const encode=await initialize(wasm,core);
  const ids=tokenize("Come chiedo un rimborso se il treno arriva in ritardo?",table);
  assert(ids);
  assert.equal(tokenize("X ".repeat(65),table),null);
  const source=await Deno.open(Deno.args[1]+"/words.bin",{read:true});
  const words=new Uint8Array(ids.length*388);
  try{
    for (let i=0;i<ids.length;i++){
      await source.seek(ids[i]*388,Deno.SeekMode.Start);
      assert.equal(await source.read(words.subarray(i*388,i*388+388)),388);
    }
  }finally{source.close();}
  const reference=JSON.parse(await Deno.readTextFile(new URL("./reference.json",import.meta.url)));
  const vector=encode(words);
  const cosine=vector.reduce((sum:number,value:number,i:number)=>sum+value*reference[i],0);
  assert(cosine>.995);
  assert.deepEqual(encode(words),vector);
});
