"""What a packed bundle carries for each harness beside APM's Claude layout."""

from __future__ import annotations

import json
import tempfile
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

    def pack(self, mcp: dict | None = None) -> Path:
        out = bundle(self.root, mcp)
        pm.write_codex_manifest(out, "Productivity")
        pm.write_harness_components(out, ("context7", "github"))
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

    def test_an_unrenderable_agent_names_its_bundle_and_file(self) -> None:
        out = bundle(self.root)
        write(out, "agents/bad.agent.md", "---\nname: B\ndescription: d\ntools: [read]\n---\n")
        with self.assertRaises(pm.PackError) as caught:
            pm.write_harness_components(out, ())
        self.assertIn("bad.agent.md", str(caught.exception))


class McpServerNamesTest(unittest.TestCase):
    def test_names_come_from_every_package(self) -> None:
        packages = [
            workspace.Package("a", Path("a"), "a", {"dependencies": {"mcp": [{"name": "zeta"}]}}),
            workspace.Package("b", Path("b"), "b", {"dependencies": {"mcp": ["alpha"]}}),
            workspace.Package("c", Path("c"), "c", {"dependencies": {"mcp": []}}),
        ]
        self.assertEqual(pm.mcp_server_names(packages), ("alpha", "zeta"))


if __name__ == "__main__":
    unittest.main()
