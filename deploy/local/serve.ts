import { createHandler } from "../../mcp/mod.ts";

const env = (key: string) => Deno.env.get(key);
Deno.serve({ hostname: "127.0.0.1", port: 58080 }, createHandler(env));
