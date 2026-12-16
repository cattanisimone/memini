// Local authoring aid. Read one reviewed Markdown file on stdin, emit only a selector.
import { parse } from "npm:yaml@2.8.2";
import { modelSection } from "../mcp/retrieval.mjs";

const [rawRepo,anchor,...offsets]=Deno.args;
if(!rawRepo||!anchor||!offsets.length||offsets.some(n=>!/^[1-9]\d*$/.test(n))){
  throw Error("Usage: deno run scripts/model_section.mjs owner/raw heading 2 4 < page.md");
}
const text=await new Response(Deno.stdin.readable).text();
const header=text.match(/^---\r?\n([\s\S]*?)\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|$)/);
if(!header)throw Error("Expected Wiki frontmatter.");
const selector={anchor,lines:offsets.map(Number)};
const part=await modelSection(text,parse(header[1]),rawRepo,selector,new Date().toISOString().slice(0,10));
if(!part)throw Error("Check offsets, source pins and validity before selecting this section.");
console.log(JSON.stringify({...selector,hash:part.hash}));
