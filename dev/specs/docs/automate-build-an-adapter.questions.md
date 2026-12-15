# Open questions: Build an adapter

Each bullet is a fact that no source gave. The page holds a TODO comment for each.

- Which Sync release first carries the install of an adapter from Git and the `directory` source in a lock? Release 3.0.0a6 has neither (no `adapter_files` package). Who: the release manager. Page: `automate/build-an-adapter.mdx`, section "Extend an adapter that OpsMill maintains".
- Does a test suite for adapters that an author can run against a project (the plan's "conformance suite") exist or come with 3.0, and where would the parity tests live? `dev/guides/testing-an-adapter.md` says the repository for them is not known. Who: the adapter owner. Page: section "Test the code of the project".
