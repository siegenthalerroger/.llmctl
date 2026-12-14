"""An upstream's identity change since its pin is reported before its diff is read."""

from __future__ import annotations

import unittest

from llmctl import update

PINNED_AT = "2026-06-01T10:00:00Z"


def repository(full_name: str = "Owner/Repo", **extra: object) -> dict:
    return {
        "full_name": full_name,
        "archived": False,
        "created_at": "2024-01-01T00:00:00Z",
        **extra,
    }


class IdentityTest(unittest.TestCase):
    def test_unchanged_upstream_reports_nothing(self) -> None:
        self.assertEqual(update.identity_findings("owner/repo", repository(), PINNED_AT), [])

    def test_transfer_or_rename(self) -> None:
        findings = update.identity_findings("owner/repo", repository("someone/repo"), PINNED_AT)
        self.assertEqual(len(findings), 1)
        self.assertIn("transferred or renamed", findings[0])

    def test_archive(self) -> None:
        findings = update.identity_findings("owner/repo", repository(archived=True), PINNED_AT)
        self.assertEqual(findings, ["Owner/Repo is archived."])

    def test_reregistered_name(self) -> None:
        recreated = repository(created_at="2026-09-01T00:00:00Z")
        findings = update.identity_findings("owner/repo", recreated, PINNED_AT)
        self.assertIn("registered again", findings[0])

    def test_missing_fields_report_nothing(self) -> None:
        self.assertEqual(update.identity_findings("owner/repo", {}, ""), [])


class ShowIdentityTest(unittest.TestCase):
    def test_reads_the_pin_date_from_the_compare_payload(self) -> None:
        class Client:
            def repository(self, *_args: str) -> dict:
                return repository(created_at="2026-09-01T00:00:00Z")

        compared = {"base_commit": {"commit": {"committer": {"date": PINNED_AT}}}}
        lines: list[str] = []
        update.show_identity(Client(), "owner", "repo", compared, lines.append)  # type: ignore[arg-type]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("    !! identity:"))


if __name__ == "__main__":
    unittest.main()
