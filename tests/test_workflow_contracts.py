"""Workflow declarations whose consequences only appear once a run is under way.

Each invariant here covers a failure that costs a full run to discover and
leaves little to read: a permission the caller will not grant ends the run in
`startup_failure` with no jobs at all, a concurrency group shared with a
sibling cancels one of them with a one-line annotation, an upload that does not
opt into hidden files finds nothing at the very end of the gate, and a task a
workflow names but nothing registers is only reported by the runner.

Only explicit declarations are compared. A workflow that states no
`permissions` or no `concurrency`, or uses one of the shorthand permission
strings, is left to GitHub.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # noqa: S404 — running the guard's own script is how its refusal is measured
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

import pytest
import yaml

from infrahub_sync.adapter_files.git_references import reference_refusal
from tasks import adapters as adapter_tasks
from tasks import ns
from tasks import release as release_tasks

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
FILE_FILTERS = REPO_ROOT / ".github" / "file-filters.yml"
CALLERS = tuple(sorted(path.name for path in WORKFLOWS.glob("trigger-*.yml")))

# GitHub's three access levels, ordered so "grants at least" is a comparison.
ACCESS = {"none": 0, "read": 1, "write": 2}

UPLOAD_ACTION = "actions/upload-artifact"
# `invoke` as the command being run, optionally through `uv run`, so that naming
# it as an argument — installing it, say — is not read as running a task.
INVOKE_TASK = re.compile(
    r"(?:^|&&|;|\|)\s*(?:uv\s+run\s+(?:--\S+\s+)*)?invoke\s+([A-Za-z][\w.-]*)",
    re.MULTILINE,
)

PUBLISH_WORKFLOW = WORKFLOWS / "workflow-publish.yml"
NIGHTLY_WORKFLOW = WORKFLOWS / "workflow-nightly-e2e.yml"
DOCKERFILE = REPO_ROOT / "development" / "Dockerfile"

# What sends a built artifact somewhere this repository cannot take it back from:
# a package index, a registry, or a published release.
PUBLISHING_COMMANDS = (
    "uv publish",
    "twine upload",
    "docker push",
    "docker login",
    "docker buildx imagetools create",
    # Anything copied to a registry, whichever tool is holding the credential.
    "docker://",
    "gh release create",
    "gh release edit",
    "gh release upload",
    "gh release delete",
)
PUBLISHING_ACTIONS = (
    "pypa/gh-action-pypi-publish",
    "softprops/action-gh-release",
    "actions/create-release",
    "docker/login-action",
)
# The subset that puts a distribution on a package index. There is meant to be one
# route to it, so it is counted separately from the rest.
PACKAGE_UPLOAD = ("uv publish", "twine upload", "pypa/gh-action-pypi-publish")

# `git push` and `git tag` are not read as publication above. They are governed
# separately, by branch, because the repository runs two release lines at once and
# only one of them is bound to a candidate.

# The branch the V3 line is developed on. A workflow a run on that branch can
# start is one this line's single identity has to survive.
V3_BRANCH = "feature/v3-develop"

# Steps that give a release a second identity: one retypes the version the source
# declares, the other creates the tag that version is published under.
IDENTITY_REWRITING = ("uv version", "poetry version", "hatch version", "git tag ")
# Reading the tags back is not creating one.
TAG_READ = re.compile(r"git tag\s+(?:-l\b|--list\b)")

# `trigger-push-stable.yml` runs both, and the case below leaves it alone because it
# refuses every ref but the release branch before it types anything: it is the 2.x
# line's release automation, and the version it types is the one that line cuts. It
# is dispatched rather than pushed, and a dispatch carries no branch filter to read,
# so the guard is a step instead. What keeps the workflow out of scope is therefore
# that step rather than its name, and deleting it puts the workflow back in scope and
# fails, instead of quietly retyping this line's version and tagging a release it
# never qualified.
TWO_LINE_AUTOMATION = "trigger-push-stable.yml"
# The environment name that step reads the permitted ref out of, and the shell
# variable GitHub puts the dispatched ref in.
RELEASE_BRANCH_ENV = "RELEASE_BRANCH"
DISPATCHED_REF = "GITHUB_REF_NAME"
# The only ref that step may admit, and a bound on running its few lines of shell.
RELEASE_BRANCH = "main"
GUARD_TIMEOUT_SECONDS = 30

# The events a workflow answers without anyone choosing what it acts on. Only a
# dispatch, and a call from one, carry a person's decision about a candidate.
APPROVED_EVENTS = frozenset({"workflow_dispatch", "workflow_call"})

CHECKOUT_ACTION = "actions/checkout"

# The nightly route's commit input. The commit to build is an input rather than
# the ref's tip: `workflow_dispatch` runs against a ref, so a branch that moved
# between the merge and the dispatch would build different source.
SHA_INPUT = "sha"
HEAD_READBACK = "git rev-parse HEAD"
ANCESTRY_CHECK = "git merge-base --is-ancestor"
# The nightly jobs check out with `fetch-depth: 0`, so `submodules: true` would clone the
# submodule's whole history; they fetch it at depth 1 instead.
NIGHTLY_SUBMODULE_FETCH = "git submodule update --init --depth 1 frontend/vendor/infrahub"
# What `actions/checkout` does with the run's token unless told otherwise. Left
# on, it writes the token into `.git/config` of the tree every later step runs
# third-party code against.
PERSISTED_CREDENTIALS = "persist-credentials"

# The pull-request caller.
DEVELOP_CALLER = WORKFLOWS / "trigger-pr-develop.yml"
# The branch this gate guards, and so the one tree a pull-request run never
# builds as itself: the merge commit. Qualifying it is a push route, separate
# from anything a pull request can ask for.
POST_MERGE_BRANCH = "feature/v3-develop"
# Compared as a whole set rather than by membership. The post-merge route is an
# addition to the one branch pattern that was already here, not a licence to
# start this gate on every push the repository receives.
PUSHED_BRANCHES = frozenset({"renovate/**", POST_MERGE_BRANCH})
# The job branch protection requires by name. A skipped job satisfies a required
# check, so the gate that has not run cannot be the thing required: this one
# always runs and reports on the image call whether it ran or not.
REQUIRED_JOB = "qualification-required"


def load(path: Path) -> dict:
    """Return one parsed workflow document."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def jobs(caller: Path) -> dict[str, dict]:
    """Return a workflow's jobs, keyed by the name the workflow gives each one."""
    return load(caller).get("jobs", {})


def called_workflow(job: dict) -> Path | None:
    """Return the workflow a job calls, when it is one inside this repository."""
    uses = job.get("uses")
    return REPO_ROOT / uses.removeprefix("./") if isinstance(uses, str) and uses.startswith("./") else None


def permissions(path: Path) -> dict[str, str]:
    """Return one workflow's explicit top-level permission mapping, if it states one."""
    declared = load(path).get("permissions")
    return declared if isinstance(declared, dict) else {}


def concurrency_group(path: Path) -> str | None:
    """Return the literal group template a workflow declares, if it declares one."""
    declared = load(path).get("concurrency")
    group = declared.get("group") if isinstance(declared, dict) else None
    return group if isinstance(group, str) else None


def _needs(job: dict) -> tuple[str, ...]:
    declared = job.get("needs")
    if isinstance(declared, str):
        return (declared,)
    return tuple(declared) if isinstance(declared, list) else ()


def _ancestors(name: str, needs: dict[str, tuple[str, ...]]) -> set[str]:
    """Return every job that must finish before this one starts."""
    seen: set[str] = set()
    pending = list(needs.get(name, ()))
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(needs.get(current, ()))
    return seen


def calls() -> list[tuple[Path, str, Path]]:
    """Return every (caller, calling job, called) call inside this repository."""
    found = []
    for name in CALLERS:
        caller = WORKFLOWS / name
        for job, definition in jobs(caller).items():
            called = called_workflow(definition)
            if called is not None:
                found.append((caller, job, called))
    return found


def job_permissions(path: Path, job: str) -> dict[str, str] | None:
    """Return one job's own permission mapping, which replaces the workflow's rather than adding to it."""
    declared = jobs(path)[job].get("permissions")
    return declared if isinstance(declared, dict) else None


def concurrent_calls() -> list[tuple[Path, str, str]]:
    """Return every (caller, job, job) pair of calls that can be in flight together."""
    pairs = []
    for name in CALLERS:
        caller = WORKFLOWS / name
        calling = {job: called for job, definition in jobs(caller).items() if (called := called_workflow(definition))}
        needs = {job: _needs(definition) for job, definition in jobs(caller).items()}
        ordered = sorted(calling)
        pairs.extend(
            (caller, first, second)
            for index, first in enumerate(ordered)
            for second in ordered[index + 1 :]
            if first not in _ancestors(second, needs) and second not in _ancestors(first, needs)
        )
    return pairs


def uploads() -> list[tuple[Path, str, str, dict]]:
    """Return every artifact upload any workflow declares, with its job and step."""
    steps = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in load(path).get("jobs", {}).items():
            steps.extend(
                (path, name, str(step.get("name", step["uses"])), step.get("with") or {})
                for step in job.get("steps") or []
                if str(step.get("uses", "")).startswith(f"{UPLOAD_ACTION}@")
            )
    return steps


def _hidden(path: str) -> bool:
    """Report whether an upload path reaches into a directory or file Git-style hidden."""
    return any(part.startswith(".") for part in path.strip().split("/") if part not in {"", ".", ".."})


def invoked_tasks() -> list[tuple[Path, str]]:
    """Return every Invoke task any workflow names in a `run` step."""
    found = set()
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for job in load(path).get("jobs", {}).values():
            for step in job.get("steps") or []:
                found.update((path, name) for name in INVOKE_TASK.findall(str(step.get("run", ""))))
    return sorted(found, key=lambda entry: (entry[0].name, entry[1]))


def _identify(value: object) -> str:
    return value.name if isinstance(value, Path) else str(value)


@pytest.mark.parametrize(("caller", "job", "called"), calls(), ids=_identify)
def test_a_caller_grants_every_permission_the_workflow_it_calls_requests(caller: Path, job: str, called: Path) -> None:
    """A called workflow can keep or reduce the caller's token, never raise it.

    Read per job on both sides. A single job of a called workflow asking for one
    write is the whole point of scoping a permission, and a comparison that only
    looked at the two top-level mappings would pass while that job ends the run
    in `startup_failure` with no jobs at all.
    """
    granted = job_permissions(caller, job) or permissions(caller)
    if not granted:
        return

    for asking in jobs(called):
        for scope, level in (job_permissions(called, asking) or permissions(called)).items():
            assert ACCESS[level] <= ACCESS[granted.get(scope, "none")], (
                f"{called.name} job {asking} requests {scope}: {level}, which {caller.name} job {job} does not grant"
            )


@pytest.mark.parametrize(("caller", "first", "second"), concurrent_calls(), ids=_identify)
def test_calls_that_can_run_together_do_not_share_a_concurrency_group(caller: Path, first: str, second: str) -> None:
    """Siblings sharing a group cancel each other, and neither leaves a log behind.

    `github.workflow` resolves to the caller's name inside a reusable workflow, so
    two called workflows writing the same group template collide however different
    their own names are.
    """
    groups: dict[str, str | None] = {}
    for job in (first, second):
        called = called_workflow(jobs(caller)[job])
        assert called is not None, f"{caller.name} job {job} is not a call into this repository"
        groups[job] = concurrency_group(called)
    if None in groups.values():
        return

    assert groups[first] != groups[second], (
        f"{caller.name} can run {first} and {second} together, and both resolve the concurrency group "
        f"{groups[first]!r}, so whichever starts second cancels the first"
    )


@pytest.mark.parametrize(("workflow", "job", "step", "declared"), uploads(), ids=_identify)
def test_an_upload_of_evidence_from_a_hidden_directory_asks_for_hidden_files(
    workflow: Path, job: str, declared: dict, step: str
) -> None:
    """The upload action skips hidden paths unless told not to, and finds nothing.

    It reports that at the end of the gate, after everything it was collecting
    evidence about has already run.
    """
    del job
    hidden = [line for line in str(declared.get("path", "")).splitlines() if _hidden(line)]
    if not hidden:
        return

    assert declared.get("include-hidden-files") is True, (
        f"{workflow.name} step {step!r} uploads {hidden} from a hidden directory "
        f"without include-hidden-files, so the upload finds no files"
    )


@pytest.mark.parametrize(("workflow", "task"), invoked_tasks(), ids=_identify)
def test_every_invoke_task_a_workflow_runs_is_registered(workflow: Path, task: str) -> None:
    """A task name only resolves once `tasks/__init__.py` adds its module to the namespace.

    Nothing about the module itself says whether it was registered, so dropping a
    collection leaves the module importable and its own tests passing while the
    workflow that runs it fails on the runner.
    """
    assert task in ns.task_names, f"{workflow.name} runs `invoke {task}`, which the task namespace does not define"


def filter_patterns(name: str) -> list[str]:
    """Return every path pattern one named filter expands to."""
    declared = yaml.safe_load(FILE_FILTERS.read_text(encoding="utf-8"))[name]
    # Each entry is either a pattern or an expanded anchor holding several.
    return [pattern for entry in declared for pattern in (entry if isinstance(entry, list) else [entry])]


def routed(path: Path, patterns: list[str]) -> bool:
    """Report whether one repository path is named by any of these filter patterns.

    `**` is compared with `fnmatch`, whose `*` already crosses a slash, so a tree
    pattern matches everything under it and a file pattern matches only itself.
    """
    relative = str(path.relative_to(REPO_ROOT))
    return any(fnmatch(relative, pattern) for pattern in patterns)


def _publishes(step: dict) -> bool:
    """Report whether one step sends an artifact somewhere the run cannot take it back from."""
    run = str(step.get("run", ""))
    uses = str(step.get("uses", ""))
    if any(uses == action or uses.startswith(f"{action}@") for action in PUBLISHING_ACTIONS):
        return True
    return any(command in run for command in PUBLISHING_COMMANDS)


def publishing_steps() -> list[tuple[Path, str, str]]:
    """Return every publishing step any workflow declares, with the job that holds it."""
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in load(path).get("jobs", {}).items():
            found.extend((path, name, _step_name(step)) for step in job.get("steps") or [] if _publishes(step))
    return found


def _step_name(step: dict) -> str:
    return str(step.get("name", step.get("uses", step.get("run"))))


def triggers(path: Path) -> set[str]:
    """Return the events a workflow answers.

    YAML reads a bare `on` as the boolean it also spells, which is why the key is
    looked up both ways rather than by name alone.
    """
    document = load(path)
    declared = document[True] if True in document else document.get("on")
    return {declared} if isinstance(declared, str) else set(declared or ())


def reachable(starts: Callable[[Path], bool]) -> set[Path]:
    """Return every workflow reachable from the ones `starts` answers for, calls included.

    The three cases below differ only in which workflows a run can begin at. What
    follows from there is the same question each time -- a workflow another one
    calls is a workflow whoever started the caller can run -- so it is asked in
    one place, and each case states its own starting point and nothing else.
    """
    called = {
        path: {target for job in load(path).get("jobs", {}).values() if (target := called_workflow(job)) is not None}
        for path in sorted(WORKFLOWS.glob("*.yml"))
    }
    pending = [path for path in called if starts(path)]
    reached: set[Path] = set()
    while pending:
        current = pending.pop()
        if current in reached:
            continue
        reached.add(current)
        pending.extend(called.get(current, ()))
    return reached


def reachable_from_an_event() -> set[Path]:
    """Return every workflow a run can reach without anyone choosing what it acts on."""
    return reachable(lambda path: bool(triggers(path) - APPROVED_EVENTS))


def pull_request_reachable() -> set[Path]:
    """Return every workflow a pull request can reach, through calls included."""
    return reachable(lambda path: "pull_request" in triggers(path))


def _requires_publish(condition: object) -> bool:
    """Report whether an `if:` only holds when `inputs.publish` is true.

    A conjunction that includes `inputs.publish` itself qualifies. A negation,
    `inputs.publish == false`, or any `||` that could admit a build-only run does not.
    """
    text = str(condition or "").strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    if "||" in text:
        return False
    terms = [term.strip().strip("()").strip() for term in text.split("&&")]
    return any(term in POSITIVE_PUBLISH_TERMS for term in terms)


def _publish_guarded(job: dict, step: dict) -> bool:
    """Report whether a publishing step only runs when its workflow is asked to publish."""
    return _requires_publish(job.get("if")) or _requires_publish(step.get("if"))


def unguarded_publishers() -> set[Path]:
    """Return every workflow holding a publishing step that `inputs.publish` does not guard."""
    return {
        path
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for job in load(path).get("jobs", {}).values()
        for step in job.get("steps") or []
        if _publishes(step) and not _publish_guarded(job, step)
    }


def test_nothing_a_pull_request_reaches_publishes_anything() -> None:
    """Validation is lint, unit, image build and smoke, and none of that publishes.

    The image gate is reusable and does publish when asked, so a workflow a pull
    request reaches may hold publishing steps only behind `inputs.publish`, and
    every call a pull-request workflow makes into one passes `publish: false`.

    Narrowed to a pull request rather than to every automatic trigger, because the
    legacy release route really does publish: a published release reaches
    `uv publish`, deliberately and unchanged. Narrowing it to the V3 *line* is not
    available -- `release: published` carries no branch filter, so the reachability
    helper admits that route for every branch, this one included. What is true,
    and what pull-request validation actually asks for, is that nothing a pull
    request can start publishes.

    Reachability is followed through calls, so moving a publication into a
    workflow that a pull request calls does not escape this.
    """
    publishing = {workflow for workflow, _job, _step in publishing_steps()}
    reached = pull_request_reachable()

    assert publishing, WORKFLOWS
    assert reached, WORKFLOWS
    assert not (reached & unguarded_publishers()), (
        f"{sorted(path.name for path in reached & unguarded_publishers())} can publish from a pull request"
    )
    for caller in sorted(reached):
        for name, job in jobs(caller).items():
            called = called_workflow(job)
            if called in publishing:
                assert (job.get("with") or {}).get("publish") is False, (
                    f"{caller.name} job {name} calls {called.name} from a pull request without publish: false"
                )


def test_the_legacy_release_route_is_what_the_case_above_would_otherwise_name() -> None:
    """Without this the case above would pass on a repository that publishes nowhere.

    The same shape the version-retyping pair already uses: the excluded route
    demonstrably does the thing, and demonstrably is not something a pull request
    can start.
    """
    publishing = {workflow for workflow, _job, _step in publishing_steps()}

    assert publishing & reachable_from_an_event(), "no trigger reaches a publication, so the exclusion proves nothing"
    assert not (unguarded_publishers() & pull_request_reachable())


def test_one_workflow_is_the_only_route_to_a_package_index() -> None:
    """A second uploader is a second answer to what was published, and to from where."""
    uploaders = {
        workflow
        for workflow in sorted(WORKFLOWS.glob("*.yml"))
        for job in load(workflow).get("jobs", {}).values()
        for step in job.get("steps") or []
        if any(command in f"{step.get('run', '')}{step.get('uses', '')}" for command in PACKAGE_UPLOAD)
    }

    assert uploaders == {PUBLISH_WORKFLOW}


def triggers_of(path: Path) -> dict:
    """Return one workflow's trigger mapping, however YAML read its `on` key."""
    document = load(path)
    return document[True] if True in document else document["on"]


def _retypes_identity(step: dict) -> bool:
    """Report whether one step names a release something the source did not."""
    # The reads are dropped from the script rather than excusing it: a step that
    # lists the tags and then creates one still creates one.
    run = TAG_READ.sub("", str(step.get("run", "")))
    return any(command in run for command in IDENTITY_REWRITING)


def identity_rewriting_steps(path: Path) -> list[str]:
    """Return every step in one workflow that retypes a version or creates its tag."""
    return [
        f"{path.name} job {job} step {_step_name(step)!r}"
        for job, definition in load(path).get("jobs", {}).items()
        for step in definition.get("steps") or []
        if _retypes_identity(step)
    ]


def _selects_v3(path: Path) -> bool:
    """Report whether a run on the V3 branch can start this workflow directly.

    A workflow that filters no branch answers every branch. One reached only by a
    call answers none on its own, and is reached below through whoever calls it.
    """
    declared = triggers_of(path)
    if not isinstance(declared, dict):
        return True
    for event, definition in declared.items():
        if event == "workflow_call":
            continue
        filters = definition.get("branches") if isinstance(definition, dict) else None
        if filters is None or any(fnmatch(V3_BRANCH, pattern) for pattern in filters):
            return True
    return False


def v3_reachable() -> set[Path]:
    """Return every workflow a run on the V3 branch can reach, through calls included."""
    return reachable(_selects_v3)


def _names_a_ref_guard(step: dict) -> bool:
    """Report whether one step is shaped like the ref guard, before asking what it does."""
    run = str(step.get("run", ""))
    env = step.get("env") or {}
    return RELEASE_BRANCH_ENV in env and DISPATCHED_REF in run


def _guard_verdicts(step: dict) -> tuple[int, int]:
    """Run the guard's own script against the release ref and a foreign one.

    Reading the script cannot tell a refusal from a permission: inverting the one
    comparison in it leaves every word the reader matched on in place. So the script
    is executed, in a scratch directory with nothing in its environment but the two
    variables it reads, and judged by what it exits with.
    """
    script = str(step.get("run", ""))
    release_branch = str((step.get("env") or {})[RELEASE_BRANCH_ENV])
    bash = shutil.which("bash")
    assert bash, "a POSIX shell is needed to run the guard the way the runner does"

    def exit_code(ref: str) -> int:
        with tempfile.TemporaryDirectory() as scratch:
            return subprocess.run(  # noqa: S603
                [bash, "-c", script],
                stdin=subprocess.DEVNULL,
                env={RELEASE_BRANCH_ENV: release_branch, DISPATCHED_REF: ref},
                cwd=scratch,
                capture_output=True,
                check=False,
                timeout=GUARD_TIMEOUT_SECONDS,
            ).returncode

    return exit_code(release_branch), exit_code(V3_BRANCH)


def _refuses_a_foreign_ref(step: dict) -> bool:
    """Report whether one step really stops a run dispatched against a foreign ref."""
    if not _names_a_ref_guard(step):
        return False
    if str((step.get("env") or {})[RELEASE_BRANCH_ENV]) != RELEASE_BRANCH:
        return False
    admitted, refused = _guard_verdicts(step)
    return admitted == 0 and refused != 0


def _guards_its_ref_before_typing_anything(path: Path) -> bool:
    """Report whether a workflow refuses a foreign ref before it can retype an identity.

    A dispatch runs against whichever ref the dispatcher picked, so a workflow that
    prepares a release has to check that ref itself. Ordering is half of it: a guard
    that runs after the version is typed has already let the run type it. What the
    guard does when it runs is the other half, and is measured rather than read.
    """
    for definition in load(path).get("jobs", {}).items():
        steps = definition[1].get("steps") or []
        typed = next((index for index, step in enumerate(steps) if _retypes_identity(step)), None)
        if typed is None:
            continue
        named = next((index for index, step in enumerate(steps) if _names_a_ref_guard(step)), None)
        if named is None or named > typed or not _refuses_a_foreign_ref(steps[named]):
            return False
    return True


def test_nothing_the_v3_line_reaches_retypes_its_version_or_creates_its_tag() -> None:
    """One recorded identity survives only while nothing else can type a second one.

    A version retyped mid-run, or a tag computed from something other than the
    candidate, produces a release naming bytes nobody qualified under that name.

    A dispatched workflow answers every ref, so the release automation cannot be
    excluded by a branch filter the way a pushed one was. It is excluded by proving
    it refuses a foreign ref first; the case below holds that proof to its subject.
    """
    offending = sorted(
        step
        for path in v3_reachable()
        if not _guards_its_ref_before_typing_anything(path)
        for step in identity_rewriting_steps(path)
    )

    assert offending == []


def test_the_two_line_release_automation_is_what_the_case_above_would_otherwise_name() -> None:
    """Without this the case above would pass on a repository that types no version anywhere.

    It also pins what earns the exemption. The release automation is the only
    workflow allowed to type an identity, and only because it refuses every ref but
    its release branch before doing so.
    """
    excluded = WORKFLOWS / TWO_LINE_AUTOMATION
    exempted = {path for path in v3_reachable() if identity_rewriting_steps(path)}

    assert identity_rewriting_steps(excluded)
    assert _guards_its_ref_before_typing_anything(excluded)
    assert exempted == {excluded}, f"{sorted(path.name for path in exempted)} type an identity, not just the one"


def job_of(workflow: Path, name: str) -> dict:
    """Return one named job of one workflow, refusing a workflow that no longer defines it."""
    defined = jobs(workflow)
    assert name in defined, f"{workflow.name} defines no {name} job"
    return defined[name]


def test_nightly_route_is_dispatch_only_and_requires_an_exact_merged_commit() -> None:
    """A scheduled or pull-request run must not qualify a moving branch tip."""
    assert triggers(NIGHTLY_WORKFLOW) == {"workflow_dispatch"}
    assert NIGHTLY_WORKFLOW not in reachable_from_an_event()
    declared = triggers_of(NIGHTLY_WORKFLOW)["workflow_dispatch"]["inputs"][SHA_INPUT]
    assert declared["required"] is True
    assert declared["type"] == "string"
    steps = jobs(NIGHTLY_WORKFLOW)["end-to-end"]["steps"]
    checkout = next(step for step in steps if str(step.get("uses", "")).startswith(CHECKOUT_ACTION))
    assert checkout["with"] == {
        "ref": f"${{{{ inputs.{SHA_INPUT} }}}}",
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    assert any(step.get("run") == NIGHTLY_SUBMODULE_FETCH for step in steps)
    guard_step = next(step for step in steps if step.get("id") == "sha_guard")
    guard = guard_step["run"]
    assert "${#expected} -ne 40" in guard
    assert HEAD_READBACK in guard
    assert ANCESTRY_CHECK in guard
    assert "git fetch --no-tags --quiet origin feature/v3-develop" in guard
    assert guard_step["env"]["NIGHTLY_SHA"] == f"${{{{ inputs.{SHA_INPUT} }}}}"


def test_nightly_job_fails_on_every_suite_including_the_v2_gate() -> None:
    """The v2 gate counts records left out and problems (T031), so its failure fails the job."""
    steps = jobs(NIGHTLY_WORKFLOW)["end-to-end"]["steps"]
    final = next(step for step in steps if step.get("name") == "Fail the run if a suite did not pass")
    loop = final["run"].split("; do", 1)[0]
    for variable in (
        "SHA_GUARD",
        "DEPENDENCIES",
        "IMAGES",
        "INTEGRATION",
        "SMOKE",
        "SAVED_PLAN",
        "FROM_NETBOX",
        "V2_GATE",
    ):
        assert f'"${variable}"' in loop
    assert final["env"]["V2_GATE"] == "${{ steps.v2-gate.outcome }}"


def test_nightly_suites_report_independently_and_clean_up() -> None:
    """Each selected suite retains evidence and later suites run after a failure."""
    steps = jobs(NIGHTLY_WORKFLOW)["end-to-end"]["steps"]
    by_id = {step["id"]: step for step in steps if "id" in step}
    image_check = next(
        index for index, step in enumerate(steps) if "nightly_e2e.py verify-images" in str(step.get("run", ""))
    )
    for name in ("integration", "smoke", "saved-plan", "from-netbox", "v2-gate"):
        step = by_id[name]
        assert image_check < steps.index(step)
        assert step["continue-on-error"] is True
        assert step["if"] == "always() && steps.images.outcome == 'success'"
        assert f"nightly_e2e.py suite {name}" in step["run"]
        assert any(
            other.get("if") == f"always() && steps.{name}.outcome == 'failure'"
            and other.get("continue-on-error") is True
            and f"nightly_e2e.py logs {name}" in str(other.get("run", ""))
            for other in steps
        )
    uploads = [step for step in steps if str(step.get("uses", "")).startswith(UPLOAD_ACTION)]
    assert {step["with"]["path"] for step in uploads} == {
        ".dev/nightly-e2e/*.xml",
        ".dev/nightly-e2e/*-containers.log",
        ".dev/nightly-e2e/gate-result.json",
    }
    assert all(step["if"] == "always()" for step in uploads)
    assert any(
        "nightly_e2e.py summary" in str(step.get("run", ""))
        and step.get("env", {}).get("NIGHTLY_SHA") == "${{ inputs.sha }}"
        for step in steps
    )
    cleanups = [step for step in steps if "down --volumes" in str(step.get("run", ""))]
    assert len(cleanups) == 2
    assert all(step["if"] == "always()" for step in cleanups)
    assert ".github/scripts/nightly_e2e.py" in filter_patterns("sync_all")


def test_nightly_runs_the_compose_suite_against_an_image_it_builds() -> None:
    """The opt-in Compose suite keeps running: nightly, on the exact merged commit.

    It builds the image locally and names it through the two settings the root
    `docker-compose.yml` reads, so the run proves the operator file against this
    commit's image without pulling anything. `--compose-zero-skip` turns a skipped
    case into a failure, so a run that skipped everything cannot report green.
    """
    steps = jobs(NIGHTLY_WORKFLOW)["compose-suite"]["steps"]
    checkout = next(step for step in steps if str(step.get("uses", "")).startswith(CHECKOUT_ACTION))
    assert checkout["with"] == {
        "ref": f"${{{{ inputs.{SHA_INPUT} }}}}",
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    guard = next(step for step in steps if step.get("id") == "sha_guard")["run"]
    assert ANCESTRY_CHECK in guard
    assert HEAD_READBACK in guard
    runs = [str(step.get("run", "")) for step in steps]
    # The image's web stage needs the submodule; fetched before the image is built.
    submodule = runs.index(NIGHTLY_SUBMODULE_FETCH)
    # The `testcontainers` extra, so `TestInfrahubSyncDocker` runs with the rest of the suite.
    install = next(
        index
        for index, run in enumerate(runs)
        if run == "uv sync --frozen --extra dev --extra prefect --extra service --extra testcontainers"
    )
    build = next(
        index
        for index, run in enumerate(runs)
        if run == "docker build -f development/Dockerfile -t infrahub-sync:compose-test ."
    )
    suite = next(
        index
        for index, run in enumerate(runs)
        if run == "uv run --no-sync pytest -m compose tests/compose --compose-zero-skip"
    )
    assert install < build < suite
    assert submodule < build
    assert steps[suite]["env"] == {"INFRAHUB_SYNC_DOCKER_IMAGE": "infrahub-sync", "VERSION": "compose-test"}


def test_the_compose_suite_runs_once_per_entry_of_its_matrix() -> None:
    """Spec 015 FR-020: each architecture and repeat is its own job, and one failure stops none of the others."""
    job = jobs(NIGHTLY_WORKFLOW)["compose-suite"]

    assert job["needs"] == "compose-matrix"
    assert job["runs-on"] == "${{ matrix.runner }}"
    assert job["strategy"]["fail-fast"] is False
    assert job["strategy"]["matrix"] == {
        "runner": "${{ fromJSON(needs.compose-matrix.outputs.runners) }}",
        "run": "${{ fromJSON(needs.compose-matrix.outputs.runs) }}",
    }


@pytest.mark.parametrize(
    ("repeat", "architectures", "runners", "runs"),
    [
        ("1", "both", '["ubuntu-22.04", "ubuntu-24.04-arm"]', "[1]"),
        ("10", "both", '["ubuntu-22.04", "ubuntu-24.04-arm"]', "[1,2,3,4,5,6,7,8,9,10]"),
        ("3", "arm64", '["ubuntu-24.04-arm"]', "[1,2,3]"),
        ("2", "amd64", '["ubuntu-22.04"]', "[1,2]"),
    ],
)
def test_the_compose_matrix_step_plans_the_requested_runs(
    repeat: str, architectures: str, runners: str, runs: str
) -> None:
    (step,) = jobs(NIGHTLY_WORKFLOW)["compose-matrix"]["steps"]

    run = _run_step(str(step["run"]), {"REPEAT": repeat, "ARCHITECTURES": architectures})

    assert run.returncode == 0, run.output
    assert run.outputs == {"runners": runners, "runs": runs}


@pytest.mark.parametrize(("repeat", "architectures"), [("0", "both"), ("21", "both"), ("two", "both"), ("1", "riscv")])
def test_the_compose_matrix_step_refuses_a_bad_input(repeat: str, architectures: str) -> None:
    (step,) = jobs(NIGHTLY_WORKFLOW)["compose-matrix"]["steps"]

    run = _run_step(str(step["run"]), {"REPEAT": repeat, "ARCHITECTURES": architectures})

    assert run.returncode != 0


def develop_jobs() -> dict[str, dict]:
    """Return the job graph of the caller the two tiers exist for."""
    return jobs(DEVELOP_CALLER)


def test_a_merge_into_the_branch_this_gate_guards_re_qualifies_it() -> None:
    """A tier that would qualify a push is not the same thing as a push the gate ever sees.

    The decision above raises the tier for anything that is not a pull request,
    but GitHub only starts a workflow for the events `on:` names. Without this
    branch under `push`, the merged tree — the one head no pull-request run ever
    built as itself — is the only thing the full tier never covers.

    The set is compared whole, because the correction is the post-merge route
    and not a gate that runs on every push.
    """
    declared = triggers_of(DEVELOP_CALLER)

    assert POST_MERGE_BRANCH in declared["pull_request"]["branches"], (
        f"{DEVELOP_CALLER.name} no longer guards pull requests into {POST_MERGE_BRANCH}"
    )
    assert set(declared["push"]["branches"]) == PUSHED_BRANCHES, (
        f"{DEVELOP_CALLER.name} runs on pushes to {sorted(declared['push']['branches'])}; "
        f"a merge into {POST_MERGE_BRANCH} has to start the full tier, and nothing wider should"
    )


def test_tests_start_beside_lint_but_the_image_waits_for_it() -> None:
    """Run tests in parallel, but avoid building an image for a failing lint run."""
    graph = develop_jobs()
    linting = {name for name, job in graph.items() if "linter" in str(job.get("uses", ""))}
    needs = {name: _needs(job) for name, job in graph.items()}

    assert linting, f"{DEVELOP_CALLER.name} runs no linter"
    assert not linting & _ancestors("tests", needs), "tests should run beside lint"
    assert linting <= _ancestors("image", needs), "image build should wait for lint"


@pytest.mark.parametrize("declaration", [WORKFLOWS, FILE_FILTERS, DOCKERFILE], ids=lambda path: path.name)
def test_the_filter_runs_this_suite_when_a_declaration_it_reads_changes(declaration: Path) -> None:
    """Every case here reads one of these, so a change to one changes what this suite asserts.

    Taken from this module's own constants, so a case that starts reading
    something new is covered by naming it there. `sync_all` is the filter that
    routes the unit suites, and this file is one of them.
    """
    probe = declaration / "probe.yml" if declaration.is_dir() else declaration

    assert routed(probe, filter_patterns("sync_all")), (
        f"this suite reads {declaration.relative_to(REPO_ROOT)}, which sync_all does not name"
    )


def test_the_sync_filter_routes_the_examples_tree() -> None:
    """Several unit tests read fixtures under `examples/**` at runtime.

    A pull request that changes only a file there has to run the unit and
    base-install jobs, or a break in an example fixture merges undetected.
    """
    probe = REPO_ROOT / "examples" / "probe.yml"

    assert routed(probe, filter_patterns("sync_all")), (
        f"unit tests read fixtures under {probe.parent.relative_to(REPO_ROOT)}, which sync_all does not name"
    )


TESTS_WORKFLOW = WORKFLOWS / "workflow-tests.yml"
ADAPTER_PROJECTS = REPO_ROOT / "adapters"


def test_the_sync_filter_routes_the_adapter_projects() -> None:
    """The parity tests of the unit tier and the `adapters` job read `adapters/**`."""
    probe = ADAPTER_PROJECTS / "probe" / "pyproject.toml"

    assert routed(probe, filter_patterns("sync_all")), "sync_all does not name the adapter projects"


VENDOR_CLIENT_TEST = "tests/image/test_no_vendor_client.py"
BASE_INSTALL_JOB = "base-install-tests"


def test_the_base_install_job_checks_for_vendor_clients_without_docker() -> None:
    """Spec 031 SC-007: the base install has no vendor client of a moved source adapter and imports none.

    The image suite runs the same file with Docker; this job has no image, so it deselects those cases.
    """
    steps = job_of(TESTS_WORKFLOW, BASE_INSTALL_JOB)["steps"]
    install = next(index for index, step in enumerate(steps) if "uv sync" in str(step.get("run", "")))
    checks = [index for index, step in enumerate(steps) if VENDOR_CLIENT_TEST in str(step.get("run", "")).split()]

    assert len(checks) == 1, f"{len(checks)} steps of {BASE_INSTALL_JOB} run {VENDOR_CLIENT_TEST}"
    command = str(steps[checks[0]]["run"])
    assert command.startswith("uv run --no-sync pytest "), command
    assert '-m "not docker"' in command, command
    assert install < checks[0], "the vendor client check runs before the job installs the environment"


def test_the_adapters_job_has_one_leg_for_each_adapter_project() -> None:
    """A project that the matrix leaves out would never be installed, tested or built in CI."""
    projects = sorted(path.parent.name for path in ADAPTER_PROJECTS.glob("*/pyproject.toml"))
    legs = job_of(TESTS_WORKFLOW, "adapters")["strategy"]["matrix"]["project"]

    assert projects, "no adapter project found under adapters/"
    assert sorted(legs) == projects, f"the adapters job lists {sorted(legs)}, the projects are {projects}"


# The package index of `urllib3-future` with the local version `+isolation`, which the lock of
# `ipfabricsync` names. The image stage and CI pass it as an additional index (spec 031, FR-082).
URLLIB3_FUTURE_ISOLATION_INDEX = "https://jawah.github.io/urllib3.future/isolation/simple/"
ISOLATION_INDEX_VARIABLE = "URLLIB3_FUTURE_ISOLATION_INDEX"


def _adapters_steps() -> list[dict]:
    return job_of(TESTS_WORKFLOW, "adapters")["steps"]


def _one_adapters_step(what: str, matches: Callable[[dict], bool]) -> tuple[int, dict]:
    found = [(index, step) for index, step in enumerate(_adapters_steps()) if matches(step)]
    assert len(found) == 1, f"{len(found)} steps of the adapters job {what}"
    return found[0]


def test_the_adapters_job_builds_each_file_with_the_one_build_code_and_the_isolation_index() -> None:
    """Spec 031 T174 (FR-081, FR-082): CI calls `infrahub-sync adapters build`, the caller of the one build code.

    The job names the isolation index of `urllib3-future` as an additional index, and the project
    names none. The build imports nothing, so no step requires a load check (FR-046); the step
    requires the file that the command names, with the SHA-256 that it prints.
    """
    job = job_of(TESTS_WORKFLOW, "adapters")
    _, build = _one_adapters_step(
        "build the adapter file", lambda step: "infrahub-sync adapters build" in str(step.get("run", ""))
    )
    command = str(build["run"])

    assert job["env"]["URLLIB3_FUTURE_ISOLATION_INDEX"] == URLLIB3_FUTURE_ISOLATION_INDEX
    assert 'uv run --no-sync infrahub-sync adapters build "adapters/${PROJECT}"' in command
    assert '--additional-index "${URLLIB3_FUTURE_ISOLATION_INDEX}"' in command  # noqa: RUF027 - a shell variable
    assert "sha256sum --check --strict" in command
    assert 'test -f "${FILE}"' in command
    assert "load check" not in command
    assert "--index-url" not in command
    assert "--extra-index-url" not in command


def test_the_adapters_job_tests_the_project_before_it_builds_and_runs_the_parity_tests_after() -> None:
    """The tests of the project import the adapter (FR-046); the parity tests read the file that the build makes."""
    project_tests, _ = _one_adapters_step(
        "run the tests of the project", lambda step: step.get("working-directory") and "pytest" in str(step.get("run"))
    )
    build, _ = _one_adapters_step(
        "build the adapter file", lambda step: "infrahub-sync adapters build" in str(step.get("run", ""))
    )
    parity, parity_step = _one_adapters_step(
        "run the parity tests", lambda step: "tests/adapters_parity/" in str(step.get("run", ""))
    )

    assert project_tests < build < parity
    assert parity_step["run"] == 'uv run --no-sync pytest -m network "tests/adapters_parity/test_${PROJECT}_project.py"'


def test_no_adapter_project_names_a_package_index_for_the_build() -> None:
    """T174, T148: `installer-arguments` and `local-projects` are gone from every project (FR-066, FR-081)."""
    for pyproject in sorted(ADAPTER_PROJECTS.glob("*/pyproject.toml")):
        text = pyproject.read_text(encoding="utf-8")
        assert "[tool.infrahub-sync.adapter-build]" not in text, pyproject.parent.name
        assert "installer-arguments" not in text, pyproject.parent.name
        assert "local-projects" not in text, pyproject.parent.name


def _adapter_files_stage() -> str:
    text = DOCKERFILE.read_text(encoding="utf-8")
    start = text.index("FROM build AS adapter-files")
    end = text.index("\nFROM ", start + 1)
    return text[start:end]


def test_the_image_stage_builds_the_files_of_its_processor_type_with_the_isolation_index() -> None:
    """Spec 031 T174 (FR-081, FR-082): the stage `adapter-files` runs the one build code through `image.py`.

    It names the processor type of the image that it is part of, so the image of each processor type
    carries the files of that type, and passes the isolation index as an additional index.
    """
    stage = _adapter_files_stage()

    assert "ARG TARGETARCH" in stage
    assert "amd64) platform=linux_x86_64" in stage
    assert "arm64) platform=linux_aarch64" in stage
    assert "-m infrahub_sync.adapter_files.image" in stage
    assert '--platform "${platform}"' in stage
    assert f"--additional-index {URLLIB3_FUTURE_ISOLATION_INDEX}" in stage
    # The download step has a cache of its own; the stage mounts none that a later build reads.
    assert "--mount=type=cache" not in stage


def test_the_build_all_task_passes_the_isolation_index() -> None:
    """`invoke adapters.build-all` is the same caller as the image stage (FR-082)."""
    from infrahub_sync.adapter_files import image

    source = Path(adapter_tasks.__file__).read_text(encoding="utf-8")

    assert image.URLLIB3_FUTURE_ISOLATION_INDEX == URLLIB3_FUTURE_ISOLATION_INDEX
    assert "additional_indexes=(URLLIB3_FUTURE_ISOLATION_INDEX,)" in source


# The SDK update workflow runs unattended: it checks a branch out, moves the locked
# infrahub-sdk version and opens a pull request back to that same branch. All three
# parts read `matrix.branch-name`, so they have to keep agreeing, and the update has
# to stay lock-only or a bot rewrites the declared range in `pyproject.toml`.
SDK_UPDATE_WORKFLOW = WORKFLOWS / "update-infrahub-sdk.yml"
SDK_UPDATE_JOB = "update-dependencies"
SDK_LOCK_COMMAND = 'uv lock --upgrade-package "infrahub-sdk==${INFRAHUB_SDK_VERSION}"'
SDK_MATRIX_BRANCH = "${{ matrix.branch-name }}"


def sdk_update_steps() -> list[dict]:
    """The steps of the SDK update job."""
    return job_of(SDK_UPDATE_WORKFLOW, SDK_UPDATE_JOB)["steps"]


def _one_step(what: str, matches: Callable[[dict], bool]) -> dict:
    """The single step of the SDK update job that does something, located by what it does.

    Steps are found by the action they use or the command they run, not by their
    display name, so renaming a step does not change what these cases assert.
    """
    found = [step for step in sdk_update_steps() if matches(step)]
    assert len(found) == 1, f"{len(found)} steps of {SDK_UPDATE_JOB} {what}"
    return found[0]


def test_the_sdk_update_targets_main_only() -> None:
    """A second branch in the matrix would open a bot pull request against a line nobody asked it to."""
    matrix = job_of(SDK_UPDATE_WORKFLOW, SDK_UPDATE_JOB)["strategy"]["matrix"]

    assert matrix["branch-name"] == ["main"]


def test_the_sdk_update_checkout_takes_the_matrix_branch() -> None:
    """Without an explicit ref the run updates whatever the dispatch defaulted to."""
    declared = _one_step("check something out", lambda step: str(step.get("uses", "")).startswith(CHECKOUT_ACTION))[
        "with"
    ]

    assert declared["ref"] == SDK_MATRIX_BRANCH, f"the checkout takes {declared.get('ref')!r}"
    assert declared[PERSISTED_CREDENTIALS] is False


def test_the_sdk_update_only_moves_the_lockfile() -> None:
    """`uv add` pins the declared range; `uv lock` rewrites only `uv.lock`."""
    lock_step = _one_step("lock the SDK version", lambda step: "uv lock" in str(step.get("run", "")))

    assert SDK_LOCK_COMMAND in lock_step["run"]
    assert not [step for step in sdk_update_steps() if "uv add" in str(step.get("run", ""))], (
        f"a step of {SDK_UPDATE_JOB} still pins the declared range with `uv add`"
    )


def test_the_sdk_update_pull_request_targets_the_matrix_branch() -> None:
    """The pull request has to land on the branch the run checked out and locked."""
    create_pr = _one_step("open the pull request", lambda step: "gh pr create" in str(step.get("run", "")))

    assert create_pr["env"]["MATRIX_BRANCH"] == SDK_MATRIX_BRANCH
    assert '--base "${MATRIX_BRANCH}"' in create_pr["run"]


# --------------------------------------------------------------------------
# Files that depend on the version and the lock of the repository root
# --------------------------------------------------------------------------
# Each lock under `adapters/` records the version and the requirements of
# `infrahub-sync`, which it reads from the root; the `adapters` job runs
# `uv sync --locked` against it. `infrahub_sync/provided_libraries.json` states the
# version and the locked service libraries; tests/test_provided_libraries.py compares
# it with `uv.lock`, and checks that each adapter lock holds each provided library at
# the version that the file states (spec 031, FR-048a). A workflow that changes the
# root version or lock refreshes both, the file first, and commits them, or its pull
# request fails CI.
VERSION_WRITE = re.compile(r"\buv version\s+(?!-)")
ROOT_LOCK_WRITE = re.compile(r"\buv lock\b(?!\s+--check)")
ADAPTER_LOCK_TASK = "adapters.lock"
PROVIDED_LIBRARIES_TASK = "adapters.provided-libraries"
ADAPTER_LOCKS = "adapters/*/uv.lock"
PROVIDED_LIBRARIES_FILE = "infrahub_sync/provided_libraries.json"
RELEASE_PREPARATION = WORKFLOWS / "trigger-push-stable.yml"
RELEASE_PREPARATION_JOB = "prepare_release"


def _runs(step: dict) -> str:
    return str(step.get("run", ""))


def _first(steps: list[dict], matches: Callable[[dict], bool]) -> int | None:
    return next((index for index, step in enumerate(steps) if matches(step)), None)


def _runs_task(task: str) -> Callable[[dict], bool]:
    return lambda step: task in INVOKE_TASK.findall(_runs(step))


def root_writing_jobs() -> list[tuple[Path, str]]:
    """Every job of a workflow that writes the root version or the root lock."""
    return [
        (path, name)
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for name, job in jobs(path).items()
        if any(
            VERSION_WRITE.search(_runs(step)) or ROOT_LOCK_WRITE.search(_runs(step)) for step in job.get("steps") or []
        )
    ]


def test_the_case_below_finds_the_release_preparation_and_the_sdk_update() -> None:
    """Without this the case below would pass on a repository whose patterns match no workflow."""
    found = {(path.name, name) for path, name in root_writing_jobs()}

    assert (RELEASE_PREPARATION.name, RELEASE_PREPARATION_JOB) in found
    assert (SDK_UPDATE_WORKFLOW.name, SDK_UPDATE_JOB) in found


@pytest.mark.parametrize(("workflow", "job"), root_writing_jobs(), ids=_identify)
def test_a_job_that_writes_the_root_refreshes_what_depends_on_it(workflow: Path, job: str) -> None:
    """The provided libraries follow any root write, and the adapter locks follow the provided libraries.

    A change of `uv.lock` alone can change a version that Sync provides, which each
    adapter lock holds, so the adapter locks follow every root write too.
    """
    steps = job_of(workflow, job)["steps"]
    version = _first(steps, lambda step: bool(VERSION_WRITE.search(_runs(step))))
    lock = _first(steps, lambda step: bool(ROOT_LOCK_WRITE.search(_runs(step))))
    last_write = max(index for index in (version, lock) if index is not None)

    libraries = _first(steps, _runs_task(PROVIDED_LIBRARIES_TASK))
    assert libraries is not None, f"{workflow.name} {job} does not run `invoke {PROVIDED_LIBRARIES_TASK}`"
    assert libraries > last_write, f"{workflow.name} {job} writes the provided libraries before the root"

    adapter_locks = _first(steps, _runs_task(ADAPTER_LOCK_TASK))
    assert adapter_locks is not None, f"{workflow.name} {job} writes the root without `invoke {ADAPTER_LOCK_TASK}`"
    assert adapter_locks > last_write, f"{workflow.name} {job} locks the adapters before the root"
    # A step can run both tasks: the order of the step comes first, then the order in the step.
    order = (adapter_locks, _runs(steps[adapter_locks]).find(ADAPTER_LOCK_TASK))
    assert order > (libraries, _runs(steps[libraries]).find(PROVIDED_LIBRARIES_TASK)), (
        f"{workflow.name} {job} locks the adapters before it writes the provided libraries"
    )


def test_the_release_preparation_refreshes_after_installing_invoke_and_commits_the_result() -> None:
    """`invoke` comes with the dev extra, and a refreshed file left out of `git add` is lost."""
    steps = job_of(RELEASE_PREPARATION, RELEASE_PREPARATION_JOB)["steps"]
    installs = _first(steps, lambda step: "uv sync --frozen --extra dev" in _runs(step))
    refresh = _first(steps, _runs_task(ADAPTER_LOCK_TASK))
    commit = _first(steps, lambda step: "git add " in _runs(step))

    assert installs is not None
    assert refresh is not None
    assert commit is not None
    assert installs <= refresh < commit
    assert "uv run --no-sync invoke" in _runs(steps[refresh])
    staged = _runs(steps[commit])
    assert ADAPTER_LOCKS in staged
    assert PROVIDED_LIBRARIES_FILE in staged


def test_the_sdk_update_installs_invoke_and_commits_the_provided_libraries_and_the_adapter_locks() -> None:
    """The job runs a bare `uv sync`, so each step installs the dev extra itself."""
    libraries = _one_step("write the provided libraries", _runs_task(PROVIDED_LIBRARIES_TASK))
    adapter_locks = _one_step("lock the adapter projects", _runs_task(ADAPTER_LOCK_TASK))
    commit = _one_step("commit the update", lambda step: "files" in (step.get("with") or {}))

    assert "--extra=dev" in _runs(libraries)
    assert "--extra=dev" in _runs(adapter_locks)
    assert {PROVIDED_LIBRARIES_FILE, ADAPTER_LOCKS} <= set(commit["with"]["files"].split())


# --------------------------------------------------------------------------
# ci-docker-image
# --------------------------------------------------------------------------
# The reusable Harbor build-and-push workflow. Its inputs mirror infrahub-mcp's file
# of the same name, no tag is applied until every platform has passed its smoke
# test, and every step that can reach the registry is behind `inputs.publish`.
DOCKER_IMAGE_WORKFLOW = WORKFLOWS / "ci-docker-image.yml"
PUBLISH_GUARD = "inputs.publish"
POSITIVE_PUBLISH_TERMS = frozenset({PUBLISH_GUARD, f"{PUBLISH_GUARD} == true"})
DOCKER_IMAGE_INPUTS = {
    "publish": {"type": "boolean", "required": False, "default": False},
    "version": {"type": "string", "required": False, "default": ""},
    "ref": {"type": "string", "required": True},
    "tags": {"type": "string", "required": True},
    "labels": {"type": "string", "required": True},
    "platforms": {"type": "string", "required": False, "default": "linux/amd64,linux/arm64"},
}
DOCKER_IMAGE_RUNNERS = {"linux/amd64": "ubuntu-24.04", "linux/arm64": "ubuntu-24.04-arm"}
PUBLISH_ONLY_JOBS = ("merge", "sign", "sbom")
SIGNING_JOBS = ("sign", "sbom")
SMOKE_COMMAND = "uv run --no-sync pytest -m docker tests/image/test_image_artifact.py"
SMOKE_IMAGE = "infrahub-sync:smoke"
LOGIN_ACTION = "docker/login-action"
BUILD_PUSH_ACTION = "docker/build-push-action"
TAG_GUARD_MESSAGE = "publishing needs at least one tag"
# `uses: owner/repo[/path]@<40 hex> # vX.Y.Z` -- a SHA alone cannot be read, and a
# tag alone can be moved under the workflow.
PINNED_USES = re.compile(r"^\s*(?:-\s+)?uses:\s*\S+@[0-9a-f]{40}\s+#\s*v\d[\w.\-]*\s*$")


def docker_image_job(name: str) -> dict:
    """Return one job of the reusable image workflow."""
    return job_of(DOCKER_IMAGE_WORKFLOW, name)


def docker_image_build_steps() -> list[dict]:
    """Return the steps of the per-platform build job, in order."""
    return docker_image_job("build")["steps"]


def test_the_image_build_checkout_fetches_the_frontend_submodule() -> None:
    """The Dockerfile's web stage builds from `frontend/vendor/infrahub`, a submodule."""
    checkout = next(
        step for step in docker_image_build_steps() if str(step.get("uses", "")).startswith(CHECKOUT_ACTION)
    )

    assert checkout["with"] == {"ref": "${{ inputs.ref }}", "persist-credentials": False, "submodules": True}


def _uses(step: dict, action: str) -> bool:
    return str(step.get("uses", "")).startswith(f"{action}@")


def _pushes(step: dict) -> bool:
    """Report whether one step logs in to or pushes to a registry."""
    if _uses(step, LOGIN_ACTION):
        return True
    declared = step.get("with") or {}
    return _uses(step, BUILD_PUSH_ACTION) and (
        "push=true" in str(declared.get("outputs", "")) or bool(declared.get("push"))
    )


@pytest.mark.parametrize("trigger", ["workflow_call", "workflow_dispatch"])
def test_the_image_workflow_takes_the_inputs_the_contract_names(trigger: str) -> None:
    """The same names and defaults as infrahub-mcp's, so callers read alike in both repositories."""
    declared = triggers_of(DOCKER_IMAGE_WORKFLOW)[trigger]["inputs"]

    assert set(declared) == set(DOCKER_IMAGE_INPUTS)
    for name, expected in DOCKER_IMAGE_INPUTS.items():
        assert {key: declared[name].get(key) for key in expected} == expected, name
        if "default" not in expected:
            assert "default" not in declared[name], f"{name} is required and must not carry a default"


def test_a_dispatch_takes_exactly_the_inputs_a_call_does() -> None:
    """A hand-run image is the same build a release calls for, so the two input sets cannot drift."""
    declared = triggers_of(DOCKER_IMAGE_WORKFLOW)

    assert declared["workflow_dispatch"]["inputs"] == declared["workflow_call"]["inputs"]


@pytest.mark.parametrize("trigger", ["workflow_call", "workflow_dispatch"])
def test_the_tags_input_says_it_takes_newline_separated_full_references(trigger: str) -> None:
    description = triggers_of(DOCKER_IMAGE_WORKFLOW)[trigger]["inputs"]["tags"]["description"].lower()

    assert "newline-separated" in description
    assert "full" in description


def test_a_run_names_the_ref_it_builds_and_whether_it_publishes() -> None:
    """The run list then tells two dispatches apart without opening either."""
    run_name = load(DOCKER_IMAGE_WORKFLOW).get("run-name")

    assert isinstance(run_name, str), "the image workflow declares no run-name"
    assert "${{ inputs.ref }}" in run_name
    assert "${{ inputs.publish }}" in run_name


def test_only_a_newer_run_for_the_same_ref_cancels_an_image_build() -> None:
    """The group is shared with the caller, so the ref keeps a run for one ref from cancelling another's.

    Only a build-only run is cancelled; a publishing one runs to its signature. A
    cancelling run cancels everything in progress in its group, so publishing
    runs sit in a group no build-only run joins. Build-only groups also carry the
    caller's event, so a dispatch or a push building a pull request's head cannot
    cancel that pull request's run and fail its required check.
    """
    declared = load(DOCKER_IMAGE_WORKFLOW)["concurrency"]

    assert concurrency_group(DOCKER_IMAGE_WORKFLOW) == (
        "${{ github.workflow }}-${{ inputs.ref }}-"
        "${{ inputs.publish && 'publish' || format('build-{0}', github.event_name) }}"
    )
    assert declared.get("cancel-in-progress") == "${{ !inputs.publish }}", (
        "a publishing run cancelled between `merge` and `sign` leaves a pushed tag unsigned"
    )


def test_the_image_workflow_requests_exactly_what_signing_and_pushing_need() -> None:
    """Scoped per job, so the build a pull request runs asks for nothing it can write with.

    Harbor is reached with its own credentials, so no job needs `packages`; only
    keyless signing and attestation need `id-token`.
    """
    assert permissions(DOCKER_IMAGE_WORKFLOW) == {"contents": "read"}
    for name in jobs(DOCKER_IMAGE_WORKFLOW):
        expected = {"contents": "read", "id-token": "write"} if name in SIGNING_JOBS else {"contents": "read"}
        assert job_permissions(DOCKER_IMAGE_WORKFLOW, name) == expected, f"{name} requests the wrong permissions"


def test_each_platform_builds_on_its_own_native_runner() -> None:
    matrix = docker_image_job("build")["strategy"]["matrix"]["include"]

    assert {entry["platform"]: entry["runner"] for entry in matrix} == DOCKER_IMAGE_RUNNERS
    assert docker_image_job("build")["runs-on"] == "${{ matrix.runner }}"


def test_the_build_loads_the_development_dockerfile_under_the_smoke_tag_with_the_callers_labels() -> None:
    builds = [step for step in docker_image_build_steps() if _uses(step, BUILD_PUSH_ACTION) and not _pushes(step)]

    assert len(builds) == 1, "exactly one local build feeds the smoke test"
    declared = builds[0]["with"]
    assert declared["load"] is True
    assert declared["tags"] == SMOKE_IMAGE
    assert declared["labels"] == "${{ inputs.labels }}"
    assert declared["file"] == "development/Dockerfile"


def test_the_smoke_test_runs_against_the_loaded_image() -> None:
    smoke = [step for step in docker_image_build_steps() if SMOKE_COMMAND in str(step.get("run", ""))]

    assert len(smoke) == 1
    repository, _, tag = SMOKE_IMAGE.partition(":")
    assert smoke[0]["env"] == {"INFRAHUB_SYNC_DOCKER_IMAGE": repository, "VERSION": tag}


def test_the_smoke_test_checks_that_the_image_holds_no_vendor_client() -> None:
    """Spec 031 SC-007: outside adapter files, the image holds no maintained source adapter and no vendor client."""
    smoke = next(step for step in docker_image_build_steps() if SMOKE_COMMAND in str(step.get("run", "")))

    assert VENDOR_CLIENT_TEST in str(smoke["run"]).split()


def test_the_smoke_test_comes_before_any_login_or_push() -> None:
    """A platform that fails its smoke test must leave nothing in the registry."""
    steps = docker_image_build_steps()
    smoke = next(index for index, step in enumerate(steps) if SMOKE_COMMAND in str(step.get("run", "")))
    pushing = [index for index, step in enumerate(steps) if _pushes(step)]

    assert pushing, "the build job never pushes"
    assert smoke < min(pushing), f"step {min(pushing)} reaches the registry before the smoke test at step {smoke}"


def test_the_push_is_by_digest_without_provenance() -> None:
    pushes = [step for step in docker_image_build_steps() if _uses(step, BUILD_PUSH_ACTION) and _pushes(step)]

    assert len(pushes) == 1
    declared = pushes[0]["with"]
    assert declared["provenance"] is False
    assert declared["outputs"] == (
        "type=image,name=${{ vars.HARBOR_HOST }}/${{ github.repository }},"
        "push-by-digest=true,name-canonical=true,push=true"
    )
    assert _requires_publish(pushes[0].get("if"))


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("inputs.publish", True),
        ("${{ inputs.publish }}", True),
        ("inputs.publish == true", True),
        ("steps.check.outputs.skip == 'false' && inputs.publish", True),
        ("!inputs.publish", False),
        ("steps.check.outputs.skip == 'false' && !inputs.publish", False),
        ("inputs.publish == false", False),
        ("inputs.publish || always()", False),
        ("steps.check.outputs.skip == 'false'", False),
        (None, False),
    ],
)
def test_the_publish_guard_check_requires_a_positive_publish_condition(
    condition: str | None, *, expected: bool
) -> None:
    """A substring match would take `!inputs.publish` for the guard it negates."""
    assert _requires_publish(condition) is expected


def test_every_step_that_reads_a_secret_is_behind_the_publish_guard() -> None:
    """A step-level guard, or a job that only runs when publishing."""
    exposed = [
        f"{name}: {_step_name(step)}"
        for name, job in jobs(DOCKER_IMAGE_WORKFLOW).items()
        for step in job.get("steps") or []
        if "secrets." in str(step) and not _requires_publish(step.get("if")) and not _requires_publish(job.get("if"))
    ]

    assert not exposed, f"these steps read a secret without the publish guard: {exposed}"


def test_no_step_echoes_a_secret() -> None:
    echoed = [
        _step_name(step)
        for job in jobs(DOCKER_IMAGE_WORKFLOW).values()
        for step in job.get("steps") or []
        if "secrets." in str(step.get("run", ""))
    ]

    assert not echoed, f"these run scripts expand a secret: {echoed}"


@pytest.mark.parametrize("job", PUBLISH_ONLY_JOBS)
def test_the_registry_jobs_only_run_when_publishing(job: str) -> None:
    assert docker_image_job(job)["if"] == PUBLISH_GUARD


def test_every_multi_line_script_stops_on_the_first_failure() -> None:
    """Without `pipefail`, a failed `imagetools inspect` piped into `jq` reads as success."""
    loose = [
        f"{name}: {_step_name(step)}"
        for name, job in jobs(DOCKER_IMAGE_WORKFLOW).items()
        for step in job.get("steps") or []
        if "\n" in str(step.get("run", "")).strip()
        and str(step["run"]).lstrip().splitlines()[0].strip() != "set -euo pipefail"
    ]

    assert not loose, f"these scripts do not start with `set -euo pipefail`: {loose}"


def _image_step(job: str, name: str) -> dict:
    found = [step for step in docker_image_job(job)["steps"] if step.get("name") == name]
    assert len(found) == 1, f"{len(found)} steps named {name!r} in {job}"
    return found[0]


MANIFEST_DIGESTS = ("a" * 64, "b" * 64)


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ("r.example/o/s:1.0.0\n", ["r.example/o/s:1.0.0"]),
        ("r.example/o/s:1.0.0\n\n  r.example/o/s:latest \n", ["r.example/o/s:1.0.0", "r.example/o/s:latest"]),
    ],
    ids=["one-tag", "two-tags-with-blank-lines"],
)
def test_the_manifest_list_tags_every_tag_line_over_every_platform_digest(tags: str, expected: list[str]) -> None:
    step = _image_step("merge", "Create manifest list and push")

    run = _run_step(
        str(step["run"]),
        {"REPOSITORY": "r.example/o/s", "TAGS": tags},
        stubs=("docker",),
        files=dict.fromkeys(MANIFEST_DIGESTS, ""),
    )

    assert run.returncode == 0, run.output
    assert run.argv[:3] == ["buildx", "imagetools", "create"]
    rest = run.argv[3:]
    assert [rest[index + 1] for index, arg in enumerate(rest) if arg == "--tag"] == expected
    sources = [arg for arg in rest if arg not in expected and arg != "--tag"]
    assert sorted(sources) == [f"r.example/o/s@sha256:{digest}" for digest in MANIFEST_DIGESTS]


def test_the_manifest_list_refuses_to_run_without_a_digest() -> None:
    step = _image_step("merge", "Create manifest list and push")

    run = _run_step(str(step["run"]), {"REPOSITORY": "r.example/o/s", "TAGS": "r.example/o/s:1.0.0"}, stubs=("docker",))

    assert run.returncode != 0
    assert "::error::" in run.output
    assert not run.argv, "docker was called with no platform digest"


@pytest.mark.skipif(shutil.which("jq") is None, reason="the inspect step pipes through jq, as the runner does")
@pytest.mark.parametrize(
    ("manifest", "ok"),
    [
        ('{"digest": "sha256:' + "c" * 64 + '"}', True),
        ("{}", False),
        ('{"digest": "sha256:short"}', False),
        ("", False),
    ],
    ids=["digest", "no-digest", "malformed", "nothing"],
)
def test_the_inspected_manifest_must_be_a_digest(manifest: str, *, ok: bool) -> None:
    """`sign` and `sbom` address the image by this digest; anything else would sign the wrong subject."""
    step = _image_step("merge", "Inspect manifest")

    run = _run_step(str(step["run"]), {"TAGS": "r.example/o/s:1.0.0"}, stdout=manifest, stubs=("docker",))

    if ok:
        assert run.returncode == 0, run.output
        assert run.outputs == {"digest": "sha256:" + "c" * 64}
    else:
        assert run.returncode != 0
        assert "::error::" in run.output
        assert "digest" not in run.outputs


@pytest.mark.parametrize(("digest", "ok"), [("sha256:" + "d" * 64, True), ("", False)])
def test_an_empty_push_digest_fails_the_export(digest: str, *, ok: bool) -> None:
    step = _image_step("build", "Export digest")
    script = str(step["run"]).replace("/tmp/digests", "digests")  # noqa: S108 -- rewritten to the scratch directory

    run = _run_step(script, {"DIGEST": digest})

    assert (run.returncode == 0) is ok, run.output
    if not ok:
        assert "::error::" in run.output


def test_the_manifest_list_waits_for_every_platform() -> None:
    """No tag is created while any platform has failed its build or smoke test."""
    assert _needs(docker_image_job("merge")) == ("build",)


@pytest.mark.parametrize("job", ["sign", "sbom"])
def test_every_cosign_call_is_retried(job: str) -> None:
    """A transparency-log hiccup should not fail a release that already pushed."""
    scripts = [str(step.get("run", "")) for step in docker_image_job(job)["steps"]]
    calls_made = [
        line.strip()
        for script in scripts
        for line in script.splitlines()
        if "cosign " in line and not line.strip().startswith("#")
    ]

    assert calls_made, f"{job} calls no cosign"
    assert all(line.startswith("retry cosign ") for line in calls_made), calls_made


def test_every_action_is_pinned_to_a_full_commit_sha_with_its_version() -> None:
    lines = [line for line in DOCKER_IMAGE_WORKFLOW.read_text(encoding="utf-8").splitlines() if "uses:" in line]

    assert lines
    unpinned = [line.strip() for line in lines if not PINNED_USES.match(line)]
    assert not unpinned, f"these actions are not pinned to a commit: {unpinned}"


def _tag_guard_exit(publish: str, tags: str, harbor_host: str = "registry.example") -> tuple[int, str]:
    """Run the build job's first step the way the runner would, with the two inputs it reads."""
    step = docker_image_build_steps()[0]
    bash = shutil.which("bash")
    assert bash, "a POSIX shell is needed to run the guard the way the runner does"
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(  # noqa: S603
            [bash, "-c", str(step["run"])],
            stdin=subprocess.DEVNULL,
            env={"PUBLISH": publish, "TAGS": tags, "HARBOR_HOST": harbor_host},
            cwd=scratch,
            capture_output=True,
            text=True,
            check=False,
            timeout=GUARD_TIMEOUT_SECONDS,
        )
    return result.returncode, result.stdout + result.stderr


def test_the_tag_guard_reads_the_two_inputs_it_judges() -> None:
    step = docker_image_build_steps()[0]

    assert step["env"] == {
        "PUBLISH": "${{ inputs.publish }}",
        "TAGS": "${{ inputs.tags }}",
        "HARBOR_HOST": "${{ vars.HARBOR_HOST }}",
    }
    assert "if" not in step, "the guard must run for every platform, skipped or not"


@pytest.mark.parametrize("tags", ["", "\n", "  \n\t\n"], ids=["empty", "newline", "blank-lines"])
def test_publishing_without_a_tag_fails_before_building(tags: str) -> None:
    code, output = _tag_guard_exit("true", tags)

    assert code != 0
    assert TAG_GUARD_MESSAGE in output


@pytest.mark.parametrize(
    ("publish", "tags"),
    [("true", "registry.example/opsmill/infrahub-sync:1.0.0"), ("false", ""), ("false", "infrahub-sync:pr")],
)
def test_the_tag_guard_admits_a_tagged_publish_and_any_build_only_run(publish: str, tags: str) -> None:
    code, output = _tag_guard_exit(publish, tags)

    assert code == 0, output


@pytest.mark.parametrize("harbor_host", ["", "  "], ids=["empty", "blank"])
def test_publishing_without_a_registry_fails_before_any_login(harbor_host: str) -> None:
    """An empty registry sends docker/login-action, and the Harbor credentials, to Docker Hub."""
    code, output = _tag_guard_exit("true", "registry.example/opsmill/infrahub-sync:1.0.0", harbor_host)

    assert code != 0
    assert "::error::" in output
    assert "HARBOR_HOST" in output


def test_a_build_only_run_needs_no_registry() -> None:
    code, output = _tag_guard_exit("false", "infrahub-sync:pr", "")

    assert code == 0, output


# --------------------------------------------------------------------------
# release path
# --------------------------------------------------------------------------
# A release pull request merged to `main` tags the release and marks a pre-release
# as one (release-publish.yml). Publishing that release runs trigger-release.yml,
# which hands the flag to workflow-publish.yml, which ships PyPI and then the image.
# `latest` only moves for a stable release that GitHub also calls its latest.
RELEASE_PUBLISH_WORKFLOW = WORKFLOWS / "release-publish.yml"
TRIGGER_RELEASE_WORKFLOW = WORKFLOWS / "trigger-release.yml"
METADATA_ACTION = "docker/metadata-action"
PRERELEASE_COMMAND = "uv run --no-project --with packaging python -c"
PRERELEASE_PROGRAM = re.compile(re.escape(PRERELEASE_COMMAND) + r"\s+'(?P<program>[^']*)'")
CREATE_RELEASE_STEP = "Create the tag and the GitHub Release"
# A stub that records how it was called, standing in for `gh` or `docker` so the
# scripts run offline. It prints `STUB_STDOUT`, and `STUB_STDERR` when set, then
# exits with `STUB_EXIT`.
ARGV_STUB = (
    "#!/bin/sh\n"
    'printf "%s\\n" "$@" > "$STUB_ARGV"\n'
    'printf "%s\\n" "${STUB_STDOUT:-}"\n'
    '[ -n "${STUB_STDERR:-}" ] && printf "%s\\n" "$STUB_STDERR" >&2\n'
    'exit "${STUB_EXIT:-0}"\n'
)
# `uv run --no-project --with packaging python -c ...` runs the program on this
# interpreter, which already carries `packaging`, so the step runs offline.
UV_STUB = '#!/bin/sh\nwhile [ "$#" -gt 0 ] && [ "$1" != "python" ]; do shift; done\nshift\nexec "$STUB_PYTHON" "$@"\n'
# `git tag --list` prints `STUB_TAGS`; anything else, such as `rev-parse` for a tag
# that does not exist yet, fails.
GIT_STUB = '#!/bin/sh\ncase "$1" in\n  tag) printf "%s\\n" "${STUB_TAGS:-}" ;;\n  *) exit 1 ;;\nesac\n'
STUB_SCRIPTS = {"uv": UV_STUB, "git": GIT_STUB}


def release_publish_steps() -> list[dict]:
    """Return the steps of the job that tags and publishes a release, in order."""
    return job_of(RELEASE_PUBLISH_WORKFLOW, "publish")["steps"]


def _step_running(steps: list[dict], what: str, matches: Callable[[dict], bool]) -> tuple[int, dict]:
    """Return the single step that does something, with its position, located by what it does."""
    found = [(index, step) for index, step in enumerate(steps) if matches(step)]
    assert len(found) == 1, f"{len(found)} steps {what}"
    return found[0]


def prerelease_step() -> tuple[int, dict]:
    return _step_running(
        release_publish_steps(), "decide the pre-release flag", lambda step: step.get("id") == "prerelease"
    )


def newest_step() -> tuple[int, dict]:
    return _step_running(
        release_publish_steps(), "decide the newest stable release", lambda step: step.get("id") == "newest"
    )


def create_release_step() -> tuple[int, dict]:
    return _step_running(
        release_publish_steps(), "create the release", lambda step: "gh release create" in str(step.get("run"))
    )


@dataclass(frozen=True)
class StepRun:
    """What one step script did: its exit code, what it printed, the recorded stub argv, and its outputs."""

    returncode: int
    output: str
    argv: list[str]
    outputs: dict[str, str]


def _run_step(
    script: str,
    env: dict[str, str],
    stdout: str = "",
    *,
    stubs: tuple[str, ...] = ("gh",),
    files: dict[str, str] | None = None,
) -> StepRun:
    """Run a step script under bash in a scratch directory, with commands stubbed.

    Each name in `stubs` records its argv (`ARGV_STUB`); `uv` and `git` are always
    stubbed with `STUB_SCRIPTS`, so nothing reaches the network or the repository.
    `files` are written into the scratch directory, which is the script's cwd.

    Every bash of this module reads `/dev/null` as its input. Bash reads `~/.bashrc`, even
    with `-c` and an empty environment, when its input is a network socket, as it is under
    some terminal and agent harnesses; a `~/.bashrc` that puts a directory with a real `git`
    before the stubs on `PATH` then runs the real `git` in the scratch directory, which
    fails with "not a git repository" depending only on how the test run was started.
    """
    bash = shutil.which("bash")
    assert bash, "a POSIX shell is needed to run the step the way the runner does"
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        bin_dir = root / "bin"
        work = root / "work"
        bin_dir.mkdir()
        work.mkdir()
        for name, content in {**STUB_SCRIPTS, **dict.fromkeys(stubs, ARGV_STUB)}.items():
            stub = bin_dir / name
            stub.write_text(content, encoding="utf-8")
            stub.chmod(0o755)
        for name, content in (files or {}).items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(content, encoding="utf-8")
        output = root / "github-output"
        output.touch()
        result = subprocess.run(  # noqa: S603
            [bash, "-c", script],
            stdin=subprocess.DEVNULL,
            env={
                "STUB_PYTHON": sys.executable,
                **env,
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "STUB_ARGV": str(root / "argv"),
                "STUB_STDOUT": stdout,
                "GITHUB_OUTPUT": str(output),
                "GITHUB_REPOSITORY": "opsmill/infrahub-sync",
                "GITHUB_SHA": "0" * 40,
            },
            cwd=work,
            capture_output=True,
            text=True,
            check=False,
            timeout=GUARD_TIMEOUT_SECONDS,
        )
        argv_file = root / "argv"
        argv = argv_file.read_text(encoding="utf-8").splitlines() if argv_file.exists() else []
        outputs = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines() if "=" in line)
    return StepRun(result.returncode, result.stdout + result.stderr, argv, outputs)


def _run_with_stub(script: str, env: dict[str, str], stdout: str = "") -> tuple[list[str], dict[str, str]]:
    """Run a step script with `gh` stubbed and require it to succeed; return the stub's argv and the outputs."""
    run = _run_step(script, env, stdout)
    assert run.returncode == 0, run.output
    return run.argv, run.outputs


def test_the_prerelease_flag_is_decided_before_the_release_is_created() -> None:
    decide, step = prerelease_step()
    create, created = create_release_step()

    assert decide < create
    assert created["name"] == CREATE_RELEASE_STEP
    assert step["if"] == created["if"] == "steps.decide.outputs.publish == 'true'"
    assert step["env"]["VERSION"] == "${{ steps.decide.outputs.version }}"
    assert created["env"]["PRERELEASE"] == f"${{{{ steps.{step['id']}.outputs.prerelease }}}}"


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("3.0.0", "false"),
        ("2.0.1", "false"),
        ("3.0.0.post1", "false"),
        ("3.0.0a1", "true"),
        ("3.0.0b2", "true"),
        ("3.0.0rc1", "true"),
        ("3.0.0.dev4", "true"),
    ],
)
def test_the_prerelease_flag_follows_packaging_version(version: str, expected: str) -> None:
    """Alpha, beta, release-candidate and dev versions are pre-releases; nothing else is."""
    _index, step = prerelease_step()
    match = PRERELEASE_PROGRAM.search(str(step["run"]))
    assert match, "the pre-release program is not a single-quoted `python -c` argument"
    program = match["program"]
    assert "packaging.version" in program
    assert "is_prerelease" in program
    assert "is_devrelease" in program

    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", program],
        env={"VERSION": version, "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
        timeout=GUARD_TIMEOUT_SECONDS,
    )

    assert result.stdout.strip() == f"prerelease={expected}"


@pytest.mark.parametrize(
    ("prerelease", "newest", "flags"),
    [
        ("true", "true", ["--prerelease", "--latest=false"]),
        ("true", "false", ["--prerelease", "--latest=false"]),
        ("false", "true", ["--latest"]),
        ("false", "false", ["--latest=false"]),
    ],
    ids=["prerelease", "prerelease-older", "stable-newest", "stable-backport"],
)
@pytest.mark.skipif(
    shutil.which("jq") is None, reason="the step reads the provided libraries with jq, as the runner does"
)
def test_the_release_is_created_under_the_bare_version_with_its_prerelease_flags(
    prerelease: str, newest: str, flags: list[str]
) -> None:
    _index, step = create_release_step()

    run = _run_step(
        str(step["run"]),
        {"VERSION": "3.0.0", "PRERELEASE": prerelease, "NEWEST": newest, "PROVIDED_LIBRARIES": PROVIDED_NAME},
        files={PROVIDED_NAME: '{"sync_version": "3.0.0", "libraries": []}'},
    )

    assert run.returncode == 0, run.output
    argv = run.argv
    assert argv[:3] == ["release", "create", "3.0.0"], "the tag is the bare version, with no `v`"
    assert [arg for arg in argv if arg.startswith("--latest") or arg == "--prerelease"] == flags


# The list of the provided libraries and their versions (spec 031, FR-006), attached to each release.
PROVIDED_NAME = "provided_libraries.json"


@pytest.mark.skipif(shutil.which("jq") is None, reason="the step reads the file with jq, as the runner does")
def test_the_release_attaches_the_provided_libraries_of_its_version() -> None:
    _index, step = create_release_step()
    env = {"VERSION": "3.0.0", "PRERELEASE": "false", "NEWEST": "true", "PROVIDED_LIBRARIES": PROVIDED_NAME}

    attached = _run_step(str(step["run"]), env, files={PROVIDED_NAME: '{"sync_version": "3.0.0", "libraries": []}'})
    other = _run_step(str(step["run"]), env, files={PROVIDED_NAME: '{"sync_version": "2.9.0", "libraries": []}'})

    assert step["env"]["PROVIDED_LIBRARIES"] == "infrahub_sync/provided_libraries.json"
    assert attached.returncode == 0, attached.output
    assert attached.argv[-1] == PROVIDED_NAME, "the file is attached to the release"
    assert other.returncode != 0
    assert "states the version 2.9.0, not 3.0.0" in other.output
    assert other.argv == [], "no release is created with the list of another version"


@pytest.mark.parametrize(
    ("tags", "version", "expected"),
    [
        ("2.0.1\n2.0.2\n3.0.0a5", "3.0.0", "true"),
        ("2.0.1\n3.0.0\n3.1.0a1", "3.0.1", "true"),
        ("2.0.1\n3.0.0", "2.0.3", "false"),
        ("2.0.1\n3.0.0", "3.0.0", "true"),
        ("3.0.0a5\n3.0.0a6\nnot-a-version", "2.0.3", "true"),
        ("", "1.0.0", "true"),
    ],
    ids=["newer", "newer-than-a-later-prerelease", "backport", "same", "only-prereleases", "no-tags"],
)
def test_only_the_newest_stable_release_is_called_newest(tags: str, version: str, expected: str) -> None:
    """A backport (2.0.3 after 3.0.0) must not take `latest`; pre-release tags never count."""
    _index, step = newest_step()

    run = _run_step(str(step["run"]), {"VERSION": version, "STUB_TAGS": tags})

    assert run.returncode == 0, run.output
    assert run.outputs == {"newest": expected}


def test_the_newest_decision_feeds_the_release_and_runs_before_it() -> None:
    decide, step = newest_step()
    create, created = create_release_step()

    assert decide < create
    assert step["if"] == "steps.decide.outputs.publish == 'true'"
    assert step["env"]["VERSION"] == "${{ steps.decide.outputs.version }}"
    assert "git tag --list" in step["run"]
    assert created["env"]["NEWEST"] == f"${{{{ steps.{step['id']}.outputs.newest }}}}"


# The release pull request and the tag both refuse a version that is not canonical
# PEP 440, the rule `tasks/release.py:_canonical` applies to the Compose pin.
CANONICAL_VERSIONS = ("3.0.0", "3.0.0a6", "3.0.0b1", "3.0.0rc1", "3.0.0.dev1", "3.0.0.post1")
# Canonical PEP 440 that a Docker tag cannot hold: `!` and `+` are outside the tag grammar.
UNTAGGABLE_VERSIONS = ("1!3.0.0", "3.0.0+local", "3.0.0a6+build.1")
NON_CANONICAL_VERSIONS = ("v3.0.0", "3.0.0-alpha6", "3.0.0A6", "3.0.0.a6", "", "not-a-version", *UNTAGGABLE_VERSIONS)
RELEASE_PR_NUMBER = "1234"


def _decide_release(version: str) -> StepRun:
    """Run release-publish's `decide` step against a pyproject that declares `version`."""
    _index, step = _step_running(release_publish_steps(), "decide the release", lambda s: s.get("id") == "decide")
    return _run_step(
        str(step["run"]),
        {"GH_TOKEN": "unused"},
        stdout=RELEASE_PR_NUMBER,
        files={"pyproject.toml": f'[project]\nname = "infrahub-sync"\nversion = "{version}"\n'},
    )


@pytest.mark.parametrize("version", CANONICAL_VERSIONS)
def test_the_tag_step_accepts_a_canonical_pep440_version(version: str) -> None:
    run = _decide_release(version)

    assert run.returncode == 0, run.output
    assert run.outputs == {"publish": "true", "version": version}


@pytest.mark.parametrize("version", NON_CANONICAL_VERSIONS)
def test_the_tag_step_refuses_a_non_canonical_version(version: str) -> None:
    run = _decide_release(version)

    assert run.returncode != 0
    assert "::error::" in run.output
    assert "publish" not in run.outputs


def _normalise_release_version(version: str) -> StepRun:
    """Run the release pull request's `normalize` step on a typed version."""
    _index, step = _step_running(prepare_release_steps(), "normalise the version", lambda s: s.get("id") == "normalize")
    return _run_step(str(step["run"]), {"INPUT_VERSION": version, "DRAFTED_VERSION": ""})


@pytest.mark.parametrize("version", CANONICAL_VERSIONS)
def test_the_release_pull_request_accepts_a_canonical_pep440_version(version: str) -> None:
    run = _normalise_release_version(version)

    assert run.returncode == 0, run.output
    assert run.outputs == {"version": version}


def test_the_release_pull_request_strips_one_leading_v() -> None:
    """A typed `v3.0.0a6` is the bare tag `3.0.0a6`; the strip is deliberate and predates the PEP 440 check."""
    run = _normalise_release_version("v3.0.0a6")

    assert run.returncode == 0, run.output
    assert run.outputs == {"version": "3.0.0a6"}


@pytest.mark.parametrize(
    "version", ["vv3.0.0", "3.0.0-alpha6", "3.0.0A6", "3.0.0.a6", "not-a-version", *UNTAGGABLE_VERSIONS]
)
def test_the_release_pull_request_refuses_a_non_canonical_version(version: str) -> None:
    run = _normalise_release_version(version)

    assert run.returncode != 0
    assert "::error::" in run.output
    assert "version" not in run.outputs


def test_the_release_trigger_passes_the_prerelease_flag_through() -> None:
    job = job_of(TRIGGER_RELEASE_WORKFLOW, "publish")

    assert called_workflow(job) == PUBLISH_WORKFLOW
    assert job["secrets"] == "inherit"
    assert job["with"] == {
        "publish": True,
        "version": "${{ github.ref_name }}",
        "prerelease": "${{ github.event.release.prerelease }}",
    }


@pytest.mark.parametrize("trigger", ["workflow_call", "workflow_dispatch"])
def test_the_publish_workflow_takes_a_prerelease_input(trigger: str) -> None:
    declared = triggers_of(PUBLISH_WORKFLOW)[trigger]["inputs"]["prerelease"]

    assert {key: declared.get(key) for key in ("type", "required", "default")} == {
        "type": "boolean",
        "required": False,
        "default": False,
    }


def test_the_package_upload_honours_the_publish_input() -> None:
    uploads_ = [
        step
        for step in job_of(PUBLISH_WORKFLOW, "publish_to_pypi")["steps"]
        if any(command in str(step.get("run", "")) for command in PACKAGE_UPLOAD)
    ]

    assert len(uploads_) == 1
    assert str(uploads_[0].get("if", "")).strip("${} ") == PUBLISH_GUARD


def docker_meta_step(what: str, matches: Callable[[dict], bool]) -> dict:
    return _step_running(job_of(PUBLISH_WORKFLOW, "docker_meta")["steps"], what, matches)[1]


def test_the_image_metadata_waits_for_the_package_and_pins_the_release_commit() -> None:
    """`ref` and the revision label are one SHA, which the image smoke test checks."""
    job = job_of(PUBLISH_WORKFLOW, "docker_meta")
    ref = docker_meta_step("set the ref", lambda step: step.get("id") == "ref")

    assert _needs(job) == ("publish_to_pypi",)
    assert ref["run"].strip() == 'echo "ref=${{ github.sha }}" >> "$GITHUB_OUTPUT"'
    assert job["outputs"] == {
        "tags": "${{ steps.meta.outputs.tags }}",
        "labels": "${{ steps.meta.outputs.labels }}",
        "ref": "${{ steps.ref.outputs.ref }}",
    }


def test_the_image_is_tagged_with_its_version_and_latest_only_by_decision() -> None:
    meta = docker_meta_step("compute the metadata", lambda step: _uses(step, METADATA_ACTION))
    latest = docker_meta_step("decide latest", lambda step: "releases/latest" in str(step.get("run", "")))
    declared = meta["with"]

    assert meta["id"] == "meta"
    assert declared["images"].strip() == "${{ vars.HARBOR_HOST }}/${{ github.repository }}"
    assert declared["tags"].strip() == "type=raw,value=${{ inputs.version }}"
    assert declared["flavor"].strip() == f"latest=${{{{ steps.{latest['id']}.outputs.latest }}}}"
    assert {line.strip() for line in declared["labels"].splitlines() if line.strip()} == {
        "org.opencontainers.image.source=${{ github.server_url }}/${{ github.repository }}",
        "org.opencontainers.image.version=${{ inputs.version }}",
        "org.opencontainers.image.revision=${{ github.sha }}",
    }
    assert latest["env"]["VERSION"] == "${{ inputs.version }}"
    assert latest["env"]["PRERELEASE"] == "${{ inputs.prerelease }}"


@pytest.mark.parametrize(
    ("prerelease", "github_latest", "expected"),
    [
        ("false", "3.0.0", "true"),
        ("false", "3.1.0", "false"),
        ("false", "", "false"),
        ("true", "3.0.0", "false"),
    ],
    ids=["stable-and-latest", "stable-backport", "no-release-yet", "prerelease"],
)
def test_latest_moves_only_for_a_stable_release_github_calls_latest(
    prerelease: str, github_latest: str, expected: str
) -> None:
    step = docker_meta_step("decide latest", lambda step: "releases/latest" in str(step.get("run", "")))

    argv, outputs = _run_with_stub(
        str(step["run"]), {"VERSION": "3.0.0", "PRERELEASE": prerelease}, stdout=github_latest
    )

    assert outputs["latest"] == expected
    if prerelease == "false":
        assert argv[:2] == ["api", "repos/opsmill/infrahub-sync/releases/latest"]
        assert "tag_name" in " ".join(argv[2:])


@pytest.mark.parametrize(
    ("stub_exit", "stderr", "ok"),
    [("1", "gh: Not Found (HTTP 404)", True), ("1", "gh: Server Error (HTTP 500)", False), ("1", "", False)],
    ids=["404-no-release", "500", "no-network"],
)
def test_only_a_404_reads_as_no_latest_release(stub_exit: str, stderr: str, *, ok: bool) -> None:
    """An auth failure or outage must stop the release, not quietly keep `latest` where it was."""
    step = docker_meta_step("decide latest", lambda step: "releases/latest" in str(step.get("run", "")))

    run = _run_step(
        str(step["run"]),
        {"VERSION": "3.0.0", "PRERELEASE": "false", "STUB_EXIT": stub_exit, "STUB_STDERR": stderr},
    )

    if ok:
        assert run.returncode == 0, run.output
        assert run.outputs["latest"] == "false"
    else:
        assert run.returncode != 0
        assert "::error::" in run.output
        assert "latest" not in run.outputs


def test_the_metadata_action_is_pinned_to_a_full_commit_sha_with_its_version() -> None:
    lines = [line for line in PUBLISH_WORKFLOW.read_text(encoding="utf-8").splitlines() if METADATA_ACTION in line]

    assert lines
    assert all(PINNED_USES.match(line) for line in lines), lines


def test_the_release_publishes_the_image_through_the_reusable_workflow() -> None:
    job = job_of(PUBLISH_WORKFLOW, "publish_docker_image")

    assert called_workflow(job) == DOCKER_IMAGE_WORKFLOW
    assert _needs(job) == ("docker_meta",)
    assert job["secrets"] == "inherit"
    assert job["with"] == {
        "publish": "${{ inputs.publish }}",
        "version": "${{ inputs.version }}",
        "ref": "${{ needs.docker_meta.outputs.ref }}",
        "tags": "${{ needs.docker_meta.outputs.tags }}",
        "labels": "${{ needs.docker_meta.outputs.labels }}",
    }


@pytest.mark.parametrize(
    ("caller", "job", "called"),
    [
        (PUBLISH_WORKFLOW, "publish_docker_image", DOCKER_IMAGE_WORKFLOW),
        (TRIGGER_RELEASE_WORKFLOW, "publish", PUBLISH_WORKFLOW),
    ],
    ids=["publish->image", "trigger->publish"],
)
def test_each_release_call_grants_what_the_called_workflow_requests(caller: Path, job: str, called: Path) -> None:
    """The generic case above only reads `trigger-*` callers; the release chain has one that is not."""
    granted = job_permissions(caller, job) or permissions(caller)

    assert granted, f"{caller.name} job {job} grants nothing explicitly, so signing gets no id-token"
    for asking in jobs(called):
        for scope, level in (job_permissions(called, asking) or permissions(called)).items():
            assert ACCESS[level] <= ACCESS[granted.get(scope, "none")], (
                f"{called.name} job {asking} requests {scope}: {level}, which {caller.name} job {job} does not grant"
            )


# The root `docker-compose.yml` names the release's image by version. The release
# pull request pins it (trigger-push-stable.yml), and the tag is refused for a file
# pinned to any other version (release-publish.yml).
PREPARE_RELEASE_WORKFLOW = WORKFLOWS / TWO_LINE_AUTOMATION
PIN_COMPOSE_COMMAND = 'uv run --no-sync invoke release.update-docker-compose --version "${VERSION}"'
VALIDATE_COMPOSE_COMMAND = 'uv run --no-sync invoke release.validate-docker-compose --version "${VERSION}"'
RELEASE_PR_GIT_ADD = re.compile(r"^\s*git add (?P<paths>.+)$", re.MULTILINE)


def prepare_release_steps() -> list[dict]:
    """Return the steps of the job that prepares the release pull request, in order."""
    return job_of(PREPARE_RELEASE_WORKFLOW, "prepare_release")["steps"]


def _syncs_dev_tools_before(steps: list[dict], index: int) -> bool:
    """Report whether the step at `index`, or one before it, installs the dev extra that carries `invoke`."""
    return any(
        "uv sync" in str(step.get("run")) and "--extra dev" in str(step.get("run")) for step in steps[: index + 1]
    )


def test_the_release_pull_request_pins_the_compose_image_after_the_lock() -> None:
    steps = prepare_release_steps()
    names = [step.get("name") for step in steps]
    pin, step = _step_running(steps, "pin the Compose image", lambda s: PIN_COMPOSE_COMMAND in str(s.get("run")))

    assert step["name"] == "Pin the Compose image to the release"
    assert names[pin - 1] == "Update lock file", "the pin runs right after the lock is refreshed"
    assert step["env"]["VERSION"] == "${{ steps.normalize.outputs.version }}"
    assert _syncs_dev_tools_before(steps, pin), "`uv run --no-sync invoke` needs the dev extra installed first"


def test_the_release_pull_request_commits_the_pinned_compose_file() -> None:
    _index, step = _step_running(
        prepare_release_steps(), "open the release pull request", lambda s: "git commit" in str(s.get("run"))
    )
    # A backslash at the end of a line continues the command; join it before reading the paths.
    added = RELEASE_PR_GIT_ADD.findall(re.sub(r"\\\n\s*", " ", str(step["run"])))

    assert len(added) == 1
    assert "docker-compose.yml" in added[0].split()
    assert "infrahub_sync/testcontainers/docker-compose.yml" in added[0].split()


def test_the_tag_is_refused_for_a_compose_file_pinned_to_another_version() -> None:
    steps = release_publish_steps()
    check, step = _step_running(
        steps, "validate the Compose pin", lambda s: VALIDATE_COMPOSE_COMMAND in str(s.get("run"))
    )
    create, _created = create_release_step()

    assert step["name"] == "Refuse a Compose file pinned to another version"
    assert check < create
    assert step["if"] == "steps.decide.outputs.publish == 'true'"
    assert step["env"]["VERSION"] == "${{ steps.decide.outputs.version }}"
    assert _syncs_dev_tools_before(steps, check), "`uv run --no-sync invoke` needs the dev extra installed first"


# --------------------------------------------------------------------------
# pull-request gate
# --------------------------------------------------------------------------
# A pull request that changes an image input builds and smoke-tests the image on
# both platforms through `ci-docker-image.yml`, publishing nothing and using no
# secret. The required check `Full qualification` always runs and passes when
# that build succeeded, or was skipped because no image input changed.
REQUIRED_JOB_NAME = "Full qualification"
IMAGE_CHANGES_JOB = "image-changes"
PR_IMAGE_JOB = "image"
IMAGE_INPUTS_FILTER = "image_inputs"
PATHS_FILTER_ACTION = "opsmill/paths-filter"
PR_IMAGE_REF = "${{ github.event.pull_request.head.sha || github.sha }}"
PR_IMAGE_TAG = "infrahub-sync:pr"
OCI_LABEL_KEYS = (
    "org.opencontainers.image.source",
    "org.opencontainers.image.version",
    "org.opencontainers.image.revision",
)
# Result pairs (image-changes, image) and whether the required check passes them.
REQUIRED_CHECK_VERDICTS = [
    ("success", "success", 0),
    ("success", "skipped", 0),
    ("success", "failure", 1),
    ("success", "cancelled", 1),
    ("failure", "skipped", 1),
    ("cancelled", "skipped", 1),
    ("skipped", "skipped", 1),
]


def pr_job(name: str) -> dict:
    """Return one job of the pull-request caller."""
    return job_of(DEVELOP_CALLER, name)


def required_check_script() -> tuple[dict, str]:
    """Return the required check's one step's environment and script."""
    steps = pr_job(REQUIRED_JOB)["steps"]
    assert len(steps) == 1, f"{REQUIRED_JOB} has {len(steps)} steps"
    return steps[0].get("env") or {}, str(steps[0]["run"])


FAST_CHECK_JOBS = ("linter", "tests", "uv-checker")


def _required_check_exit(changes: str, image: str, fast: dict[str, str] | None = None) -> tuple[int, str]:
    """Run the required check's script with each `needs.<job>.result` it reads set as given.

    A fast check not named in `fast` ends in `success`.
    """
    env, script = required_check_script()
    results = {
        f"${{{{ needs.{IMAGE_CHANGES_JOB}.result }}}}": changes,
        f"${{{{ needs.{PR_IMAGE_JOB}.result }}}}": image,
    }
    for check in FAST_CHECK_JOBS:
        results[f"${{{{ needs.{check}.result }}}}"] = (fast or {}).get(check, "success")
    bash = shutil.which("bash")
    assert bash, "a POSIX shell is needed to run the check the way the runner does"
    with tempfile.TemporaryDirectory() as scratch:
        result = subprocess.run(  # noqa: S603
            [bash, "-c", script],
            stdin=subprocess.DEVNULL,
            env={key: results.get(str(value), str(value)) for key, value in env.items()},
            cwd=scratch,
            capture_output=True,
            text=True,
            check=False,
            timeout=GUARD_TIMEOUT_SECONDS,
        )
    return result.returncode, result.stdout + result.stderr


def test_the_required_check_keeps_its_id_and_name() -> None:
    """Branch protection requires it by this name, so renaming it would need a coordinated change."""
    assert pr_job(REQUIRED_JOB)["name"] == REQUIRED_JOB_NAME


def test_the_required_check_always_runs_after_every_check_it_judges() -> None:
    """A skipped job satisfies a required check, so this one must run whatever the others did."""
    job = pr_job(REQUIRED_JOB)

    assert list(_needs(job)) == [IMAGE_CHANGES_JOB, PR_IMAGE_JOB, *FAST_CHECK_JOBS]
    assert job.get("if") == "${{ always() }}" or job.get("if") == "always()"


def test_the_required_check_reads_both_results_it_judges() -> None:
    env, _script = required_check_script()

    assert set(env.values()) >= {
        f"${{{{ needs.{IMAGE_CHANGES_JOB}.result }}}}",
        f"${{{{ needs.{PR_IMAGE_JOB}.result }}}}",
    }


@pytest.mark.parametrize("check", FAST_CHECK_JOBS)
@pytest.mark.parametrize(("result", "expected"), [("success", 0), ("skipped", 0), ("failure", 1), ("cancelled", 1)])
def test_the_required_check_refuses_a_failed_fast_check(check: str, result: str, expected: int) -> None:
    """Lint, unit tests, and the lock-file check block a merge through the one required check."""
    env, _script = required_check_script()
    assert f"${{{{ needs.{check}.result }}}}" in env.values(), f"{REQUIRED_JOB} does not read {check}"

    code, output = _required_check_exit("success", "success", {check: result})

    assert code == expected, f"{check}={result} exited {code}: {output!r}"


@pytest.mark.parametrize(("changes", "image", "expected"), REQUIRED_CHECK_VERDICTS)
def test_the_required_check_passes_only_a_built_or_skipped_image(changes: str, image: str, expected: int) -> None:
    """`skipped` passes only because the filter ran and found no image input."""
    code, _output = _required_check_exit(changes, image)

    assert code == expected, f"image-changes={changes}, image={image} exited {code}"


@pytest.mark.parametrize(
    ("changes", "image", "blamed"),
    [("failure", "skipped", IMAGE_CHANGES_JOB), ("success", "failure", PR_IMAGE_JOB)],
)
def test_each_refusal_names_the_job_that_failed(changes: str, image: str, blamed: str) -> None:
    code, output = _required_check_exit(changes, image)

    assert code == 1
    assert f"`{blamed}`" in output, f"the refusal does not name {blamed}: {output!r}"


def test_the_pull_request_image_call_builds_without_publishing_or_secrets() -> None:
    """Forks get the same check as internal branches, because nothing here needs a secret."""
    job = pr_job(PR_IMAGE_JOB)
    given = job.get("with") or {}

    assert called_workflow(job) == DOCKER_IMAGE_WORKFLOW
    assert given.get("publish") is False
    assert "secrets" not in job, f"{PR_IMAGE_JOB} passes secrets into a pull-request build"
    assert given.get("ref") == PR_IMAGE_REF
    assert given.get("tags") == PR_IMAGE_TAG


def test_the_pull_request_image_call_grants_no_write_beyond_the_signing_token() -> None:
    """`id-token` only because GitHub checks every called job, the skipped signing jobs included."""
    granted = job_permissions(DEVELOP_CALLER, PR_IMAGE_JOB)

    assert granted == {"contents": "read", "id-token": "write"}
    assert "actions" not in (granted or {})


def test_the_pull_request_image_labels_name_the_commit_it_builds() -> None:
    """The smoke test refuses a revision label naming any commit but the one checked out."""
    labels = str((pr_job(PR_IMAGE_JOB).get("with") or {}).get("labels", ""))
    pairs = dict(line.split("=", 1) for line in labels.strip().splitlines())

    assert tuple(pairs) == OCI_LABEL_KEYS
    assert pairs["org.opencontainers.image.source"] == "${{ github.server_url }}/${{ github.repository }}"
    assert pairs["org.opencontainers.image.revision"] == PR_IMAGE_REF
    assert f"needs.{IMAGE_CHANGES_JOB}.outputs.version" in pairs["org.opencontainers.image.version"]


def test_the_image_call_runs_only_when_an_image_input_changes() -> None:
    job = pr_job(PR_IMAGE_JOB)

    assert list(_needs(job)) == [IMAGE_CHANGES_JOB, "linter"]
    assert str(job.get("if", "")).strip() == f"needs.{IMAGE_CHANGES_JOB}.outputs.{IMAGE_INPUTS_FILTER} == 'true'"
    assert filter_patterns(IMAGE_INPUTS_FILTER), f"{IMAGE_INPUTS_FILTER} matches nothing"


def build_context_inputs() -> set[str]:
    """Return every path the Dockerfile copies out of the build context.

    Read from the Dockerfile rather than listed here, so a file that joins the
    build context is compared the moment it is added. `--from=` copies are
    excluded because they come from another stage or another image.
    """
    found: set[str] = set()
    # A `COPY` may continue across physical lines; join them so every source is read.
    joined = re.sub(r"\\[ \t]*\n", " ", DOCKERFILE.read_text(encoding="utf-8"))
    for line in joined.splitlines():
        parts = line.split()
        if not parts or parts[0].upper() != "COPY":
            continue
        arguments = [part for part in parts[1:] if not part.startswith("--")]
        if any(part.startswith("--from=") for part in parts[1:]) or len(arguments) < 2:
            continue
        # `COPY dir/ ./` and `COPY dir ./` copy the same tree, and a one-character class
        # such as `fronten[d]` (it lets a missing submodule reach the Dockerfile's own
        # message) names the same path as the character it holds.
        found.update(re.sub(r"\[(.)\]", r"\1", argument).rstrip("/") for argument in arguments[:-1])
    return found


def _named_by(path: str, patterns: set[str]) -> bool:
    """Whether a filter pattern names `path` exactly or as `<directory>/**` of a parent."""
    parts = path.split("/")
    return path in patterns or any(f"{'/'.join(parts[:length])}/**" in patterns for length in range(1, len(parts) + 1))


def test_the_image_filter_covers_every_input_the_dockerfile_copies() -> None:
    """A file the image is built from, that the filter does not name, skips the gate.

    `README.md` and `LICENSE.txt` are copied into the wheel's build, so a pull
    request touching only one of them changes the image.
    """
    patterns = set(filter_patterns(IMAGE_INPUTS_FILTER))
    inputs = build_context_inputs()

    assert inputs, "no COPY line in the Dockerfile reads from the build context"
    uncovered = sorted(name for name in inputs if not _named_by(name, patterns))
    assert not uncovered, f"the image is built from {uncovered}, which {IMAGE_INPUTS_FILTER} does not name"


def test_the_image_filter_covers_the_smoke_suite_and_its_image_helper() -> None:
    """The smoke suite imports `tests/docker_image.py` to name the image it runs against."""
    patterns = filter_patterns(IMAGE_INPUTS_FILTER)

    assert routed(REPO_ROOT / "tests" / "docker_image.py", patterns)
    assert routed(REPO_ROOT / "tests" / "image" / "test_image_artifact.py", patterns)
    assert routed(REPO_ROOT / VENDOR_CLIENT_TEST, patterns)


def test_the_filter_job_reads_the_image_inputs_filter_and_the_version() -> None:
    job = pr_job(IMAGE_CHANGES_JOB)
    filtering = [
        step for step in job.get("steps") or [] if str(step.get("uses", "")).startswith(f"{PATHS_FILTER_ACTION}@")
    ]

    assert len(filtering) == 1
    assert filtering[0]["with"]["filters"] == ".github/file-filters.yml"
    outputs = job.get("outputs") or {}
    assert outputs[IMAGE_INPUTS_FILTER] == f"${{{{ steps.{filtering[0]['id']}.outputs.{IMAGE_INPUTS_FILTER} }}}}"
    assert "version" in outputs


def test_the_tier_decision_and_its_label_triggers_are_gone() -> None:
    """Nothing heavy is left to opt into, so neither the decision job nor the label events remain."""
    declared = triggers_of(DEVELOP_CALLER)["pull_request"]

    assert "qualification" not in develop_jobs()
    assert not [name for name, job in develop_jobs().items() if "qualify" in (job.get("outputs") or {})]
    assert not {"labeled", "unlabeled"} & set(declared.get("types") or ())


# The guard reads pyproject.toml with tomllib and runs on Python 3.13; the uv stub
# runs it on this interpreter, where a refusal on 3.10 would only mean a failed import.
NEEDS_TOMLLIB = pytest.mark.skipif(sys.version_info < (3, 11), reason="the guard step runs on Python 3.13 (tomllib)")


def _refuse_untaggable_publish(version: str, declared: str = "3.0.0a6") -> StepRun:
    """Run the PyPI job's version guard against a pyproject that declares `declared`."""
    _index, step = _step_running(
        job_of(PUBLISH_WORKFLOW, "publish_to_pypi")["steps"],
        "guard the published version",
        lambda s: "the image cannot carry" in str(s.get("name", "")),
    )
    assert step.get("if") == "inputs.publish"
    return _run_step(
        str(step["run"]),
        {"VERSION": version},
        files={"pyproject.toml": f'[project]\nname = "infrahub-sync"\nversion = "{declared}"\n'},
    )


def test_the_version_guard_runs_before_anything_is_uploaded() -> None:
    steps = job_of(PUBLISH_WORKFLOW, "publish_to_pypi")["steps"]
    guard = next(i for i, step in enumerate(steps) if "the image cannot carry" in str(step.get("name", "")))
    upload = next(i for i, step in enumerate(steps) if "uv publish" in str(step.get("run", "")))

    assert guard < upload


@NEEDS_TOMLLIB
def test_the_version_guard_accepts_the_declared_version() -> None:
    run = _refuse_untaggable_publish("3.0.0a6")

    assert run.returncode == 0, run.output


@NEEDS_TOMLLIB
@pytest.mark.parametrize("version", ["", "3.0.0a5", "v3.0.0a6", "3.0.0a6+local"])
def test_the_version_guard_refuses_a_version_the_image_cannot_carry(version: str) -> None:
    """An empty, mismatched, prefixed or local version would upload a package and then fail the image."""
    run = _refuse_untaggable_publish(version, declared="3.0.0a6+local" if "+" in version else "3.0.0a6")

    assert run.returncode != 0
    assert "::error::" in run.output
    assert "Traceback" not in run.output, run.output


# ---------------------------------------------------------------------------
# The release notes name the image by digest (spec 015 FR-021, FR-022)
# ---------------------------------------------------------------------------

RELEASE_IDENTITY = r"^https://github\.com/opsmill/infrahub-sync/\.github/workflows/ci-docker-image\.yml@refs/tags/"
CONTAINER_IMAGE_PAGE = Path(__file__).resolve().parents[1] / "docs" / "docs" / "container-image.mdx"
STUB_GH = """#!/bin/sh
case "$1 $2" in
  "release view") cat "$STUB_BODY" ;;
  "release edit") shift 2; while [ "$#" -gt 0 ]; do
      if [ "$1" = "--notes-file" ]; then cp "$2" "$STUB_BODY"; fi; shift; done ;;
  *) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
"""


def test_only_the_two_jobs_that_edit_the_release_notes_of_the_publish_workflow_write() -> None:
    job = job_of(PUBLISH_WORKFLOW, "record_image")
    adapters = job_of(PUBLISH_WORKFLOW, "record_adapters")

    assert job["needs"] == "publish_docker_image"
    # A manual dispatch from a branch signs with the branch's identity, which the recorded
    # `cosign` commands refuse, so only a run for a tag records the image.
    assert job["if"] == "inputs.publish && inputs.version != '' && startsWith(github.ref, 'refs/tags/')"
    assert job_permissions(PUBLISH_WORKFLOW, "record_image") == {"contents": "write"}
    # The adapter section (decision K) is appended after the image section, never at the same
    # time, and only for a release of Sync at its tag.
    assert adapters["needs"] == "record_image"
    assert adapters["if"] == (
        "inputs.publish && inputs.version != '' && inputs.adapter == '' && startsWith(github.ref, 'refs/tags/')"
    )
    assert job_permissions(PUBLISH_WORKFLOW, "record_adapters") == {"contents": "write"}
    assert permissions(PUBLISH_WORKFLOW) == {"contents": "read"}
    writers = [
        name
        for name in jobs(PUBLISH_WORKFLOW)
        if (job_permissions(PUBLISH_WORKFLOW, name) or {}).get("contents") == "write"
    ]
    assert writers == ["record_image", "record_adapters"]


def test_the_release_trigger_grants_the_write_the_record_job_needs() -> None:
    assert job_permissions(TRIGGER_RELEASE_WORKFLOW, "publish") == {"contents": "write", "id-token": "write"}


def _record_image(tmp_path: Path, body: str, digest: str) -> subprocess.CompletedProcess[str]:
    (step,) = job_of(PUBLISH_WORKFLOW, "record_image")["steps"]
    bin_directory = tmp_path / "bin"
    bin_directory.mkdir(exist_ok=True)
    stub = bin_directory / "gh"
    stub.write_text(STUB_GH, encoding="utf-8")
    stub.chmod(0o755)
    notes = tmp_path / "notes.md"
    if not notes.exists():
        notes.write_text(body, encoding="utf-8")
    environment = {
        "PATH": f"{bin_directory}{os.pathsep}{os.environ['PATH']}",
        "STUB_BODY": str(notes),
        "REPOSITORY": "opsmill/infrahub-sync",
        "VERSION": "3.0.0",
        "DIGEST": digest,
    }
    bash = shutil.which("bash")
    assert bash is not None
    return subprocess.run(  # noqa: S603 -- the workflow's own step, against a stub gh
        [bash, "-c", step["run"]],
        stdin=subprocess.DEVNULL,
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_record_step_appends_the_digest_and_the_release_identity_once(tmp_path: Path) -> None:
    digest = "sha256:" + "a" * 64

    first = _record_image(tmp_path, "## Changelog\n\n- one change\n", digest)
    second = _record_image(tmp_path, "", digest)

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    notes = (tmp_path / "notes.md").read_text(encoding="utf-8")
    assert notes.startswith("## Changelog\n\n- one change\n")
    assert notes.count("## Container image") == 1
    assert f"docker pull registry.opsmill.io/opsmill/infrahub-sync:3.0.0@{digest}" in notes
    assert notes.count(f"--certificate-identity-regexp '{RELEASE_IDENTITY}'") == 3
    assert "verify-attestation --type spdxjson" in notes
    assert "verify-attestation --type cyclonedx" in notes


def test_the_record_step_refuses_a_missing_digest(tmp_path: Path) -> None:
    refused = _record_image(tmp_path, "notes\n", "")

    assert refused.returncode != 0
    assert "no manifest digest" in refused.stdout + refused.stderr


def test_the_documented_identity_is_the_release_notes_identity() -> None:
    text = CONTAINER_IMAGE_PAGE.read_text(encoding="utf-8")

    assert re.findall(r"--certificate-identity-regexp '([^']+)'", text) == [RELEASE_IDENTITY] * 3


# --------------------------------------------------------------------------
# release of one adapter (spec 031, FR-047, FR-077, FR-081, FR-082, SC-009)
# --------------------------------------------------------------------------
# trigger-adapter-release.yml releases one maintained adapter: it checks the name,
# the version and the tag, builds the prebuilt files with the one build code, sends
# the package to PyPI through workflow-publish.yml, and creates the tag
# `adapters/<name>/<version>` and a GitHub release at it with the files attached.
ADAPTER_RELEASE_WORKFLOW = WORKFLOWS / "trigger-adapter-release.yml"
CI_IMAGE_WORKFLOW = WORKFLOWS / "ci-docker-image.yml"
PUSH_STABLE_WORKFLOW = WORKFLOWS / "trigger-push-stable.yml"
ISOLATION_INDEX = "https://jawah.github.io/urllib3.future/isolation/simple/"
IMAGE_PLATFORMS = {"linux_x86_64", "linux_aarch64"}
PROVIDED_LIBRARIES_PATH = REPO_ROOT / "infrahub_sync" / "provided_libraries.json"


def _adapter_release_step(job: str, what: str, matches: Callable[[dict], bool]) -> tuple[int, dict]:
    return _step_running(job_of(ADAPTER_RELEASE_WORKFLOW, job)["steps"], what, matches)


def _image_python_tag() -> str:
    """Return the CPython tag of the Python of the Sync image, read from its base image."""
    match = re.search(r"^FROM python:(\d+)\.(\d+)-", DOCKERFILE.read_text(encoding="utf-8"), re.MULTILINE)
    assert match, "the Dockerfile names no python base image"
    return f"cp{match[1]}{match[2]}"


def test_an_adapter_release_is_dispatched_for_one_adapter_project() -> None:
    inputs = triggers_of(ADAPTER_RELEASE_WORKFLOW)["workflow_dispatch"]["inputs"]

    assert triggers(ADAPTER_RELEASE_WORKFLOW) == {"workflow_dispatch"}
    assert ADAPTER_RELEASE_WORKFLOW not in reachable_from_an_event()
    assert ADAPTER_RELEASE_WORKFLOW not in pull_request_reachable()
    assert inputs["adapter"]["type"] == "choice"
    assert inputs["adapter"]["required"] is True
    assert inputs["adapter"]["options"] == [project.name for project in adapter_tasks.adapter_projects()]
    assert inputs["version"] == {**inputs["version"], "type": "string", "required": True}
    assert concurrency_group(ADAPTER_RELEASE_WORKFLOW) == "adapter-release-${{ inputs.adapter }}"


def test_an_adapter_release_refuses_a_foreign_ref_before_anything_else() -> None:
    steps = job_of(ADAPTER_RELEASE_WORKFLOW, "check")["steps"]

    assert _refuses_a_foreign_ref(steps[0])
    for name, job in jobs(ADAPTER_RELEASE_WORKFLOW).items():
        if name != "check":
            assert "check" in _needs(job), f"{name} does not wait for the check of the ref"


def test_each_job_of_an_adapter_release_asks_for_the_least_access() -> None:
    assert permissions(ADAPTER_RELEASE_WORKFLOW) == {"contents": "read"}
    assert job_permissions(ADAPTER_RELEASE_WORKFLOW, "check") == {"contents": "read"}
    assert job_permissions(ADAPTER_RELEASE_WORKFLOW, "build_files") == {"contents": "read"}
    assert job_permissions(ADAPTER_RELEASE_WORKFLOW, "release") == {"contents": "write"}
    # GitHub refuses a call whose caller grants less than the jobs of the called workflow
    # request, the skipped image jobs included; the publish workflow itself reads only.
    assert job_permissions(ADAPTER_RELEASE_WORKFLOW, "publish_package") == {"contents": "write", "id-token": "write"}
    assert job_of(PUBLISH_WORKFLOW, "publish_adapter_packages")["permissions"] == {"contents": "read"}


def test_an_adapter_release_checks_the_adapter_the_version_and_a_new_tag() -> None:
    _index, step = _adapter_release_step("check", "check the release", lambda step: step.get("id") == "check")
    run = str(step["run"])

    assert step["env"] == {"ADAPTER": "${{ inputs.adapter }}", "VERSION": "${{ inputs.version }}"}
    assert "invoke release.check-adapter-release" in run
    assert '--adapter "${ADAPTER}" --version "${VERSION}" --output "${GITHUB_OUTPUT}"' in run
    assert 'TAG="adapters/${ADAPTER}/${VERSION}"' in run
    assert 'git rev-parse -q --verify "refs/tags/${TAG}"' in run
    assert job_of(ADAPTER_RELEASE_WORKFLOW, "check")["outputs"] == {
        "tag": "${{ steps.check.outputs.tag }}",
        "prerelease": "${{ steps.check.outputs.prerelease }}",
    }


def test_an_adapter_release_builds_with_the_one_build_code_for_the_image() -> None:
    job = job_of(ADAPTER_RELEASE_WORKFLOW, "build_files")
    _index, step = _adapter_release_step(
        "build_files", "build the file", lambda step: "infrahub-sync adapters build" in str(step.get("run"))
    )
    run = str(step["run"])
    environment = load(ADAPTER_RELEASE_WORKFLOW)["env"]
    provided = yaml.safe_load(PROVIDED_LIBRARIES_PATH.read_text(encoding="utf-8"))

    assert set(job["strategy"]["matrix"]["platform"]) == IMAGE_PLATFORMS
    assert job["env"]["PLATFORM"] == "${{ matrix.platform }}"
    assert 'uv run --no-sync infrahub-sync adapters build "adapters/${ADAPTER}"' in run
    assert '--platform "${PLATFORM}"' in run
    assert '--python-tag "${PYTHON_TAG}"' in run
    assert f'--additional-index "${{{ISOLATION_INDEX_VARIABLE}}}"' in run
    assert environment["PYTHON_TAG"] == _image_python_tag() == provided["python_tag"]
    assert environment[ISOLATION_INDEX_VARIABLE] == ISOLATION_INDEX
    assert f"--additional-index {ISOLATION_INDEX}" in DOCKERFILE.read_text(encoding="utf-8")
    assert "sha256sum --check --strict" in run


def test_an_adapter_release_publishes_its_package_through_the_one_route_to_pypi() -> None:
    job = job_of(ADAPTER_RELEASE_WORKFLOW, "publish_package")

    assert called_workflow(job) == PUBLISH_WORKFLOW
    assert set(_needs(job)) == {"check", "build_files"}
    assert job["with"] == {"adapter": "${{ inputs.adapter }}", "version": "${{ inputs.version }}", "publish": True}
    assert job["secrets"] == "inherit"


def test_the_tag_and_the_github_release_come_after_the_package() -> None:
    job = job_of(ADAPTER_RELEASE_WORKFLOW, "release")

    assert set(_needs(job)) == {"check", "build_files", "publish_package"}


def _run_adapter_release(tmp_path: Path, files: dict[str, bytes], prerelease: str = "false") -> StepRun:
    """Run the step that creates the adapter release with `files` downloaded, keyed `<artifact>/<file>`."""
    _index, step = _adapter_release_step(
        "release", "create the release", lambda step: "gh release create" in str(step.get("run"))
    )
    for relative, content in files.items():
        path = tmp_path / "downloaded" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    environment = {
        "ADAPTER": "netbox",
        "VERSION": "1.5.0",
        "TAG": "adapters/netbox/1.5.0",
        "PRERELEASE": prerelease,
        "REPOSITORY": "opsmill/infrahub-sync",
        "RUNNER_TEMP": str(tmp_path),
    }
    return _run_step(str(step["run"]), environment)


def test_an_adapter_release_attaches_one_py3_any_file_and_never_takes_latest(tmp_path: Path) -> None:
    name = "netbox-1.5.0-py3-any.adapter.zip"
    run = _run_adapter_release(
        tmp_path, {f"adapter-file-linux_x86_64/{name}": b"same", f"adapter-file-linux_aarch64/{name}": b"same"}
    )

    assert run.returncode == 0, run.output
    assert run.argv[:3] == ["release", "create", "adapters/netbox/1.5.0"]
    assert run.argv[run.argv.index("--target") + 1] == "0" * 40
    assert "--latest=false" in run.argv
    assert "--prerelease" not in run.argv
    assert [Path(arg).name for arg in run.argv if arg.endswith(".adapter.zip")] == [name]


def test_an_adapter_release_attaches_one_file_for_each_processor_type(tmp_path: Path) -> None:
    amd64 = "ipfabricsync-1.5.0-cp313-linux_x86_64.adapter.zip"
    arm64 = "ipfabricsync-1.5.0-cp313-linux_aarch64.adapter.zip"
    run = _run_adapter_release(
        tmp_path,
        {f"adapter-file-linux_x86_64/{amd64}": b"amd64", f"adapter-file-linux_aarch64/{arm64}": b"arm64"},
        prerelease="true",
    )

    assert run.returncode == 0, run.output
    assert sorted(Path(arg).name for arg in run.argv if arg.endswith(".adapter.zip")) == sorted([amd64, arm64])
    assert "--prerelease" in run.argv
    assert "--latest=false" in run.argv


def test_an_adapter_release_refuses_two_different_files_of_one_name(tmp_path: Path) -> None:
    name = "netbox-1.5.0-py3-any.adapter.zip"
    run = _run_adapter_release(
        tmp_path, {f"adapter-file-linux_x86_64/{name}": b"one", f"adapter-file-linux_aarch64/{name}": b"two"}
    )

    assert run.returncode != 0
    assert f"different files named {name}" in run.output
    assert run.argv == [], "no tag and no release are created"


@pytest.mark.parametrize("project", adapter_tasks.adapter_projects(), ids=lambda project: project.name)
def test_the_release_tag_of_each_adapter_is_a_reference_of_an_adapter_source(project: Path) -> None:
    """An administrator installs a released version from an adapter source at its tag (FR-020)."""
    version = re.search(r'^version = "([^"]+)"', (project / "pyproject.toml").read_text(encoding="utf-8"), re.MULTILINE)
    assert version

    tag = release_tasks.adapter_release_tag(project.name, version[1])

    assert tag == f"adapters/{project.name}/{version[1]}"
    assert reference_refusal(tag) is None
    assert not fnmatch(tag, PREVIOUS_SYNC_TAG_PATTERN), "the tag of an adapter is never the previous tag of Sync"


# --------------------------------------------------------------------------
# an adapter release and the release route of Sync
# --------------------------------------------------------------------------
PREVIOUS_SYNC_TAG_PATTERN = "[0-9]*"


def test_the_release_route_of_sync_ignores_a_release_at_an_adapter_tag() -> None:
    assert job_of(TRIGGER_RELEASE_WORKFLOW, "publish")["if"] == "${{ !startsWith(github.ref_name, 'adapters/') }}"


def test_the_previous_tag_of_sync_is_never_an_adapter_tag() -> None:
    steps = job_of(PUSH_STABLE_WORKFLOW, "prepare_release")["steps"]
    (step,) = [step for step in steps if step.get("id") == "previoustag"]

    assert step["with"]["pattern"] == PREVIOUS_SYNC_TAG_PATTERN
    assert fnmatch("3.0.0", PREVIOUS_SYNC_TAG_PATTERN)
    assert not fnmatch("adapters/netbox/1.5.0", PREVIOUS_SYNC_TAG_PATTERN)


# --------------------------------------------------------------------------
# the adapter packages and the adapter section of a Sync release (FR-077, decision K)
# --------------------------------------------------------------------------


@pytest.mark.parametrize("event", ["workflow_dispatch", "workflow_call"])
def test_the_publish_workflow_takes_one_adapter_as_an_input(event: str) -> None:
    declared = triggers_of(PUBLISH_WORKFLOW)[event]["inputs"]["adapter"]

    assert declared["type"] == "string"
    assert isinstance(declared["default"], str)
    assert not declared["default"], "an empty adapter publishes Sync and its image"


def test_a_release_of_one_adapter_publishes_neither_sync_nor_its_image() -> None:
    """The image jobs need the Sync package job, so they are skipped with it."""
    assert job_of(PUBLISH_WORKFLOW, "publish_to_pypi")["if"] == "inputs.adapter == ''"
    assert _needs(job_of(PUBLISH_WORKFLOW, "docker_meta")) == ("publish_to_pypi",)
    assert "publish_to_pypi" in _ancestors(
        "record_adapters", {name: _needs(job) for name, job in jobs(PUBLISH_WORKFLOW).items()}
    )


def test_the_adapter_packages_are_published_by_the_mechanism_of_the_sync_package() -> None:
    job = job_of(PUBLISH_WORKFLOW, "publish_adapter_packages")
    (sync_upload,) = [step for step in job_of(PUBLISH_WORKFLOW, "publish_to_pypi")["steps"] if _publishes(step)]
    (upload,) = [step for step in job["steps"] if _publishes(step)]
    (build,) = [step for step in job["steps"] if "uv build" in str(step.get("run"))]

    # Runs after the Sync package in a Sync release, and alone when that job is skipped.
    assert job["needs"] == "publish_to_pypi"
    assert job["if"] == "${{ !cancelled() && !failure() }}"
    assert upload["if"] == "inputs.publish"
    assert upload["env"]["UV_PUBLISH_TOKEN"] == sync_upload["env"]["UV_PUBLISH_TOKEN"]
    assert 'uv publish --check-url https://pypi.org/simple/ "${FILES[@]}"' in upload["run"]
    assert 'uv build --no-sources "${project}" --out-dir "${OUTPUT}"' in build["run"]
    assert 'PROJECTS=("adapters/${ADAPTER}")' in build["run"]
    assert "PROJECTS=(adapters/*/)" in build["run"]
    assert '[ "${DECLARED}" != "${VERSION}" ]' in build["run"]
    assert "https://pypi.org/pypi/${NAME}/${DECLARED}/json" in build["run"]


def test_the_image_build_hands_its_adapter_list_to_the_release_notes() -> None:
    steps = job_of(CI_IMAGE_WORKFLOW, "build")["steps"]
    (read,) = [step for step in steps if "image_adapters.json" in str(step.get("run"))]
    (upload,) = [step for step in steps if str(step.get("with", {}).get("name", "")).startswith("image-adapters-")]

    assert read["if"] == upload["if"] == "steps.check.outputs.skip == 'false' && inputs.publish"
    assert 'docker cp "${CONTAINER}:/opt/infrahub-sync/image_adapters.json"' in read["run"]
    assert "docker create infrahub-sync:smoke" in read["run"]
    assert upload["with"]["name"] == "image-adapters-${{ matrix.platform == 'linux/amd64' && 'amd64' || 'arm64' }}"


def test_the_release_notes_name_the_adapter_versions_of_the_image() -> None:
    steps = job_of(PUBLISH_WORKFLOW, "record_adapters")["steps"]
    (download,) = [step for step in steps if str(step.get("uses", "")).startswith("actions/download-artifact@")]
    (released,) = [step for step in steps if "gh release download" in str(step.get("run"))]
    (notes,) = [step for step in steps if "invoke release.adapter-notes-section" in str(step.get("run"))]

    assert download["with"]["pattern"] == "image-adapters-*"
    assert "git tag --list 'adapters/*/*'" in released["run"]
    assert "--pattern '*-py3-any.adapter.zip' --pattern '*-linux_x86_64.adapter.zip'" in released["run"]
    for platform, artifact in (("linux/amd64", "amd64"), ("linux/arm64", "arm64")):
        assert (
            f'--image-list "{platform}=${{RUNNER_TEMP}}/image-adapters/image-adapters-{artifact}/image_adapters.json"'
            in notes["run"]
        )
    assert '--released "${RUNNER_TEMP}/released"' in notes["run"]
    assert f"grep -q '^{release_tasks.ADAPTER_NOTES_HEADING}$' release-body.md" in notes["run"]
    assert 'gh release edit "${VERSION}"' in notes["run"]


@pytest.mark.parametrize(
    ("drafted_from", "drafted", "admitted"),
    [("adapters/netbox/1.5.0", "1.5.1", False), ("3.0.0", "3.0.1", True), ("", "0.0.1", True)],
    ids=["after-an-adapter-release", "after-a-sync-release", "no-release-yet"],
)
def test_the_labels_never_draft_a_sync_version_from_an_adapter_release(
    drafted_from: str, drafted: str, *, admitted: bool
) -> None:
    """The drafter reads `1.5.0` out of `adapters/netbox/1.5.0` and would prepare Sync `1.5.1`."""
    _index, step = _step_running(prepare_release_steps(), "normalise the version", lambda s: s.get("id") == "normalize")

    run = _run_step(str(step["run"]), {"INPUT_VERSION": "", "DRAFTED_VERSION": drafted, "DRAFTED_FROM": drafted_from})
    typed = _run_step(
        str(step["run"]), {"INPUT_VERSION": "3.1.0", "DRAFTED_VERSION": drafted, "DRAFTED_FROM": drafted_from}
    )

    assert step["env"]["DRAFTED_FROM"] == "${{ steps.version.outputs.current-version }}"
    assert (run.returncode == 0) is admitted, run.output
    assert run.outputs == ({"version": drafted} if admitted else {})
    assert typed.returncode == 0, typed.output
    assert typed.outputs == {"version": "3.1.0"}, "a typed version is the maintainer's decision"


def _build_adapter_packages(adapter: str, version: str, status: str) -> StepRun:
    """Run the step that builds the adapter packages, with PyPI answering `status` for every version."""
    (step,) = [
        step
        for step in job_of(PUBLISH_WORKFLOW, "publish_adapter_packages")["steps"]
        if "uv build" in str(step.get("run"))
    ]
    files = {"adapters/netbox/pyproject.toml": '[project]\nname = "infrahub-sync-netbox"\nversion = "1.5.0"\n'}
    if sys.version_info < (3, 11):
        # The step runs `uv run --python 3.13 python`, and `uv` is stubbed with the interpreter of
        # this test run, which is 3.10 in the Python 3.10 legs and has no `tomllib`. `python -c`
        # imports first from its working directory, so this module gives the step the same parser
        # from `tomli`, which pytest requires on 3.10. On 3.11 or later the step reads the standard one.
        files["tomllib.py"] = "from tomli import TOMLDecodeError, load, loads  # noqa: F401\n"
    return _run_step(
        str(step["run"]),
        {"ADAPTER": adapter, "VERSION": version, "RUNNER_TEMP": "."},
        status,
        stubs=("curl",),
        files=files,
    )


@pytest.mark.parametrize("adapter", ["netbox", ""], ids=["one-adapter", "sync-release"])
def test_a_version_that_pypi_holds_is_not_built_again(adapter: str) -> None:
    run = _build_adapter_packages(adapter, "1.5.0", "200")

    assert run.returncode == 0, run.output
    assert "PyPI holds infrahub-sync-netbox 1.5.0 already" in run.output
    assert run.argv[-1] == "https://pypi.org/pypi/infrahub-sync-netbox/1.5.0/json"


def test_a_release_of_one_adapter_refuses_another_version_than_its_project() -> None:
    run = _build_adapter_packages("netbox", "1.6.0", "404")

    assert run.returncode != 0
    assert "adapters/netbox states the version 1.5.0, not 1.6.0" in run.output
    assert run.argv == [], "PyPI is not asked about a refused version"


def test_an_unexpected_answer_of_pypi_stops_the_build() -> None:
    run = _build_adapter_packages("", "3.1.0", "503")

    assert run.returncode != 0
    assert "PyPI answered 503 for infrahub-sync-netbox 1.5.0" in run.output


def test_the_adapter_lists_of_the_image_are_attached_to_the_sync_release(tmp_path: Path) -> None:
    """contracts/adapter-file.md: the list is attached to each Sync release, one for each processor type."""
    steps = job_of(PUBLISH_WORKFLOW, "record_adapters")["steps"]
    notes = next(index for index, step in enumerate(steps) if "release.adapter-notes-section" in str(step.get("run")))
    attach = next(index for index, step in enumerate(steps) if "gh release upload" in str(step.get("run")))
    for arch in ("amd64", "arm64"):
        listed = tmp_path / "image-adapters" / f"image-adapters-{arch}" / "image_adapters.json"
        listed.parent.mkdir(parents=True)
        listed.write_text(f'{{"image_adapters": [], "arch": "{arch}"}}', encoding="utf-8")

    run = _run_step(
        str(steps[attach]["run"]),
        {"VERSION": "3.1.0", "REPOSITORY": "opsmill/infrahub-sync", "RUNNER_TEMP": str(tmp_path)},
    )

    assert notes < attach, "the lists are checked against the adapter projects before they are attached"
    assert run.returncode == 0, run.output
    assert run.argv[:3] == ["release", "upload", "3.1.0"]
    assert "--clobber" in run.argv
    attached = [Path(arg) for arg in run.argv if arg.endswith(".json")]
    assert [path.name for path in attached] == ["image_adapters.linux-amd64.json", "image_adapters.linux-arm64.json"]
    assert [path.read_text(encoding="utf-8") for path in attached] == [
        '{"image_adapters": [], "arch": "amd64"}',
        '{"image_adapters": [], "arch": "arm64"}',
    ]
