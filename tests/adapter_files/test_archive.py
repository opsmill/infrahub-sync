"""The archive rules of an adapter file (`contracts/adapter-file.md`, "The archive")."""

from __future__ import annotations

import stat
import struct
import sys
import zipfile
from io import BytesIO
from typing import TYPE_CHECKING

import pytest

from infrahub_sync.adapter_files.archive import AdapterFileError, ArchiveLimits, read_archive, unpack
from tests.adapter_files.archives import LIMITS, adapter_members, declaration_bytes, dist_info, entry, zip_bytes

if TYPE_CHECKING:
    from pathlib import Path

_CENTRAL_HEADER = b"PK\x01\x02"
_CENTRAL_UNCOMPRESSED_SIZE_OFFSET = 24
_CENTRAL_FLAGS_OFFSET = 8


def _archive_of(*entries: tuple[zipfile.ZipInfo, bytes]) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for info, payload in entries:
            archive.writestr(info, payload)
    return buffer.getvalue()


def _declare_smaller(data: bytes, declared: int) -> bytes:
    """Return ``data`` with the unpacked size of its first member, in the directory, set to ``declared``."""
    start = data.index(_CENTRAL_HEADER) + _CENTRAL_UNCOMPRESSED_SIZE_OFFSET
    return data[:start] + struct.pack("<L", declared) + data[start + 4 :]


def _symlink() -> bytes:
    return _archive_of((entry("link", mode=stat.S_IFLNK | 0o777), b"/etc/passwd"))


def _encrypted() -> bytes:
    """Return an archive whose directory marks its one member as encrypted."""
    data = _archive_of((entry("secret.py", compression=zipfile.ZIP_STORED), b"x = 1\n"))
    start = data.index(_CENTRAL_HEADER) + _CENTRAL_FLAGS_OFFSET
    (flags,) = struct.unpack("<H", data[start : start + 2])
    return data[:start] + struct.pack("<H", flags | 0x1) + data[start + 2 :]


def _duplicate() -> bytes:
    return _archive_of((entry("package/a.py"), b"1"), (entry("package/a.py"), b"2"))


REFUSED_ARCHIVES = {
    "not-a-zip": lambda: b"this is not a zip archive",
    "empty": lambda: b"",
    "symlink": _symlink,
    "fifo": lambda: _archive_of((entry("pipe", mode=stat.S_IFIFO | 0o644), b"")),
    "encrypted": _encrypted,
    "duplicate-name": _duplicate,
    "case-colliding-files": lambda: zip_bytes({"package/a.py": "", "package/A.py": ""}),
    "case-colliding-directories": lambda: zip_bytes({"package/a.py": "", "Package/b.py": ""}),
    "absolute-path": lambda: _archive_of((entry("/etc/cron.d/job"), b"x")),
    "parent-component": lambda: _archive_of((entry("package/../../outside.py"), b"x")),
    "dot-component": lambda: _archive_of((entry("package/./a.py"), b"x")),
    "empty-component": lambda: _archive_of((entry("package//a.py"), b"x")),
    "backslash": lambda: _archive_of((entry("package\\..\\a.py"), b"x")),
    "drive": lambda: _archive_of((entry("C:a.py"), b"x")),
    "control-character": lambda: _archive_of((entry("package/a\n.py"), b"x")),
    "file-and-directory": lambda: zip_bytes({"package": "", "package/a.py": ""}),
    "bzip2": lambda: zip_bytes({"package/a.py": "x = 1\n"}, compression=zipfile.ZIP_BZIP2),
    "directory-entry-with-content": lambda: _archive_of((entry("package/", mode=stat.S_IFDIR | 0o755), b"x")),
    "component-over-255-bytes": lambda: _archive_of((entry(f"package/{'a' * 253}.py"), b"x")),
    "component-over-255-bytes-in-utf-8": lambda: _archive_of((entry("package/" + "\u00e9" * 127 + ".py"), b"x")),
    "path-over-1024-bytes": lambda: _archive_of((entry("/".join(["d" * 200] * 6) + "/a.py"), b"x")),
    "declared-size-is-wrong": lambda: _declare_smaller(
        zip_bytes({"infrahub-sync-adapter.json": declaration_bytes()}), 10
    ),
}


@pytest.mark.filterwarnings("ignore:Duplicate name")
@pytest.mark.parametrize("case", sorted(REFUSED_ARCHIVES))
def test_an_archive_that_breaks_a_rule_is_unreadable(case: str, tmp_path: Path) -> None:
    data = REFUSED_ARCHIVES[case]()

    with pytest.raises(AdapterFileError) as read_error:
        read_archive(data, LIMITS)
    with pytest.raises(AdapterFileError) as unpack_error:
        unpack(data, tmp_path / "unpacked", LIMITS)

    assert read_error.value.code == "adapter-file-unreadable"
    assert unpack_error.value.code == "adapter-file-unreadable"
    assert read_error.value.limit is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("limits", "limit"),
    [
        (ArchiveLimits(max_file_bytes=10, max_unpacked_bytes=10_000, max_members=10), "file-bytes"),
        (ArchiveLimits(max_file_bytes=100_000, max_unpacked_bytes=2_999, max_members=10), "unpacked-bytes"),
        (ArchiveLimits(max_file_bytes=100_000, max_unpacked_bytes=10_000, max_members=2), "members"),
    ],
)
def test_an_archive_above_a_limit_is_too_large(limits: ArchiveLimits, limit: str, tmp_path: Path) -> None:
    data = zip_bytes({"a.py": "a" * 1000, "b.py": "b" * 1000, "c.py": "c" * 1000})

    with pytest.raises(AdapterFileError) as read_error:
        read_archive(data, limits)
    with pytest.raises(AdapterFileError) as unpack_error:
        unpack(data, tmp_path / "unpacked", limits)

    assert (read_error.value.code, read_error.value.limit) == ("adapter-file-too-large", limit)
    assert (unpack_error.value.code, unpack_error.value.limit) == ("adapter-file-too-large", limit)
    assert str(
        getattr(limits, {"file-bytes": "max_file_bytes", "members": "max_members"}.get(limit, "max_unpacked_bytes"))
    ) in str(read_error.value)
    assert list(tmp_path.iterdir()) == []


def test_a_member_path_at_the_length_limits_is_accepted() -> None:
    component = "a" * 252 + ".py"
    path = "/".join(["d" * 255, "d" * 255, "d" * 255, "d" * 200, "e" * 55])
    assert (len(component), len(path)) == (255, 1024)
    data = zip_bytes({f"package/{component}": "", path: ""})

    assert read_archive(data, LIMITS).members == tuple(sorted((f"package/{component}", path)))


def test_an_archive_at_each_limit_is_accepted() -> None:
    data = zip_bytes({"a.py": "a" * 1000, "b.py": "b" * 1000})

    view = read_archive(data, ArchiveLimits(max_file_bytes=len(data), max_unpacked_bytes=2000, max_members=2))

    assert view.members == ("a.py", "b.py")
    assert view.unpacked_bytes == 2000


@pytest.mark.parametrize(
    "limits",
    [
        ArchiveLimits(max_file_bytes=10, max_unpacked_bytes=10_000_000, max_members=10),
        ArchiveLimits(max_file_bytes=10_000_000, max_unpacked_bytes=10, max_members=10),
        ArchiveLimits(max_file_bytes=10_000_000, max_unpacked_bytes=10_000_000, max_members=1),
    ],
)
def test_a_size_above_a_limit_is_refused_before_any_member_is_read(
    limits: ArchiveLimits, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data = zip_bytes(adapter_members())

    def refuse_to_read(*_args: object, **_kwargs: object) -> None:
        msg = "a member was read"
        raise AssertionError(msg)

    monkeypatch.setattr(zipfile.ZipFile, "open", refuse_to_read)

    with pytest.raises(AdapterFileError) as error:
        read_archive(data, limits)
    with pytest.raises(AdapterFileError):
        unpack(data, tmp_path / "unpacked", limits)

    assert error.value.code == "adapter-file-too-large"


def test_a_file_above_the_size_limit_is_refused_before_the_archive_is_opened(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse_to_open(*_args: object, **_kwargs: object) -> None:
        msg = "the archive was opened"
        raise AssertionError(msg)

    monkeypatch.setattr(zipfile.ZipFile, "__init__", refuse_to_open)

    with pytest.raises(AdapterFileError) as error:
        read_archive(b"x" * 11, ArchiveLimits(max_file_bytes=10, max_unpacked_bytes=10, max_members=1))

    assert (error.value.code, error.value.limit) == ("adapter-file-too-large", "file-bytes")


@pytest.mark.parametrize("compression", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_stored_and_compressed_members_are_accepted(compression: int, tmp_path: Path) -> None:
    members = adapter_members()
    data = zip_bytes(members, compression=compression)

    view = read_archive(data, LIMITS)
    unpack(data, tmp_path / "unpacked", LIMITS)

    assert view.members == tuple(sorted(members))
    assert view.declaration == members["infrahub-sync-adapter.json"]
    assert (tmp_path / "unpacked" / "infrahub_sync_sample" / "adapter.py").read_text() == members[
        "infrahub_sync_sample/adapter.py"
    ]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["unpacked"]


def test_directory_entries_are_accepted_and_are_not_members(tmp_path: Path) -> None:
    data = _archive_of(
        (entry("package/", mode=stat.S_IFDIR | 0o755, compression=zipfile.ZIP_STORED), b""),
        (entry("package/a.py"), b"x = 1\n"),
    )

    view = read_archive(data, LIMITS)
    unpack(data, tmp_path / "unpacked", LIMITS)

    assert view.members == ("package/a.py",)
    assert (tmp_path / "unpacked" / "package" / "a.py").read_bytes() == b"x = 1\n"


def test_an_archive_is_read_from_a_path(tmp_path: Path) -> None:
    path = tmp_path / "sample.adapter.zip"
    path.write_bytes(zip_bytes(adapter_members()))

    assert read_archive(path, LIMITS).declaration == declaration_bytes()
    unpack(path, tmp_path / "unpacked", LIMITS)
    assert (tmp_path / "unpacked" / "infrahub-sync-adapter.json").is_file()


def test_a_path_that_does_not_exist_is_unreadable(tmp_path: Path) -> None:
    with pytest.raises(AdapterFileError) as error:
        read_archive(tmp_path / "absent.adapter.zip", LIMITS)

    assert error.value.code == "adapter-file-unreadable"


def test_an_archive_without_a_declaration_has_none() -> None:
    assert read_archive(zip_bytes({"package/a.py": ""}), LIMITS).declaration is None


def test_the_view_holds_what_each_dist_info_states() -> None:
    members = dist_info(
        "Vendor-Client",
        "2.1.0",
        {"vendor_client/__init__.py": ""},
        requires=("httpx>=0.27", 'tomli; python_version < "3.11"'),
        tags=("cp313-cp313-manylinux_2_28_x86_64",),
        entry_points="[console_scripts]\nvendor = vendor_client:main\n",
    )

    (distribution,) = read_archive(zip_bytes(members), LIMITS).distributions

    assert distribution.directory == "Vendor_Client-2.1.0.dist-info"
    assert (distribution.name, distribution.version) == ("Vendor-Client", "2.1.0")
    assert distribution.requires == ("httpx>=0.27", 'tomli; python_version < "3.11"')
    assert distribution.wheel_tags == ("cp313-cp313-manylinux_2_28_x86_64",)
    assert distribution.record == frozenset(members)
    assert distribution.entry_point_groups == frozenset({"console_scripts"})


def test_a_dist_info_without_its_files_is_reported_as_such() -> None:
    (distribution,) = read_archive(zip_bytes({"vendor-1.0.dist-info/INSTALLER": "uv\n"}), LIMITS).distributions

    assert distribution.name is None
    assert distribution.version is None
    assert distribution.wheel_tags is None
    assert distribution.record is None
    assert distribution.entry_point_groups == frozenset()


def test_metadata_that_is_not_text_is_unreadable() -> None:
    data = zip_bytes({"vendor-1.0.dist-info/RECORD": b"\xff\xfe\x00"})

    with pytest.raises(AdapterFileError) as error:
        read_archive(data, LIMITS)

    assert error.value.code == "adapter-file-unreadable"


def test_unpack_refuses_a_directory_that_exists(tmp_path: Path) -> None:
    (tmp_path / "unpacked").mkdir()

    with pytest.raises(FileExistsError):
        unpack(zip_bytes(adapter_members()), tmp_path / "unpacked", LIMITS)

    assert list((tmp_path / "unpacked").iterdir()) == []


def test_a_member_larger_than_its_declared_size_stops_unpack_and_leaves_nothing(tmp_path: Path) -> None:
    """The directory declares 10 bytes for a member that holds 100,000: the limit holds on the bytes written."""
    data = _declare_smaller(zip_bytes({"a.py": "a" * 100_000, "b.py": "b"}), 10)
    limits = ArchiveLimits(max_file_bytes=len(data), max_unpacked_bytes=1000, max_members=10)
    written: list[int] = []
    original = zipfile.ZipExtFile.read

    def counting_read(self: zipfile.ZipExtFile, n: int = -1) -> bytes:
        chunk = original(self, n)
        written.append(len(chunk))
        return chunk

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(zipfile.ZipExtFile, "read", counting_read)
        with pytest.raises(AdapterFileError) as error:
            unpack(data, tmp_path / "unpacked", limits)

    assert error.value.code == "adapter-file-unreadable"
    assert sum(written) <= limits.max_unpacked_bytes
    assert list(tmp_path.iterdir()) == []


def test_unpack_stops_when_the_bytes_written_pass_the_limit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The check of the directory is taken away, so that only the count of written bytes can refuse."""
    data = zip_bytes({"a.py": "a" * 5000})
    limits = ArchiveLimits(max_file_bytes=len(data), max_unpacked_bytes=1000, max_members=10)
    module = sys.modules["infrahub_sync.adapter_files.archive"]
    monkeypatch.setattr(module, "_checked_files", lambda archive, _limits: archive.infolist())

    with pytest.raises(AdapterFileError) as error:
        unpack(data, tmp_path / "unpacked", limits)

    assert (error.value.code, error.value.limit) == ("adapter-file-too-large", "unpacked-bytes")
    assert list(tmp_path.iterdir()) == []


def test_no_code_of_the_file_runs_when_it_is_read_and_unpacked(tmp_path: Path) -> None:
    """A package that raises when it is imported is read and unpacked without an error."""
    members = adapter_members()
    members["infrahub_sync_sample/__init__.py"] = "raise SystemExit('the adapter file was imported')\n"
    data = zip_bytes(members)
    modules_before = set(sys.modules)

    read_archive(data, LIMITS)
    unpack(data, tmp_path / "unpacked", LIMITS)

    assert "infrahub_sync_sample" not in sys.modules
    assert not any(name.startswith("infrahub_sync_sample") for name in set(sys.modules) - modules_before)
    assert str(tmp_path / "unpacked") not in sys.path


def test_no_message_holds_a_member_name() -> None:
    data = _archive_of((entry("secret-name/../a.py"), b"x"))

    with pytest.raises(AdapterFileError) as error:
        read_archive(data, LIMITS)

    assert "secret-name" not in str(error.value)
