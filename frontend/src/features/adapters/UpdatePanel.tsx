/*
 * What "Update" opens under the row of an adapter (FR-085). An adapter of a saved adapter source
 * reads the next tag of the same source and directory. An adapter of the image reads the OpsMill
 * repository at adapters/<name>/, or takes the release file. Any other adapter takes the next .zip.
 */
import { Button } from "@infrahub/ui";
import { useState } from "react";
import { cn } from "tailwind-variants";

import type { Adapter, AdapterSource, BuildJob } from "#/api/types";
import { directoryOf, isOpsmillAddress, type SideSource, tagPrefix } from "#/domain/adapters";
import { AdapterRefusal, InListFrame } from "./parts";
import { SourceInstall, useAddOpsmill } from "./SourceForms";
import { type Dropped, ZipDrop, ZipReview } from "./ZipParts";

export function UpdatePanel({
  adapter,
  sourceBuilds,
  prebuiltInstalls,
  canManageSources,
  side,
  saved,
  adapters,
  onClose,
  onJob,
  onSourceAdded,
}: {
  adapter: Adapter;
  sourceBuilds: boolean;
  prebuiltInstalls: boolean;
  canManageSources: boolean;
  side: readonly SideSource[];
  /** The saved adapter sources of `GET /adapter-sources`. */
  saved: readonly AdapterSource[];
  adapters: readonly Adapter[];
  onClose: () => void;
  onJob: (job: BuildJob) => void;
  onSourceAdded: (source: AdapterSource) => void;
}) {
  const [dropped, setDropped] = useState<{ value: Dropped; round: number }>();
  const s = adapter.active?.source;
  const own =
    s?.kind === "adapter-source"
      ? side.find((x) => (x.saved || !canManageSources) && x.name === s.adapter_source)
      : undefined;
  const opsmill = side.find((x) => (x.saved || !canManageSources) && isOpsmillAddress(x.address));
  const image = s?.kind === "image";
  const fromRepo = own ?? (image ? opsmill : undefined);
  const canUseRepo = Boolean(fromRepo || (image && canManageSources));
  const [way, setWay] = useState<"repo" | "file">(sourceBuilds && canUseRepo ? "repo" : "file");
  const addOpsmill = useAddOpsmill(saved, onSourceAdded);

  if (prebuiltInstalls && dropped) {
    return (
      <ZipReview
        key={dropped.round}
        dropped={dropped.value}
        adapters={adapters}
        onClose={onClose}
        onJob={onJob}
      />
    );
  }

  return (
    <InListFrame
      title={
        <>
          Update <span className="font-mono">{adapter.name}</span>
        </>
      }
      onEscape={onClose}
    >
      {prebuiltInstalls && sourceBuilds && canUseRepo && (
        <div role="radiogroup" aria-label="Update from" className="-mt-1 flex flex-wrap gap-1">
          {(
            [
              ["repo", fromRepo ? `From ${fromRepo.name}` : "From the OpsMill repository"],
              ["file", "From a .zip file"],
            ] as const
          ).map(([value, label]) => (
            <label
              key={value}
              className={cn(
                "inline-flex h-8 cursor-pointer items-center rounded-lg px-2.5 text-[13px] text-foreground-muted pointer-coarse:h-11",
                "has-checked:bg-content has-checked:text-foreground has-checked:shadow-[0_0_0_1px_var(--color-border)]",
                "has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring"
              )}
            >
              <input
                type="radio"
                className="sr-only"
                name={`update-${adapter.name}`}
                checked={way === value}
                onChange={() => setWay(value)}
              />
              <span className="font-mono">{label}</span>
            </label>
          ))}
        </div>
      )}
      {sourceBuilds && way === "repo" && fromRepo && (
        <SourceInstall
          source={fromRepo}
          preset={{
            tag: tagPrefix(adapter, opsmill !== undefined),
            directory: directoryOf(adapter),
            tagIsPrefix: true,
          }}
          onClose={onClose}
          onJob={onJob}
        />
      )}
      {sourceBuilds && way === "repo" && canManageSources && !fromRepo && (
        <div className="flex flex-col gap-3">
          <p className="text-pretty text-foreground-muted text-sm">
            {adapter.name} came with the Sync image. Its new versions are released in the OpsMill
            repository, which is not saved as an adapter source yet.
          </p>
          {addOpsmill.error !== undefined && <AdapterRefusal error={addOpsmill.error} />}
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              variant="primary"
              className="max-sm:h-11"
              isPending={addOpsmill.pending}
              onPress={() => void addOpsmill.add()}
            >
              Add the OpsMill repository
            </Button>
            {prebuiltInstalls && (
              <Button
                size="sm"
                variant="ghost"
                className="max-sm:h-11"
                onPress={() => setWay("file")}
              >
                Use the release file instead
              </Button>
            )}
          </div>
        </div>
      )}
      {prebuiltInstalls && way === "file" && (
        <ZipDrop
          sourceBuilds={sourceBuilds}
          compact
          label={
            image
              ? "Drop the release file of the new version here, or"
              : "Drop the new .zip here, or"
          }
          onDropped={(value) => setDropped((d) => ({ value, round: (d?.round ?? 0) + 1 }))}
        />
      )}
    </InListFrame>
  );
}
