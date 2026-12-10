# Questions: Run Infrahub alongside NetBox or Nautobot

1. How do teams usually split ownership between NetBox or Nautobot and Infrahub, and which of the three ways is most common? Plan line 2345 asks Benoit. The page states the three ways as options, with no frequency.
2. Does registration keep comments in the configuration? Not known (plan line 2402, best practices questions Q5). The page does not tell the reader to record the ownership decision in comments.
3. Resolved this round: a sync changes no attribute or relationship that the mapping does not name (`infrahub_sync/adapters/infrahub.py:1961-1965`, `plan/derive.py:848-852`). Best practices question 2 can be closed; `guides/keep-in-sync.mdx` line 31 holds a TODO that should be replaced by this answer.
