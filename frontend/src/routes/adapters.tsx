import { createFileRoute } from "@tanstack/react-router";

import { adaptersQuery, meQuery } from "#/api/queries";
import { AdaptersPage } from "#/features/adapters/AdaptersPage";
import { validateAdaptersSearch } from "#/features/adapters/search";

export const Route = createFileRoute("/adapters")({
  validateSearch: validateAdaptersSearch,
  // Nothing is awaited and nothing is thrown: the page shows its own loading and error states.
  // Every account reads the adapters. The page reads the adapter sources for an administrator only,
  // so they are not prefetched.
  loader: ({ context: { queryClient } }) => {
    void queryClient.prefetchQuery(meQuery());
    void queryClient.prefetchQuery(adaptersQuery());
  },
  component: AdaptersPage,
});
