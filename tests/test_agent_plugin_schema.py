"""The offline Agent Plugins schema check the pack gate runs over every bundle."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl.bundle import schema as bundle_schema
from llmctl.harness import manifests as harness_manifests
from llmctl.harness import mcp as harness_mcp

PLUGIN = bundle_schema.schema_for(bundle_schema.AGENT_PLUGINS_SCHEMA)
MCP = bundle_schema.schema_for(bundle_schema.AGENT_PLUGINS_MCP_SCHEMA)


def manifest(**overrides: object) -> dict:
    return {"$schema": bundle_schema.AGENT_PLUGINS_SCHEMA, "name": "llmctl-demo", **overrides}


def mcp(servers: dict) -> dict:
    return {"$schema": bundle_schema.AGENT_PLUGINS_MCP_SCHEMA, "mcpServers": servers}


class VendoredSchemas(unittest.TestCase):
    def test_each_constant_has_a_vendored_copy(self) -> None:
        self.assertEqual(PLUGIN["$id"], bundle_schema.AGENT_PLUGINS_SCHEMA)
        self.assertEqual(MCP["$id"], bundle_schema.AGENT_PLUGINS_MCP_SCHEMA)

    def test_an_unknown_schema_url_is_refused(self) -> None:
        with self.assertRaises(bundle_schema.SchemaError):
            bundle_schema.schema_for("https://agent-plugins.org/schemas/9.9.9/plugin.schema.json")


class PluginManifest(unittest.TestCase):
    def test_what_the_packer_writes_is_valid(self) -> None:
        base = {
            "name": "llmctl-demo",
            "version": "2026.12.1",
            "description": "Demo bundle.",
            "author": {"name": "someone", "url": "https://github.com/someone"},
            "homepage": "https://example.com/marketplace",
            "repository": "https://example.com/source",
            "keywords": ["demo"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            harness_manifests.write_agent_plugin_manifest(
                bundle, base, category="development", license_expression="MIT"
            )
            self.assertEqual(bundle_schema.bundle_problems(bundle), [])

    def test_violations_are_reported_with_their_path(self) -> None:
        cases = {
            "wrong $schema": manifest(**{"$schema": bundle_schema.AGENT_PLUGINS_MCP_SCHEMA}),
            "bad name": manifest(name="Llmctl--Demo"),
            "unknown key": manifest(displayName="Demo"),
            "author extra key": manifest(author={"name": "x", "handle": "y"}),
            "keyword not a string": manifest(keywords=["a", 1]),
            "extension not an object": manifest(extensions={"com.openai": []}),
        }
        for label, instance in cases.items():
            with self.subTest(label):
                self.assertNotEqual(bundle_schema.validate(instance, PLUGIN), [])
        self.assertEqual(
            bundle_schema.validate({"$schema": bundle_schema.AGENT_PLUGINS_SCHEMA}, PLUGIN),
            ["$: 'name' is a required property"],
        )


class McpFile(unittest.TestCase):
    def test_what_the_packer_writes_is_valid(self) -> None:
        servers = {
            "local": {"command": "npx", "args": ["-y", "pkg"], "env": {"TOKEN": "${TOKEN}"}},
            "remote": {"type": "http", "url": "https://example.com/mcp"},
        }
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            (bundle / ".mcp.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
            harness_mcp.write_agent_plugin_mcp(bundle)
            self.assertEqual(bundle_schema.bundle_problems(bundle), [])

    def test_each_server_must_match_exactly_one_transport(self) -> None:
        cases = {
            "no type": {"command": "x"},
            "stdio without command": {"type": "stdio"},
            "reserved env name": {"type": "stdio", "command": "x", "env": {"PLUGIN_ROOT": "/"}},
            "cwd outside the plugin": {"type": "stdio", "command": "x", "cwd": "/etc"},
            "http header not a string": {
                "type": "streamable-http",
                "url": "https://example.com",
                "headers": {"X": 1},
            },
        }
        for label, server in cases.items():
            with self.subTest(label):
                self.assertNotEqual(bundle_schema.validate(mcp({"s": server}), MCP), [])
        good = {"type": "stdio", "command": "x", "cwd": "${PLUGIN_ROOT}/bin"}
        self.assertEqual(bundle_schema.validate(mcp({"s": good}), MCP), [])

    def test_a_bundle_without_mcp_json_has_nothing_to_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            (bundle / "plugin.json").write_text(json.dumps(manifest()), encoding="utf-8")
            self.assertEqual(bundle_schema.bundle_problems(bundle), [])
            (bundle / "plugin.json").write_text(json.dumps(manifest(x=1)), encoding="utf-8")
            self.assertEqual(
                bundle_schema.bundle_problems(bundle),
                ["plugin.json $: Additional properties are not allowed ('x' was unexpected)"],
            )
