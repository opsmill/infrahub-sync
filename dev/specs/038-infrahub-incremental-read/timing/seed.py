# ruff: noqa: INP001, PLR2004, T201
"""Seed the local development Infrahub with the data of the large-group timing.

Usage: seed.py ADDRESS ACTION, with ACTION one of:
  seed   load the schema, create 20 sites, 11,100 devices and one group holding devices 0 to 10,999
  count  print the number of sites, devices and group members
Any other action exits with an error. The token comes from INFRAHUB_API_TOKEN.
"""

from __future__ import annotations

import os
import sys
import time

import requests
from infrahub_sdk import Config, InfrahubClientSync

SITE_KIND = "TestBenchSite"
DEVICE_KIND = "TestBenchDevice"
GROUP_KIND = "CoreStandardGroup"
GROUP_NAME = "bench-group"
SITES = 20
DEVICES = 11_100
MEMBERS = 11_000
PAGE = 1_000

SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "BenchSite",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text", "unique": True}],
        },
        {
            "name": "BenchDevice",
            "namespace": "Test",
            "include_in_menu": False,
            "human_friendly_id": ["name__value"],
            "attributes": [
                {"name": "name", "kind": "Text", "unique": True},
                {"name": "description", "kind": "Text", "optional": True},
            ],
            "relationships": [
                {"name": "site", "peer": SITE_KIND, "cardinality": "one", "kind": "Attribute", "optional": True}
            ],
        },
    ],
}


def device_name(index: int) -> str:
    return f"bench-device-{index:05d}"


def site_name(index: int) -> str:
    return f"bench-site-{index:02d}"


def _client(address: str) -> InfrahubClientSync:
    return InfrahubClientSync(config=Config(address=address, api_token=os.environ["INFRAHUB_API_TOKEN"], timeout=600))


def seed(address: str) -> None:
    token = os.environ["INFRAHUB_API_TOKEN"]
    response = requests.post(
        f"{address}/api/schema/load", headers={"X-INFRAHUB-KEY": token}, json={"schemas": [SCHEMA]}, timeout=120
    )
    response.raise_for_status()
    deadline = time.monotonic() + 120
    while True:
        kinds = {
            node["kind"]
            for node in requests.get(f"{address}/api/schema", headers={"X-INFRAHUB-KEY": token}, timeout=30).json()[
                "nodes"
            ]
        }
        if {SITE_KIND, DEVICE_KIND} <= kinds:
            break
        if time.monotonic() > deadline:
            sys.exit("schema not served")
        time.sleep(1)
    client = _client(address)
    client.schema.all(refresh=True)

    started = time.monotonic()
    batch = client.create_batch()
    sites = []
    for index in range(SITES):
        node = client.create(kind=SITE_KIND, data={"name": site_name(index)})
        sites.append(node)
        batch.add(task=node.save, node=node)
    list(batch.execute())
    print(f"sites created in {time.monotonic() - started:.0f} s", flush=True)

    devices = []
    for start in range(0, DEVICES, PAGE):
        batch = client.create_batch()
        for index in range(start, min(start + PAGE, DEVICES)):
            node = client.create(
                kind=DEVICE_KIND,
                data={"name": device_name(index), "description": "seeded", "site": sites[index % SITES]},
            )
            devices.append(node)
            batch.add(task=node.save, node=node)
        list(batch.execute())
        print(f"devices {min(start + PAGE, DEVICES)} created at {time.monotonic() - started:.0f} s", flush=True)

    group = client.create(kind=GROUP_KIND, data={"name": GROUP_NAME})
    group.save()
    for start in range(0, MEMBERS, PAGE):
        group.add_relationships("members", [str(node.id) for node in devices[start : start + PAGE]])
        print(f"members {start + PAGE} added at {time.monotonic() - started:.0f} s", flush=True)


def count(address: str) -> None:
    client = _client(address)
    token = os.environ["INFRAHUB_API_TOKEN"]
    query = (
        f"query {{ sites: {SITE_KIND} {{ count }} devices: {DEVICE_KIND} {{ count }} "
        f'group: {GROUP_KIND}(name__value: "{GROUP_NAME}") {{ edges {{ node {{ id members {{ count }} }} }} }} }}'
    )
    del token
    print(client.execute_graphql(query=query))


ACTIONS = {"seed": seed, "count": count}

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in ACTIONS:
        sys.exit(f"usage: seed.py ADDRESS {{{'|'.join(ACTIONS)}}}")
    ACTIONS[sys.argv[2]](sys.argv[1])
