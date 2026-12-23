"""What the frontmatter gate adds to the agent lint: its findings reach the gate's
report, and the keys of harnesses this repository no longer deploys to are refused.

The rules for each key are tested where they live, in test_agent_render.py.
"""

from __future__ import annotations

import textwrap
import unittest

from llmctl import check_frontmatter

BASE = """\
name: "Probe"
description: "Probe agent. ALWAYS invoke for probes."
"""


def check(extra: str) -> tuple[list[str], list[str]]:
    """(errors, warnings) for the probe agent with `extra` added to its frontmatter."""
    text = "---\n" + BASE + textwrap.dedent(extra) + "---\n\nBody.\n"
    return check_frontmatter.validate("packages/p/.apm/agents/probe.agent.md", "agent", text)


def errors_for(extra: str) -> list[str]:
    return check(extra)[0]


class AgentRulesTest(unittest.TestCase):
    def test_an_agent_every_harness_can_run_passes(self) -> None:
        errors, warnings = check("model: sonnet\neffort: high\nreasoning-effort: high\n")
        self.assertEqual((errors, warnings), ([], []))

    def test_every_error_the_lint_finds_is_a_gate_error(self) -> None:
        # Pi and Codex each lack the level, so the lint reports two errors.
        self.assertEqual(len(errors_for("reasoning-effort: none\n")), 2)

    def test_every_warning_the_lint_finds_is_a_gate_warning(self) -> None:
        errors, warnings = check("disallowedTools: Bash, mcp__github\n")
        self.assertEqual(errors, [])
        self.assertTrue(any("Pi cannot exclude" in w for w in warnings), warnings)
        self.assertTrue(any("so it keeps Bash" in w for w in warnings), warnings)

    def test_frontmatter_the_agent_parser_refuses_is_one_error(self) -> None:
        self.assertEqual(
            errors_for("tools: []\n"),
            [
                "`tools` is present but names no tool; omit it to keep every tool, "
                "or list the tools the agent may use"
            ],
        )

    def test_keys_of_the_removed_local_harness_are_refused(self) -> None:
        for extra, key in (
            ("handoffs:\n  - label: Next\n    agent: Other\n", "`handoffs`"),
            ('argument-hint: "What to look for"\n', "`argument-hint`"),
            ("target: vscode\n", "`target: vscode`"),
        ):
            with self.subTest(key=key):
                errors = errors_for(extra)
                self.assertEqual(len(errors), 1, errors)
                self.assertTrue(errors[0].startswith(key), errors)
        self.assertEqual(errors_for("target: github-copilot\n"), [])

    def test_codex_keys_a_role_file_cannot_apply_are_refused(self) -> None:
        for extra, key in (
            ("sandbox_mode: read-only\n", "`sandbox_mode`"),
            ("approval_policy: never\n", "`approval_policy`"),
            ("mcp_servers: {}\n", "`mcp_servers`"),
        ):
            with self.subTest(key=key):
                errors = errors_for(extra)
                self.assertEqual(len(errors), 1, errors)
                self.assertTrue(errors[0].startswith(key), errors)
        self.assertEqual(errors_for("agents: ['Explore']\n"), [])

    def test_skills_are_not_held_to_agent_rules(self) -> None:
        text = (
            '---\nname: "s"\ndescription: "Skill. ALWAYS use for s."\n'
            "model: claude-sonnet-5.5\n---\n\nBody.\n"
        )
        errors, _ = check_frontmatter.validate("packages/p/.apm/skills/s/SKILL.md", "skill", text)
        self.assertFalse(any("`model`" in e for e in errors), errors)
