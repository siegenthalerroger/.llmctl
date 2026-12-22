"""What one agent source becomes in each harness copy the packer writes."""

from __future__ import annotations

import re
import textwrap
import tomllib
import unittest
from dataclasses import astuple
from pathlib import Path

from ruamel.yaml import YAML

from llmctl.agents import lint as agent_lint
from llmctl.agents import render as agent_render
from llmctl.agents import source as agent_source

MCP_SERVERS = ["context7", "github"]
PLUGIN_ID_BY_SERVER = {
    "context7": "llmctl-baseline@market",
    "github": "llmctl-baseline@market",
}

_READ_ONLY_TEMPLATE = textwrap.dedent(
    """\
    ---
    name: Explore
    description: "Fast read-only exploration. Keywords: search, read."
    include-custom-instructions: true   # Copilot CLI
    user-invocable: false
    agents: []
    model: haiku
    effort: low
    disallowedTools: Edit, Write, NotebookEdit
    {extra_keys}metadata:
      models:
        copilot: [claude-haiku-4.5, gpt-6-luna]
        codex: gpt-6-luna
      modelProfile:
        cost: LOW
    ---

    **Read-only.** Never edit files. See [the guide](../skills/x/SKILL.md).
    """
)


def read_only_source(extra_keys: str = "") -> str:
    """The read-only Explore source, with `extra_keys` (whole YAML lines) before `metadata`."""
    return _READ_ONLY_TEMPLATE.format(extra_keys=extra_keys)


READ_ONLY = read_only_source()
# The same agent as the gate wants it, `reasoning-effort` beside `effort`.
READ_ONLY_CLEAN = read_only_source("reasoning-effort: low\n")
READ_ONLY_WITH_SKILLS = read_only_source("skills: [complex-research]\n")


def parse(text: str, stem: str = "explore") -> agent_source.Agent:
    return agent_source.parse_agent(text, stem=stem)


def frontmatter_of(rendered: str) -> dict:
    head = rendered.split("---\n")[1]
    return YAML(typ="safe").load(head)


def pi_frontmatter_of(rendered: str) -> dict[str, str]:
    """The flat keys of a Pi copy, read as pi-subagents 0.90.0 reads them: line by line."""
    head = rendered.split("---\n")[1]
    fields = {}
    for line in head.splitlines():
        if match := re.match(r"^([\w-]+):\s*(.*)$", line):
            fields[match[1]] = match[2].strip()
    return fields


def agent_with(**meta: object) -> agent_source.Agent:
    return agent_source.Agent.from_meta(
        {"name": "A", "description": "d", **meta}, stem="a", body="Body.\n"
    )


RENDERERS = {
    "copilot": lambda agent: agent_render.render_copilot(agent, mcp_servers=[]),
    "pi": agent_render.render_pi,
    "codex": lambda agent: agent_render.render_codex(agent, plugin_id_by_server={}),
}


def copilot_tools_for(**meta: object) -> tuple[list[str] | None, list[str]]:
    """The Copilot `tools` entries and warnings, as lists for comparison."""
    result = agent_render.copilot_tools(
        agent_source.parse_restrictions(meta), MCP_SERVERS, names_subagents=bool(meta.get("agents"))
    )
    entries = None if result.entries is None else list(result.entries)
    return entries, list(result.warnings)


class ParseTest(unittest.TestCase):
    def test_body_is_kept_byte_for_byte(self) -> None:
        parsed = parse(READ_ONLY)
        self.assertEqual(parsed.body, READ_ONLY.split("---\n", 2)[2])
        self.assertEqual(parsed.meta["model"], "haiku")

    def test_missing_or_broken_frontmatter_is_refused(self) -> None:
        for text in ("no fence\n", "---\nname: x\n", "---\nname: [unclosed\n---\nbody\n"):
            with self.subTest(text=text), self.assertRaises(agent_source.RenderError):
                parse(text)

    def test_crlf_line_endings_read_as_lf(self) -> None:
        crlf = parse(READ_ONLY.replace("\n", "\r\n"))
        lf = parse(READ_ONLY)
        self.assertEqual(
            (crlf.meta, crlf.body, crlf.restrictions), (lf.meta, lf.body, lf.restrictions)
        )
        self.assertEqual(agent_render.render_pi(crlf), agent_render.render_pi(lf))

    def test_the_stem_drops_agent_and_md_suffixes(self) -> None:
        self.assertEqual(
            agent_source.agent_stem(Path("agents/code-reviewer.agent.md")), "code-reviewer"
        )
        self.assertEqual(agent_source.agent_stem(Path("agents/explore.md")), "explore")


class RestrictionsTest(unittest.TestCase):
    def test_restrictions_split_claude_tools_from_mcp(self) -> None:
        restrictions = agent_source.parse_restrictions(
            {
                "tools": ["Read", "mcp__docs__search"],
                "disallowedTools": "Bash, mcp__github, mcp__context7__resolve, mcp__x__*",
            }
        )
        self.assertEqual(restrictions.allowed_builtin_tools, ("Read",))
        self.assertEqual(restrictions.allowed_mcp, (agent_source.McpRef("docs", "search"),))
        self.assertEqual(restrictions.denied_builtin_tools, frozenset({"Bash"}))
        self.assertEqual(
            restrictions.denied_mcp,
            (
                agent_source.McpRef("github"),
                agent_source.McpRef("context7", "resolve"),
                agent_source.McpRef("x"),
            ),
        )

    def test_unrenderable_restrictions_are_refused(self) -> None:
        cases = {
            "foreign allowlist": {"tools": ["Read", "Agent"]},
            "copilot vocabulary": {"tools": ["read", "search"]},
            "unknown tool": {"disallowedTools": "Teleport"},
        }
        for label, meta in cases.items():
            with self.subTest(label), self.assertRaises(agent_source.RenderError):
                agent_source.parse_restrictions(meta)

    def test_a_tools_key_that_names_nothing_is_refused_not_read_as_absent(self) -> None:
        for value in ("[]", '""', "", "[' ']"):
            source = read_only_source(f"tools: {value}\n")
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(agent_source.RenderError, "`tools` is present but names no"),
            ):
                parse(source)

    def test_the_agent_carries_the_restriction_parse_agent_read(self) -> None:
        agent = parse(READ_ONLY)
        self.assertEqual(agent.restrictions, agent_source.parse_restrictions(agent.meta))
        self.assertTrue(agent.restrictions.restricted)

    def test_a_list_of_the_wrong_type_names_its_field(self) -> None:
        for field in ("tools", "disallowedTools"):
            with (
                self.subTest(field),
                self.assertRaisesRegex(agent_source.RenderError, f"`{field}` must"),
            ):
                agent_with(**{field: 42})
        errors = agent_lint.lint(agent_with(skills=42)).errors
        self.assertEqual(errors, ("`skills` must be a string or a list, not int",))


class CopilotToolsTest(unittest.TestCase):
    def test_read_only_keeps_shell_but_loses_edit_and_delegation(self) -> None:
        self.assertEqual(
            copilot_tools_for(disallowedTools="Edit, Write, NotebookEdit")[0],
            [
                *("read", "search", "execute", "web", "todo"),
                *("context7/*", "github/*", "github-mcp-server/*"),
            ],
        )

    def test_named_subagents_keep_delegation(self) -> None:
        result, _ = copilot_tools_for(disallowedTools="Edit, Write", agents=["Explore"])
        self.assertIn("agent", result or [])

    def test_denying_the_shell_drops_execute_and_delegation_only(self) -> None:
        result = copilot_tools_for(disallowedTools="Bash")[0] or []
        self.assertNotIn("execute", result)
        self.assertNotIn("agent", result)
        self.assertIn("edit", result)

    def test_no_restriction_renders_no_tools_key(self) -> None:
        self.assertEqual(copilot_tools_for(), (None, []))

    def test_an_allowlist_maps_to_groups_and_named_mcp_tools(self) -> None:
        self.assertEqual(copilot_tools_for(tools=["Read", "Grep"])[0], ["read", "search"])
        self.assertEqual(copilot_tools_for(tools="Read, Task")[0], ["read", "agent"])
        self.assertEqual(
            copilot_tools_for(tools=["Read", "mcp__github__get_issue", "mcp__context7"])[0],
            ["read", "context7/*", "github/get_issue"],
        )

    def test_a_whole_mcp_server_can_be_denied(self) -> None:
        result = copilot_tools_for(disallowedTools="mcp__context7")[0] or []
        self.assertNotIn("context7/*", result)
        self.assertIn("github/*", result)

    def test_a_single_mcp_tool_denial_drops_its_server_with_a_warning(self) -> None:
        result, warnings = copilot_tools_for(disallowedTools="mcp__github__create_issue")
        self.assertNotIn("github/*", result or [])
        self.assertIn("context7/*", result or [])
        self.assertEqual(len(warnings), 1)
        self.assertIn("github/create_issue", warnings[0])

    def test_denying_an_allowed_mcp_tool_removes_just_that_tool(self) -> None:
        result, warnings = copilot_tools_for(
            tools=["mcp__github__get_issue", "mcp__github__create_issue"],
            disallowedTools="mcp__github__create_issue",
        )
        self.assertEqual((result, warnings), (["github/get_issue"], []))

    def test_a_server_allowed_whole_and_by_tool_is_listed_once(self) -> None:
        self.assertEqual(
            copilot_tools_for(tools=["mcp__context7", "mcp__context7__query-docs"]),
            (["context7/*"], []),
        )

    def test_denying_a_tool_of_a_server_allowed_whole_drops_the_server(self) -> None:
        result, warnings = copilot_tools_for(
            tools=["Read", "mcp__context7", "mcp__context7__query-docs"],
            disallowedTools="mcp__context7__query-docs",
        )
        self.assertEqual(result, ["read"])
        self.assertEqual(len(warnings), 1)
        self.assertIn("context7/query-docs", warnings[0])

    def test_denying_every_allowed_tool_leaves_an_empty_list(self) -> None:
        self.assertEqual(copilot_tools_for(tools=["Read"], disallowedTools="Read"), ([], []))

    def test_denying_one_tool_of_a_group_withholds_the_group_with_a_warning(self) -> None:
        # Write and Edit share Copilot's `edit` group, which can only go whole.
        result, warnings = copilot_tools_for(tools="Read, Write", disallowedTools="Edit")
        self.assertEqual(result, ["read"])
        self.assertEqual(
            warnings,
            ["Copilot's `edit` group also covers a denied tool, so the Copilot copy loses Write"],
        )

    def test_denying_agent_withholds_an_allowed_task_with_a_warning(self) -> None:
        # Task and Agent share the `agent` group.
        result, warnings = copilot_tools_for(
            tools="Read, Edit, Bash, Task", disallowedTools="Agent"
        )
        self.assertEqual(result, ["read", "edit", "execute"])
        self.assertEqual(len(warnings), 1)
        self.assertIn("loses Task", warnings[0])


class RenderCopilotTest(unittest.TestCase):
    def test_copilot_copy_carries_only_keys_copilot_reads(self) -> None:
        rendered = agent_render.render_copilot(parse(READ_ONLY), mcp_servers=MCP_SERVERS)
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
        self.assertEqual(meta["model"], ["claude-haiku-4.5", "gpt-6-luna"])
        self.assertEqual(meta["reasoning-effort"], "low")
        self.assertIs(meta["include-custom-instructions"], True)
        self.assertTrue(rendered.text.endswith(parse(READ_ONLY).body))
        self.assertEqual(rendered.warnings, ())

    def test_without_copilot_models_the_session_model_applies(self) -> None:
        meta = frontmatter_of(
            agent_render.render_copilot(agent_with(model="sonnet"), mcp_servers=[]).text
        )
        self.assertNotIn("model", meta)

    def test_model_policy_is_kept_beside_the_model_list(self) -> None:
        source = agent_with(
            **{"model-policy": "required"}, metadata={"models": {"copilot": ["gpt-6.2-sol"]}}
        )
        meta = frontmatter_of(agent_render.render_copilot(source, mcp_servers=[]).text)
        self.assertEqual((meta["model-policy"], meta["model"]), ("required", ["gpt-6.2-sol"]))

    def test_an_empty_allowlist_stays_an_empty_list(self) -> None:
        source = agent_with(tools=["Read"], disallowedTools="Read")
        meta = frontmatter_of(agent_render.render_copilot(source, mcp_servers=[]).text)
        self.assertEqual(meta["tools"], [])

    def test_include_custom_instructions_must_be_a_boolean(self) -> None:
        source = agent_with(**{"include-custom-instructions": "false"})
        # Codex has no such key, so only the two copies that carry it refuse.
        for label in ("copilot", "pi"):
            render = RENDERERS[label]
            with (
                self.subTest(label),
                self.assertRaisesRegex(
                    agent_source.RenderError, "must be true or false, not 'false'"
                ),
            ):
                render(source)

    def test_an_effort_key_without_a_value_is_refused(self) -> None:
        for meta in ({"effort": "high", "reasoning-effort": None}, {"effort": None}):
            source = agent_with(**meta)
            for label, render in RENDERERS.items():
                with (
                    self.subTest(label, meta=meta),
                    self.assertRaisesRegex(agent_source.RenderError, "is present but empty"),
                ):
                    render(source)

    def test_reasoning_effort_wins_over_effort(self) -> None:
        source = agent_with(effort="high", **{"reasoning-effort": "medium"})
        meta = frontmatter_of(agent_render.render_copilot(source, mcp_servers=[]).text)
        self.assertEqual(meta["reasoning-effort"], "medium")

    def test_copilot_models_must_be_a_list_of_ids(self) -> None:
        for value in ("gpt", ["Claude Haiku 4.5 (copilot)"]):
            with self.subTest(value=value), self.assertRaises(agent_source.RenderError):
                agent_render.render_copilot(
                    agent_with(metadata={"models": {"copilot": value}}), mcp_servers=[]
                )

    def test_an_effort_copilot_lacks_is_refused(self) -> None:
        with self.assertRaises(agent_source.RenderError):
            agent_render.render_copilot(agent_with(**{"reasoning-effort": "ultra"}), mcp_servers=[])


class RenderPiTest(unittest.TestCase):
    def test_read_only_agent_maps_effort_to_thinking_and_denials_to_exclude_tools(self) -> None:
        source = parse(READ_ONLY_WITH_SKILLS)
        rendered = agent_render.render_pi(source)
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
        rendered = agent_render.render_pi(
            agent_with(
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

    def test_a_server_allowed_whole_and_by_tool_is_selected_once(self) -> None:
        source = agent_with(tools=["mcp__ctx", "mcp__ctx__query"])
        self.assertEqual(frontmatter_of(agent_render.render_pi(source).text)["tools"], "mcp:ctx")

    def test_a_whole_server_denial_is_a_warning_on_pi(self) -> None:
        rendered = agent_render.render_pi(agent_with(disallowedTools="mcp__github"))
        self.assertNotIn("excludeTools", frontmatter_of(rendered.text))
        self.assertEqual(len(rendered.warnings), 1)
        self.assertIn("pi-mcp-adapter", rendered.warnings[0])

    def test_a_denied_server_is_not_selected_on_pi(self) -> None:
        rendered = agent_render.render_pi(
            agent_with(tools=["Read", "mcp__github", "mcp__ctx"], disallowedTools="mcp__github")
        )
        self.assertEqual(frontmatter_of(rendered.text)["tools"], "mcp:ctx, read")

    def test_an_allowlist_of_tools_pi_lacks_renders_empty_with_a_warning(self) -> None:
        # pi-subagents reads a valueless `tools:` as an allowlist granting nothing,
        # where an absent key grants its default tools.
        rendered = agent_render.render_pi(agent_with(tools=["TodoWrite"]))
        self.assertEqual(pi_frontmatter_of(rendered.text)["tools"], "")
        self.assertEqual(
            rendered.warnings, ("Pi has no tool the allowlist names, so the Pi copy gets none",)
        )

    def test_include_custom_instructions_becomes_inherit_project_context(self) -> None:
        for value, expected in ((True, "true"), (False, "false")):
            rendered = agent_render.render_pi(agent_with(**{"include-custom-instructions": value}))
            self.assertIn(f"\ninheritProjectContext: {expected}\n", rendered.text)

    def test_strings_pi_cannot_read_are_refused(self) -> None:
        with self.assertRaises(agent_source.RenderError):
            agent_render.render_pi(agent_with(description='Says "hi"'))

    def test_a_block_scalar_description_folds_onto_one_line(self) -> None:
        for indicator in (">", "|"):
            source = parse(
                f"---\nname: A\ndescription: {indicator}\n  hello\n  world\n---\nBody.\n"
            )
            with self.subTest(indicator):
                head = pi_frontmatter_of(agent_render.render_pi(source).text)
                self.assertEqual(head["description"], '"hello world"')


class DescriptionTest(unittest.TestCase):
    def test_a_missing_or_empty_description_is_refused_by_every_renderer(self) -> None:
        for meta in ({"description": None}, {"description": "  "}, {"description": 3}, {}):
            source = agent_source.Agent.from_meta({"name": "A", **meta}, stem="a", body="Body.\n")
            for label, render in RENDERERS.items():
                with (
                    self.subTest(label, meta=meta),
                    self.assertRaisesRegex(
                        agent_source.RenderError, "`description` must be a non-empty"
                    ),
                ):
                    render(source)

    def test_a_block_scalar_description_loses_its_final_newline(self) -> None:
        source = parse("---\nname: A\ndescription: >\n  hello\n  world\n---\nBody.\n")
        self.assertEqual(
            frontmatter_of(agent_render.render_copilot(source, mcp_servers=[]).text)["description"],
            "hello world",
        )
        role = tomllib.loads(agent_render.render_codex(source, plugin_id_by_server={}).text)
        self.assertEqual(role["description"], "hello world")

    def test_an_effort_pi_lacks_is_refused(self) -> None:
        with self.assertRaises(agent_source.RenderError):
            agent_render.render_pi(agent_with(**{"reasoning-effort": "none"}))


class RenderCodexTest(unittest.TestCase):
    def role(self, source: agent_source.Agent) -> tuple[dict, tuple[str, ...]]:
        rendered = agent_render.render_codex(source, plugin_id_by_server=PLUGIN_ID_BY_SERVER)
        return tomllib.loads(rendered.text), rendered.warnings

    def test_a_read_only_agent_gets_no_sandbox_key_and_a_warning(self) -> None:
        role, warnings = self.role(parse(READ_ONLY))
        self.assertEqual(
            role,
            {
                "name": "explore",
                "description": "Fast read-only exploration. Keywords: search, read.",
                "developer_instructions": parse(READ_ONLY).body.strip(),
                "model": "gpt-6-luna",
                "model_reasoning_effort": "low",
            },
        )
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("Edit, NotebookEdit, Write", warnings[0])

    def test_no_codex_model_means_no_model_key(self) -> None:
        role, _ = self.role(agent_with(model="sonnet", effort="high"))
        self.assertNotIn("model", role)
        self.assertEqual(role["model_reasoning_effort"], "high")

    def test_codex_model_must_be_one_openai_slug(self) -> None:
        for value in ("haiku", "claude-opus-5-5", ["gpt-6.2-sol"]):
            with self.subTest(value=value), self.assertRaises(agent_source.RenderError):
                agent_render.render_codex(
                    agent_with(metadata={"models": {"codex": value}}), plugin_id_by_server={}
                )

    def test_an_effort_codex_lacks_is_refused(self) -> None:
        with self.assertRaises(agent_source.RenderError):
            agent_render.render_codex(
                agent_with(**{"reasoning-effort": "minimal"}), plugin_id_by_server={}
            )

    def test_no_restriction_writes_a_sandbox_key(self) -> None:
        for meta in (
            {"disallowedTools": "Edit, Write"},
            {"tools": ["Read", "Grep"]},
            {"tools": ["Read", "Edit"]},
        ):
            with self.subTest(meta=meta):
                role, warnings = self.role(agent_with(**meta))
                self.assertNotIn("sandbox_mode", role)
                self.assertTrue(warnings)

    def test_tools_codex_cannot_switch_off_are_warnings(self) -> None:
        role, warnings = self.role(agent_with(disallowedTools="Bash"))
        self.assertNotIn("sandbox_mode", role)
        self.assertIn("Bash", warnings[0])

    def test_mcp_restrictions_live_under_the_contributing_plugin(self) -> None:
        role, warnings = self.role(
            agent_with(disallowedTools="mcp__github__create_issue, mcp__context7, mcp__other__x")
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
        role, warnings = self.role(agent_with(tools=["mcp__github__get_issue"]))
        self.assertEqual(
            role["plugins"]["llmctl-baseline@market"]["mcp_servers"],
            {"context7": {"enabled": False}, "github": {"enabled_tools": ["get_issue"]}},
        )
        # The allowlist names no built-in tool, so Claude withholds all of them.
        self.assertEqual(
            warnings,
            ("Codex cannot limit built-in tools to an allowlist; only the MCP part applies",),
        )

    def test_an_empty_body_is_refused(self) -> None:
        with self.assertRaises(agent_source.RenderError):
            agent_render.render_codex(
                agent_source.Agent.from_meta({"description": "d"}, stem="a", body="  \n"),
                plugin_id_by_server={},
            )


CLAUDE_PLUGIN_SOURCE = textwrap.dedent(
    """\
    ---
    name: Triage
    description: "Triage issues."  # kept as written
    tools: Read, mcp__github__get_issue, mcp__context7__*
    disallowedTools:
      - mcp__github
      - mcp__own-server__x
    ---

    Body with mcp__github__get_issue left alone.
    """
)


class RenderClaudeTest(unittest.TestCase):
    def render(self, text: str = CLAUDE_PLUGIN_SOURCE) -> str:
        rendered = agent_render.render_claude(
            parse(text, stem="triage"), plugin_id_by_server=PLUGIN_ID_BY_SERVER
        )
        self.assertEqual(rendered.warnings, ())
        return rendered.text

    def test_each_bundled_server_gets_claudes_plugin_name_beside_the_source_name(self) -> None:
        tools = "tools: Read, mcp__github__get_issue, mcp__context7__*"
        plugin = "mcp__plugin_llmctl-baseline"
        expected = CLAUDE_PLUGIN_SOURCE.replace(
            tools, f"{tools}, {plugin}_github__get_issue, {plugin}_context7__*"
        ).replace("  - mcp__own-server__x\n", f"  - mcp__own-server__x\n  - {plugin}_github\n")
        # Only the two lists change: the comment, the body and the unknown server stay.
        self.assertEqual(self.render(), expected)

    def test_characters_claude_cannot_name_become_underscores(self) -> None:
        rendered = agent_render.render_claude(
            parse(
                "---\nname: A\ndescription: d\ndisallowedTools: mcp__git.hub__create.issue\n---\n"
            ),
            plugin_id_by_server={"git.hub": "llmctl-x@market"},
        )
        self.assertIn(", mcp__plugin_llmctl-x_git_hub__create_issue\n", rendered.text)

    def test_a_file_without_bundled_servers_comes_back_unchanged(self) -> None:
        own_server = "---\nname: A\ndescription: d\ndisallowedTools: mcp__own__x\n---\n"
        empty = ("---\n---\nBody.\n", "---\n# only a comment\n---\nBody.\n")
        for text in (READ_ONLY, READ_ONLY.replace("\n", "\r\n"), own_server, *empty):
            with self.subTest(text=text[:40]):
                self.assertEqual(self.render(text), text)

    def test_only_the_two_lists_change_and_line_endings_stay(self) -> None:
        source = textwrap.dedent(
            """\
            ---
            name: A
            description: d
            tools:
            - Read
            - mcp__github__get_issue  # why
            # leads metadata
            metadata:
                list:
                    - a
            ---
            Body.
            """
        ).replace("\n", "\r\n")
        expected = source.replace(
            "# why\r\n", "# why\r\n- mcp__plugin_llmctl-baseline_github__get_issue\r\n"
        )
        self.assertEqual(self.render(source), expected)

    def test_a_flow_list_gets_the_names_in_the_list(self) -> None:
        source = "---\nname: A\ndescription: d\ntools: [Read, mcp__github]\n---\nBody.\n"
        self.assertEqual(
            self.render(source),
            source.replace("mcp__github]", "mcp__github, mcp__plugin_llmctl-baseline_github]"),
        )

    def test_an_agent_without_its_file_text_is_refused(self) -> None:
        with self.assertRaisesRegex(agent_source.RenderError, "parse it with parse_agent"):
            agent_render.render_claude(agent_with(), plugin_id_by_server={})

    def test_rendering_twice_adds_nothing(self) -> None:
        once = self.render()
        self.assertEqual(self.render(once), once)

    def test_other_harnesses_render_the_claude_copy_like_the_source(self) -> None:
        source, claude = parse(CLAUDE_PLUGIN_SOURCE), parse(self.render())
        self.assertEqual(
            claude.restrictions.claude_plugin_names,
            (
                "mcp__plugin_llmctl-baseline_github__get_issue",
                "mcp__plugin_llmctl-baseline_context7__*",
                "mcp__plugin_llmctl-baseline_github",
            ),
        )
        for label, render in {
            "copilot": lambda agent: agent_render.render_copilot(agent, mcp_servers=MCP_SERVERS),
            "pi": agent_render.render_pi,
            "codex": lambda agent: agent_render.render_codex(
                agent, plugin_id_by_server=PLUGIN_ID_BY_SERVER
            ),
        }.items():
            with self.subTest(label):
                self.assertEqual(render(claude), render(source))

    def test_an_allowlist_of_claude_plugin_names_alone_is_refused(self) -> None:
        with self.assertRaisesRegex(
            agent_source.RenderError, "names only Claude Code plugin tools"
        ):
            agent_with(tools=["mcp__plugin_x_github__get_issue"])


class LintTest(unittest.TestCase):
    def test_a_read_only_agent_lints_with_the_codex_warning_alone(self) -> None:
        errors, warnings = astuple(agent_lint.lint(parse(READ_ONLY_CLEAN)))
        self.assertEqual(errors, ())
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("a Codex role runs with its parent's sandbox", warnings[0])

    def test_an_unrestricted_agent_lints_clean(self) -> None:
        self.assertEqual(agent_lint.lint(agent_with(model="sonnet")), agent_lint.Findings())

    def test_what_a_renderer_refuses_is_an_error(self) -> None:
        errors = agent_lint.lint(agent_with(description='Says "hi"')).errors
        self.assertEqual(len(errors), 1)
        self.assertIn("pi-subagents", errors[0])

    def test_each_harness_names_an_effort_it_lacks(self) -> None:
        errors = agent_lint.lint(agent_with(**{"reasoning-effort": "none"})).errors
        self.assertEqual(len(errors), 2, errors)
        self.assertIn("not a pi level", errors[0])
        self.assertIn("not a codex level", errors[1])

    def test_what_a_renderer_warns_about_is_a_warning(self) -> None:
        errors, warnings = astuple(agent_lint.lint(agent_with(disallowedTools="Bash")))
        self.assertEqual(errors, ())
        self.assertTrue(any("so it keeps Bash" in w for w in warnings), warnings)

    def test_a_claude_plugin_tool_name_in_the_source_is_a_warning(self) -> None:
        findings = agent_lint.lint(agent_with(tools=["Read", "mcp__plugin_x_github__get_issue"]))
        errors, warnings = findings.errors, findings.warnings
        self.assertEqual(errors, ())
        self.assertTrue(
            any("`mcp__plugin_x_github__get_issue` is a Claude Code plugin" in w for w in warnings),
            warnings,
        )

    def test_effort_without_an_equal_reasoning_effort_is_a_warning(self) -> None:
        warnings = agent_lint.lint(agent_with(effort="high")).warnings
        self.assertIn("write `reasoning-effort: high`", warnings[0])
        warnings = agent_lint.lint(
            agent_with(effort="high", **{"reasoning-effort": "low"})
        ).warnings
        self.assertIn("differs from `effort`", warnings[0])
        self.assertEqual(
            agent_lint.lint(agent_with(effort="high", **{"reasoning-effort": "high"})),
            agent_lint.Findings(),
        )

    def test_one_openai_family_at_two_generations_is_a_warning(self) -> None:
        def models(copilot: list[str], codex: str) -> dict[str, object]:
            return {"metadata": {"models": {"copilot": copilot, "codex": codex}}}

        findings = agent_lint.lint(
            agent_with(**models(["claude-haiku-4.5", "gpt-5.6-luna"], "gpt-6-luna"))
        )
        self.assertIn("names gpt-5.6-luna: the same family", findings.warnings[0])
        for copilot in (["gpt-6-luna"], ["gpt-6.2-sol"], ["gpt-5.6-luna", "gpt-6-luna"]):
            with self.subTest(copilot=copilot):
                self.assertEqual(
                    agent_lint.lint(agent_with(**models(copilot, "gpt-6-luna"))),
                    agent_lint.Findings(),
                )

    def test_claude_keys_are_checked_here(self) -> None:
        errors = agent_lint.lint(agent_with(model="gpt-6.2-sol", effort="none")).errors
        self.assertIn("is not a Claude Code model", errors[0])
        self.assertIn("`effort` 'none' is not one of", errors[1])

    def test_servers_the_agent_names_count_as_installed(self) -> None:
        warnings = agent_lint.lint(agent_with(disallowedTools="mcp__github__create_issue")).warnings
        self.assertEqual(len(warnings), 1)
        self.assertIn("dropping the whole `github` server", warnings[0])

    def test_model_takes_a_claude_alias_or_id_and_nothing_else(self) -> None:
        for model in ("claude-sonnet-5.5", "gpt-6.2-sol", ["sonnet", "opus"], "Claude Sonnet 5"):
            with self.subTest(refused=model):
                errors = agent_lint.lint(agent_with(model=model)).errors
                self.assertTrue(any("`model`" in e for e in errors), errors)
        for model in ("haiku", "inherit", "claude-opus-5-5", "opus[1m]"):
            with self.subTest(accepted=model):
                self.assertEqual(agent_lint.lint(agent_with(model=model)).errors, ())

    def test_spellings_copilot_ignores_are_warnings(self) -> None:
        warnings = agent_lint.lint(
            agent_with(models=["gpt-6.2-sol"], reasoningEffort="low")
        ).warnings
        self.assertEqual(sorted(w.split("`")[1] for w in warnings), ["models", "reasoningEffort"])

    def test_a_level_every_harness_has_is_accepted(self) -> None:
        self.assertEqual(agent_lint.lint(agent_with(**{"reasoning-effort": "xhigh"})).errors, ())

    def test_an_allowlist_lints_with_the_codex_built_in_tools_warning_alone(self) -> None:
        for tools in (["Read", "mcp__github__get_issue"], ["mcp__docs__search"]):
            with self.subTest(tools=tools):
                findings = agent_lint.lint(agent_with(tools=tools))
                self.assertEqual(findings.errors, ())
                self.assertEqual(len(findings.warnings), 1, findings.warnings)
                self.assertIn("Codex cannot limit built-in tools", findings.warnings[0])

    def test_a_codex_model_needs_no_copilot_model_beside_it(self) -> None:
        self.assertEqual(
            agent_lint.lint(agent_with(metadata={"models": {"codex": "gpt-6.2-sol"}})),
            agent_lint.Findings(),
        )
