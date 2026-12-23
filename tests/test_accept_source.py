"""`llmctl-accept-source` records a reviewed revision on the named files, or nothing at all."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx
import typer
from typer.testing import CliRunner, Result

from llmctl import accept_source
from llmctl.core import provenance as core_provenance

from .support import SKILLS, block, frontmatter, write

GUIDE = "https://github.com/OWNER/REPO/blob/main/docs/guide.md"
PAGE = "https://example.com/docs"
SHA = "0123456789abcdef0123456789abcdef01234567"
MOMENT = "2026-01-02T03:04:05Z"

FIRST = f"{SKILLS}/SKILL.md"
SECOND = f"{SKILLS}/references/second.md"


class AcceptSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def declare(
        self, rel: str, *entries: str | dict[str, str], key: str = core_provenance.ADAPTED
    ) -> Path:
        return write(self.repo, rel, frontmatter(block(key, *entries)))

    def run_command(self, *files: str, url: str = GUIDE, revision: str = SHA) -> Result:
        app = typer.Typer()
        app.command()(accept_source.main)
        args = ["--repo", str(self.repo), "--url", url, "--revision", revision]
        for file in files:
            args += ["--file", file]
        with mock.patch.object(httpx.Client, "send", side_effect=AssertionError("request made")):
            return CliRunner().invoke(app, args)

    def pinned(self, path: Path) -> list[str | None]:
        entries = core_provenance.parse(path).entries
        return [e.tracking.pin.revision if e.tracking else None for e in entries]

    def assert_refused(self, result: Result, *paths: Path, saying: str) -> None:
        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn(saying, result.stderr)
        for path in paths:
            self.assertNotIn("tracking", path.read_text(encoding="utf-8"))

    def test_only_the_named_files_change_and_a_second_run_is_already_current(self) -> None:
        named = self.declare(FIRST, GUIDE, PAGE)
        also_named = self.declare(SECOND, GUIDE, key=core_provenance.BINDING)
        other = self.declare("packages/p/.apm/skills/t/SKILL.md", GUIDE)
        untouched = other.read_bytes()

        result = self.run_command(FIRST, str(also_named))

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.stdout, f"{FIRST}: recorded {SHA}\n{also_named}: recorded {SHA}\n")
        self.assertEqual(self.pinned(named), [SHA, None])
        self.assertEqual(self.pinned(also_named), [SHA])
        self.assertEqual(other.read_bytes(), untouched)
        written = named.read_bytes()

        again = self.run_command(FIRST)

        self.assertEqual(again.stdout, f"{FIRST}: already current\n")
        self.assertEqual(named.read_bytes(), written)

    def test_a_web_revision_is_a_utc_time(self) -> None:
        path = self.declare(FIRST, PAGE)
        refused = self.run_command(FIRST, url=PAGE, revision=SHA)
        self.assert_refused(refused, path, saying="not a UTC time")
        self.assertEqual(self.run_command(FIRST, url=PAGE, revision=MOMENT).exit_code, 0)
        self.assertEqual(self.pinned(path), [MOMENT])

    def test_a_git_revision_is_a_full_commit_sha(self) -> None:
        path = self.declare(FIRST, GUIDE)
        for revision in (MOMENT, SHA[:7], "latest", ""):
            with self.subTest(revision=revision):
                result = self.run_command(FIRST, revision=revision)
                self.assert_refused(result, path, saying="not 40 lowercase hex digits")

    def test_one_refused_file_stops_every_write(self) -> None:
        good = self.declare(FIRST, GUIDE)
        other = self.declare(SECOND, PAGE)
        result = self.run_command(FIRST, SECOND)
        self.assert_refused(result, good, other, saying=f"{SECOND}: {GUIDE} is not declared")

    def test_a_repeated_url_is_ambiguous(self) -> None:
        path = self.declare(FIRST, GUIDE, GUIDE)
        result = self.run_command(FIRST)
        self.assert_refused(result, path, saying=f"{FIRST}: {GUIDE} is declared 2 times")

    def test_a_url_under_both_keys_is_ambiguous(self) -> None:
        both = f"{block(core_provenance.ADAPTED, GUIDE)}\n{block(core_provenance.BINDING, GUIDE)}"
        path = write(self.repo, FIRST, frontmatter(both))
        self.assert_refused(self.run_command(FIRST), path, saying="declared 2 times")

    def test_a_source_of_unknown_type_takes_no_pin(self) -> None:
        body = (
            f'    adaptedFrom:\n      - url: "{PAGE}"\n        tracking:\n          type: unknown'
        )
        path = write(self.repo, FIRST, frontmatter(body))
        before = path.read_bytes()
        result = self.run_command(FIRST, url=PAGE, revision=MOMENT)
        self.assertEqual(result.exit_code, 1)
        self.assertIn("takes no pin", result.stderr)
        self.assertEqual(path.read_bytes(), before)

    def test_a_missing_file_is_a_refusal(self) -> None:
        path = self.declare(FIRST, GUIDE)
        self.assert_refused(self.run_command(FIRST, SECOND), path, saying=SECOND)


if __name__ == "__main__":
    unittest.main()
