// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import type { Run } from "#/api/types";
import { failureDetail } from "#/domain/run-state";

import { FailureNotice } from "./run-notices";

afterEach(cleanup);

// Spec 036 T031, second live run: Peering Manager refused a create, and its answer was in neither the
// run record nor the web interface. The failure notice now shows the recorded answer, as plain text.
function refusedRun(answer: string): Run {
  return {
    run_id: "20261209T1312-060c21b7",
    operation: "plan",
    configuration_reference: "c-1",
    audit_links: [],
    started_at: "2026-12-09T13:15:40Z",
    phase: "apply-failed",
    outcome: "failed",
    reconciliation_required: false,
    trigger_type: "manual",
    artifact_refs: [],
    prefect_executions: [],
    automatic_resume_count: 0,
    results: {
      apply_failure: {
        stage: "apply",
        error_type: "OperationApplyFailedError",
        failure_type: "destination_rejected_write",
        system: { role: "destination", adapter: "peeringmanager" },
        cause: "The destination (peeringmanager) rejected a write to InfraIXP (HTTP 400)",
        destination_response: answer,
      },
    },
  } as unknown as Run;
}

function show(run: Run) {
  const f = failureDetail(run);
  if (!f) throw new Error("the run has no failure detail");
  return render(<FailureNotice run={run} f={f} orchestration={[]} />);
}

it("shows the answer of the destination to a refused write", () => {
  const answer = '{"local_autonomous_system":["This field is required."]}';

  show(refusedRun(answer));

  expect(screen.getByText("Answer of the destination")).toBeTruthy();
  expect(screen.getByText(answer)).toBeTruthy();
});

it("shows the answer as text and never renders it as markup or code", () => {
  const answer = '<img src=x onerror="alert(1)"> `rm -rf` <b>bold</b>';

  const { container } = show(refusedRun(answer));

  expect(screen.getByText(answer).closest("code")).toBeNull();
  expect(container.querySelector("img")).toBeNull();
  expect(container.querySelector("b")).toBeNull();
  expect([...container.querySelectorAll("code")].some((c) => c.textContent === "rm -rf")).toBe(
    false
  );
});

it("shows no answer when the record holds none", () => {
  show(refusedRun(""));

  expect(screen.queryByText("Answer of the destination")).toBeNull();
});
