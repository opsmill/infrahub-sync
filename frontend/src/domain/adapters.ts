/*
 * The rules of the Adapters page that need no request (spec 031, contracts/web-interface.md): the
 * name the page computes for a new adapter source, the OpsMill repository, the tag that the update
 * of a row fills in, and the side column that tells where adapters come from.
 */
import { isEnvelope } from "#/api/errors";
import type { Adapter, AdapterSource } from "#/api/types";

/** The repository of the maintained adapters. Its release tags are `adapters/<name>/<version>`. */
export const OPSMILL_ADDRESS = "https://github.com/opsmill/infrahub-sync";

/** The reason a check sends when none is typed yet (decision of 2026-12-01, open items). */
export const CHECK_REASON = "Check from the web interface before an install";

/** The name of an adapter source: the rule of a stored credential name on the Sync API. */
export const SOURCE_NAME_PATTERN = /^[a-z][a-z0-9-]{0,62}$/;

/** The adapters that are part of Sync: refused under any option (FR-020). */
const SYNC_ADAPTER_NAMES = new Set(["infrahub", "genericrestapi"]);

const COMMIT = /^[0-9a-f]{40}$/;

/**
 * True for the OpsMill repository in the spellings the Sync API counts as the same repository: any
 * letter case of the scheme and the host, one trailing `/` and one trailing `.git` (also `.git/`).
 * The path keeps its letter case; a user, a port, a query or a fragment is another address.
 */
export function isOpsmillAddress(address: string): boolean {
  const match = /^https:\/\/github\.com(\/[^?#]*)$/i.exec(address.trim());
  if (!match) return false;
  const path = match[1].replace(/\/$/, "").replace(/\.git$/, "");
  return path === "/opsmill/infrahub-sync";
}

/**
 * Why an address cannot be the address of an adapter source, or `undefined`: the Sync API takes an
 * HTTPS address with a host and a path, and no user, password, query or fragment.
 */
export function addressProblem(address: string): string | undefined {
  const text = address.trim();
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return "Type the HTTPS address of the repository.";
  }
  if (url.protocol !== "https:") return "Type an HTTPS address: the Sync API reads no other.";
  if (url.username || url.password || text.includes("@"))
    return "Remove the user name from the address. A private repository takes a token instead.";
  if (text.includes("?") || text.includes("#"))
    return "Remove the query or the fragment from the address.";
  if (url.pathname.replace(/\/+$/, "") === "") return "Type the path of the repository too.";
  return undefined;
}

/**
 * The name a new adapter source gets from its address: the organization (the first part of the
 * path) and the repository (the last part, without `.git`), joined with `-`, in lower case, with
 * each run of other characters as one `-`. A name that does not start with a letter starts with
 * `repo-`, and a name that is taken gets `-2`, then `-3`. An address with no path gives no name.
 * `infrahub-sync adapters sources create` without NAME applies the same rule (`source_name_of` in
 * `infrahub_sync/cli_adapter_access.py`); both are tested with tests/fixtures/adapter_source_names.json.
 */
export function sourceNameOf(address: string, taken: readonly string[]): string {
  // The URL parser removes tabs and line breaks, as `urlsplit` of the CLI does.
  const text = address.trim().replace(/[\t\r\n]/g, "");
  try {
    if (!new URL(text).host) return "";
  } catch {
    return "";
  }
  // The path as it is typed: `URL.pathname` encodes characters such as `é` or a space and removes
  // `.` and `..` parts, so the CLI, which reads the typed path, would compute another name.
  const typed = /^[a-z][a-z0-9+.-]*:\/\/[^/?#]+([^?#]*)/i.exec(text);
  if (!typed) return "";
  const parts = typed[1]
    .replace(/\/+$/, "")
    .replace(/\.git$/i, "")
    .split("/")
    .filter(Boolean);
  if (parts.length === 0) return "";
  const owner = parts[0];
  const repo = parts[parts.length - 1];
  let base = (owner === repo ? repo : `${owner}-${repo}`)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  if (!/^[a-z]/.test(base)) base = `repo-${base}`;
  // Room for the suffix of a taken name within the 63 characters of the rule.
  base = base.slice(0, 60).replace(/-+$/, "");
  let name = base;
  for (let n = 2; taken.includes(name); n += 1) name = `${base}-${n}`;
  return name;
}

/** The version that the last part of a tag names: `adapters/netbox/1.5.0` or `servicenow-cmdb/v0.14.0`. */
export function versionOfTag(tag: string): string | undefined {
  const last = tag.split("/").pop() ?? "";
  const match = /^v?(\d+(?:\.\d+)*(?:[.-]?[a-z0-9.+-]*)?)$/i.exec(last);
  return match ? match[1] : undefined;
}

/**
 * The tag that the update of a row fills in, up to the version. An adapter of an adapter source
 * keeps its last tag without the version (`servicenow-cmdb/v` from `servicenow-cmdb/v0.14.0-rc.3`);
 * an adapter of the image takes the release tags of the OpsMill repository (`adapters/<name>/`)
 * when that repository is saved as an adapter source. A commit, or a tag whose last part is not a
 * version, gives an empty tag.
 */
export function tagPrefix(adapter: Adapter, opsmillSaved: boolean): string {
  const source = adapter.active?.source;
  if (source?.kind === "adapter-source") {
    const reference = source.reference ?? "";
    if (COMMIT.test(reference) || !versionOfTag(reference)) return "";
    const last = reference.split("/").pop() ?? "";
    return reference.slice(0, reference.length - last.length) + (last.startsWith("v") ? "v" : "");
  }
  if (source?.kind === "image" && opsmillSaved) return `adapters/${adapter.name}/`;
  return "";
}

/** The directory that the update of a row fills in: the same one, or `adapters/<name>` for the image. */
export function directoryOf(adapter: Adapter): string {
  const source = adapter.active?.source;
  if (source?.kind === "adapter-source") return source.directory ?? "";
  return `adapters/${adapter.name}`;
}

/** Where the active version of an adapter comes from, as the side column files it. */
export type Origin =
  | { kind: "image" }
  | { kind: "source"; name: string }
  | { kind: "files" }
  | { kind: "none" };

export function originOf(adapter: Adapter): Origin {
  const source = adapter.active?.source;
  if (!source) return { kind: "none" };
  if (source.kind === "image") return { kind: "image" };
  if (source.kind === "adapter-source" && source.adapter_source)
    return { kind: "source", name: source.adapter_source };
  if (source.kind === "file" || source.kind === "archive") return { kind: "files" };
  return { kind: "none" };
}

/** One adapter source of the side column. */
export interface SideSource {
  name: string;
  address: string;
  /** Whether a token is set; `null` when the page cannot know, for another account. */
  tokenSet: boolean | null;
  /** False for a name that an active version names but that `GET /adapter-sources` does not list. */
  saved: boolean;
}

/**
 * The adapter sources of the side column, the OpsMill repository first and the others by name.
 * `saved` is the list of `GET /adapter-sources` for an administrator, and `undefined` for another
 * account, which may not read it: its column comes from the sources that the active versions name.
 * A source that an active version names and that is not saved any more is listed, not saved.
 */
export function sideSources(
  adapters: readonly Adapter[],
  saved: readonly AdapterSource[] | undefined
): SideSource[] {
  const byName = new Map<string, SideSource>();
  for (const s of saved ?? []) {
    byName.set(s.name, { name: s.name, address: s.address, tokenSet: s.token_set, saved: true });
  }
  for (const adapter of adapters) {
    const source = adapter.active?.source;
    if (source?.kind !== "adapter-source" || !source.adapter_source) continue;
    if (byName.has(source.adapter_source)) continue;
    byName.set(source.adapter_source, {
      name: source.adapter_source,
      address: source.address ?? "",
      tokenSet: null,
      saved: false,
    });
  }
  return [...byName.values()].sort((a, b) => {
    const oa = isOpsmillAddress(a.address);
    const ob = isOpsmillAddress(b.address);
    if (oa !== ob) return oa ? -1 : 1;
    return a.name.localeCompare(b.name);
  });
}

/**
 * The reserved name that the option `allow_reserved_name` would accept, from the refusal of a
 * prebuilt file: a name of the list of the image. `infrahub` and `genericrestapi` are refused with
 * the option too, so the page never offers it for them.
 */
export function reservedNameOption(error: unknown): string | undefined {
  if (!isEnvelope(error) || error.error.code !== "adapter-name-reserved") return undefined;
  const name = (error.error.details as Record<string, unknown> | null | undefined)?.name;
  if (typeof name !== "string" || SYNC_ADAPTER_NAMES.has(name)) return undefined;
  return name;
}
