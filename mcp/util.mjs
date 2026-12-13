// Runtime-independent primitives shared by the Edge and local entry points.
export class Problem extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

export function requireInput(ok, message) {
  if (!ok) throw new Problem(400, message);
}

export const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
export const hexSHA = (value) => typeof value === "string" && /^[a-f\d]{40}$/.test(value);
export function wikiPath(path) {
  return typeof path === "string" && path.length <= 2048 && path.startsWith("wiki/") &&
    path.endsWith(".md") && !/[\\\u0000-\u001f\u007f]/.test(path) &&
    path.split("/").every(p => p && p !== "." && p !== ".." && !p.startsWith("."));
}

export async function digest(data) {
  const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
  return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    v => v.toString(16).padStart(2, "0")).join("");
}

export function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (object(value)) return "{" + Object.keys(value).sort()
    .map(k => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  return JSON.stringify(value);
}

export function encoded(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 8192) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 8192));
  }
  return btoa(binary);
}

export async function limitedBytes(body, limit, message = "Response exceeds size limit.") {
  if (!body) return new Uint8Array();
  const reader = body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) {
        await reader.cancel();
        throw new Problem(413, message);
      }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  return bytes;
}

export function json(bytes) {
  try { return JSON.parse(new TextDecoder("utf-8", {fatal:true}).decode(bytes)); }
  catch { throw new Problem(503, "Invalid stored document."); }
}

export function parseForget(bytes) {
  if (bytes === null) return [];
  const file = json(bytes);
  if (!object(file) || file.version !== 1 || !Array.isArray(file.entries)) {
    throw new Problem(503, "Unrecognized forgetting registry.");
  }
  for (const entry of file.entries) {
    if (!object(entry) || typeof entry.id !== "string" ||
      !["evidence_ids","page_ids","paths"].every(k => Array.isArray(entry[k]) &&
        entry[k].every(v => typeof v === "string" && v.length > 0))) {
      throw new Problem(503, "Invalid forgetting registry.");
    }
  }
  return file.entries;
}

export function listSetting(value) {
  return (value || "").split(",").map(x => x.trim()).filter(Boolean);
}

export function limitedText(value, max) {
  return typeof value === "string" && value.trim().length > 0 && value.length <= max;
}
