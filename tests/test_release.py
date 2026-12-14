"""The release flow end to end, against throwaway local repositories.

Each test builds a workspace and a marketplace clone, each with a bare repository
on disk as its `origin`, so every push and `ls-remote` stays on this machine. Git
runs with an empty global config: a developer's signing setup must not decide
what a fixture does. The pack needs `apm` and the network, so it is replaced by a
stand-in that writes one file per planned bundle; what is under test is the
order around it -- plan, refuse, commit, tag, push, release page -- not the
bundles. The GitHub client is an in-memory stand-in.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from llmctl import github as githublib
from llmctl import release, versions, workspace
from llmctl.workspace import WorkspaceError

from .support import write


def run_git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def this_month(n: int) -> str:
    now = datetime.now(UTC)
    return f"{now.year}.{now.month}.{n}"


class Fleet:
    """A workspace with packages `a` and `b`, a marketplace clone, and a bare origin for each."""

    def __init__(self, root: Path) -> None:
        self.ws = root / "ws"
        self.market = root / "market"
        self.ws_origin = root / "ws-origin.git"
        self.market_origin = root / "market-origin.git"
        write(self.ws, "apm.marketplace.yml", "name: m\n")
        for name in ("a", "b"):
            write(self.ws, f"packages/{name}/apm.yml", f"name: {name}\nversion: 0.0.0\n")
        self._init(self.ws, self.ws_origin, "feat: start")
        write(self.market, "README.md", "generated\n")
        self._init(self.market, self.market_origin, "chore: start")

    @staticmethod
    def _init(repo: Path, origin: Path, subject: str) -> None:
        run_git(repo, "init", "-q", "-b", "main")
        run_git(repo, "add", "-A")
        run_git(repo, "commit", "-q", "-m", subject)
        run_git(repo.parent, "init", "-q", "--bare", origin.name)
        run_git(repo, "remote", "add", "origin", str(origin))
        run_git(repo, "push", "-q", "origin", "main")

    def commit(self, rel: str, subject: str) -> None:
        write(self.ws, rel, subject + "\n")
        run_git(self.ws, "add", "-A")
        run_git(self.ws, "commit", "-q", "-m", subject)

    @staticmethod
    def tags(repo: Path) -> set[str]:
        return set(run_git(repo, "tag", "--list").split())


def fake_pack(
    _ws: Path, marketplace: Path, plans: Sequence[versions.Plan], _notes: dict[str, str]
) -> None:
    """One file per planned bundle, where the real pack would write the bundle."""
    for plan in plans:
        write(marketplace, f"plugins/{plan.name}-{plan.next}/bundle", plan.next)


class FakeGitHub:
    """Release pages in memory; `fail` maps a tag to the status creating its page fails with."""

    def __init__(self, pages: Sequence[str] = (), fail: dict[str, int] | None = None) -> None:
        self.pages: dict[str, dict] = {tag: {"tag_name": tag} for tag in pages}
        self.fail = dict(fail or {})
        self.created: list[dict] = []

    def release_for_tag(self, _owner: str, _repo: str, tag: str) -> dict | None:
        return self.pages.get(tag)

    def create_release(self, owner: str, repo: str, **fields: str) -> dict:
        status = self.fail.get(fields["tag"])
        if status:
            raise githublib.ApiError(f"GitHub API returned {status}", status)
        self.created.append(fields)
        self.pages[fields["tag"]] = fields
        return {"html_url": f"https://github.com/{owner}/{repo}/releases/tag/{fields['tag']}"}

    def pulls_for_commit(self, *_args: object) -> list[dict]:
        return []


class ReleaseCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = {
            "GIT_CONFIG_GLOBAL": str(write(root, "gitconfig", "")),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        pack = mock.patch.object(release, "pack", side_effect=fake_pack)
        self.pack = pack.start()
        self.addCleanup(pack.stop)
        for patcher in (
            mock.patch.dict(os.environ, env),
            # The origins are paths on disk, which name no GitHub repository.
            mock.patch.object(workspace, "remote_slug", return_value=("o", "r")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.fleet = Fleet(root)
        self.ws, self.market = self.fleet.ws, self.fleet.market

    def release(
        self,
        *,
        client: FakeGitHub | None = None,
        no_push: bool = False,
        allow_dirty: bool = False,
        dry_run: bool = False,
    ) -> str:
        """Run a release, with a token only when there is a `client`; return what it printed."""
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            mock.patch.object(githublib, "GitHub", return_value=client),
        ):
            release.release(
                self.ws,
                self.market,
                [],
                False,
                None,
                dry_run=dry_run,
                no_push=no_push,
                allow_dirty=allow_dirty,
                token="t" if client else "",
            )
        return out.getvalue()


class PlanAndTagTest(ReleaseCase):
    def test_a_first_release_tags_every_package_in_both_repos(self) -> None:
        self.release(no_push=True)
        expected = {f"a@{this_month(1)}", f"b@{this_month(1)}"}
        self.assertEqual(Fleet.tags(self.ws), expected)
        self.assertEqual(Fleet.tags(self.market), expected)
        head = run_git(self.ws, "rev-parse", "HEAD")
        for tag in expected:
            self.assertEqual(run_git(self.ws, "cat-file", "-t", tag), "tag")
            self.assertEqual(release.commit_of(self.ws, tag), head)
            self.assertEqual(versions.layout_of(self.ws, tag), versions.layout_of(self.market, tag))
        self.assertEqual(
            run_git(self.market, "log", "-1", "--format=%s"),
            f"chore(release): a {this_month(1)}, b {this_month(1)}",
        )
        self.assertTrue((self.market / f"plugins/a-{this_month(1)}/bundle").is_file())

    def test_no_push_leaves_both_origins_untouched(self) -> None:
        self.release(no_push=True)
        self.assertEqual(Fleet.tags(self.fleet.ws_origin), set())
        self.assertEqual(Fleet.tags(self.fleet.market_origin), set())
        self.assertEqual(
            run_git(self.fleet.market_origin, "log", "-1", "--format=%s", "main"), "chore: start"
        )

    def test_a_push_publishes_the_tags_and_the_marketplace_commit(self) -> None:
        self.release()
        expected = {f"a@{this_month(1)}", f"b@{this_month(1)}"}
        self.assertEqual(Fleet.tags(self.fleet.ws_origin), expected)
        self.assertEqual(Fleet.tags(self.fleet.market_origin), expected)
        self.assertEqual(
            run_git(self.fleet.market_origin, "rev-parse", "main"),
            run_git(self.market, "rev-parse", "HEAD"),
        )

    def test_the_next_release_takes_only_the_package_that_changed(self) -> None:
        self.release()
        self.fleet.commit("packages/a/x.md", "feat(a): more")
        self.release()
        self.assertEqual(
            Fleet.tags(self.fleet.ws_origin),
            {f"a@{this_month(1)}", f"a@{this_month(2)}", f"b@{this_month(1)}"},
        )
        planned = self.pack.call_args.args[2]
        self.assertEqual([(p.name, p.previous) for p in planned], [("a", f"a@{this_month(1)}")])

    def test_nothing_changed_releases_nothing(self) -> None:
        self.release()
        printed = self.release()
        self.assertIn("nothing to release", printed)
        self.assertEqual(self.pack.call_count, 1)

    def test_a_dry_run_writes_nothing(self) -> None:
        self.release(dry_run=True)
        self.pack.assert_not_called()
        self.assertEqual(Fleet.tags(self.ws), set())
        self.assertEqual(workspace.dirty(self.market), [])


class RefusalTest(ReleaseCase):
    def test_a_dirty_marketplace_is_refused_before_anything_is_written(self) -> None:
        write(self.market, "stray.txt", "half-finished edit")
        with self.assertRaisesRegex(WorkspaceError, "--allow-dirty"):
            self.release(no_push=True)
        self.pack.assert_not_called()
        self.assertEqual(Fleet.tags(self.ws), set())

    def test_allow_dirty_sweeps_the_tree_into_the_release_commit(self) -> None:
        write(self.market, "stray.txt", "meant to ship")
        self.release(no_push=True, allow_dirty=True)
        files = run_git(self.market, "show", "--name-only", "--format=", "HEAD").split()
        self.assertIn("stray.txt", files)

    def test_a_tag_already_on_origin_is_refused(self) -> None:
        plans, _ = versions.plan(self.ws, ref="HEAD", fetch=False, log=lambda _: None)
        taken = f"a@{plans[0].next}"
        # Pushed from elsewhere and never fetched here.
        run_git(self.fleet.ws_origin, "tag", taken, "main")
        with self.assertRaisesRegex(WorkspaceError, rf"{taken} \(origin\)"):
            release.refuse_taken_tags(self.ws, plans)

    def test_a_tag_already_here_is_refused(self) -> None:
        plans, _ = versions.plan(self.ws, ref="HEAD", fetch=False, log=lambda _: None)
        taken = f"b@{plans[1].next}"
        run_git(self.ws, "tag", taken)
        with self.assertRaisesRegex(WorkspaceError, rf"{taken} \(local\)"):
            release.refuse_taken_tags(self.ws, plans)


class HealingTest(ReleaseCase):
    def test_a_failed_marketplace_push_leaves_the_workspace_tags_published(self) -> None:
        run_git(self.market, "remote", "set-url", "origin", str(self.fleet.ws.parent / "gone.git"))
        with self.assertRaises(WorkspaceError):
            self.release()
        # The workspace half goes first, so the steering repo records the release.
        self.assertEqual(
            Fleet.tags(self.fleet.ws_origin), {f"a@{this_month(1)}", f"b@{this_month(1)}"}
        )

    # Bug: release.py's module docstring says a marketplace push that dies after the
    # tags landed "heals itself, because the next run re-packs any version whose
    # bundle is missing". With no new commits the next run plans nothing and returns
    # before packing or pushing the marketplace, so the bundles wait for the next
    # release that packs something.
    @unittest.expectedFailure
    def test_a_failed_marketplace_push_is_healed_by_the_next_run(self) -> None:
        run_git(self.market, "remote", "set-url", "origin", str(self.fleet.ws.parent / "gone.git"))
        with self.assertRaises(WorkspaceError):
            self.release()
        run_git(self.market, "remote", "set-url", "origin", str(self.fleet.market_origin))
        self.release()
        published = run_git(self.fleet.market_origin, "ls-tree", "-r", "--name-only", "main")
        self.assertIn(f"plugins/a-{this_month(1)}/bundle", published.split())

    def test_a_missing_release_page_is_created_by_the_next_run(self) -> None:
        tag = f"a@{this_month(1)}"
        broken = FakeGitHub(fail={tag: 502})
        with self.assertRaisesRegex(WorkspaceError, "re-run to finish the job"):
            self.release(client=broken)
        self.assertIn(tag, Fleet.tags(self.fleet.ws_origin))
        self.assertEqual([page["tag"] for page in broken.created], [f"b@{this_month(1)}"])

        healed = FakeGitHub(pages=[f"b@{this_month(1)}"])
        printed = self.release(client=healed)
        self.assertIn("nothing to release", printed)
        self.assertEqual([page["tag"] for page in healed.created], [tag])
        page = healed.created[0]
        # A commit SHA: a tag name here is the 422 that hid for a whole release.
        self.assertEqual(page["target"], run_git(self.ws, "rev-parse", "HEAD"))
        self.assertEqual(page["name"], f"a {this_month(1)}")
        self.assertIn("Commits in `packages/a`", page["body"])


class EnsureReleasesTest(ReleaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.release(no_push=True)
        self.a, self.b = (f"{name}@{this_month(1)}" for name in ("a", "b"))
        self.log: list[str] = []

    def ensure(self, client: FakeGitHub, prepared: dict[str, str] | None = None) -> None:
        release.ensure_releases(
            self.ws,
            workspace.packages(self.ws, ref="HEAD"),
            client,  # type: ignore[arg-type]  # the stand-in answers the two calls made
            prepared=prepared,
            log=self.log.append,
        )

    def test_a_page_that_exists_is_left_alone(self) -> None:
        client = FakeGitHub(pages=[self.a, self.b])
        self.ensure(client)
        self.assertEqual(client.created, [])

    def test_prepared_notes_are_used_as_given(self) -> None:
        client = FakeGitHub(pages=[self.b])
        self.ensure(client, prepared={self.a: "prepared body\n"})
        self.assertEqual([page["body"] for page in client.created], ["prepared body\n"])

    def test_a_package_with_no_tag_is_skipped(self) -> None:
        run_git(self.ws, "tag", "-d", self.b)
        client = FakeGitHub(pages=[self.a])
        self.ensure(client)
        self.assertEqual(client.created, [])

    def test_a_403_is_reported_and_the_run_carries_on(self) -> None:
        client = FakeGitHub(fail={self.a: githublib.FORBIDDEN})
        self.ensure(client)
        self.assertEqual([page["tag"] for page in client.created], [self.b])
        self.assertTrue(any("not permitted" in line and self.a in line for line in self.log))

    def test_any_other_status_fails_after_every_package_was_tried(self) -> None:
        client = FakeGitHub(fail={self.a: 422, self.b: githublib.FORBIDDEN})
        with self.assertRaisesRegex(WorkspaceError, "1 release page") as caught:
            self.ensure(client)
        self.assertIn(self.a, str(caught.exception))
        self.assertNotIn(self.b, str(caught.exception))
        self.assertTrue(any("not permitted" in line and self.b in line for line in self.log))


if __name__ == "__main__":
    unittest.main()
