"""The release tasks of one maintained adapter and of the adapter section of a Sync release (spec 031).

`release.check-adapter-release` refuses a release of an adapter whose name is not a project of
`adapters/` or whose version is not the version of its project (FR-047, SC-009).
`release.adapter-notes-section` writes the section of the Sync release notes that names the adapter
versions of the image and the released adapter versions that the release no longer runs (decision K),
with the rule of a run (`adapter_health.version_causes`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from invoke import Context
from invoke.exceptions import Exit

from infrahub_sync.adapter_files.git_references import reference_refusal
from infrahub_sync.adapter_files.libraries import parse_provided_libraries
from tasks import adapters as adapter_tasks
from tasks import release as release_tasks
from tests.adapter_files.archives import adapter_members, dist_info, zip_bytes

PACKAGED_PROVIDED = Path(release_tasks.PROVIDED_LIBRARIES_FILE)


def _project_version(project: Path) -> str:
    match = re.search(r'^version = "([^"]+)"', (project / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
    assert match
    return match[1]


def _fake_project(projects: Path, name: str, version: str, *, declared: str | None = None) -> None:
    directory = projects / name
    directory.mkdir(parents=True)
    (directory / "pyproject.toml").write_text(
        f'[project]\nname = "infrahub-sync-{name}"\nversion = "{version}"\n', encoding="utf-8"
    )
    declaration = {"name": name, "version": declared or version}
    (directory / "infrahub-sync-adapter.json").write_text(json.dumps(declaration), encoding="utf-8")


@pytest.mark.parametrize("project", adapter_tasks.adapter_projects(), ids=lambda project: project.name)
def test_each_adapter_project_can_be_released_at_its_own_version(project: Path, tmp_path: Path) -> None:
    output = tmp_path / "github-output"
    version = _project_version(project)

    release_tasks.check_adapter_release(Context(), adapter=project.name, version=version, output=str(output))

    tag = f"adapters/{project.name}/{version}"
    assert output.read_text(encoding="utf-8") == f"tag={tag}\nprerelease=false\n"
    assert reference_refusal(tag) is None


@pytest.mark.parametrize(
    ("name", "version", "reason"),
    [
        ("unknown", "1.0.0", "is not an adapter project"),
        ("../netbox", "1.0.0", "is not an adapter project"),
        ("netbox", "9.9.9", "version is '1.0.0', not '9.9.9'"),
        ("netbox", "01.0.0", "not a canonical PEP 440 version"),
        ("netbox", "v1.0.0", "not a canonical PEP 440 version"),
        ("netbox", "1.0.0.dev1", "development part"),
        ("netbox", "1.0.0+local", "local part"),
        ("netbox", "1!1.0.0", "epoch"),
        ("netbox", "not a version", "not a valid PEP 440 version"),
    ],
)
def test_a_release_of_another_name_or_version_is_refused(
    name: str, version: str, reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_project(tmp_path, "netbox", "1.0.0")
    monkeypatch.setattr(release_tasks, "ADAPTER_PROJECTS", tmp_path)
    output = tmp_path / "github-output"

    with pytest.raises(Exit, match=re.escape(reason)):
        release_tasks.check_adapter_release(Context(), adapter=name, version=version, output=str(output))

    assert not output.exists(), "a refused release writes no tag"


def test_a_declaration_that_states_another_version_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_project(tmp_path, "netbox", "1.5.0", declared="1.4.0")
    monkeypatch.setattr(release_tasks, "ADAPTER_PROJECTS", tmp_path)

    with pytest.raises(Exit, match=re.escape("infrahub-sync-adapter.json version is '1.4.0', not '1.5.0'")):
        release_tasks.check_adapter_release(Context(), adapter="netbox", version="1.5.0")


def test_a_pre_release_of_an_adapter_is_released_as_a_pre_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_project(tmp_path, "netbox", "1.5.0rc1")
    monkeypatch.setattr(release_tasks, "ADAPTER_PROJECTS", tmp_path)
    output = tmp_path / "github-output"

    release_tasks.check_adapter_release(Context(), adapter="netbox", version="1.5.0rc1", output=str(output))

    assert output.read_text(encoding="utf-8") == "tag=adapters/netbox/1.5.0rc1\nprerelease=true\n"


# --- The adapter section of a Sync release ---------------------------------------------------------


def _provided(tmp_path: Path, sync_version: str) -> Path:
    """Write the packaged provided libraries with another Sync version, and return its path."""
    document = json.loads(PACKAGED_PROVIDED.read_text(encoding="utf-8"))
    document["sync_version"] = sync_version
    path = tmp_path / "provided_libraries.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _released_file(directory: Path, version: str, *, sync_versions: str, requires: tuple[str, ...] = ()) -> Path:
    """Write the file of one released version of `sample`, which carries one library."""
    members = adapter_members(version=version, sync_versions=sync_versions)
    members.update(dist_info("sampleclient", "1.0.0", {"sampleclient/__init__.py": ""}, requires=requires))
    path = directory / f"adapters/sample/{version}" / f"sample-{version}-py3-any.adapter.zip"
    path.parent.mkdir(parents=True)
    path.write_bytes(zip_bytes(members))
    return path


def _projects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, versions: dict[str, str]) -> Path:
    """Make `versions` the adapter projects of the checkout, and return their directory."""
    projects = tmp_path / "adapters"
    for name, version in versions.items():
        _fake_project(projects, name, version)
    monkeypatch.setattr(release_tasks, "ADAPTER_PROJECTS", projects)
    return projects


def _image_list(path: Path, versions: dict[str, str]) -> Path:
    listed = [
        {"name": name, "version": version, "sha256": f"{index:064x}"}
        for index, (name, version) in enumerate(versions.items())
    ]
    path.write_text(json.dumps({"image_adapters": listed}), encoding="utf-8")
    return path


def test_a_released_version_that_a_run_refuses_is_named_with_its_causes(tmp_path: Path) -> None:
    released = tmp_path / "released"
    _released_file(released, "1.0.0", sync_versions=">=3.0.0a1,<3.1")
    _released_file(released, "1.1.0", sync_versions=">=3.0.0a1,<4", requires=("requests<2",))
    _released_file(released, "1.2.0", sync_versions=">=3.0.0a1,<4", requires=("requests>=2", "missingclient"))
    _released_file(released, "1.3.0", sync_versions=">=3.0.0a1,<4", requires=("requests>=2",))
    provided = parse_provided_libraries(_provided(tmp_path, "3.1.0").read_bytes())

    refused = release_tasks.refused_adapter_versions(sorted(released.rglob("*.adapter.zip")), provided)

    assert refused == [
        release_tasks.RefusedAdapterVersion("sample", "1.0.0", ("adapter-sync-version-unsupported",)),
        release_tasks.RefusedAdapterVersion("sample", "1.1.0", ("adapter-library-version",)),
        release_tasks.RefusedAdapterVersion("sample", "1.2.0", ("adapter-library-missing",)),
    ]


def test_the_section_names_the_image_versions_and_the_refused_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _projects(tmp_path, monkeypatch, {"netbox": "1.3.0", "ipfabricsync": "1.0.0"})
    released = tmp_path / "released"
    _released_file(released, "1.0.0", sync_versions=">=3.0.0a1,<3.1")
    _released_file(released, "1.3.0", sync_versions=">=3.0.0a1,<4")
    amd64 = _image_list(
        tmp_path / "amd64.json", {"netbox": "1.3.0.dev0+gaaaaaaaa", "ipfabricsync": "1.0.0.dev0+g11111111"}
    )
    arm64 = _image_list(
        tmp_path / "arm64.json", {"netbox": "1.3.0.dev0+gaaaaaaaa", "ipfabricsync": "1.0.0.dev0+g22222222"}
    )
    output = tmp_path / "section.md"

    release_tasks.adapter_notes_section(
        Context(),
        image_list=[f"linux/amd64={amd64}", f"linux/arm64={arm64}"],
        released=str(released),
        output=str(output),
        provided=str(_provided(tmp_path, "3.1.0")),
    )

    section = output.read_text(encoding="utf-8")
    assert section.startswith(f"{release_tasks.ADAPTER_NOTES_HEADING}\n")
    assert (
        "- `ipfabricsync` 1.0.0.dev0+g11111111 (linux/amd64), 1.0.0.dev0+g22222222 (linux/arm64)\n"
        "- `netbox` 1.3.0.dev0+gaaaaaaaa\n"
    ) in section
    assert "- `sample` 1.0.0: `adapter-sync-version-unsupported`\n" in section
    assert "`sample` 1.3.0" not in section


def test_the_section_says_so_when_the_release_runs_every_released_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _projects(tmp_path, monkeypatch, {"netbox": "1.0.0"})
    released = tmp_path / "released"
    released.mkdir()
    image = _image_list(tmp_path / "amd64.json", {"netbox": "1.0.0.dev0+gaaaaaaaa"})
    output = tmp_path / "section.md"

    release_tasks.adapter_notes_section(
        Context(), image_list=[f"linux/amd64={image}"], released=str(released), output=str(output)
    )

    assert "This release runs every adapter version that an adapter release published." in output.read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("image_list", [[], ["no-separator"], ["=path"], ["linux/amd64="]])
def test_the_section_needs_an_image_list_for_a_named_processor_type(image_list: list[str], tmp_path: Path) -> None:
    with pytest.raises(Exit, match="image"):
        release_tasks.adapter_notes_section(
            Context(), image_list=image_list, released=str(tmp_path), output=str(tmp_path / "section.md")
        )


@pytest.mark.parametrize(
    ("listed", "reason"),
    [
        (
            {"netbox": "1.2.0.dev0+gaaaaaaaa"},
            "states netbox 1.2.0.dev0+gaaaaaaaa, which is not a build of version 1.3.0",
        ),
        ({"netbox": "1.3.0"}, "states netbox 1.3.0, which is not a build of version 1.3.0"),
        ({"netbox": "1.3.0.dev0+g"}, "states netbox 1.3.0.dev0+g, which is not a build of version 1.3.0"),
        ({}, "names [], and adapters/ holds ['netbox']"),
        (
            {"netbox": "1.3.0.dev0+gaaaaaaaa", "other": "1.0.0.dev0+gbbbbbbbb"},
            "names ['netbox', 'other'], and adapters/ holds ['netbox']",
        ),
    ],
    ids=["other-version", "release-version", "no-checksum", "missing-adapter", "other-adapter"],
)
def test_a_list_that_is_not_the_build_of_the_adapter_projects_is_refused(
    listed: dict[str, str], reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lists come from the image of this release: another set or version is the image of another release."""
    _projects(tmp_path, monkeypatch, {"netbox": "1.3.0"})
    image = _image_list(tmp_path / "arm64.json", listed)
    output = tmp_path / "section.md"

    with pytest.raises(Exit, match=re.escape(reason)):
        release_tasks.adapter_notes_section(
            Context(), image_list=[f"linux/arm64={image}"], released=str(tmp_path), output=str(output)
        )

    assert not output.exists()


def test_the_lists_of_an_image_built_from_the_adapter_projects_are_accepted(tmp_path: Path) -> None:
    versions = {
        project.name: f"{_project_version(project)}{release_tasks.IMAGE_VERSION_MARK}{index:08x}"
        for index, project in enumerate(adapter_tasks.adapter_projects())
    }
    lists = {
        "linux/amd64": _image_list(tmp_path / "amd64.json", versions),
        "linux/arm64": _image_list(tmp_path / "arm64.json", versions),
    }

    assert release_tasks.image_list_refusal(lists, release_tasks.ADAPTER_PROJECTS) is None
