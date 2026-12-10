# Open questions: map-data.mdx

Already raised in the plan (not re-asked): the release and adapters for other destinations; what INFP-654 adds to the Jinja templates; whether the adapters that drop fixed values are fixed before 3.0.

New:

1. What does a destination adapter other than Infrahub do when the source value of an optional relationship is empty? Verified for Infrahub only (`plan/derive.py`, `adapters/infrahub.py`). Asked of: adapter maintainers.
2. `docs/docs/deploy/install/platforms-and-limits.mdx` line 49 says a sync cannot remove a one-peer relationship; the code removes it. Coordinator to correct that page.
