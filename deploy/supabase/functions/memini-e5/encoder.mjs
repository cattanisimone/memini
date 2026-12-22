// Fixed revision, pooling, prefix and dimensionality shared with the passage index.
export const profile="e5-v2:intfloat/multilingual-e5-small@fd1525a9fd15316a2d503bf26ab031a61d056e98:384:l2:windowed:single-item";
export const maxTokens=64;
const dim=384;
const utf8=new TextEncoder();

export async function vocabulary(compressed){
  const stream=new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
  const bytes=new Uint8Array(await new Response(stream).arrayBuffer());
  const count=250002, scores=new Float32Array(bytes.buffer,0,count);
  const slots=new Uint32Array(524288), offsets=new Uint32Array(count);
  let p=4*count;
  for(let id=0;id<count;id++){
    offsets[id]=p;
    const end=p+1+bytes[p];
    let h=2166136261;
    for(p++;p<end;p++) h=Math.imul(h^bytes[p],16777619);
    let slot=h&524287;
    while(slots[slot]) slot=(slot+1)&524287;
    slots[slot]=id+1;
  }
  if(p!==bytes.length) throw Error("Invalid vocabulary");
  return {bytes,scores,slots,offsets};
}

// Hashed UTF-8 vocabulary with exact collision checks. Viterbi decoding of
// metaspace-delimited unigram pieces for ordinary natural-language queries.
export function tokenize(raw,table){
  if (raw.length>512 || /<s>|<\/s>|<unk>|<mask>|<pad>|[\p{C}]/u.test(raw)) return null;
  const text=("query: "+raw.trim()).normalize("NFKC").replace(/\s+/gu," ").trim();

  const tokens=[0];
  for(const word of text.split(" ")){
    const bytes=utf8.encode("▁"+word);
    const n=bytes.length;
    const scores=new Float64Array(n+1).fill(-Infinity);
    scores[0]=0;
    const from=new Uint32Array(n+1), ids=new Uint32Array(n+1);
    for(let i=0;i<n;i++){
      if(!Number.isFinite(scores[i])) continue;
      let h=2166136261;
      for(let j=i;j<Math.min(n,i+48);j++){
        h=Math.imul(h^bytes[j],16777619);
        const len=j-i+1;
        for(let slot=h&524287;;slot=(slot+1)&524287){
          const id=table.slots[slot]-1;
          if(id<0) break;
          const at=table.offsets[id];
          if(table.bytes[at]!==len) continue;
          let b=0;
          while(b<len && bytes[i+b]===table.bytes[at+1+b]) b++;
          if(b!==len) continue;
          const score=scores[i]+table.scores[id];
          if(score>scores[j+1]){
            scores[j+1]=score;
            from[j+1]=i;
            ids[j+1]=id;
          }
          break;
        }
      }
    }
    // Never approximate an unsupported character or silently truncate the query.
    if(!Number.isFinite(scores[n])) return null;
    const pieces=[];
    for(let j=n;j>0;j=from[j]) pieces.push(ids[j]);
    tokens.push(...pieces.reverse());
    if(tokens.length>=maxTokens) return null;
  }
  return [...tokens,2];
}

export async function initialize(wasm,core){
  const {instance}=await WebAssembly.instantiate(wasm,{env:{exp:Math.exp}});
  const m=instance.exports, base=m.weights();
  const mem=new Uint8Array(m.memory.buffer);
  if(core.length!==16432128) throw Error("Unexpected model layout");
  let src=0,dst=0;
  function load(size,target=base+dst*4){
    mem.set(core.subarray(src,src+size),target);
    src+=size;
  }
  function floats(n){load(4*n);dst+=n;}
  function linear(rows,width){
    load(rows*(4+width*3/4),m.staging());
    m.unpack(dst,rows,width);
    // Offsets are measured in float slots. Each row has a scale and signed bytes.
    dst+=rows+rows*width/4;
    floats(rows);
  }
  floats((maxTokens+2)*dim);
  for(let i=0;i<12;i++){
    for(let j=0;j<4;j++) linear(dim,dim);
    floats(2*dim);
    linear(4*dim,dim);
    linear(dim,4*dim);
    floats(2*dim);
  }
  if(src!==core.length) throw Error("Unexpected model layout");
  const x=new Float32Array(m.memory.buffer,m.inputs(),maxTokens*dim);
  return function encode(words){
    const len=words.length/388;
    if(!Number.isInteger(len) || len<1 || len>maxTokens) throw Error("Invalid input shape");
    const rows=new DataView(words.buffer,words.byteOffset,words.byteLength);
    for(let i=0;i<len;i++){
      const scale=rows.getFloat32(i*388,true);
      for(let j=0;j<dim;j++) x[i*dim+j]=scale*rows.getInt8(388*i+4+j);
    }
    if(m.run(len)!==dst) throw Error("Invalid encoder layout");
    const vector=Array.from(x.subarray(0,dim));
    if(!(Math.abs(Math.hypot(...vector)-1)<1e-4)) throw Error("Invalid embedding");
    return vector;
  };
}
