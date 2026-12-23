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
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from llmctl import pack_marketplace, release
from llmctl.bundle import plan as bundle_plan
from llmctl.core import git as core_git
from llmctl.core import github as core_github
from llmctl.core import workspace
from llmctl.core.errors import WorkspaceError
from llmctl.releases import plan as release_plan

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
        run_git(repo.parent, "init", "-q", "--bare", "-b", "main", origin.name)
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
    ws: Path, marketplace: Path, plans: Sequence[release_plan.Plan], _notes: dict[str, str]
) -> None:
    """What `pack_all` promises, without apm: every package's bundle at its planned
    version or its newest tag, packed when planned or not current, every other bundle removed."""
    wanted = pack_marketplace.version_map(ws, ws, plans)
    planned = {plan.name for plan in plans}
    plugins = marketplace / "plugins"
    keep = {bundle_plan.bundle_dir_name(name) for name in wanted}
    for name, version in wanted.items():
        bundle = bundle_plan.bundle_dir_name(name)
        if name in planned or not bundle_plan.bundle_is_current(plugins, name, version):
            manifest = {"name": name, "version": version}
            write(plugins, f"{bundle}/.claude-plugin/plugin.json", json.dumps(manifest))
    for stale in sorted(plugins.iterdir()) if plugins.is_dir() else []:
        if stale.name not in keep:
            shutil.rmtree(stale)


def refuse_pushes(origin: Path) -> None:
    """Make every push to the bare `origin` fail, while reads still work."""
    hook = write(origin, "hooks/pre-receive", "#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


def allow_pushes(origin: Path) -> None:
    (origin / "hooks/pre-receive").unlink()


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
            raise core_github.ApiError(f"GitHub API returned {status}", status)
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
            mock.patch.object(core_git, "remote_slug", return_value=("o", "r")),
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
            mock.patch.object(core_github, "GitHub", return_value=client),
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
            self.assertEqual(
                release_plan.layout_of(self.ws, tag), release_plan.layout_of(self.market, tag)
            )
        self.assertEqual(
            run_git(self.market, "log", "-1", "--format=%s"),
            f"chore(release): a {this_month(1)}, b {this_month(1)}",
        )
        self.assertTrue((self.market / "plugins/a/.claude-plugin/plugin.json").is_file())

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
        self.assertEqual(core_git.dirty(self.market), [])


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
        plans, _ = release_plan.plan(self.ws, ref="HEAD", fetch=False, log=lambda _: None)
        taken = f"a@{plans[0].next}"
        # Pushed from elsewhere and never fetched here.
        run_git(self.fleet.ws_origin, "tag", taken, "main")
        with self.assertRaisesRegex(WorkspaceError, rf"{taken} \(origin\)"):
            release.refuse_taken_tags(self.ws, plans)

    def test_a_tag_already_here_is_refused(self) -> None:
        plans, _ = release_plan.plan(self.ws, ref="HEAD", fetch=False, log=lambda _: None)
        taken = f"b@{plans[1].next}"
        run_git(self.ws, "tag", taken)
        with self.assertRaisesRegex(WorkspaceError, rf"{taken} \(local\)"):
            release.refuse_taken_tags(self.ws, plans)


class HealingTest(ReleaseCase):
    """A marketplace push that failed after the workspace tags landed, and the run after it."""

    def setUp(self) -> None:
        super().setUp()
        self.first = {f"a@{this_month(1)}", f"b@{this_month(1)}"}

    def fail_the_marketplace_push(self) -> None:
        refuse_pushes(self.fleet.market_origin)
        with self.assertRaises(WorkspaceError):
            self.release()
        allow_pushes(self.fleet.market_origin)

    def fresh_marketplace_clone(self) -> None:
        """What CI checks out: origin's marketplace, without the unpushed commit or tags."""
        shutil.rmtree(self.market)
        run_git(self.market.parent, "clone", "-q", str(self.fleet.market_origin), self.market.name)

    def published(self) -> tuple[str, set[str], set[str]]:
        """The marketplace origin's head, the `name@version` each bundle declares, and its tags.

        A bundle's folder has no version in it, so the version comes from its manifest.
        """
        origin = self.fleet.market_origin
        files = run_git(origin, "ls-tree", "-r", "--name-only", "main").split()
        manifests = [
            f
            for f in files
            if f.startswith("plugins/") and f.endswith("/.claude-plugin/plugin.json")
        ]
        bundles = set()
        for path in manifests:
            manifest = json.loads(run_git(origin, "show", f"main:{path}"))
            bundles.add(f"{manifest['name']}@{manifest['version']}")
        return run_git(origin, "rev-parse", "main"), bundles, Fleet.tags(origin)

    def test_a_failed_marketplace_push_leaves_the_workspace_tags_published(self) -> None:
        self.fail_the_marketplace_push()
        # The workspace half goes first, so the steering repo records the release.
        self.assertEqual(Fleet.tags(self.fleet.ws_origin), self.first)
        self.assertEqual(self.published()[1:], (set(), set()))

    def test_an_unreachable_marketplace_fails_the_run_before_any_push(self) -> None:
        run_git(self.market, "remote", "set-url", "origin", str(self.ws.parent / "gone.git"))
        with self.assertRaises(WorkspaceError):
            self.release()
        self.assertEqual(Fleet.tags(self.fleet.ws_origin), set())

    def test_the_next_run_pushes_what_the_local_clone_still_holds(self) -> None:
        self.fail_the_marketplace_push()
        printed = self.release()
        self.assertIn("nothing to release", printed)
        self.assertIn("[heal] finishing", printed)
        head, bundles, tags = self.published()
        self.assertEqual((bundles, tags), (self.first, self.first))
        self.assertEqual(head, run_git(self.market, "rev-parse", "HEAD"))

    def test_the_next_run_from_a_fresh_clone_packs_tags_and_pushes(self) -> None:
        self.fail_the_marketplace_push()
        self.fresh_marketplace_clone()
        self.release()
        _, bundles, tags = self.published()
        self.assertEqual((bundles, tags), (self.first, self.first))
        origin = self.fleet.market_origin
        for tag in self.first:
            self.assertEqual(
                release_plan.notes_of(origin, tag), release_plan.notes_of(self.ws, tag)
            )
            self.assertEqual(
                release_plan.layout_of(origin, tag), release_plan.layout_of(self.ws, tag)
            )
        self.assertTrue(
            run_git(origin, "log", "-1", "--format=%s", "main").startswith(
                "chore(release): finish "
            )
        )

    def test_a_fully_released_state_does_nothing(self) -> None:
        self.release()
        before = self.published()
        printed = self.release()
        self.assertNotIn("[heal]", printed)
        self.assertEqual(self.pack.call_count, 1)
        self.assertEqual(self.published(), before)

    def test_a_release_cut_before_the_marketplace_was_tagged_is_left_alone(self) -> None:
        self.release()
        for repo in (self.market, self.fleet.market_origin):
            run_git(repo, "tag", "-d", *self.first)
        before = self.published()
        self.release()
        self.assertEqual(self.pack.call_count, 1)
        self.assertEqual(self.published(), before)

    def test_new_commits_after_a_failed_push_release_and_finish(self) -> None:
        self.fail_the_marketplace_push()
        self.fresh_marketplace_clone()
        self.fleet.commit("packages/a/x.md", "feat(a): more")
        self.release()
        _, bundles, tags = self.published()
        # a@.1 is superseded by a@.2 in the same pack, so only b's tag is finished.
        expected = {f"a@{this_month(2)}", f"b@{this_month(1)}"}
        self.assertEqual((bundles, tags), (expected, expected))

    def test_a_new_tag_whose_marketplace_push_failed_is_healed_to_its_version(self) -> None:
        self.release()
        self.fleet.commit("packages/a/x.md", "feat(a): more")
        self.fail_the_marketplace_push()
        self.fresh_marketplace_clone()
        self.release()
        new_a = f"a@{this_month(2)}"
        _, bundles, tags = self.published()
        self.assertEqual(tags, self.first | {new_a})
        self.assertEqual(bundles, {new_a, f"b@{this_month(1)}"})

    def test_a_healing_run_that_fails_can_be_retried(self) -> None:
        self.fail_the_marketplace_push()
        refuse_pushes(self.fleet.market_origin)
        with self.assertRaises(WorkspaceError):
            self.release()
        allow_pushes(self.fleet.market_origin)
        self.release()
        finished = self.published()
        self.assertEqual(finished[1:], (self.first, self.first))
        calls = self.pack.call_count
        self.release()
        self.assertEqual((self.pack.call_count, self.published()), (calls, finished))

    def test_a_failed_workspace_push_is_finished_workspace_first(self) -> None:
        refuse_pushes(self.fleet.ws_origin)
        with self.assertRaises(WorkspaceError):
            self.release()
        self.assertEqual(self.published()[1:], (set(), set()))
        allow_pushes(self.fleet.ws_origin)
        self.release()
        self.assertEqual(Fleet.tags(self.fleet.ws_origin), self.first)
        self.assertEqual(self.published()[2], self.first)

    def test_a_dry_run_reports_and_writes_nothing(self) -> None:
        self.fail_the_marketplace_push()
        self.fresh_marketplace_clone()
        before = self.published()
        printed = self.release(dry_run=True)
        self.assertIn("[dry-run] would finish", printed)
        self.assertEqual(self.published(), before)
        self.assertEqual(core_git.dirty(self.market), [])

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
        client = FakeGitHub(fail={self.a: core_github.FORBIDDEN})
        self.ensure(client)
        self.assertEqual([page["tag"] for page in client.created], [self.b])
        self.assertTrue(any("not permitted" in line and self.a in line for line in self.log))

    def test_any_other_status_fails_after_every_package_was_tried(self) -> None:
        client = FakeGitHub(fail={self.a: 422, self.b: core_github.FORBIDDEN})
        with self.assertRaisesRegex(WorkspaceError, "1 release page") as caught:
            self.ensure(client)
        self.assertIn(self.a, str(caught.exception))
        self.assertNotIn(self.b, str(caught.exception))
        self.assertTrue(any("not permitted" in line and self.b in line for line in self.log))


class UnfinishedTest(unittest.TestCase):
    """A bundle's folder never changes name, so HEAD's manifest says what it holds."""

    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ws, self.market, self.origin = tmp / "ws", tmp / "market", tmp / "origin.git"
        self.ws.mkdir()
        run_git(self.ws, "init", "-q", "-b", "main")
        write(self.ws, "packages/a/apm.yml", "name: a\n")
        self.commit(self.ws)
        run_git(self.ws, "tag", "a@2026.1.1")
        run_git(tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.market.mkdir()
        run_git(self.market, "init", "-q", "-b", "main")
        run_git(self.market, "remote", "add", "origin", str(self.origin))
        self.package = workspace.Package(
            directory="a", worktree_path=self.ws / "packages/a", name="a", manifest={}
        )

    @staticmethod
    def commit(repo: Path) -> None:
        run_git(repo, "add", "-A")
        run_git(
            repo,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            "x",
            "--allow-empty",
        )

    def publish_bundle(self, version: str) -> None:
        write(
            self.market,
            "plugins/a/.claude-plugin/plugin.json",
            json.dumps({"name": "a", "version": version}),
        )
        self.commit(self.market)

    def test_a_bundle_holding_an_older_version_is_unfinished(self) -> None:
        self.publish_bundle("2026.1.0")
        self.assertEqual(release.unfinished(self.ws, self.market, [self.package]), ["a@2026.1.1"])

    def test_a_bundle_holding_the_tagged_version_is_not_unfinished(self) -> None:
        self.publish_bundle("2026.1.1")
        self.assertEqual(release.unfinished(self.ws, self.market, [self.package]), [])

    def test_no_bundle_in_head_is_unfinished(self) -> None:
        self.commit(self.market)
        self.assertEqual(release.committed_version("a", self.market), "")
        self.assertEqual(release.unfinished(self.ws, self.market, [self.package]), ["a@2026.1.1"])


class NoPushPagesTest(ReleaseCase):
    def test_no_push_publishes_no_release_page(self) -> None:
        client = FakeGitHub()
        self.release(client=client, no_push=True)
        self.assertEqual(client.created, [])
        self.assertEqual(len(Fleet.tags(self.ws)), 2)

    def test_no_push_over_a_stranded_release_publishes_no_release_page(self) -> None:
        refuse_pushes(self.fleet.market_origin)
        with self.assertRaises(WorkspaceError):
            self.release()
        allow_pushes(self.fleet.market_origin)

        client = FakeGitHub()
        self.release(client=client, no_push=True)
        self.assertEqual(client.created, [])

    def test_no_push_over_nothing_to_release_publishes_no_release_page(self) -> None:
        self.release()
        client = FakeGitHub()
        printed = self.release(client=client, no_push=True)
        self.assertIn("nothing to release", printed)
        self.assertEqual(client.created, [])
