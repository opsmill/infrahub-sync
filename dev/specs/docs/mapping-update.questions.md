# Questions: mapping/update.mdx

Resolved in this pass:

1. Does each sync read the Infrahub schema when it starts? Yes for a plan and a sync; apply, resume and verify compare a saved plan's fingerprint with the live schema (`runtime_schema/worker.py` 64-66, `service/flow.py` 508-527).
2. Is a schedule moved to the newest version automatically? No; only a change request changes `registry_version` (`service/schedules.py` 709-766).

Open:

1. What does a new plan report when a mapped attribute or relationship, not a whole kind, is no longer in the destination schema? The code shows a stop only for a missing kind (`runtime_schema/worker.py` 235-240). The page carries a TODO. A maintainer can answer.
