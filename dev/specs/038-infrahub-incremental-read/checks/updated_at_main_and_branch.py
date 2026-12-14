# ruff: noqa: ANN001, ANN201, INP001, PLR2004, S404, S603, S607, T201
"""Check on main, or on a new branch, which relationship changes move node_metadata.updated_at.

Uses built-in kinds only (CoreStandardGroup, BuiltinTag). Results of 2026-12-11 are in
../infrahub-request.md.

Usage: updated_at_main_and_branch.py ADDRESS CONTAINER [BRANCH]
Reads the token from the container's INFRAHUB_INITIAL_ADMIN_TOKEN and never prints it.
Without BRANCH, creates CoreStandardGroup and BuiltinTag nodes on main with a random prefix and
deletes them at the end. With BRANCH, creates that branch, works on it and deletes it at the end.
Run it only against a disposable Infrahub.
"""

from __future__ import annotations

import subprocess
import sys
import time
import uuid
from datetime import datetime

from infrahub_sdk import Config, InfrahubClientSync
from infrahub_sdk.node.attribute import Attribute

if len(sys.argv) not in {3, 4}:
    sys.exit("usage: updated_at_main_and_branch.py ADDRESS CONTAINER [BRANCH]")
ADDRESS, CONTAINER = sys.argv[1], sys.argv[2]
BRANCH = sys.argv[3] if len(sys.argv) == 4 else None
token = subprocess.run(
    ["docker", "exec", CONTAINER, "printenv", "INFRAHUB_INITIAL_ADMIN_TOKEN"],
    check=True,
    capture_output=True,
    text=True,
).stdout.strip()
if not token:
    sys.exit("no token in the container")

admin = InfrahubClientSync(config=Config(address=ADDRESS, api_token=token))
if BRANCH:
    admin.branch.create(branch_name=BRANCH, sync_with_git=False)
    client = InfrahubClientSync(config=Config(address=ADDRESS, api_token=token, default_branch=BRANCH))
else:
    client = admin
print("branch:", BRANCH or "main")
print("server version:", client.get_version())
WAIT = 1.1
created: list = []


def make(kind: str, data: dict):
    node = client.create(kind=kind, data=data)
    node.save()
    created.append(node)
    return node


def ts(kind: str, node_id: str) -> datetime:
    node = client.get(kind=kind, id=node_id, include_metadata=True, populate_store=False)
    metadata = node.get_node_metadata()
    if metadata is None or metadata.updated_at is None:
        sys.exit(f"{kind} {node_id} returned no updated_at")
    return datetime.fromisoformat(metadata.updated_at)


def check(case: str, nodes: dict, action) -> None:
    before = {label: ts(k, i) for label, (k, i) in nodes.items()}
    time.sleep(WAIT)
    action()
    for label, (k, i) in nodes.items():
        after = ts(k, i)
        state = "MOVED" if after > before[label] else ("BACK" if after < before[label] else "SAME")
        print(f"{case} | {label}: {state} ({before[label].isoformat()} -> {after.isoformat()})")


p = f"ua-main-{uuid.uuid4().hex[:8]}"
try:
    # 1. add a member (control)
    g = make("CoreStandardGroup", {"name": f"{p}-g1"})
    t = make("BuiltinTag", {"name": f"{p}-t1"})
    check(
        "add member",
        {"group": ("CoreStandardGroup", g.id), "tag": ("BuiltinTag", t.id)},
        lambda: client.get(kind="CoreStandardGroup", id=g.id, populate_store=False).add_relationships(
            "members", [t.id]
        ),
    )

    # 2. remove a member
    g2 = make("CoreStandardGroup", {"name": f"{p}-g2"})
    t2 = make("BuiltinTag", {"name": f"{p}-t2"})
    client.get(kind="CoreStandardGroup", id=g2.id, populate_store=False).add_relationships("members", [t2.id])
    time.sleep(WAIT)
    check(
        "remove member",
        {"group": ("CoreStandardGroup", g2.id), "tag": ("BuiltinTag", t2.id)},
        lambda: client.get(kind="CoreStandardGroup", id=g2.id, populate_store=False).remove_relationships(
            "members", [t2.id]
        ),
    )

    # 3. change a one-peer relationship: a group's parent
    old_parent = make("CoreStandardGroup", {"name": f"{p}-parent-old"})
    new_parent = make("CoreStandardGroup", {"name": f"{p}-parent-new"})
    child = make("CoreStandardGroup", {"name": f"{p}-child", "parent": old_parent})

    def reparent() -> None:
        node = client.get(kind="CoreStandardGroup", id=child.id, populate_store=False)
        node.parent = new_parent
        node.save()

    time.sleep(WAIT)
    check(
        "change one-peer (parent)",
        {
            "child": ("CoreStandardGroup", child.id),
            "old parent": ("CoreStandardGroup", old_parent.id),
            "new parent": ("CoreStandardGroup", new_parent.id),
        },
        reparent,
    )

    # 4. delete a member
    g4 = make("CoreStandardGroup", {"name": f"{p}-g4"})
    t4 = make("BuiltinTag", {"name": f"{p}-t4"})
    client.get(kind="CoreStandardGroup", id=g4.id, populate_store=False).add_relationships("members", [t4.id])
    time.sleep(WAIT)

    def delete_tag() -> None:
        client.get(kind="BuiltinTag", id=t4.id, populate_store=False).delete()
        created.remove(t4)

    check("delete member", {"group": ("CoreStandardGroup", g4.id)}, delete_tag)

    # 5. rename a member
    g5 = make("CoreStandardGroup", {"name": f"{p}-g5"})
    t5 = make("BuiltinTag", {"name": f"{p}-t5"})
    client.get(kind="CoreStandardGroup", id=g5.id, populate_store=False).add_relationships("members", [t5.id])
    time.sleep(WAIT)

    def rename() -> None:
        node = client.get(kind="BuiltinTag", id=t5.id, populate_store=False)
        name = node.name
        if not isinstance(name, Attribute):
            sys.exit("BuiltinTag.name is not an attribute")
        name.value = f"{p}-t5-renamed"
        node.save()

    check("rename member", {"group": ("CoreStandardGroup", g5.id)}, rename)
finally:
    for node in reversed(created):
        try:
            client.get(kind=node.get_kind(), id=node.id, populate_store=False).delete()
        except Exception as exc:  # noqa: BLE001 - cleanup of a scratch check
            print("cleanup failed:", node.get_kind(), node.id, type(exc).__name__)
    print("cleanup done")
    if BRANCH:
        admin.branch.delete(BRANCH)
        print("branch deleted")
