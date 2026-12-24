"""What `llmctl-check-updates` reports: a verdict per declaration, taken from the recorded pin."""

from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from unittest import mock

import httpx
import typer
from typer.testing import CliRunner, Result

from llmctl import check_updates
from llmctl.core.tracking import Pin
from llmctl.sources.base import Observation, Provider, Source

from .support import (
    NEW_SHA,
    OLD_SHA,
    SKILLS,
    FakeUpstream,
    commit,
    commit_all,
    frontmatter,
    nest,
    write,
)
from .test_sources_fit import PagedProvider

REPO_URL = "https://github.com/o/r/blob/main"
PAGES = "https://example.com"
DECLARING = f"{SKILLS}/SKILL.md"
SECOND = f"{SKILLS}/references/second.md"

ROW_FIELDS = {
    "file",
    "kind",
    "source",
    "took",
    "license",
    "fidelity",
    "type",
    "status",
    "recommendation",
    "reason",
    "accepted",
    "current",
    "change_url",
    "commits",
    "warning",
}


def entry(url: str, *, revision: str | None = None, type_: str | None = None) -> str:
    lines = [f'- url: "{url}"']
    tracking = [f'    {k}: "{v}"' for k, v in (("type", type_), ("revision", revision)) if v]
    if tracking:
        lines += ["  tracking:", *tracking]
    return "\n".join(lines)


def declaring(key: str, *entries: str) -> str:
    return frontmatter(nest(key, "\n".join(entries)), name="s")


def pin(revision: str) -> dict:
    return {"revision": revision, "attachmentVersions": {}}


class AuditCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.upstream = FakeUpstream()

    def declare(self, rel: str, *entries: str, key: str = "adaptedFrom") -> Path:
        return write(self.root, rel, declaring(key, *entries))

    def audit(self, kind: str = "adaptedFrom", *, details: bool = False) -> list[check_updates.Row]:
        declarations = check_updates.source_declarations(self.root, kind)
        return check_updates.audit_all(declarations, self.upstream.providers(), details=details)

    def run_command(self, *args: str) -> Result:
        @contextlib.contextmanager
        def providers(_token: str, *, max_changes: int) -> Iterator[Mapping[str, Provider]]:
            yield self.upstream.providers(max_changes=max_changes)

        app = typer.Typer()
        app.command()(check_updates.main)
        with mock.patch.object(check_updates, "network_providers", providers):
            return CliRunner().invoke(app, ["--repo", str(self.root), "--github-token", "t", *args])


class LocalHistoryTest(AuditCase):
    def commit_a_typo_fix(self, path: Path) -> None:
        path.write_text(path.read_text(encoding="utf-8") + "A typo, fixed.\n", encoding="utf-8")
        commit(self.root, "fix a typo", when="2027-01-01T00:00:00+00:00")

    def assert_typo_fix_changes_no_row(self, source: str, expected_status: str) -> None:
        path = self.declare(DECLARING, source)
        commit_all(self.root, "2025-01-01T00:00:00+00:00")
        before = self.audit()
        self.assertEqual([r["status"] for r in before], [expected_status])
        self.commit_a_typo_fix(path)
        self.assertEqual(self.audit(), before)

    def test_a_commit_to_the_declaring_file_leaves_update_available_unchanged(self) -> None:
        self.assert_typo_fix_changes_no_row(
            entry(f"{REPO_URL}/a.md", revision=OLD_SHA), "update_available"
        )

    def test_an_unpinned_source_stays_unpinned_however_recent_the_local_commit(self) -> None:
        self.assert_typo_fix_changes_no_row(entry(f"{REPO_URL}/a.md"), "unpinned")


class ObservationCacheTest(AuditCase):
    def requests_for(self, *revisions: str) -> int:
        for number, revision in enumerate(revisions):
            self.declare(
                f"{SKILLS}/references/{number}.md",
                entry(f"{REPO_URL}/a.md", revision=revision),
            )
        self.upstream.requests.clear()
        self.assertEqual(len(self.audit()), len(revisions))
        return len(self.upstream.requests)

    def test_one_url_and_pin_declared_twice_is_requested_once(self) -> None:
        once = self.requests_for(OLD_SHA)
        self.assertEqual(self.requests_for(OLD_SHA, OLD_SHA), once)

    def test_a_spelled_out_and_an_inferred_type_are_requested_once(self) -> None:
        once = self.requests_for(OLD_SHA)
        self.declare(
            f"{SKILLS}/references/1.md",
            entry(f"{REPO_URL}/a.md", revision=OLD_SHA, type_="git"),
        )
        self.upstream.requests.clear()
        self.assertEqual([r["type"] for r in self.audit()], ["git", "git"])
        self.assertEqual(len(self.upstream.requests), once)

    def test_different_accepted_pins_are_observed_separately(self) -> None:
        once = self.requests_for(OLD_SHA)
        self.assertEqual(self.requests_for(OLD_SHA, NEW_SHA), 2 * once)

    def test_a_shared_observation_still_carries_each_files_own_attribution(self) -> None:
        self.declare(DECLARING, entry(f"{REPO_URL}/a.md", revision=OLD_SHA))
        self.declare(SECOND, entry(f"{REPO_URL}/a.md", revision=OLD_SHA) + '\n  took: "Tiers."')
        self.assertEqual(
            [(r["file"], r["took"]) for r in self.audit()],
            [(DECLARING, ""), (SECOND, "Tiers.")],
        )


class StatusTest(AuditCase):
    SOURCES = (
        entry(f"{REPO_URL}/same.md", revision=NEW_SHA),
        entry(f"{REPO_URL}/moved.md", revision=OLD_SHA),
        entry(f"{REPO_URL}/new.md"),
        entry(f"{PAGES}/gone"),
        entry(f"{PAGES}/busy"),
        entry(f"{PAGES}/page"),
        entry(f"{PAGES}/book", type_="unknown"),
    )

    def test_each_status_and_its_recommendation_in_both_modes(self) -> None:
        for flags, key, assess in (
            ((), "adaptedFrom", "review_and_merge_from_upstream"),
            (("--specs",), "authoritativeSpec", "assess_all_normative_content"),
        ):
            with self.subTest(key=key):
                self.declare(DECLARING, *self.SOURCES, key=key)
                result = self.run_command("--json", *flags)
                self.assertEqual(result.exit_code, 0, result.output)
                output = json.loads(result.stdout)
                self.assertEqual(
                    [(r["status"], r["recommendation"]) for r in output["results"]],
                    [
                        ("up_to_date", "none"),
                        ("update_available", assess),
                        ("unpinned", f"bootstrap_{assess}"),
                        ("source_missing", "repoint_or_drop_provenance"),
                        ("fetch_failed", "check_source_url"),
                        ("not_trackable", "none_source_reports_no_revision"),
                        ("not_trackable", "none_source_has_no_revision_history"),
                    ],
                )
                self.assertEqual(
                    output["summary"],
                    {
                        "files": 1,
                        "upstreams": 7,
                        "up_to_date": 1,
                        "update_available": 1,
                        "unpinned": 1,
                        "source_missing": 1,
                        "not_trackable": 2,
                        "failed": 1,
                        "warnings": 0,
                    },
                )

    def test_the_json_envelope_and_each_row_have_exactly_these_keys(self) -> None:
        self.declare(DECLARING, *self.SOURCES)
        output = json.loads(self.run_command("--json").stdout)
        self.assertEqual(
            set(output),
            {
                "generated_at",
                "repo",
                "mode",
                "include",
                "exclude",
                "auth",
                "summary",
                "results",
            },
        )
        for row in output["results"]:
            self.assertEqual(set(row), ROW_FIELDS)

    def test_a_moved_git_source_names_both_pins_the_compare_link_and_commits(self) -> None:
        self.declare(DECLARING, entry(f"{REPO_URL}/moved.md", revision=OLD_SHA))
        (row,) = self.audit(details=True)
        self.assertEqual(row["type"], "git")
        self.assertEqual(row["accepted"], pin(OLD_SHA))
        self.assertEqual(row["current"], pin(NEW_SHA))
        self.assertEqual(row["change_url"], f"https://github.com/o/r/compare/{OLD_SHA}..{NEW_SHA}")
        self.assertEqual([c["sha"] for c in row["commits"]], [NEW_SHA])

    def test_an_unpinned_row_has_no_accepted_pin(self) -> None:
        self.declare(DECLARING, entry(f"{REPO_URL}/new.md"))
        (row,) = self.audit()
        self.assertIsNone(row["accepted"])
        self.assertEqual(row["current"], pin(NEW_SHA))

    def test_an_adapted_web_page_is_probed_like_any_web_source(self) -> None:
        self.declare(DECLARING, entry(f"{PAGES}/page"))
        (row,) = self.audit()
        self.assertEqual((row["type"], row["status"]), ("web", "not_trackable"))
        self.assertEqual(row["reason"], "web_page_reports_no_stable_revision")
        self.assertIsNone(row["current"])
        self.assertEqual(row["change_url"], "")
        self.assertEqual(len(self.upstream.requests), 1)

    def test_a_pinned_web_declaration_is_an_invalid_declaration_and_not_requested(self) -> None:
        self.declare(DECLARING, entry(f"{PAGES}/page", revision="2026-01-02T03:04:05Z"))
        (row,) = self.audit()
        self.assertEqual(
            (row["status"], row["recommendation"]),
            ("not_trackable", "fix_provenance_declaration"),
        )
        self.assertTrue(row["reason"].startswith("invalid_declaration: "), row["reason"])
        self.assertIn("takes no pin", row["reason"])
        self.assertEqual(self.upstream.requests, [])

    def test_a_source_of_unknown_type_is_not_requested(self) -> None:
        self.declare(DECLARING, entry(f"{PAGES}/book", type_="unknown"))
        (row,) = self.audit()
        self.assertEqual((row["type"], row["status"]), ("unknown", "not_trackable"))
        self.assertIsNone(row["current"])
        self.assertEqual(self.upstream.requests, [])

    def test_a_declaration_the_provenance_gate_rejects_is_a_row_and_not_requested(self) -> None:
        self.declare(
            DECLARING,
            entry(f"{PAGES}/a", type_="paged"),
            entry(f"{PAGES}/b", type_="git", revision=OLD_SHA),
            entry(f"{REPO_URL}/c.md", revision="abc"),
        )
        rows = self.audit()
        self.assertEqual(
            [(r["status"], r["recommendation"]) for r in rows],
            [("not_trackable", "fix_provenance_declaration")] * 3,
        )
        self.assertIn("unknown type `paged`", rows[0]["reason"])
        self.assertIn("40 lowercase hex", rows[2]["reason"])
        self.assertEqual(self.upstream.requests, [])


class UnreadableGitHubUrlTest(AuditCase):
    URLS = (
        "https://github.com/o/r/issues/1",
        "https://github.com/o/r/releases/tag/v1",
        "https://github.com/o/r/wiki/Page",
        "https://github.com/o/r/discussions/2",
    )

    def test_declared_unknown_it_is_listed_and_not_requested(self) -> None:
        self.declare(DECLARING, *(entry(url, type_="unknown") for url in self.URLS))
        self.assertEqual(
            [(r["type"], r["status"], r["reason"], r["recommendation"]) for r in self.audit()],
            [
                (
                    "unknown",
                    "not_trackable",
                    "type_has_no_provider",
                    "none_source_has_no_revision_history",
                )
            ]
            * len(self.URLS),
        )
        self.assertEqual(self.upstream.requests, [])

    def test_a_repository_tree_or_blob_url_declared_unknown_is_a_broken_declaration(self) -> None:
        urls = (
            "https://github.com/o/r",
            "https://github.com/o/r/tree/main/docs",
            f"{REPO_URL}/a.md",
        )
        self.declare(DECLARING, *(entry(url, type_="unknown") for url in urls))
        rows = self.audit()
        self.assertEqual(
            [r["recommendation"] for r in rows], ["fix_provenance_declaration"] * len(urls)
        )
        self.assertEqual(self.upstream.requests, [])


class WarningTest(AuditCase):
    DEAD = f"https://github.com/o/r/blob/{OLD_SHA}/gone.md"

    def setUp(self) -> None:
        super().setUp()
        self.upstream.missing = {"gone.md"}

    def test_a_dead_commit_url_is_up_to_date_with_a_warning_probed_once(self) -> None:
        self.declare(DECLARING, entry(self.DEAD))
        self.declare(SECOND, entry(self.DEAD))
        rows = self.audit()
        self.assertEqual(
            [(r["status"], r["reason"], r["recommendation"], r["warning"]) for r in rows],
            [
                (
                    "up_to_date",
                    "url_names_a_commit",
                    "none",
                    "source_does_not_answer: not_found",
                )
            ]
            * 2,
        )
        self.assertEqual(len(self.upstream.requests), 1)

    def test_the_text_report_marks_the_row_and_counts_it(self) -> None:
        self.declare(DECLARING, entry(self.DEAD), entry(f"{REPO_URL}/new.md"))
        result = self.run_command()
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Warnings: 1", result.stdout)
        warned, clean = [line for line in result.stdout.splitlines() if line.startswith("[")]
        self.assertIn("| WARNING: source_does_not_answer: not_found |", warned)
        self.assertNotIn("WARNING", clean)

    def test_the_json_summary_counts_the_rows_with_a_warning(self) -> None:
        self.declare(DECLARING, entry(self.DEAD))
        output = json.loads(self.run_command("--json").stdout)
        self.assertEqual(output["summary"]["warnings"], 1)

    def test_a_broken_declaration_row_has_an_empty_warning(self) -> None:
        self.declare(DECLARING, entry(f"{PAGES}/a", type_="paged"))
        (row,) = self.audit()
        self.assertEqual(row["warning"], "")


class CommandTest(AuditCase):
    def test_the_text_report_counts_unpinned_sources_apart_from_failures(self) -> None:
        self.declare(DECLARING, entry(f"{REPO_URL}/new.md"))
        result = self.run_command()
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Unpinned: 1", result.stdout)
        self.assertIn("Failed: 0", result.stdout)

    def test_the_local_commit_flag_no_longer_exists(self) -> None:
        self.declare(DECLARING, entry(f"{REPO_URL}/new.md"))
        result = self.run_command("--allow-no-local-commit")
        self.assertEqual(result.exit_code, 2, result.output)
        self.assertIn("No such option", result.stderr)


class CommandOptionsTest(AuditCase):
    def results(self, *args: str) -> list[check_updates.Row]:
        result = self.run_command("--json", *args)
        self.assertEqual(result.exit_code, 0, result.output)
        return json.loads(result.stdout)["results"]

    def setUp(self) -> None:
        super().setUp()
        self.declare(DECLARING, entry(f"{REPO_URL}/a.md"))
        self.declare(SECOND, entry(f"{REPO_URL}/b.md"))

    def test_commits_are_listed_only_with_change_details(self) -> None:
        self.assertEqual([r["commits"] for r in self.results()], [[], []])
        listed = [len(r["commits"]) for r in self.results("--change-details")]
        self.assertEqual(listed, [2, 2])

    def test_include_and_exclude_narrow_the_files(self) -> None:
        self.assertEqual([r["file"] for r in self.results("--include", "second")], [SECOND])
        self.assertEqual([r["file"] for r in self.results("--exclude", "second")], [DECLARING])

    def test_max_change_commits_caps_the_list_over_the_real_clients(self) -> None:
        def send(_transport: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
            return self.upstream(request)

        app = typer.Typer()
        app.command()(check_updates.main)
        args = ["--repo", str(self.root), "--github-token", "t", "--json", "--change-details"]
        with mock.patch.object(httpx.HTTPTransport, "handle_request", send):
            for cap in (1, 2):
                with self.subTest(cap=cap):
                    result = CliRunner().invoke(app, [*args, "--max-change-commits", str(cap)])
                    self.assertEqual(result.exit_code, 0, result.output)
                    rows = json.loads(result.stdout)["results"]
                    self.assertEqual([len(r["commits"]) for r in rows], [cap, cap])


class RowPayloadTest(AuditCase):
    def rows_from(self, provider: Provider, *entries: str) -> list[check_updates.Row]:
        self.declare(DECLARING, *entries)
        declarations = check_updates.source_declarations(self.root, "adaptedFrom")
        return check_updates.audit_all(declarations, {"paged": provider}, details=True)

    def test_attachment_versions_are_in_the_accepted_and_current_pins(self) -> None:
        source = (
            f'- url: "{PAGES}/p"\n  tracking:\n    type: paged\n    revision: "95"\n'
            '    attachmentVersions: {"7": 3}'
        )
        current = Pin(revision="95", attachment_versions={"7": 4})
        (row,) = self.rows_from(PagedProvider(current), source)
        self.assertEqual(row["accepted"], {"revision": "95", "attachmentVersions": {"7": 3}})
        self.assertEqual(row["current"], {"revision": "95", "attachmentVersions": {"7": 4}})

    def test_a_failure_listing_changes_is_in_the_commits(self) -> None:
        class Unlisted(PagedProvider):
            def observe(self, source: Source, *, details: bool) -> Observation:
                seen = super().observe(source, details=details)
                return replace(seen, changes_error="listing failed")

        (row,) = self.rows_from(Unlisted(Pin(revision="96")), entry(f"{PAGES}/p", type_="paged"))
        self.assertEqual(row["commits"], [{"error": "listing failed"}])


class NoSourcesMessageTest(unittest.TestCase):
    def test_a_bare_run_names_only_the_mode(self) -> None:
        self.assertEqual(
            check_updates.no_sources_message("adaptedFrom", "", []),
            "no adaptedFrom sources found.\n",
        )

    def test_an_include_pattern_is_named_in_the_message(self) -> None:
        self.assertEqual(
            check_updates.no_sources_message("authoritativeSpec", "skills/*", []),
            "no authoritativeSpec sources found for --include 'skills/*'.\n",
        )

    def test_every_exclude_pattern_is_named_after_the_include(self) -> None:
        self.assertEqual(
            check_updates.no_sources_message("adaptedFrom", "skills/*", ["a", "b"]),
            "no adaptedFrom sources found for --include 'skills/*' after --exclude 'a' "
            "after --exclude 'b'.\n",
        )
