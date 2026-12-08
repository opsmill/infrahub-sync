/*
 * The address of the Adapters page (contracts/web-interface.md, "Navigation and address"): the side
 * entry, so a link and a reload open the same view. A former `build` key is ignored: an install
 * answers in its request, with no build job to follow.
 */

/** The fixed entries of the side column, apart from "All adapters". */
export type FixedEntry = "add";

export interface AdaptersSearch {
  /** An adapter source. A key of its own: an adapter source may be named `add`. */
  source?: string;
  entry?: FixedEntry;
}

/** What the side column has selected. */
export type Selected = { kind: "all" | FixedEntry } | { kind: "source"; name: string };

const text = (value: unknown) => (typeof value === "string" && value ? value : undefined);
const FIXED: readonly string[] = ["add"];

/** The search of `/adapters`; an unknown `entry`, such as the former `image`, is ignored. Shared by the route and its tests. */
export function validateAdaptersSearch(search: Record<string, unknown>): AdaptersSearch {
  const entry = text(search.entry);
  return {
    source: text(search.source),
    entry: entry && FIXED.includes(entry) ? (entry as FixedEntry) : undefined,
  };
}

/** The selected entry. `source` wins over `entry`; "Add a source" is for an administrator only. */
export function selectedOf(search: AdaptersSearch, administrator: boolean): Selected {
  if (search.source) return { kind: "source", name: search.source };
  if (search.entry === "add" && !administrator) return { kind: "all" };
  return { kind: search.entry ?? "all" };
}

/** The search that selects `selected`. */
export function searchOf(selected: Selected): AdaptersSearch {
  return selected.kind === "source"
    ? { source: selected.name }
    : selected.kind === "all"
      ? {}
      : { entry: selected.kind };
}

/** One text for each entry, to compare two selections. */
export const keyOf = (selected: Selected): string =>
  selected.kind === "source" ? `source:${selected.name}` : selected.kind;
