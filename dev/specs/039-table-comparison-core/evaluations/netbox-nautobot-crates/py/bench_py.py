# ruff: noqa: EM102, INP001, PLC0415, PLR0914, PLR2004, PLR6201, S105, T201, TRY003
"""Reads every record of dcim/devices from the mock server with pynetbox or pynautobot.

Usage: bench_py.py <base-url> <mode> [page-size]
"""

import sys
import time


def main() -> None:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:18080"
    mode = sys.argv[2] if len(sys.argv) > 2 else "pynetbox-dict"
    page_size = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    token = "0123456789abcdef0123456789abcdef01234567"
    started = time.monotonic()

    if mode in ("pynetbox-dict", "pynetbox-dict-threaded", "pynetbox-records"):
        import pynetbox  # ty: ignore[unresolved-import]  # installed in the scratch environment of the evaluation only

        api = pynetbox.api(base, token=token, threading=mode.endswith("threaded"))
        nodes = api.dcim.devices.all(limit=page_size)
        if mode == "pynetbox-records":
            # the Record objects only, with no conversion
            records = list(nodes)
            id_sum = sum(r.id for r in records)
            name_bytes = sum(len(r.name) for r in records)
        else:
            # what the Python NetBox adapter does: [dict(node) for node in endpoint.all()]
            records = [dict(node) for node in nodes]
            id_sum = sum(r["id"] for r in records)
            name_bytes = sum(len(r["name"]) for r in records)
    elif mode in ("pynautobot-dict", "pynautobot-dict-depth0"):
        import pynautobot  # ty: ignore[unresolved-import]  # installed in the scratch environment of the evaluation only

        api = pynautobot.api(base, token=token)
        depth = 0 if mode.endswith("depth0") else 1
        records = [dict(node) for node in api.dcim.devices.all(limit=page_size, depth=depth)]
        id_sum = len({r["id"] for r in records})
        name_bytes = sum(len(r["name"]) for r in records)
    elif mode == "requests-json":
        import requests

        session = requests.Session()
        session.headers["Authorization"] = f"Token {token}"
        records = []
        url = f"{base}/api/dcim/devices/?limit={page_size}&offset=0"
        while url:
            response = session.get(url, timeout=120)
            response.raise_for_status()
            page = response.json()
            records.extend(page["results"])
            url = page["next"]
        id_sum = sum(r["id"] for r in records) if isinstance(records[0]["id"], int) else len(records)
        name_bytes = sum(len(r["name"]) for r in records)
    else:
        raise SystemExit(f"unknown mode {mode}")

    elapsed_ms = int((time.monotonic() - started) * 1000)
    print(f"mode={mode} records={len(records)} id_sum={id_sum} name_bytes={name_bytes} elapsed_ms={elapsed_ms}")


if __name__ == "__main__":
    main()
