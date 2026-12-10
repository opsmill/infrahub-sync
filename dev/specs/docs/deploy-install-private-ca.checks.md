# Checks: Trust a private certificate authority

Page: docs/docs/deploy/install/private-ca.mdx. Old length 151 lines, new length about 125 lines. TODO count: 4.

## Subject walk (subject -> verb)

1. A sync -> fails (yes)
2. A source system, Infrahub or your object storage -> presents (yes)
3. Your company's certificate authority -> signed (the authority signs; yes)
4. You -> give, do not turn off (reader)
5. The part of Infrahub Sync -> opens (yes)
6. The CLI, the worker, the Sync API, the start-up job -> connect (table; yes)
7. The start-up job, the Sync API and the worker -> mount, write, trust, log (yes; trust_store.py)
8. A flow run -> trusts (the run's process inherits the bundle; trust_store.py docstring)
9. A trust variable -> has a value, wins (state)
10. The service -> logs a warning (yes)
11. The chart -> creates, refuses, mounts (yes)
12. A change to `caCertificates.certificates` -> replaces pods (a change causes; the chart replaces them. Reworded risk: the actor is Helm. Kept, source old page lines 141-143.)
13. A service -> stops, trusts (yes)
14. The adapters -> refuse (yes)
15. The services -> trust (yes)
16. An adapter -> has a setting (yes)
17. A NetBox or Nautobot source -> skips (the adapter skips; kept from the old page)
18. The CLI -> connects, uses, does not read (yes)

Rewritten: 0.

## Verb walk

1. "stays on" (certificate checks): literal state.
2. "wins" (a variable with a value): the old page's word; it means "is kept and not replaced"; kept because it is short and exact.
3. "counts as not set": literal rule.

Count: 3 listed, 0 replaced.

## Naturalness read

Read once. No finding.

## Mechanical checks

Run once for the group.
