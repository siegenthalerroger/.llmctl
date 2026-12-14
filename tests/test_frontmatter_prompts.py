"""What the frontmatter gate asks of a prompt."""

from __future__ import annotations

import unittest

from llmctl import check_frontmatter as cf

PATH = "packages/p/.apm/prompts/do-thing.prompt.md"


def check(frontmatter: str) -> tuple[list[str], list[str]]:
    return cf.validate(PATH, "prompt", "---\n" + frontmatter + "---\n\nBody.\n")


class PromptRulesTest(unittest.TestCase):
    def test_a_prompt_needs_no_name(self) -> None:
        self.assertEqual(check('description: "Does the thing. Use when asked."\n'), ([], []))

    def test_a_prompt_with_a_name_is_refused(self) -> None:
        for value in ("do-thing", "other"):
            with self.subTest(value=value):
                errors, _ = check(
                    f'name: "{value}"\ndescription: "Does the thing. Use when asked."\n'
                )
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("carries no `name`", errors[0])

    def test_a_prompt_with_skills_is_refused(self) -> None:
        for value in ("['do-thing']", "[]"):
            with self.subTest(value=value):
                errors, _ = check(
                    f'description: "Does the thing. Use when asked."\nskills: {value}\n'
                )
                self.assertEqual(len(errors), 1, errors)
                self.assertIn("`skills:` is not a prompt key", errors[0])

    def test_a_prompt_still_needs_a_description(self) -> None:
        errors, _ = check('argument-hint: "what"\n')
        self.assertEqual(errors, ["frontmatter is missing a non-empty `description`"])

    def test_the_other_kinds_still_need_a_name(self) -> None:
        text = '---\ndescription: "Does the thing. Use when asked."\n---\n\nBody.\n'
        errors, _ = cf.validate(
            "packages/p/.apm/instructions/x.instructions.md", "instruction", text
        )
        self.assertIn("frontmatter is missing a non-empty `name`", errors)


if __name__ == "__main__":
    unittest.main()
