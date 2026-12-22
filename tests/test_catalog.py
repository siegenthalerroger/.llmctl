"""CATALOG.md and llms.txt: read from the packed bundles, harness marks from what was emitted."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl import pack_marketplace
from llmctl.core.errors import LayoutError
from llmctl.core.markdown_frontmatter import fence_whitespace_warnings
from llmctl.pack import catalog

from .support import write

BUNDLE = "plugins/p"


def md(name: str, description: str, extra: str = "") -> str:
    return f'---\nname: {name}\ndescription: "{description}"\n{extra}---\n\nBody.\n'


def marketplace(root: Path) -> Path:
    """One bundle: a skill, two agents (one without copies), a prompt, an
    always-on and a scoped instruction, a session-start hook and two MCP servers."""
    b = f"{BUNDLE}/"
    claude = {"name": "p", "version": "1.0", "description": "P.", "hooks": "./hooks.json"}
    write(root, b + ".claude-plugin/plugin.json", json.dumps(claude))
    write(root, b + "plugin.json", json.dumps({"name": "p"}))
    codex = {"skills": "./skills/", "mcpServers": "./.mcp.json"}
    write(root, b + ".codex-plugin/plugin.json", json.dumps(codex))
    write(root, b + "skills/s/SKILL.md", md("s", "Does s. Use when s."))
    write(root, b + "agents/a.agent.md", md("A", "Agent a | piped."))
    write(root, b + "agents/lone.agent.md", md("Lone", "Only on Claude."))
    write(root, b + "com.github.copilot/agents/a.agent.md", "x")
    write(root, b + "com.openai/agents/a.toml", "x")
    write(root, "pi/agents/a.md", "x")
    write(root, b + "commands/go.md", md("go", "Goes."))
    write(root, b + "com.github.copilot/commands/go.md", "x")
    write(root, b + "instructions/style.instructions.md", md("Style", "Style rules."))
    write(
        root,
        b + "instructions/tf.instructions.md",
        md("TF", "TF rules.", 'applyTo: "**/*.tf"\n'),
    )
    write(root, b + "com.github.copilot/rules/tf.instructions.md", "x")
    hooks = {
        "hooks": {
            "SessionStart": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python3 x/always.py x/style.instructions.md",
                        }
                    ]
                }
            ]
        }
    }
    write(root, b + "hooks.json", json.dumps(hooks))
    servers = {
        "mcpServers": {
            "docs": {"type": "http", "url": "https://docs.example/mcp"},
            "local": {"command": "run", "args": ["--mcp"]},
        }
    }
    write(root, b + ".mcp.json", json.dumps(servers))
    write(root, b + "mcp.json", json.dumps({"mcpServers": {"docs": {}}}))
    pi = {"pi": {"skills": ["./plugins/*/skills"], "prompts": ["./plugins/*/commands/*.md"]}}
    write(root, "package.json", json.dumps(pi))
    write(root, "apm.yml", "name: market\nmarketplace:\n  description: A market.\n")
    return root


class CatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = marketplace(Path(self.enterContext(tempfile.TemporaryDirectory())))
        (self.plugin,) = catalog.read_marketplace(self.root, ["p"])
        self.by_name = {c.name: c for c in self.plugin.components}

    def marks(self, name: str) -> dict[str, str]:
        return dict(self.by_name[name].harnesses)

    def test_every_component_is_read_with_its_first_sentence(self) -> None:
        self.assertEqual(
            [c.kind for c in self.plugin.components],
            ["Skill", "Agent", "Agent", "Prompt", "Instruction", "Instruction", "Hook"]
            + ["MCP server"] * 2,
        )
        self.assertEqual(self.by_name["s"].summary, "Does s.")

    def test_whitespace_after_a_packed_fence_is_read_past_and_warned_about(self) -> None:
        write(self.root, "plugins/p/skills/s/SKILL.md", "---\ndescription: Other s.\n--- \n")
        (plugin,) = catalog.read_marketplace(self.root, ["p"])
        self.assertEqual({c.name: c for c in plugin.components}["s"].summary, "Other s.")
        self.assertEqual(
            fence_whitespace_warnings(self.root / "plugins"),
            ["p/skills/s/SKILL.md: whitespace follows a frontmatter fence; read without it"],
        )

    def test_any_other_fence_the_rule_refuses_stops_the_catalogue_naming_the_file(self) -> None:
        write(self.root, "plugins/p/skills/s/SKILL.md", "---\ndescription: Does s.\n")
        with self.assertRaisesRegex(LayoutError, "skills/s/SKILL.md: .*no closing"):
            catalog.read_marketplace(self.root, ["p"])

    def test_a_skill_reaches_every_harness_whose_manifest_reads_its_directory(self) -> None:
        self.assertEqual(set(self.marks("s")), set(catalog.HARNESSES))

    def test_agent_marks_follow_the_copies_written(self) -> None:
        self.assertEqual(
            self.marks("a"),
            {"Claude": "✓", "Copilot": "✓", "Codex": catalog.COPY_BY_HAND, "Pi": "✓"},
        )
        self.assertEqual(self.marks("lone"), {"Claude": "✓"})

    def test_prompt_marks_skip_codex(self) -> None:
        self.assertEqual(set(self.marks("/go")), {"Claude", "Copilot", "Pi"})

    def test_an_instruction_the_hook_names_reaches_claude_through_it(self) -> None:
        self.assertEqual(self.marks("style"), {"Claude": catalog.VIA_HOOK})
        self.assertEqual(self.marks("tf"), {"Copilot": "✓"})
        self.assertIn("`**/*.tf`", self.by_name["tf"].summary)

    def test_hooks_and_servers_follow_the_files_each_harness_reads(self) -> None:
        hook = self.by_name["SessionStart: always.py"]
        self.assertEqual(hook.summary, "Adds the style instructions to each session.")
        self.assertEqual(dict(hook.harnesses), {"Claude": "✓"})
        self.assertEqual(set(self.marks("docs")), {"Claude", "Copilot", "Codex"})
        self.assertEqual(set(self.marks("local")), {"Claude", "Codex"})
        self.assertEqual(self.by_name["local"].summary, "stdio: `run --mcp`")

    def test_the_catalogue_escapes_pipes_and_links_files(self) -> None:
        text = catalog.render_catalog([self.plugin])
        self.assertIn("| [`a`](plugins/p/agents/a.agent.md) | Agent a \\| piped.", text)
        self.assertIn("| [`p`](#p) | 1.0 | 1 | 2 | 1 |", text)

    def test_write_produces_both_files(self) -> None:
        catalog.write(self.root, ["p"])
        llms = (self.root / catalog.LLMS_TXT).read_text(encoding="utf-8")
        self.assertTrue(llms.startswith("# market\n\n> A market.\n"))
        self.assertIn("- [p:s](plugins/p/skills/s/SKILL.md): Does s.", llms)
        self.assertTrue((self.root / catalog.CATALOG).is_file())

    def test_long_descriptions_are_cut_at_a_word(self) -> None:
        summary = catalog.summary_of("word " * 100)
        self.assertLessEqual(len(summary), catalog.SUMMARY_LIMIT)
        self.assertTrue(summary.endswith("…"))


class PackedDeliveryTest(unittest.TestCase):
    """The packer's own decisions: prompts also written as skills (#50's layout) and
    the generated Pi extension's inventory (#47's), read alongside the bundle files."""

    def setUp(self) -> None:
        self.root = marketplace(Path(self.enterContext(tempfile.TemporaryDirectory())))
        b = f"{BUNDLE}/"
        # The prompt also packed as a user-invoked skill; no Copilot commands/ copy.
        (self.root / b / "com.github.copilot/commands/go.md").unlink()
        write(
            self.root,
            b + "skills/go/SKILL.md",
            md("go", "Goes.", "disable-model-invocation: true\n"),
        )
        write(
            self.root,
            b + "skills/go/agents/openai.yaml",
            "policy:\n  allow_implicit_invocation: false\n",
        )
        hook = "python3 x/always.py x/style.instructions.md"
        self.delivery = catalog.PackedDelivery(
            prompt_skills={"go.md": "go"},
            pi_extension={
                "instructions": "Style rules.",
                "mcpServers": {"docs": {}},
                "mcpSourceNames": {"docs": "docs"},
                "hooks": {"SessionStart": [], "PreToolUse": [], "PostToolUse": []},
                "skippedHooks": [
                    {"event": "SessionStart", "command": hook, "reason": "added by the extension"}
                ],
            },
        )

    def read(
        self, delivery: catalog.PackedDelivery | None
    ) -> dict[tuple[str, str], catalog.Component]:
        (plugin,) = catalog.read_marketplace(
            self.root, ["p"], {"p": delivery} if delivery else None
        )
        return {(c.kind, c.name): c for c in plugin.components}

    def test_a_prompt_and_its_generated_skill_are_one_row(self) -> None:
        rows = self.read(self.delivery)
        self.assertNotIn(("Skill", "go"), rows)
        self.assertEqual(set(rows["Prompt", "/go"].harnesses), set(catalog.HARNESSES))

    def test_without_the_mapping_the_generated_skill_shows_as_a_skill(self) -> None:
        rows = self.read(None)
        self.assertIn(("Skill", "go"), rows)
        self.assertEqual(set(rows["Prompt", "/go"].harnesses), {"Claude", "Pi"})

    def test_the_pi_column_follows_the_extension_inventory(self) -> None:
        rows = self.read(self.delivery)
        self.assertEqual(rows["Instruction", "style"].harnesses.get("Pi"), catalog.VIA_EXTENSION)
        self.assertNotIn("Pi", rows["Instruction", "tf"].harnesses)
        self.assertEqual(rows["MCP server", "docs"].harnesses.get("Pi"), "✓")
        self.assertNotIn("Pi", rows["MCP server", "local"].harnesses)
        hook = rows["Hook", "SessionStart: always.py"]
        self.assertNotIn("Pi", hook.harnesses)
        self.assertIn("Not on Pi: added by the extension.", hook.summary)

    def test_a_hook_the_extension_runs_and_a_renamed_server_are_marked(self) -> None:
        hook = "python3 x/always.py x/style.instructions.md"
        delivery = catalog.PackedDelivery(
            pi_extension={
                "mcpServers": {"my_docs": {}},
                "mcpSourceNames": {"my_docs": "my.docs"},
                "hooks": {"SessionStart": [{"command": hook}]},
            }
        )
        servers = json.loads((self.root / BUNDLE / ".mcp.json").read_text(encoding="utf-8"))
        servers["mcpServers"]["my.docs"] = {"url": "https://x.example"}
        (self.root / BUNDLE / ".mcp.json").write_text(json.dumps(servers), encoding="utf-8")
        rows = self.read(delivery)
        self.assertEqual(rows["Hook", "SessionStart: always.py"].harnesses.get("Pi"), "✓")
        self.assertEqual(rows["MCP server", "my.docs"].harnesses.get("Pi"), "as `my_docs`")

    def test_the_pack_derives_the_mapping_and_writes_one_row(self) -> None:
        """What pack_all runs: the mapping from the packed bundle, then the catalogue."""
        delivery = pack_marketplace.packed_delivery(self.root, ["p"])
        self.assertEqual(delivery["p"].prompt_skills, {"go.md": "go"})
        catalog.write(self.root, ["p"], delivery)
        text = (self.root / catalog.CATALOG).read_text(encoding="utf-8")
        self.assertEqual(text.count("`go`"), 0)
        (row,) = [line for line in text.splitlines() if "`/go`" in line]
        self.assertTrue(row.endswith("| ✓ | ✓ | ✓ | ✓ |"), row)

    def test_the_pack_passes_the_pi_extension_data(self) -> None:
        """pack_all's packed_delivery reads the extension each bundle gets, as rendered."""
        delivery = pack_marketplace.packed_delivery(self.root, ["p"])
        extension = delivery["p"].pi_extension or {}
        self.assertEqual(extension.get("mcpSourceNames"), {"docs": "docs", "local": "local"})
        (plugin,) = catalog.read_marketplace(self.root, ["p"], delivery)
        rows = {(c.kind, c.name): c for c in plugin.components}
        self.assertEqual(rows["Hook", "SessionStart: always.py"].harnesses.get("Pi"), "✓")
        self.assertEqual(rows["Instruction", "style"].harnesses.get("Pi"), catalog.VIA_EXTENSION)
        self.assertEqual(rows["MCP server", "local"].harnesses.get("Pi"), "✓")

    def test_the_mapping_uses_the_packers_own_name_for_the_skill(self) -> None:
        """The file stem, as harness_prompts.prompt_skill_name names it, never a `name` key."""
        command = self.root / BUNDLE / "commands/go.md"
        command.write_text(md("other", "Goes."), encoding="utf-8")
        self.assertEqual(pack_marketplace.prompt_skills(self.root / BUNDLE), {"go.md": "go"})

    def test_a_skill_the_pi_package_excludes_gets_no_pi_mark(self) -> None:
        pi = {
            "pi": {
                "skills": ["./plugins/*/skills", f"!{BUNDLE}/skills/s"],
                "prompts": ["./plugins/*/commands/*.md"],
            }
        }
        write(self.root, "package.json", json.dumps(pi))
        rows = self.read(None)
        self.assertNotIn("Pi", rows["Skill", "s"].harnesses)
        self.assertIn("Pi", rows["Skill", "go"].harnesses)
