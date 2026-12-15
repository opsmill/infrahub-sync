# Open questions: Prometheus adapter page

Already in the Notion questions page (not re-asked): why a team syncs Prometheus data; the three `lookup()` and parser defects; the adapter tag name.

New:

1. `lookup()` converts a default to text only with a dotted `match_path` (`adapter.py:328`, `!r` in the f-string), so `0` becomes `'0'`. Adapter owner: document as a limit (done on the page) or fix?
2. `headers` and `params` are read by the adapter (`adapter.py:377`, `384`) but not declared, so registration refuses them. Intended?
