// Private pipes to the local Python host. Reuse the gateway without a network listener.
import {readSync, writeSync} from "node:fs";
import {makeHandler} from "./handler.mjs";
import {brainTools} from "./service.mjs";
import {Problem} from "./util.mjs";

const chunk = Buffer.alloc(65536);
let pending = "";
function receive() {
  // Python sends ASCII JSON, including escaped Unicode. There is one request in flight.
  while (!pending.includes("\n")) {
    const n = readSync(0, chunk, 0, chunk.length, null);
    if (!n) return null;
    pending += chunk.toString("ascii", 0, n);
  }
  const pos = pending.indexOf("\n");
  const frame = JSON.parse(pending.slice(0, pos));
  pending = pending.slice(pos + 1);
  return frame;
}
function send(frame) {
  const data = Buffer.from(JSON.stringify(frame) + "\n");
  let offset = 0;
  while (offset < data.length) offset += writeSync(1, data, offset, data.length - offset);
}
function call(op, ...args) {
  send({op, args});
  const reply = receive();
  if (!reply || reply.error) throw new Problem(503, "Local operation unavailable.");
  return reply.value;
}

const {issuer, sourceBase, capture, vector} = receive();
const wiki = {
  repo: "local/wiki",
  head: () => call("head"),
  read(path, sha, limit) {
    const content = call("read", path, sha, limit);
    return content === null ? null : Buffer.from(content, "base64");
  },
  compare: (base, tip) => call("compare", base, tip),
};
const raw = {repo: "local/raw", capture: (writer, kind, key, payload) =>
  call("capture", writer, kind, key, payload)};
const service = brainTools({
  wiki, raw, sourceBase, parseYaml: text => call("yaml", text),
  embed: text => vector ? call("embed", text) : {reason: "unconfigured"},
  searchDB: args => call("search", args),
  contextDB: vector ? args => call("context", args) : undefined,
});
const scopes = capture ? ["brain:read", "brain:capture"] : ["brain:read"];
const resourceURL = "http://127.0.0.1/mcp";
const secret = crypto.randomUUID();
const handler = makeHandler({resourceURL, issuer, service, allowedOrigins: [],
  authorize(token) {
    if (token !== secret) throw Error();
    return {issuer, subject: "owner", scopes};
  }});

async function dispatch(message) {
  const headers = {"Content-Type": "application/json", Accept: "application/json",
    Authorization: "Bearer " + secret};
  const version = message?.params?._meta?.["io.modelcontextprotocol/protocolVersion"];
  if (typeof version === "string") {
    headers["MCP-Protocol-Version"] = version;
    headers["Mcp-Method"] = message.method;
    if (message.method === "tools/call") headers["Mcp-Name"] = message.params.name;
    if (message.method === "resources/read") headers["Mcp-Name"] = message.params.uri;
  }
  const response = await handler(new Request(resourceURL, {
    method: "POST", headers, body: JSON.stringify(message),
  }));
  if (response.status === 202) return null;
  const reply = await response.json();
  if (message.method === "tools/list") {
    for (const tool of reply.result?.tools ?? []) {
      // The local process grants access at startup. There is no OAuth provider on stdio.
      delete tool.securitySchemes;
      delete tool._meta.securitySchemes;
      if (tool.name === "capture") {
        tool.description = "Save a plain note to local Raw. Reuse its key on retry. Run Dreamer to publish it.";
        tool.inputSchema.properties.kind = {type: "string", const: "note"};
        tool.inputSchema.properties.payload = {type: "object", properties: {text: {type: "string"}},
          required: ["text"], additionalProperties: false};
      }
      if (!vector && tool.name === "search") {
        tool.description = "Search local Wiki passages by words. Date and fact filters require local index.";
        const filters = tool.inputSchema.properties.filters?.properties;
        if (filters) {
          delete filters.valid_at;
          delete filters.kind;
        }
      }
    }
  }
  return reply;
}
for (let frame; (frame = receive());) {
  try {
    send({response: await dispatch(frame.message)});
  } catch {
    send({response: {jsonrpc: "2.0", id: frame.message?.id ?? null,
      error: {code: -32603, message: "Local request failed."}}});
  }
}
