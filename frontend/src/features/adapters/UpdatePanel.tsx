/*
 * What "Update" opens under the row of an adapter (FR-085). An adapter of a saved adapter source
 * reads the next tag of the same source and directory. An account that cannot read the adapter
 * sources (an Adapter Manager who is not an administrator) installs from the source that the
 * active version names, by its name.
 */
import type { Adapter } from "#/api/types";
import { directoryOf, type SideSource, tagPrefix } from "#/domain/adapters";
import type { InstallOutcome } from "./AnswerPanel";
import { InListFrame } from "./parts";
import { SourceInstall } from "./SourceForms";

export function UpdatePanel({
  adapter,
  side,
  canManageSources,
  onClose,
  onAnswer,
}: {
  adapter: Adapter;
  side: readonly SideSource[];
  canManageSources: boolean;
  onClose: () => void;
  onAnswer: (outcome: InstallOutcome) => void;
}) {
  const s = adapter.active?.source;
  const own =
    s?.kind === "adapter-source"
      ? side.find((x) => (x.saved || !canManageSources) && x.name === s.adapter_source)
      : undefined;

  return (
    <InListFrame
      title={
        <>
          Update <span className="font-mono">{adapter.name}</span>
        </>
      }
      onEscape={onClose}
    >
      {own && (
        <SourceInstall
          source={own}
          preset={{
            tag: tagPrefix(adapter),
            directory: directoryOf(adapter),
            tagIsPrefix: true,
          }}
          onClose={onClose}
          onAnswer={onAnswer}
        />
      )}
    </InListFrame>
  );
}
