"""Pack every package into a marketplace tree, and make that tree nothing but output.

A plugin host clones the marketplace repo and reads each `packages[].source` path
as committed -- it never runs `apm install` -- so the bundles have to exist there
as files. Two phases, because `apm pack` refuses to write a marketplace manifest
across a `..` boundary:

  1. per package  export packages/<dir> to scratch, stamp the version, install
                  and prove the committed lockfile is what was materialised,
                  `apm pack` into scratch and move its `<name>-<version>/`
                  output to <marketplace>/plugins/<name>/ (the folder keeps
                  its name across releases; the version lives in the manifests),
                  then write the other harnesses' copies beside APM's Claude
                  layout: the root Agent Plugins manifest, mcp.json, the
                  Copilot agents, commands, rules and hooks, and the Codex
                  manifest and roles (`harness_layout.write_harness_components`)
  2. marketplace  emit apm.yml from apm.marketplace.yml plus one entry per
                  package's apm.yml, copy the other `*.marketplace.*`
                  sources, delete everything that is not expected output,
                  collect the bundles' always-on instructions into
                  ALWAYS_ON_INSTRUCTIONS.md and CHANGELOG.md, write the Pi package
                  (package.json, pi/agents/ and pi/extensions/), `apm pack`, write
                  CATALOG.md and llms.txt from what was packed, regenerate the notices

Nothing there is authored: `sync()` deletes whatever the two phases did not
produce, which is what lets a release commit the whole tree with `git add -A`.
See CONTRIBUTING.md#packaging-model.
"""

from __future__ import annotations

import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, NamedTuple, assert_never

import typer

from . import (
    apm_pack_shape,
    catalog,
    changelog,
    check_frontmatter,
    check_references,
    gen_notices,
    harness_layout,
    install_markers,
    pi_package,
    provenance,
    release_notes,
    workspace,
)
from . import versions as versionlib
from .workspace import Catalogue, Log, WorkspaceError

# What a marketplace tree may contain at the top level. Anything else is
# deleted by sync(): the repo holds generated output and nothing authored.
TOP_LEVEL = frozenset(
    {
        ".git",
        ".claude-plugin",
        ".agents",
        "apm.yml",
        "README.md",
        "LICENSE",
        ".gitignore",
        "LICENSES",
        "THIRD-PARTY-NOTICES.md",
        "ALWAYS_ON_INSTRUCTIONS.md",
        changelog.CHANGELOG,
        catalog.CATALOG,
        catalog.LLMS_TXT,
        install_markers.CODEX_ROLES_DIR.parts[0],
        "plugins",
    }
    | pi_package.ROOT_ENTRIES
)

# Authored in the workspace, copied verbatim. apm.yml is emitted, not copied.
MARKETPLACE_SOURCES = {
    "README.marketplace.md": "README.md",
    "LICENSE.marketplace": "LICENSE",
    ".gitignore.marketplace": ".gitignore",
}
CATALOGUE = workspace.CATALOGUE
# Where a pack's inputs come from: HEAD (a release) or the worktree (a preview).
PackSource = Literal["HEAD", "worktree"]
# The HEAD export under `scratch`; the dot keeps it apart from per-package exports.
SNAPSHOT_DIR = ".HEAD"
# What each generated catalogue entry carries from the package's apm.yml.
# `source` and `version` are filled in by the packer.
ENTRY_KEYS = ("name", "description", "category")

# What a package copy leaves out: install output and caches. A HEAD export
# holds them only if a package commits one, and then a release leaves it out
# exactly as the worktree preview does.
PACKAGE_COPY_IGNORE = shutil.ignore_patterns(
    *workspace.INSTALL_OUTPUT, "build", ".vscode", "__pycache__"
)

# A vendored upstream skill arrives as whatever its repo happens to contain.
# When the skill's SKILL.md sits at its repo root (e.g. blader/humanizer), APM
# copies the *entire* repo into skills/<name>/ -- CI config, packaging
# manifests, repo-level docs. A plugin host reads none of it.
#
# `.claude-plugin/` is the one that matters beyond disk noise: hosts scan for
# `.claude-plugin/plugin.json` to detect a plugin, so leaving a vendored copy
# inside skills/ ships a plugin manifest nested inside a plugin bundle.
VENDOR_CRUFT_DIRS = (
    ".github",
    ".gitlab",
    ".circleci",
    ".vscode",
    ".idea",
    ".claude-plugin",
    ".codex-plugin",
    ".git",
    "node_modules",
)
VENDOR_CRUFT_FILES = (
    "apm.yml",
    "apm.lock.yaml",
    ".apm-pin",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "README.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "SECURITY.md",
    "SUPPORT.md",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "renovate.json",
)

# Attribution has to travel with the code -- MIT requires the notice to be
# carried, Apache-2.0 the licence text -- and the generated THIRD-PARTY-NOTICES
# depends on these surviving. Never strip them, whatever else matches above.
KEEP_PREFIXES = ("LICENSE", "LICENCE", "NOTICE", "COPYING")


class PackReport(NamedTuple):
    """What a sync did: bundles built, bundles left alone, paths deleted."""

    packed: list[str]
    kept: list[str]
    removed: list[str]
    versions: dict[str, str]


class PackError(Exception):
    pass


def run(args: list[str], cwd: Path | str) -> subprocess.CompletedProcess:
    result = subprocess.run(
        args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        command = " ".join(args)
        raise PackError(
            f"{command} failed in {cwd} (exit {result.returncode})\n{result.stdout}{result.stderr}"
        )
    return result


def pack_json(args: list[str], cwd: Path | str) -> dict:
    """`apm pack --json ...`, parsed. Logs go to stderr, so stdout is the payload."""
    result = subprocess.run(
        ["apm", "pack", "--json", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
        encoding="utf-8",
        errors="replace",
    )
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        command = " ".join(args)
        output = (result.stdout + result.stderr)[-600:]
        raise PackError(
            f"apm pack --json {command} produced no JSON in {cwd} "
            f"(exit {result.returncode})\n{output}"
        ) from exc


# --- One package -----------------------------------------------------------


def export_tree(ws: Path, ref: str, dest: Path) -> None:
    """Extract the whole tree committed at `ref` into `dest`, replacing it."""
    if dest.exists():
        shutil.rmtree(dest)
    result = subprocess.run(
        ["git", "archive", "--format=tar", ref], cwd=str(ws), capture_output=True, check=False
    )
    if result.returncode != 0:
        raise PackError(
            "git archive failed for {}\n{}".format(ref, result.stderr.decode("utf-8", "replace"))
        )
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        # `git archive` of this repo's own commit, so the members are the
        # committed tree; `data` still refuses anything outside it.
        archive.extractall(dest, filter="data")


@contextmanager
def pack_root(ws: Path, source: PackSource, scratch: Path) -> Iterator[Path]:
    """The tree a pack reads every input from: `ws` itself, or HEAD exported whole.

    A release packs HEAD, so the catalogue, the licence texts and map, the
    marketplace files and every package come from that one commit, and nothing
    uncommitted reaches the marketplace. The export is removed afterwards.
    Everything a pack reads, versions included, is read from the tree this
    yields, so this is the one place that knows which of the two it is.
    """
    match source:
        case "worktree":
            yield ws
            return
        case "HEAD":
            pass
        case _:
            assert_never(source)
    snapshot = scratch / SNAPSHOT_DIR
    export_tree(ws, source, snapshot)
    try:
        yield snapshot
    finally:
        shutil.rmtree(snapshot, ignore_errors=True)


def export_package(root: Path, directory: str, dest: Path) -> None:
    """Copy packages/<directory> from the pack root to `dest`, less `PACKAGE_COPY_IGNORE`."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(root / "packages" / directory, dest, ignore=PACKAGE_COPY_IGNORE)


def stamp_version(manifest: Path, version: str) -> None:
    data = workspace.read_yaml(manifest)
    data["version"] = version
    workspace.write_yaml(manifest, data)


def relocate_manifest(bundle_dir: Path) -> bool:
    """Move the packed plugin.json to where a plugin host looks for it.

    `apm pack` writes plugin.json at the bundle root; Claude Code, Desktop and
    Cowork all reject that layout with "requires .claude-plugin/plugin.json or
    a top-level SKILL.md". The root is then free for the Agent Plugins manifest
    that Copilot and Codex read (see write_agent_plugin_manifest).
    """
    root = bundle_dir / "plugin.json"
    nested = bundle_dir / ".claude-plugin"
    if not root.is_file():
        return (nested / "plugin.json").is_file()
    nested.mkdir(exist_ok=True)
    shutil.move(str(root), str(nested / "plugin.json"))
    return True


def display_name_of(manifest: Path) -> str | None:
    """The optional `displayName:` a package declares in its apm.yml.

    `name` is the identifier every host namespaces components under, so it
    stays kebab-case; `displayName` is the title a plugin UI shows instead.
    APM ignores the key rather than carrying it into the plugin.json it
    generates, so the packer reads it here.
    """
    value = (workspace.read_yaml(manifest) or {}).get("displayName")
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PackError(f"{manifest}: displayName must be a non-empty string")
    return value.strip()


def apply_display_name(bundle_dir: Path, display_name: str | None) -> None:
    """Set `displayName` in the Claude manifest, which the Codex one derives from."""
    if display_name is None:
        return
    manifest = harness_layout.read_claude_manifest(bundle_dir)
    manifest["displayName"] = display_name
    harness_layout.write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)


def apply_plugin_dependencies(bundle_dir: Path, dependencies: Sequence[str]) -> None:
    """Declare the sibling plugins a package depends on in its Claude manifest.

    Bare names, so Claude Code resolves each in this same marketplace and
    accepts any version: a version range resolves against `<name>--v<version>`
    tags, and releases here are tagged `<name>@<version>`. The other harnesses
    have no dependency field (Agent Plugins 1.0, Codex, Copilot CLI), so the
    root and Codex manifests leave it out and README.marketplace.md states the
    requirement instead.
    """
    if not dependencies:
        return
    for dependency in dependencies:
        if "@" in dependency:
            raise PackError(
                f"{bundle_dir.name}: pluginDependencies {dependency!r} "
                f"{check_references.CROSS_MARKETPLACE}"
            )
    manifest = harness_layout.read_claude_manifest(bundle_dir)
    manifest["dependencies"] = list(dependencies)
    harness_layout.write_json(bundle_dir / ".claude-plugin" / "plugin.json", manifest)


def strip_vendor_cruft(bundle_dir: Path) -> list[str]:
    """Drop upstream repo scaffolding from vendored skills in a packed bundle.

    Scoped to `skills/<name>/` only: the bundle root holds the plugin's own
    manifest and the lockfile the notices are generated from.

    Deliberately a denylist of known scaffolding rather than an allowlist of
    known content: a skill may legitimately ship `scripts/`, `references/` or
    anything else its SKILL.md links to, and silently dropping one breaks the
    skill at runtime with no error. A few stale KB is cheaper.
    """
    skills_dir = bundle_dir / "skills"
    if not skills_dir.is_dir():
        return []
    dropped = []
    for skill in sorted(skills_dir.iterdir()):
        if not skill.is_dir():
            continue
        for entry in sorted(skill.iterdir()):
            if entry.name.upper().startswith(KEEP_PREFIXES):
                continue
            if entry.is_dir() and entry.name in VENDOR_CRUFT_DIRS:
                shutil.rmtree(entry, ignore_errors=True)
            elif entry.is_file() and entry.name in VENDOR_CRUFT_FILES:
                entry.unlink()
            else:
                continue
            dropped.append(f"{skill.name}/{entry.name}")
    return dropped


def licenses_needed(bundle_dir: Path, dep_licenses: set) -> list[str]:
    """SPDX ids whose full text has to ship inside this bundle.

    Three sources, because a bundle mixes three kinds of content: the repo
    defaults covering the authored files, any per-file `license:` override, and
    the licence of every vendored upstream skill.
    """
    needed = {provenance.DEFAULT_CONTENT, provenance.DEFAULT_CODE}
    for sub in ("agents", "skills", "instructions", "commands"):
        top = bundle_dir / sub
        if not top.is_dir():
            continue
        for dirpath, _, filenames in os.walk(top):
            for name in sorted(filenames):
                if provenance.is_content(name):
                    declared = provenance.parse(Path(dirpath) / name).declared
                    if declared:
                        needed.add(declared)
    for dep in dep_licenses:
        if dep:
            needed.add(dep)
    return sorted(n for n in needed if n not in ("NONE", "NOASSERTION"))


def add_licenses(
    ws: Path, bundle_dir: Path, name: str, version: str, dep_licenses: set
) -> list[str]:
    """Put the licence files and a minimal manifest into a packed bundle.

    `apm pack` copies neither, and both matter downstream:

      LICENSE + LICENSES/  attribution has to travel with the content. MIT wants
                           its notice carried, Apache-2.0 the licence and NOTICE,
                           CC-BY-SA-4.0 the licence and a change indication.
      apm.yml              `apm pack --check-versions` reads each bundle's version
                           from its apm.yml; with none it reports `no_apm_yml` and
                           fails the gate. Deliberately name/version/license only
                           -- a `dependencies:` block here would invite a
                           re-resolve at install time.
    """
    root_license = ws / "LICENSE"
    if not root_license.is_file():
        raise PackError(f"{name}: no LICENSE at the root of {ws}")
    shutil.copyfile(root_license, bundle_dir / "LICENSE")

    target = bundle_dir / "LICENSES"
    target.mkdir(exist_ok=True)
    carried = []
    for spdx in licenses_needed(bundle_dir, dep_licenses):
        source = ws / "LICENSES" / (f"{spdx}.txt")
        if not source.is_file():
            raise PackError(f"{name}: no licence text for {spdx} in LICENSES/")
        shutil.copyfile(source, target / (f"{spdx}.txt"))
        carried.append(spdx)

    # The expression names every licence in the bundle, not just the repo
    # defaults: a bundle carrying an Apache-2.0 file or an Apache-2.0 vendored
    # skill has to say so, or the SBOM understates what a consumer takes on.
    with Path(bundle_dir / "apm.yml").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "# Generated by llmctl-pack-marketplace in .llmctl - do not edit.\n"
            "# Present so `apm pack --check-versions` can read this bundle's version.\n"
            "name: {}\nversion: {}\nlicense: {}\n".format(name, version, " AND ".join(carried))
        )
    return carried


def bundle_dep_licenses(bundle_dir: Path, dep_map: dict) -> set:
    """SPDX id of every upstream vendored into this bundle, via its lockfile."""
    found = set()
    for dep in gen_notices.read_lock_dependencies(bundle_dir):
        key = gen_notices.canonical(gen_notices.slug(dep["repo_url"]), dep_map)
        info = dep_map.get(key)
        if info:
            found.add(info.get("spdx"))
        else:
            sys.stderr.write(
                "{}: no licence recorded for {} - add it to dependency-licenses.yml\n".format(
                    bundle_dir.name, dep["repo_url"]
                )
            )
    return found


def install_reproducibly(export: Path, name: str) -> None:
    """Materialise a scratch export's dependencies and prove they are the
    committed ones.

    Explicitly `--no-frozen`: a plain `apm install` runs frozen by itself
    whenever `CI` is set and a lockfile exists. Frozen would not be wrong in
    principle -- it refuses a manifest commit that differs from the locked one
    -- but it also refuses any lockfile that differs from what the running APM
    would write, which a lockfile committed by an older APM does until
    `meta-update-repo` refreshes it.

    What makes the build reproducible is this: every pin is a full commit SHA,
    so a plain install cannot resolve anything new, and the lockfile's resolved
    commits are compared before and after. If installing moved any of them, the
    pack stops -- that is a lockfile someone has to refresh deliberately,
    through update.py, not something a release quietly absorbs.
    """
    try:
        pins = workspace.pins_of(workspace.read_yaml(export / "apm.yml"))
    except WorkspaceError as exc:
        raise PackError(f"{name}: {exc}") from exc
    floating = sorted(spec for spec in pins.values() if not workspace.SHA_RE.match(spec))
    if floating:
        raise PackError(
            "{}: every dependency must be pinned to a full commit SHA "
            "before it can be packed reproducibly; found {}".format(name, ", ".join(floating))
        )

    before = workspace.locked_of(workspace.read_lock(export / "apm.lock.yaml") or {})
    run(["apm", "install", "--no-frozen", "--target", "claude"], export)
    after = workspace.locked_of(workspace.read_lock(export / "apm.lock.yaml") or {})

    moved = workspace.diff_pins(before, after)
    if moved:
        raise PackError(
            "{}: installing moved what the committed lockfile records "
            "({}). Refresh packages/*/apm.lock.yaml deliberately -- a "
            "release never absorbs an unreviewed upstream".format(name, "; ".join(moved))
        )


# APM 0.39.2 through 1.0.0 audit a `skills: ["*"]` selection on a package whose SKILL.md sits
# at its repository root (blader/humanizer) as if the package held no skill, so
# `skill-subset-consistency` fails although install deployed that one skill:
# install treats such a package as a single skill and ignores the selection,
# while audit reads the same "nothing to select" answer as "nothing present".
# Issue #95 tracks it (re-checked on 1.0.0); delete this tolerance once APM fixes it.
SUBSET_CHECK = "skill-subset-consistency"
FALSE_SUBSET = re.compile(
    r"(?P<repo>\S+): recorded skill subset path\(s\) not found in package tree: \*"
)


def audit_failures(report: dict, export: Path) -> tuple[list[str], list[str]]:
    """Split a JSON audit report's failures into real ones and the known false positive.

    A `skill-subset-consistency` detail is tolerated only when it names a `*`
    selection, the export's lockfile records exactly that selection for the
    package, and the materialised package has its SKILL.md at the root. Every
    other failing check, and every other detail of that one, is real.
    """
    lock = workspace.read_lock(export / "apm.lock.yaml") or {}
    star = {
        str(dep["repo_url"]).lower()
        for dep in lock.get("dependencies") or []
        if dep.get("repo_url") and list(dep.get("skill_subset") or []) == ["*"]
    }
    failures: list[str] = []
    tolerated: list[str] = []
    for check in report.get("checks") or []:
        if check.get("passed"):
            continue
        name = str(check.get("name"))
        details = [str(d) for d in check.get("details") or []] or [str(check.get("message"))]
        for detail in details:
            match = FALSE_SUBSET.fullmatch(detail) if name == SUBSET_CHECK else None
            repo = match["repo"].lower() if match else ""
            if repo in star and (export / "apm_modules" / repo / "SKILL.md").is_file():
                tolerated.append(detail)
            else:
                failures.append(f"{name}: {detail}")
    return failures, tolerated


def audit_export(export: Path, name: str, log: Log) -> None:
    """Scan the materialised upstream content before it is packed.

    A pin fixes which content arrives, not what it does, and this content ships
    to plugin hosts. `apm audit --ci` reads the deployed files for critical
    hidden Unicode -- tag characters and bidi overrides, invisible to a reviewer
    and not to a tokenizer -- and for drift from the lockfile's hashes. It runs
    with `--no-fail-fast`, so a tolerated false positive (see `audit_failures`)
    never hides a check that would otherwise not have run.
    """
    result = subprocess.run(
        ["apm", "audit", "--ci", "--no-policy", "--no-fail-fast", "--format", "json"],
        cwd=str(export),
        capture_output=True,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (result.stdout + result.stderr).strip()[-500:]
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise PackError(f"{name}: apm audit gave no JSON report:\n{output}") from exc
    if not isinstance(report, dict):
        raise PackError(f"{name}: apm audit gave no JSON report:\n{output}")
    failures, tolerated = audit_failures(report, export)
    if failures or (result.returncode != 0 and not tolerated):
        raise PackError(
            "{}: apm audit rejected the materialised content:\n{}".format(
                name, "\n".join(failures[:6]) or output
            )
        )
    for detail in tolerated:
        log(f"       audit: tolerated APM false positive (issue #95): {detail}")
    log("       audit: clean")


def bundle_dir_name(name: str) -> str:
    """The directory under `plugins/` a package's bundle lives in.

    It has no version: running sessions, user-written Pi filters and consumers'
    apm.yml all hold this path, and a release must not move it. The version is
    carried by the manifests only.
    """
    return name


def apm_output_name(name: str, version: str) -> str:
    """The folder `apm pack -o DIR` writes under DIR.

    The packer moves it to `bundle_dir_name`."""
    return f"{name}-{version}"


def packed_version(bundle_dir: Path) -> str | None:
    """The version a packed bundle's Claude manifest declares; None when there is none."""
    manifest = bundle_dir / ".claude-plugin" / "plugin.json"
    if not manifest.is_file():
        return None
    return str(json.loads(manifest.read_text(encoding="utf-8")).get("version", "")) or None


def bundle_is_current(plugins_dir: Path, name: str, version: str) -> bool:
    """Whether the bundle in place declares `version`.

    The folder exists for every release, so its presence says nothing; only the
    version its manifest declares does.
    """
    return packed_version(plugins_dir / bundle_dir_name(name)) == version


def will_pack(plugins_dir: Path, name: str, version: str, repack: set[str]) -> bool:
    """Whether a pack builds `name` afresh: it is asked for, or its bundle is not current.

    The one decision both the preview and the pack read, so they cannot disagree.
    """
    return name in repack or not bundle_is_current(plugins_dir, name, version)


def pack_plan(
    plugins_dir: Path, versions: dict[str, str], repack: set[str]
) -> list[tuple[str, str, str]]:
    """(state, name, version) per package in `versions` order: "pack" or "keep"."""
    return [
        ("pack" if will_pack(plugins_dir, name, version, repack) else "keep", name, version)
        for name, version in versions.items()
    ]


@dataclass(frozen=True, kw_only=True)
class Packer:
    """The parts of a pack run that are the same for every package."""

    root: Path  # `pack_root`: the worktree, or the HEAD export
    plugins_dir: Path
    dep_map: dict
    scratch: Path
    owners: harness_layout.McpServerOwners
    log: Callable = print

    def pack(self, package: workspace.Package, version: str, category: str) -> Path:
        """Export, stamp, install, audit, pack and finish one bundle in scratch.

        The bundle is returned, not written to `plugins_dir`: `swap_bundle` puts it
        there once every bundle of the pack has been built, so a failure leaves the
        marketplace as it was.
        """
        export = self.scratch / package.directory
        export_package(self.root, package.directory, export)
        stamp_version(export / "apm.yml", version)
        display_name = display_name_of(export / "apm.yml")
        if not (export / "apm.lock.yaml").is_file():
            raise PackError(
                f"{package.name}: packages/{package.directory}/apm.lock.yaml is "
                f"missing; commit one "
                "(update.py produces it) before packing"
            )

        packed = self.scratch / f"{package.directory}.packed"
        shutil.rmtree(packed, ignore_errors=True)

        install_reproducibly(export, package.name)
        audit_export(export, package.name, self.log)
        run(["apm", "pack", "-o", str(packed)], export)
        shutil.rmtree(export, ignore_errors=True)

        apm_output = packed / apm_output_name(package.name, version)
        if not apm_output.is_dir():
            raise PackError(f"{package.name}: apm pack did not produce {apm_output}")
        bundle_dir = staged_bundle_dir(self.scratch, package)
        shutil.rmtree(bundle_dir.parent, ignore_errors=True)
        bundle_dir.parent.mkdir(parents=True)
        shutil.move(str(apm_output), str(bundle_dir))
        shutil.rmtree(packed, ignore_errors=True)

        if shape := apm_pack_shape.problems(bundle_dir):
            raise PackError(
                f"{package.name}: apm pack output changed shape ({'; '.join(shape)}); "
                f"{apm_pack_shape.REMEDY}"
            )
        self.log("       apm pack output: expected shape")
        dropped = strip_vendor_cruft(bundle_dir)
        if dropped:
            paths = ", ".join(dropped)
            self.log(f"       stripped {len(dropped)} vendored path(s): {paths}")
        if not relocate_manifest(bundle_dir):
            raise PackError(f"{package.name}: packed bundle has no plugin.json")
        apply_display_name(bundle_dir, display_name)
        apply_plugin_dependencies(
            bundle_dir, check_references.declared_dependencies(package.manifest)
        )
        carried = add_licenses(
            self.root,
            bundle_dir,
            package.name,
            version,
            bundle_dep_licenses(bundle_dir, self.dep_map),
        )
        self.log("       licences: {}".format(", ".join(carried)))
        try:
            harness_layout.write_harness_components(
                bundle_dir,
                category=category,
                license_expression=" AND ".join(carried),
                owners=self.owners,
                mcp_sources=(package.manifest.get("dependencies") or {}).get("mcp") or [],
                log=self.log,
            )
        except harness_layout.LayoutError as error:
            raise PackError(str(error)) from error
        return bundle_dir


def staged_bundle_dir(scratch: Path, package: workspace.Package) -> Path:
    """Where a bundle is built before it replaces the live one.

    The bundle keeps its stable name under a folder of its own, so every message
    and path derived from the directory's name matches the live bundle's.
    """
    return scratch / f"{package.directory}.staged" / bundle_dir_name(package.name)


def swap_bundle(built: Path, live: Path) -> None:
    """Replace the live bundle with the one built in scratch, and clear its staging folder."""
    if live.exists():
        shutil.rmtree(live)
    live.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(built), str(live))
    shutil.rmtree(built.parent, ignore_errors=True)


# --- The marketplace tree --------------------------------------------------


def read_catalogue(ws: Path) -> Catalogue:
    path = ws / CATALOGUE
    if not path.is_file():
        raise PackError(f"no {CATALOGUE} in {ws} -- the marketplace catalogue is authored there")
    data = workspace.read_yaml(path)
    if ((data or {}).get("marketplace") or {}).get("packages"):
        raise PackError(
            f"{CATALOGUE} lists packages; the list is generated from packages/*/apm.yml "
            "now -- move each entry's `category` into its package's apm.yml and drop the list"
        )
    return data


def catalogue_entries(packages: Sequence[workspace.Package]) -> list[dict[str, str]]:
    """One catalogue entry per package, read from its apm.yml.

    `category` is not an APM key; APM ignores it in apm.yml, and Codex refuses a
    marketplace entry without one.
    """
    entries = []
    for package in packages:
        entry = {key: package.manifest.get(key) for key in ENTRY_KEYS}
        missing = [key for key, value in entry.items() if not value]
        if missing:
            keys = ", ".join(f"`{key}`" for key in missing)
            raise PackError(
                f"packages/{package.directory}/apm.yml is missing {keys} -- "
                "the marketplace entry is built from it"
            )
        entries.append({key: str(value) for key, value in entry.items()})
    return entries


def emit_catalogue(
    catalogue: Catalogue,
    marketplace: Path,
    entries: Sequence[dict[str, str]],
    versions: dict[str, str],
) -> None:
    """Write <marketplace>/apm.yml: apm.marketplace.yml plus one entry per package."""
    data = copy.deepcopy(catalogue)
    data["marketplace"]["packages"] = [
        {
            "name": entry["name"],
            "source": f"./plugins/{bundle_dir_name(entry['name'])}",
            "version": versions[entry["name"]],
            "description": entry["description"],
            "category": entry["category"],
        }
        for entry in entries
    ]
    header = (
        f"# Generated by llmctl-pack-marketplace in .llmctl from {CATALOGUE} in the\n"
        "# workspace - do not edit here. Every file in this repository is generated\n"
        "# output; the sources live in the steering repository.\n"
    )
    workspace.write_yaml(marketplace / "apm.yml", data, header=header)


README_SOURCE = "README.marketplace.md"
PLUGIN_TABLE_HEADING = "## Pick your plugins"
_PLUGIN_ROW = re.compile(r"^\|\s*`(?P<name>[^`]+)`\s*\|")


def readme_plugin_table(text: str) -> set[str] | None:
    """The plugin names the README's `Pick your plugins` table lists; None without one.

    A workspace whose marketplace README has no such section has nothing to
    keep in step, so the check below does not apply to it.
    """
    lines = text.splitlines()
    try:
        start = lines.index(PLUGIN_TABLE_HEADING) + 1
    except ValueError:
        return None
    names: set[str] = set()
    for line in lines[start:]:
        if line.startswith("## "):
            break
        if match := _PLUGIN_ROW.match(line):
            names.add(match["name"])
    return names


def check_readme_plugin_table(text: str, names: Sequence[str]) -> None:
    """Refuse a marketplace README whose plugin table is not the catalogue."""
    listed = readme_plugin_table(text)
    if listed is None:
        return
    missing, extra = sorted(set(names) - listed), sorted(listed - set(names))
    if missing or extra:
        problems = [f"missing {', '.join(missing)}"] * bool(missing) + [
            f"not in the catalogue: {', '.join(extra)}"
        ] * bool(extra)
        raise PackError(
            f"{README_SOURCE}: the `{PLUGIN_TABLE_HEADING[3:]}` table disagrees with the "
            f"catalogue ({'; '.join(problems)})"
        )


def copy_marketplace_files(ws: Path, marketplace: Path) -> None:
    for source, target in MARKETPLACE_SOURCES.items():
        path = ws / source
        if not path.is_file():
            raise PackError(
                f"no {source} in {ws} -- every marketplace file is authored in the workspace"
            )
        shutil.copyfile(path, marketplace / target)
    licenses = marketplace / "LICENSES"
    if licenses.exists():
        shutil.rmtree(licenses)
    shutil.copytree(ws / "LICENSES", licenses)


ALWAYS_ON_INSTRUCTIONS = "ALWAYS_ON_INSTRUCTIONS.md"


def always_on_body(text: str) -> str | None:
    """The body of an instruction without `applyTo`, the ones every session loads."""
    frontmatter = check_frontmatter.extract(text)
    if frontmatter is None:
        return text.strip() or None
    if check_frontmatter.field(frontmatter, "applyTo") is not None:
        return None
    body = text.split("\n---", 1)[1].partition("\n")[2]
    return body.strip() or None


def fenced(text: str) -> str:
    """`text` in a Markdown fence longer than any backtick run inside it."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}markdown\n{text}\n{fence}"


def always_on_text(bundle_dir: Path) -> str:
    """A bundle's always-on instructions, joined in file order; "" when it has none.

    The one discovery both ALWAYS_ON_INSTRUCTIONS.md and the Pi extension read.
    """
    files = sorted((bundle_dir / "instructions").glob("*.instructions.md"))
    bodies = [b for f in files if (b := always_on_body(f.read_text(encoding="utf-8")))]
    return "\n\n".join(bodies)


def pi_delivery_expected(bundle_dir: Path) -> list[str]:
    """What a Pi session with the bundle's extension must carry exactly once.

    Each always-on body, which the extension adds; and, when the bundle runs a
    SessionStart hook, each path-scoped instruction's index line, which
    baseline's always-on hook adds there (`- <description>`).
    """
    files = sorted((bundle_dir / "instructions").glob("*.instructions.md"))
    texts = [f.read_text(encoding="utf-8") for f in files]
    expected = [b for t in texts if (b := always_on_body(t))]
    hooks = bundle_dir / "hooks.json"
    if hooks.is_file() and "SessionStart" in (json.loads(hooks.read_text()).get("hooks") or {}):
        for text in texts:
            frontmatter = check_frontmatter.extract(text)
            if (
                frontmatter
                and check_frontmatter.field(frontmatter, "applyTo") is not None
                and (description := check_frontmatter.field(frontmatter, "description"))
            ):
                expected.append(f"- {description}")
    return expected


def write_always_on_instructions(marketplace: Path, bundles: Sequence[str]) -> None:
    """Collect each bundle's always-on instructions for surfaces that load no plugin.

    claude.ai, ChatGPT and github.com take personal instructions only as text
    pasted into their settings. Generated from the bundles rather than the
    workspace so the text matches the released version of each plugin.
    """
    sections = []
    for bundle in bundles:
        bundle_dir = marketplace / "plugins" / bundle
        text = always_on_text(bundle_dir)
        if not text:
            continue
        manifest = json.loads((bundle_dir / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        block = install_markers.always_on_block(manifest["name"], manifest["version"], text)
        sections.append(f"## {manifest['name']}\n\n" + fenced(block))
    header = (
        "# Always-on instructions\n\n"
        "The always-on instructions each plugin carries, for pasting into the personal "
        "settings of a surface that loads no plugins. Where to paste them is in the "
        "[README](README.md#always-on-instructions). Copy each block whole, its two "
        "`llmctl-always-on` comment lines included: they let the install-doctor skill tell "
        "a pasted copy's version. Generated by llmctl-pack-marketplace; do not edit here.\n"
    )
    text = header + "".join(f"\n{section}\n" for section in sections)
    (marketplace / ALWAYS_ON_INSTRUCTIONS).write_text(text, encoding="utf-8")


def sync(marketplace: Path, expected_bundles: set[str]) -> list[str]:
    """Delete whatever the marketplace holds that is not expected output."""
    removed = []
    for entry in sorted(marketplace.iterdir()):
        if entry.name not in TOP_LEVEL:
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
            removed.append(entry.name)
    plugins = marketplace / "plugins"
    if plugins.is_dir():
        for entry in sorted(plugins.iterdir()):
            if entry.name not in expected_bundles:
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
                removed.append(f"plugins/{entry.name}")
    return removed


@dataclass(frozen=True, slots=True, kw_only=True)
class PackInputs:
    """What every bundle of one pack is rendered against, all read from one root."""

    packages: list[workspace.Package]
    catalogue: Catalogue
    marketplace_name: str
    owners: harness_layout.McpServerOwners


def read_pack_inputs(root: Path) -> PackInputs:
    """The packages, catalogue, marketplace name and MCP server owners under `root`."""
    packages = workspace.packages(root)
    catalogue = read_catalogue(root)
    try:
        name = workspace.marketplace_name(catalogue)
        owners = harness_layout.McpServerOwners.from_packages(packages, name)
    except (harness_layout.LayoutError, WorkspaceError) as error:
        raise PackError(str(error)) from error
    return PackInputs(packages=packages, catalogue=catalogue, marketplace_name=name, owners=owners)


def pack_all(
    root: Path,
    marketplace: Path,
    versions: dict[str, str],
    repack: set[str],
    *,
    scratch: Path,
    releases: Sequence[changelog.Entry] = (),
    pi_sections: Sequence[changelog.PiSection] = (),
    log: Log = print,
) -> PackReport:
    """Bring `marketplace` to the state `versions` describes, from the tree at `root`.

    `root` is what `pack_root` yields: every input is read from it.
    `versions` maps every package name to the version its bundle must carry;
    `repack` names the ones to pack afresh. A package outside `repack` whose
    bundle is missing, or declares a version other than `versions` names, is
    packed anyway -- that is what heals a marketplace whose push failed after
    the workspace was tagged. The bundle folder never changes name, so the
    version in its manifest is what says whether it is current.

    `releases` is what CHANGELOG.md lists (`changelog.history`); `pi_sections`
    is what the Pi package's changelog lists (`changelog.pi_sections`). The tree
    has no tags of its own to read.
    """
    root, marketplace, scratch = Path(root), Path(marketplace), Path(scratch)
    inputs = read_pack_inputs(root)
    entries = catalogue_entries(inputs.packages)
    if (readme := root / README_SOURCE).is_file():
        check_readme_plugin_table(
            readme.read_text(encoding="utf-8"), [entry["name"] for entry in entries]
        )
    categories = {entry["name"]: entry["category"] for entry in entries}

    missing = {p.name for p in inputs.packages} - set(versions)
    if missing:
        raise PackError("no version for {}".format(", ".join(sorted(missing))))

    # Workspace data, not tooling data: a private repo declares its own
    # upstreams, and holds none of this code. Absent means none.
    packer = Packer(
        root=root,
        plugins_dir=marketplace / "plugins",
        dep_map=gen_notices.read_license_map(root / "dependency-licenses.yml"),
        scratch=scratch,
        owners=inputs.owners,
        log=log,
    )
    marketplace.mkdir(parents=True, exist_ok=True)

    packed, kept, built = [], [], []
    for package in inputs.packages:
        version = versions[package.name]
        bundle = bundle_dir_name(package.name)
        if not will_pack(packer.plugins_dir, package.name, version, repack):
            kept.append(bundle)
            continue
        log(f"[pack] {package.name} {version}")
        built.append((bundle, packer.pack(package, version, categories[package.name])))
        packed.append(bundle)
    # Only now does the live tree change: a bundle that failed above left it as it was.
    for bundle, staged in built:
        swap_bundle(staged, packer.plugins_dir / bundle)

    emit_catalogue(inputs.catalogue, marketplace, entries, versions)
    copy_marketplace_files(root, marketplace)
    bundles = [bundle_dir_name(name) for name in versions]
    removed = sync(marketplace, set(bundles))
    for entry in removed:
        log(f"[sync] removed {entry}")
    write_always_on_instructions(marketplace, bundles)
    changelog.write(marketplace, releases)
    changelog.write_pi(marketplace, pi_sections)
    try:
        install_markers.write_codex_roles(marketplace, bundles, inputs.marketplace_name)
    except ValueError as error:
        raise PackError(str(error)) from error
    try:
        pi_package.write_pi_agents(marketplace, bundles, log=log)
        extensions = pi_package.write_pi_extensions(
            marketplace,
            bundles,
            instructions={b: always_on_text(marketplace / "plugins" / b) for b in bundles},
            log=log,
        )
    except harness_layout.LayoutError as error:
        raise PackError(str(error)) from error
    pi_package.write_pi_package(
        marketplace,
        inputs.catalogue,
        name=inputs.marketplace_name,
        versions=versions,
        extensions=extensions,
    )
    run(["apm", "pack"], marketplace)
    catalog.write(marketplace, bundles, packed_delivery(marketplace, bundles))
    gen_notices.write(root, marketplace)
    log(
        f"[done] {len(packed)} bundle(s) packed, {len(kept)} kept, both "
        f"marketplace manifests in {marketplace}"
    )
    return PackReport(packed, kept, removed, versions)


def prompt_skills(bundle_dir: Path) -> dict[str, str]:
    """Each packed command mapped to the skill `harness_layout.write_prompt_skills` wrote
    it as, where that skill is in the bundle; a bundle packed without them maps nothing."""
    commands = bundle_dir / "commands"
    return {
        command.name: name
        for command in sorted(commands.glob("*.md") if commands.is_dir() else [])
        if (
            bundle_dir / "skills" / (name := harness_layout.prompt_skill_name(command)) / "SKILL.md"
        ).is_file()
    }


def packed_delivery(marketplace: Path, bundles: Sequence[str]) -> dict[str, catalog.PackedDelivery]:
    """What the catalogue needs from this pack beyond the bundle files, per bundle.

    The Pi half is the same `pi_package.extension_data` the generated extension is
    rendered from, over the same always-on text, so the catalogue's Pi column says
    what each extension carries: None where a bundle gets no extension.
    """
    delivery = {}
    for bundle in bundles:
        bundle_dir = marketplace / "plugins" / bundle
        delivery[bundle] = catalog.PackedDelivery(
            prompt_skills=prompt_skills(bundle_dir),
            pi_extension=pi_package.extension_data(
                bundle_dir, instructions=always_on_text(bundle_dir), log=lambda *_: None
            ),
        )
    return delivery


def version_map(ws: Path, root: Path, plans: Sequence[versionlib.Plan]) -> dict[str, str]:
    """Every package's version after a release, whether or not it is in it.

    The marketplace holds one bundle per package and a catalogue naming all of
    them, so a release of one package still has to say what version the other
    four are at: the tag each already carries. Derived from every package rather
    than from the plan, because a plan narrowed by --package knows nothing about
    the rest. The packages are the ones under `root`, the tree the pack reads;
    their tags are `ws`'s.
    """
    planned = {p.name: p.next for p in plans}
    versions = {}
    for package in workspace.packages(root):
        if package.name in planned:
            versions[package.name] = planned[package.name]
            continue
        version = versionlib.version_of(versionlib.last_tag(ws, package.name))
        if not version:
            raise PackError(
                f"{package.name} has never been released and is not part of this "
                "release, so its bundle has no version; seed a tag "
                "first"
            )
        versions[package.name] = version
    return versions


def preview_changelogs(
    ws: Path, root: Path, plans: Sequence[versionlib.Plan]
) -> tuple[list[changelog.Entry], list[changelog.PiSection]]:
    """What a local pack's changelogs list: the tagged releases, plus each planned
    one as its notes would read without a GitHub token, dated today."""
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    pending = {
        p.name: changelog.Entry(p.name, p.next, today, release_notes.build(p)) for p in plans
    }
    packages = workspace.packages(root)
    return (
        changelog.history(ws, packages, pending=pending),
        changelog.pi_sections(ws, packages, pending=pending),
    )


def main(
    repo: Path = workspace.REPO_OPTION,
    marketplace: Path = workspace.MARKETPLACE_OPTION,
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Print what would be packed; touch nothing."
    ),
    all_: bool = typer.Option(
        False,
        "--all",
        help="Re-pack every package, not only the ones with commits since their tag.",
    ),
    package: list[str] = typer.Option(
        [], "--package", help="Limit to these packages (implies re-packing them)."
    ),
) -> None:
    """Regenerate a marketplace tree from this workspace, in place."""
    ws, marketplace = repo.resolve(), marketplace.resolve()
    if not (marketplace / ".git").exists():
        sys.stderr.write(f"{marketplace} is not a git checkout -- pass the marketplace clone\n")
        raise typer.Exit(1)
    try:
        # A local pack reads the worktree throughout: the plan, the versions and the content.
        plans, _ = versionlib.plan(ws, ref=None, fetch=True)
        scratch = ws / "build"
        with pack_root(ws, "worktree", scratch) as root:
            versions = version_map(ws, root, plans)
            repack = set(versions) if all_ else {p.name for p in plans}
            if package:
                repack = {p.name for p in workspace.select(ws, package)}
            if dry_run:
                for state, name, version in pack_plan(marketplace / "plugins", versions, repack):
                    print(f"[{state}] {name} {version}")
                print("\n[dry-run] no files written")
                return
            releases, pi_sections = preview_changelogs(ws, root, plans)
            pack_all(
                root,
                marketplace,
                versions,
                repack,
                scratch=scratch,
                releases=releases,
                pi_sections=pi_sections,
            )
    except (PackError, WorkspaceError) as exc:
        raise workspace.die(exc) from None


def cli() -> None:
    typer.run(main)
