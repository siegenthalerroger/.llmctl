"""Publish each package at the calendar version its commits earn it.

A release writes nothing to the workspace: the version is stamped into a scratch
export at pack time, and the record of it is the annotated `<name>@<version>` tag
plus the GitHub release beside it. The marketplace is the opposite case -- it is
generated output entirely, so it is committed and pushed directly.

Order matters at the end. The workspace tags go first: bundles published for a
release the steering repo never recorded are the worse failure, and a marketplace
push that dies after the tags landed is finished by the next run, planned or not:
it finds each package's newest tag the marketplace's origin lacks, packs whatever
bundle is missing, tags the marketplace and pushes both halves again. See
CONTRIBUTING.md#releasing.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import typer

from . import pack_marketplace
from .bundle import plan as bundle_plan
from .bundle.manifest import CLAUDE_MANIFEST, PLUGINS_DIR
from .core import cli_options, workspace
from .core import git as core_git
from .core import github as core_github
from .core.cli_options import Log
from .core.errors import LlmctlError, WorkspaceError
from .core.workspace import Package
from .pack import export as pack_export
from .pack import run as pack_run
from .releases import changelog
from .releases import notes as release_notes
from .releases import plan as release_plan


def refuse_dirty(marketplace: Path, allowed: bool, show: int = 12) -> None:
    """Refuse to sweep a dirty marketplace tree into the release commit.

    The release stages it with `git add -A`, so anything already sitting there
    rides along and is pushed under the new version. A CI checkout is clean and
    this never fires; a working checkout is where a half-finished edit gets
    published. The workspace needs no such check: it is never committed, and the
    plan and the pack read every input from HEAD.
    """
    soiled = core_git.dirty(marketplace)
    if not soiled:
        return
    listing = "\n".join(f"    {line}" for line in soiled[:show])
    if len(soiled) > show:
        listing += f"\n    ... and {len(soiled) - show} more"
    if allowed:
        print(
            f"[dirty] marketplace: {len(soiled)} uncommitted path(s) will be swept "
            f"into the release commit\n{listing}"
        )
        return
    raise WorkspaceError(
        f"the marketplace tree at {marketplace} has {len(soiled)} uncommitted "
        f"path(s):\n{listing}\nA release runs `git add -A` there, so all of it would "
        f"be committed and pushed under the new version. Commit, stash or discard it "
        f"first -- or pass --allow-dirty if sweeping it in is the intent."
    )


def refuse_taken_tags(ws: Path, plans: Sequence[release_plan.Plan]) -> None:
    """A tag that exists is a release that happened; re-cutting it would publish
    different bundles under a version somebody already has."""
    taken = []
    for plan in plans:
        tag = f"{plan.name}@{plan.next}"
        if core_git.git(["tag", "--list", tag], ws):
            taken.append(f"{tag} (local)")
        elif core_git.git(["ls-remote", "--tags", "origin", f"refs/tags/{tag}"], ws, check=False):
            taken.append(f"{tag} (origin)")
    if taken:
        raise WorkspaceError("already released: {}".format(", ".join(taken)))


def unfinished(ws: Path, marketplace: Path, packages: Sequence[Package]) -> list[str]:
    """The newest tag of each package whose marketplace half never reached origin.

    A release pushes the workspace tags, then the marketplace with the same tags,
    so a run that died in between leaves a tag the marketplace's origin does not
    carry. Origin is asked rather than the clone, because a local re-run still
    holds the unpushed commit and its tags; failing to ask fails the run, since
    an unreachable origin would otherwise read as nothing published.

    A tag origin lacks still counts as published when the clone's HEAD holds its
    bundle at the tag's version and the clone has no such tag either: that is a
    release cut before the marketplace was tagged, and re-pushing it would make a
    healthy marketplace look unfinished on every run.
    """
    listing = core_git.git(["ls-remote", "--tags", "--refs", "origin"], marketplace)
    published = {line.rpartition("refs/tags/")[2] for line in listing.splitlines()}
    found = []
    for package in packages:
        tag = release_plan.last_tag(ws, package.name)
        if not tag or tag in published:
            continue
        tagged = bool(core_git.git(["tag", "--list", tag], marketplace))
        if tagged or committed_version(package.name, marketplace) != release_plan.version_of(tag):
            found.append(tag)
    return found


def committed_version(name: str, marketplace: Path) -> str:
    """The version HEAD's bundle of `name` declares; "" when HEAD holds no bundle for it."""
    bundle = bundle_plan.bundle_dir_name(name)
    manifest = core_git.git(
        ["show", f"HEAD:{PLUGINS_DIR}/{bundle}/{CLAUDE_MANIFEST.as_posix()}"],
        marketplace,
        check=False,
    )
    if not manifest:
        return ""
    return str(json.loads(manifest).get("version", ""))


def commit_of(ws: Path, tag: str) -> str:
    """The commit a tag points at.

    `target_commitish` takes a branch or a commit SHA. Handing it the tag name
    is what made every `POST /releases` fail validation, silently, for as long
    as the calendar pipeline has existed.
    """
    return core_git.git(["rev-list", "-n", "1", tag], ws)


def ensure_releases(
    ws: Path,
    packages: Sequence[Package],
    client: core_github.GitHub,
    prepared: dict[str, str] | None = None,
    log: Log = print,
) -> None:
    """Give every package's newest tag a release page, if it has none.

    Publishing is two steps -- push the tag, then create the release -- so they
    can end up out of step when the second fails or is rate-limited. Asking for
    the page rather than assuming it is what lets the next run finish the job,
    instead of reporting nothing to release and leaving a tag with no notes.

    A 403 is reported and the run carries on; anything else raises.

    The two say different things. A 403 is standing: this token may not create
    releases on this repository, and no re-run changes that -- .llmctl-private
    refuses `POST /releases` while holding `Contents: write`, so the tags and
    bundles it published are the whole release it is allowed to make. Failing
    every run over a permission that is not ours to grant would leave that
    workspace permanently red with nothing to fix.

    Every other status is the request being wrong, which is ours. The 422 that
    hid here for a whole release -- a tag name sent where a commitish belongs --
    is exactly that, so it still fails the run.
    """
    owner, repo = core_git.remote_slug(ws)
    prepared = prepared or {}
    pulls: dict = {}
    failures, refused = [], []
    for package in packages:
        tag = release_plan.last_tag(ws, package.name)
        if not tag:
            continue
        try:
            if client.release_for_tag(owner, repo, tag):
                continue
            version = release_plan.version_of(tag)
            body = prepared.get(tag)
            if body is None:
                body = release_notes.build(
                    release_notes.tag_plan(ws, package, tag),
                    owner,
                    repo,
                    client=client,
                    cache=pulls,
                )
            created = client.create_release(
                owner,
                repo,
                tag=tag,
                name=f"{package.name} {version}",
                body=body,
                target=commit_of(ws, tag),
            )
            log("[note] {}".format(created.get("html_url", tag)))
        except core_github.ApiError as exc:
            (refused if exc.status == core_github.FORBIDDEN else failures).append(f"{tag}: {exc}")
    for row in refused:
        log(f"[note] not permitted to publish a release page here, so none was: {row}")
    if failures:
        raise WorkspaceError(
            "the tags and bundles are published, but {} release page(s) are "
            "missing -- re-run to finish the job:\n  {}".format(
                len(failures), "\n  ".join(failures)
            )
        )


def main(
    repo: Path = cli_options.REPO_OPTION,
    marketplace: Path = cli_options.MARKETPLACE_OPTION,
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would be released, and the notes. Writes nothing."
    ),
    package: list[str] = typer.Option([], "--package", help="Release only these packages."),
    force: bool = typer.Option(
        False, "--force", help="Release a --package with no commits since its tag."
    ),
    version: str = typer.Option(
        "", "--version", metavar="YYYY.M.N", help="Release one --package at exactly this version."
    ),
    no_push: bool = typer.Option(
        False, "--no-push", help="Pack, commit the marketplace and tag locally; push nothing."
    ),
    allow_dirty: bool = typer.Option(
        False,
        "--allow-dirty",
        help="Release even though the marketplace tree has uncommitted changes, sweeping them in.",
    ),
    github_token: str = typer.Option(
        "", "--github-token", help="Overrides GITHUB_TOKEN / GH_TOKEN."
    ),
) -> None:
    """Pack, tag and publish every package whose paths changed since its last tag."""
    ws, marketplace = repo.resolve(), marketplace.resolve()
    if not (marketplace / ".git").exists():
        sys.stderr.write(f"{marketplace} is not a git checkout -- pass the marketplace clone\n")
        raise typer.Exit(1)
    try:
        release(
            ws,
            marketplace,
            package,
            force,
            version or None,
            dry_run=dry_run,
            no_push=no_push,
            allow_dirty=allow_dirty,
            token=core_github.token(github_token),
        )
    except LlmctlError as exc:
        raise cli_options.die(exc) from None


def pack(
    ws: Path, marketplace: Path, plans: Sequence[release_plan.Plan], notes: dict[str, str]
) -> None:
    """Pack HEAD into `marketplace` at the planned versions, the changelog included."""
    scratch = ws / "build"
    try:
        with pack_export.pack_root(ws, "HEAD", scratch) as root:
            versions = pack_marketplace.version_map(ws, root, plans)
            today = datetime.now(UTC).strftime("%Y-%m-%d")
            pending = {p.name: changelog.Entry(p.name, p.next, today, notes[p.name]) for p in plans}
            pack_marketplace.pack_all(
                root,
                marketplace,
                versions,
                {p.name for p in plans},
                scratch=scratch,
                releases=changelog.history(ws, workspace.packages(root), pending=pending),
                pi_sections=changelog.pi_sections(ws, workspace.packages(root), pending=pending),
            )
    except LlmctlError as exc:
        raise pack_run.PackError(f"{exc}\nNothing was committed or tagged.") from exc


def release(
    ws: Path,
    marketplace: Path,
    only: Sequence[str],
    force: bool,
    version: str | None,
    *,
    dry_run: bool,
    no_push: bool,
    allow_dirty: bool,
    token: str,
) -> None:
    # The same code `apm run versions` prints from, so a preview cannot disagree
    # with what gets published.
    plans, skips = release_plan.plan(ws, ref="HEAD", only=only, force=force, version=version)
    release_plan.report(plans, skips)
    client = _github_client(token)
    if not plans:
        _release_nothing(
            ws,
            marketplace,
            only,
            client,
            dry_run=dry_run,
            no_push=no_push,
            allow_dirty=allow_dirty,
        )
        return

    notes = _release_notes(ws, plans, client)
    every = workspace.packages(ws, ref="HEAD")
    released = {plan.name for plan in plans}
    # A package released again now supersedes its unfinished tag: the pack
    # replaces that bundle, so the marketplace never carries it.
    stranded = unfinished(ws, marketplace, [p for p in every if p.name not in released])
    if dry_run:
        _preview_release(plans, notes, stranded)
        return

    refuse_dirty(marketplace, allow_dirty)
    refuse_taken_tags(ws, plans)
    pack(ws, marketplace, plans, notes)
    if not _publish_release(ws, marketplace, plans, notes, stranded, no_push=no_push):
        return
    if client:
        _publish_release_pages(ws, every, released, stranded, plans, notes, client)
    print(f"\nReleased and pushed {len(plans)} package(s).")


def _github_client(token: str) -> core_github.GitHub | None:
    client = core_github.GitHub(token) if token else None
    if not client:
        print(
            "[note] no GitHub token; release notes will carry commits only, and "
            "no release page is published"
        )
    return client


def _release_notes(
    ws: Path, plans: Sequence[release_plan.Plan], client: core_github.GitHub | None
) -> dict[str, str]:
    owner, repo_name = core_git.remote_slug(ws) if client else ("", "")
    pulls: dict = {}
    return {
        p.name: release_notes.build(p, owner, repo_name, client=client, cache=pulls) for p in plans
    }


def _release_nothing(
    ws: Path,
    marketplace: Path,
    only: Sequence[str],
    client: core_github.GitHub | None,
    *,
    dry_run: bool,
    no_push: bool,
    allow_dirty: bool,
) -> None:
    """With nothing planned, finish any unfinished marketplace half and its release pages."""
    print("\nnothing to release")
    selected = workspace.select(ws, list(only), ref="HEAD")
    stranded = unfinished(ws, marketplace, selected)
    if stranded and dry_run:
        print("[dry-run] would finish: {}".format(", ".join(stranded)))
    elif stranded:
        _finish_stranded(ws, marketplace, stranded, no_push=no_push, allow_dirty=allow_dirty)
    if client and not (dry_run or no_push):
        ensure_releases(ws, selected, client)


def _finish_stranded(
    ws: Path, marketplace: Path, stranded: Sequence[str], *, no_push: bool, allow_dirty: bool
) -> None:
    """Re-pack the stranded tags' bundles and publish them, unless `no_push` holds them back."""
    refuse_dirty(marketplace, allow_dirty)
    print("[heal] finishing: {}".format(", ".join(stranded)))
    pack(ws, marketplace, [], {})
    subject = "chore(release): finish {}".format(", ".join(stranded))
    publish(ws, marketplace, {}, stranded, subject, no_push=no_push)


def _preview_release(
    plans: Sequence[release_plan.Plan], notes: dict[str, str], stranded: Sequence[str]
) -> None:
    for plan in plans:
        print(f"\n--- {plan.name}@{plan.next}\n{notes[plan.name]}")
    if stranded:
        print("[dry-run] would finish: {}".format(", ".join(stranded)))
    print("\n[dry-run] no files written")


def _publish_release(
    ws: Path,
    marketplace: Path,
    plans: Sequence[release_plan.Plan],
    notes: dict[str, str],
    stranded: Sequence[str],
    *,
    no_push: bool,
) -> bool:
    summary = ", ".join(f"{p.name} {p.next}" for p in plans)
    fresh = {
        f"{p.name}@{p.next}": release_plan.tag_message(p.name, p.next, notes[p.name]) for p in plans
    }
    return publish(ws, marketplace, fresh, stranded, f"chore(release): {summary}", no_push=no_push)


def _publish_release_pages(
    ws: Path,
    every: Sequence[Package],
    released: set[str],
    stranded: Sequence[str],
    plans: Sequence[release_plan.Plan],
    notes: dict[str, str],
    client: core_github.GitHub,
) -> None:
    finished = released | {tag.partition("@")[0] for tag in stranded}
    ensure_releases(
        ws,
        [p for p in every if p.name in finished],
        client,
        prepared={f"{p.name}@{p.next}": notes[p.name] for p in plans},
    )


def publish(
    ws: Path,
    marketplace: Path,
    fresh: dict[str, str],
    stranded: Sequence[str],
    subject: str,
    *,
    no_push: bool,
) -> bool:
    """Commit the packed marketplace, tag both repos and push them; False when not pushed.

    `fresh` maps each new tag to its message; it is cut in both repos. A
    `stranded` tag already exists in the workspace and is cut in the marketplace
    only where it is missing there, with the message it carries in the workspace,
    so a retry after another failure tags nothing twice.
    """
    core_git.git(["add", "-A"], marketplace)
    if core_git.git(["status", "--porcelain"], marketplace):
        core_git.git(["commit", "-m", subject], marketplace)
        print("[git ] committed in the marketplace")
    else:
        print("[git ] the marketplace is already up to date")

    head = core_git.git(["rev-parse", "HEAD"], ws)
    for tag, message in fresh.items():
        core_git.tag(ws, tag, message)
        core_git.tag(marketplace, tag, message)
        print(f"[tag ] {tag} -> {head[:12]}")
    for tag in stranded:
        if core_git.git(["tag", "--list", tag], marketplace):
            continue
        name, _, number = tag.partition("@")
        message = release_plan.tag_message(name, number, release_plan.notes_of(ws, tag))
        core_git.tag(marketplace, tag, message)
        print(f"[tag ] {tag} -> the marketplace")

    tags = [*fresh, *stranded]
    if no_push:
        pushable = " ".join(tags)
        print(
            f"\nTagged {len(tags)} release(s), unpushed. The tags are the baseline "
            f"for the next release, so push both repos:\n"
            f"  git -C {ws} push --atomic origin {pushable}\n"
            f"  git -C {marketplace} push --atomic --follow-tags origin HEAD"
        )
        return False

    # The workspace half first: bundles published for a release the steering
    # repo never recorded are the worse failure. `--atomic` so a rejected tag
    # takes the others with it rather than half-releasing. A stranded tag is
    # pushed again too: the run that cut it may have died before its push.
    core_git.git(["push", "--atomic", "origin", *tags], ws)
    print(f"[push] {len(tags)} tag(s)")
    core_git.git(["push", "--atomic", "--follow-tags", "origin", "HEAD"], marketplace)
    print("[push] marketplace")
    return True


def cli() -> None:
    typer.run(main)
