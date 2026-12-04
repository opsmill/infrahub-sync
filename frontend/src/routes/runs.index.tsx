import { createFileRoute } from "@tanstack/react-router";

import { RunAccess } from "#/features/runs/RunAccess";
import { FILTER_IDS, type FilterId, RunsPage, type RunsSearch } from "#/features/runs/RunsPage";

/** The Sync service's pattern for configuration IDs (`CONFIG_ID_PATTERN` in config_routes.py). */
const CONFIG_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;
/** The Sync service's pattern for schedule IDs (`SCHEDULE_ID_PATTERN` in product_store/models.py). */
const SCHEDULE_ID = /^s-[0-9a-f]{32}$/;

export const Route = createFileRoute("/runs/")({
  validateSearch: (s: Record<string, unknown>): RunsSearch => ({
    q: typeof s.q === "string" && s.q.trim() ? s.q : undefined,
    show:
      FILTER_IDS.includes(s.show as FilterId) && s.show !== "all"
        ? (s.show as FilterId)
        : undefined,
    config: typeof s.config === "string" && CONFIG_ID.test(s.config) ? s.config : undefined,
    schedule:
      typeof s.schedule === "string" && SCHEDULE_ID.test(s.schedule) ? s.schedule : undefined,
  }),
  component: RunsRoute,
});

function RunsRoute() {
  const { q, show, config, schedule } = Route.useSearch();
  return (
    <RunAccess>
      <RunsPage q={q} show={show} config={config} schedule={schedule} />
    </RunAccess>
  );
}
