"""The refusal of an adapter name that is part of Sync (spec 031, contracts/adapter-file.md).

The reserved names of the image are removed (FR-020 removed, T217): any name is installed from any
adapter source. ``infrahub`` stays refused while it is part of Sync (``SYNC_ADAPTER_NAMES``): the
install from an adapter source passes :func:`check_sync_adapter_name` to the checks of the source
(``infrahub_sync/adapter_files/source_archive.py``). The generic REST API adapter left the Sync
package (T282) and is installed like any other adapter.

A refusal holds the name and the version that the declaration states, and no other content.
"""

from __future__ import annotations

from typing import Any, Final

from infrahub_sync.adapter_files.declaration import SYNC_ADAPTER_NAMES

ADAPTER_NAME_RESERVED: Final = "adapter-name-reserved"

_SYNC_NAME_MESSAGE = "the adapter name {name!r} is reserved: this adapter is part of Sync and is never installed"


class AdapterFileRefusedError(Exception):
    """An adapter file fails a check of ``contracts/adapter-file.md``.

    ``code`` is the code of the check, and the text of the error is its message. ``details`` is what
    the error envelope of the route carries, or ``None``. ``name`` and ``version`` are those of the
    declaration, the version in its normal form; both are ``None`` for a refusal that comes before
    the declaration gives a name and a version that a record can hold.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        name: str | None = None,
        version: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details
        self.name = name
        self.version = version


def check_sync_adapter_name(name: str, version: str | None = None) -> None:
    """Refuse an install of an adapter that is part of Sync (``SYNC_ADAPTER_NAMES``: ``infrahub``).

    Raises:
        AdapterFileRefusedError: ``adapter-name-reserved``, with the name in ``details`` and in the
            message.
    """
    if name in SYNC_ADAPTER_NAMES:
        raise AdapterFileRefusedError(
            ADAPTER_NAME_RESERVED,
            _SYNC_NAME_MESSAGE.format(name=name),
            details={"name": name},
            name=name,
            version=version,
        )
