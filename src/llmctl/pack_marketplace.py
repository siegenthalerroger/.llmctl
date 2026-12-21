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

from . import (
    apm_pack_shape,
    catalog,
    changelog,
    check_references,
    gen_notices,
    harness_layout,
    install_markers,
    pi_package,
    release_notes,
    workspace,
)
from . import versions as versionlib
from .always_on import always_on_text, write_always_on_instructions
from .bundle_fixups import (
    apply_display_name,
    apply_plugin_dependencies,
    display_name_of,
    relocate_manifest,
    stamp_version,
    strip_vendor_cruft,
)
from .bundle_licenses import add_licenses, bundle_dep_licenses
from .bundle_plan import (
    apm_output_name,
    bundle_dir_name,
    pack_plan,
    staged_bundle_dir,
    swap_bundle,
    will_pack,
)
from .marketplace_tree import (
    README_SOURCE,
    catalogue_entries,
    check_readme_plugin_table,
    copy_marketplace_files,
    emit_catalogue,
    read_catalogue,
    sync,
)
from .pack_export import export_package, pack_root
from .pack_install import audit_export, install_reproducibly
from .pack_run import PackError, run
from .workspace import Catalogue, Log, WorkspaceError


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
