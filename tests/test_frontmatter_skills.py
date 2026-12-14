"""What the frontmatter gate asks of a skill's `compatibility`."""

from __future__ import annotations

import unittest

from llmctl import check_frontmatter as cf

PATH = "packages/p/.apm/skills/do-thing/SKILL.md"


def check(compatibility: str | None) -> list[str]:
    extra = "" if compatibility is None else f'compatibility: "{compatibility}"\n'
    text = (
        '---\nname: do-thing\ndescription: "Does the thing. Use when asked."\n'
        + extra
        + "---\n\nBody.\n"
    )
    return cf.validate(PATH, "skill", text)[0]


class CompatibilityTest(unittest.TestCase):
    def test_absent_and_within_limit_pass(self) -> None:
        self.assertEqual(check(None), [])
        self.assertEqual(check("x" * 500), [])

    def test_over_500_characters_is_refused(self) -> None:
        errors = check("x" * 501)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("`compatibility` is 501 characters", errors[0])

    def test_empty_is_refused(self) -> None:
        errors = check("")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("`compatibility` is empty", errors[0])

    def test_other_kinds_are_not_checked(self) -> None:
        text = (
            '---\nname: x\ndescription: "Does the thing. Use when asked."\n'
            f'compatibility: "{"x" * 501}"\n---\n\nBody.\n'
        )
        path = "packages/p/.apm/instructions/x.instructions.md"
        self.assertEqual(cf.validate(path, "instruction", text)[0], [])


if __name__ == "__main__":
    unittest.main()
