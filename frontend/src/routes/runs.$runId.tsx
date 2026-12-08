import { createFileRoute } from "@tanstack/react-router";
import { validateRunSearch } from "#/features/runs/ChangesSheet";
import { RunAccess } from "#/features/runs/RunAccess";
import { RunPage } from "#/features/runs/RunPage";

export const Route = createFileRoute("/runs/$runId")({
  validateSearch: validateRunSearch,
  component: RunRoute,
});

function RunRoute() {
  const { runId } = Route.useParams();
  return (
    <RunAccess>
      <RunPage key={runId} runId={runId} />
    </RunAccess>
  );
}
