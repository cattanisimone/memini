import assert from "node:assert/strict";
import { exportJWK, generateKeyPair, SignJWT } from "npm:jose@6.1.3";
import { createHandler } from "./mod.ts";

Deno.test("deployed handler verifies token signatures, expiry, issuer, audience and scopes", async () => {
  const keys = await generateKeyPair("RS256");
  const jwk = { ...await exportJWK(keys.publicKey), alg: "RS256", use: "sig", kid: "fixture" };
  const server = Deno.serve({ hostname: "127.0.0.1", port: 0, onListen: () => {} }, () =>
    Response.json({ keys: [jwk] }));
  try {
    const issuer = "https://issuer.example.test", audience = "https://wiki.example.test/mcp";
    const env: Record<string,string> = {
      BRAIN_MCP_URL: audience, BRAIN_OAUTH_ISSUER: issuer, BRAIN_OAUTH_AUDIENCE: audience,
      BRAIN_OAUTH_JWKS_URL: "http://127.0.0.1:" + server.addr.port + "/keys",
      BRAIN_GITHUB_APP_ID: "1", BRAIN_GITHUB_INSTALLATION_ID: "2",
      BRAIN_RAW_REPO: "owner/raw", BRAIN_WIKI_REPO: "owner/wiki",
      BRAIN_POSTGREST_URL: "http://127.0.0.1:1", BRAIN_POSTGREST_TOKEN: "fixture",
    };
    for (const repo of ["OWNER/RAW", "owner/Wiki"]) {
      assert.throws(()=>createHandler(key=>key==="BRAIN_IDEAS_REPO"?repo:env[key]), /distinct/);
    }
    const handler = createHandler((key: string) => env[key]);
    const now = Math.floor(Date.now()/1000);
    const token = (iss: string, aud: string, end: number) =>
      new SignJWT({ scope: "brain:read" }).setProtectedHeader({ alg: "RS256", kid: "fixture" })
        .setSubject("test-reader").setIssuer(iss).setAudience(aud).setIssuedAt(now-15)
        .setExpirationTime(end).sign(keys.privateKey);
    const request = (access: string) => new Request(audience, {
      method: "POST", headers: { Authorization: "Bearer " + access, "Content-Type":"application/json" },
      body: JSON.stringify({ jsonrpc:"2.0", id:1, method:"tools/list" }),
    });
    const good = await handler(request(await token(issuer, audience, now+120)));
    assert.equal(good.status, 200);
    assert.deepEqual((await good.json()).result.tools.map((item:{name:string})=>item.name), ["search","fetch","context","changes","explain"]);
    env.BRAIN_PROJECT_GITHUB_APP_ID="3";
    assert.throws(()=>createHandler(key=>env[key]),/Missing required configuration/);
    env.BRAIN_PROJECT_GITHUB_INSTALLATION_ID="2";
    env.BRAIN_PROJECT_GITHUB_PRIVATE_KEY="synthetic-unused-for-listing";
    assert.throws(()=>createHandler(key=>env[key]),/separate GitHub App/);
    env.BRAIN_PROJECT_GITHUB_INSTALLATION_ID="4";
    env.BRAIN_PROJECT_OWNER="example-owner";
    const projects=createHandler(key=>env[key]);
    const exposed=await (await projects(request(await token(issuer,audience,now+120)))).json();
    assert.deepEqual(exposed.result.tools.map((item:{name:string})=>item.name),
      ["search","fetch","context","changes","explain","project_list","project_tree","project_history","project_fetch"]);
    env.BRAIN_PROJECT_OWNER="bad/owner";
    assert.throws(()=>createHandler(key=>env[key]),/Invalid project owner/);
    for (const invalid of [
      await token("https://wrong.test", audience, now+120),
      await token(issuer, "wrong-resource", now+120), await token(issuer, audience, now-1),"invalid"
    ]) {
      const bad = await handler(request(invalid));
      assert.equal(bad.status, 401);
      assert.match(bad.headers.get("WWW-Authenticate") || "", /invalid_token/);
    }
  } finally { await server.shutdown(); }
});
