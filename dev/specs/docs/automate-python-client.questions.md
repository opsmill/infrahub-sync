# Open questions: Script syncs with the Python client

1. What does the `unstable` API stability commit to between 3.0 releases for client methods and routes? Who can supply it: the product owner. (Raised earlier; the page holds a TODO.)
2. At how many operations does a `get_plan` reply reach the 16 MiB limit of the client? Not known. Who can supply it: the maintainers.
3. Resolved from the code: the package version need not match the service (only `v3-unstable` is checked); Python is 3.11 to 3.13; an idempotency key rule follows from the documented retry behavior.
