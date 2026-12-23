"""Relative body links in prompts and agents that would break once deployed."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check_frontmatter

FRONTMATTER = '---\ndescription: "Does the thing. Use when asked."\n---\n\n'


class BodyLinkRulesTest(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        for rel in (
            "apm.yml",
            "CONTRIBUTING.md",
            "packages/p/apm.yml",
            "packages/p/.apm/skills/s/SKILL.md",
            "packages/p/.apm/skills/s/references/r.md",
            "packages/q/.apm/skills/t/SKILL.md",
            ".apm/skills/u/SKILL.md",
        ):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text("x\n", encoding="utf-8")
        self.prompt = self.root / "packages/p/.apm/prompts/do-thing.prompt.md"

    def errors(self, body: str, path: Path | None = None) -> list[str]:
        return check_frontmatter.body_link_rules(path or self.prompt, FRONTMATTER + body)

    def test_links_into_a_package_pass(self) -> None:
        body = (
            "Load [s](../skills/s/SKILL.md), [r](../skills/s/references/r.md#part), "
            "[t](../../../q/.apm/skills/t/SKILL.md) and [d]: ../skills/s/SKILL.md\n"
        )
        self.assertEqual(self.errors(body), [])

    def test_a_link_to_a_repository_file_is_refused(self) -> None:
        # The 2026-09-24 regression: setup-mcp linked the repository's apm.yml.
        errors = self.errors("Edit [apm.yml](../../../../apm.yml).\n")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("`../../../../apm.yml`", errors[0])
        self.assertIn("outside `packages/*/.apm/`", errors[0])
        self.assertIn("by URL", errors[0])

    def test_a_package_file_outside_apm_is_refused(self) -> None:
        errors = self.errors("See [m](../../apm.yml).\n")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("outside `packages/*/.apm/`", errors[0])

    def test_a_missing_target_is_refused(self) -> None:
        errors = self.errors("Load [x](../skills/missing/SKILL.md).\n[y]: ../nope.md\n")
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(all("does not exist" in e for e in errors), errors)

    def test_urls_anchors_and_code_are_ignored(self) -> None:
        body = (
            "[u](https://example.com/a.md) [h](#top) [abs](/etc/hosts)\n"
            "`[c](../../../../apm.yml)`\n"
            "```\n[f](../../../../CONTRIBUTING.md)\n```\n"
        )
        self.assertEqual(self.errors(body), [])

    def test_frontmatter_is_not_body(self) -> None:
        text = '---\ndescription: "See [x](../../../../apm.yml)."\n---\n\nBody.\n'
        self.assertEqual(check_frontmatter.body_link_rules(self.prompt, text), [])

    def test_the_root_package_may_link_its_own_apm_and_the_packages(self) -> None:
        agent = self.root / ".apm/agents/a.agent.md"
        body = "[u](../skills/u/SKILL.md) [s](../../packages/p/.apm/skills/s/SKILL.md)\n"
        self.assertEqual(self.errors(body, agent), [])
        errors = self.errors("[c](../../CONTRIBUTING.md)\n", agent)
        self.assertEqual(len(errors), 1, errors)

    def test_a_file_outside_a_package_layout_is_not_checked(self) -> None:
        loose = self.root / "elsewhere/x.prompt.md"
        self.assertEqual(self.errors("[m](missing.md)\n", loose), [])

    def test_validate_applies_it_to_prompts_and_agents_only(self) -> None:
        text = FRONTMATTER + "See [c](../../../../CONTRIBUTING.md).\n"
        errors, _ = check_frontmatter.validate(self.prompt, "prompt", text)
        self.assertTrue(any("CONTRIBUTING.md" in e for e in errors), errors)
        skill = self.root / "packages/p/.apm/skills/s/SKILL.md"
        errors, _ = check_frontmatter.validate(skill, "skill", "---\nname: s\n" + text[4:])
        self.assertFalse(any("body link" in e for e in errors), errors)
