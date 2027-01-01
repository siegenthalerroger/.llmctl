"""The tree a pack reads its inputs from, and the scratch copy of one package.

A release packs HEAD, a preview the worktree; `pack_root` is the one place
that knows which of the two a pack is reading.
"""

from __future__ import annotations

import io
import shutil
import tarfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, assert_never

from llmctl.core import proc, workspace
from llmctl.core.errors import PackError

__all__ = [
    "PACKAGE_COPY_IGNORE",
    "SNAPSHOT_DIR",
    "PackSource",
    "export_package",
    "export_tree",
    "pack_root",
]

# Where a pack's inputs come from: HEAD (a release) or the worktree (a preview).
PackSource = Literal["HEAD", "worktree"]

# The HEAD export under `scratch`; the dot keeps it apart from per-package exports.
SNAPSHOT_DIR = ".HEAD"

# What a package copy leaves out: install output and caches. A HEAD export
# holds them only if a package commits one, and then a release leaves it out
# exactly as the worktree preview does.
PACKAGE_COPY_IGNORE = shutil.ignore_patterns(
    *workspace.INSTALL_OUTPUT, "build", ".vscode", "__pycache__"
)


def export_tree(ws: Path, ref: str, dest: Path) -> None:
    """Extract the whole tree committed at `ref` into `dest`, replacing it."""
    if dest.exists():
        shutil.rmtree(dest)
    result = proc.run_bytes(["git", "archive", "--format=tar", ref], ws)
    if result.returncode != 0:
        raise PackError(
            "git archive failed for {}\n{}".format(ref, result.stderr.decode("utf-8", "replace"))
        )
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        # `git archive` of this repo's own commit, so the members are the
        # committed tree; `data` still refuses anything outside it.
        archive.extractall(dest, filter="data")


@contextmanager
def pack_root(ws: Path, source: PackSource, scratch: Path) -> Generator[Path, None, None]:
    """The tree a pack reads every input from: `ws` itself, or HEAD exported whole.

    A release packs HEAD, so the catalogue, the licence texts and map, the
    marketplace files and every package come from that one commit, and nothing
    uncommitted reaches the marketplace. The export is removed afterwards.
    Everything a pack reads, versions included, is read from the tree this
    yields, so this is the one place that knows which of the two it is.
    """
    match source:
        case "worktree":
            yield ws
            return
        case "HEAD":
            pass
        case _:
            assert_never(source)
    snapshot = scratch / SNAPSHOT_DIR
    export_tree(ws, source, snapshot)
    try:
        yield snapshot
    finally:
        shutil.rmtree(snapshot, ignore_errors=True)


def export_package(root: Path, directory: str, dest: Path) -> None:
    """Copy packages/<directory> from the pack root to `dest`, less `PACKAGE_COPY_IGNORE`."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(root / "packages" / directory, dest, ignore=PACKAGE_COPY_IGNORE)
