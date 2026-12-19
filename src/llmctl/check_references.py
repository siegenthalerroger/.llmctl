"""Check that every skill or agent a package's steering names is one it will have.

A plugin is installed on its own, so a skill that tells the model to load a
skill, or dispatch an agent, from another package works only where that package
is installed too. A package may name, without condition, what it carries
itself (its `.apm/` content and the upstream skills and agents its lockfile
deploys) and what the packages in its `pluginDependencies:` carry. Anything
else some other package in the workspace owns is a finding, unless the file
lists the name under `metadata.softReferences`, which says the text already
degrades when it is missing ("if a code-review agent is available").

A reference is one of these, and only for a name some workspace package owns:

    `name` skill    `name` agent    *Display Name* agent    Display Name agent
    a link into skills/<name>/ or agents/<name>.agent.md

check.py imports `check()` for its `references` gate. Rules:
CONTRIBUTING.md#package-dependencies.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from . import workspace

__all__ = [
    "CROSS_MARKETPLACE",
    "DEPENDENCIES_KEY",
    "SOFT_KEY",
    "Owned",
    "Report",
    "check",
    "declared_dependencies",
    "owned_by",
    "references_in",
]

# The apm.yml key naming the sibling plugins a package depends on. APM ignores
# it (and warns, as for `displayName`); the packer copies it into the Claude
# manifest's `dependencies`.
DEPENDENCIES_KEY = "pluginDependencies"
# Why a `name@marketplace` entry is refused, in the gate and the packer alike.
CROSS_MARKETPLACE = (
    "names a plugin in another marketplace, which is not supported: Claude Code "
    "needs `allowCrossMarketplaceDependenciesOn` in this marketplace's "
    "marketplace.json for it, APM refuses that key, and without it the plugin "
    "installs but fails to load (siegenthalerroger/.llmctl#102)"
)
# The frontmatter key, under `metadata`, naming references that may be missing.
SOFT_KEY = "softReferences"

_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
_DEPLOYED = re.compile(r"^\.claude/(skills|agents)/([^/]+?)(?:\.agent)?(?:\.md)?$")
_AGENT_WORD = r"(?:sub-?)?agents?\b"


class Report(NamedTuple):
    """What one pass found. `errors` fail the gate."""

    errors: list[tuple[str, str]]
    checked: int


@dataclass(frozen=True, slots=True)
class Owned:
    """The skills and agents one package carries, by every name a text may use."""

    skills: frozenset[str]
    agents: frozenset[str]  # file stems
    agent_titles: Mapping[str, str]  # display `name:` -> stem

    def names(self) -> frozenset[str]:
        return self.skills | self.agents


def _frontmatter(text: str) -> dict:
    match = _FRONTMATTER.match(text)
    if not match:
        return {}
    try:
        data = YAML(typ="safe").load(match.group(1))
    except YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def owned_by(package_dir: Path, lock: Mapping | None) -> Owned:
    """What `package_dir` carries: its own `.apm/` content plus what its lockfile deploys."""
    apm = package_dir / ".apm"
    skills = {p.parent.name for p in (apm / "skills").glob("*/SKILL.md")}
    agents: set[str] = set()
    titles: dict[str, str] = {}
    for path in (apm / "agents").glob("*.md"):
        stem = path.name.removesuffix(".md").removesuffix(".agent")
        agents.add(stem)
        title = _frontmatter(path.read_text(encoding="utf-8")).get("name")
        if isinstance(title, str) and title.strip():
            titles[title.strip()] = stem
    for dep in (lock or {}).get("dependencies") or []:
        for deployed in dep.get("deployed_files") or []:
            if match := _DEPLOYED.match(str(deployed)):
                (skills if match.group(1) == "skills" else agents).add(match.group(2))
    return Owned(frozenset(skills), frozenset(agents), titles)


def declared_dependencies(manifest: Mapping) -> list[str]:
    """The plugin names a package manifest lists under `pluginDependencies`."""
    value = manifest.get(DEPENDENCIES_KEY) or []
    if isinstance(value, str):
        value = [value]
    return [str(name) for name in value]


def soft_references(meta: Mapping) -> set[str]:
    metadata = meta.get("metadata")
    value = metadata.get(SOFT_KEY) if isinstance(metadata, Mapping) else None
    if isinstance(value, str):
        return {value}
    return {str(name) for name in value or []}


def _patterns(owned: Owned) -> list[tuple[str, re.Pattern[str]]]:
    """(canonical name, pattern) for every way a text can name what `owned` carries."""
    found: list[tuple[str, re.Pattern[str]]] = []
    for name in owned.skills:
        escaped = re.escape(name)
        found.append(
            (name, re.compile(rf"`{escaped}`\*?\s+skills?\b|skills/{escaped}/|Skill\({escaped}\)"))
        )
    for stem in owned.agents:
        escaped = re.escape(stem)
        found.append(
            (stem, re.compile(rf"`{escaped}`\*?\s+{_AGENT_WORD}|agents/{escaped}(?:\.agent)?\.md"))
        )
    for title, stem in owned.agent_titles.items():
        escaped = re.escape(title)
        found.append((stem, re.compile(rf"(?<![\w-])\*?{escaped}\*?\s+{_AGENT_WORD}")))
    return found


def references_in(text: str, owned: Owned) -> set[str]:
    """The names in `owned` that `text` references, as canonical skill names or agent stems."""
    return {name for name, pattern in _patterns(owned) if pattern.search(text)}


def _steering_files(package_dir: Path) -> Iterable[Path]:
    return sorted((package_dir / ".apm").rglob("*.md"))


def _soft_for(path: Path, package_dir: Path) -> set[str]:
    """The soft references a file may make: its own, and its skill's for a file inside one."""
    soft = soft_references(_frontmatter(path.read_text(encoding="utf-8")))
    skills = package_dir / ".apm" / "skills"
    if path.is_relative_to(skills) and path.name != "SKILL.md":
        owner = skills / path.relative_to(skills).parts[0] / "SKILL.md"
        if owner.is_file():
            soft |= soft_references(_frontmatter(owner.read_text(encoding="utf-8")))
    return soft


def _closure(name: str, deps: Mapping[str, Sequence[str]]) -> set[str]:
    """`name` and every package it depends on, directly or not."""
    seen: set[str] = set()
    pending = [name]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(deps.get(current, ()))
    return seen


def check(repo: Path) -> Report:
    """Every unresolved cross-package reference, and every unusable dependency entry."""
    repo = repo.resolve()
    packages = workspace.packages(repo)
    owned = {
        p.name: owned_by(p.worktree_path, workspace.read_lock(p.worktree_path / "apm.lock.yaml"))
        for p in packages
    }
    deps = {p.name: declared_dependencies(p.manifest) for p in packages}
    errors: list[tuple[str, str]] = []
    checked = 0
    for package in packages:
        manifest = f"packages/{package.directory}/apm.yml"
        for dep in deps[package.name]:
            if "@" in dep:
                errors.append((manifest, f"{DEPENDENCIES_KEY}: {dep!r} {CROSS_MARKETPLACE}"))
            elif dep == package.name:
                errors.append((manifest, f"{DEPENDENCIES_KEY} names the package itself"))
            elif dep not in owned:
                errors.append(
                    (manifest, f"{DEPENDENCIES_KEY}: {dep!r} is not a package in this workspace")
                )
        reachable = _closure(package.name, deps)
        resolvable = set().union(*(owned[name].names() for name in reachable if name in owned))
        # Every package outside reach that carries each name, for the message.
        foreign: dict[str, list[str]] = {}
        for other, carried in owned.items():
            if other not in reachable:
                for name in carried.names():
                    foreign.setdefault(name, []).append(other)
        others = [owned[other] for other in owned if other not in reachable]
        for path in _steering_files(package.worktree_path):
            checked += 1
            text = path.read_text(encoding="utf-8")
            soft = _soft_for(path, package.worktree_path)
            rel = path.relative_to(repo).as_posix()
            hits = set().union(*(references_in(text, carried) for carried in others))
            # A name the package or a dependency carries resolves there, whoever
            # else carries it too.
            for name in sorted(hits - resolvable - soft):
                owners = " or ".join(sorted(foreign[name]))
                errors.append(
                    (
                        rel,
                        f"names {name!r}, which only {owners} carries; declare that "
                        f"package in {DEPENDENCIES_KEY}, or make the text degrade without it "
                        f"and list the name under metadata.{SOFT_KEY}",
                    )
                )
    return Report(errors, checked)
