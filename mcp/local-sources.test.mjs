import assert from "node:assert/strict";
import test from "node:test";
import {brainTools} from "./service.mjs";
import {passageRefs} from "./retrieval.mjs";

const base="http://127.0.0.1:8765/git", sha="a".repeat(40);
const wiki={repo:"sample/wiki", head:async()=>sha, read:async path=>
  path==="wiki/example.md" ? new TextEncoder().encode("# Example\n") : null};

test("a local service and a hosted service keep independent citation bases", async()=>{
  for(const [sourceBase,expected] of [[base+"/",base],[undefined,"https://github.com"]]){
    const service=brainTools({wiki,sourceBase,parseYaml:()=>({})});
    const result=await service.fetch({path:"wiki/example.md"});
    assert.equal(result.url,expected+"/sample/wiki/blob/"+sha+"/wiki/example.md");
  }
  for(const bad of ["https://example.invalid","http://127.0.0.1:0/git","http://127.0.0.1:99999/git",
                    "http://127.0.0.1:80/git/../other","http://user@127.0.0.1:80/git"]){
    assert.throws(()=>brainTools({wiki,sourceBase:bad}));
  }
});

test("passage references match the exact configured base and preserve line validation",()=>{
  const key="src-"+"a".repeat(20);
  const ref={key,resource:base+"/sample/raw/blob/"+sha+"/mcp/note#L2-L4"};
  const row={path:"wiki/example.md",excerpt:"Evidence [^"+key+"]",direct_refs:[ref]};
  assert.deepEqual(passageRefs(row,"sample/raw",base),[ref]);
  assert.equal(passageRefs(row,"sample/raw"),undefined);
  ref.resource=ref.resource.replace("L2-L4","L4-L2");
  assert.equal(passageRefs(row,"sample/raw",base),undefined);
});
