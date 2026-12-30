"""The deployment page reaches readers, and what it shows resolves against the product.

None of these links is covered by the documentation build: Docusaurus only warns
about a broken Markdown link, and a page listed nowhere still builds cleanly
while nobody can find it. The rest is the part of the operator contract that a
copy-and-paste would break: the CLI calls an operator makes against the deployment,
and the Python client example.
"""

from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path
from typing import Any, get_type_hints

import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from infrahub_sync.client import SyncClient
from tests.compose.conftest import REPO_ROOT

DOCS = REPO_ROOT / "docs" / "docs"
# The Compose procedures are on the pages of the task they belong to, not on a page of their own.
DOCUMENT_IDS = (
    "deploy/install/configure",
    "deploy/install/adapters",
    "deploy/install/private-ca",
    "deploy/install/container-image",
    "deploy/install/platforms-and-limits",
    "deploy/maintain/upgrade",
    "deploy/maintain/v2-to-v3",
    "deploy/observe/health",
    "deploy/observe/logs",
    "deploy/install/install",
    "get-started/first-sync",
    "history-and-recovery/recover",
    "plan-and-apply/create-review-apply",
    "introduction/web-interface",
    "mapping/prepare-the-schema",
    "reference/service-settings",
    "development-stack",
)
PAGES = [DOCS / f"{document_id}.mdx" for document_id in DOCUMENT_IDS]
INSTALL_PAGE = DOCS / "deploy" / "install" / "install.mdx"
CONFIGURE_PAGE = DOCS / "deploy" / "install" / "configure.mdx"
TROUBLESHOOTING = REPO_ROOT / "docs" / "docs" / "deploy" / "troubleshoot.mdx"
SIDEBAR = REPO_ROOT / "docs" / "sidebars.ts"
API_REFERENCE = REPO_ROOT / "docs" / "docs" / "reference" / "sync-http-api.mdx"
COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"

# How every CLI call of the operator sequence is run against the deployment: the plain
# CLI, pointed at the published Sync API port. The `cli` service is an alternative.
CLI_PREFIX = "infrahub-sync "
# The Compose service that runs the same CLI in a container.
CLI_SERVICE_PREFIX = "docker compose run --rm --no-deps -T"
# The opt-in suite, as the page tells a contributor to run it.
COMPOSE_SUITE_COMMAND = (
    "INFRAHUB_SYNC_DOCKER_IMAGE=infrahub-sync VERSION=compose-test uv run pytest -m compose tests/compose"
)

# The CLI calls of the reviewed-run procedure, as an operator passes them to
# `infrahub-sync`. Each has to be a call the shipped CLI has.
CLI_CALLS = (
    "configs list",
    "configs register sync-configuration.yml --reason 'register my configuration'",
    "configs show CONFIG_ID",
    "configs versions CONFIG_ID",
    "configs validate CONFIG_ID 1",
    "plan --config-id CONFIG_ID --version 1 --branch BRANCH_NAME --reason 'review initial sync'",
    "runs plan RUN_ID --detail",
    "apply RUN_ID --expected-checksum CHECKSUM --branch BRANCH_NAME --reason 'apply reviewed initial sync'",
    "runs show RUN_ID",
    "runs results RUN_ID",
    "plan --config-id CONFIG_ID --version 1 --branch BRANCH_NAME --reason 'verify unchanged source'",
    "configs version CONFIG_ID edited-sync-configuration.yml --reason 'register edited configuration'",
)


def python_example_text() -> str:
    """Return the Python blocks of the section that shows the client calls of the reviewed-run procedure."""
    text = (DOCS / "plan-and-apply" / "create-review-apply.mdx").read_text(encoding="utf-8")
    start = text.index("\n### Over HTTP or from Python")
    following = re.search(r"\n#{2,3} ", text[start + 1 :])
    end = start + 1 + following.start() if following else len(text)
    return "\n\n".join(python_blocks(text[start:end]))


def page() -> str:
    """Return the text of every page that holds a Compose procedure."""
    return "\n".join(path.read_text(encoding="utf-8") for path in PAGES)


def sync_sidebar() -> str:
    """Return the text of the `syncSidebar` array alone.

    Scoping matters: the document id appearing anywhere else in the file would
    satisfy a whole-file search while the rendered navigation still omits it.
    """
    text = SIDEBAR.read_text(encoding="utf-8")
    start = text.index("[", text.index("syncSidebar:"))
    depth = 0
    for offset in range(start, len(text)):
        if text[offset] == "[":
            depth += 1
        elif text[offset] == "]":
            depth -= 1
            if depth == 0:
                return text[start : offset + 1]
    msg = f"syncSidebar in {SIDEBAR} is not a closed array"
    raise AssertionError(msg)


@pytest.mark.parametrize("path", PAGES, ids=lambda path: path.name)
def test_the_documented_page_paths_are_the_ones_the_tests_read(path: Path) -> None:
    """Guards every check below against silently reading a missing file."""
    assert path.is_file(), path


@pytest.mark.parametrize("document_id", DOCUMENT_IDS)
def test_the_page_is_listed_in_the_docs_sidebar(document_id: str) -> None:
    """Docusaurus renders no navigation entry for a page the sidebar omits."""
    assert f"'{document_id}'" in sync_sidebar()


@pytest.mark.parametrize("call", CLI_CALLS)
def test_every_documented_cli_call_names_commands_the_cli_has(call: str) -> None:
    """A documented call the CLI refuses is a procedure that stops at that step.

    Resolved against the real Typer application, so a renamed command or a
    dropped option fails here rather than during an operator's first run.
    """
    from infrahub_sync.cli import app

    result = CliRunner().invoke(app, [*shlex.split(call), "--help"], env={"NO_COLOR": "1", "COLUMNS": "200"})

    assert result.exit_code == 0, f"{call}: {result.output}"


def test_the_api_reference_lists_no_configuration_directory_setting() -> None:
    """A worker reads declared configuration from PostgreSQL and no directory setting.

    Listed as a worker setting, the reference would tell every deployed worker to
    mount a directory nothing opens — which is the shared filesystem this
    topology exists to remove.
    """
    rows = [
        line
        for line in API_REFERENCE.read_text(encoding="utf-8").splitlines()
        if line.startswith("| `INFRAHUB_SYNC_CONFIG_DIRECTORY` |")
    ]

    assert rows == []


# ---------------------------------------------------------------------------
# The Python example resolves against the real client
# ---------------------------------------------------------------------------


def python_blocks(text: str) -> list[str]:
    """Return every fenced ```python block on the page."""
    blocks: list[str] = []
    collecting: list[str] | None = None
    for line in text.splitlines():
        if line.strip() == "```python":
            collecting = []
        elif line.strip() == "```" and collecting is not None:
            blocks.append("\n".join(collecting))
            collecting = None
        elif collecting is not None:
            collecting.append(line)
    return blocks


def client_chains(source: str) -> list[tuple[tuple[str, bool], ...]]:
    """Return every attribute chain the example takes from a `SyncClient` binding.

    Each step is the attribute name and whether the example calls it, because
    `get_health` and `get_health()` resolve to different things.
    """
    tree = ast.parse(source)
    bound = {
        item.optional_vars.id
        for statement in ast.walk(tree)
        if isinstance(statement, ast.With)
        for item in statement.items
        if isinstance(item.context_expr, ast.Call)
        and isinstance(item.context_expr.func, ast.Name)
        and item.context_expr.func.id == "SyncClient"
        and isinstance(item.optional_vars, ast.Name)
    }
    chains: list[tuple[tuple[str, bool], ...]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        steps: list[tuple[str, bool]] = []
        current: ast.expr = node
        while isinstance(current, (ast.Attribute, ast.Call)):
            if isinstance(current, ast.Call):
                if not isinstance(current.func, ast.Attribute):
                    break
                current = current.func
                steps.append((current.attr, True))
            else:
                steps.append((current.attr, False))
            current = current.value
        if isinstance(current, ast.Name) and current.id in bound:
            chains.append(tuple(reversed(steps)))

    # Walking the tree yields every prefix of a chain as its own node, so only the
    # longest one of each is kept. Prefixes are compared by name: the same
    # attribute appears once called and once not.
    def names(chain: tuple[tuple[str, bool], ...]) -> tuple[str, ...]:
        return tuple(name for name, _called in chain)

    return [
        chain
        for chain in chains
        if not any(names(other)[: len(chain)] == names(chain) and len(other) > len(chain) for other in chains)
    ]


def resolve_step(owner: Any, name: str, *, called: bool) -> Any:  # noqa: ANN401 -- it walks real annotations
    """Return what one documented step resolves to, or fail naming what broke."""
    if isinstance(owner, type) and issubclass(owner, BaseModel):
        assert name in owner.model_fields, f"{owner.__name__} has no field {name!r}"
        return owner.model_fields[name].annotation
    member = getattr(owner, name, None)
    assert member is not None, f"{owner.__name__} has no attribute {name!r}"
    if not called:
        return member
    return get_type_hints(member)["return"]


@pytest.mark.parametrize("chain", client_chains(python_example_text()), ids=str)
def test_every_documented_client_chain_resolves_against_the_real_client(chain: tuple[tuple[str, bool], ...]) -> None:
    """A method or field the page names has to be one the client actually has.

    Checking that the page merely mentions `SyncClient` would pass for an example
    calling a method nobody wrote. This walks the chain the reader would type,
    one link at a time, against the real class and the real resource models.
    """
    resolved: Any = SyncClient
    for name, called in chain:
        resolved = resolve_step(resolved, name, called=called)


def test_the_page_takes_at_least_one_chain_from_the_client() -> None:
    """Guards the parametrised check above against silently covering nothing."""
    assert client_chains(python_example_text()) != []


# ---------------------------------------------------------------------------
# The single-file deployment the page documents is the one the repository ships
# ---------------------------------------------------------------------------


def section(text: str, heading: str) -> str:
    """Return the body of one `##` or `###` section, up to the next heading of the same or a higher level."""
    found = re.search(rf"\n(#{{2,3}}) {re.escape(heading)}", text)
    assert found, heading
    start = found.start()
    level = len(found.group(1))
    end = re.compile(rf"\n#{{2,{level}}} ").search(text, start + 1)
    return text[start : end.start() if end else len(text)]


def shell_lines(text: str) -> list[str]:
    """Return every line of the page's ```bash and ```sh blocks, stripped."""
    lines: list[str] = []
    collecting = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in {"```bash", "```sh"}:
            collecting = True
        elif stripped == "```":
            collecting = False
        elif collecting:
            lines.append(stripped)
    return lines


def compose_variables() -> set[str]:
    """Return every variable `docker-compose.yml` interpolates."""
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", COMPOSE_FILE.read_text(encoding="utf-8")))


def required_compose_variables() -> set[str]:
    """Return every variable `docker-compose.yml` guards with `:?`, so refuses to default."""
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]*):\?", COMPOSE_FILE.read_text(encoding="utf-8")))


# The credentials of the accounts and of stored credentials: each has a fixed, public default
# in the file, so a trial starts with no `.env`, and an operator replaces each one.
ACCOUNT_CREDENTIALS = (
    "INFRAHUB_SYNC_ADMIN_ACCOUNT_PASSWORD",
    "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN",
    "INFRAHUB_SYNC_API_TOKEN",
    "INFRAHUB_SYNC_ENCRYPTION_KEY",
    "INFRAHUB_SYNC_WORKER_TOKEN",
)


def test_the_compose_file_requires_no_variable() -> None:
    """A trial starts with `docker compose up` alone, so no variable stops Compose when unset."""
    assert required_compose_variables() == set(), required_compose_variables()


# The credentials the file's own services use between themselves, each with a
# fixed default in the file.
INTERNAL_CREDENTIALS = (
    "INFRAHUB_SYNC_POSTGRES_ADMIN_PASSWORD",
    "INFRAHUB_SYNC_PRODUCT_PASSWORD",
    "INFRAHUB_SYNC_PREFECT_PASSWORD",
    "INFRAHUB_SYNC_PREFECT_AUTH_STRING",
    "INFRAHUB_SYNC_S3_ACCESS_KEY",
    "INFRAHUB_SYNC_S3_SECRET_KEY",
)


@pytest.mark.parametrize("variable", INTERNAL_CREDENTIALS + ACCOUNT_CREDENTIALS)
def test_the_page_states_the_default_of_every_defaulted_credential(variable: str) -> None:
    """An operator replaces a default only if the page says it exists and what it is."""
    defaults = set(re.findall(r"\$\{" + variable + r":-([^}]+)\}", COMPOSE_FILE.read_text(encoding="utf-8")))
    rows = [line for line in section(page(), "The `.env` file").splitlines() if line.startswith(f"| `{variable}` |")]

    assert len(defaults) == 1, f"{variable} has no single default in the file: {sorted(defaults)}"
    assert rows, f"{variable} has no row on the page"
    assert f"`{defaults.pop()}`" in rows[0], f"the page does not state the default of {variable}"


def test_the_page_runs_the_whole_operator_sequence_in_order_through_the_cli() -> None:
    """The reviewed-run procedure is the `CLI_CALLS` sequence, each run as `infrahub-sync`.

    A step written for the removed wrapper, or out of order, is a procedure an operator
    cannot copy.
    """
    calls = [
        line.removeprefix(CLI_PREFIX)
        for line in shell_lines(section(page(), "Run the steps from a Compose deployment"))
        if line.startswith(CLI_PREFIX)
    ]

    remaining = iter(calls)
    missing = [call for call in CLI_CALLS if not any(found == call for found in remaining)]
    assert missing == [], missing


def test_no_documented_shell_line_calls_the_removed_wrapper() -> None:
    """No shell line on the page still calls the removed wrapper."""
    assert [line for line in shell_lines(page()) if "infrahub-sync-compose" in line] == []


def test_the_page_still_names_the_cli_service() -> None:
    """The plain CLI is the default, and the page still shows how to run it in a container."""
    assert any(
        line.startswith(f"{CLI_SERVICE_PREFIX} cli ")
        for line in shell_lines(section(page(), "Run the CLI from the Compose deployment"))
    )


@pytest.mark.parametrize("variable", ACCOUNT_CREDENTIALS)
def test_the_example_env_sets_every_account_credential(variable: str) -> None:
    """A copied example missing one credential keeps the public default of the file."""
    example = section(page(), "The `.env` file")

    assert f"\n{variable}=" in example, variable


def env_generators() -> list[tuple[str, str]]:
    """Return every documented script that writes `.env`, with the page it is on."""
    pattern = re.compile(
        r'^env_file=\$\(mktemp \.env\.XXXXXX\)\ncat > "\$env_file" <<EOF\n(.*?)^EOF\nmv -f "\$env_file" \.env$',
        re.MULTILINE | re.DOTALL,
    )
    return [
        (path.name, match.group(1))
        for path in (CONFIGURE_PAGE, INSTALL_PAGE)
        for match in pattern.finditer(path.read_text(encoding="utf-8"))
    ]


def test_each_page_generates_env_through_a_private_file() -> None:
    """`umask` does not tighten an existing `.env`; a new 0600 file renamed over it does.

    The file is created by `mktemp`, which makes it private, immediately before it is written.
    """
    pages = sorted(name for name, _script in env_generators())

    assert pages == [CONFIGURE_PAGE.name]
    for path in (CONFIGURE_PAGE, INSTALL_PAGE):
        assert "cat > .env" not in path.read_text(encoding="utf-8"), path.name


@pytest.mark.parametrize("variable", ACCOUNT_CREDENTIALS)
def test_every_env_generator_sets_every_account_credential(variable: str) -> None:
    """A generated `.env` missing one credential leaves the public default of the file in place."""
    generators = env_generators()
    assert generators, "no `.env` generator found on either page"
    missing = [name for name, script in generators if f"\n{variable}=" not in f"\n{script}"]

    assert missing == [], f"{variable} is not generated on {missing}"


@pytest.mark.parametrize("variable", sorted(compose_variables()))
def test_the_page_documents_every_variable_the_compose_file_reads(variable: str) -> None:
    """A setting the file reads but the page never names is one an operator cannot find."""
    assert f"`{variable}`" in page() or f"\n{variable}=" in page(), variable


def test_the_install_page_warns_that_the_default_credentials_are_public() -> None:
    """The deployment starts on public values, so the page that starts it says to replace them, and where."""
    install = INSTALL_PAGE.read_text(encoding="utf-8")
    warning = re.search(
        r"^:::warning[^\n]*\n(.*?)^:::$", section(install, "Start the deployment"), re.MULTILINE | re.DOTALL
    )

    assert warning, "the section that starts the deployment has no warning"
    assert "public" in warning.group(1)
    assert "./configure.mdx" in warning.group(1)
    assert "Set the three required values" not in install


def test_the_page_names_the_two_files_a_deployment_is_made_of() -> None:
    """The deployment is one Compose file and the `.env` an operator writes beside it."""
    assert "`docker-compose.yml`" in page()
    assert "`.env`" in page()


def test_the_page_gives_the_opt_in_suite_command() -> None:
    """The suite needs the image selected through the same two settings an operator uses."""
    assert COMPOSE_SUITE_COMMAND in page()


def test_the_page_states_the_minimum_compose_version_the_file_needs() -> None:
    """The version the page names is the one the file header names."""
    assert "Compose 2.24 or later" in COMPOSE_FILE.read_text(encoding="utf-8")
    assert "Compose 2.24 or later" in page()
    assert "2.17.3" not in page()


def test_the_page_selects_the_image_through_the_two_compose_settings() -> None:
    """The image is chosen by `VERSION` and `INFRAHUB_SYNC_DOCKER_IMAGE`, never by a binding file."""
    image_section = section(page(), "Choose an image")

    assert "image.bind" not in page()
    assert "`VERSION`" in image_section or "VERSION=" in image_section
    assert "INFRAHUB_SYNC_DOCKER_IMAGE" in image_section


ERROR_CATEGORIES = (
    "none",
    "timeout",
    "connection_refused",
    "connection_closed",
    "name_resolution_failed",
    "unavailable",
    "unknown_error",
)
DOCS_ROOT = REPO_ROOT / "docs" / "docs"


@pytest.mark.parametrize("category", ERROR_CATEGORIES)
def test_the_status_section_documents_every_error_category(category: str) -> None:
    """An operator names the failed component's reason from the Compose page alone."""
    rows = [
        line
        for line in section(page(), "Read the result on a Compose deployment").splitlines()
        if line.startswith("| ")
    ]

    assert any(row.startswith(f"| `{category}` |") for row in rows), category


@pytest.mark.parametrize("state", ["live", "stale"])
def test_the_status_section_documents_every_worker_state(state: str) -> None:
    """`/api/health` lists each worker as `live` or `stale`."""
    rows = [
        line
        for line in section(page(), "Read the result on a Compose deployment").splitlines()
        if line.startswith("| ")
    ]

    assert any(row.startswith(f"| `{state}` |") for row in rows), state


def test_no_page_names_the_removed_status_route() -> None:
    """`/api/status` was replaced by `/api/health`; only the release notes may name it."""
    pages = [
        path for path in sorted(DOCS_ROOT.rglob("*.md*")) if "release-notes" not in path.relative_to(DOCS_ROOT).parts
    ]

    naming = [str(path.relative_to(DOCS_ROOT)) for path in pages if "/api/status" in path.read_text(encoding="utf-8")]

    assert pages
    assert naming == []


# Spec 041: the Sync API sets up its own deployment, and no container runs the setup before it.
UPGRADE_PAGE = DOCS / "deploy" / "maintain" / "upgrade.mdx"
# The bootstrap Job of the Helm chart, `infrahub-sync-bootstrap-<hash>`, is another thing and stays.
REMOVED_SERVICE = re.compile(r"(?<![\w-])sync-bootstrap\b")
REPAIR_COMMAND = "docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap"


def passages_naming_the_removed_service(path: Path) -> list[str]:
    """Return each paragraph, list or table of the page that names the service that ran the setup."""
    passages = re.split(r"\n[ \t]*\n", path.read_text(encoding="utf-8"))
    return [passage for passage in passages if REMOVED_SERVICE.search(passage)]


@pytest.mark.parametrize("path", [TROUBLESHOOTING, UPGRADE_PAGE], ids=lambda path: path.name)
def test_the_page_gives_the_repair_command_word_for_word(path: Path) -> None:
    """Compose no longer creates a missing object again at each `up`, so an operator needs this command."""
    assert REPAIR_COMMAND in shell_lines(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "sign",
    [
        pytest.param(r"`Work pool 'infrahub-sync' not found!`", id="worker-log"),
        pytest.param(r"`status`[^.|]*`unhealthy`[^.|]*`workers\.state`[^.|]*`unknown`", id="health-report"),
    ],
)
def test_the_troubleshooting_page_shows_the_signs_of_a_lost_prefect_database(sign: str) -> None:
    """No line of the Sync API reports the loss while it runs, so the page names what an operator can view."""
    assert re.search(sign, TROUBLESHOOTING.read_text(encoding="utf-8")) is not None


@pytest.mark.parametrize("path", sorted(DOCS.rglob("*.md*")), ids=lambda path: str(path.relative_to(DOCS)))
def test_no_page_names_the_service_that_ran_the_setup(path: Path) -> None:
    """The release notes of 3.0.0a8 keep the name, and the upgrade page says how to remove its container."""
    naming = passages_naming_the_removed_service(path)
    if path.name == "release-3_0_0a8.mdx":
        assert naming, "the release notes of 3.0.0a8 describe that release and keep the name"
        return
    if path == UPGRADE_PAGE:
        assert len(naming) == 1, naming
        assert "--remove-orphans" in naming[0]
        return

    assert naming == []


def test_the_install_page_fetches_the_file_from_the_release_tag() -> None:
    """A clean host needs the file and nothing else: no archive to extract, no image to load."""
    quickstart = INSTALL_PAGE.read_text(encoding="utf-8")

    assert "https://raw.githubusercontent.com/opsmill/infrahub-sync/<version>/docker-compose.yml" in quickstart
    assert "tar -xzf" not in quickstart
    assert "docker load" not in quickstart


def silo_image() -> str:
    """Return the Silo image `docker-compose.yml` pins, as `repository:tag` without the digest."""
    images = set(re.findall(r"(pgsty/silo:[^@\s\"]+)@sha256:", COMPOSE_FILE.read_text(encoding="utf-8")))
    assert len(images) == 1, images
    return images.pop()


def test_the_page_names_the_silo_image_its_licence_and_its_source() -> None:
    """Silo is AGPLv3, so an operator has to be able to find what the file runs and its terms."""
    assert f"`{silo_image()}`" in page()
    assert "AGPLv3" in page()
    assert "https://github.com/pgsty/silo" in page()


def test_the_page_starts_the_deployment_and_waits_for_every_service() -> None:
    """The install page starts the deployment with `--wait`, so the command returns once every service is healthy."""
    assert "docker compose up -d --wait" in shell_lines(section(page(), "Start the deployment"))


def test_the_troubleshooting_page_names_the_admin_token_the_cli_takes() -> None:
    """A refused CLI call has to lead the reader to `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`.

    Notes about an `operator.env` or `INFRAHUB_SYNC_SERVICE_BEARER_TOKENS` from an earlier alpha
    are not kept on the page: the documentation plan removes the notes about earlier builds.
    """
    troubleshooting = TROUBLESHOOTING.read_text(encoding="utf-8")

    assert "INFRAHUB_SYNC_API_TOKEN" in troubleshooting
    assert "INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN" in troubleshooting


PREFECT_UI_SNIPPET = REPO_ROOT / "docs" / "docs" / "snippets" / "prefect-ui.override.yml"
PREFECT_UI_SECTION = "Open the Prefect UI"
# The page loads the snippet file itself, so the rendered block is the file byte for byte.
SNIPPET_IMPORT = re.compile(
    r"^import (?P<name>\w+) from '!!raw-loader!\.\./\.\./snippets/prefect-ui\.override\.yml';$", re.MULTILINE
)


def test_the_page_renders_the_prefect_ui_snippet_file_unchanged() -> None:
    """The documented snippet is the tested file, never a copy that can drift from it."""
    assert PREFECT_UI_SNIPPET.is_file(), f"{PREFECT_UI_SNIPPET} is missing"
    match = SNIPPET_IMPORT.search(page())
    assert match, "the page does not import the Prefect UI snippet file through raw-loader"
    assert "import CodeBlock from '@theme/CodeBlock';" in page()
    block = f'<CodeBlock language="yaml" title="docker-compose.override.yml">{{{match["name"]}}}</CodeBlock>'
    assert block in section(page(), PREFECT_UI_SECTION)


def test_the_prefect_ui_section_covers_merging_the_credential_and_closing_the_port() -> None:
    """An operator with an override file already has to merge, not overwrite, and must close the port again."""
    body = section(page(), PREFECT_UI_SECTION)

    assert "\n### Merge the snippet into an existing `docker-compose.override.yml`" in body
    assert "`INFRAHUB_SYNC_PREFECT_AUTH_STRING`" in body
    assert "\n### Close the Prefect UI again" in body
    assert "docker compose up -d" in shell_lines(body)


# Spec 015 FR-017: no page tells an operator to run a command that prints interpolated
# credential values. `docker compose config` prints them unless it runs with `--quiet` or
# `--no-interpolate`; `docker inspect` prints a container's whole environment.
OPERATOR_PAGES = sorted(
    path for path in (REPO_ROOT / "docs" / "docs").rglob("*.mdx") if "release-notes" not in path.parts
)
COMMAND_LINE = re.compile(r"^\s*(?:\$\s*)?docker\s+(compose\b.*\bconfig\b.*|inspect\b.*)$")


@pytest.mark.parametrize("path", OPERATOR_PAGES, ids=lambda path: path.name)
def test_no_page_runs_a_command_that_prints_credentials(path: Path) -> None:
    printing = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        found = COMMAND_LINE.match(line)
        if found is None:
            continue
        command = found.group(1)
        if command.startswith("inspect") or not re.search(r"--quiet|-q\b|--no-interpolate", command):
            printing.append(f"{path.name}:{number}: {line.strip()}")

    assert printing == []
