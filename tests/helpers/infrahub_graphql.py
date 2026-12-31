"""The GraphQL schemas of Infrahub 1.12 and 1.13, reduced to what the writes of one test kind use.

A recording fake accepts any mutation text. These schemas decide offline whether a server of each
version takes a mutation that Infrahub Sync renders.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeAlias

from graphql import build_schema

if TYPE_CHECKING:
    from graphql import GraphQLSchema

InfrahubVersion: TypeAlias = Literal["1.12", "1.13"]

_SCHEMA_DIRECTORY = Path(__file__).parents[1] / "fixtures" / "infrahub_graphql"


@lru_cache
def infrahub_graphql_schema(version: InfrahubVersion) -> GraphQLSchema:
    """The reduced schema of one Infrahub version, built once for each test process."""
    file_name = f"infrahub_{version.replace('.', '_')}.graphql"
    return build_schema((_SCHEMA_DIRECTORY / file_name).read_text(encoding="utf-8"))
