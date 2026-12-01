"""What a packed bundle carries for each harness beside APM's Claude layout."""

from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from ruamel.yaml import YAML

from llmctl import pack_marketplace as pm
from llmctl import workspace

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

PLUGINS = {"context7": "llmctl-demo@market", "github": "llmctl-demo@market"}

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
    out = root / "llmctl-demo-2026.11.1"
    write(out, ".claude-plugin/plugin.json", json.dumps(CLAUDE_MANIFEST))
    write(out, "agents/explore.agent.md", AGENT)
    write(out, "skills/x/SKILL.md", "---\nname: x\ndescription: X.\n---\n")
    write(out, "commands/reflect.md", "Load [x](../skills/x/SKILL.md) first.\n")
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

    def pack(self, mcp: dict | None = None) -> Path:
        out = bundle(self.root, mcp)
        pm.write_codex_manifest(out, "Productivity")
        pm.write_harness_components(out, PLUGINS, self.logged.append)
        pm.write_agent_plugin_manifest(out, "Productivity", "Apache-2.0 AND MIT")
        return out

    def test_root_manifest_is_a_closed_agent_plugins_1_0_manifest(self) -> None:
        out = self.pack()
        manifest = load(out / "plugin.json")
        self.assertLessEqual(set(manifest), AGENT_PLUGIN_KEYS)
        self.assertEqual(manifest["$schema"], pm.AGENT_PLUGINS_SCHEMA)
        self.assertEqual(manifest["name"], CLAUDE_MANIFEST["name"])
        self.assertEqual(manifest["version"], CLAUDE_MANIFEST["version"])
        # The bundle's full expression, matching the apm.yml add_licenses writes.
        self.assertEqual(manifest["license"], "Apache-2.0 AND MIT")
        interface = manifest["extensions"]["com.openai"]["interface"]
        self.assertEqual(interface["displayName"], "Demo")
        self.assertEqual(interface["capabilities"], ["Skills", "MCP"])

    def test_legacy_codex_manifest_still_advertises_commands(self) -> None:
        out = self.pack()
        interface = load(out / ".codex-plugin" / "plugin.json")["interface"]
        self.assertEqual(interface["capabilities"], ["Skills", "Commands", "MCP"])

    def test_mcp_json_uses_the_agent_plugins_transports(self) -> None:
        out = self.pack()
        mcp = load(out / "mcp.json")
        self.assertEqual(mcp["$schema"], pm.AGENT_PLUGINS_MCP_SCHEMA)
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
        with self.assertRaises(pm.PackError):
            self.pack(servers)

    def test_copilot_components_live_under_its_namespace(self) -> None:
        out = self.pack()
        copilot = out / pm.COPILOT_DIR
        agent = (copilot / "agents" / "explore.agent.md").read_text(encoding="utf-8")
        meta = YAML(typ="safe").load(agent.split("---\n")[1])
        self.assertEqual(meta["model"], ["claude-haiku-4.5"])
        self.assertNotIn("edit", meta["tools"])
        self.assertNotIn("disallowedTools", meta)

        command = (copilot / "commands" / "reflect.md").read_text(encoding="utf-8")
        self.assertIn("(../../skills/x/SKILL.md)", command)
        self.assertTrue((copilot / "commands" / "../../skills/x/SKILL.md").resolve().is_file())
        self.assertTrue((copilot / "rules" / "style.instructions.md").is_file())
        # APM's Claude layout is untouched.
        self.assertEqual((out / "agents" / "explore.agent.md").read_text(encoding="utf-8"), AGENT)

    def test_codex_roles_wait_in_the_codex_namespace(self) -> None:
        out = self.pack()
        role = tomllib.loads(
            (out / pm.CODEX_DIR / "agents" / "explore.toml").read_text(encoding="utf-8")
        )
        self.assertEqual(role["name"], "explore")
        self.assertEqual(role["sandbox_mode"], "read-only")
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
        logged: list[str] = []
        pm.write_harness_components(out, PLUGINS, logged.append)
        self.assertTrue(
            any("denier" in line and "github/create_issue" in line for line in logged), logged
        )

    def test_an_unrenderable_agent_names_its_bundle_and_file(self) -> None:
        out = bundle(self.root)
        write(out, "agents/bad.agent.md", "---\nname: B\ndescription: d\ntools: [read]\n---\n")
        with self.assertRaises(pm.PackError) as caught:
            pm.write_harness_components(out, {})
        self.assertIn("bad.agent.md", str(caught.exception))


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
            pm.copilot_hooks(CLAUDE_HOOKS),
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

    def test_hooks_follow_the_claude_manifest(self) -> None:
        out = bundle(self.root)
        self.assertFalse(pm.write_copilot_hooks(out))
        manifest = {**CLAUDE_MANIFEST, "hooks": "./hooks.json"}
        write(out, ".claude-plugin/plugin.json", json.dumps(manifest))
        with self.assertRaises(pm.PackError):
            pm.write_copilot_hooks(out)
        write(out, "hooks.json", json.dumps(CLAUDE_HOOKS))
        self.assertTrue(pm.write_copilot_hooks(out))
        written = load(out / pm.COPILOT_DIR / "hooks" / "hooks.json")
        self.assertEqual(written["version"], 1)

    def test_a_hook_copilot_cannot_run_stops_the_pack(self) -> None:
        prompt = {"hooks": {"Stop": [{"hooks": [{"type": "prompt", "prompt": "x"}]}]}}
        with self.assertRaises(pm.PackError):
            pm.copilot_hooks(prompt)


class PiPackageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marketplace = self.root / "marketplace"
        bundle(self.marketplace / "plugins")
        other = self.marketplace / "plugins" / "llmctl-other-2026.11.1"
        write(other, "agents/reviewer.agent.md", AGENT.replace("Explore", "Reviewer"))

    def test_agents_from_every_bundle_land_in_one_directory(self) -> None:
        bundles = ["llmctl-demo-2026.11.1", "llmctl-other-2026.11.1"]
        self.assertEqual(pm.write_pi_agents(self.marketplace, bundles), ["explore", "reviewer"])
        rendered = (self.marketplace / pm.PI_AGENTS_DIR / "explore.md").read_text(encoding="utf-8")
        self.assertIn("excludeTools: edit, write\n", rendered)
        self.assertNotIn("model:", rendered)

    def test_two_bundles_with_the_same_agent_stop_the_pack(self) -> None:
        other = self.marketplace / "plugins" / "llmctl-other-2026.11.1"
        write(other, "agents/explore.agent.md", AGENT)
        with self.assertRaises(pm.PackError) as caught:
            pm.write_pi_agents(
                self.marketplace, ["llmctl-demo-2026.11.1", "llmctl-other-2026.11.1"]
            )
        self.assertIn("explore", str(caught.exception))

    def test_package_json_points_pi_at_the_bundles(self) -> None:
        ws = self.root / "ws"
        write(ws, pm.CATALOGUE, "name: demo-marketplace\nversion: 0.1.0\nmarketplace: {}\n")
        pm.write_pi_package(ws, self.marketplace)
        package = load(self.marketplace / "package.json")
        self.assertEqual(package["name"], "demo-marketplace")
        self.assertIs(package["private"], True)
        self.assertEqual(
            package["pi"],
            {
                "skills": ["./plugins/*/skills"],
                "prompts": ["./plugins/*/commands/*.md"],
                "subagents": {"agents": ["./pi/agents"]},
            },
        )

    def test_sync_keeps_the_pi_package(self) -> None:
        write(self.marketplace, "package.json", "{}")
        write(self.marketplace, "pi/agents/x.md", "")
        removed = pm.sync(self.marketplace, {"llmctl-demo-2026.11.1", "llmctl-other-2026.11.1"})
        self.assertEqual(removed, [])


class McpServerNamesTest(unittest.TestCase):
    def test_names_come_from_every_package(self) -> None:
        packages = [
            workspace.Package("a", Path("a"), "a", {"dependencies": {"mcp": [{"name": "zeta"}]}}),
            workspace.Package("b", Path("b"), "b", {"dependencies": {"mcp": ["alpha"]}}),
            workspace.Package("c", Path("c"), "c", {"dependencies": {"mcp": []}}),
        ]
        self.assertEqual(pm.mcp_server_names(packages), ("alpha", "zeta"))
        self.assertEqual(
            pm.mcp_server_plugins(packages, "market"), {"alpha": "b@market", "zeta": "a@market"}
        )


if __name__ == "__main__":
    unittest.main()
