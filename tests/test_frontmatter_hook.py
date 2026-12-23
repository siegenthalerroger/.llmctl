"""The PostToolUse adapter: which files an event edited, what it answers, and the answer on stdin.

The validation rules themselves are tested elsewhere; this file is about the harness
dialects the hook has to read and write, and what a clean or broken file produces.
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from llmctl import check_frontmatter

from .support import write

SKILL = "packages/p/.apm/skills/alpha/SKILL.md"
CLEAN_SKILL = '---\nname: alpha\ndescription: "Does alpha things."\n---\n\n# Alpha\n\nBody.\n'
MISNAMED_SKILL = '---\nname: beta\ndescription: "Does alpha things."\n---\n\n# Alpha\n\nBody.\n'


class EditedPathsTest(unittest.TestCase):
    def test_claude_code_names_the_file_in_tool_input(self) -> None:
        event = {"tool_input": {"file_path": "/w/packages/p/x.agent.md"}}
        self.assertEqual(
            check_frontmatter.edited_paths(event), (["/w/packages/p/x.agent.md"], False)
        )

    def test_vs_code_names_the_file_as_file_path_and_relative_paths_join_the_cwd(self) -> None:
        event = {"tool_input": {"filePath": "x.agent.md"}, "cwd": "/w"}
        self.assertEqual(check_frontmatter.edited_paths(event), (["/w/x.agent.md"], False))

    def test_copilot_cli_sends_a_json_string_of_args_and_is_native(self) -> None:
        event = {"toolArgs": json.dumps({"path": "a/SKILL.md"}), "cwd": "/repo"}
        self.assertEqual(check_frontmatter.edited_paths(event), (["/repo/a/SKILL.md"], True))

    def test_codex_names_each_file_in_an_apply_patch_body(self) -> None:
        patch = (
            "*** Begin Patch\n*** Update File: a/SKILL.md\n*** Add File: b.prompt.md\n*** End Patch"
        )
        event = {"tool_input": {"command": ["apply_patch", patch]}, "cwd": "/w"}
        self.assertEqual(
            check_frontmatter.edited_paths(event), (["/w/a/SKILL.md", "/w/b.prompt.md"], False)
        )

    def test_args_that_are_not_json_yield_no_path(self) -> None:
        event = {"toolArgs": "not json at all", "cwd": "/w"}
        self.assertEqual(check_frontmatter.edited_paths(event), ([], True))

    def test_args_that_are_not_an_object_yield_no_path(self) -> None:
        self.assertEqual(check_frontmatter.edited_paths({"tool_input": 42}), ([], False))


class HookOutputTest(unittest.TestCase):
    def test_a_claude_style_error_blocks_with_the_reason_in_it(self) -> None:
        answer = check_frontmatter.hook_output(["p/SKILL.md: broken"], [], native_cli=False)
        self.assertEqual(answer["decision"], "block")
        self.assertIn("p/SKILL.md: broken", answer["reason"])

    def test_a_warning_alone_is_added_as_context_without_blocking(self) -> None:
        answer = check_frontmatter.hook_output([], ["p/x.md: long"], native_cli=False)
        self.assertNotIn("decision", answer)
        context = answer["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(context.startswith("[customization-frontmatter] warning: p/x.md: long"))

    def test_the_copilot_cli_gets_only_a_top_level_context_whatever_was_found(self) -> None:
        for errors, warnings in ((["e"], []), ([], ["w"])):
            with self.subTest(errors=errors, warnings=warnings):
                answer = check_frontmatter.hook_output(errors, warnings, native_cli=True)
                self.assertEqual(list(answer), ["additionalContext"])


class RunHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_with_event(self, event: str) -> tuple[int, str]:
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(event)), mock.patch("sys.stdout", out):
            code = check_frontmatter.run_hook(self.root)
        return code, out.getvalue()

    def edit_event(self, rel: str) -> str:
        return json.dumps(
            {"tool_input": {"file_path": str(self.root / rel)}, "cwd": str(self.root)}
        )

    def test_a_file_with_a_frontmatter_error_is_reported_by_its_workspace_path(self) -> None:
        write(self.root, SKILL, MISNAMED_SKILL)
        code, printed = self.run_with_event(self.edit_event(SKILL))

        self.assertEqual(code, 0)
        answer = json.loads(printed)
        self.assertEqual(answer["decision"], "block")
        self.assertIn(
            f"{SKILL}: skill `name` ('beta') must match its parent directory", answer["reason"]
        )

    def test_a_clean_file_produces_no_output(self) -> None:
        write(self.root, SKILL, CLEAN_SKILL)
        self.assertEqual(self.run_with_event(self.edit_event(SKILL)), (0, ""))

    def test_a_file_that_is_not_a_customization_is_ignored(self) -> None:
        write(self.root, "README.md", "no frontmatter here")
        self.assertEqual(self.run_with_event(self.edit_event("README.md")), (0, ""))

    def test_a_payload_that_is_not_json_is_ignored_with_exit_zero(self) -> None:
        self.assertEqual(self.run_with_event("{not json"), (0, ""))


class DisplayPathTest(unittest.TestCase):
    def test_a_file_inside_the_workspace_is_shown_relative_to_it(self) -> None:
        self.assertEqual(check_frontmatter.display_path("/a/b/c/d.md", Path("/a/b")), "c/d.md")

    def test_a_file_outside_the_workspace_is_shown_as_given(self) -> None:
        self.assertEqual(check_frontmatter.display_path("/x/y.md", Path("/a/b")), "/x/y.md")
