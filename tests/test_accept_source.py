"""`llmctl-accept-source` records a reviewed revision on the named files, or nothing at all."""

from __future__ import annotations

import os
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

import httpx
import typer
from typer.testing import CliRunner, Result

from llmctl import accept_source
from llmctl.core import provenance as core_provenance
from llmctl.core.tracking import Pin

from .support import SKILLS, block, frontmatter, write
from .test_sources_fit import PagedProvider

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

    def test_a_web_source_takes_no_pin(self) -> None:
        path = self.declare(FIRST, PAGE)
        before = path.read_bytes()
        for revision in (MOMENT, SHA):
            with self.subTest(revision=revision):
                result = self.run_command(FIRST, url=PAGE, revision=revision)
                self.assert_refused(result, path, saying="a web source takes no pin")
                self.assertEqual(path.read_bytes(), before)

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

    def test_a_file_only_the_writer_refuses_stops_every_write(self) -> None:
        refused_by_the_writer = {
            "unknown field": f'    adaptedFrom:\n      - url: "{GUIDE}"\n        licence: MIT',
            "flow-style list": f'    adaptedFrom: ["{GUIDE}"]',
        }
        for name, body in refused_by_the_writer.items():
            with self.subTest(name):
                first = self.declare(FIRST, GUIDE)
                second = write(self.repo, SECOND, frontmatter(body))
                before = (first.read_bytes(), second.read_bytes())

                result = self.run_command(FIRST, SECOND)

                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIn(SECOND, result.stderr)
                self.assertEqual((first.read_bytes(), second.read_bytes()), before)

    def writing(self, store: Callable[[Callable[..., None], Path, bytes], None]) -> mock._patch:
        """Put `store` in place of the per-file write, handing it the real one."""
        real = accept_source._write_bytes
        return mock.patch.object(
            accept_source, "_write_bytes", lambda path, data: store(real, path, data)
        )

    def failing_on_second(self, *, partial: bool) -> mock._patch:
        failed: list[Path] = []

        def store(real: Callable[..., None], path: Path, data: bytes) -> None:
            if path.name == "second.md" and not failed:
                failed.append(path)
                if partial:
                    real(path, data[: len(data) // 2])
                raise PermissionError("denied")
            real(path, data)

        return self.writing(store)

    def test_a_failed_write_restores_every_file_and_names_the_failure(self) -> None:
        for partial in (False, True):
            with self.subTest(partial=partial):
                first = self.declare(FIRST, GUIDE)
                second = self.declare(SECOND, GUIDE)
                before = (first.read_bytes(), second.read_bytes())

                with self.failing_on_second(partial=partial):
                    result = self.run_command(FIRST, SECOND)

                self.assertEqual(result.exit_code, 1, result.output)
                self.assertIsInstance(result.exception, SystemExit)
                self.assertIn(f"{SECOND}: denied", result.stderr)
                self.assertNotIn("not restored", result.stderr)
                self.assertEqual((first.read_bytes(), second.read_bytes()), before)

    def test_a_file_that_cannot_be_restored_is_named(self) -> None:
        first = self.declare(FIRST, GUIDE)
        self.declare(SECOND, GUIDE)
        stored: list[Path] = []

        def store(real: Callable[..., None], path: Path, data: bytes) -> None:
            if stored:
                raise PermissionError("locked")
            stored.append(path)
            real(path, data)

        with self.writing(store):
            result = self.run_command(FIRST, SECOND)

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn(f"not restored, still changed: {first.resolve()}", result.stderr)

    def changing_after_first_write(self, path: Path, content: bytes) -> mock._patch:
        stored: list[Path] = []

        def store(real: Callable[..., None], target: Path, data: bytes) -> None:
            real(target, data)
            if not stored:
                path.write_bytes(content)
            stored.append(target)

        return self.writing(store)

    def test_a_later_file_changed_after_validation_restores_the_earlier_one(self) -> None:
        url = "https://github.com/example/repo"
        a = self.declare("a.md", url)
        b = self.declare("b.md", url)
        original = a.read_bytes()
        edited = original.replace(b"example/repo", b"changed/repo")

        with (
            self.changing_after_first_write(b, edited),
            self.assertRaisesRegex(accept_source.Refusal, "b.md: changed since"),
        ):
            accept_source.accept(self.repo, ["a.md", "b.md"], url, "a" * 40)

        self.assertEqual((a.read_bytes(), b.read_bytes()), (original, edited))

    def test_a_first_file_changed_after_validation_stops_every_write(self) -> None:
        first = self.declare(FIRST, GUIDE)
        second = self.declare(SECOND, GUIDE)
        before = second.read_bytes()
        edited = first.read_bytes() + b"edited\n"
        real_plan = accept_source._plan

        def plan_then_edit(*args: object) -> accept_source.PlannedEdit:
            planned = real_plan(*args)  # type: ignore[arg-type]
            if planned.file == SECOND:
                first.write_bytes(edited)
            return planned

        with (
            mock.patch.object(accept_source, "_plan", plan_then_edit),
            mock.patch.object(accept_source, "_write_bytes") as store,
        ):
            result = self.run_command(FIRST, SECOND)

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn(f"{FIRST}: changed since it was validated", result.stderr)
        store.assert_not_called()
        self.assertEqual((first.read_bytes(), second.read_bytes()), (edited, before))

    def test_two_earlier_writes_are_restored_when_a_third_file_changed(self) -> None:
        third_name = f"{SKILLS}/references/third.md"
        paths = [self.declare(name, GUIDE) for name in (FIRST, SECOND, third_name)]
        original = paths[0].read_bytes()
        edited = original + b"edited\n"

        with self.changing_after_first_write(paths[2], edited):
            result = self.run_command(FIRST, SECOND, third_name)

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn(f"{third_name}: changed since it was validated", result.stderr)
        self.assertEqual([p.read_bytes() for p in paths], [original, original, edited])

    def test_an_edit_made_over_a_written_file_is_reported_and_kept(self) -> None:
        first = self.declare(FIRST, GUIDE)
        second = self.declare(SECOND, GUIDE)
        before = second.read_bytes()
        edited = first.read_bytes() + b"edited\n"

        def store(real: Callable[..., None], path: Path, data: bytes) -> None:
            if path.name == "second.md":
                first.write_bytes(edited)
                raise PermissionError("denied")
            real(path, data)

        with self.writing(store):
            result = self.run_command(FIRST, SECOND)

        self.assertEqual(result.exit_code, 1, result.output)
        self.assertIn(f"not restored, changed by something else: {first.resolve()}", result.stderr)
        self.assertEqual((first.read_bytes(), second.read_bytes()), (edited, before))

    def test_a_file_named_twice_is_written_once(self) -> None:
        path = self.declare(FIRST, GUIDE)
        result = self.run_command(FIRST, str(path))
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.stdout, f"{FIRST}: recorded {SHA}\n{path}: already current\n")
        self.assertEqual(self.pinned(path), [SHA])

    def test_crlf_line_endings_survive(self) -> None:
        path = self.declare(FIRST, GUIDE)
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        result = self.run_command(FIRST)
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(self.pinned(path), [SHA])
        self.assertEqual(path.read_bytes().count(b"\n"), path.read_bytes().count(b"\r\n"))

    def test_a_file_outside_the_repo_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as elsewhere:
            outside = write(
                Path(elsewhere), "out.md", frontmatter(block(core_provenance.ADAPTED, GUIDE))
            )
            inside = self.declare(FIRST, GUIDE)
            relative = os.path.relpath(outside, self.repo)
            for file in (relative, str(outside)):
                with self.subTest(file=file):
                    result = self.run_command(FIRST, file)
                    self.assert_refused(result, inside, outside, saying=f"{file}: is outside")

    def test_accepting_a_revision_keeps_the_recorded_attachment_versions(self) -> None:
        body = (
            f'    adaptedFrom:\n      - url: "{PAGE}"\n        tracking:\n'
            '          type: paged\n          revision: "95"\n'
            '          attachmentVersions: {"64749645": 3}'
        )
        path = write(self.repo, FIRST, frontmatter(body))
        paged = {"paged": PagedProvider(Pin())}

        with mock.patch.object(accept_source, "offline_providers", return_value=paged):
            result = self.run_command(FIRST, url=PAGE, revision="96")

        self.assertEqual(result.exit_code, 0, result.output)
        (entry,) = core_provenance.parse(path).entries
        self.assertEqual(
            entry.tracking.pin, Pin(revision="96", attachment_versions={"64749645": 3})
        )

    def test_a_missing_file_is_a_refusal(self) -> None:
        path = self.declare(FIRST, GUIDE)
        self.assert_refused(self.run_command(FIRST, SECOND), path, saying=SECOND)


if __name__ == "__main__":
    unittest.main()
