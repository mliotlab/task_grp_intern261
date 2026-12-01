// Test-only. jsdom's FormData/File/Blob do not work with Node's fetch (undici): a jsdom File
// cannot be streamed, and jsdom's FormData turns a non-jsdom File into the string "[object File]".
// Multipart uploads therefore never reach the MSW handlers intact. Swap in Node's
// implementations. Plain JS so the browser type-check does not need Node types.
import { Blob, File } from "node:buffer";
import { webcrypto } from "node:crypto";

// Node does not export its FormData class; take it from a parsed body (fetch's Response is Node's).
const parsed = await new Response("x=1", {
  headers: { "Content-Type": "application/x-www-form-urlencoded" },
}).formData();
const NodeFormData = parsed.constructor;

globalThis.Blob = Blob;
globalThis.File = File;
globalThis.FormData = NodeFormData;
// Match the browser's SHA-256 upload idempotency in the MSW handlers.
Object.defineProperty(globalThis, "crypto", { value: webcrypto, configurable: true });
