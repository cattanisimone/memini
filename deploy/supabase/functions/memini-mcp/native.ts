// Forward the query to one fixed, same-project function. Never send a database
// credential or a user OAuth token to the worker in the request.
export async function nativeQuery(text:string, origin:string, token:string, request=fetch) {
  if(text.length>512) return {reason:"query_limit"};
  if(!/^https:\/\/[a-z0-9]+\.supabase\.co$/.test(origin)) return {reason:"invalid_origin"};
  const body=JSON.stringify({text});
  const stamp=String(Date.now()), utf8=new TextEncoder();
  const key=await crypto.subtle.importKey("raw",utf8.encode(token),{name:"HMAC",hash:"SHA-256"},false,["sign"]);
  const signature=await crypto.subtle.sign("HMAC",key,utf8.encode("memini-e5/v1\n"+stamp+"\n"+body));
  const hex=Array.from(new Uint8Array(signature),v=>v.toString(16).padStart(2,"0")).join("");
  const r=await request(origin+"/functions/v1/memini-e5/embed",{method:"POST",redirect:"error",body,
    headers:{"Content-Type":"application/json","x-brain-time":stamp,"x-brain-signature":hex},
    signal:AbortSignal.timeout(6000)});
  if(r.status===422) return {reason:"query_limit"};
  if(!r.ok) return {reason:r.status===546?"worker_limit":r.status===429?"rate_limit":
    r.status>=500?"upstream_5xx":"http_error"};
  const result=await r.json();
  if(!result || typeof result.profile!=="string" || !Array.isArray(result.embedding) ||
    result.embedding.length!==384 || !result.embedding.every(Number.isFinite) ||
    Math.abs(Math.hypot(...result.embedding)-1)>0.001) return {reason:"invalid_response"};
  return {profile:result.profile,embedding:result.embedding};
}
