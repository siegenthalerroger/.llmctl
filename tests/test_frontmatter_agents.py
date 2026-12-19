"""What the frontmatter gate accepts in the agent keys each harness reads differently."""

from __future__ import annotations

import textwrap
import unittest

from llmctl import check_frontmatter as cf

from .support import ROOT

BASE = """\
name: "Probe"
description: "Probe agent. ALWAYS invoke for probes."
"""


def check(extra: str) -> tuple[list[str], list[str]]:
    """(errors, warnings) for the probe agent with `extra` added to its frontmatter."""
    text = "---\n" + BASE + textwrap.dedent(extra) + "---\n\nBody.\n"
    return cf.validate("packages/p/.apm/agents/probe.agent.md", "agent", text)


def errors_for(extra: str) -> list[str]:
    return check(extra)[0]


class AgentRulesTest(unittest.TestCase):
    def test_a_dual_deployed_agent_passes(self) -> None:
        errors, warnings = check(
            """\
            model: sonnet
            effort: high
            reasoning-effort: high
            disallowedTools: Edit, Write, NotebookEdit
            metadata:
              models:
                copilot: [claude-sonnet-5.5, gpt-6.2-sol]
            """
        )
        self.assertEqual(errors, [])
        # A Codex role cannot narrow its parent, which the gate reports as packing does.
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("so it keeps Edit, NotebookEdit, Write", warnings[0])

    def test_model_must_be_a_claude_value(self) -> None:
        for value in ("claude-sonnet-5.5", "gpt-6.2-sol", "[sonnet, opus]", "Claude Sonnet 5"):
            with self.subTest(value=value):
                errors, _ = check(f"model: {value}\n")
                self.assertTrue(any("`model`" in e for e in errors), errors)
        for value in ("haiku", "inherit", "claude-opus-5-5", "opus[1m]"):
            with self.subTest(value=value):
                self.assertEqual(errors_for(f"model: {value}\n"), [])

    def test_copilot_models_are_ids_in_a_list(self) -> None:
        errors, _ = check("metadata:\n  models:\n    copilot: ['Claude Haiku 4.5 (copilot)']\n")
        self.assertTrue(any("not a model ID" in e for e in errors), errors)
        errors, _ = check("metadata:\n  models:\n    copilot: gpt-6.2-sol\n")
        self.assertTrue(any("must be a list" in e for e in errors), errors)

    def test_effort_levels_are_checked_per_harness(self) -> None:
        self.assertTrue(errors_for("effort: none\n"), "Claude must refuse effort: none")
        # One `reasoning-effort` reaches Copilot, Pi and Codex, so each harness that lacks
        # the level says so: Copilot takes `none`, Pi spells it `off`, Codex has neither.
        errors = errors_for("reasoning-effort: none\n")
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(errors_for("reasoning-effort: extreme\n"), "no harness has `extreme`")
        self.assertEqual(errors_for("reasoning-effort: xhigh\n"), [])
        _, warnings = check("effort: high\nreasoning-effort: low\n")
        self.assertTrue(any("differs" in w for w in warnings), warnings)

    def test_tool_restrictions_must_be_renderable(self) -> None:
        for extra in ("tools: [read, search]\n", "tools: [Read, Agent]\n"):
            with self.subTest(extra=extra):
                self.assertTrue(errors_for(extra), f"{extra!r} must be refused")
        self.assertEqual(errors_for("tools: [Read, Grep, Task]\n"), [])
        errors, warnings = check("tools: [Read, mcp__github__get_issue]\n")
        self.assertEqual(errors, [])
        # Codex has no switch for built-in tools, which the gate reports as packing does.
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("Codex cannot limit built-in tools", warnings[0])
        # An allowlist naming only MCP tools still withholds every built-in tool.
        errors, warnings = check("tools: [mcp__docs__search]\n")
        self.assertEqual(errors, [])
        self.assertTrue(any("Codex cannot limit built-in tools" in w for w in warnings), warnings)

    def test_an_empty_tools_key_is_refused(self) -> None:
        for extra in ("tools: []\n", "tools:\n", 'tools: ""\n'):
            with self.subTest(extra=extra):
                self.assertEqual(
                    errors_for(extra),
                    [
                        "`tools` is present but names no tool; omit it to keep every tool, "
                        "or list the tools the agent may use"
                    ],
                )

    def test_a_single_mcp_tool_denial_warns_about_the_copilot_fallback(self) -> None:
        errors, warnings = check("disallowedTools: mcp__github__create_issue\n")
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("dropping the whole `github` server", warnings[0])

    def test_a_whole_server_denial_warns_about_pi(self) -> None:
        errors, warnings = check("disallowedTools: mcp__github\n")
        self.assertEqual(errors, [])
        self.assertTrue(any("Pi cannot exclude" in w for w in warnings), warnings)

    def test_codex_model_is_one_openai_slug(self) -> None:
        self.assertEqual(check("metadata:\n  models:\n    codex: gpt-6.2-sol\n"), ([], []))
        for value in ("haiku", "claude-opus-5-5", "[gpt-6.2-sol]"):
            with self.subTest(value=value):
                errors, _ = check(f"metadata:\n  models:\n    codex: {value}\n")
                self.assertTrue(any("models.codex" in e for e in errors), errors)

    def test_spellings_copilot_ignores_are_flagged(self) -> None:
        _, warnings = check("models: [gpt-6.2-sol]\nreasoningEffort: low\n")
        self.assertEqual(sorted(w.split("`")[1] for w in warnings), ["models", "reasoningEffort"])

    def test_skills_are_not_held_to_agent_rules(self) -> None:
        text = (
            '---\nname: "s"\ndescription: "Skill. ALWAYS use for s."\n'
            "model: claude-sonnet-5.5\n---\n\nBody.\n"
        )
        errors, _ = cf.validate("packages/p/.apm/skills/s/SKILL.md", "skill", text)
        self.assertFalse(any("`model`" in e for e in errors), errors)

    def test_every_agent_in_this_repository_passes(self) -> None:
        report = cf.check(ROOT)
        agent_errors = [(f, e) for f, e in report.errors if f.endswith(".agent.md")]
        self.assertEqual(agent_errors, [])


if __name__ == "__main__":
    unittest.main()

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
