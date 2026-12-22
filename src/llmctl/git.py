"""Git access for the workspace: running git and reading its output, tags, remotes, the worktree's
dirty state, and a tree as committed at a revision. Every command goes through `proc`, and a
failure raises `WorkspaceError`."""

from __future__ import annotations

import fnmatch
import itertools
import re
from pathlib import Path, PurePosixPath
from typing import Final

from . import proc
from .cli_options import Log
from .errors import WorkspaceError

__all__ = [
    "dirty",
    "fetch_tags",
    "files_at",
    "git",
    "remote_slug",
    "tag",
]

_GLOB_CHARS: Final = frozenset("*?[")


def git(
    args: list[str],
    cwd: Path | str,
    check: bool = True,
    capture: bool = True,
    *,
    strip_whitespace: bool = True,
) -> str:
    """Run git in `cwd` and return its output, read as UTF-8 whatever the locale.

    `cwd` is required: a default would act on the tooling checkout, which is
    never the repo being released. Output is read as bytes, so
    `strip_whitespace=False` returns a file's text exactly, CRLF included.
    """
    result = proc.run_bytes(["git", *args], cwd, capture=capture)
    if check and result.returncode != 0:
        stderr = (result.stderr or b"").decode("utf-8", "replace").strip()
        raise WorkspaceError("git {} failed in {}\n{}".format(" ".join(args), cwd, stderr))
    output = (result.stdout or b"").decode("utf-8")
    return output.strip() if strip_whitespace else output


def tag(repo: Path | str, name: str, message: str, at: str | None = None) -> None:
    """Create an annotated tag. `--follow-tags` carries annotated tags only, so
    a lightweight one would never reach the remote on the push that follows.

    `--cleanup=verbatim`, because the message carries Markdown release notes and
    the default cleanup strips every line starting with `#` -- their headings."""
    git(["tag", "-a", "--cleanup=verbatim", name, "-m", message] + ([at] if at else []), repo)


def remote_slug(repo: Path | str, remote: str = "origin") -> tuple[str, str]:
    """(owner, repo) of a GitHub remote, from either URL form."""
    url = git(["remote", "get-url", remote], repo)
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", url)
    if not m:
        raise WorkspaceError(f"cannot read owner/repo from remote {remote!r} ({url})")
    return m.group(1), m.group(2)


def dirty(repo: Path | str) -> list[str]:
    """Everything `git add -A` would stage here, tracked or not."""
    return [line for line in git(["status", "--porcelain"], repo).split("\n") if line.strip()]


def fetch_tags(repo: Path | str, log: Log | None = None) -> None:
    """Fetch tags, and say so when it fails.

    Tags are the baseline for every version plan, so a silent failure here is
    the one that measures every package from the start of history.
    """
    result = proc.run_text(["git", "fetch", "--tags", "origin"], repo)
    if result.returncode != 0 and log:
        log(
            "[warn] git fetch --tags failed ({}). Versions are derived from the "
            "tags in this clone, so a package with none will be measured from "
            "the start of its history.".format((result.stderr or "").strip().split("\n")[-1][:120])
        )


def files_at(ws: Path | str, ref: str, pattern: str) -> dict[str, str]:
    """{repo-relative path: text} for every file committed at `ref` matching `pattern`.

    `pattern` is matched one path segment at a time, so `*` does not cross `/`
    (`git ls-tree` takes no glob pathspecs). The result is in path order. The
    listing is NUL-separated: without `-z`, git quotes a non-ASCII or unusual
    path, and `git show` then cannot find it.
    """
    parts = PurePosixPath(pattern).parts
    fixed = len(list(itertools.takewhile(lambda part: not _GLOB_CHARS & set(part), parts)))
    listing = git(
        ["ls-tree", "-r", "-z", "--name-only", ref, "--", "/".join(parts[:fixed]) or "."],
        ws,
        strip_whitespace=False,
    )
    found: dict[str, str] = {}
    # By path segment, as the worktree's directory walk orders them: `a/` before `a-b/`.
    for rel in sorted(filter(None, listing.split("\0")), key=lambda rel: PurePosixPath(rel).parts):
        segments = PurePosixPath(rel).parts
        if len(segments) == len(parts) and all(
            fnmatch.fnmatchcase(segment, part)
            for segment, part in zip(segments, parts, strict=True)
        ):
            found[rel] = git(["show", f"{ref}:{rel}"], ws, strip_whitespace=False)
    return found
