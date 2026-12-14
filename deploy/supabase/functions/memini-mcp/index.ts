import {nativeQuery} from "./native.ts";
import { createHandler } from "../../../../mcp/mod.ts";

// The gateway can forward the function-slug path; public OAuth metadata uses
// the canonical BRAIN_MCP_URL. Shared code authenticates each tools request.
Deno.serve(createHandler((key: string) => {
  if (key === "BRAIN_MCP_INTERNAL_PATH") return "/memini-mcp";
  return Deno.env.get(key);
}, Deno.env.get("BRAIN_ENABLE_EDGE_E5")!=="1" ? undefined :
  (text:string)=>nativeQuery(text,Deno.env.get("SUPABASE_URL")!,Deno.env.get("BRAIN_POSTGREST_TOKEN")!)));
