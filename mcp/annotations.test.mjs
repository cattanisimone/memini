import test from "node:test";
import assert from "node:assert/strict";
import {makeHandler} from "./handler.mjs";
import {brainTools} from "./service.mjs";
import {ideaService} from "./ideas.mjs";
import {projectToolSpecs} from "./projects.mjs";

// An independent inventory catches generated operations and accidental additions.
const wiki = ["search", "fetch", "context", "changes", "explain"];
const projects = ["project_list", "project_tree", "project_history", "project_fetch"];
const review = ["ideas_list", "idea_fetch"];
const decisions = ["idea_accept", "idea_defer", "idea_dismiss", "idea_mark_notified"];
const ideas = [...review, "idea_comment", ...decisions];
const grants = {
  "brain:read": [...wiki, ...projects],
  "brain:capture": ["capture"],
  "brain:ideas": ideas,
};
const url = "https://gateway.test/mcp";
const config = {resourceURL:url, issuer:"https://identity.test",
  authorize:token=>({subject:"reader", scopes:[token]})};

function request(method, params, token) {
  const headers = {"Content-Type":"application/json"};
  if (token) headers.Authorization = "Bearer " + token;
  return new Request(url, {method:"POST", headers,
    body:JSON.stringify({jsonrpc:"2.0", id:1, method, params})});
}

test("complete discovery and scope enforcement agree for every installed operation", async()=>{
  const service = brainTools({wiki:{compare(){}}, raw:{}, contextDB(){},
    projects:Object.fromEntries(projectToolSpecs.map(t=>[t.name, ()=>{}]))});
  Object.assign(service, ideaService({}).tools);
  const names = Object.values(grants).flat().sort();
  assert.deepEqual(Object.keys(service).sort(), names);
  const invoked = [];
  for (const name of names) service[name] = ()=>{ invoked.push(name); return {}; };
  const handle = makeHandler({...config, service});
  const list = async token=>(await (await handle(request("tools/list", {}, token))).json()).result.tools;
  const catalog = await list();
  assert.deepEqual(catalog.map(t=>t.name).sort(), names);
  for (const [scope, granted] of Object.entries(grants)) {
    const visible = scope === "brain:ideas" ? granted : [...granted, ...ideas];
    assert.deepEqual((await list(scope)).map(t=>t.name).sort(), [...visible].sort());
    for (const name of granted) {
      const tool = catalog.find(t=>t.name===name);
      assert.deepEqual(tool.securitySchemes, [{type:"oauth2", scopes:[scope]}], name);
      assert.deepEqual(tool._meta.securitySchemes, tool.securitySchemes, name);
      assert.deepEqual(tool.annotations, {
        readOnlyHint:scope==="brain:read" || review.includes(name),
        destructiveHint:decisions.includes(name),
        idempotentHint:true,
        openWorldHint:projects.includes(name),
      }, name);
      for (const token of [null, ...Object.keys(grants)]) {
        invoked.length = 0;
        const response = await handle(request("tools/call", {name, arguments:{}}, token));
        assert.equal(response.status, !token ? 401 : token===scope ? 200 : 403, name);
        assert.deepEqual(invoked, token===scope ? [name] : [], name);
        if (token!==scope) assert.ok(response.headers.get("WWW-Authenticate").includes('scope="'+scope+'"'));
      }
    }
  }
});

test("discovery omits unsupported readers and optional integrations", async()=>{
  const service = brainTools({wiki:{}, raw:{}});
  const handle = makeHandler({...config, service});
  const response = await handle(request("tools/list", {}));
  assert.deepEqual((await response.json()).result.tools.map(t=>t.name).sort(),
    ["capture","explain","fetch","search"]);
});
