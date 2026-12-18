// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, it } from "vitest";
import type { Role } from "./RoleDialog";
import { type RoleOption, RolePicker } from "./RolePicker";

afterEach(cleanup);

const option = (role: Role, label: string, extra: Partial<RoleOption> = {}): RoleOption => ({
  role,
  label,
  does: "Installs adapters.",
  held: false,
  availability: "direct",
  ...extra,
});

function Harness({ options, start = [] }: { options: RoleOption[]; start?: Role[] }) {
  const [selected, setSelected] = useState<Role[]>(start);
  return (
    <RolePicker
      label="Roles"
      options={options}
      selected={selected}
      onChange={(role, on) =>
        setSelected((now) => (on ? [...now, role] : now.filter((r) => r !== role)))
      }
    />
  );
}

it("lists every role with what it allows and turns a role on and off", () => {
  render(<Harness options={[option("adapter-manager", "Adapter Manager")]} />);
  const row = screen.getByRole("button", { name: /Adapter Manager/ });
  expect(row.textContent).toContain("Installs adapters.");
  expect(row.getAttribute("aria-pressed")).toBe("false");
  fireEvent.click(row);
  expect(row.getAttribute("aria-pressed")).toBe("true");
  expect(row.textContent).toContain("new");
  fireEvent.click(row);
  expect(row.getAttribute("aria-pressed")).toBe("false");
});

it("says that a role taken off is removed", () => {
  render(
    <Harness
      options={[option("adapter-manager", "Adapter Manager", { held: true })]}
      start={["adapter-manager"]}
    />
  );
  fireEvent.click(screen.getByRole("button", { name: /Adapter Manager/ }));
  expect(screen.getByRole("button", { name: /Adapter Manager/ }).textContent).toContain("removed");
});

it("marks a change that an administrator must decide, and explains it", () => {
  render(
    <Harness
      options={[option("adapter-manager", "Adapter Manager", { availability: "request" })]}
    />
  );
  expect(screen.queryByRole("status")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Adapter Manager/ }));
  expect(screen.getByText("· needs approval")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toMatch(/go to an administrator/);
});
