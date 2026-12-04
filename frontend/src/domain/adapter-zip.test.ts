import { describe, expect, it } from "vitest";

import { buildZip } from "#/test/build-zip";

import { isZipProblem, readAdapterZip } from "./adapter-zip";

const DECLARATION = (name: string, version: string) =>
  JSON.stringify({ format_version: 1, name, version, sync_versions: ">=3.0.0a6,<4" });

describe("readAdapterZip", () => {
  it.each([
    false,
    true,
  ])("reads a source archive, deflated %s, from pyproject.toml and uv.lock at the root", async (deflate) => {
    const zip = buildZip([
      {
        name: "infrahub-sync-adapter.json",
        data: DECLARATION("acme-racktables", "2.1.0"),
        deflate,
      },
      { name: "pyproject.toml", data: "[project]\nname = 'acme'\n", deflate },
      { name: "uv.lock", data: "version = 1\n", deflate },
      { name: "acme_racktables/__init__.py", data: "", deflate },
    ]);
    expect(await readAdapterZip(zip)).toEqual({
      kind: "archive",
      name: "acme-racktables",
      version: "2.1.0",
      evidence: ["pyproject.toml", "uv.lock"],
      members: 4,
    });
  });

  it.each([
    false,
    true,
  ])("reads a prebuilt file, deflated %s, from a *.dist-info directory at the root", async (deflate) => {
    const zip = buildZip([
      { name: "netbox_adapter/__init__.py", data: "", deflate },
      { name: "netbox_adapter-1.5.0.dist-info/RECORD", data: "", deflate },
      { name: "netbox_adapter-1.5.0.dist-info/METADATA", data: "", deflate },
      { name: "infrahub-sync-adapter.json", data: DECLARATION("netbox", "1.5.0"), deflate },
    ]);
    expect(await readAdapterZip(zip)).toEqual({
      kind: "file",
      name: "netbox",
      version: "1.5.0",
      evidence: ["netbox_adapter-1.5.0.dist-info/"],
      members: 4,
    });
  });

  it("refuses a project without uv.lock and without *.dist-info", async () => {
    const zip = buildZip([
      { name: "infrahub-sync-adapter.json", data: DECLARATION("acme", "1.0.0") },
      { name: "pyproject.toml", data: "" },
    ]);
    const result = await readAdapterZip(zip);
    expect(isZipProblem(result) && result.problem).toMatch(/neither \*\.dist-info directories/);
  });

  it("refuses a .zip with neither kind of member", async () => {
    const zip = buildZip([
      { name: "infrahub-sync-adapter.json", data: DECLARATION("acme", "1.0.0") },
      { name: "README.md", data: "hello" },
    ]);
    const result = await readAdapterZip(zip);
    expect(isZipProblem(result) && result.problem).toMatch(/neither \*\.dist-info directories/);
  });

  it("refuses a .zip without the declaration at its root", async () => {
    const zip = buildZip([
      { name: "pyproject.toml", data: "" },
      { name: "uv.lock", data: "" },
      { name: "project/infrahub-sync-adapter.json", data: DECLARATION("acme", "1.0.0") },
    ]);
    const result = await readAdapterZip(zip);
    expect(isZipProblem(result) && result.problem).toMatch(/holds no infrahub-sync-adapter\.json/);
  });

  it("refuses a declaration that is not JSON or names no version", async () => {
    const broken = buildZip([
      { name: "infrahub-sync-adapter.json", data: "{not json", deflate: true },
      { name: "x-1.0.dist-info/RECORD", data: "" },
    ]);
    const versionless = buildZip([
      { name: "infrahub-sync-adapter.json", data: JSON.stringify({ name: "x" }) },
      { name: "x-1.0.dist-info/RECORD", data: "" },
    ]);
    const a = await readAdapterZip(broken);
    const b = await readAdapterZip(versionless);
    expect(isZipProblem(a) && a.problem).toMatch(/cannot be read as JSON/);
    expect(isZipProblem(b) && b.problem).toMatch(/names no adapter name or no version/);
  });

  it("refuses a file that is not a .zip", async () => {
    const result = await readAdapterZip(new TextEncoder().encode("not a zip archive at all"));
    expect(isZipProblem(result) && result.problem).toMatch(/not a \.zip archive/);
  });

  it("refuses an empty file", async () => {
    const result = await readAdapterZip(new Uint8Array());
    expect(isZipProblem(result)).toBe(true);
  });
});
