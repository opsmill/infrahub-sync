"""A source adapter that returns the records of a JSON file.

The file holds one JSON object. Each key is the ``mapping`` of a schema mapping entry and each value
is the list of the records of that entry:

    {"devices": [{"id": "1", "name": "atl1-edge1"}]}

Settings:

- ``records_path``: the path of the JSON file. Required.
- ``encoding``: the text encoding of the file. Optional; the default is ``utf-8``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin

if TYPE_CHECKING:
    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig

RECORDS_PATH_SETTING = "records_path"
ENCODING_SETTING = "encoding"
DEFAULT_ENCODING = "utf-8"


class SampleAdapter(DiffSyncMixin, Adapter):
    """Read the records of each schema mapping entry from the JSON file that a setting names."""

    type = "Sample"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Read the JSON file once.

        Raises:
            ValueError: the setting ``records_path`` is missing or empty, or the file does not hold
                a JSON object.
        """
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.settings: dict[str, Any] = adapter.settings or {}
        records_path = self.settings.get(RECORDS_PATH_SETTING)
        if not isinstance(records_path, str) or not records_path:
            msg = f"The setting {RECORDS_PATH_SETTING} must name the JSON file of the records"
            raise ValueError(msg)
        encoding = self.settings.get(ENCODING_SETTING) or DEFAULT_ENCODING
        content = json.loads(Path(records_path).read_text(encoding=str(encoding)))
        if not isinstance(content, dict):
            msg = f"The file that {RECORDS_PATH_SETTING} names must hold a JSON object"
            raise ValueError(msg)  # noqa: TRY004 - a setting error, like the one above
        self.records: dict[str, Any] = content

    def list_records(self, model_name: str, element: SchemaMappingModel) -> list[dict[str, Any]]:  # noqa: ARG002
        """Return the records that the file holds under the ``mapping`` of the entry."""
        records = self.records.get(element.mapping or "", [])
        return [record for record in records if isinstance(record, dict)]

    def record_source_id(self, record: dict[str, Any]) -> str | None:  # noqa: PLR6301
        """Return the ``id`` of the record, or its ``name`` when it has no ``id``."""
        value = record.get("id", record.get("name"))
        return None if value is None else str(value)

    def record_to_data(
        self,
        record: dict[str, Any],
        element: SchemaMappingModel,
        model: type[SampleModel],  # noqa: ARG002
    ) -> dict[str, Any]:
        """Return the model data of one record: each field takes its static value or its mapped value."""
        data: dict[str, Any] = {"local_id": self.record_source_id(record)}
        for field in element.fields:
            if field.static is not None:
                data[field.name] = field.static
            elif field.mapping and record.get(field.mapping) is not None:
                data[field.name] = record[field.mapping]
        return data


class SampleModel(DiffSyncModelMixin, DiffSyncModel):
    """The base of the models that Sync generates for this adapter."""
