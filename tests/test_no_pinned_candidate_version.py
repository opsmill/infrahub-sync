"""No user guide names one private candidate by version or name.

Each new candidate would otherwise make every page naming the previous one wrong until
someone edited all of them. `develop/` and `release-notes/` are a historical and internal
record, not a user guide, and are excluded by name below. `container-image.mdx` documents
PEP 440 version-string parsing with literal example versions that are not a candidate
reference; only those documented examples are allowed there, so a real candidate pin
anywhere else on that page still fails.

The range of Sync versions that every maintained adapter project requires
(`infrahub-sync>=3.0.0a1,<4`) is a lower bound, not a candidate reference: it does not go
stale at the next candidate. Pages that show it in an example are allowed that exact
specifier only, and only while the declarations of the maintained adapters that the tests hold
(`tests/fixtures/maintained_adapters/`, copied from `opsmill/infrahub-sync-adapters`) state it; a
bare candidate version
next to it still fails.

A page may still legitimately name a specific commit sha, for example to pin a copy
procedure to a known-good revision of a file that ships before its own release; that is
a deliberate reproducibility pin, not the stale "Candidate 4" style reference this test
guards against, so this test does not flag commit shas.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_ROOT = REPO_ROOT / "docs" / "docs"
EXCLUDED_DIRS = (DOCS_ROOT / "release-notes", DOCS_ROOT / "development")
GUIDE_SUFFIXES = frozenset({".mdx", ".md"})

CANDIDATE_VERSION = re.compile(
    r"""(?<![A-Za-z0-9.])
    v?\d+\.\d+\.\d+                # major.minor.patch, optional leading v
    [-.]?                          # optional separator before the pre-release segment
    (?:a|b|rc|alpha|beta|candidate)
    \d+                            # pre-release number
    (?![A-Za-z0-9])""",
    re.IGNORECASE | re.VERBOSE,
)
CANDIDATE_NUMBER = re.compile(r"\bCandidate\s+\d+\b", re.IGNORECASE)

# Literal PEP 440 parsing examples in container-image.mdx, not a candidate reference.
CONTAINER_IMAGE_DOC = DOCS_ROOT / "deploy" / "install" / "container-image.mdx"
CONTAINER_IMAGE_ALLOWED_VERSIONS = ("3.0.0-a1", "3.0.0alpha1", "v3.0.0a1", "3.0.0a1")

# The range of Sync versions that the maintained adapter projects require, shown in examples.
MAINTAINED_DECLARATIONS = REPO_ROOT / "tests" / "fixtures" / "maintained_adapters"
ADAPTER_SYNC_RANGE = ">=3.0.0a1,<4"
_ADAPTER_SYNC_RANGE_TEXT = re.compile(re.escape(ADAPTER_SYNC_RANGE) + r"(?![\d.,])")


def guide_pages() -> list[Path]:
    """Every user-facing docs page, not excluded above."""
    return sorted(
        path
        for path in DOCS_ROOT.rglob("*")
        if path.suffix in GUIDE_SUFFIXES and not any(excluded in path.parents for excluded in EXCLUDED_DIRS)
    )


def _text_to_check(page: Path) -> str:
    """The page text, with container-image.mdx's parsing examples and the adapter range masked out."""
    return _mask_allowed(page.read_text(encoding="utf-8"), page)


def _mask_allowed(text: str, page: Path) -> str:
    """Mask the adapter projects' range of Sync versions, and container-image.mdx's parsing examples."""
    text = _ADAPTER_SYNC_RANGE_TEXT.sub("x" * len(ADAPTER_SYNC_RANGE), text)
    if page == CONTAINER_IMAGE_DOC:
        for allowed in CONTAINER_IMAGE_ALLOWED_VERSIONS:
            pattern = re.compile(r"\b" + re.escape(allowed) + r"\b")
            text = pattern.sub("x" * len(allowed), text)
    return text


@pytest.mark.parametrize("page", guide_pages(), ids=lambda page: str(page.relative_to(REPO_ROOT)))
def test_no_guide_page_names_a_pinned_candidate(page: Path) -> None:
    """A page naming one candidate's version or number goes stale at the next candidate."""
    text = _text_to_check(page)

    version_match = CANDIDATE_VERSION.search(text)
    assert version_match is None, f"{page.relative_to(REPO_ROOT)} names a candidate version: {version_match.group(0)!r}"

    number_match = CANDIDATE_NUMBER.search(text)
    assert number_match is None, f"{page.relative_to(REPO_ROOT)} names a candidate number: {number_match.group(0)!r}"


@pytest.mark.parametrize(
    "text",
    [
        "infrahub_sync_compose_3.0.0a4/",
        "image_3.0.0a4.tar",
        "3.0.0a4_linux",
    ],
)
def test_candidate_version_regex_catches_underscore_adjacent_versions(text: str) -> None:
    """A version pin next to an underscore, not just a hyphen or space, is still a pin."""
    assert CANDIDATE_VERSION.search(text) is not None, f"{text!r} should match CANDIDATE_VERSION"


def test_the_allowed_range_is_the_range_of_every_maintained_adapter() -> None:
    """The allowance ends when the maintained adapters change their range of Sync versions."""
    ranges = {
        json.loads(path.read_text(encoding="utf-8"))["sync_versions"]
        for path in sorted(MAINTAINED_DECLARATIONS.glob("*/infrahub-sync-adapter.json"))
    }

    assert ranges == {ADAPTER_SYNC_RANGE}


@pytest.mark.parametrize(
    ("text", "names_a_candidate"),
    [
        pytest.param('"infrahub-sync>=3.0.0a1,<4",', False, id="the-range-of-the-adapter-projects"),
        pytest.param('"sync_versions": ">=3.0.0a1,<4"', False, id="the-same-range-in-a-declaration"),
        pytest.param("a range that starts at `3.0.0a1`", True, id="a-bare-candidate"),
        pytest.param('"infrahub-sync==3.0.0a1"', True, id="a-pinned-candidate"),
        pytest.param('"infrahub-sync>=3.0.0a1,<4.1"', True, id="another-upper-bound"),
        pytest.param("such as `3.0.0a6`", True, id="another-candidate"),
    ],
)
def test_only_the_exact_range_of_the_adapter_projects_is_allowed(text: str, names_a_candidate: bool) -> None:  # noqa: FBT001
    masked = _mask_allowed(text, DOCS_ROOT / "adapters" / "authoring-adapters.mdx")

    assert (CANDIDATE_VERSION.search(masked) is not None) is names_a_candidate
