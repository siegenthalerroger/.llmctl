"""Move each package's pinned upstreams, and show what arrived. Commits nothing.

Per package: `apm update` where the upstream publishes an annotated semver tag,
a HEAD bump where it publishes none (the case `apm update` cannot move at all),
then an install, a check that the lockfile followed, and -- for every pin that
moved -- the upstream's own diff filtered to the path this repo consumes,
whether the upstream was transferred, archived or created after the old pin,
plus `apm audit` over what was materialised.

Reading that diff is the job this command exists to set up, and it is the half
that is not automatable: see the meta-update-repo skill and its safety-review
reference. Nothing here is committed, so a blocking finding is reverted with
`git checkout -- packages/<dir>`.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Final, NamedTuple

import typer
from ruamel.yaml import YAML

from . import gen_notices
from .core import cli_options, pins, proc, workspace, yaml_io
from .core import github as core_github
from .core.cli_options import Log
from .core.errors import LlmctlError, WorkspaceError
from .core.git import git
from .core.pins import label
from .core.workspace import Package


# `via` is how the pin moved: what `apm update` did, or the manual HEAD bump for
# an upstream it can never move.
class Moved(NamedTuple):
    """One pin that moved, and how it moved."""

    package: str
    key: tuple[str, str]
    before: str
    after: str
    via: str


VIA_APM: Final = "apm update"
VIA_HEAD: Final = "HEAD, untagged upstream"
VIA_UNKNOWN: Final = "source unknown, tag listing failed"

SEMVER_TAG_RE = re.compile(r"^refs/tags/v?\d+\.\d+\.\d+\^\{\}$")


def tail(result: proc.TextResult, lines: int = 8) -> str:
    """The last few non-blank lines of a command's output, for an error message."""
    text = (result.stdout or "") + (result.stderr or "")
    return "\n".join([line for line in text.split("\n") if line.strip()][-lines:])


def remote_url(key: tuple[str, str]) -> str:
    return f"https://github.com/{key[0]}"


def has_annotated_semver_tag(key: tuple[str, str]) -> bool:
    """Does this upstream publish a tag `apm update` could move a SHA pin to?

    `apm update` resolves a full-SHA pin only to the commit behind the latest
    *annotated* semver tag. `git ls-remote --tags` dereferences an annotated tag
    into a second `^{}` row, which is exactly that distinction. A listing that
    fails is not an upstream with no tags, so it is refused rather than answered.
    """
    result = proc.run_text(["git", "ls-remote", "--tags", remote_url(key)])
    if result.returncode != 0:
        raise WorkspaceError(
            "{}: git ls-remote --tags failed: {}".format(label(key), (result.stderr or "").strip())
        )
    return any(
        SEMVER_TAG_RE.match(line.split("\t")[-1].strip())
        for line in result.stdout.split("\n")
        if "\t" in line
    )


def remote_head(key: tuple[str, str]) -> str:
    """The commit the upstream's default branch is on."""
    result = proc.run_text(["git", "ls-remote", remote_url(key), "HEAD"])
    if result.returncode != 0:
        raise WorkspaceError(
            "git ls-remote {} failed: {}".format(remote_url(key), (result.stderr or "").strip())
        )
    head = result.stdout.split("\t")[0].strip()
    if not pins.SHA_RE.match(head):
        raise WorkspaceError(f"{label(key)}: unreadable HEAD from git ls-remote")
    return head


def pins_at_head(ws: Path, directory: str) -> dict:
    """The pins as committed, which is the baseline every move is measured from."""
    committed = git(["show", f"HEAD:packages/{directory}/apm.yml"], ws, check=False)
    if not committed:
        return {}
    return pins.pins_of(YAML(typ="safe").load(committed) or {})


def rewrite_pin(manifest_path: Path, key: tuple[str, str], new_sha: str) -> None:
    """Move one pin in place -- the `#sha` or an object's `ref:` -- keeping every comment."""
    data = yaml_io.read_yaml(manifest_path)
    deps = (data.get("dependencies") or {}).get("apm") or []
    for index, spec in enumerate(deps):
        if pins.pin_of(spec)[0] != key:
            continue
        if isinstance(spec, str):
            location, _, _ = spec.partition("#")
            deps[index] = f"{location}#{new_sha}"
        else:
            spec["ref"] = new_sha
        yaml_io.write_yaml(manifest_path, data)
        return
    raise WorkspaceError(f"{manifest_path}: no pin to rewrite for {label(key)}")


def clean_install_output(package_path: Path) -> None:
    """Drop what `apm install` deployed beside the package; keep the lockfile."""
    for name in workspace.INSTALL_OUTPUT:
        target = package_path / name
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)
        elif target.exists():
            target.unlink()


def bump_untagged(
    manifest_path: Path, before: dict[tuple[str, str], str], log: Log
) -> tuple[set[tuple[str, str]], list[str]]:
    """Move each pin `apm update` left alone to HEAD, if its upstream publishes no annotated tag.

    Returns the keys moved and the tag listings that failed. A failed listing leaves
    its pin where it is and asks for no HEAD: HEAD is the answer only for an upstream
    known to publish no tags.
    """
    bumped: set[tuple[str, str]] = set()
    lookup_problems: list[str] = []
    current = pins.pins_of(yaml_io.read_yaml(manifest_path))
    for key, sha in current.items():
        if before.get(key, "").lower() != sha.lower():
            continue
        try:
            if has_annotated_semver_tag(key):
                continue
        except WorkspaceError as err:
            lookup_problems.append(str(err))
            log(f"       {err}")
            continue
        head = remote_head(key)
        if head.lower() == sha.lower():
            continue
        rewrite_pin(manifest_path, key, head)
        log(f"       {label(key)}: no annotated tag upstream, moved to HEAD {head[:12]}")
        bumped.add(key)
    return bumped, lookup_problems


def update_package(
    ws: Path, package: Package, review_only: bool, log: Log = print
) -> tuple[list[Moved], bool, str]:
    """Move this package's pins as far as they go.

    Returns what moved, whether anything was materialised, and what could not be
    done -- a pin `apm update` refused is reported, never quietly bumped to HEAD,
    because HEAD is not the tag its upstream publishes.
    """
    before = pins_at_head(ws, package.directory)
    manifest_path = package.worktree_path / "apm.yml"

    problems: list[str] = []
    bumped: set[tuple[str, str]] = set()
    if not review_only:
        result = proc.apm(["update", "--yes", "--target", "claude"], package.worktree_path)
        if result.returncode != 0:
            # It writes the manifest only after resolving every pin, so a
            # failure leaves the package as it was. Report it and carry on with
            # the rest: one upstream APM cannot express must not stop the audit
            # of the others. Known case on APM 0.39.2 to 1.0.0: two or more
            # subpaths of one repo pinned at the same commit, with the owner/repo
            # written in mixed case ("Expected exactly one apm.yml entry").
            problems.append("apm update: %s" % (tail(result, 2) or "failed"))
            log(f"       {problems[-1]}")
        else:
            log("       apm update: %s" % (last_summary(result) or "no change"))

        bumped, lookup_problems = bump_untagged(manifest_path, before, log)
        problems += lookup_problems
        if bumped:
            result = proc.apm(["install", "--target", "claude"], package.worktree_path)
            if result.returncode != 0:
                raise WorkspaceError(
                    f"apm install failed in packages/{package.directory}\n{tail(result)}"
                )

    after = pins.pins_of(yaml_io.read_yaml(manifest_path))
    lock = pins.read_lock(package.worktree_path / "apm.lock.yaml")
    drift = pins.diff_pins(
        after,
        pins.locked_of(lock or {}),
        gone="%s is pinned but not in the lockfile",
        new="%s is locked but no longer declared",
        moved="%s is pinned at %s but locked at %s",
    )
    if drift:
        raise WorkspaceError(
            "packages/{}: the lockfile does not match the manifest after updating "
            "({}). Run `apm install` there and check what it did".format(
                package.directory, "; ".join(drift)
            )
        )

    moved = []
    for key, sha in after.items():
        if key in before and before[key].lower() != sha.lower():
            try:
                untagged = key in bumped or (review_only and not has_annotated_semver_tag(key))
                via = VIA_HEAD if untagged else VIA_APM
            except WorkspaceError as err:
                problems.append(str(err))
                via = VIA_UNKNOWN
            moved.append(Moved(package.directory, key, before[key], sha, via))
    return moved, not review_only, "; ".join(problems)


def last_summary(result: proc.TextResult) -> str:
    """APM's own closing line, which says what it did."""
    lines = [line.strip() for line in (result.stdout or "").split("\n") if line.strip()]
    for line in reversed(lines):
        if "Updated" in line or "up to date" in line or "No changes" in line:
            return line.lstrip("[*i+] ")
    return ""


def audit(package: Package, log: Log = print) -> None:
    """Scan what was materialised for hidden Unicode and integrity drift.

    `apm approve` gates execution, not content, and a pin fixes which content
    arrives rather than what it does. This is the deterministic half of looking:
    the rest is reading the diff below.
    """
    result = proc.apm(["audit", "--ci", "--no-policy", "--no-fail-fast"], package.worktree_path)
    if result.returncode == 0:
        log("       audit: clean")
    else:
        log(f"       audit: FINDINGS -- read them before committing\n{tail(result, 14)}")


def identity_findings(requested: str, repository: dict, pinned_at: str) -> list[str]:
    """What about an upstream's identity changed since the commit it was pinned at.

    `requested` is the `owner/repo` the pin names; `repository` is GitHub's
    metadata for it, fetched with redirects followed; `pinned_at` is the date of
    the old pinned commit, or "" when it could not be read. Three signs are
    answerable from those alone:

    - transfer or rename: GitHub redirects the old name, so `full_name` differs;
    - archive: `archived` is set, so nobody is maintaining what arrives;
    - older history in a newer repository: the repository was created after the
      pinned commit. A re-created repository, a re-pushed fork and a name taken
      over by someone else all look like this; the timestamps cannot tell them
      apart, so it is evidence to establish, not a verdict.

    An archive that was lifted again is not visible in the API, so a revival
    stays a row of the safety review.
    """
    findings = []
    full_name = str(repository.get("full_name") or "")
    shown = full_name or requested
    if full_name and full_name.lower() != requested.lower():
        findings.append(
            f"{requested} now resolves to {full_name}: transferred or renamed. "
            "Check who owns it now before trusting what arrived, and repoint the pin."
        )
    if repository.get("archived"):
        findings.append(f"{shown} is archived.")
    created = str(repository.get("created_at") or "")
    if not pinned_at:
        findings.append(
            "creation-date check unavailable: the old pin's commit date could not be read."
        )
    elif created and core_github.parse_date(created) > core_github.parse_date(pinned_at):
        findings.append(
            f"{shown} was created {created[:10]}, after the pinned commit ({pinned_at[:10]}): "
            "its history is older than the repository. Establish whether it was re-created, "
            "re-pushed or taken over before reading the diff."
        )
    return findings


def pinned_commit_date(
    client: core_github.GitHub, owner: str, repo: str, sha: str, compared: dict | None
) -> str:
    """The old pin's commit date: from the compare payload, else from the commit itself."""
    base = (compared or {}).get("base_commit") or {}
    date = str(((base.get("commit") or {}).get("committer") or {}).get("date") or "")
    if date:
        return date
    try:
        commit = client.get(f"/repos/{owner}/{repo}/commits/{sha}", ok_404=True, missing=(404, 422))
    except core_github.ApiError:
        return ""
    return str((((commit or {}).get("commit") or {}).get("committer") or {}).get("date") or "")


def show_identity(
    client: core_github.GitHub,
    owner: str,
    repo: str,
    before: str,
    compared: dict | None,
    log: Log = print,
) -> None:
    """Log what `identity_findings` reports for one moved pin.

    Runs whether or not the compare request succeeded: a replacement upstream
    that no longer holds the old commit fails the compare, and that is when the
    identity matters most.
    """
    try:
        repository = client.repository(owner, repo)
    except core_github.ApiError as exc:
        log(f"    could not read the repository's identity: {exc}")
        return
    pinned_at = pinned_commit_date(client, owner, repo, before, compared)
    for finding in identity_findings(f"{owner}/{repo}", repository, pinned_at):
        log(f"    !! identity: {finding}")


def show_diff(
    client: core_github.GitHub | None, move: Moved, max_files: int, log: Log = print
) -> None:
    """The upstream's own diff for one moved pin, filtered to what we consume."""
    owner, _, repo = move.key[0].partition("/")
    path = move.key[1]
    log(
        f"\n=== {move.package}: {label(move.key)}\n"
        f"    {move.before[:12]} -> {move.after[:12]} ({move.via})"
    )
    if not client:
        log("    no GitHub token, so no diff. Set GITHUB_TOKEN or run `gh auth login`.")
        return
    try:
        payload = client.compare(owner, repo, move.before, move.after)
    except core_github.ApiError as exc:
        show_identity(client, owner, repo, move.before, None, log)
        log(f"    could not compare: {exc}")
        return

    show_identity(client, owner, repo, move.before, payload, log)
    commits = payload.get("commits") or []
    log(f"    {len(commits)} commit(s) upstream:")
    for commit in commits:
        log(
            "      {} {}".format(
                commit["sha"][:10], commit["commit"]["message"].split("\n")[0][:90]
            )
        )

    files = [
        f for f in payload.get("files") or [] if not path or f.get("filename", "").startswith(path)
    ]
    if not files:
        log(
            f"    no file under {path or 'the repository root'} changed -- "
            f"the bump is outside what this repo consumes"
        )
        return
    log(f"    {len(files)} file(s) changed under {path or '/'}:")
    for changed in files[:max_files]:
        log(
            "\n--- {} ({}, +{}/-{})".format(
                changed.get("filename"),
                changed.get("status"),
                changed.get("additions"),
                changed.get("deletions"),
            )
        )
        log(changed.get("patch") or "    (no textual patch: binary or too large)")
    if len(files) > max_files:
        log(f"\n    ... and {len(files) - max_files} more file(s); raise --max-files to see them")


def check_licences(ws: Path, client: core_github.GitHub | None, log: Log = print) -> None:
    """Has any upstream relicensed since its terms were recorded?

    Part of updating rather than of the gates: the licences gate checks that the
    recorded terms are consistent with what each file claims, which stays true
    while the upstream itself quietly changes. Only asking upstream catches that,
    and a bump is when it matters.
    """
    licenses = gen_notices.read_license_map(ws / "dependency-licenses.yml")
    if not licenses or not client:
        return
    drift = [row for row in gen_notices.relicensing(licenses, client) if row.status == "drift"]
    if not drift:
        return
    log(f"\n{len(drift)} upstream licence(s) may have changed:")
    for row in drift:
        log(f"  {row.key:<44} recorded {row.recorded}, GitHub now reports {row.reported}")
    log(
        "  Re-read their LICENSE, update dependency-licenses.yml, and re-check "
        "any local `fidelity` that depends on it."
    )


def preview(packages: Sequence[Package], log: Log = print) -> None:
    """What would move, without moving it."""
    for package in packages:
        log(f"\n[{package.directory}]")
        for command in (["outdated"], ["update", "--dry-run"]):
            result = proc.apm(command, package.worktree_path)
            log("  $ apm {}".format(" ".join(command)))
            for line in (result.stdout or "").split("\n"):
                if line.strip():
                    log(f"    {line}")


def update_one(ws: Path, package: Package, review_only: bool) -> tuple[list[Moved], str]:
    """Update one package and, when this run materialised it, audit and clean up after it."""
    print(f"[{package.directory}]")
    found, installed, problem = update_package(ws, package, review_only)
    # Only meaningful when this run materialised the content: --review-only
    # reviews a pin someone moved by hand, and installs nothing to scan.
    if found and installed:
        audit(package)
    if installed:
        clean_install_output(package.worktree_path)
    print(f"       {len(found)} pin(s) moved")
    return found, problem


def update_packages(
    ws: Path, packages: Sequence[Package], review_only: bool
) -> tuple[list[Moved], list[str]]:
    """Update every package in turn; return what moved and which packages could not be updated."""
    moved: list[Moved] = []
    problems: list[str] = []
    for package in packages:
        found, problem = update_one(ws, package, review_only)
        moved.extend(found)
        if problem:
            problems.append(f"{package.directory}: {problem}")
    return moved, problems


def github_client(token_option: str) -> core_github.GitHub | None:
    token = core_github.token(token_option)
    return core_github.GitHub(token) if token else None


def print_dry_run(packages: Sequence[Package]) -> None:
    preview(packages)
    print("\n[dry-run] nothing written")


def report_moves(client: core_github.GitHub | None, moved: Sequence[Moved], max_files: int) -> None:
    """Show each moved pin's upstream diff, then what moved and how to commit or reject it."""
    for move in moved:
        show_diff(client, move, max_files)
    print(f"\n{len(moved)} pin(s) moved:")
    for move in moved:
        print(f"  {move.package:<10} {label(move.key):<52} {move.before[:12]} -> {move.after[:12]}")
    print(
        "\nNothing is committed. Read each diff above against the safety review, "
        "then commit per package:\n"
        "  git add packages/<dir>/apm.yml packages/<dir>/apm.lock.yaml\n"
        "  git commit -m 'build(<dir>): bump <dependency> to <sha7>'\n"
        "To reject one: git checkout -- packages/<dir>"
    )


def report_outcome(
    client: core_github.GitHub | None,
    moved: Sequence[Moved],
    problems: list[str],
    max_files: int,
) -> int:
    """Report what moved and what failed; return the exit code for the run."""
    if not moved:
        print("\nNothing moved. Every pin is where the last update left it.")
    else:
        report_moves(client, moved, max_files)
    return report_problems(problems)


def main(
    repo: Path = cli_options.REPO_OPTION,
    package: list[str] = typer.Option(
        [], "--package", help="Only these packages (directory or name)."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would move and write nothing."
    ),
    review_only: bool = typer.Option(
        False,
        "--review-only",
        help="Do not update: review the pins already moved in the working tree.",
    ),
    max_files: int = typer.Option(10, "--max-files", help="Patches to print per moved pin."),
    github_token: str = typer.Option(
        "", "--github-token", help="Overrides GITHUB_TOKEN / GH_TOKEN / `gh auth token`."
    ),
) -> None:
    """Update this repo's pinned upstreams and show the diff of everything that moved."""
    ws = repo.resolve()
    try:
        packages = workspace.select(ws, package)
        if dry_run:
            print_dry_run(packages)
            return
        moved, problems = update_packages(ws, packages, review_only)
    except LlmctlError as exc:
        raise cli_options.die(exc) from None

    client = github_client(github_token)
    check_licences(ws, client)
    raise typer.Exit(report_outcome(client, moved, problems, max_files))


def report_problems(problems: list[str]) -> int:
    """Exit non-zero on a package that could not be updated, so a run that did
    only half the job is not read as a clean one."""
    if not problems:
        return 0
    print(f"\n{len(problems)} package(s) could not be updated:")
    for problem in problems:
        print(f"  {problem}")
    return 1


def cli() -> None:
    typer.run(main)
