"""The references gate: what a package's steering may name from another package."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl.bundle import fixups as bundle_fixups
from llmctl.core.errors import LayoutError
from llmctl.gates import references as gates_references
from llmctl.pack import run as pack_run

from .support import write

CORE_SKILL = "---\nname: research\ndescription: R.\n---\n\nBody.\n"
CORE_AGENT = "---\nname: Code Reviewer\ndescription: Reviews.\n---\n\nReview.\n"


def skill(body: str, soft: list[str] | None = None) -> str:
    meta = f"metadata:\n  softReferences: {json.dumps(soft)}\n" if soft else ""
    return f"---\nname: trip\ndescription: T.\n{meta}---\n\n{body}\n"


class ReferencesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "packages/core/apm.yml", "name: core\n")
        write(self.root, "packages/core/.apm/skills/research/SKILL.md", CORE_SKILL)
        write(self.root, "packages/core/.apm/agents/code-reviewer.agent.md", CORE_AGENT)

    def domain(self, body: str, *, depends: bool = False, soft: list[str] | None = None) -> None:
        manifest = "name: domain\n" + ("pluginDependencies: [core]\n" if depends else "")
        write(self.root, "packages/domain/apm.yml", manifest)
        write(self.root, "packages/domain/.apm/skills/trip/SKILL.md", skill(body, soft))

    def errors(self) -> list[tuple[str, str]]:
        return gates_references.check(self.root).errors

    def test_a_fence_the_rule_refuses_is_an_error_naming_the_file(self) -> None:
        write(self.root, "packages/core/.apm/agents/broken.agent.md", "---\nname: Broken\n--- \n")
        with self.assertRaisesRegex(LayoutError, "broken.agent.md: .*whitespace follows"):
            gates_references.check(self.root)

    def test_every_form_of_reference_is_found(self) -> None:
        owned = gates_references.owned_by(self.root / "packages/core", None)
        for text, name in (
            ("Load the `research` skill.", "research"),
            ("See [r](../../../core/skills/research/SKILL.md).", "research"),
            ("Dispatch the *Code Reviewer* agent.", "code-reviewer"),
            ("Hand it to the Code Reviewer subagent.", "code-reviewer"),
            ("The `code-reviewer` agent checks it.", "code-reviewer"),
        ):
            with self.subTest(text):
                self.assertEqual(gates_references.references_in(text, owned), {name})

    def test_a_mention_that_names_no_skill_or_agent_is_not_a_reference(self) -> None:
        owned = gates_references.owned_by(self.root / "packages/core", None)
        for text in ("Do some research first.", "A code reviewer would object.", "`research`"):
            with self.subTest(text):
                self.assertEqual(gates_references.references_in(text, owned), set())

    def test_an_undeclared_reference_fails(self) -> None:
        self.domain("Load the `research` skill.")
        ((path, message),) = self.errors()
        self.assertEqual(path, "packages/domain/.apm/skills/trip/SKILL.md")
        self.assertIn("'research', which only core carries", message)

    def test_a_declared_dependency_resolves_it(self) -> None:
        self.domain("Load the `research` skill, then the *Code Reviewer* agent.", depends=True)
        self.assertEqual(self.errors(), [])

    def test_a_soft_reference_is_allowed(self) -> None:
        self.domain("If available, dispatch the *Code Reviewer* agent.", soft=["code-reviewer"])
        self.assertEqual(self.errors(), [])

    def test_a_reference_page_inherits_its_skills_soft_references(self) -> None:
        self.domain("Body.", soft=["research"])
        write(
            self.root,
            "packages/domain/.apm/skills/trip/references/more.md",
            "Where available, use the `research` skill.\n",
        )
        self.assertEqual(self.errors(), [])

    def test_an_upstream_skill_counts_as_the_package_that_deploys_it(self) -> None:
        lock = {
            "dependencies": [
                {"deployed_files": [".claude/skills/tdd", ".claude/skills/tdd/SKILL.md"]}
            ]
        }
        write(self.root, "packages/core/apm.lock.yaml", json.dumps(lock))
        self.domain("Use the `tdd` skill.")
        ((_, message),) = self.errors()
        self.assertIn("'tdd', which only core carries", message)

    def test_a_name_the_package_carries_itself_resolves_there(self) -> None:
        write(self.root, "packages/domain/apm.yml", "name: domain\n")
        write(self.root, "packages/domain/.apm/skills/research/SKILL.md", CORE_SKILL)
        write(
            self.root,
            "packages/domain/.apm/skills/trip/SKILL.md",
            skill("Load the `research` skill."),
        )
        self.assertEqual(self.errors(), [])

    def test_every_unreachable_owner_is_named(self) -> None:
        write(self.root, "packages/other/apm.yml", "name: other\n")
        write(self.root, "packages/other/.apm/skills/research/SKILL.md", CORE_SKILL)
        self.domain("Load the `research` skill.")
        ((_, message),) = self.errors()
        self.assertIn("'research', which only core or other carries", message)

    def test_a_cross_marketplace_dependency_is_refused(self) -> None:
        write(
            self.root,
            "packages/domain/apm.yml",
            "name: domain\npluginDependencies: [llmctl-baseline@llmctl-marketplace]\n",
        )
        ((path, message),) = self.errors()
        self.assertEqual(path, "packages/domain/apm.yml")
        self.assertIn("another marketplace, which is not supported", message)

    def test_a_dependency_outside_the_workspace_fails(self) -> None:
        write(self.root, "packages/domain/apm.yml", "name: domain\npluginDependencies: [nowhere]\n")
        ((path, message),) = self.errors()
        self.assertEqual(path, "packages/domain/apm.yml")
        self.assertIn("'nowhere' is not a package in this workspace", message)


class PluginDependenciesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, ".claude-plugin/plugin.json", json.dumps({"name": "domain"}))

    def manifest(self) -> dict:
        return json.loads((self.root / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))

    def test_declared_plugins_become_claude_dependencies(self) -> None:
        bundle_fixups.apply_plugin_dependencies(self.root, ["llmctl-baseline"])
        self.assertEqual(self.manifest()["dependencies"], ["llmctl-baseline"])

    def test_a_cross_marketplace_dependency_stops_the_pack(self) -> None:
        with self.assertRaisesRegex(pack_run.PackError, "allowCrossMarketplaceDependenciesOn"):
            bundle_fixups.apply_plugin_dependencies(
                self.root, ["llmctl-baseline@llmctl-marketplace"]
            )
        self.assertNotIn("dependencies", self.manifest())

    def test_no_dependencies_leaves_the_manifest_alone(self) -> None:
        bundle_fixups.apply_plugin_dependencies(self.root, [])
        self.assertNotIn("dependencies", self.manifest())
