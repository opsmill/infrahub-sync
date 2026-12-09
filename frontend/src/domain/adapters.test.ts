import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { Adapter, AdapterOrigin, AdapterSource } from "#/api/types";

import {
  addressProblem,
  directoryOf,
  isOpsmillAddress,
  originOf,
  SOURCE_NAME_PATTERN,
  sideSources,
  sourceNameOf,
  tagPrefix,
  versionOfTag,
} from "./adapters";

const OPSMILL = "https://github.com/opsmill/infrahub-sync-adapters";

function adapter(name: string, source: AdapterOrigin | null, active = true): Adapter {
  return {
    name,
    active: active
      ? {
          version: "1.0.0",
          sha256: "a".repeat(64),
          origin: "api",
          origin_text: "installed through the Sync API",
          source,
          supports_this_sync_version: true,
          activated_by: "admin",
          activated_at: "2026-12-01T10:00:00Z",
          ready_workers: 0,
        }
      : null,
    kept_versions: ["1.0.0"],
    configurations: 0,
  };
}

const fromSource = (name: string, reference: string, directory = "adapters/x"): AdapterOrigin => ({
  kind: "adapter-source",
  adapter_source: name,
  address: `https://git.example.com/acme/${name}.git`,
  reference,
  directory,
  commit: "c".repeat(40),
});

const saved = (name: string, address: string, token_set = false): AdapterSource => ({
  name,
  address,
  token_set,
  created_by: "admin",
  created_at: "2026-12-01T10:00:00Z",
  updated_by: null,
  updated_at: null,
});

/**
 * The examples that the CLI tests read too (tests/cli/test_adapter_source_names.py), so the rule of
 * the page and the rule of `adapters sources create` cannot drift.
 */
const SHARED: { examples: { address: string; taken: string[]; name: string }[] } = JSON.parse(
  readFileSync(
    new URL("../../../tests/fixtures/adapter_source_names.json", import.meta.url),
    "utf8"
  )
);

describe("sourceNameOf", () => {
  it.each(SHARED.examples)("names $address $name with $taken taken, as the CLI does", ({
    address,
    taken,
    name,
  }) => {
    expect(sourceNameOf(address, taken)).toBe(name);
  });

  it("is tested with the four examples of the decision and a taken name", () => {
    const pairs = SHARED.examples.map((e) => `${e.address} ${e.name}`);
    expect(pairs).toEqual(
      expect.arrayContaining([
        "https://github.com/Acme/repo-x.git acme-repo-x",
        "https://gitlab.com/acme/network/sync-adapters/ acme-sync-adapters",
        "https://github.com/opsmill/infrahub-sync-adapters opsmill-infrahub-sync-adapters",
        "https://git.example.com/42net/Adapters_Repo.git repo-42net-adapters-repo",
        "https://github.com/Acme/repo-x.git acme-repo-x-2",
      ])
    );
  });

  it("uses one part when the organization and the repository are the same", () => {
    expect(sourceNameOf("https://git.example.com/adapters/adapters.git", [])).toBe("adapters");
  });

  it("gives no name for a text that is not an address with a path", () => {
    expect(sourceNameOf("not an address", [])).toBe("");
    expect(sourceNameOf("https://git.example.com/", [])).toBe("");
  });

  it("always gives a name that the Sync API accepts", () => {
    const long = `https://git.example.com/${"a".repeat(50)}/${"b".repeat(50)}`;
    for (const address of [long, "https://h.example/9/9", "https://h.example/--a--/__"]) {
      expect(sourceNameOf(address, [])).toMatch(SOURCE_NAME_PATTERN);
    }
  });
});

describe("isOpsmillAddress", () => {
  it.each([
    OPSMILL,
    `${OPSMILL}/`,
    `${OPSMILL}.git`,
    `${OPSMILL}.git/`,
    "HTTPS://GitHub.com/opsmill/infrahub-sync-adapters",
  ])("accepts %s, a spelling of the OpsMill repository", (address) => {
    expect(isOpsmillAddress(address)).toBe(true);
  });

  it.each([
    "http://github.com/opsmill/infrahub-sync-adapters",
    // The repository of Sync itself held the maintained adapters before spec 031 (FR-087, T275).
    "https://github.com/opsmill/infrahub-sync",
    "https://github.com/acme/infrahub-sync-adapters",
    "https://github.com/OpsMill/infrahub-sync-adapters",
    "https://github.com:443/opsmill/infrahub-sync-adapters",
    "https://user@github.com/opsmill/infrahub-sync-adapters",
    `${OPSMILL}?x=1`,
    `${OPSMILL}#x`,
  ])("refuses %s", (address) => {
    expect(isOpsmillAddress(address)).toBe(false);
  });
});

describe("addressProblem", () => {
  it("accepts an HTTPS address with a host and a path", () => {
    expect(addressProblem("https://git.example.com/acme/adapters.git")).toBeUndefined();
  });

  it.each([
    "http://git.example.com/acme/adapters",
    "https://git.example.com",
    "https://user:pw@git.example.com/acme/adapters",
    "https://git.example.com/acme/adapters?x=1",
    "https://git.example.com/acme/adapters#x",
  ])("refuses %s", (address) => {
    expect(addressProblem(address)).toBeTruthy();
  });
});

describe("versionOfTag", () => {
  it.each([
    ["adapters/netbox/1.5.0", "1.5.0"],
    ["servicenow-cmdb/v0.14.0-rc.3", "0.14.0-rc.3"],
    ["v2.0.1", "2.0.1"],
    ["release-candidate", undefined],
  ])("reads %s as %s", (tag, version) => {
    expect(versionOfTag(tag)).toBe(version);
  });
});

describe("tagPrefix", () => {
  it("keeps the last tag of an adapter source without its version", () => {
    const item = adapter("servicenow", fromSource("acme", "servicenow-cmdb/v0.14.0-rc.3"));
    expect(tagPrefix(item)).toBe("servicenow-cmdb/v");
  });

  it("keeps the release tag of the OpsMill format up to the version", () => {
    const item = adapter("ipfabricsync", fromSource("opsmill", "adapters/ipfabricsync/1.1.2"));
    expect(tagPrefix(item)).toBe("adapters/ipfabricsync/");
  });

  it("gives an empty tag for a commit, even one that starts with digits", () => {
    const item = adapter("x", fromSource("acme", `1234${"a".repeat(36)}`));
    expect(tagPrefix(item)).toBe("");
  });

  it("gives an empty tag for a tag whose last part is not a version", () => {
    expect(tagPrefix(adapter("x", fromSource("acme", "acme/latest-good")))).toBe("");
  });

  it("gives an empty tag for an adapter with no active version", () => {
    expect(tagPrefix(adapter("netbox", null, false))).toBe("");
  });
});

describe("directoryOf", () => {
  it("keeps the directory of an adapter source, and gives none for an adapter with no active version", () => {
    expect(directoryOf(adapter("x", fromSource("acme", "x/1.0.0", "adapters/x")))).toBe(
      "adapters/x"
    );
    expect(directoryOf(adapter("netbox", null, false))).toBe("");
  });
});

describe("originOf", () => {
  it("files an adapter under its adapter source or nothing, and has no entry for the Sync image", () => {
    expect(originOf(adapter("b", fromSource("acme", "b/1.0.0")))).toEqual({
      kind: "source",
      name: "acme",
    });
    expect(originOf(adapter("e", null, false))).toEqual({ kind: "none" });
    expect(originOf(adapter("f", null))).toEqual({ kind: "none" });
  });
});

describe("sideSources", () => {
  const adapters = [
    adapter("a", fromSource("acme", "a/1.0.0")),
    adapter("b", fromSource("acme", "b/1.0.0")),
    adapter("c", {
      ...fromSource("opsmill-infrahub-sync-adapters", "adapters/c/1.0.0"),
      address: OPSMILL,
    }),
  ];

  it("builds the column of another account from the active versions, the OpsMill repository first", () => {
    expect(sideSources(adapters, undefined)).toEqual([
      { name: "opsmill-infrahub-sync-adapters", address: OPSMILL, tokenSet: null, saved: false },
      {
        name: "acme",
        address: "https://git.example.com/acme/acme.git",
        tokenSet: null,
        saved: false,
      },
    ]);
  });

  it("lists the saved sources of an administrator and marks a named source that is not saved", () => {
    const list = sideSources(adapters, [
      saved("zeta", "https://git.example.com/z/zeta.git", true),
      saved("opsmill-infrahub-sync-adapters", `${OPSMILL}.git`),
    ]);
    expect(list.map((s) => [s.name, s.tokenSet, s.saved])).toEqual([
      ["opsmill-infrahub-sync-adapters", false, true],
      ["acme", null, false],
      ["zeta", true, true],
    ]);
  });
});
