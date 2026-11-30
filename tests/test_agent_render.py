"""What one agent source becomes in the Copilot CLI and Pi copies the packer writes."""

from __future__ import annotations

import textwrap
import unittest
from pathlib import Path

from ruamel.yaml import YAML

from llmctl import agent_render as ar

SERVERS = ["context7", "github"]

READ_ONLY = textwrap.dedent(
    """\
    ---
    name: Explore
    description: "Fast read-only exploration. Keywords: search, read."
    argument-hint: "What to look for"
    include-custom-instructions: true   # Copilot CLI
    target: vscode
    user-invocable: false
    agents: []
    model: haiku
    effort: low
    disallowedTools: Edit, Write, NotebookEdit
    sandbox_mode: read-only
    metadata:
      models:
        copilot: [claude-haiku-4.5, gpt-5.6-luna]
      modelProfile:
        cost: LOW
    ---

    **Read-only.** Never edit files. See [the guide](../skills/x/SKILL.md).
    """
)


def agent(text: str, stem: str = "explore") -> ar.Agent:
    return ar.parse_agent(text, stem=stem)


def frontmatter_of(rendered: str) -> dict:
    head = rendered.split("---\n")[1]
    return YAML(typ="safe").load(head)


def with_meta(**meta: object) -> ar.Agent:
    return ar.Agent(stem="a", meta={"name": "A", "description": "d", **meta}, body="")


class ParseTest(unittest.TestCase):
    def test_body_is_kept_byte_for_byte(self) -> None:
        parsed = agent(READ_ONLY)
        self.assertEqual(parsed.body, READ_ONLY.split("---\n", 2)[2])
        self.assertEqual(parsed.meta["model"], "haiku")

    def test_missing_or_broken_frontmatter_is_refused(self) -> None:
        for text in ("no fence\n", "---\nname: x\n", "---\nname: [unclosed\n---\nbody\n"):
            with self.subTest(text=text), self.assertRaises(ar.RenderError):
                agent(text)


class CopilotToolsTest(unittest.TestCase):
    def test_read_only_keeps_shell_but_loses_edit_and_delegation(self) -> None:
        tools = ar.copilot_tools(
            with_meta(disallowedTools="Edit, Write, NotebookEdit").meta, SERVERS
        )
        self.assertEqual(
            tools,
            [
                *("read", "search", "execute", "web", "todo"),
                *("context7/*", "github/*", "github-mcp-server/*"),
            ],
        )

    def test_named_subagents_keep_delegation(self) -> None:
        meta = with_meta(disallowedTools="Edit, Write", agents=["Explore"]).meta
        self.assertIn("agent", ar.copilot_tools(meta, []) or [])

    def test_denying_the_shell_drops_execute_and_delegation_only(self) -> None:
        tools = ar.copilot_tools(with_meta(disallowedTools="Bash").meta, []) or []
        self.assertNotIn("execute", tools)
        self.assertNotIn("agent", tools)
        self.assertIn("edit", tools)

    def test_no_restriction_renders_no_tools_key(self) -> None:
        self.assertIsNone(ar.copilot_tools(with_meta().meta, SERVERS))

    def test_an_allowlist_maps_to_groups_without_mcp(self) -> None:
        self.assertEqual(
            ar.copilot_tools(with_meta(tools=["Read", "Grep"]).meta, SERVERS),
            [
                "read",
                "search",
            ],
        )
        tools = ar.copilot_tools(with_meta(tools="Read, Task").meta, SERVERS)
        self.assertEqual(tools, ["read", "agent"])

    def test_a_whole_mcp_server_can_be_denied(self) -> None:
        tools = ar.copilot_tools(with_meta(disallowedTools="mcp__context7").meta, SERVERS) or []
        self.assertNotIn("context7/*", tools)
        self.assertIn("github/*", tools)

    def test_unrenderable_restrictions_are_refused(self) -> None:
        cases = {
            "foreign allowlist": {"tools": ["Read", "Agent"]},
            "copilot vocabulary": {"tools": ["read", "search"]},
            "single mcp tool": {"disallowedTools": "mcp__github__create_issue"},
            "unknown tool": {"disallowedTools": "Teleport"},
        }
        for label, meta in cases.items():
            with self.subTest(label), self.assertRaises(ar.RenderError):
                ar.copilot_tools(with_meta(**meta).meta, SERVERS)


class RenderCopilotTest(unittest.TestCase):
    def test_copilot_copy_carries_only_keys_copilot_reads(self) -> None:
        rendered = ar.render_copilot(agent(READ_ONLY), servers=SERVERS)
        meta = frontmatter_of(rendered)
        self.assertEqual(
            list(meta),
            [
                "name",
                "description",
                "include-custom-instructions",
                "user-invocable",
                "model",
                "reasoning-effort",
                "tools",
            ],
        )
        self.assertEqual(meta["model"], ["claude-haiku-4.5", "gpt-5.6-luna"])
        self.assertEqual(meta["reasoning-effort"], "low")
        self.assertIs(meta["include-custom-instructions"], True)
        self.assertTrue(rendered.endswith(agent(READ_ONLY).body))

    def test_without_copilot_models_the_session_model_applies(self) -> None:
        meta = frontmatter_of(ar.render_copilot(with_meta(model="sonnet"), servers=[]))
        self.assertNotIn("model", meta)

    def test_reasoning_effort_wins_over_effort(self) -> None:
        source = with_meta(effort="high", **{"reasoning-effort": "medium"})
        meta = frontmatter_of(ar.render_copilot(source, servers=[]))
        self.assertEqual(meta["reasoning-effort"], "medium")

    def test_copilot_models_must_be_a_list(self) -> None:
        with self.assertRaises(ar.RenderError):
            ar.render_copilot(with_meta(metadata={"models": {"copilot": "gpt"}}), servers=[])


class RenderPiTest(unittest.TestCase):
    def test_pi_copy(self) -> None:
        source = agent(
            READ_ONLY.replace("sandbox_mode", "skills: [complex-research]\nsandbox_mode")
        )
        rendered = ar.render_pi(source)
        head = rendered.split("---\n")[1]
        self.assertEqual(
            head,
            textwrap.dedent(
                """\
                name: explore
                description: "Fast read-only exploration. Keywords: search, read."
                thinking: low
                excludeTools: edit, write
                skills: complex-research
                inheritSkills: true
                inheritProjectContext: true
                """
            ),
        )
        self.assertTrue(rendered.endswith(source.body))

    def test_strings_pi_cannot_read_are_refused(self) -> None:
        with self.assertRaises(ar.RenderError):
            ar.render_pi(with_meta(description='Says "hi"'))


class RelinkTest(unittest.TestCase):
    def test_links_follow_the_copy_one_level_deeper(self) -> None:
        text = "See [s](../skills/x/SKILL.md#a), [u](https://e.x/y) and [h](#top)."
        moved = ar.relink(
            text,
            source_dir=Path("/b/commands"),
            target_dir=Path("/b/com.github.copilot/commands"),
        )
        self.assertEqual(
            moved, "See [s](../../skills/x/SKILL.md#a), [u](https://e.x/y) and [h](#top)."
        )


if __name__ == "__main__":
    unittest.main()
