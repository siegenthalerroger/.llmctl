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

import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import typer

from . import gen_notices, install_markers
from .bundle import shape as apm_pack_shape
from .bundle.always_on import always_on_text, write_always_on_instructions
from .bundle.fixups import (
    apply_display_name,
    apply_plugin_dependencies,
    display_name_of,
    relocate_manifest,
    stamp_version,
    strip_vendor_cruft,
)
from .bundle.licenses import add_licenses, bundle_dep_licenses
from .bundle.manifest import PLUGINS_DIR, bundle_dir
from .bundle.plan import (
    apm_output_name,
    bundle_dir_name,
    pack_plan,
    staged_bundle_dir,
    swap_bundle,
    will_pack,
)
from .core import cli_options, workspace
from .core.cli_options import Log
from .core.errors import LlmctlError, PackError
from .core.markdown_frontmatter import fence_whitespace_warnings
from .core.workspace import Catalogue
from .harness import layout as harness_layout
from .harness import mcp as harness_mcp
from .harness import pi as pi_package
from .harness import prompts as harness_prompts
from .pack import catalog
from .pack.export import export_package, pack_root
from .pack.install import audit_export, install_reproducibly
from .pack.marketplace import (
    README_SOURCE,
    catalogue_entries,
    check_readme_plugin_table,
    copy_marketplace_files,
    emit_catalogue,
    read_catalogue,
    sync,
)
from .pack.run import run
from .releases import changelog
from .releases import notes as release_notes
from .releases import plan as release_plan


class PackReport(NamedTuple):
    """What a sync did: bundles built, bundles left alone, paths deleted."""

    packed: list[str]
    kept: list[str]
    removed: list[str]
    versions: dict[str, str]


@dataclass(frozen=True, kw_only=True)
class Packer:
    """The parts of a pack run that are the same for every package."""

    root: Path  # `pack_root`: the worktree, or the HEAD export
    plugins_dir: Path
    dep_map: dict
    scratch: Path
    owners: harness_mcp.McpServerOwners
    log: Callable = print

    def pack(self, package: workspace.Package, version: str, category: str) -> Path:
        """Export, stamp, install, audit, pack and finish one bundle in scratch.

        The bundle is returned, not written to `plugins_dir`: `swap_bundle` puts it
        there once every bundle of the pack has been built, so a failure leaves the
        marketplace as it was.
        """
        display_name = self._export(package, version)
        apm_output = self._apm_pack(package, version)
        bundle_dir = self._stage(package, apm_output)
        self._require_expected_shape(package, bundle_dir)
        self._make_claude_plugin(bundle_dir, package, display_name)
        carried = self._add_licences(bundle_dir, package, version)
        self._write_harness_copies(bundle_dir, package, category, carried)
        return bundle_dir

    def _export_dir(self, package: workspace.Package) -> Path:
        return self.scratch / package.directory

    def _packed_dir(self, package: workspace.Package) -> Path:
        return self.scratch / f"{package.directory}.packed"

    def _export(self, package: workspace.Package, version: str) -> str | None:
        """Export the package's sources to scratch at `version`; return its display name."""
        export = self._export_dir(package)
        export_package(self.root, package.directory, export)
        stamp_version(export / "apm.yml", version)
        display_name = display_name_of(export / "apm.yml")
        if not (export / "apm.lock.yaml").is_file():
            raise PackError(
                f"{package.name}: packages/{package.directory}/apm.lock.yaml is "
                f"missing; commit one "
                "(update.py produces it) before packing"
            )
        return display_name

    def _apm_pack(self, package: workspace.Package, version: str) -> Path:
        """Install from the committed lockfile, audit, and `apm pack`; return apm's output."""
        export = self._export_dir(package)
        packed = self._packed_dir(package)
        shutil.rmtree(packed, ignore_errors=True)

        install_reproducibly(export, package.name)
        audit_export(export, package.name, self.log)
        run(["apm", "pack", "-o", str(packed)], export)
        shutil.rmtree(export, ignore_errors=True)

        apm_output = packed / apm_output_name(package.name, version)
        if not apm_output.is_dir():
            raise PackError(f"{package.name}: apm pack did not produce {apm_output}")
        return apm_output

    def _stage(self, package: workspace.Package, apm_output: Path) -> Path:
        """Move apm's output into the staged bundle folder and drop the pack folder."""
        bundle_dir = staged_bundle_dir(self.scratch, package)
        shutil.rmtree(bundle_dir.parent, ignore_errors=True)
        bundle_dir.parent.mkdir(parents=True)
        shutil.move(str(apm_output), str(bundle_dir))
        shutil.rmtree(self._packed_dir(package), ignore_errors=True)
        return bundle_dir

    def _require_expected_shape(self, package: workspace.Package, bundle_dir: Path) -> None:
        if shape := apm_pack_shape.problems(bundle_dir):
            raise PackError(
                f"{package.name}: apm pack output changed shape ({'; '.join(shape)}); "
                f"{apm_pack_shape.REMEDY}"
            )
        self.log("       apm pack output: expected shape")

    def _make_claude_plugin(
        self, bundle_dir: Path, package: workspace.Package, display_name: str | None
    ) -> None:
        """Turn apm's layout into a Claude plugin: no vendored cruft, manifest at the root."""
        dropped = strip_vendor_cruft(bundle_dir)
        if dropped:
            paths = ", ".join(dropped)
            self.log(f"       stripped {len(dropped)} vendored path(s): {paths}")
        if not relocate_manifest(bundle_dir):
            raise PackError(f"{package.name}: packed bundle has no plugin.json")
        apply_display_name(bundle_dir, display_name)
        apply_plugin_dependencies(bundle_dir, package.plugin_dependencies)

    def _add_licences(
        self, bundle_dir: Path, package: workspace.Package, version: str
    ) -> list[str]:
        carried = add_licenses(
            self.root,
            bundle_dir,
            package.name,
            version,
            bundle_dep_licenses(bundle_dir, self.dep_map),
        )
        self.log("       licences: {}".format(", ".join(carried)))
        return carried

    def _write_harness_copies(
        self, bundle_dir: Path, package: workspace.Package, category: str, carried: list[str]
    ) -> None:
        harness_layout.write_harness_components(
            bundle_dir,
            category=category,
            license_expression=" AND ".join(carried),
            owners=self.owners,
            mcp_sources=package.mcp_sources,
            log=self.log,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PackInputs:
    """What every bundle of one pack is rendered against, all read from one root."""

    packages: list[workspace.Package]
    catalogue: Catalogue
    marketplace_name: str
    owners: harness_mcp.McpServerOwners


def read_pack_inputs(root: Path) -> PackInputs:
    """The packages, catalogue, marketplace name and MCP server owners under `root`."""
    packages = workspace.packages(root)
    catalogue = read_catalogue(root)
    name = workspace.marketplace_name(catalogue)
    owners = harness_mcp.McpServerOwners.from_packages(packages, name)
    return PackInputs(packages=packages, catalogue=catalogue, marketplace_name=name, owners=owners)


class _Built(NamedTuple):
    """Which bundles a pack keeps, which it packs, and where the packed ones are staged."""

    packed: list[str]
    kept: list[str]
    staged: list[tuple[str, Path]]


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
    _check_readme(root, entries)
    categories = {entry["name"]: entry["category"] for entry in entries}
    _require_versions(inputs.packages, versions)

    packer = _packer_for(root, marketplace, scratch, inputs, log)
    marketplace.mkdir(parents=True, exist_ok=True)
    built = _build_bundles(packer, inputs.packages, versions, repack, categories)
    # Only now does the live tree change: a bundle that failed above left it as it was.
    for bundle, staged in built.staged:
        swap_bundle(staged, packer.plugins_dir / bundle)

    bundles = [bundle_dir_name(name) for name in versions]
    removed = _emit_marketplace_files(root, marketplace, inputs, entries, versions, bundles, log)
    _write_bundle_docs(marketplace, bundles, releases, pi_sections)
    install_markers.write_codex_roles(marketplace, bundles, inputs.marketplace_name)
    _write_pi_package(marketplace, inputs, bundles, versions, log)
    run(["apm", "pack"], marketplace)
    catalog.write(marketplace, bundles, packed_delivery(marketplace, bundles))
    for warning in fence_whitespace_warnings(packer.plugins_dir):
        log(f"[warning] {warning}")
    gen_notices.write(root, marketplace)
    log(
        f"[done] {len(built.packed)} bundle(s) packed, {len(built.kept)} kept, both "
        f"marketplace manifests in {marketplace}"
    )
    return PackReport(built.packed, built.kept, removed, versions)


def _check_readme(root: Path, entries: list[dict[str, str]]) -> None:
    if (readme := root / README_SOURCE).is_file():
        check_readme_plugin_table(
            readme.read_text(encoding="utf-8"), [entry["name"] for entry in entries]
        )


def _require_versions(packages: Sequence[workspace.Package], versions: dict[str, str]) -> None:
    missing = {p.name for p in packages} - set(versions)
    if missing:
        raise PackError("no version for {}".format(", ".join(sorted(missing))))


def _packer_for(
    root: Path, marketplace: Path, scratch: Path, inputs: PackInputs, log: Log
) -> Packer:
    # Workspace data, not tooling data: a private repo declares its own
    # upstreams, and holds none of this code. Absent means none.
    return Packer(
        root=root,
        plugins_dir=marketplace / PLUGINS_DIR,
        dep_map=gen_notices.read_license_map(root / "dependency-licenses.yml"),
        scratch=scratch,
        owners=inputs.owners,
        log=log,
    )


def _build_bundles(
    packer: Packer,
    packages: Sequence[workspace.Package],
    versions: dict[str, str],
    repack: set[str],
    categories: dict[str, str],
) -> _Built:
    built = _Built(packed=[], kept=[], staged=[])
    for package in packages:
        version = versions[package.name]
        bundle = bundle_dir_name(package.name)
        if not will_pack(packer.plugins_dir, package.name, version, repack):
            built.kept.append(bundle)
            continue
        packer.log(f"[pack] {package.name} {version}")
        built.staged.append((bundle, packer.pack(package, version, categories[package.name])))
        built.packed.append(bundle)
    return built


def _emit_marketplace_files(
    root: Path,
    marketplace: Path,
    inputs: PackInputs,
    entries: list[dict[str, str]],
    versions: dict[str, str],
    bundles: list[str],
    log: Log,
) -> list[str]:
    """Write the catalogue and copied sources, delete the rest; return what was deleted."""
    emit_catalogue(inputs.catalogue, marketplace, entries, versions)
    copy_marketplace_files(root, marketplace)
    removed = sync(marketplace, set(bundles))
    for entry in removed:
        log(f"[sync] removed {entry}")
    return removed


def _write_bundle_docs(
    marketplace: Path,
    bundles: list[str],
    releases: Sequence[changelog.Entry],
    pi_sections: Sequence[changelog.PiSection],
) -> None:
    write_always_on_instructions(marketplace, bundles)
    changelog.write(marketplace, releases)
    changelog.write_pi(marketplace, pi_sections)


def _write_pi_package(
    marketplace: Path,
    inputs: PackInputs,
    bundles: list[str],
    versions: dict[str, str],
    log: Log,
) -> None:
    pi_package.write_pi_agents(marketplace, bundles, log=log)
    extensions = pi_package.write_pi_extensions(
        marketplace,
        bundles,
        instructions={b: always_on_text(bundle_dir(marketplace, b)) for b in bundles},
        log=log,
    )
    pi_package.write_pi_package(
        marketplace,
        inputs.catalogue,
        name=inputs.marketplace_name,
        versions=versions,
        extensions=extensions,
    )


def prompt_skills(bundle_dir: Path) -> dict[str, str]:
    """Each packed command mapped to the skill `harness_prompts.write_prompt_skills` wrote
    it as, where that skill is in the bundle; a bundle packed without them maps nothing."""
    commands = bundle_dir / "commands"
    return {
        command.name: name
        for command in sorted(commands.glob("*.md") if commands.is_dir() else [])
        if (
            bundle_dir
            / "skills"
            / (name := harness_prompts.prompt_skill_name(command))
            / "SKILL.md"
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
        folder = bundle_dir(marketplace, bundle)
        delivery[bundle] = catalog.PackedDelivery(
            prompt_skills=prompt_skills(folder),
            pi_extension=pi_package.extension_data(
                folder, instructions=always_on_text(folder), log=lambda *_: None
            ),
        )
    return delivery


def version_map(ws: Path, root: Path, plans: Sequence[release_plan.Plan]) -> dict[str, str]:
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
        version = release_plan.version_of(release_plan.last_tag(ws, package.name))
        if not version:
            raise PackError(
                f"{package.name} has never been released and is not part of this "
                "release, so its bundle has no version; seed a tag "
                "first"
            )
        versions[package.name] = version
    return versions


def preview_changelogs(
    ws: Path, root: Path, plans: Sequence[release_plan.Plan]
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


def ensure_checkout(marketplace: Path) -> None:
    """Refuse a marketplace path that is not a git clone: the pack commits into it."""
    if not (marketplace / ".git").exists():
        sys.stderr.write(f"{marketplace} is not a git checkout -- pass the marketplace clone\n")
        raise typer.Exit(1)


def named_packages(ws: Path, package: list[str]) -> set[str] | None:
    """The packages `--package` names, or None when it names none."""
    return {p.name for p in workspace.select(ws, package)} if package else None


def repack_set(
    versions: dict[str, str],
    plans: Sequence[release_plan.Plan],
    *,
    everything: bool,
    named: set[str] | None,
) -> set[str]:
    """Which bundles to pack afresh: the named ones, else every package or only the planned ones."""
    if named is not None:
        return named
    return set(versions) if everything else {p.name for p in plans}


def preview_pack(marketplace: Path, versions: dict[str, str], repack: set[str]) -> None:
    """Print what a pack would do to each bundle, without writing anything."""
    for state, name, version in pack_plan(marketplace / PLUGINS_DIR, versions, repack):
        print(f"[{state}] {name} {version}")
    print("\n[dry-run] no files written")


def pack_worktree(
    ws: Path,
    root: Path,
    marketplace: Path,
    plans: Sequence[release_plan.Plan],
    versions: dict[str, str],
    repack: set[str],
    scratch: Path,
) -> None:
    """Pack the worktree's packages into `marketplace`, with the changelogs previewed from it."""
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


def main(
    repo: Path = cli_options.REPO_OPTION,
    marketplace: Path = cli_options.MARKETPLACE_OPTION,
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
    ensure_checkout(marketplace)
    scratch = ws / "build"
    try:
        # A local pack reads the worktree throughout: the plan, the versions and the content.
        plans, _ = release_plan.plan(ws, ref=None, fetch=True)
        with pack_root(ws, "worktree", scratch) as root:
            versions = version_map(ws, root, plans)
            repack = repack_set(versions, plans, everything=all_, named=named_packages(ws, package))
            if dry_run:
                preview_pack(marketplace, versions, repack)
                return
            pack_worktree(ws, root, marketplace, plans, versions, repack, scratch)
    except LlmctlError as exc:
        raise cli_options.die(exc) from None


def cli() -> None:
    typer.run(main)
