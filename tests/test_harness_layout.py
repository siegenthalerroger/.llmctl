"""What a packed bundle carries for each harness beside APM's Claude layout, and the Pi package."""

from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from ruamel.yaml import YAML

from llmctl.bundle.manifest import read_claude_manifest
from llmctl.bundle.schema import AGENT_PLUGINS_MCP_SCHEMA, AGENT_PLUGINS_SCHEMA
from llmctl.core import workspace
from llmctl.core.errors import LayoutError
from llmctl.harness import agents as harness_agents
from llmctl.harness import copilot as harness_copilot
from llmctl.harness import layout as harness_layout
from llmctl.harness import lsp as harness_lsp
from llmctl.harness import manifests as harness_manifests
from llmctl.harness import mcp as harness_mcp
from llmctl.harness import names as harness_names
from llmctl.harness import pi as harness_pi
from llmctl.harness import prompts as harness_prompts
from llmctl.pack import marketplace as pack_marketplace_tree

from .support import write

CLAUDE_MANIFEST = {
    "name": "llmctl-demo",
    "version": "2026.11.1",
    "description": "Demo bundle.",
    "author": {"name": "someone", "url": "https://github.com/someone"},
    "license": "MIT AND CC-BY-SA-4.0",
    "homepage": "https://example.com/marketplace",
    "repository": "https://example.com/source",
    "keywords": ["demo"],
    "displayName": "Demo",
}

AGENT = """\
---
name: Explore
description: "Read-only explorer."
model: haiku
effort: low
disallowedTools: Edit, Write, NotebookEdit
metadata:
  models:
    copilot: [claude-haiku-4.5]
---

Read-only.
"""

# A prompt as APM packs it into commands/.
COMMAND = """\
---
name: "reflect"
description: "Reflects on the conversation. Use when asked to."
agent: agent
argument-hint: "optional: the lesson"
skills: ['x']
---

Load [x](../skills/x/SKILL.md) first, then act on `$ARGUMENTS`.
"""

OWNERS = harness_mcp.McpServerOwners(
    {"context7": "llmctl-demo@market", "github": "llmctl-demo@market"}
)

AGENT_PLUGIN_KEYS = {
    "$schema",
    "name",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "extensions",
}


def bundle(root: Path, mcp: dict | None = None) -> Path:
    """A bundle as `apm pack` and relocate_manifest leave it."""
    out = root / "llmctl-demo"
    write(out, ".claude-plugin/plugin.json", json.dumps(CLAUDE_MANIFEST))
    write(out, "agents/explore.agent.md", AGENT)
    write(out, "skills/x/SKILL.md", "---\nname: x\ndescription: X.\n---\n")
    write(out, "commands/reflect.md", COMMAND)
    write(out, "instructions/style.instructions.md", "---\napplyTo: '**'\n---\nBe brief.\n")
    servers = mcp or {
        "context7": {"type": "http", "url": "https://mcp.context7.com/mcp", "env_http_headers": {}},
        "github": {"type": "stdio", "command": "gh", "args": ["mcp"]},
    }
    write(out, ".mcp.json", json.dumps({"mcpServers": servers}))
    return out


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class BundleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logged: list[str] = []

    def lay_out(self, out: Path, owners: harness_mcp.McpServerOwners = OWNERS) -> None:
        harness_layout.write_harness_components(
            out,
            category="Productivity",
            license_expression="Apache-2.0 AND MIT",
            owners=owners,
            log=self.logged.append,
        )

    def pack(self, mcp: dict | None = None) -> Path:
        out = bundle(self.root, mcp)
        self.lay_out(out)
        return out

    def pack_with_root_manifest(self) -> Path:
        """A bundle laid out as it will be once ROOT_AGENT_PLUGIN_MANIFEST is turned on again."""
        with mock.patch.object(harness_layout, "ROOT_AGENT_PLUGIN_MANIFEST", True):
            return self.pack()

    def test_no_root_manifest_while_apm_refuses_a_bundle_that_has_one(self) -> None:
        out = self.pack()
        self.assertFalse((out / "plugin.json").exists())
        for kept in (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "mcp.json"):
            with self.subTest(kept=kept):
                self.assertTrue((out / kept).is_file())

    def test_root_manifest_is_a_closed_agent_plugins_1_0_manifest(self) -> None:
        out = self.pack_with_root_manifest()
        manifest = load(out / "plugin.json")
        self.assertLessEqual(set(manifest), AGENT_PLUGIN_KEYS)
        self.assertEqual(manifest["$schema"], AGENT_PLUGINS_SCHEMA)
        self.assertEqual(manifest["name"], CLAUDE_MANIFEST["name"])
        self.assertEqual(manifest["version"], CLAUDE_MANIFEST["version"])
        # The expression passed in (what add_licenses writes to apm.yml), not the Claude
        # manifest's.
        self.assertEqual(manifest["license"], "Apache-2.0 AND MIT")
        interface = manifest["extensions"]["com.openai"]["interface"]
        self.assertEqual(interface["displayName"], "Demo")
        self.assertEqual(interface["capabilities"], ["Skills", "MCP"])

    def test_every_manifest_carries_the_bundles_licence_expression(self) -> None:
        out = self.pack_with_root_manifest()
        for manifest in ("plugin.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
            with self.subTest(manifest=manifest):
                self.assertEqual(load(out / manifest)["license"], "Apache-2.0 AND MIT")

    def test_legacy_codex_manifest_still_advertises_commands(self) -> None:
        out = self.pack()
        interface = load(out / ".codex-plugin" / "plugin.json")["interface"]
        self.assertEqual(interface["capabilities"], ["Skills", "Commands", "MCP"])

    def test_mcp_json_uses_the_agent_plugins_transports(self) -> None:
        out = self.pack()
        mcp = load(out / "mcp.json")
        self.assertEqual(mcp["$schema"], AGENT_PLUGINS_MCP_SCHEMA)
        self.assertEqual(
            mcp["mcpServers"],
            {
                "context7": {"type": "streamable-http", "url": "https://mcp.context7.com/mcp"},
                "github": {"type": "stdio", "command": "gh", "args": ["mcp"]},
            },
        )
        # Claude keeps reading its own file.
        self.assertTrue((out / ".mcp.json").is_file())

    def test_a_header_secret_stops_the_pack(self) -> None:
        servers = {"api": {"type": "http", "url": "https://x/mcp", "headers": {"A": "${TOKEN}"}}}
        with self.assertRaises(LayoutError):
            self.pack(servers)

    def test_a_server_without_its_command_or_url_stops_the_pack(self) -> None:
        cases = {
            "command": {"type": "stdio"},
            "url": {"type": "http"},
        }
        for key, config in cases.items():
            with self.subTest(key), self.assertRaisesRegex(LayoutError, f"has no `{key}`"):
                harness_mcp.agent_plugin_server("api", config)

    def test_copilot_components_live_under_its_namespace(self) -> None:
        out = self.pack()
        copilot = out / harness_names.COPILOT_NAMESPACE
        agent = (copilot / "agents" / "explore.agent.md").read_text(encoding="utf-8")
        meta = YAML(typ="safe").load(agent.split("---\n")[1])
        self.assertEqual(meta["model"], ["claude-haiku-4.5"])
        self.assertNotIn("edit", meta["tools"])
        self.assertNotIn("disallowedTools", meta)

        # A prompt reaches Copilot as a skill, not a second command copy.
        self.assertFalse((copilot / "commands").exists())
        self.assertTrue((copilot / "rules" / "style.instructions.md").is_file())
        # APM's Claude layout is untouched.
        self.assertEqual((out / "agents" / "explore.agent.md").read_text(encoding="utf-8"), AGENT)

    def test_codex_roles_wait_in_the_codex_namespace(self) -> None:
        out = self.pack()
        role = tomllib.loads(
            (out / harness_names.CODEX_NAMESPACE / "agents" / "explore.toml").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(role["name"], "explore")
        self.assertNotIn("sandbox_mode", role)
        self.assertEqual(role["model_reasoning_effort"], "low")
        # No metadata.models.codex in the source, so no model: never the Claude alias.
        self.assertNotIn("model", role)

    def test_render_warnings_reach_the_log(self) -> None:
        out = bundle(self.root)
        write(
            out,
            "agents/denier.agent.md",
            AGENT.replace("Edit, Write, NotebookEdit", "mcp__github__create_issue"),
        )
        self.lay_out(out)
        self.assertTrue(
            any(
                "warning: denier:" in line and "github/create_issue" in line for line in self.logged
            ),
            self.logged,
        )

    def test_the_claude_copy_names_bundled_mcp_tools_as_claude_code_does(self) -> None:
        out = bundle(self.root)
        denier = AGENT.replace("Edit, Write, NotebookEdit", "mcp__github__create_issue")
        write(out, "agents/denier.agent.md", denier)
        self.lay_out(out)
        self.assertEqual(
            (out / "agents" / "denier.agent.md").read_text(encoding="utf-8"),
            denier.replace(
                "mcp__github__create_issue",
                "mcp__github__create_issue, mcp__plugin_llmctl-demo_github__create_issue",
            ),
        )
        self.assertIn(
            "       agents: Claude plugin MCP tool names added to denier.agent.md", self.logged
        )
        # An agent without MCP tools is left byte for byte as APM packed it.
        self.assertEqual((out / "agents" / "explore.agent.md").read_text(encoding="utf-8"), AGENT)

    def test_every_copy_is_rendered_from_the_agents_as_apm_packed_them(self) -> None:
        # The Claude rewrite runs last and edits APM's file in place; the Copilot and
        # Codex copies come from the files as read before it, whatever the order.
        out = bundle(self.root)
        denier = AGENT.replace("Edit, Write, NotebookEdit", "mcp__github__create_issue")
        write(out, "agents/denier.agent.md", denier)
        agents = harness_agents.read_agents(out / "agents")
        harness_agents.rewrite_claude_agent_tool_names(agents, OWNERS, log=self.logged.append)
        harness_agents.write_copilot_agents(out, agents, OWNERS, log=self.logged.append)
        before = (out / harness_names.COPILOT_NAMESPACE / "agents" / "denier.agent.md").read_text(
            encoding="utf-8"
        )
        fresh = bundle(self.root / "fresh")
        write(fresh, "agents/denier.agent.md", denier)
        self.lay_out(fresh)
        after = (fresh / harness_names.COPILOT_NAMESPACE / "agents" / "denier.agent.md").read_text(
            encoding="utf-8"
        )
        self.assertEqual(before, after)

    def test_two_files_with_one_stem_stop_the_pack(self) -> None:
        out = bundle(self.root)
        write(out, "agents/explore.md", AGENT)
        with self.assertRaisesRegex(
            LayoutError, "explore.agent.md and explore.md are both agent 'explore'"
        ):
            self.lay_out(out)

    def test_every_harness_copy_is_logged(self) -> None:
        self.pack()
        self.assertIn("       com.github.copilot/agents: explore.agent.md", self.logged)
        self.assertIn("       com.openai/agents: explore.toml", self.logged)

    def test_an_unrenderable_agent_names_its_bundle_and_file(self) -> None:
        out = bundle(self.root)
        write(out, "agents/bad.agent.md", "---\nname: B\ndescription: d\ntools: [read]\n---\n")
        with self.assertRaises(LayoutError) as caught:
            self.lay_out(out, harness_mcp.McpServerOwners({}))
        self.assertIn(f"{out.name}: bad.agent.md", str(caught.exception))


LSP_SERVERS = {
    "ty": {
        "command": "uvx",
        "args": ["ty", "server"],
        "extensionToLanguage": {".py": "python", ".pyi": "python"},
    }
}


class LanguageServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def apm_bundle(self, servers: dict) -> Path:
        out = bundle(self.root)
        write(out, ".lsp.json", json.dumps(servers))
        return out

    def test_claude_reads_the_servers_inline_and_the_root_file_goes(self) -> None:
        out = self.apm_bundle(LSP_SERVERS)
        harness_lsp.write_lsp_servers(out)
        self.assertFalse((out / ".lsp.json").exists())
        self.assertEqual(load(out / ".claude-plugin" / "plugin.json")["lspServers"], LSP_SERVERS)

    def test_copilot_gets_its_own_shape_under_its_namespace(self) -> None:
        out = self.apm_bundle(LSP_SERVERS)
        harness_lsp.write_lsp_servers(out)
        self.assertEqual(
            load(out / "com.github.copilot" / "lsp.json"),
            {
                "lspServers": {
                    "ty": {
                        "command": "uvx",
                        "args": ["ty", "server"],
                        "fileExtensions": {".py": "python", ".pyi": "python"},
                    }
                }
            },
        )

    def test_a_bundle_without_servers_gets_no_lsp_files(self) -> None:
        out = bundle(self.root)
        harness_lsp.write_lsp_servers(out)
        self.assertFalse((out / "com.github.copilot" / "lsp.json").exists())
        self.assertNotIn("lspServers", load(out / ".claude-plugin" / "plugin.json"))

    def test_a_server_without_its_command_stops_the_pack(self) -> None:
        out = self.apm_bundle({"ty": {"extensionToLanguage": {".py": "python"}}})
        with self.assertRaisesRegex(LayoutError, "language server 'ty' has no `command`"):
            harness_lsp.write_lsp_servers(out)

    def test_a_manifest_that_already_declares_servers_stops_the_pack(self) -> None:
        out = self.apm_bundle(LSP_SERVERS)
        manifest = load(out / ".claude-plugin" / "plugin.json")
        manifest["lspServers"] = {}
        write(out, ".claude-plugin/plugin.json", json.dumps(manifest))
        with self.assertRaisesRegex(LayoutError, "already declares lspServers"):
            harness_lsp.write_lsp_servers(out)


class PromptSkillTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logged: list[str] = []

    def write_skills(self) -> Path:
        out = bundle(self.root)
        harness_prompts.write_prompt_skills(out, log=self.logged.append)
        return out

    def test_a_prompt_becomes_a_user_invoked_skill(self) -> None:
        out = self.write_skills()
        text = (out / "skills" / "reflect" / "SKILL.md").read_text(encoding="utf-8")
        meta = YAML(typ="safe").load(text.split("---\n")[1])
        self.assertEqual(
            meta,
            {
                "name": "reflect",
                "description": "Reflects on the conversation. Use when asked to.",
                "disable-model-invocation": True,
                "argument-hint": "optional: the lesson",
            },
        )
        self.assertTrue(text.endswith("act on `$ARGUMENTS`.\n"))
        self.assertEqual(self.logged, ["       skills (from prompts, user-invoked): reflect"])

    def test_links_resolve_from_the_skill_directory(self) -> None:
        out = self.write_skills()
        skill = out / "skills" / "reflect"
        self.assertIn("(../x/SKILL.md)", (skill / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue((skill / "../x/SKILL.md").resolve().is_file())

    def test_codex_never_offers_it_to_the_model(self) -> None:
        out = self.write_skills()
        sidecar = out / "skills" / "reflect" / "agents" / "openai.yaml"
        self.assertEqual(
            YAML(typ="safe").load(sidecar.read_text(encoding="utf-8")),
            {"policy": {"allow_implicit_invocation": False}},
        )

    def test_claude_keeps_the_command(self) -> None:
        out = self.write_skills()
        self.assertEqual((out / "commands" / "reflect.md").read_text(encoding="utf-8"), COMMAND)

    def test_a_prompt_named_like_a_skill_stops_the_pack(self) -> None:
        out = bundle(self.root)
        write(out, "skills/reflect/SKILL.md", "---\nname: reflect\ndescription: R.\n---\n")
        with self.assertRaisesRegex(LayoutError, "prompt 'reflect' and skill 'reflect'"):
            harness_prompts.write_prompt_skills(out)

    def test_a_prompt_whose_closing_fence_ends_the_file_still_becomes_a_skill(self) -> None:
        out = bundle(self.root)
        write(out, "commands/plan-help.md", "---\ndescription: Help me plan.\n---")
        harness_prompts.write_prompt_skills(out, log=lambda *_: None)
        text = (out / "skills" / "plan-help" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Help me plan.", text)

    def test_the_file_stem_names_the_skill_whatever_the_frontmatter_says(self) -> None:
        out = bundle(self.root)
        write(out, "commands/plan-trip.md", COMMAND.replace('name: "reflect"', 'name: "trip"'))
        harness_prompts.write_prompt_skills(out, log=lambda *_: None)
        text = (out / "skills" / "plan-trip" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: plan-trip\n", text)
        self.assertFalse((out / "skills" / "trip").exists())
        self.assertEqual(harness_prompts.prompt_skill_names(out), ["plan-trip", "reflect"])

    def test_a_file_stem_that_is_no_skill_name_stops_the_pack(self) -> None:
        with self.assertRaisesRegex(LayoutError, "not a valid skill name"):
            harness_prompts.prompt_skill_name(Path("Plan_Trip.md"))

    def test_the_stem_is_what_clashes_with_a_skill(self) -> None:
        out = bundle(self.root)
        write(out, "commands/x.md", COMMAND)  # frontmatter says "reflect", the file says "x"
        with self.assertRaisesRegex(LayoutError, "prompt 'x' and skill 'x'"):
            harness_prompts.write_prompt_skills(out)

    def test_a_prompt_without_a_description_stops_the_pack(self) -> None:
        with self.assertRaisesRegex(LayoutError, "no description"):
            harness_prompts.render_prompt_skill({"name": "x"}, "Body.\n", name="x")

    def test_no_commands_writes_no_skills(self) -> None:
        out = bundle(self.root)
        (out / "commands" / "reflect.md").unlink()
        (out / "commands").rmdir()
        harness_prompts.write_prompt_skills(out)
        self.assertEqual(sorted(p.name for p in (out / "skills").iterdir()), ["x"])


CONTEXT7_SOURCE = {
    "name": "context7",
    "registry": False,
    "transport": "http",
    "url": "https://mcp.context7.com/mcp",
    "headers": {"CONTEXT7_API_KEY": "${CONTEXT7_API_KEY}"},
}
PACKED_CONTEXT7 = {"type": "http", "url": "https://mcp.context7.com/mcp"}


class ClaudeMcpSecretsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_a_header_secret_becomes_a_sensitive_option(self) -> None:
        options, servers = harness_mcp.claude_mcp_user_config(
            {"context7": PACKED_CONTEXT7}, [CONTEXT7_SOURCE]
        )
        self.assertEqual(
            servers,
            {
                "context7": {
                    **PACKED_CONTEXT7,
                    "headers": {"CONTEXT7_API_KEY": "${user_config.context7_api_key}"},
                }
            },
        )
        self.assertEqual(set(options), {"context7_api_key"})
        self.assertTrue(options["context7_api_key"]["sensitive"])
        self.assertEqual(options["context7_api_key"]["title"], "CONTEXT7_API_KEY")

    def test_an_env_secret_keeps_its_surrounding_text(self) -> None:
        source = {"name": "api", "command": "x", "env": {"AUTH": "Bearer ${env:API_TOKEN}"}}
        _, servers = harness_mcp.claude_mcp_user_config({"api": {"command": "x"}}, [source])
        self.assertEqual(servers["api"]["env"], {"AUTH": "Bearer ${user_config.api_token}"})

    def test_a_server_without_secrets_is_left_to_mcp_json(self) -> None:
        source = {"name": "github", "command": "gh", "args": ["mcp"]}
        self.assertEqual(
            harness_mcp.claude_mcp_user_config({"github": {"command": "gh"}}, [source]), ({}, {})
        )

    def test_the_claude_manifest_carries_them_and_mcp_json_stays_clean(self) -> None:
        out = bundle(self.root, {"context7": PACKED_CONTEXT7})
        harness_layout.write_harness_components(
            out,
            category="Productivity",
            license_expression="MIT",
            owners=OWNERS,
            mcp_sources=[CONTEXT7_SOURCE],
            log=lambda *_: None,
        )
        manifest = load(out / ".claude-plugin" / "plugin.json")
        self.assertIn("context7_api_key", manifest["userConfig"])
        self.assertIn("headers", manifest["mcpServers"]["context7"])
        for other in (".mcp.json", "mcp.json"):
            with self.subTest(other):
                self.assertNotIn("headers", load(out / other)["mcpServers"]["context7"])
        self.assertNotIn("userConfig", load(out / ".codex-plugin" / "plugin.json"))


class McpServerOwnersTest(unittest.TestCase):
    PACKAGES = (
        workspace.Package(
            directory="a",
            worktree_path=Path("a"),
            name="llmctl-a",
            manifest={"dependencies": {"mcp": [{"name": "zeta"}]}},
        ),
        workspace.Package(
            directory="b",
            worktree_path=Path("b"),
            name="llmctl-b",
            manifest={"dependencies": {"mcp": ["alpha"]}},
        ),
        workspace.Package(
            directory="c",
            worktree_path=Path("c"),
            name="llmctl-c",
            manifest={"dependencies": {"mcp": []}},
        ),
    )

    def test_servers_come_from_every_package(self) -> None:
        owners = harness_mcp.McpServerOwners.from_packages(self.PACKAGES, "market")
        self.assertEqual(owners.server_names, ("alpha", "zeta"))

    def test_each_server_maps_to_the_plugin_that_declares_it(self) -> None:
        self.assertEqual(
            harness_mcp.McpServerOwners.from_packages(self.PACKAGES, "market").plugin_id_by_server,
            {"alpha": "llmctl-b@market", "zeta": "llmctl-a@market"},
        )

    def test_a_name_only_server_keeps_its_owner_and_asks_for_no_secret(self) -> None:
        owners = harness_mcp.McpServerOwners.from_packages(self.PACKAGES, "market")
        self.assertEqual(owners.plugin_id_by_server["alpha"], "llmctl-b@market")
        sources = [source for package in self.PACKAGES for source in package.mcp_sources]
        packed = {"alpha": {"command": "x"}, "zeta": {"command": "y"}}
        self.assertEqual(harness_mcp.claude_mcp_user_config(packed, sources), ({}, {}))

    def test_a_bare_name_is_read_as_a_mapping_with_only_its_name(self) -> None:
        self.assertEqual(self.PACKAGES[1].mcp_sources, [{"name": "alpha"}])

    def test_a_server_declared_by_two_packages_stops_the_pack(self) -> None:
        second_owner = workspace.Package(
            directory="d",
            worktree_path=Path("d"),
            name="llmctl-d",
            manifest={"dependencies": {"mcp": ["zeta"]}},
        )
        with self.assertRaisesRegex(
            LayoutError, "'zeta' is declared by both llmctl-a and llmctl-d"
        ):
            harness_mcp.McpServerOwners.from_packages((*self.PACKAGES, second_owner), "market")

    def test_a_server_named_like_a_claude_plugin_server_stops_the_pack(self) -> None:
        for name in ("plugin", "plugin_docs"):
            package = workspace.Package(
                directory="d",
                worktree_path=Path("d"),
                name="llmctl-d",
                manifest={"dependencies": {"mcp": [name]}},
            )
            with self.subTest(name), self.assertRaisesRegex(LayoutError, "rename it"):
                harness_mcp.McpServerOwners.from_packages((package,), "market")


CLAUDE_HOOKS = {
    "hooks": {
        "SessionStart": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/a.py"',
                        "timeout": 10,
                    }
                ]
            }
        ],
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "guard"}]}],
    }
}


COPILOT_HOOK_COMMAND = 'python3 "${PLUGIN_ROOT:-${CLAUDE_PLUGIN_ROOT}}/hooks/scripts/a.py"'


class CopilotHooksTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_claude_hooks_become_copilot_hooks(self) -> None:
        self.assertEqual(
            harness_copilot.copilot_hooks(CLAUDE_HOOKS),
            {
                "version": 1,
                "hooks": {
                    # camelCase: Copilot's own payload, which the scripts tell apart.
                    "sessionStart": [
                        {
                            "type": "command",
                            "bash": COPILOT_HOOK_COMMAND,
                            "timeoutSec": 10,
                        }
                    ],
                    # A matcher keeps PascalCase, where Copilot applies Claude's semantics.
                    "PreToolUse": [{"type": "command", "bash": "guard", "matcher": "Bash"}],
                },
            },
        )

    def declare_hooks(self, out: Path) -> None:
        manifest = {**CLAUDE_MANIFEST, "hooks": "./hooks.json"}
        write(out, ".claude-plugin/plugin.json", json.dumps(manifest))

    def test_on_failure_has_no_copilot_field(self) -> None:
        guard = {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [{"type": "command", "command": "g", "onFailure": "block"}],
                    }
                ]
            }
        }
        (entry,) = harness_copilot.copilot_hooks(guard)["hooks"]["PreToolUse"]
        self.assertEqual(entry, {"type": "command", "bash": "g", "matcher": "Bash"})

    def test_no_hooks_key_writes_no_copilot_hooks(self) -> None:
        out = bundle(self.root)
        harness_copilot.write_copilot_hooks(out, read_claude_manifest(out))
        self.assertFalse((out / harness_names.COPILOT_NAMESPACE / "hooks").exists())

    def test_a_missing_hooks_file_stops_the_pack(self) -> None:
        out = bundle(self.root)
        self.declare_hooks(out)
        with self.assertRaises(LayoutError):
            harness_copilot.write_copilot_hooks(out, read_claude_manifest(out))

    def test_the_manifest_hooks_file_is_written_for_copilot(self) -> None:
        out = bundle(self.root)
        self.declare_hooks(out)
        write(out, "hooks.json", json.dumps(CLAUDE_HOOKS))
        harness_copilot.write_copilot_hooks(out, read_claude_manifest(out))
        written = load(out / harness_names.COPILOT_NAMESPACE / "hooks" / "hooks.json")
        self.assertEqual(written, harness_copilot.copilot_hooks(CLAUDE_HOOKS))

    def test_a_hook_copilot_cannot_run_stops_the_pack(self) -> None:
        prompt = {"hooks": {"Stop": [{"hooks": [{"type": "prompt", "prompt": "x"}]}]}}
        with self.assertRaises(LayoutError):
            harness_copilot.copilot_hooks(prompt)

    def test_a_command_hook_without_a_command_stops_the_pack(self) -> None:
        hooks = {"hooks": {"Pre": [{"hooks": [{"type": "command"}]}]}}
        with self.assertRaisesRegex(LayoutError, "on Pre has no `command`"):
            harness_copilot.copilot_hooks(hooks)

    def test_hooks_declared_inline_stop_the_pack(self) -> None:
        out = bundle(self.root)
        for declared in (CLAUDE_HOOKS, ["./hooks.json"]):
            manifest = {**CLAUDE_MANIFEST, "hooks": declared}
            with self.subTest(type(declared).__name__), self.assertRaises(LayoutError):
                harness_copilot.write_copilot_hooks(out, manifest)

    def test_codex_reads_the_hooks_from_its_root_manifest_extension(self) -> None:
        out = bundle(self.root)
        self.declare_hooks(out)
        write(out, "hooks.json", json.dumps(CLAUDE_HOOKS))
        base = read_claude_manifest(out)
        harness_manifests.write_agent_plugin_manifest(
            out, base, category="Productivity", license_expression="MIT"
        )
        codex = load(out / "plugin.json")["extensions"][harness_names.CODEX_NAMESPACE]
        self.assertEqual(codex["hooks"], "./hooks.json")

    def test_no_hooks_key_declares_no_codex_hooks(self) -> None:
        out = bundle(self.root)
        base = read_claude_manifest(out)
        harness_manifests.write_agent_plugin_manifest(
            out, base, category="Productivity", license_expression="MIT"
        )
        self.assertNotIn(
            "hooks", load(out / "plugin.json")["extensions"][harness_names.CODEX_NAMESPACE]
        )

    def test_a_hooks_path_outside_the_bundle_stops_the_pack(self) -> None:
        out = bundle(self.root)
        write(self.root, "hooks.json", json.dumps(CLAUDE_HOOKS))
        manifest = {**CLAUDE_MANIFEST, "hooks": "../hooks.json"}
        with self.assertRaisesRegex(LayoutError, "outside the bundle"):
            harness_copilot.write_copilot_hooks(out, manifest)


class PiPackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marketplace = self.root / "marketplace"
        self.logged: list[str] = []
        bundle(self.marketplace / "plugins")
        other = self.marketplace / "plugins" / "llmctl-other"
        write(other, "agents/reviewer.agent.md", AGENT.replace("Explore", "Reviewer"))

    def test_agents_from_every_bundle_land_in_one_directory(self) -> None:
        bundles = ["llmctl-demo", "llmctl-other"]
        harness_pi.write_pi_agents(self.marketplace, bundles, log=self.logged.append)
        agents_dir = self.marketplace / harness_pi.AGENTS_DIR
        self.assertEqual(
            sorted(path.name for path in agents_dir.iterdir()), ["explore.md", "reviewer.md"]
        )
        rendered = (agents_dir / "explore.md").read_text(encoding="utf-8")
        self.assertIn("excludeTools: edit, write\n", rendered)
        self.assertNotIn("model:", rendered)

    def test_two_bundles_with_the_same_agent_stop_the_pack(self) -> None:
        other = self.marketplace / "plugins" / "llmctl-other"
        write(other, "agents/explore.agent.md", AGENT)
        with self.assertRaises(LayoutError) as caught:
            harness_pi.write_pi_agents(
                self.marketplace,
                ["llmctl-demo", "llmctl-other"],
                log=self.logged.append,
            )
        self.assertIn(
            "agent 'explore' is in both llmctl-demo and llmctl-other",
            str(caught.exception),
        )
        # Checked before writing: no copy was written, so none was logged.
        self.assertFalse((self.marketplace / harness_pi.AGENTS_DIR).exists())
        self.assertEqual(self.logged, [])

    def test_package_json_points_pi_at_the_bundles(self) -> None:
        catalogue = {"name": "ignored", "version": "0.1.0", "marketplace": {}}
        harness_pi.write_pi_package(
            self.marketplace,
            catalogue,
            name="demo-marketplace",
            versions={"llmctl-demo": "2026.11.2", "llmctl-other": "2026.12.1"},
        )
        package = load(self.marketplace / "package.json")
        self.assertEqual(package["name"], "demo-marketplace")
        # The newest bundle's version, so Pi sees a new one whenever a release lands.
        self.assertEqual(package["version"], "2026.12.1")
        self.assertIs(package["private"], True)
        pi = package["pi"]
        self.assertEqual(pi["skills"][0], "./plugins/*/skills")
        # The rest leave out each prompt's skill copy (see the next test).
        self.assertTrue(all(entry.startswith("!plugins/") for entry in pi["skills"][1:]))
        self.assertEqual(pi["prompts"], ["./plugins/*/commands/*.md"])
        self.assertEqual(pi["subagents"], {"agents": ["./pi/agents"]})
        self.assertEqual(pi["changelogPath"], "pi/CHANGELOG.md")

    def test_pi_takes_each_prompt_as_a_template_not_also_as_its_skill(self) -> None:
        out = bundle(self.marketplace / "plugins")
        harness_prompts.write_prompt_skills(out, log=lambda *_: None)
        harness_pi.write_pi_package(
            self.marketplace,
            {"marketplace": {}},
            name="demo-marketplace",
            versions={"llmctl-demo": "2026.11.1"},
        )
        self.assertEqual(
            load(self.marketplace / "package.json")["pi"]["skills"],
            ["./plugins/*/skills", "!plugins/llmctl-demo/skills/reflect"],
        )

    def test_sync_keeps_the_pi_package(self) -> None:
        write(self.marketplace, "package.json", "{}")
        write(self.marketplace, "pi/agents/x.md", "")
        removed = pack_marketplace_tree.sync(self.marketplace, {"llmctl-demo", "llmctl-other"})
        self.assertEqual(removed, [])
