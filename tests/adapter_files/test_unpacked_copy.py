"""The verified unpacked copy of an adapter file on the worker (spec 031, research R24, T109).

Each test calls the unpack step of :mod:`infrahub_sync.adapter_files.loading` with an archive made
here and ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR`` set, so the step keeps one copy for each checksum.
The tests change the copy as adapter code of an earlier run could, and check that the next run
finds the change and unpacks again. Two runs at the same time are two threads: each opens its own
lock files, so their locks conflict as the locks of two processes do.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import stat
import threading
import time
import types
from base64 import urlsafe_b64encode
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from structlog.testing import capture_logs

from infrahub_sync.adapter_files import loading, unpacked_copies
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, ExpectedFile, expected_tree
from infrahub_sync.adapter_files.loading import AdapterLoadError, AdapterLoadSettings, release_loaded_adapters
from tests.adapter_files.archives import adapter_members, dist_info, record_digest, same_crc32, zip_bytes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

DIFFERS = "unpacked copy of the adapter file differs from the file"
IN_USE = "unpacked copy of the adapter file is in use; unpacking for this run only"


def _archive(**extra: bytes | str) -> bytes:
    """Return an adapter file with one carried library whose ``RECORD`` names no hash, and ``extra``."""
    members = adapter_members()
    members.update(dist_info("carried", "1.0", {"carried/__init__.py": "VALUE = 1\n", "carried/data.txt": "x" * 64}))
    members.update(extra)
    return zip_bytes(members)


def _version(data: bytes, platform: str = "any") -> Any:  # noqa: ANN401
    return types.SimpleNamespace(
        adapter_name="sample",
        adapter_version="1.0.0",
        platform=platform,
        sha256=hashlib.sha256(data).hexdigest(),
    )


class Worker:
    """The unpack directory of one worker, and the calls of the unpack step for its runs."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.unpack = root / "unpack"
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.settings = AdapterLoadSettings(cache_directory=None, unpack_directory=self.unpack)

    @property
    def copies(self) -> Path:
        return self.unpack / "copies"

    def run(self, data: bytes, version: Any = None) -> tuple[Path, Any]:  # noqa: ANN401
        """Do the unpack step of one run, release it, and return its directory and its times."""
        times = loading._LoadTimes(run_id="run")
        directory = loading._unpacked(data, version or _version(data), self.scratch, self.settings, times)
        release_loaded_adapters()
        return directory, times


@pytest.fixture
def worker(tmp_path: Path) -> Iterator[Worker]:
    yield Worker(tmp_path.resolve())
    release_loaded_adapters()


def _steps(times: Any) -> set[str]:  # noqa: ANN401
    return {key.removesuffix("_seconds") for key in times.seconds}


def _writable(path: Path) -> None:
    for current, _directories, _files in os.walk(path):
        Path(current).chmod(0o755)


# --- Reuse ------------------------------------------------------------------------------------------


def test_a_later_run_verifies_and_reuses_the_copy_without_unpacking(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _archive()
    first, first_times = worker.run(data)
    unpacked: list[Path] = []
    original = unpacked_copies.unpack
    monkeypatch.setattr(unpacked_copies, "unpack", lambda *args: unpacked.append(args[1]) or original(*args))

    second, second_times = worker.run(data)

    assert first == second == worker.copies / _version(data).sha256
    assert (first_times.copy_reused, _steps(first_times)) == (False, {"unpack"})
    assert (second_times.copy_reused, _steps(second_times)) == (True, {"verify"})
    assert unpacked == []
    assert stat.S_IMODE(first.stat().st_mode) == 0o555
    assert stat.S_IMODE((first / "carried" / "data.txt").stat().st_mode) == 0o444


def test_the_copy_stays_after_release_and_has_no_temporary_entry(worker: Worker) -> None:
    data = _archive()
    directory, _ = worker.run(data)

    assert directory.is_dir()
    names = {entry.name for entry in worker.copies.iterdir()}
    sha = _version(data).sha256
    assert names == {sha, f"{sha}.use", f"{sha}.make", f"{sha}.bytes"}
    assert list(worker.unpack.iterdir()) == [worker.copies]


def test_without_the_setting_the_file_is_unpacked_for_the_stage_only(worker: Worker) -> None:
    worker.settings = AdapterLoadSettings(cache_directory=None)
    data = _archive()

    directory, times = worker.run(data)

    assert (times.copy_reused, _steps(times)) == (None, {"unpack"})
    assert not directory.exists()
    assert list(worker.scratch.iterdir()) == []


# --- A copy that differs from the file ---------------------------------------------------------------


def _change_a_byte(copy: Path) -> None:
    target = copy / "carried" / "data.txt"
    target.chmod(0o644)
    target.write_text("y" + "x" * 63)
    target.chmod(0o444)


def _add_a_file(copy: Path) -> None:
    (copy / "carried").chmod(0o755)
    added = copy / "carried" / "extra.py"
    added.write_text("VALUE = 2\n")
    added.chmod(0o444)
    (copy / "carried").chmod(0o555)


def _add_byte_code(copy: Path) -> None:
    (copy / "carried").chmod(0o755)
    (copy / "carried" / "__pycache__").mkdir(mode=0o555)
    (copy / "carried").chmod(0o555)


def _remove_a_file(copy: Path) -> None:
    (copy / "carried").chmod(0o755)
    (copy / "carried" / "data.txt").unlink()
    (copy / "carried").chmod(0o555)


def _change_a_mode(copy: Path) -> None:
    (copy / "carried" / "data.txt").chmod(0o644)


def _replace_a_file_with_a_link(copy: Path) -> None:
    (copy / "carried").chmod(0o755)
    (copy / "carried" / "data.txt").unlink()
    (copy / "carried" / "data.txt").symlink_to(copy / "infrahub-sync-adapter.json")
    (copy / "carried").chmod(0o555)


@pytest.mark.parametrize(
    ("change", "mismatch"),
    [
        (_change_a_byte, "content"),
        (_add_a_file, "added"),
        (_add_byte_code, "added"),
        (_remove_a_file, "missing"),
        (_change_a_mode, "mode"),
        (_replace_a_file_with_a_link, "type"),
    ],
)
def test_a_changed_copy_is_found_removed_and_unpacked_again(
    worker: Worker, change: Callable[[Path], None], mismatch: str
) -> None:
    data = _archive()
    copy, _ = worker.run(data)
    change(copy)

    with capture_logs() as lines:
        again, times = worker.run(data)

    assert again == copy
    assert (times.copy_reused, _steps(times)) == (False, {"verify", "unpack"})
    warnings = [line for line in lines if line["event"] == DIFFERS]
    assert [(line["mismatch"], line["log_level"]) for line in warnings] == [(mismatch, "warning")]
    # One category and no path: the line names no member of the file.
    assert set(warnings[0]) == {"event", "log_level", "adapter", "adapter_version", "mismatch"}
    assert unpacked_copies.copy_mismatch(copy, expected_tree(data, DEFAULT_ARCHIVE_LIMITS)) is None
    _, third = worker.run(data)
    assert third.copy_reused is True


def test_a_record_that_names_other_content_with_the_same_size_and_crc_32_refuses_the_first_run(
    worker: Worker,
) -> None:
    """The run imports a copy that it made without verifying it again, so the copy is verified when it is made.

    Without that, the module could rewrite itself to the content that `RECORD` names, and each
    later run would verify that content. Registration refuses such a file as well.
    """
    honest = b"VALUE = 'reviewed'\n"
    other = same_crc32(honest, len(honest))
    record = f"carried/__init__.py,{record_digest(other)},{len(other)}\n"
    data = _archive(**{"carried/__init__.py": honest, "carried-1.0.dist-info/RECORD": record})
    expected = expected_tree(data, DEFAULT_ARCHIVE_LIMITS)
    assert expected.files["carried/__init__.py"].sha256 == hashlib.sha256(other).digest()

    with pytest.raises(AdapterLoadError) as refused:
        worker.run(data)

    assert refused.value.code == "adapter-file-unreadable"
    sha = _version(data).sha256
    assert not (worker.copies / sha).exists()
    assert not [entry.name for entry in worker.copies.iterdir() if entry.name.startswith(".unpacking-")]


def test_a_record_that_matches_is_used_for_the_hash_and_the_rest_is_hashed_from_the_archive() -> None:
    content = b"VALUE = 1\n"
    digest = urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
    record = f"carried/__init__.py,sha256={digest},{len(content)}\ncarried-1.0.dist-info/RECORD,,\n"
    data = _archive(**{"carried/__init__.py": content, "carried-1.0.dist-info/RECORD": record})

    expected = expected_tree(data, DEFAULT_ARCHIVE_LIMITS)

    assert expected.files["carried/__init__.py"].sha256 == hashlib.sha256(content).digest()
    assert expected.files["carried/data.txt"].sha256 == hashlib.sha256(b"x" * 64).digest()
    assert expected.directories == frozenset({"carried", "carried-1.0.dist-info", "infrahub_sync_sample"})
    assert expected.unpacked_bytes == sum(entry.size for entry in expected.files.values())


def test_a_changed_copy_that_another_run_uses_is_kept_and_this_run_unpacks_for_itself(worker: Worker) -> None:
    data = _archive()
    copy, _ = worker.run(data)
    _change_a_byte(copy)
    other_run = os.open(worker.copies / f"{_version(data).sha256}.use", os.O_RDWR)
    fcntl.flock(other_run, fcntl.LOCK_SH)
    try:
        with capture_logs() as lines:
            times = loading._LoadTimes(run_id="run")
            private = loading._unpacked(data, _version(data), worker.scratch, worker.settings, times)
        assert private != copy
        assert worker.unpack in private.parents
        assert worker.copies not in private.parents
        assert (times.copy_reused, _steps(times)) == (False, {"verify", "unpack"})
        assert [line["event"] for line in lines] == [DIFFERS, IN_USE]
        # The copy of the other run is not removed under it.
        assert (copy / "carried" / "data.txt").read_text().startswith("y")
        release_loaded_adapters()
        assert not private.exists()
    finally:
        os.close(other_run)


# --- Two runs at the same time -------------------------------------------------------------------------


def test_two_runs_that_use_a_file_for_the_first_time_at_once_unpack_it_once(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _archive()
    unpacked: list[Path] = []
    original = unpacked_copies.unpack

    def slow_unpack(*args: Any) -> None:  # noqa: ANN401
        unpacked.append(args[1])
        time.sleep(0.3)
        original(*args)

    monkeypatch.setattr(unpacked_copies, "unpack", slow_unpack)
    results: list[tuple[Path, bool | None]] = []
    errors: list[BaseException] = []
    start = threading.Barrier(2)

    def run() -> None:
        try:
            times = loading._LoadTimes(run_id="run")
            start.wait()
            directory = loading._unpacked(data, _version(data), worker.scratch, worker.settings, times)
            results.append((directory, times.copy_reused))
        except BaseException as error:  # noqa: BLE001 - reported by the assertion below
            errors.append(error)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert len(unpacked) == 1
    assert {directory for directory, _ in results} == {worker.copies / _version(data).sha256}
    assert sorted(reused for _, reused in results) == [False, True]


# --- The bound on the copies -------------------------------------------------------------------------


def _three_files() -> list[bytes]:
    return [_archive(**{"carried/data.txt": letter * 1000}) for letter in "abc"]


def _used_at(worker: Worker, data: bytes, moment: float) -> None:
    os.utime(worker.copies / f"{_version(data).sha256}.use", (moment, moment))


def test_unused_copies_are_removed_least_recently_used_first(worker: Worker) -> None:
    first, second, third = _three_files()
    size = expected_tree(first, DEFAULT_ARCHIVE_LIMITS).unpacked_bytes
    worker.settings = AdapterLoadSettings(
        cache_directory=None, unpack_directory=worker.unpack, copies_max_bytes=2 * size
    )
    worker.run(first)
    worker.run(second)
    _used_at(worker, second, 1000.0)
    _used_at(worker, first, 2000.0)

    worker.run(third)

    present = {entry.name for entry in worker.copies.iterdir() if unpacked_copies.COPY_NAME.fullmatch(entry.name)}
    assert present == {_version(first).sha256, _version(third).sha256}
    assert not (worker.copies / f"{_version(second).sha256}.bytes").exists()


def test_a_copy_that_a_run_uses_is_never_removed(worker: Worker) -> None:
    first, second, third = _three_files()
    size = expected_tree(first, DEFAULT_ARCHIVE_LIMITS).unpacked_bytes
    worker.settings = AdapterLoadSettings(cache_directory=None, unpack_directory=worker.unpack, copies_max_bytes=size)
    worker.run(first)
    worker.run(second)
    present = {entry.name for entry in worker.copies.iterdir() if unpacked_copies.COPY_NAME.fullmatch(entry.name)}
    assert present == {_version(second).sha256}
    in_use = loading._unpacked(second, _version(second), worker.scratch, worker.settings, loading._LoadTimes("run"))

    worker.run(third)

    present = {entry.name for entry in worker.copies.iterdir() if unpacked_copies.COPY_NAME.fullmatch(entry.name)}
    assert present == {_version(second).sha256, _version(third).sha256}
    assert in_use.is_dir()


def test_what_a_stopped_run_left_is_removed_unless_its_maker_still_works(worker: Worker) -> None:
    first, second, _ = _three_files()
    worker.run(first)
    abandoned = worker.copies / f".unpacking-{'a' * 64}-1-0000"
    (abandoned / "pkg").mkdir(parents=True)
    (abandoned / "pkg").chmod(0o555)
    removing = worker.copies / f".removing-{'b' * 64}-1-0000"
    removing.mkdir(mode=0o555)
    working = worker.copies / f".unpacking-{'c' * 64}-2-0000"
    working.mkdir()
    maker = unpacked_copies.lock(worker.copies / f"{'c' * 64}.make", exclusive=True)
    try:
        worker.run(second)
    finally:
        os.close(maker)

    assert not abandoned.exists()
    assert not removing.exists()
    assert working.exists()
    _writable(working)


def test_what_a_stopped_run_of_the_same_file_left_is_removed_when_the_copy_is_made(worker: Worker) -> None:
    """The run that makes the copy holds the lock of that checksum, so a leftover of it has no maker."""
    data = _archive()
    sha = _version(data).sha256
    worker.copies.mkdir(parents=True)
    leftovers = [worker.copies / f".unpacking-{sha}-1-0000", worker.copies / f"..unpacking-{sha}-1-0000-x1y2"]
    for leftover in leftovers:
        (leftover / "pkg").mkdir(parents=True)
        (leftover / "pkg").chmod(0o555)

    directory, times = worker.run(data)

    assert times.copy_reused is False
    assert directory.is_dir()
    assert not any(leftover.exists() for leftover in leftovers)


# --- The order of the checks -------------------------------------------------------------------------


def test_the_mount_is_checked_before_a_copy_is_verified(worker: Worker, monkeypatch: pytest.MonkeyPatch) -> None:
    data = _archive()
    worker.run(data)
    verified: list[Path] = []
    monkeypatch.setattr(unpacked_copies, "copy_mismatch", lambda directory, _expected: verified.append(directory))
    monkeypatch.setattr(loading.os, "ST_NOEXEC", 8, raising=False)
    monkeypatch.setattr(loading.os, "statvfs", lambda _path: types.SimpleNamespace(f_flag=8))

    with pytest.raises(AdapterLoadError) as refused:
        loading._unpacked(data, _version(data, "linux_x86_64"), worker.scratch, worker.settings)

    assert refused.value.code == "adapter-unpack-dir-noexec"
    assert verified == []


def test_a_copy_directory_that_cannot_be_used_does_not_refuse_the_run(worker: Worker) -> None:
    worker.unpack.mkdir()
    (worker.unpack / "copies").write_text("not a directory")
    data = _archive()

    with capture_logs() as lines:
        directory, times = worker.run(data)

    assert (times.copy_reused, _steps(times)) == (None, {"unpack"})
    assert worker.unpack in directory.parents
    assert [line["event"] for line in lines] == [
        "unpacked copy of the adapter file cannot be used; unpacking for this run only"
    ]


def test_a_fifo_in_place_of_a_file_is_refused_without_waiting_for_a_writer(tmp_path: Path) -> None:
    """A FIFO would block an open for reading until a writer comes; the check opens it without waiting."""
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    expected = ExpectedFile(size=0, crc32=0, sha256=hashlib.sha256(b"").digest())
    results: list[str | None] = []
    check = threading.Thread(target=lambda: results.append(unpacked_copies._file_mismatch(str(fifo), expected)))
    check.daemon = True

    check.start()
    check.join(timeout=5)

    assert not check.is_alive()
    assert results == ["type"]


# --- Private directories below the unpack directory ---------------------------------------------------


def test_a_private_directory_that_a_stopped_process_left_is_removed_by_the_next_run(worker: Worker) -> None:
    """A run that unpacks for itself holds a lock until its stage ends; the kernel releases it when the run is killed."""
    worker.unpack.mkdir()
    left, killed = unpacked_copies.private_directory(worker.unpack, "infrahub-sync-adapter-")
    (left / "files").mkdir()
    (left / "files" / "module.py").write_text("VALUE = 1\n")
    os.close(killed)
    alive, running = unpacked_copies.private_directory(worker.unpack, "infrahub-sync-adapter-")
    foreign = worker.unpack / "infrahub-sync-adapter-made-by-something-else"
    foreign.mkdir()
    try:
        worker.run(_archive())

        names = {entry.name for entry in worker.unpack.iterdir()}
        assert left.name not in names
        assert unpacked_copies.private_lock_path(left).name not in names
        assert {alive.name, unpacked_copies.private_lock_path(alive).name, foreign.name} <= names
    finally:
        os.close(running)


def test_a_run_that_unpacks_for_itself_leaves_nothing_after_its_stage(worker: Worker) -> None:
    data = _archive()
    copy, _ = worker.run(data)
    _change_a_byte(copy)
    other_run = os.open(worker.copies / f"{_version(data).sha256}.use", os.O_RDWR)
    fcntl.flock(other_run, fcntl.LOCK_SH)
    try:
        times = loading._LoadTimes(run_id="run")
        private = loading._unpacked(data, _version(data), worker.scratch, worker.settings, times)
        holder = private.parent
        assert holder.parent == worker.unpack
        assert unpacked_copies.private_lock_path(holder).exists()
        release_loaded_adapters()
    finally:
        os.close(other_run)

    assert sorted(entry.name for entry in worker.unpack.iterdir()) == ["copies"]


def test_a_private_directory_whose_lock_file_a_sweep_removed_first_takes_another_name(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A sweep can take the lock between the open and the lock of a new lock file, and remove the file."""
    worker.unpack.mkdir()
    original = fcntl.flock
    swept: list[str] = []

    def flock_after_a_sweep(descriptor: int, operation: int) -> None:
        if not swept:
            (lock,) = worker.unpack.glob(".infrahub-sync-adapter-*.lock")
            swept.append(lock.name)
            lock.unlink()
        original(descriptor, operation)

    monkeypatch.setattr(unpacked_copies.fcntl, "flock", flock_after_a_sweep)
    directory, descriptor = unpacked_copies.private_directory(worker.unpack, "infrahub-sync-adapter-")
    try:
        assert unpacked_copies.private_lock_path(directory).name != swept[0]
        assert unpacked_copies.private_lock_path(directory).exists()
        assert directory.is_dir()
    finally:
        os.close(descriptor)
