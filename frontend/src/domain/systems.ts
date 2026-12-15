import type { DeclaredAdapter, DeclaredMapping } from "#/api/types";

/** Product names for the adapters in `infrahub_sync/adapters/`. */
const PRODUCT_NAMES: Record<string, string> = {
  aci: "Cisco ACI",
  genericrestapi: "REST API",
  infrahub: "Infrahub",
  ipfabricsync: "IP Fabric",
  nautobot: "Nautobot",
  netbox: "NetBox",
  peeringmanager: "Peering Manager",
  prometheus: "Prometheus",
  slurpitsync: "Slurp’it",
};

export interface System {
  /** The product name, or the adapter name as declared when it is not a known adapter. */
  label: string;
  /** Host and port of `settings.url` or `settings.base_url`; a value that is not a URL is kept as declared. */
  host?: string;
  /** `settings.url` or `settings.base_url` in full, as declared. */
  address?: string;
  /** `settings.branch`, declared on Infrahub adapters. */
  branch?: string;
  /** The name of the stored credential the block names with `credential`; never a value. */
  credential?: string;
  /**
   * Whether the system has branches to write to. Only the adapter named `infrahub` has them
   * (spec 036, FR-012), the rule `ConfigurationReview` applies too.
   */
  branches: boolean;
}

function setting(adapter: DeclaredAdapter, key: string): string | undefined {
  const value = adapter.settings?.[key];
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

function hostOf(url: string | undefined): string | undefined {
  if (!url) return undefined;
  try {
    return new URL(url).host || url;
  } catch {
    return url;
  }
}

export function describeSystem(adapter: DeclaredAdapter): System {
  const address = setting(adapter, "url") ?? setting(adapter, "base_url");
  const host = hostOf(address);
  const name = adapter.name.toLowerCase();
  // A generic REST source reads one system; its host names that system better than "REST API".
  const label =
    name === "genericrestapi" && host?.includes(".")
      ? host.replace(/^www\./, "")
      : (PRODUCT_NAMES[name] ?? adapter.name);
  return {
    label,
    host,
    address,
    branch: setting(adapter, "branch"),
    credential: adapter.credential?.trim() || undefined,
    branches: adapter.name === "infrahub",
  };
}

/**
 * The branch a run writes to, as the Apply dialog resolves it: the branch the run records, else
 * the branch its saved plan records, else the declared branch of an Infrahub destination, else
 * `main`. A destination without branches (not Infrahub) has none, and none is known until the
 * destination is read. `planned` is known only once the plan was downloaded.
 */
export function writeBranchOf(
  recorded: string | null | undefined,
  destination: System | undefined,
  planned?: string | null
): string | null {
  return recorded ?? planned ?? (destination?.branches ? (destination.branch ?? "main") : null);
}

/** The destination kinds a mapping writes, once each, in declaration order. */
export function mappedKinds(mapping: DeclaredMapping[] | undefined): string[] {
  return [...new Set((mapping ?? []).map((m) => m.name))];
}
