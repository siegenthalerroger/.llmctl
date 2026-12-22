# Script Templates

Complete examples for [python-scripts §4](../SKILL.md#4-structure) to [§6](../SKILL.md#6-destructive-scripts), run on Python 3.14 and 3.15 with uv 0.14.0. Copy the one that matches the job, and leave the heavier one's machinery out of a one-off.

**Contents:** [Standard library only](#standard-library-only) · [With dependencies](#with-dependencies) · [Destructive](#destructive) · [Testing a script](#testing-a-script)

## Standard library only

```python
#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# ///
r"""Print the largest files under a directory, one `size\tpath` per line."""

import argparse
import heapq
import sys
from collections.abc import Sequence
from pathlib import Path


def largest_files(root: Path, count: int) -> list[tuple[int, Path]]:
    sizes = ((path.stat().st_size, path) for path in root.rglob("*") if path.is_file())
    return heapq.nlargest(count, sizes)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("-n", "--count", type=int, default=10)
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"not a directory: {args.root}", file=sys.stderr)
        return 2

    for size, path in largest_files(args.root, args.count):
        print(f"{size}\t{path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

## With dependencies

Reads names from stdin, takes its token from the environment, carries on past a failed item and reports it in the exit code:

```python
#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "httpx>=0.28",
# ]
# ///
r"""Print the build state of each repository named on stdin, one `repo\tstate` per line."""

import argparse
import logging
import os
import sys
from collections.abc import Sequence

import httpx

logger = logging.getLogger("build-status")


class BuildStatusError(Exception):
    """The API gave no usable state for a repository."""


def parse_state(payload: object) -> str:
    match payload:
        case {"state": str(state)}:
            return state
        case _:
            raise BuildStatusError("response has no string field 'state'")


def fetch_state(client: httpx.Client, repo: str) -> str:
    response = client.get(f"/repos/{repo}/status")
    response.raise_for_status()
    return parse_state(response.json())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="https://api.example.com")
    args = parser.parse_args(argv)
    token = os.environ.get("BUILD_API_TOKEN")
    if not token:
        print("BUILD_API_TOKEN is not set", file=sys.stderr)
        return 2

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    failures = 0
    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=10.0) as client:
        for repo in filter(None, map(str.strip, sys.stdin)):
            try:
                state = fetch_state(client, repo)
            except (BuildStatusError, httpx.HTTPError, ValueError) as err:
                logger.error("no state for %r: %s", repo, err)
                failures += 1
            else:
                print(f"{repo}\t{state}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
```

`ValueError` covers a response that is not JSON. `basicConfig` writes to stderr by default.

## Destructive

Reports by default, acts with `--apply`:

```python
#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# ///
"""List build directories not modified for N days. With --apply, delete them."""

import argparse
import shutil
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path


def stale_builds(root: Path, cutoff: datetime) -> list[Path]:
    return [
        path
        for path in sorted(root.glob("*/build"))
        if path.is_dir()
        and not path.is_symlink()
        and datetime.fromtimestamp(path.stat().st_mtime, UTC) < cutoff
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--apply", action="store_true", help="delete instead of listing")
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")
    if not args.root.is_dir():
        parser.error(f"not a directory: {args.root}")

    targets = stale_builds(args.root, datetime.now(UTC) - timedelta(days=args.days))
    for path in targets:
        if args.apply:
            shutil.rmtree(path)
        print(f"{'removed' if args.apply else 'would remove'} {path}")
    print(f"{len(targets)} directories", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

`parser.error` prints the usage line and exits 2. `removed` is printed after the deletion, so the output never claims one that failed.

## Testing a script

A script in this shape is imported like any module:

```python
def test_largest_files(tmp_path: Path) -> None:
    (tmp_path / "big").write_bytes(b"x" * 100)
    (tmp_path / "small").write_bytes(b"x")
    assert largest_files(tmp_path, 1) == [(100, tmp_path / "big")]


def test_missing_directory_is_a_usage_error(tmp_path: Path) -> None:
    assert main([str(tmp_path / "missing")]) == 2
```

`uv run --with pytest --with-requirements x.py pytest test_x.py` runs them with the script's own dependencies.
