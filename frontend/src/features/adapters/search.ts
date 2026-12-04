/*
 * The address of the Adapters page (contracts/web-interface.md, "Navigation and address"): the side
 * entry and the build job that the page follows, so a link and a reload open the same view.
 */

/** The fixed entries of the side column, apart from "All adapters". */
export type FixedEntry = "image" | "files" | "add";

export interface AdaptersSearch {
  /** An adapter source. A key of its own: an adapter source may be named `image` or `files`. */
  source?: string;
  entry?: FixedEntry;
  /** The build job that the page follows. Choosing another entry keeps it. */
  build?: string;
}

/** What the side column has selected. */
export type Selected = { kind: "all" | FixedEntry } | { kind: "source"; name: string };

const text = (value: unknown) => (typeof value === "string" && value ? value : undefined);
const FIXED: readonly string[] = ["image", "files", "add"];

/** The search of `/adapters`; an unknown `entry` is ignored. Shared by the route and its tests. */
export function validateAdaptersSearch(search: Record<string, unknown>): AdaptersSearch {
  const entry = text(search.entry);
  return {
    source: text(search.source),
    entry: entry && FIXED.includes(entry) ? (entry as FixedEntry) : undefined,
    build: text(search.build),
  };
}

/** The selected entry. `source` wins over `entry`; "Add a source" is for an administrator only. */
export function selectedOf(
  search: AdaptersSearch,
  administrator: boolean,
  prebuiltInstalls = true
): Selected {
  if (search.source) return { kind: "source", name: search.source };
  if (search.entry === "files" && !prebuiltInstalls) return { kind: "all" };
  if (search.entry === "add" && !administrator) return { kind: "all" };
  return { kind: search.entry ?? "all" };
}

/** The search that selects `selected` and keeps the build job `build`. */
export function searchOf(selected: Selected, build?: string): AdaptersSearch {
  const next: AdaptersSearch =
    selected.kind === "source"
      ? { source: selected.name }
      : selected.kind === "all"
        ? {}
        : { entry: selected.kind };
  if (build) next.build = build;
  return next;
}

/** One text for each entry, to compare two selections. */
export const keyOf = (selected: Selected): string =>
  selected.kind === "source" ? `source:${selected.name}` : selected.kind;
