"""The build job in the worker (spec 031, T155; FR-062, FR-063, FR-067b, FR-074, FR-029).

A build job is taken, its source read, its libraries downloaded from a package index served by a
thread of the test over HTTPS, its adapter file built and installed through the store method of
``POST /api/adapters/install/file``. Each state of a job and each cause of contracts/http-api.md
("Build job causes") is reached here. The causes of the read of an adapter source (``adapter-git-*``,
``adapter-source-directory-not-found``) come from a fake Git reader here; the tests of the reader
(``tests/adapter_files/test_git_source.py``) prove that it raises them.
"""

from __future__ import annotations

import io
import json
import logging
import os
import shutil
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.names import ImageAdaptersError
from infrahub_sync.adapter_files.source_archive import project_files
from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting
from infrahub_sync.product_store import (
    NOT_TAKEN_CAUSE,
    WORKER_LOST_CAUSE,
    NewBuildJob,
    local_product_projection,
)
from infrahub_sync.product_store.claim_proof import ReleaseClaim, current_claim_proof, new_claim_proof, verifier
from infrahub_sync.product_store.store import SQLiteRunStore
from infrahub_sync.service import adapter_build_flow
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.adapter_build_flow import (
    BuildAccess,
    BuildEnvironment,
    BuildJobFailedError,
    ReadSource,
    build_job_parameters,
    run_build_job,
)
from infrahub_sync.service.liveness import LivenessPolicy, RunLivenessReconciler
from infrahub_sync.service.orchestration import PoolStatus, PoolWorker
from tests.adapter_files.package_index import (
    PackageIndexServer,
    TestAuthority,
    make_wheel,
    sha256_of,
    unused_address,
)
from tests.adapter_files.test_worker_build import marker_library_wheel

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from infrahub_sync.product_store import BuildJob, ProductProjection
    from infrahub_sync.service.orchestration import ServiceOrchestration

_UV = os.environ.get("INFRAHUB_SYNC_TEST_UV") or shutil.which("uv")
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
_PROVIDED = packaged_provided_libraries()
_WORKER = "6d1f6f7e-0000-4000-8000-000000000001"
_OTHER_WORKER = "6d1f6f7e-0000-4000-8000-000000000002"
_ADMIN = "account-admin"
_REASON = "the fix of the marker adapter"
_T0 = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
_BUILD_FAILED_EVENT = "infrahub_sync.adapter.build_failed"
_INSTALLED_EVENT = "infrahub_sync.adapter.installed"
needs_uv = pytest.mark.skipif(_UV is None, reason="the download step runs the program uv")


def _zip(files: Mapping[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    return buffer.getvalue()


def _marker_files(**changed: bytes | None) -> dict[str, bytes]:
    files = project_files(_MARKER_PROJECT)
    for path, content in changed.items():
        if content is None:
            files.pop(path, None)
        else:
            files[path] = content
    return files


def _declaration(**fields: object) -> bytes:
    document = json.loads((_MARKER_PROJECT / "infrahub-sync-adapter.json").read_bytes())
    document.update(fields)
    return json.dumps(document).encode()


def _lock(wheel_entry: str = "") -> bytes:
    """Return the lock of the marker project, with another ``wheels`` line or ``sdist`` line when given."""
    text = (_MARKER_PROJECT / "uv.lock").read_text(encoding="utf-8")
    if not wheel_entry:
        return text.encode()
    start = text.index("wheels = [")
    return (text[:start] + wheel_entry + "\n").encode()


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="projection")
def _projection(tmp_path: Path) -> ProductProjection:
    return local_product_projection(tmp_path.resolve())


@pytest.fixture(name="index")
def _index(authority: TestAuthority, tmp_path: Path) -> Iterator[PackageIndexServer]:
    with PackageIndexServer(authority) as server:
        server.add(marker_library_wheel(tmp_path / "wheels"))
        yield server


class _Clock:
    def __init__(self) -> None:
        self.now = _T0

    def __call__(self) -> datetime:
        return self.now


def _environment(
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    index: PackageIndexServer | None = None,
    **changes: Any,  # noqa: ANN401 - the fields of BuildEnvironment
) -> BuildEnvironment:
    address = index.address if index is not None else unused_address()
    environment = BuildEnvironment(
        projection=projection,
        worker_identity=_WORKER,
        provided=_PROVIDED,
        limits=DEFAULT_ARCHIVE_LIMITS,
        source_max_bytes=16 * 1024 * 1024,
        image_adapter_names=frozenset({"netbox"}),
        time_limit_seconds=120,
        scratch=tmp_path / "scratch",
        machine="x86_64",
        ca_bundle=authority.bundle(tmp_path / "bundle.pem"),
        setting=PackageIndexSetting(PackageIndex(address)),
        uv=_UV,
        clock=_Clock(),
    )
    return replace(environment, **changes)


def _archive_job(projection: ProductProjection, files: Mapping[str, bytes], build_job_id: str = "build-1") -> str:
    checksum = projection.put_source_archive(_zip(files))
    projection.create_build_job(
        NewBuildJob(
            build_job_id=build_job_id,
            source_kind="archive",
            reason=_REASON,
            requested_by=_ADMIN,
            archive_sha256=checksum,
        ),
        now=_T0,
    )
    return build_job_id


def _source_job(
    projection: ProductProjection,
    build_job_id: str = "build-git",
    address: str = "https://git.example/acme/adapters.git",
) -> str:
    projection.create_build_job(
        NewBuildJob(
            build_job_id=build_job_id,
            source_kind="adapter-source",
            reason=_REASON,
            requested_by=_ADMIN,
            adapter_source_name="acme",
            adapter_source_address=address,
            git_reference="v1.0.0",
            directory="marker",
        ),
        now=_T0,
    )
    return build_job_id


def _job(projection: ProductProjection, build_job_id: str) -> BuildJob:
    job = projection.read_build_job(build_job_id)
    assert job is not None
    return job


def _events(projection: ProductProjection, event_type: str) -> list[Any]:
    return [event for event in projection.audit_events() if event.event_type == event_type]


def _failed(job: BuildJob | None, cause: str) -> BuildJob:
    assert job is not None
    assert (job.state, job.cause) == ("failed", cause), job
    return job


# --- The states --------------------------------------------------------------------------------------


@needs_uv
def test_a_source_archive_is_built_installed_and_made_active(
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    index: PackageIndexServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(SQLiteRunStore, "_build_time", lambda *_: _T0)
    build_job_id = _archive_job(projection, _marker_files())
    assert _job(projection, build_job_id).state == "waiting"

    job = run_build_job(build_job_id, _environment(projection, tmp_path, authority, index))

    assert job is not None
    assert (job.state, job.cause, job.worker_identity) == ("built", None, _WORKER)
    assert (job.adapter_name, job.adapter_version) == ("marker", "1.0.0")
    assert job.started_at == _T0
    assert job.deadline_at == _T0 + timedelta(seconds=120)
    assert job.install_result is not None
    assert job.install_result["status"] == 201
    assert job.install_result["body"]["adapter"] == {"name": "marker", "version": "1.0.0", "sha256": job.sha256}
    assert job.history_id == job.install_result["body"]["history_id"]
    active = projection.read_active_version("marker")
    assert active is not None
    assert active.adapter_version == "1.0.0"
    (installed,) = _events(projection, _INSTALLED_EVENT)
    assert installed.details.build_job_id == build_job_id
    assert installed.details.source_kind == "archive"
    assert not list((tmp_path / "scratch").iterdir()), "the directory of the job is removed"


def test_a_job_that_is_not_waiting_is_not_taken(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    build_job_id = _archive_job(projection, _marker_files())
    projection.take_build_job(build_job_id, worker_identity=_OTHER_WORKER, now=_T0)

    assert run_build_job(build_job_id, _environment(projection, tmp_path, authority)) is None
    assert run_build_job("no-such-job", _environment(projection, tmp_path, authority)) is None
    assert _job(projection, build_job_id).worker_identity == _OTHER_WORKER


@needs_uv
def test_a_file_that_the_install_refuses_ends_built_with_the_refusal(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, index: PackageIndexServer
) -> None:
    files = _marker_files(**{"infrahub-sync-adapter.json": _declaration(sync_versions="<1")})
    build_job_id = _archive_job(projection, files)

    job = run_build_job(build_job_id, _environment(projection, tmp_path, authority, index))

    assert job is not None
    assert (job.state, job.history_id) == ("built", None)
    assert job.install_result is not None
    assert job.install_result["status"] == 422
    assert job.install_result["body"]["error"]["code"] == "adapter-sync-version-unsupported"
    assert projection.read_active_version("marker") is None
    (refused,) = _events(projection, "infrahub_sync.adapter.install_refused")
    assert (refused.details.cause, refused.details.build_job_id) == ("adapter-sync-version-unsupported", build_job_id)
    assert not _events(projection, _BUILD_FAILED_EVENT)


@needs_uv
def test_a_version_known_with_another_checksum_ends_built_with_the_refusal(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, index: PackageIndexServer
) -> None:
    first = run_build_job(
        _archive_job(projection, _marker_files()), _environment(projection, tmp_path, authority, index)
    )
    changed = _marker_files(
        **{"infrahub_sync_marker/adapter.py": b"class MarkerAdapter: ...\nclass MarkerModel: ...\n"}
    )

    job = run_build_job(
        _archive_job(projection, changed, "build-2"), _environment(projection, tmp_path, authority, index)
    )

    assert first is not None
    assert first.state == "built"
    assert job is not None
    assert job.install_result is not None
    assert (job.state, job.install_result["status"]) == ("built", 409)
    assert job.install_result["body"]["error"]["code"] == "adapter-version-exists"


def _builds_disabled(_job: BuildJob) -> BuildAccess:
    # What `released_build_access` raises when the Sync API answers `422 adapter-source-builds-disabled`.
    code, msg = "adapter-source-builds-disabled", "building from source is turned off"
    raise BuildJobFailedError(code, msg)


@pytest.mark.parametrize("check", [False, True], ids=["install", "check"])
def test_a_job_that_prebuilt_only_mode_refuses_ends_before_any_read(
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    check: bool,  # noqa: FBT001
) -> None:
    # The worker asks for the access values of every job, a job of a source archive and a check
    # included, so prebuilt-only mode ends it before any download (FR-068a, FR-069).
    read: list[str] = []

    def reader(job: BuildJob, _token: str | None, **_keywords: object) -> ReadSource:
        read.append(job.build_job_id)
        return ReadSource(files=_marker_files())

    build_job_id = _source_job(projection)
    if check:
        projection.create_build_job(
            NewBuildJob(
                build_job_id="build-check",
                source_kind="adapter-source",
                reason=_REASON,
                requested_by=_ADMIN,
                adapter_source_name="acme",
                adapter_source_address="https://git.example/acme/adapters.git",
                git_reference="v1.0.0",
                check=True,
            ),
            now=_T0,
        )
        build_job_id = "build-check"
    environment = _environment(projection, tmp_path, authority, access=_builds_disabled, git_reader=reader)

    job = _failed(run_build_job(build_job_id, environment), "adapter-source-builds-disabled")

    assert read == []
    assert job.sha256 is None
    assert projection.read_active_version("marker") is None


# --- The causes of the source ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changed", "cause"),
    [
        ({"README.md": b"not a member of a source"}, "adapter-source-invalid"),
        ({"uv.lock": None}, "adapter-source-lock-missing"),
        ({"uv.lock": b"not toml ["}, "adapter-source-lock-unreadable"),
        (
            {
                "uv.lock": (_MARKER_PROJECT / "uv.lock")
                .read_bytes()
                .replace(
                    b'source = { registry = "https://pypi.org/simple" }', b'source = { editable = "../marker-lib" }'
                )
            },
            "adapter-source-local-path",
        ),
        (
            {
                "pyproject.toml": (_MARKER_PROJECT / "pyproject.toml").read_bytes()
                + b'\n[tool.infrahub-sync.adapter-build]\ninstaller-arguments = ["--index-url", "https://x"]\n'
            },
            "adapter-source-installer-arguments",
        ),
        ({"infrahub_sync_marker/_speedups.so": b"\x7fELF"}, "adapter-source-compiled-code"),
        ({"infrahub-sync-adapter.json": _declaration(name="genericrestapi")}, "adapter-name-reserved"),
        ({"infrahub-sync-adapter.json": _declaration(name="netbox")}, "adapter-name-reserved"),
    ],
)
def test_a_source_that_breaks_a_rule_ends_failed_with_its_cause(
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    changed: dict[str, bytes | None],
    cause: str,
) -> None:
    build_job_id = _archive_job(projection, _marker_files(**changed))

    job = _failed(run_build_job(build_job_id, _environment(projection, tmp_path, authority)), cause)

    assert job.message is not None
    (event,) = _events(projection, _BUILD_FAILED_EVENT)
    assert (event.details.cause, event.details.build_job_id) == (cause, build_job_id)
    assert projection.read_active_version("marker") is None


def test_a_local_path_names_the_library(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    lock = (
        (_MARKER_PROJECT / "uv.lock")
        .read_bytes()
        .replace(b'source = { registry = "https://pypi.org/simple" }', b'source = { editable = "../marker-lib" }')
    )

    job = _failed(
        run_build_job(
            _archive_job(projection, _marker_files(**{"uv.lock": lock})), _environment(projection, tmp_path, authority)
        ),
        "adapter-source-local-path",
    )

    assert job.cause_library == "marker-lib"
    assert "marker-lib" in (job.message or "")


# --- The causes of the download step and of the build --------------------------------------------------


@needs_uv
@pytest.mark.parametrize(
    ("wheel_entry", "cause"),
    [
        (
            'sdist = { url = "https://files.example/marker_lib-1.0.0.tar.gz", hash = "sha256:'
            + "a" * 64
            + '", size = 1 }',
            "adapter-library-no-wheel",
        ),
        (
            'wheels = [{ url = "https://files.example/marker_lib-1.0.0-py3-none-any.whl", size = 1 }]',
            "adapter-library-no-hash",
        ),
    ],
)
def test_a_library_of_the_lock_with_no_usable_wheel_ends_failed(  # noqa: PLR0913, PLR0917 - fixtures and parameters
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    index: PackageIndexServer,
    wheel_entry: str,
    cause: str,
) -> None:
    build_job_id = _archive_job(projection, _marker_files(**{"uv.lock": _lock(wheel_entry)}))

    job = _failed(run_build_job(build_job_id, _environment(projection, tmp_path, authority, index)), cause)

    assert (job.cause_library, job.cause_library_version) == ("marker-lib", "1.0.0")


@needs_uv
def test_a_wheel_with_another_sha256_ends_failed(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    other = make_wheel(tmp_path, "marker-lib", "1.0.0", files={"marker_lib/__init__.py": b"VALUE = 2\n"})
    with PackageIndexServer(authority) as index:
        index.add(marker_library_wheel(tmp_path / "wheels"), content=other.read_bytes())
        build_job_id = _archive_job(projection, _marker_files())

        job = _failed(
            run_build_job(build_job_id, _environment(projection, tmp_path, authority, index)),
            "adapter-library-hash-mismatch",
        )

    assert (job.cause_library, job.cause_library_version) == ("marker-lib", "1.0.0")
    assert sha256_of(other) not in (job.message or "")


@needs_uv
def test_an_index_that_cannot_be_reached_ends_failed_with_its_address(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    environment = _environment(projection, tmp_path, authority)

    job = _failed(
        run_build_job(_archive_job(projection, _marker_files()), environment), "adapter-package-index-unavailable"
    )

    assert job.cause_address is not None
    assert job.cause_address.startswith("https://127.0.0.1:")
    assert job.cause_address in (job.message or "")


@needs_uv
def test_a_build_that_passes_its_time_limit_ends_failed(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, index: PackageIndexServer
) -> None:
    environment = _environment(projection, tmp_path, authority, index, time_limit_seconds=0.001)

    _failed(run_build_job(_archive_job(projection, _marker_files()), environment), "adapter-build-timeout")


def test_a_missing_source_archive_ends_failed_with_the_class_only(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    projection.create_build_job(
        NewBuildJob(
            build_job_id="build-1", source_kind="archive", reason=_REASON, requested_by=_ADMIN, archive_sha256="c" * 64
        ),
        now=_T0,
    )

    job = _failed(run_build_job("build-1", _environment(projection, tmp_path, authority)), "adapter-build-failed")

    assert job.message == "The build failed."


def test_a_scratch_directory_that_cannot_be_made_ends_the_taken_job_failed(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    # A full or read-only scratch filesystem fails after the job was taken: the job must not stay
    # `building` until its deadline ends it as a lost worker.
    scratch = tmp_path / "scratch-is-a-file"
    scratch.write_bytes(b"")
    environment = _environment(projection, tmp_path, authority, scratch=scratch)

    job = _failed(run_build_job(_archive_job(projection, _marker_files()), environment), "adapter-build-failed")

    stored = projection.read_build_job(job.build_job_id)
    assert stored is not None
    assert stored.state == "failed"


# --- The causes of an adapter source (fake reader of T162) ---------------------------------------------


def _reader(result: ReadSource | Exception) -> Callable[..., ReadSource]:
    def read(_job: BuildJob, _token: str | None, **_keywords: object) -> ReadSource:
        if isinstance(result, Exception):
            raise result
        return result

    return read


@pytest.mark.parametrize(
    "cause", ["adapter-git-unavailable", "adapter-git-reference-not-found", "adapter-source-directory-not-found"]
)
def test_a_cause_of_the_read_of_an_adapter_source_ends_failed(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, cause: str
) -> None:
    environment = _environment(projection, tmp_path, authority, git_reader=_reader(BuildJobFailedError(cause, "fake")))

    _failed(run_build_job(_source_job(projection), environment), cause)


def test_an_adapter_source_with_no_reader_ends_failed(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    _failed(
        run_build_job(_source_job(projection), _environment(projection, tmp_path, authority)), "adapter-build-failed"
    )


def test_an_unexpected_error_ends_failed_and_keeps_no_message_of_it(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, caplog: pytest.LogCaptureFixture
) -> None:
    environment = _environment(
        projection, tmp_path, authority, git_reader=_reader(RuntimeError("content-of-the-source-7f3a"))
    )

    with caplog.at_level(logging.INFO):
        job = _failed(run_build_job(_source_job(projection), environment), "adapter-build-failed")

    assert "content-of-the-source-7f3a" not in caplog.text
    assert "content-of-the-source-7f3a" not in (job.message or "")


def test_a_reserved_name_from_an_opsmill_release_tag_passes_the_rule(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    files = _marker_files(**{"infrahub-sync-adapter.json": _declaration(name="netbox")})
    environment = _environment(
        projection,
        tmp_path,
        authority,
        git_reader=_reader(ReadSource(files=files, commit="d" * 40, tag="adapter-netbox/1.0.0")),
        # The download step is not reached with an index that does not answer: the rule passed.
    )

    job = run_build_job(_source_job(projection, address="https://github.com/opsmill/infrahub-sync"), environment)

    assert job is not None
    assert job.cause != "adapter-name-reserved"
    assert job.git_commit == "d" * 40
    assert job.adapter_name == "netbox"


def test_the_access_values_reach_no_record_and_no_event(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, caplog: pytest.LogCaptureFixture
) -> None:
    password = "index-password-5b1e"  # noqa: S105 - a value of the test
    environment = _environment(
        projection,
        tmp_path,
        authority,
        setting=PackageIndexSetting(PackageIndex(unused_address(), "sync", password)),
        proxy={"HTTPS_PROXY": "http://proxy-user:proxy-password-2d7a@127.0.0.1:9", "NO_PROXY": "localhost"},
        access=lambda _job: BuildAccess(git_token="git-token-91cd"),  # noqa: S106 - a value of the test
        git_reader=_reader(ReadSource(files=_marker_files())),
    )
    secrets: list[str] = []

    with caplog.at_level(logging.DEBUG):
        job = run_build_job(_source_job(projection), environment, secrets=secrets)

    assert job is not None
    assert {password, "git-token-91cd", "proxy-password-2d7a"} <= set(secrets)
    # NO_PROXY holds host names and no credential: it is not redacted (build_network).
    assert "localhost" not in secrets
    stored = repr(projection.read_build_job(job.build_job_id)) + repr(projection.audit_events())
    for value in (password, "git-token-91cd", "proxy-password-2d7a"):
        assert value not in stored
        assert value not in caplog.text


# --- The backstops and the lost worker ------------------------------------------------------------------


class _Orchestration:
    def __init__(self, pool: PoolStatus) -> None:
        self.pool = pool

    async def pool_status(self, _work_pool_name: str, _now: datetime) -> PoolStatus:
        return self.pool


def _reconciler(projection: ProductProjection, pool: PoolStatus, now: datetime) -> RunLivenessReconciler:
    return RunLivenessReconciler(
        projection,
        cast("ServiceOrchestration", _Orchestration(pool)),
        LivenessPolicy(admission_ttl_seconds=300, stall_threshold_seconds=30.0, cadence_seconds=5.0),
        "sync",
        clock=lambda: now,
        build_waiting_limit=1800,
    )


def _pool(*workers: PoolWorker, now: datetime) -> PoolStatus:
    return PoolStatus(detail_available=True, queue_depth=0, observed_at=now, workers=workers)


async def test_a_building_job_whose_worker_left_the_pool_ends_lost(
    projection: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_job_id = _archive_job(projection, _marker_files())
    projection.take_build_job(build_job_id, worker_identity=_WORKER, time_limit_seconds=600, now=_T0)
    now = _T0 + timedelta(seconds=60)
    monkeypatch.setattr(SQLiteRunStore, "_build_time", lambda *_: now)

    await _reconciler(projection, _pool(now=now), now).reconcile_once()

    _failed(projection.read_build_job(build_job_id), WORKER_LOST_CAUSE)
    (event,) = _events(projection, _BUILD_FAILED_EVENT)
    assert event.details.cause == WORKER_LOST_CAUSE


async def test_a_building_job_past_its_deadline_ends_lost_when_the_pool_gives_no_detail(
    projection: ProductProjection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    build_job_id = _archive_job(projection, _marker_files())
    projection.take_build_job(build_job_id, worker_identity=_WORKER, time_limit_seconds=600, now=_T0)
    no_detail = PoolStatus(detail_available=False, queue_depth=None, observed_at=None)

    database_now = _T0 + timedelta(seconds=600)
    monkeypatch.setattr(SQLiteRunStore, "_build_time", lambda *_: database_now)
    # A fast API clock must not end a build before its database deadline and grace period.
    api_now = _T0 + timedelta(hours=1)
    await _reconciler(projection, no_detail, api_now).reconcile_once()
    assert _job(projection, build_job_id).state == "building"
    database_now += timedelta(seconds=30)
    await _reconciler(projection, no_detail, api_now).reconcile_once()

    _failed(projection.read_build_job(build_job_id), WORKER_LOST_CAUSE)


async def test_a_building_job_of_a_live_worker_is_left_alone(
    projection: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_job_id = _archive_job(projection, _marker_files())
    projection.take_build_job(build_job_id, worker_identity=_WORKER, time_limit_seconds=600, now=_T0)
    now = _T0 + timedelta(seconds=60)
    monkeypatch.setattr(SQLiteRunStore, "_build_time", lambda *_: now)
    worker = PoolWorker(worker_id=_WORKER, status="online", last_heartbeat=now, heartbeat_interval_seconds=30)

    await _reconciler(projection, _pool(worker, now=now), now).reconcile_once()

    assert _job(projection, build_job_id).state == "building"


async def test_a_waiting_job_that_no_worker_takes_ends_not_taken(projection: ProductProjection) -> None:
    build_job_id = _archive_job(projection, _marker_files())

    await _reconciler(projection, _pool(now=_T0), _T0 + timedelta(seconds=1799)).reconcile_once()
    assert _job(projection, build_job_id).state == "waiting"
    await _reconciler(projection, _pool(now=_T0), _T0 + timedelta(seconds=1800)).reconcile_once()

    job = _failed(projection.read_build_job(build_job_id), NOT_TAKEN_CAUSE)
    assert job.worker_identity is None


def test_a_job_that_the_reconciler_ended_as_lost_stays_lost(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority
) -> None:
    def lost_meanwhile(_job: BuildJob, _token: str | None, **_keywords: object) -> ReadSource:
        projection.end_lost_build_jobs(live_workers=(), grace_seconds=0, now=_T0 + timedelta(hours=1))
        return ReadSource(files=_marker_files())

    environment = _environment(projection, tmp_path, authority, git_reader=lost_meanwhile)

    job = run_build_job(_source_job(projection), environment)

    _failed(job, WORKER_LOST_CAUSE)


def _slow_build(clock: _Clock, seconds: int, then: Callable[[], object] | None = None) -> Callable[..., Any]:
    """Return the one build code, which takes ``seconds`` on the clock of the job, then runs ``then``."""
    real = adapter_build_flow.build_source

    def build(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        built = real(*arguments, **keywords)
        clock.now = _T0 + timedelta(seconds=seconds)
        if then is not None:
            then()
        return built

    return build


@needs_uv
def test_the_install_step_has_a_deadline_of_its_own(
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    index: PackageIndexServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A build that ends near its deadline leaves its install the whole time limit: the backstop does not end it."""
    environment = _environment(projection, tmp_path, authority, index)
    database_clock = _Clock()
    monkeypatch.setattr(SQLiteRunStore, "_build_time", lambda *_: database_clock.now)
    # The worker clock stays at the start while database time advances.
    # The build ends 200 seconds after the take: past the deadline of the build (120) and its grace (30).
    monkeypatch.setattr(adapter_build_flow, "build_source", _slow_build(database_clock, 200))
    real_install = adapter_build_flow._install
    lost_during_install: list[tuple[BuildJob, ...]] = []

    def install(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        proof = current_claim_proof()
        assert proof is not None
        claim = ReleaseClaim("build-1", _WORKER, verifier(proof))
        assert not projection.authorize_credential_release(claim)
        lost_during_install.append(
            projection.end_lost_build_jobs(live_workers=None, grace_seconds=30, now=_T0 + timedelta(seconds=200))
        )
        return real_install(*arguments, **keywords)

    monkeypatch.setattr(adapter_build_flow, "_install", install)

    job = run_build_job(_archive_job(projection, _marker_files()), environment)

    assert lost_during_install == [()]
    assert job is not None
    assert (job.state, job.deadline_at) == ("built", _T0 + timedelta(seconds=200 + 120))
    assert job.install_result is not None
    assert job.install_result["status"] == 201


@needs_uv
def test_a_job_ended_as_lost_before_its_install_installs_nothing(
    projection: ProductProjection,
    tmp_path: Path,
    authority: TestAuthority,
    index: PackageIndexServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    environment = _environment(projection, tmp_path, authority, index)
    clock = cast("_Clock", environment.clock)
    monkeypatch.setattr(SQLiteRunStore, "_build_time", lambda *_: clock.now)

    def reconcile() -> None:
        projection.end_lost_build_jobs(live_workers=None, grace_seconds=30, now=clock.now)

    monkeypatch.setattr(adapter_build_flow, "build_source", _slow_build(clock, 200, reconcile))

    job = run_build_job(_archive_job(projection, _marker_files()), environment)

    _failed(job, WORKER_LOST_CAUSE)
    assert projection.read_active_version("marker") is None
    assert projection.read_adapter_version("marker", "1.0.0") is None
    assert not _events(projection, _INSTALLED_EVENT)


# --- The flow run of a build job --------------------------------------------------------------------------


def test_the_parameters_of_a_build_job_name_the_job_only() -> None:
    assert build_job_parameters("build-1") == {"build_job_id": "build-1"}


def test_the_service_flow_runs_a_build_job_as_the_worker_of_its_flow_run(
    projection: ProductProjection, tmp_path: Path, authority: TestAuthority, monkeypatch: pytest.MonkeyPatch
) -> None:
    build_job_id = _source_job(projection)
    checked: list[tuple[str, str]] = []
    monkeypatch.setenv("PREFECT__WORKER_ID", _WORKER)
    monkeypatch.setattr(service_flow, "_run_logger", lambda: (logging.getLogger("build-flow"), False))
    monkeypatch.setattr(service_flow, "_runtime", lambda: projection)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: "11111111-1111-1111-1111-111111111111")
    monkeypatch.setattr(service_flow, "_require_current_worker_identity", lambda *args: checked.append(args))
    monkeypatch.setattr(
        adapter_build_flow,
        "worker_build_environment",
        lambda store, worker, scratch, _environ: _environment(
            store, tmp_path, authority, worker_identity=worker, scratch=scratch
        ),
    )

    result = service_flow.service_sync_run.fn(build_job_id=build_job_id)

    assert result == {"build_job_id": build_job_id, "state": "failed", "cause": "adapter-build-failed"}
    assert checked == [("11111111-1111-1111-1111-111111111111", _WORKER)]
    assert _job(projection, build_job_id).worker_identity == _WORKER


def test_unconfigured_duplicate_cannot_end_another_invocations_build(
    projection: ProductProjection, tmp_path: Path
) -> None:
    build_job_id = _source_job(projection)
    owned = projection.take_build_job(build_job_id, worker_identity=_WORKER, proof=new_claim_proof())

    delivery = adapter_build_flow.run_worker_build_job(
        build_job_id, projection, _WORKER, tmp_path, environ={"INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS": "invalid"}
    )

    assert delivery is None
    assert projection.read_build_job(build_job_id) == owned
    assert not _events(projection, _BUILD_FAILED_EVENT)


def _unreadable_image_list() -> tuple[object, ...]:
    msg = "the list of the adapter files of the image does not have its shape"
    raise ImageAdaptersError(msg)


@pytest.mark.parametrize("setting", ["build-timeout", "image-list"])
def test_a_worker_with_a_setting_that_is_not_accepted_ends_the_job_failed_with_the_cause(
    projection: ProductProjection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, setting: str
) -> None:
    build_job_id = _source_job(projection)
    monkeypatch.setenv("PREFECT__WORKER_ID", _WORKER)
    monkeypatch.setattr(service_flow, "_run_logger", lambda: (logging.getLogger("build-flow"), False))
    monkeypatch.setattr(service_flow, "_runtime", lambda: projection)
    monkeypatch.setattr(service_flow, "_prefect_flow_run_id", lambda: "11111111-1111-1111-1111-111111111111")
    monkeypatch.setattr(service_flow, "_require_current_worker_identity", lambda *_args: None)
    if setting == "build-timeout":
        monkeypatch.setenv("INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS", "abc-setting-value-6d2e")
    else:
        monkeypatch.setattr(adapter_build_flow, "image_adapter_files", _unreadable_image_list)

    with caplog.at_level(logging.INFO):
        result = service_flow.service_sync_run.fn(build_job_id=build_job_id)

    cause = "adapter-build-worker-settings-invalid"
    assert result == {"build_job_id": build_job_id, "state": "failed", "cause": cause}
    job = _job(projection, build_job_id)
    assert (job.state, job.cause, job.worker_identity) == ("failed", cause, _WORKER)
    assert job.message is not None
    assert "worker" in job.message
    (failed,) = _events(projection, _BUILD_FAILED_EVENT)
    assert failed.details.cause == cause
    # The log names the variable, never its value.
    if setting == "build-timeout":
        assert "INFRAHUB_SYNC_BUILD_TIMEOUT_SECONDS" in caplog.text
    assert "abc-setting-value-6d2e" not in caplog.text
    assert "abc-setting-value-6d2e" not in repr(job)


def test_a_flow_run_of_a_build_job_that_also_names_a_run_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_flow, "_run_logger", lambda: (logging.getLogger("build-flow"), False))

    state = service_flow.service_sync_run.fn(run_id="run-1", build_job_id="build-1")

    assert not isinstance(state, dict)
    assert state.is_failed()
