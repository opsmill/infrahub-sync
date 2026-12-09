import { describe, expect, it } from "vitest";

import { describeSystem, writeBranchOf } from "./systems";

describe("describeSystem", () => {
  it("returns the name of the stored credential that the block names", () => {
    const system = describeSystem({
      name: "netbox",
      credential: "netbox-token",
      settings: { url: "https://netbox.example.com" },
    });
    expect(system.credential).toBe("netbox-token");
    expect(system.label).toBe("NetBox");
  });

  it.each([[undefined], [""], ["   "]])("returns no credential for %j", (credential) => {
    expect(describeSystem({ name: "netbox", credential, settings: {} }).credential).toBeUndefined();
  });
});

describe("writeBranchOf", () => {
  const peeringManager = describeSystem({ name: "peeringmanager", settings: {} });
  const infrahub = describeSystem({ name: "infrahub", settings: {} });
  const infrahubOnDev = describeSystem({ name: "infrahub", settings: { branch: "dev" } });

  it("returns no branch for a destination without branches", () => {
    expect(writeBranchOf(null, peeringManager)).toBeNull();
  });

  it("returns the declared branch of Infrahub, else main", () => {
    expect(writeBranchOf(null, infrahubOnDev)).toBe("dev");
    expect(writeBranchOf(undefined, infrahub)).toBe("main");
  });

  it("returns the branch the run records first", () => {
    expect(writeBranchOf("review-1", infrahubOnDev)).toBe("review-1");
  });

  it("returns the branch the saved plan records when the run records none", () => {
    expect(writeBranchOf(null, infrahubOnDev, "planned-1")).toBe("planned-1");
    expect(writeBranchOf("review-1", infrahubOnDev, "planned-1")).toBe("review-1");
    expect(writeBranchOf(null, infrahubOnDev, null)).toBe("dev");
  });

  it("returns no branch until the destination is read", () => {
    expect(writeBranchOf(null, undefined)).toBeNull();
  });
});
