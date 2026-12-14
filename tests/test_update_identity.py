"""An upstream's identity change since its pin is reported before its diff is read."""

from __future__ import annotations

import unittest

from llmctl import github as githublib
from llmctl import update

PINNED_AT = "2026-06-01T10:00:00Z"


def repository(full_name: str = "Owner/Repo", **extra: object) -> dict:
    return {
        "full_name": full_name,
        "archived": False,
        "created_at": "2024-01-01T00:00:00Z",
        **extra,
    }


def compared(date: str = PINNED_AT) -> dict:
    return {"base_commit": {"commit": {"committer": {"date": date}}}, "commits": [], "files": []}


class Client:
    """A stand-in GitHub: a repository, an optional old commit, an optional compare."""

    def __init__(self, repo: dict, *, commit_date: str = "", compare: dict | None = None) -> None:
        self.repo = repo
        self.commit_date = commit_date
        self.compare_payload = compare

    def repository(self, *_args: str) -> dict:
        return self.repo

    def get(self, endpoint: str, **_kwargs: object) -> dict | None:
        if "/commits/" in endpoint and self.commit_date:
            return {"commit": {"committer": {"date": self.commit_date}}}
        return None

    def compare(self, *_args: str) -> dict:
        if self.compare_payload is None:
            raise githublib.ApiError("GitHub API returned 404 for compare", 404)
        return self.compare_payload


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

    def test_history_older_than_the_repository_is_evidence_not_a_verdict(self) -> None:
        recreated = repository(created_at="2026-09-01T00:00:00Z")
        (finding,) = update.identity_findings("owner/repo", recreated, PINNED_AT)
        self.assertIn("history is older than the repository", finding)
        self.assertNotIn("deleted", finding)

    def test_without_a_pin_date_the_date_check_says_it_is_unavailable(self) -> None:
        findings = update.identity_findings("owner/repo", repository(archived=True), "")
        self.assertEqual(len(findings), 2)
        self.assertIn("creation-date check unavailable", findings[1])


class ShowDiffTest(unittest.TestCase):
    def run_diff(self, client: Client) -> list[str]:
        move = update.Moved("baseline", ("owner/repo", ""), "a" * 40, "b" * 40, "head")
        lines: list[str] = []
        update.show_diff(client, move, 10, lines.append)  # type: ignore[arg-type]
        return [line for line in lines if "identity" in line or "could not compare" in line]

    def test_reads_the_pin_date_from_the_compare_payload(self) -> None:
        client = Client(repository(created_at="2026-09-01T00:00:00Z"), compare=compared())
        (line,) = self.run_diff(client)
        self.assertTrue(line.startswith("    !! identity:"))

    def test_identity_is_checked_when_the_compare_fails(self) -> None:
        client = Client(repository("someone/repo", archived=True), compare=None)
        lines = self.run_diff(client)
        self.assertTrue(any("transferred or renamed" in line for line in lines))
        self.assertTrue(any("archived" in line for line in lines))
        self.assertTrue(any("creation-date check unavailable" in line for line in lines))
        self.assertTrue(any("could not compare" in line for line in lines))

    def test_falls_back_to_the_old_commit_for_its_date(self) -> None:
        client = Client(
            repository(created_at="2026-09-01T00:00:00Z"), commit_date=PINNED_AT, compare=None
        )
        lines = self.run_diff(client)
        self.assertTrue(any("history is older" in line for line in lines))
        self.assertFalse(any("unavailable" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
