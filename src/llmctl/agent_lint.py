"""What packing an agent would refuse or warn about, without a pack.

The frontmatter gate calls `lint`, which runs the renderers themselves
(`agent_render`), so the gate and the packer cannot disagree about a value.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from .agent_render import render_codex, render_copilot, render_pi
from .agent_source import Agent, RenderError, read_codex_model, read_copilot_models
from .agent_vocabulary import CLAUDE_MODEL, COPILOT_IGNORED_KEY_REPLACEMENTS, EFFORTS

__all__ = [
    "Findings",
    "lint",
]


@dataclass(frozen=True, slots=True)
class Findings:
    """What `lint` found: values no harness can run, and values one renders lossily."""

    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _claude_findings(meta: Mapping[str, object]) -> Findings:
    """Claude Code's own keys, which APM ships verbatim: `model` and `effort`.

    `effort` is also the other renderers' fallback, and Copilot installed through
    `apm install` reads the source as is, which carries an effort level to it
    only as `reasoning-effort`; so that key is expected beside `effort`, equal to it.
    """
    errors: list[str] = []
    warnings: list[str] = []
    model = meta.get("model")
    if model is not None and not (isinstance(model, str) and CLAUDE_MODEL.match(model)):
        errors.append(
            f"`model` {model!r} is not a Claude Code model: use an alias such as `sonnet`, "
            "a `claude-…` ID or `inherit`. Copilot reads the same key, so put Copilot "
            "model IDs under `metadata.models.copilot`"
        )
    effort = meta.get("effort")
    if effort is not None and effort not in EFFORTS["claude"]:
        errors.append(f"`effort` {effort!r} is not one of {', '.join(EFFORTS['claude'])}")
    reasoning = meta.get("reasoning-effort")
    if effort is not None and "reasoning-effort" not in meta:
        warnings.append(
            f"`effort` is set but `reasoning-effort` is not; Copilot installed through "
            f"`apm install` reads only the latter, so write `reasoning-effort: {effort}`"
        )
    elif reasoning is not None and effort is not None and reasoning != effort:
        warnings.append(
            f"`reasoning-effort` ({reasoning}, Copilot/Pi/Codex) differs from `effort` "
            f"({effort}, Claude Code); the agent thinks at different depths per harness"
        )
    warnings += [
        f"Copilot CLI ignores `{key}`; use `{use}`"
        for key, use in COPILOT_IGNORED_KEY_REPLACEMENTS.items()
        if key in meta
    ]
    return Findings(tuple(errors), tuple(warnings))


_OPENAI_MODEL: Final = re.compile(r"^gpt-(?P<version>\d+(?:\.\d+)*)-(?P<family>[a-z]+)$")


def _model_generation_warnings(meta: Mapping[str, object]) -> tuple[str, ...]:
    """Warn when Copilot and Codex name one OpenAI family at different generations.

    Both catalogues list most generations, so a mismatch usually means one
    entry was written by hand or kept from an older refresh.
    """
    try:
        copilot = read_copilot_models(meta)
        codex = read_codex_model(meta)
    except RenderError:
        return ()  # the renderers report the malformed value
    codex_match = _OPENAI_MODEL.match(codex or "")
    if codex_match is None:
        return ()
    family = codex_match["family"]
    copilot_versions = {
        match["version"]
        for match in map(_OPENAI_MODEL.match, copilot)
        if match is not None and match["family"] == family
    }
    if not copilot_versions or codex_match["version"] in copilot_versions:
        return ()
    names = ", ".join(f"gpt-{version}-{family}" for version in sorted(copilot_versions))
    return (
        f"`metadata.models.codex` is `{codex}` but `metadata.models.copilot` names {names}: "
        "the same family at another generation; check both against their catalogues",
    )


def lint(agent: Agent) -> Findings:
    """What packing `agent` would refuse or warn about, on every harness, without a pack.

    Claude's keys are checked directly; the other harnesses' by running their
    renderers, so the frontmatter gate cannot pass what the packer would
    refuse. The package's MCP servers are unknown here, so the servers the
    agent names count as installed: a denied single MCP tool then yields the
    same Copilot warning as packing.
    """
    restrictions = agent.restrictions
    named = sorted({ref.server for ref in (*restrictions.allowed_mcp, *restrictions.denied_mcp)})
    claude = _claude_findings(agent.meta)
    errors = list(claude.errors)
    warnings = [
        *claude.warnings,
        *_model_generation_warnings(agent.meta),
        *(
            f"`{name}` is a Claude Code plugin tool name, which only Claude Code has; for a "
            "server a package here declares, write `mcp__<server>` and the packer adds it"
            for name in restrictions.claude_plugin_names
        ),
    ]
    for render in (
        lambda: render_copilot(agent, mcp_servers=named),
        lambda: render_pi(agent),
        lambda: render_codex(agent, plugin_id_by_server=None),
    ):
        try:
            warnings.extend(render().warnings)
        except RenderError as error:
            errors.append(str(error))
    return Findings(tuple(dict.fromkeys(errors)), tuple(dict.fromkeys(warnings)))
