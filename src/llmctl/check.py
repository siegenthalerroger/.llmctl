"""Every gate, in one place. Writes nothing to the workspace.

"Is this repo well-formed, and would it publish?" -- answered from one checkout,
because the marketplace-shaped gates pack into a scratch directory and validate
that. Gates run cheapest first, so an obvious failure reports fast. What each
one means, and what a skip means, is in CONTRIBUTING.md#continuous-integration.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import typer

from . import (
    check_frontmatter,
    check_licenses,
    check_links,
    check_provenance,
    gen_notices,
    pack_marketplace,
)
from .bundle import always_on
from .bundle import budget as bundle_budget
from .bundle import schema as bundle_schema
from .bundle.manifest import PLUGINS_DIR, read_claude_manifest
from .core import cli_options, proc, workspace
from .core import commits as core_commits
from .core.errors import LlmctlError
from .core.markdown_frontmatter import fence_whitespace_warnings
from .core.pins import SHA_RE, diff_pins, locked_of, pins_of, read_lock
from .gates import hook_files as gates_hook_files
from .gates import references as gates_references
from .gates import runner as gates_runner
from .gates.runner import Context, Gate, Need, Outcome, fail, ok, skip
from .harness import pi as harness_pi
from .pack import run as pack_run
from .releases import changelog


def gate_tooling(ctx: Context) -> Outcome:
    """The tooling's own lint: locked, formatted, linted, type-checked and tested.

    Only a checkout of the project can answer any of that: ruff and ty read
    their configuration out of pyproject.toml, and `uv.lock` and `tests/` only
    exist beside it. A workspace running the tooling from git holds none of
    those, so the gate says so and skips rather than linting an installed copy
    against default rules it was never written for.
    """
    package = Path(__file__).resolve().parent
    project = package.parents[1]

    if not (project / "pyproject.toml").is_file():
        return skip(f"the tooling is installed, not checked out ({package})")
    if ctx.offline:
        return skip("--offline: ruff and ty are resolved from the lockfile")
    if not shutil.which("uv"):
        return skip("uv is not on PATH")

    problems, notes = [], []
    for args, note, wrong in (
        (
            ["lock", "--check"],
            "uv.lock matches pyproject.toml",
            "uv.lock does not match pyproject.toml; run `uv lock`",
        ),
        (
            ["run", "--locked", "--quiet", "ruff", "format", "--check", "src/", "tests/"],
            "ruff format clean",
            "ruff format --check: run `uv run ruff format src/ tests/`",
        ),
        (
            ["run", "--locked", "--quiet", "ruff", "check", "--quiet", "src/", "tests/"],
            "ruff clean",
            "ruff check",
        ),
        (["run", "--locked", "--quiet", "ty", "check", "src/"], "ty clean", "ty check"),
        (
            [
                "run",
                "--locked",
                "--quiet",
                "python",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-t",
                ".",
            ],
            "unit tests pass",
            "unit tests",
        ),
    ):
        result = proc.run_text(["uv", *args], project)
        if result.returncode == 0:
            notes.append(note)
            continue
        lines = [line for line in (result.stdout + result.stderr).split("\n") if line.strip()]
        problems.append(f"{wrong}: {lines[-1].strip()}" if lines else wrong)

    if problems:
        return fail("; ".join(problems)[:300], problems=problems)
    return ok("; ".join(notes))


def gate_frontmatter(ctx: Context) -> Outcome:
    """The edit-time hook's rules, applied to the whole tree rather than one file.

    The hook validates what a session just wrote; this validates everything,
    including files no session has touched and rules added after they were
    written. Same code either way -- the hook runs the same command.
    """
    report = check_frontmatter.check(ctx.repo)
    if report.errors:
        shown = "; ".join("{}: {}".format(*pair) for pair in report.errors[:3])
        return fail(
            f"{len(report.errors)} error(s): {shown[:250]}",
            errors=[{"file": f, "message": m} for f, m in report.errors],
        )
    return ok(
        check_frontmatter.summary(report),
        warnings=[{"file": f, "message": m} for f, m in report.warnings],
    )


def gate_references(ctx: Context) -> Outcome:
    """Does every skill or agent a package's steering names come with the package?

    Only the package itself and the plugins in its `pluginDependencies` are
    sure to be installed beside it; a name only another package carries must
    be declared or marked soft.
    """
    report = gates_references.check(ctx.repo)
    if report.errors:
        shown = "; ".join("{}: {}".format(*pair) for pair in report.errors[:2])
        return fail(
            f"{len(report.errors)} unresolved reference(s): {shown[:250]}",
            errors=[{"file": f, "message": m} for f, m in report.errors],
        )
    return ok(f"checked {report.checked} file(s)")


def gate_hook_files(ctx: Context) -> Outcome:
    """Does the always-on hook name every instruction file the packer discovers?"""
    errors = gates_hook_files.check(ctx.repo)
    if errors:
        shown = "; ".join("{}: {}".format(*pair) for pair in errors[:2])
        return fail(
            f"{len(errors)} disagreement(s): {shown[:250]}",
            errors=[{"file": f, "message": m} for f, m in errors],
        )
    return ok("hook and baseline instructions agree")


def gate_links(ctx: Context) -> Outcome:
    """Does every relative Markdown link, and the heading it names, exist?"""
    report = check_links.check(ctx.repo)
    if report.errors:
        shown = "; ".join("{}: {}".format(*pair) for pair in report.errors[:2])
        return fail(
            f"{len(report.errors)} broken link(s): {shown[:250]}",
            errors=[{"file": f, "message": m} for f, m in report.errors],
        )
    return ok(f"checked {report.checked} file(s)")


def gate_commits(ctx: Context) -> Outcome:
    checked, findings = core_commits.lint(ctx.repo, ctx.since, ctx.subject)
    if findings:
        shown = "; ".join(f"{f.sha[:7]} {f.subject[:50]}: {f.reason}" for f in findings[:3])
        return fail(
            f"{len(findings)} of {checked} commit(s) break the convention: {shown}",
            findings=[f._asdict() for f in findings],
        )
    subject = ", plus the subject" if ctx.subject else ""
    return ok(f"{checked} commit(s) since {ctx.since}{subject}")


def gate_licences(ctx: Context) -> Outcome:
    report = check_licenses.check(ctx.repo)
    if report.errors:
        shown = "; ".join("{}: {}".format(*e) for e in report.errors[:2])
        return fail(
            f"{len(report.errors)} error(s): {shown[:250]}",
            errors=[{"file": f, "message": m} for f, m in report.errors],
        )
    return ok(
        check_licenses.summary(report),
        warnings=[{"file": f, "message": m} for f, m in report.warnings],
    )


def gate_provenance(ctx: Context) -> Outcome:
    """Can each declared source be read by its provider, and pinned unambiguously?"""
    report = check_provenance.check(ctx.repo)
    if report.errors:
        shown = "; ".join("{}: {}".format(*pair) for pair in report.errors[:2])
        return fail(
            f"{len(report.errors)} error(s): {shown[:250]}",
            errors=[{"file": f, "message": m} for f, m in report.errors],
        )
    return ok(check_provenance.summary(report))


def gate_lockfiles(ctx: Context) -> Outcome:
    """Does every package's lockfile resolve exactly the pins its manifest declares?

    The only thing tying the two together. `apm install --frozen` checks that
    every dependency *is* in the lockfile, never *which commit*, so a moved pin
    with a stale lockfile passes it. This is a file comparison: no install, no
    network, so it holds offline and before anything is materialised.
    """
    packages = workspace.packages(ctx.repo)
    problems = []
    for package in packages:
        pins = pins_of(package.manifest)
        floating = [spec for spec in pins.values() if not SHA_RE.match(spec)]
        if floating:
            problems.append(
                "{}: pins must be 40-hex commit SHAs, not {}".format(
                    package.directory, ", ".join(floating)
                )
            )
        lock = read_lock(package.worktree_path / "apm.lock.yaml")
        if lock is None:
            problems.append(
                f"{package.directory}: no apm.lock.yaml -- packing installs from it, so "
                "every package needs one even with no dependencies"
            )
            continue
        problems += [
            f"{package.directory}: {problem}"
            for problem in diff_pins(
                pins,
                locked_of(lock),
                gone="%s is pinned but not in the lockfile",
                new="%s is locked but no longer declared",
                moved="%s pinned at %s but locked at %s",
            )
        ]
    if problems:
        shown = "; ".join(problems[:3])
        return fail(f"{len(problems)} problem(s): {shown[:300]}", problems=problems)
    return ok(f"{len(packages)} package lockfile(s) match their pins")


def report_bundle_sizes(ctx: Context, plugins: Path) -> list[str]:
    """Print each bundle's discovery and always-on size; return the over-target warnings.

    Reported, never failed: whether it becomes a gate waits for real numbers.
    """
    sizes, over = bundle_budget.report(plugins)
    ctx.console.print(sizes, markup=False, highlight=False)
    for warning in over:
        ctx.console.print(f"  [yellow]warning:[/] {warning}", highlight=False)
    return over


class _Checked(NamedTuple):
    """One pack check's result: the Outcome that ends the gate, or what a pass adds."""

    failure: Outcome | None = None
    note: str | None = None
    warnings: tuple[str, ...] = ()


def _check_versions(marketplace: Path) -> _Checked:
    payload = pack_run.pack_json(["--dry-run", "--offline", "--check-versions"], marketplace)
    if payload.get("ok", False):
        return _Checked()
    misaligned = [
        p for p in (payload.get("version_alignment") or {}).get("packages", []) if not p.get("ok")
    ]
    detail = "; ".join(
        "{}: {}".format(p["path"], p.get("reason")) for p in misaligned
    ) or "; ".join(str(e) for e in payload.get("errors") or [])
    return _Checked(
        failure=fail(
            f"apm pack --check-versions rejected the marketplace: {detail[:250]}",
            errors=payload.get("errors"),
        )
    )


def _check_bundles(marketplace: Path, package_count: int) -> _Checked:
    bundles = sorted((marketplace / PLUGINS_DIR).iterdir())
    # Offline, so each bundle's Agent Plugins files are held to their schema
    # wherever the gate runs, with or without a harness CLI.
    bad = [
        f"{bundle.name}: Agent Plugins {problem}"
        for bundle in bundles
        for problem in bundle_schema.bundle_problems(bundle)
    ]
    if shutil.which("claude"):
        for bundle in bundles:
            # --strict: a field the runtime tolerates but does not read is
            # still a bundle that says something no harness acts on.
            got = proc.run_text(["claude", "plugin", "validate", "--strict", "."], bundle)
            if got.returncode != 0:
                detail = (got.stderr or got.stdout).strip()[:90]
                bad.append(f"{bundle.name}: claude plugin validate: {detail}")
        note = f"{package_count} bundle(s) validated by schema and claude CLI"
    else:
        note = f"{package_count} bundle(s) validated by schema; claude CLI absent, not run"
    if bad:
        return _Checked(
            failure=fail("bundle validation: {}".format("; ".join(bad))[:300], errors=bad)
        )
    return _Checked(note=note)


def _check_pi_delivery(marketplace: Path, scratch: Path) -> _Checked:
    if not (node := harness_pi.node_command()):
        return _Checked(note="no Node 22.6 or later; Pi delivery not checked")
    # What a Pi session gets from each plugin's generated extension, with
    # the plugin's real SessionStart hooks run: every always-on text once.
    problems = []
    for bundle in sorted((marketplace / PLUGINS_DIR).iterdir()):
        name = read_claude_manifest(bundle)["name"]
        problems += harness_pi.check_delivery(
            marketplace,
            name,
            expected=always_on.pi_delivery_expected(bundle),
            node=node,
            scratch=scratch,
        )
    if problems:
        return _Checked(
            failure=fail("Pi delivery: {}".format("; ".join(problems))[:300], errors=problems)
        )
    return _Checked(note="Pi delivery checked")


def _check_sizes(ctx: Context, marketplace: Path) -> _Checked:
    plugins = marketplace / PLUGINS_DIR
    over = report_bundle_sizes(ctx, plugins)
    read_past = fence_whitespace_warnings(plugins)
    for warning in read_past:
        ctx.console.print(f"  [yellow]warning:[/] {warning}", highlight=False)
    return _Checked(
        note=f"{len(over)} row(s) over the skill-discovery target",
        warnings=(*over, *read_past),
    )


def _check_notices(marketplace: Path) -> _Checked:
    text = (marketplace / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    missing = gen_notices.unrecorded(text)
    if not missing:
        return _Checked()
    return _Checked(
        failure=fail(
            "no licence or copyright holder recorded in dependency-licenses.yml for {}".format(
                ", ".join(missing)
            )
        )
    )


def _pack_checks(
    ctx: Context, marketplace: Path, scratch: Path, package_count: int
) -> Iterator[_Checked]:
    """Each check of the packed marketplace, run as the caller asks for it.

    Lazy on purpose: a caller that stops at the first failure leaves the later
    checks, and their output, undone.
    """
    yield _check_versions(marketplace)
    yield _check_bundles(marketplace, package_count)
    yield _check_pi_delivery(marketplace, scratch)
    yield _check_sizes(ctx, marketplace)
    yield _check_notices(marketplace)


def gate_pack(ctx: Context) -> Outcome:
    """Does every package still pack into a marketplace a host would accept?"""
    packages = workspace.packages(ctx.repo)
    versions = {p.name: "0.0.0" for p in packages}
    # pack_all packs every package afresh, and Packer.pack refuses an apm pack
    # output that bundle/shape.py does not accept, so reaching the notes means it held.
    notes = ["raw apm pack output has the expected shape"]
    warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix="llmctl-check-") as tmp:
        marketplace = Path(tmp) / "marketplace"
        try:
            pack_marketplace.pack_all(
                ctx.repo,
                marketplace,
                versions,
                set(versions),
                scratch=Path(tmp) / "scratch",
                releases=changelog.history(ctx.repo, packages),
                log=lambda *_: None,
            )
        except LlmctlError as exc:
            return fail(str(exc).strip().split("\n")[0][:300], error=str(exc))

        for checked in _pack_checks(ctx, marketplace, Path(tmp), len(packages)):
            if checked.failure is not None:
                return checked.failure
            if checked.note is not None:
                notes.append(checked.note)
            warnings.extend(checked.warnings)
    detail = "; ".join(notes)
    return ok(
        f"{len(packages)} package(s) packed from their lockfiles; {detail}", warnings=warnings
    )


GATES = [
    Gate(
        "tooling",
        "the release tooling is locked, formatted, linted, typed and tested",
        gate_tooling,
    ),
    Gate("frontmatter", "customization frontmatter conventions", gate_frontmatter),
    Gate(
        "references",
        "every skill or agent a package names is its own or a declared dependency's",
        gate_references,
    ),
    Gate("links", "relative Markdown links and their #headings resolve", gate_links),
    Gate(
        "hook-files",
        "the always-on hook names the instruction files the packer discovers",
        gate_hook_files,
    ),
    Gate(
        "commits",
        "conventional commits since --since",
        gate_commits,
        needs=(Need("git-range", "skip"),),
    ),
    Gate("licences", "provenance obligations vs declared licences", gate_licences),
    Gate("provenance", "declared sources satisfy their provider's rules", gate_provenance),
    Gate("lockfiles", "package lockfiles resolve exactly the declared pins", gate_lockfiles),
    Gate(
        "pack",
        "every package packs into a valid marketplace",
        gate_pack,
        needs=(Need("apm", "fail"), Need("network", "skip")),
    ),
]


def main(
    repo: Path = cli_options.REPO_OPTION,
    since: str = typer.Option(
        "",
        "--since",
        metavar="REF",
        help="Lint the commits in REF..HEAD. CI passes the "
        "pull request's base; without it that gate is skipped.",
    ),
    subject: str = typer.Option(
        "",
        "--subject",
        metavar="TEXT",
        help="An extra subject to lint, such as a pull request title.",
    ),
    only: list[str] = typer.Option([], "--only", help="Run only these gates."),
    skip_: list[str] = typer.Option([], "--skip", help="Skip these gates."),
    offline: bool = typer.Option(False, "--offline", help="Skip the gates that need the network."),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable summary on stdout."),
) -> None:
    """Run every gate over one workspace. Exit 1 if any failed."""
    try:
        runner = gates_runner.Runner(GATES, only=only, skip_keys=skip_, json_out=json_out)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from None
    ctx = Context(
        repo=repo.resolve(), since=since or None, subject=subject or None, offline=offline
    )
    raise typer.Exit(runner.run(ctx))


def cli() -> None:
    typer.run(main)
