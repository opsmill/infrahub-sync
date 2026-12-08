import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { hasPermission, meQuery } from "#/api/queries";
import { ErrorPanel, PageMessage } from "#/components/page";

export function ConfigurationAccess({ children }: { children: ReactNode }) {
  const identity = useQuery(meQuery());
  if (identity.isPending) return <PageMessage title="Loading configurations" />;
  if (identity.isError)
    return <ErrorPanel level="page" error={identity.error} onRetry={() => identity.refetch()} />;
  if (!hasPermission(identity.data, "read-configurations")) {
    return (
      <PageMessage alert title="Configuration access required">
        Your account does not have permission to view configurations. Ask an administrator.
      </PageMessage>
    );
  }
  return children;
}
