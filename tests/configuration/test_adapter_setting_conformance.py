"""Static drift guards: the settings that an adapter's source reads are the settings its declaration allows.

The sources are the adapters of the Sync package (spec 031, FR-076). The declaration of each one is next
to its module. The maintained source adapters and their guards are in `opsmill/infrahub-sync-adapters`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.declaration_sources import PACKAGED_CAPABILITIES

_CAPABILITIES = PACKAGED_CAPABILITIES
_SYNC_ADAPTERS = Path(__file__).parents[2] / "infrahub_sync" / "adapters"


def _source_file(module: str) -> Path:
    """Return the source file of `module`, an adapter of the Sync package."""
    return _SYNC_ADAPTERS / f"{module}.py"


_CHECKED = tuple(sorted(_CAPABILITIES))
_RUNTIME_MODULES = {adapter_name: (adapter_name,) for adapter_name in _CHECKED}

# Runtime knobs that are intentionally unavailable to registered sync configurations, by the module that reads them.
_DELIBERATELY_REFUSED_BY_MODULE: dict[str, frozenset[str]] = {}

# Deprecated settings that registration still accepts and the runtime ignores, by the module that ignores them.
_ACCEPTED_WITHOUT_EFFECT_BY_MODULE: dict[str, frozenset[str]] = {"infrahub": frozenset({"parallel_read_kinds"})}


def test_the_guard_reads_every_adapter_of_the_sync_configuration() -> None:
    """The parametrized tests below must not loop over nothing."""
    assert _CHECKED
    assert all(_source_file(name).is_file() for name in _CAPABILITIES)


def _is_settings_reference(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == "settings") or (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
        and node.attr == "settings"
    )


def _literal_string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _literal_setting_method_access(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
        return None
    if node.func.attr not in {"get", "setdefault"} or not _is_settings_reference(node.func.value):
        return None
    if not node.args:
        return None
    return _literal_string(node.args[0])


def _registered_credential_access(node: ast.AST) -> str | None:
    """Return the setting consumed through the shared credential boundary."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return None
    if node.func.id != "select_runtime_credential" or len(node.args) < 2:
        return None
    if not _is_settings_reference(node.args[0]):
        return None
    return _literal_string(node.args[1])


def _literal_setting_accesses(module_name: str) -> frozenset[str]:
    tree = ast.parse(_source_file(module_name).read_text(encoding="utf-8"))
    setting_names: set[str] = set()

    for node in ast.walk(tree):
        if (setting_name := _literal_setting_method_access(node)) is not None:
            setting_names.add(setting_name)

        if (
            isinstance(node, ast.Subscript)
            and _is_settings_reference(node.value)
            and (setting_name := _literal_string(node.slice)) is not None
        ):
            setting_names.add(setting_name)

        if isinstance(node, ast.Compare) and any(isinstance(operator, (ast.In, ast.NotIn)) for operator in node.ops):
            operands = (node.left, *node.comparators)
            if any(_is_settings_reference(operand) for operand in operands):
                setting_names.update(
                    setting_name for operand in operands if (setting_name := _literal_string(operand)) is not None
                )

        # Credential selection is a shared authority boundary.  Its setting name is
        # still a real adapter consumer, even though the helper (rather than the
        # adapter) performs the Mapping lookup.
        if (setting_name := _registered_credential_access(node)) is not None:
            setting_names.add(setting_name)

    return frozenset(setting_names)


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else None
    return None


def _settings_forwarding_targets(module_name: str) -> frozenset[str]:
    tree = ast.parse(_source_file(module_name).read_text(encoding="utf-8"))
    return frozenset(
        call_name
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and any(keyword.arg is None and _is_settings_reference(keyword.value) for keyword in node.keywords)
        and (call_name := _call_name(node.func)) is not None
    )


@pytest.mark.parametrize("adapter_name", _CHECKED)
def test_literal_setting_accesses_are_declared_or_deliberately_refused(adapter_name: str) -> None:
    capability = _CAPABILITIES[adapter_name]
    runtime_modules = _RUNTIME_MODULES[adapter_name]
    runtime_settings = frozenset().union(*(_literal_setting_accesses(name) for name in runtime_modules))
    deliberately_refused = frozenset().union(
        *(_DELIBERATELY_REFUSED_BY_MODULE.get(name, frozenset()) for name in runtime_modules)
    )

    ignored = frozenset().union(
        *(_ACCEPTED_WITHOUT_EFFECT_BY_MODULE.get(name, frozenset()) for name in runtime_modules)
    )

    assert runtime_settings | ignored == capability.allowed_settings | deliberately_refused
    assert not runtime_settings & ignored


# Implementing incremental extraction means overriding both of these; the base class raises
# unless cursor_tier_for stays NONE.
_INCREMENTAL_OVERRIDES = frozenset({"cursor_tier_for", "list_changed_since"})


def _defined_function_names(module_name: str) -> frozenset[str]:
    tree = ast.parse(_source_file(module_name).read_text(encoding="utf-8"))
    return frozenset(node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))


@pytest.mark.parametrize("adapter_name", _CHECKED)
def test_incremental_qualification_matches_the_runtime_overrides(adapter_name: str) -> None:
    # `incremental_extraction=True` must co-occur with the incremental-extraction overrides,
    # so a new incremental adapter cannot keep the unqualified-optional-feature warning
    # firing forever, and a declaration cannot qualify a feature its runtime never reads.
    capability = _CAPABILITIES[adapter_name]
    runtime_modules = _RUNTIME_MODULES[adapter_name]
    defined = frozenset().union(*(_defined_function_names(name) for name in runtime_modules))

    assert capability.incremental_extraction == (defined >= _INCREMENTAL_OVERRIDES)


@pytest.mark.parametrize("adapter_name", _CHECKED)
def test_no_adapter_of_the_sync_configuration_forwards_its_settings(adapter_name: str) -> None:
    assert _settings_forwarding_targets(adapter_name) == frozenset()
