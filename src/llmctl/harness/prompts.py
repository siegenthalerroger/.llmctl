"""Prompts as user-invoked skills, for the harnesses that read no prompt files from a plugin."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from llmctl.core.cli_options import Log
from llmctl.core.errors import LayoutError
from llmctl.core.markdown_frontmatter import frontmatter_block
from llmctl.core.markdown_links import write_relinked_copy

__all__ = [
    "CODEX_SKILL_POLICY",
    "prompt_skill_name",
    "prompt_skill_names",
    "render_prompt_skill",
    "write_prompt_skills",
]

# A skill name as the Agent Skills spec allows it, which is also its directory.
_SKILL_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SKILL_NAME_MAX = 64
# Frontmatter a prompt carries that a skill copy keeps; every other key (`agent`,
# Claude's `skills` preload) has no skill equivalent.
_PROMPT_KEYS_KEPT = ("description", "argument-hint", "license", "metadata")
# Codex's per-skill sidecar: implicit invocation off, so the skill is left out of
# the model's catalogue and runs only when the user names it
# (openai/codex `skills/src/metadata.rs`, `ext/skills/src/provider/host.rs`).
CODEX_SKILL_POLICY = "policy:\n  allow_implicit_invocation: false\n"


def _split_frontmatter(text: str, label: str) -> tuple[dict[str, Any], str]:
    frontmatter = frontmatter_block(text.replace("\r\n", "\n"))
    if frontmatter.block is None:
        problem = "; ".join(frontmatter.problems) or "no frontmatter"
        raise LayoutError(f"{label}: {problem}")
    meta = YAML(typ="safe").load(frontmatter.block) or {}
    if not isinstance(meta, dict):
        raise LayoutError(f"{label}: frontmatter is not a YAML mapping")
    return meta, frontmatter.body


def prompt_skill_name(path: Path) -> str:
    """The skill a prompt becomes: its file stem, the identity every copy shares.

    The command path (Claude, Pi) names a prompt by its file, so the skill copy
    does too; a frontmatter `name` would let the two disagree, and is ignored.
    """
    name = path.name.removesuffix(".md").removesuffix(".prompt")
    if not _SKILL_NAME.match(name) or len(name) > _SKILL_NAME_MAX:
        raise LayoutError(
            f"{path.name}: prompt name {name!r} is not a valid skill name "
            "(lowercase letters, digits and single hyphens, at most 64 characters)"
        )
    return name


def prompt_skill_names(bundle_dir: Path) -> list[str]:
    """The skills `write_prompt_skills` writes into a bundle, one per packed command."""
    commands = bundle_dir / "commands"
    return (
        [prompt_skill_name(p) for p in sorted(commands.glob("*.md"))] if commands.is_dir() else []
    )


def render_prompt_skill(meta: Mapping[str, Any], body: str, *, name: str) -> str:
    """A prompt as a skill only the user invokes.

    `disable-model-invocation: true` keeps it out of the model's skill listing
    where the harness honours the key (Claude Code, Copilot CLI, VS Code, Pi);
    Codex reads the `agents/openai.yaml` sidecar instead. `$ARGUMENTS` stays as
    written: Claude substitutes it in a skill too, and elsewhere it reads as the
    placeholder it is, with the user's text in the same message.
    """
    lines = ["---", f"name: {name}"]
    for key in _PROMPT_KEYS_KEPT:
        if key not in meta:
            continue
        value = meta[key]
        if isinstance(value, str):
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")
        if key == "description":
            lines.append("disable-model-invocation: true")
    if "description" not in meta:
        raise LayoutError(f"prompt {name!r} has no description, which a skill requires")
    lines.append("---")
    return "\n".join(lines) + "\n" + body


def write_prompt_skills(bundle_dir: Path, *, log: Log = print) -> None:
    """Write each packed command (a source prompt) as a user-invoked skill.

    Codex under a root Agent Plugins manifest loads only `./skills` and
    `./mcp.json`, and VS Code reads no prompt files from a plugin, so a prompt
    reaches them only as a skill. Claude Code keeps APM's `commands/`: given a
    command and a skill of one name it lists one entry and runs the command
    (observed on 2.1.346). A prompt named like a skill the bundle already
    carries stops the pack, since one would shadow the other.
    """
    source_dir = bundle_dir / "commands"
    if not source_dir.is_dir():
        return
    skills_dir = bundle_dir / "skills"
    written: list[str] = []
    for path in sorted(source_dir.glob("*.md")):
        label = f"{bundle_dir.name}: commands/{path.name}"
        meta, body = _split_frontmatter(path.read_text(encoding="utf-8"), label)
        name = prompt_skill_name(path)
        target_dir = skills_dir / name
        if target_dir.exists():
            raise LayoutError(
                f"{bundle_dir.name}: prompt {name!r} and skill {name!r} share a name; "
                "the prompt is also packed as a skill, so rename one"
            )
        target_dir.mkdir(parents=True)
        write_relinked_copy(
            render_prompt_skill(meta, body, name=name),
            source_dir=source_dir,
            target=target_dir / "SKILL.md",
            rewrites_links=True,
        )
        sidecar = target_dir / "agents" / "openai.yaml"
        sidecar.parent.mkdir()
        sidecar.write_text(CODEX_SKILL_POLICY, encoding="utf-8", newline="\n")
        written.append(name)
    if written:
        log(f"       skills (from prompts, user-invoked): {', '.join(written)}")
