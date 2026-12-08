"""Version floors the image and its lock hold so known fixed findings stay fixed.

No build step scans the image any more: Harbor scans what is pushed, after it is
published (ADR 15). Each floor below is the first release carrying the fix for a
finding a scan reported against this image. A lock refresh that drops under one
of them would ship that finding again, so it fails here, before anything is
published, where the reason is legible.
"""

from __future__ import annotations

import re

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version

from tests.image.conftest import REPO_ROOT, RUNTIME_PROGRAMS, external_image_references

DOCKERFILE = REPO_ROOT / "development" / "Dockerfile"
PYPROJECT = REPO_ROOT / "pyproject.toml"
LOCK = REPO_ROOT / "uv.lock"

# The readable tag and the interpreter series the runtime is built on. The digest
# beside the tag is what the build actually resolves; the tag is checked because a
# digest alone tells a reader nothing about which Python they are running.
RUNTIME_BASE_TAG = "python:3.13-slim-bookworm"
RUNTIME_PYTHON_FLOOR = Version("3.13.14")
PCRE2_SECURITY_RELEASE = "10.42-1+deb12u2"
OPENSSL_SECURITY_RELEASE = "3.0.22-1~deb12u2"
PERL_BASE_SECURITY_RELEASE = "5.36.0-7+deb12u4"

PYARROW_FIX = Version("23.0.1")

# Where each package has to land. The floor is the first release carrying the fix.
# A cap appears only where clearing the finding does not require crossing a major,
# because the correction is meant to be the smallest dependency change that works.
FIX_RANGES = {
    "cryptography": SpecifierSet(">=50.0.0"),
    "dulwich": SpecifierSet(">=1.2.5"),
    "fsspec": SpecifierSet(">=2026.6.0"),
    "pyarrow": SpecifierSet(">=23.0.1,<24"),
    "ujson": SpecifierSet(">=5.12.1,<6"),
    "urllib3": SpecifierSet(">=2.7.0"),
}

# Releases the declared PyArrow constraint has to refuse: the three that predate
# the fix, and the next major. 23.0.0 is the one worth naming — it is inside the
# series that carries the fix but before the patch that does.
PYARROW_EXCLUDED = (Version("21.0.0"), Version("22.0.0"), Version("23.0.0"), Version("24.0.0"))


def locked_version(package: str) -> Version:
    """Return the version `uv.lock` resolves for one package."""
    found = re.search(
        rf'^name = "{re.escape(package)}"\nversion = "([^"]+)"', LOCK.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert found is not None, f"{package} is absent from {LOCK}"
    return Version(found.group(1))


def declared_requirement(package: str) -> Requirement:
    """Return the project's own declared constraint for one dependency."""
    text = PYPROJECT.read_text(encoding="utf-8")
    found = re.search(rf'"\s*({re.escape(package)}[^"]*)"', text)
    assert found is not None, f"{package} is not declared in {PYPROJECT}"
    return Requirement(found.group(1))


def test_the_runtime_base_names_the_supported_python_series() -> None:
    """A digest alone hides which interpreter ships; the tag beside it is the label."""
    base = external_image_references(DOCKERFILE.read_text(encoding="utf-8"))[0]

    assert base.startswith(f"{RUNTIME_BASE_TAG}@sha256:"), base


def base_stage_install_step() -> str:
    """Return the base stage's `apt-get install` step, so a pin is only accepted there."""
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    base_stage = dockerfile.split("FROM base AS build", 1)[0]
    found = re.search(r"apt-get install.*?(?=\n\n)", base_stage, re.DOTALL)
    assert found is not None, f"no apt-get install step in the base stage of {DOCKERFILE}"
    return found.group(0)


def test_the_runtime_installs_the_pcre2_security_release() -> None:
    """The pinned base predates CVE-2026-86145's Debian security update."""
    assert f"libpcre2-8-0={PCRE2_SECURITY_RELEASE}" in base_stage_install_step()


@pytest.mark.parametrize("package", ["libssl3", "openssl"])
def test_the_runtime_installs_the_openssl_security_release(package: str) -> None:
    """The pinned base predates the Debian security update for CVE-2026-75803 and three related findings."""
    assert f"{package}={OPENSSL_SECURITY_RELEASE}" in base_stage_install_step()


def test_the_runtime_installs_the_perl_base_security_release() -> None:
    """The pinned base predates the Debian security update for ten perl-base findings."""
    assert f"perl-base={PERL_BASE_SECURITY_RELEASE}" in base_stage_install_step()


@pytest.mark.parametrize(("package", "accepted"), sorted(FIX_RANGES.items()))
def test_every_package_carrying_a_known_fix_is_locked_in_its_accepted_range(
    package: str, accepted: SpecifierSet
) -> None:
    locked = locked_version(package)

    assert locked in accepted, f"{package} {locked} is outside the accepted range {accepted}"


def test_the_project_accepts_the_pyarrow_release_that_carries_its_fix() -> None:
    """The lock records one resolution; the declared constraint governs every other."""
    assert PYARROW_FIX in declared_requirement("pyarrow").specifier


@pytest.mark.parametrize("excluded", PYARROW_EXCLUDED, ids=str)
def test_the_project_cannot_resolve_a_pyarrow_release_without_its_fix(excluded: Version) -> None:
    assert excluded not in declared_requirement("pyarrow").specifier, f"pyarrow {excluded} still resolves"


@pytest.mark.parametrize("series", ["3.11", "3.12", "3.13"])
def test_the_project_still_supports_every_python_it_claims(series: str) -> None:
    """Raising a dependency floor must not quietly narrow the interpreters supported."""
    text = PYPROJECT.read_text(encoding="utf-8")

    assert 'requires-python = ">=3.11,<3.14"' in text
    assert f'"Programming Language :: Python :: {series}"' in text


def test_the_project_no_longer_claims_python_310() -> None:
    """Python 3.10 support ended with 3.0; the classifiers must not claim it."""
    assert '"Programming Language :: Python :: 3.10"' not in PYPROJECT.read_text(encoding="utf-8")


def runtime_stage() -> str:
    """Return the text of the runtime stage of the Dockerfile."""
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    found = re.search(r"^FROM base AS runtime$.*", dockerfile, re.MULTILINE | re.DOTALL)
    assert found is not None, f"no runtime stage in {DOCKERFILE}"
    return found.group(0)


def test_the_runtime_stage_installs_git_at_its_fixed_debian_release() -> None:
    """FR-079: `git` is installed by an exact Debian release of the version that the image test expects."""
    pins = re.findall(r"\bgit=(\S+)", runtime_stage())

    assert len(pins) == 1, pins
    assert pins[0].startswith(f"1:{RUNTIME_PROGRAMS['git']}-"), pins


def test_the_runtime_stage_copies_uv_from_the_stage_pinned_by_digest() -> None:
    """FR-079: `uv` comes from one stage whose image names the version that the image test expects."""
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    stage = re.search(r"^FROM (ghcr\.io/astral-sh/uv:(\S+)@sha256:[0-9a-f]{64}) AS uv$", dockerfile, re.MULTILINE)

    assert stage is not None, f"no `uv` stage pinned by digest in {DOCKERFILE}"
    assert stage.group(2) == RUNTIME_PROGRAMS["uv"], stage.group(1)
    assert "COPY --from=uv /uv /usr/local/bin/uv" in runtime_stage()


def test_every_external_image_the_dockerfile_reads_is_pinned_by_digest() -> None:
    """A tag can be re-pointed; only a digest names one artifact for good.

    That covers the `uv` binary copied in with `COPY --from=`, not only the bases.
    """
    references = external_image_references(DOCKERFILE.read_text(encoding="utf-8"))

    assert any(reference.startswith("ghcr.io/astral-sh/uv:") for reference in references), references
    unpinned = [reference for reference in references if not re.search(r"@sha256:[0-9a-f]{64}$", reference)]
    assert not unpinned, f"these images are not pinned by digest: {unpinned}"


def test_the_install_is_frozen_against_the_committed_lock() -> None:
    """A resolve at build time would ship dependencies no lock ever recorded."""
    installs = re.findall(r"\buv sync\b[^\n]*", DOCKERFILE.read_text(encoding="utf-8"))

    assert installs, f"{DOCKERFILE} runs no `uv sync`"
    assert all("--frozen" in install for install in installs), installs
