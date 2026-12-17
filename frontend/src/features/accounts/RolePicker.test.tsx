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

it("states that no role is chosen, and what every account can do", () => {
  render(<Harness options={[option("adapter-manager", "Adapter Manager")]} />);
  expect(screen.getByText("No role")).toBeTruthy();
  expect(screen.getByText(/Every account can view runs and run syncs/)).toBeTruthy();
});

it("shows a chosen role with what it allows, and removes it", () => {
  render(
    <Harness options={[option("adapter-manager", "Adapter Manager")]} start={["adapter-manager"]} />
  );
  expect(screen.getByText("installs adapters.", { exact: false })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Remove Adapter Manager" }));
  expect(screen.getByText("No role")).toBeTruthy();
});

it("marks a change that an administrator must decide", () => {
  render(
    <Harness
      options={[option("adapter-manager", "Adapter Manager", { availability: "request" })]}
      start={["adapter-manager"]}
    />
  );
  expect(screen.getByText("· needs approval")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toMatch(/go to an administrator/);
});

it("moves focus to the add button after a role is removed", async () => {
  render(
    <Harness
      options={[
        option("adapter-manager", "Adapter Manager"),
        option("account-manager", "Account Manager"),
      ]}
      start={["adapter-manager"]}
    />
  );
  fireEvent.click(screen.getByRole("button", { name: "Remove Adapter Manager" }));
  await new Promise((resolve) => requestAnimationFrame(resolve));
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "Add a role" }));
});
