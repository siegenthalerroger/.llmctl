"""What one agent source becomes in the Copilot CLI, Pi and Codex copies the packer writes."""

from __future__ import annotations

import textwrap
import tomllib
import unittest
from pathlib import Path

from ruamel.yaml import YAML

from llmctl import agent_render as ar

SERVERS = ["context7", "github"]
PLUGINS = {"context7": "llmctl-baseline@market", "github": "llmctl-baseline@market"}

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
        codex: gpt-6-luna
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
    return ar.Agent(stem="a", meta={"name": "A", "description": "d", **meta}, body="Body.\n")


def tools(**meta: object) -> list[str] | None:
    return ar.copilot_tools(with_meta(**meta).meta, SERVERS)[0]


class ParseTest(unittest.TestCase):
    def test_body_is_kept_byte_for_byte(self) -> None:
        parsed = agent(READ_ONLY)
        self.assertEqual(parsed.body, READ_ONLY.split("---\n", 2)[2])
        self.assertEqual(parsed.meta["model"], "haiku")

    def test_missing_or_broken_frontmatter_is_refused(self) -> None:
        for text in ("no fence\n", "---\nname: x\n", "---\nname: [unclosed\n---\nbody\n"):
            with self.subTest(text=text), self.assertRaises(ar.RenderError):
                agent(text)

    def test_restrictions_split_claude_tools_from_mcp(self) -> None:
        limits = ar.restrictions(
            {
                "tools": ["Read", "mcp__docs__search"],
                "disallowedTools": "Bash, mcp__github, mcp__context7__resolve, mcp__x__*",
            }
        )
        self.assertEqual(limits.allowed, ("Read",))
        self.assertEqual(limits.allowed_mcp, (ar.McpRef("docs", "search"),))
        self.assertEqual(limits.denied, frozenset({"Bash"}))
        self.assertEqual(
            limits.denied_mcp,
            (ar.McpRef("github"), ar.McpRef("context7", "resolve"), ar.McpRef("x")),
        )

    def test_unrenderable_restrictions_are_refused(self) -> None:
        cases = {
            "foreign allowlist": {"tools": ["Read", "Agent"]},
            "copilot vocabulary": {"tools": ["read", "search"]},
            "unknown tool": {"disallowedTools": "Teleport"},
        }
        for label, meta in cases.items():
            with self.subTest(label), self.assertRaises(ar.RenderError):
                ar.restrictions(meta)


class CopilotToolsTest(unittest.TestCase):
    def test_read_only_keeps_shell_but_loses_edit_and_delegation(self) -> None:
        self.assertEqual(
            tools(disallowedTools="Edit, Write, NotebookEdit"),
            [
                *("read", "search", "execute", "web", "todo"),
                *("context7/*", "github/*", "github-mcp-server/*"),
            ],
        )

    def test_named_subagents_keep_delegation(self) -> None:
        self.assertIn("agent", tools(disallowedTools="Edit, Write", agents=["Explore"]) or [])

    def test_denying_the_shell_drops_execute_and_delegation_only(self) -> None:
        result = tools(disallowedTools="Bash") or []
        self.assertNotIn("execute", result)
        self.assertNotIn("agent", result)
        self.assertIn("edit", result)

    def test_no_restriction_renders_no_tools_key(self) -> None:
        self.assertIsNone(tools())

    def test_an_allowlist_maps_to_groups_and_named_mcp_tools(self) -> None:
        self.assertEqual(tools(tools=["Read", "Grep"]), ["read", "search"])
        self.assertEqual(tools(tools="Read, Task"), ["read", "agent"])
        self.assertEqual(
            tools(tools=["Read", "mcp__github__get_issue", "mcp__context7"]),
            ["read", "context7/*", "github/get_issue"],
        )

    def test_a_whole_mcp_server_can_be_denied(self) -> None:
        result = tools(disallowedTools="mcp__context7") or []
        self.assertNotIn("context7/*", result)
        self.assertIn("github/*", result)

    def test_a_single_mcp_tool_denial_drops_its_server_with_a_warning(self) -> None:
        result, warnings = ar.copilot_tools(
            with_meta(disallowedTools="mcp__github__create_issue").meta, SERVERS
        )
        self.assertNotIn("github/*", result or [])
        self.assertIn("context7/*", result or [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("github/create_issue", warnings[0])

    def test_denying_an_allowed_mcp_tool_removes_just_that_tool(self) -> None:
        result, warnings = ar.copilot_tools(
            with_meta(
                tools=["mcp__github__get_issue", "mcp__github__create_issue"],
                disallowedTools="mcp__github__create_issue",
            ).meta,
            SERVERS,
        )
        self.assertEqual((result, warnings), (["github/get_issue"], []))


class RenderCopilotTest(unittest.TestCase):
    def test_copilot_copy_carries_only_keys_copilot_reads(self) -> None:
        rendered = ar.render_copilot(agent(READ_ONLY), servers=SERVERS)
        meta = frontmatter_of(rendered.text)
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
        self.assertTrue(rendered.text.endswith(agent(READ_ONLY).body))
        self.assertEqual(rendered.warnings, ())

    def test_without_copilot_models_the_session_model_applies(self) -> None:
        meta = frontmatter_of(ar.render_copilot(with_meta(model="sonnet"), servers=[]).text)
        self.assertNotIn("model", meta)

    def test_reasoning_effort_wins_over_effort(self) -> None:
        source = with_meta(effort="high", **{"reasoning-effort": "medium"})
        meta = frontmatter_of(ar.render_copilot(source, servers=[]).text)
        self.assertEqual(meta["reasoning-effort"], "medium")

    def test_copilot_models_must_be_a_list(self) -> None:
        with self.assertRaises(ar.RenderError):
            ar.render_copilot(with_meta(metadata={"models": {"copilot": "gpt"}}), servers=[])

    def test_warnings_name_the_agent(self) -> None:
        rendered = ar.render_copilot(
            with_meta(disallowedTools="mcp__github__create_issue"), servers=SERVERS
        )
        self.assertTrue(rendered.warnings[0].startswith("a: "))


class RenderPiTest(unittest.TestCase):
    def test_pi_copy(self) -> None:
        source = agent(
            READ_ONLY.replace("sandbox_mode", "skills: [complex-research]\nsandbox_mode")
        )
        rendered = ar.render_pi(source)
        head = rendered.text.split("---\n")[1]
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
        self.assertTrue(rendered.text.endswith(source.body))

    def test_mcp_tools_use_pi_selectors_and_registered_names(self) -> None:
        rendered = ar.render_pi(
            with_meta(
                tools=["Read", "mcp__my-docs__get-item", "mcp__ctx"],
                disallowedTools="mcp__git.hub__create-issue",
            )
        )
        head = frontmatter_of(rendered.text)
        # Allowlist: pi-subagents' `mcp:server/tool` selector.
        self.assertEqual(head["tools"], "mcp:ctx, mcp:my-docs/get-item, read")
        # Denial: the exact name Pi registers, every non-word character as `_`.
        self.assertEqual(head["excludeTools"], "mcp__git_hub__create_issue")
        self.assertEqual(rendered.warnings, ())

    def test_a_whole_server_denial_is_a_warning_on_pi(self) -> None:
        rendered = ar.render_pi(with_meta(disallowedTools="mcp__github"))
        self.assertNotIn("excludeTools", frontmatter_of(rendered.text))
        self.assertEqual(len(rendered.warnings), 1)
        self.assertIn("pi-mcp-adapter", rendered.warnings[0])

    def test_a_denied_server_is_not_selected_on_pi(self) -> None:
        rendered = ar.render_pi(
            with_meta(tools=["Read", "mcp__github", "mcp__ctx"], disallowedTools="mcp__github")
        )
        self.assertEqual(frontmatter_of(rendered.text)["tools"], "mcp:ctx, read")

    def test_strings_pi_cannot_read_are_refused(self) -> None:
        with self.assertRaises(ar.RenderError):
            ar.render_pi(with_meta(description='Says "hi"'))


class RenderCodexTest(unittest.TestCase):
    def role(self, source: ar.Agent) -> tuple[dict, tuple[str, ...]]:
        rendered = ar.render_codex(source, plugin_of=PLUGINS)
        return tomllib.loads(rendered.text), rendered.warnings

    def test_read_only_agent_becomes_a_read_only_role(self) -> None:
        role, warnings = self.role(agent(READ_ONLY))
        self.assertEqual(
            role,
            {
                "name": "explore",
                "description": "Fast read-only exploration. Keywords: search, read.",
                "developer_instructions": agent(READ_ONLY).body.strip(),
                "model": "gpt-6-luna",
                "model_reasoning_effort": "low",
                "sandbox_mode": "read-only",
            },
        )
        self.assertEqual(warnings, ())

    def test_no_codex_model_means_no_model_key(self) -> None:
        role, _ = self.role(with_meta(model="sonnet", effort="high"))
        self.assertNotIn("model", role)
        self.assertEqual(role["model_reasoning_effort"], "high")

    def test_a_claude_value_is_never_a_codex_model(self) -> None:
        for value in ("haiku", "claude-opus-5-5", ["gpt-6.2-sol"]):
            with self.subTest(value=value), self.assertRaises(ar.RenderError):
                ar.render_codex(with_meta(metadata={"models": {"codex": value}}), plugin_of={})

    def test_sandbox_mode_comes_from_source_or_from_a_no_write_restriction(self) -> None:
        cases = (
            ({"disallowedTools": "Edit, Write"}, "read-only"),
            ({"tools": ["Read", "Grep"]}, "read-only"),
            ({"tools": ["Read", "Edit"]}, None),
            ({"disallowedTools": "Edit"}, None),
            (
                {"sandbox_mode": "workspace-write", "disallowedTools": "Edit, Write"},
                "workspace-write",
            ),
        )
        for meta, expected in cases:
            with self.subTest(meta=meta):
                role, _ = self.role(with_meta(**meta))
                self.assertEqual(role.get("sandbox_mode"), expected)
        with self.assertRaises(ar.RenderError):
            ar.render_codex(with_meta(sandbox_mode="read_only"), plugin_of={})

    def test_tools_codex_cannot_switch_off_are_warnings(self) -> None:
        role, warnings = self.role(with_meta(disallowedTools="Bash"))
        self.assertNotIn("sandbox_mode", role)
        self.assertIn("Bash", warnings[0])

    def test_mcp_restrictions_live_under_the_contributing_plugin(self) -> None:
        role, warnings = self.role(
            with_meta(disallowedTools="mcp__github__create_issue, mcp__context7, mcp__other__x")
        )
        self.assertEqual(
            role["plugins"],
            {
                "llmctl-baseline@market": {
                    "mcp_servers": {
                        "context7": {"enabled": False},
                        "github": {"disabled_tools": ["create_issue"]},
                    }
                }
            },
        )
        self.assertIn("other", warnings[0])

    def test_an_mcp_allowlist_switches_off_unnamed_servers(self) -> None:
        role, _ = self.role(with_meta(tools=["mcp__github__get_issue"]))
        self.assertEqual(
            role["plugins"]["llmctl-baseline@market"]["mcp_servers"],
            {"context7": {"enabled": False}, "github": {"enabled_tools": ["get_issue"]}},
        )

    def test_an_empty_body_is_refused(self) -> None:
        with self.assertRaises(ar.RenderError):
            ar.render_codex(
                ar.Agent(stem="a", meta={"description": "d"}, body="  \n"), plugin_of={}
            )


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
