/*
 * The reading of a .zip on the Adapters page, before any request (spec 031, FR-086). The page reads
 * the list of members from the central directory and the declaration infrahub-sync-adapter.json,
 * without unpacking the rest. The root members tell a prebuilt file, which Sync installs as it is,
 * from a source archive, which a worker builds (contracts/adapter-file.md, "The archive" and "The
 * source archive").
 */

/** What the page read from a .zip it can send. */
export interface ZipReading {
  /** `file`: a prebuilt file; `archive`: a source archive. */
  kind: "file" | "archive";
  name: string;
  version: string;
  /** The root members that decided the kind, as the page shows them. */
  evidence: string[];
  members: number;
}

/** Why the page refuses a .zip before any request. */
export interface ZipProblem {
  problem: string;
}

const END_OF_CENTRAL_DIRECTORY = 0x06054b50;
const CENTRAL_HEADER = 0x02014b50;
const LOCAL_HEADER = 0x04034b50;
const STORED = 0;
const DEFLATED = 8;
export const DECLARATION = "infrahub-sync-adapter.json";

interface Entry {
  name: string;
  method: number;
  compressedSize: number;
  localOffset: number;
}

/** The members of the central directory, or `undefined` when the bytes are not a .zip it can read. */
function entries(view: DataView, bytes: Uint8Array): Entry[] | undefined {
  if (view.byteLength < 22) return undefined;
  // The end record is in the last 22 bytes, plus a comment of at most 65535 bytes.
  const stop = Math.max(0, view.byteLength - 22 - 0xffff);
  let end = -1;
  for (let i = view.byteLength - 22; i >= stop; i -= 1) {
    if (view.getUint32(i, true) === END_OF_CENTRAL_DIRECTORY) {
      end = i;
      break;
    }
  }
  if (end < 0) return undefined;
  const count = view.getUint16(end + 10, true);
  let offset = view.getUint32(end + 16, true);
  const decoder = new TextDecoder();
  const list: Entry[] = [];
  for (let n = 0; n < count; n += 1) {
    if (offset + 46 > view.byteLength || view.getUint32(offset, true) !== CENTRAL_HEADER) {
      return undefined;
    }
    const nameLength = view.getUint16(offset + 28, true);
    list.push({
      name: decoder.decode(bytes.subarray(offset + 46, offset + 46 + nameLength)),
      method: view.getUint16(offset + 10, true),
      compressedSize: view.getUint32(offset + 20, true),
      localOffset: view.getUint32(offset + 42, true),
    });
    offset +=
      46 + nameLength + view.getUint16(offset + 30, true) + view.getUint16(offset + 32, true);
  }
  return list;
}

/** Inflates raw deflate data with the stream of the browser, which needs no library. */
async function inflate(data: Uint8Array<ArrayBuffer>): Promise<Uint8Array> {
  const input = new ReadableStream<BufferSource>({
    start(controller) {
      controller.enqueue(data);
      controller.close();
    },
  });
  const reader = input.pipeThrough(new DecompressionStream("deflate-raw")).getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    size += value.length;
  }
  const out = new Uint8Array(size);
  let at = 0;
  for (const chunk of chunks) {
    out.set(chunk, at);
    at += chunk.length;
  }
  return out;
}

/** The text of one member, stored or deflated. */
async function content(view: DataView, bytes: Uint8Array, entry: Entry): Promise<string> {
  const at = entry.localOffset;
  if (at + 30 > view.byteLength || view.getUint32(at, true) !== LOCAL_HEADER) {
    throw new Error("local header");
  }
  const start = at + 30 + view.getUint16(at + 26, true) + view.getUint16(at + 28, true);
  const data = bytes.slice(start, start + entry.compressedSize);
  if (entry.method === STORED) return new TextDecoder().decode(data);
  if (entry.method !== DEFLATED) throw new Error("method");
  return new TextDecoder().decode(await inflate(data));
}

/** The root members: each file at the root, and the first part of each path with its slash. */
function rootMembers(list: Entry[]): Set<string> {
  const root = new Set<string>();
  for (const { name } of list) {
    const slash = name.indexOf("/");
    root.add(slash < 0 ? name : name.slice(0, slash + 1));
  }
  return root;
}

/**
 * Reads the bytes of a .zip: a source archive when `pyproject.toml` and `uv.lock` are at its root, a
 * prebuilt file when a `*.dist-info` directory is, with the name and the version of its declaration.
 * Anything else is a problem the page shows under the drop area, before any request.
 */
export async function readAdapterZip(
  input: ArrayBuffer | Uint8Array
): Promise<ZipReading | ZipProblem> {
  const bytes = input instanceof Uint8Array ? input : new Uint8Array(input);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const list = entries(view, bytes);
  if (!list) {
    return { problem: "This file is not a .zip archive, or its list of members cannot be read." };
  }
  const root = rootMembers(list);
  const distInfo = [...root].filter((m) => m.endsWith(".dist-info/"));
  const isSource = root.has("pyproject.toml") && root.has("uv.lock");
  const declaration = list.find((e) => e.name === DECLARATION);
  if (!declaration) {
    return {
      problem: `This .zip holds no ${DECLARATION} at its root, so it is neither an adapter file nor a source archive.`,
    };
  }
  if (!isSource && distInfo.length === 0) {
    return {
      problem:
        "This .zip holds neither *.dist-info directories (an adapter file) nor pyproject.toml with uv.lock (a source archive) at its root.",
    };
  }
  let parsed: { name?: unknown; version?: unknown };
  try {
    parsed = JSON.parse(await content(view, bytes, declaration));
  } catch {
    return { problem: `${DECLARATION} cannot be read as JSON.` };
  }
  if (typeof parsed?.name !== "string" || typeof parsed.version !== "string") {
    return { problem: `${DECLARATION} names no adapter name or no version.` };
  }
  return {
    kind: isSource ? "archive" : "file",
    name: parsed.name,
    version: parsed.version,
    evidence: isSource ? ["pyproject.toml", "uv.lock"] : distInfo.slice(0, 3),
    members: list.length,
  };
}

export const isZipProblem = (value: ZipReading | ZipProblem): value is ZipProblem =>
  "problem" in value;
