import { Button, Card } from "@infrahub/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { useDecideRoleRequest } from "#/api/actions";
import { hasPermission, roleRequestsQuery } from "#/api/queries";
import type { Principal } from "#/api/types";
import type { components } from "#/api/types.generated";
import { announce } from "#/components/announcer";
import { accessLabel } from "./RoleDialog";
import { AccountError } from "./shared";

type Request = components["schemas"]["RoleRequestResource"];
type Decision = components["schemas"]["RoleDecisionRequest"]["decision"];

export function RoleRequests({ principal }: { principal: Principal }) {
  const canDecide = hasPermission(principal, "decide-role-requests");
  const requests = useQuery(roleRequestsQuery(principal.actor, canDecide));
  return (
    <section aria-label="Role requests" className="flex flex-col gap-2">
      <h2 className="font-semibold">{canDecide ? "Role requests" : "Your role requests"}</h2>
      {requests.isError ? (
        <AccountError error={requests.error} />
      ) : !requests.data ? (
        <p aria-busy="true">Loading requests…</p>
      ) : requests.data.length === 0 ? (
        <p>No role requests.</p>
      ) : (
        requests.data.map((item) => (
          <RequestRow
            key={item.request_id}
            item={item}
            canDecide={
              canDecide && principal.actor !== item.name && principal.actor !== item.requester
            }
          />
        ))
      )}
    </section>
  );
}

function RequestRow({ item, canDecide }: { item: Request; canDecide: boolean }) {
  const mutation = useDecideRoleRequest();
  const [keys] = useState(() => ({ approve: crypto.randomUUID(), decline: crypto.randomUUID() }));

  function decide(decision: Decision) {
    mutation.mutate(
      {
        params: {
          path: { request_id: item.request_id },
          header: { "Idempotency-Key": keys[decision] },
        },
        body: { decision },
      },
      {
        onSuccess: (result) =>
          announce(`${result.decider} ${result.state} the request for ${result.name}.`),
      }
    );
  }

  return (
    <Card className="flex flex-col items-start gap-2 p-3">
      <p>
        {item.requester} requested {item.action === "grant" ? "a grant" : "removal"} of{" "}
        {accessLabel(item.role)} for {item.name}.
      </p>
      <p>
        {accessLabel(item.state)}
        {item.decider && ` by ${item.decider}`}
      </p>
      {item.state === "pending" && canDecide && (
        <div className="flex gap-2">
          <Button size="sm" isDisabled={mutation.isPending} onPress={() => decide("approve")}>
            Approve
          </Button>
          <Button
            size="sm"
            variant="outline"
            isDisabled={mutation.isPending}
            onPress={() => decide("decline")}
          >
            Decline
          </Button>
        </div>
      )}
      {mutation.error && <AccountError error={mutation.error} />}
    </Card>
  );
}
