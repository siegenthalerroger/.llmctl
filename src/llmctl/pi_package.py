"""Make the marketplace root itself the Pi package.

Pi installs a package from the root of a git repository (`pi install git:...`)
and reads a `pi` key in its package.json; it has no notion of a plugin
marketplace or of selecting a subdirectory. Its package.json points Pi at every
bundle's skills and commands by glob. Agents differ: the pi-subagents extension
reads `pi.subagents.agents`, which takes directories, not globs, so every
bundle's agents are rendered into one flat directory, and agent names must be
unique across bundles.

    package.json                    Pi                            write_pi_package
    pi/agents/*.md                  pi-subagents                  write_pi_agents
"""

from __future__ import annotations

import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from . import agent_render
from .harness_layout import (
    AgentTarget,
    LayoutError,
    prompt_skill_names,
    read_agents,
    write_agent_copies,
    write_json,
)
from .versions import version_key
from .workspace import Catalogue, Log

__all__ = ["AGENTS_DIR", "ROOT_ENTRIES", "write_pi_agents", "write_pi_package"]

AGENTS_DIR: Final = Path("pi") / "agents"
# What the Pi package adds at the marketplace root.
ROOT_ENTRIES: Final = frozenset({"package.json", AGENTS_DIR.parts[0]})


def write_pi_agents(marketplace: Path, bundles: Sequence[str], *, log: Log = print) -> None:
    """Render every bundle's agents into the flat directory pi-subagents reads.

    `bundles` are the bundle directory names under `plugins/`. Every name is
    checked before anything is written, so a clash stops the pack before one
    bundle's copy overwrites another's.
    """
    agents = {
        bundle: read_agents(marketplace / "plugins" / bundle / "agents") for bundle in bundles
    }
    owners: dict[str, str] = {}
    for bundle, files in agents.items():
        for source in files:
            first = owners.setdefault(source.agent.stem, bundle)
            if first != bundle:
                raise LayoutError(
                    f"agent {source.agent.stem!r} is in both {first} and {bundle}; "
                    "pi-subagents has one namespace, so rename one of them"
                )
    target = AgentTarget(
        directory=marketplace / AGENTS_DIR,
        suffix=".md",
        render=agent_render.render_pi,
        rewrites_links=True,
    )
    if target.directory.exists():
        shutil.rmtree(target.directory)
    target.directory.mkdir(parents=True)
    for files in agents.values():
        write_agent_copies(files, target, log=log)


def write_pi_package(
    marketplace: Path, catalogue: Catalogue, *, name: str, versions: Mapping[str, str]
) -> None:
    """Write the package.json that makes the marketplace root installable in Pi.

    Its version is the newest bundle's, so it changes whenever a release does.
    Each prompt is in a bundle twice, as a command and as the skill packed for
    harnesses without a command path; Pi takes the command as a prompt template
    and leaves that skill out, so it lists the prompt once.
    """
    plugins = marketplace / "plugins"
    prompt_skills = [
        f"!plugins/{bundle.name}/skills/{name}"
        for bundle in sorted(plugins.iterdir() if plugins.is_dir() else [])
        for name in prompt_skill_names(bundle)
    ]
    package = {
        "name": name,
        "version": max(versions.values(), key=version_key, default="0.0.0"),
        "private": True,
        "description": str(catalogue.get("description", "")),
        "license": str(catalogue.get("license", "")),
        "keywords": ["pi-package"],
        "pi": {
            "skills": ["./plugins/*/skills", *prompt_skills],
            "prompts": ["./plugins/*/commands/*.md"],
            "subagents": {"agents": [f"./{AGENTS_DIR.as_posix()}"]},
        },
    }
    write_json(marketplace / "package.json", package)
