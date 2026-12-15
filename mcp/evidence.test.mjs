import test from "node:test";
import assert from "node:assert/strict";
import {projectPage} from "./retrieval.mjs";

const sources=Array.from({length:24},(_,i)=>({
  id:"s"+i, resource:"https://github.com/example/archive/blob/"+"a".repeat(40)+"/log.md#L"+(i+1)
}));
const defs=sources.map(s=>"[^"+s.id+"]: <"+s.resource+">");
const note="## Route\nUse the ferry. [^s0] [^s1] [^s2]";
const prefix="# Port\nEarlier note. [^s3]\n";
const meta={sources};
const compact={view:"compact",section:"route"};
const project=(body,opts=compact,data=meta)=>projectPage(prefix+body,data,opts);

for (const count of [3,8,24]) {
  test("visible evidence among "+count+" source definitions",()=>{
    const page=note+"\n"+defs.slice(0,count).join("\n");
    const result=project(page);
    console.log("sources", count, "bytes", Buffer.byteLength(result.text));
    assert.equal(result.view,"compact");
    assert.equal(result.text,note+"\n"+defs.slice(0,3).join("\n"));
  });
}
for(const [name,extra] of [
  ["missing","Text [^undefined]"],["duplicate",defs[0]],["continued","    continuation"]
]) test("preserve provenance for "+name,()=>{
  const body=[note,...defs,extra].join("\n");
  const result=project(body);
  assert.equal(result.fallback_reason,"preserve_provenance");
  assert.equal(result.text,prefix+body);
});
test("no inline citations keeps the full page",()=>{
  assert.equal(project(["## Route","- [Chart](map.md)",...defs].join("\n")).view,"full");
});
test("full and unscoped reads retain source definitions",()=>{
  const body=[note,...defs].join("\n");
  assert.equal(project(body,{}).text,prefix+body);
  assert.equal(project(body,{view:"compact"}).text,prefix+body);
  assert.equal(project(body,{section:"route"}).text,body);
});
test("keep handwritten, nested, unverified and fenced definitions",()=>{
  const other=["[^extra]: Read [^s4] too.", "[^s5]: <https://example.test/revised>",
    "~~~",defs[6],"~~~"];
  const body=[note,...other,...defs.slice(0,5),defs[7]].join("\n");
  const {text}=project(body);
  for (const line of [...other,defs[4]]) assert.ok(text.includes(line),line);
});
test("keep cited definitions outside the requested section",()=>{
  const body=[note,"## End",...defs].join("\n");
  const result=project(body);
  for (const def of defs.slice(0,3)) assert.equal(result.text.split(def).length,2);
  assert.ok(!result.text.includes(defs[3]));
});
test("an ambiguous frontmatter key never authorizes pruning",()=>{
  const text=[note,...defs].join("\n");
  assert.ok(project(text,compact,{sources:[...sources,sources[3]]}).text.includes(defs[3]));
});
test("preserve a continuation separated by a blank line",()=>{
  const body=[note,...defs,"","    more context"].join("\n");
  assert.ok(project(body).text.includes(defs.at(-1)));
});
test("keep indirect evidence even if it is only referenced from another definition",()=>{
  const body=[note,...defs,"[^other]: See [^s23]."].join("\n");
  assert.ok(project(body).text.includes(defs.at(-1)));
});
