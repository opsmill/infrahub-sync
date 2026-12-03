Registration and `infrahub-sync adapters build` refuse more adapter files that could run other code than the code that was reviewed:

- A file with a `RECORD` line whose SHA-256 differs from the member it names, with the new code `adapter-file-record-mismatch`. A worker takes the SHA-256 of an unpacked file from `RECORD`, so such a line let adapter code replace itself on the worker with content of the same size and CRC-32.
- A file that holds Python byte code: a `*.pyc` or `*.pyo` file, or any member below a `__pycache__` directory (`adapter-file-unexpected-member`).
- A file with a module at its root that replaces a namespace package of a provided library, such as `opentelemetry.py` (`adapter-module-collision`).
- A member whose path is longer than 1024 bytes, or has a component longer than 255 bytes (`adapter-file-unreadable`).

A worker that makes an unpacked copy below `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` now verifies the copy before the run imports it, and refuses the run with `adapter-file-unreadable` when the copy differs from the file.
