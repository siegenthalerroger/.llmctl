"""CATALOG.md and llms.txt: read from the packed bundles, harness marks from what was emitted."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl import catalog

from .support import write

BUNDLE = "plugins/p-1.0"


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
                {"hooks": [{"command": "python3 x/always.py x/style.instructions.md"}]}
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
        (self.plugin,) = catalog.read_marketplace(self.root, ["p-1.0"])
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
        self.assertIn("| [`a`](plugins/p-1.0/agents/a.agent.md) | Agent a \\| piped.", text)
        self.assertIn("| [`p`](#p) | 1.0 | 1 | 2 | 1 |", text)

    def test_write_produces_both_files(self) -> None:
        catalog.write(self.root, ["p-1.0"])
        llms = (self.root / catalog.LLMS_TXT).read_text(encoding="utf-8")
        self.assertTrue(llms.startswith("# market\n\n> A market.\n"))
        self.assertIn("- [p:s](plugins/p-1.0/skills/s/SKILL.md): Does s.", llms)
        self.assertTrue((self.root / catalog.CATALOG).is_file())

    def test_long_descriptions_are_cut_at_a_word(self) -> None:
        summary = catalog.summary_of("word " * 100)
        self.assertLessEqual(len(summary), catalog.SUMMARY_LIMIT)
        self.assertTrue(summary.endswith("…"))


if __name__ == "__main__":
    unittest.main()
