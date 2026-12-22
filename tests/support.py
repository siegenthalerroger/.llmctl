"""Fixtures shared by the tests: a throwaway workspace tree and a stand-in GitHub client."""

from __future__ import annotations

import os
import subprocess
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SKILLS = "packages/p/.apm/skills/s"


def write(root: Path, rel: str, text: str = "") -> Path:
    """Create `rel` under `root` (parents included) and return its path."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def block(key: str, *items: str | dict[str, str]) -> str:
    """One provenance key: a bare URL per string, an object entry per dict (`url` first)."""
    lines = [f"    {key}:"]
    for item in items:
        if isinstance(item, str):
            lines.append(f'      - "{item}"')
            continue
        (first, *rest) = item.items()
        lines.append(f'      - {first[0]}: "{first[1]}"')
        lines += [f'        {name}: "{value}"' for name, value in rest]
    return "\n".join(lines)


def nest(path: str, body: str) -> str:
    """`body`, dedented, placed under the dotted key `path`; "" is the top level."""
    keys = path.split(".") if path else []
    heads = [f"{'  ' * depth}{key}:" for depth, key in enumerate(keys)]
    return "\n".join([*heads, textwrap.indent(textwrap.dedent(body), "  " * len(keys))])


def frontmatter(
    body: str,
    *,
    license_: str | None = None,
    name: str | None = None,
    under: str = "metadata.provenance",
) -> str:
    """A frontmatter block holding `body` under the dotted key `under` ("" = top level).

    `body` is a `block()` or several; any other `under` is somewhere the parser must
    not read, which is how a test writes a misplaced block.
    """
    lines = ["---"]
    if name:
        lines += [f'name: "{name}"', f'description: "{name} description."']
    if license_:
        lines.append(f"license: {license_}")
    lines += [nest(under, body.rstrip("\n")), "---", "", "# Body", ""]
    return "\n".join(lines)


def _dated_env(when: str) -> dict[str, str]:
    return {
        **os.environ,
        "GIT_AUTHOR_DATE": when,
        "GIT_COMMITTER_DATE": when,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }


def commit_all(root: Path, when: str) -> None:
    """Make `root` a git repository with one commit dated `when` (ISO 8601)."""
    env = _dated_env(when)
    # gpgsign off: a developer's global config must not decide whether a fixture commits.
    steps = (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "commit.gpgsign=false", "commit", "-q", "-m", "x"],
    )
    for args in steps:
        subprocess.run(["git", *args], cwd=root, env=env, check=True, capture_output=True)


def commit(root: Path, subject: str, *, when: str) -> str:
    """Stage everything under `root`, commit it as `subject` dated `when`, and return the sha."""
    env = _dated_env(when)
    subprocess.run(["git", "add", "-A"], cwd=root, env=env, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", subject],
        cwd=root,
        env=env,
        check=True,
        capture_output=True,
    )
    return head(root)


def head(root: Path) -> str:
    """The sha `HEAD` names in `root`."""
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


class FakeGitHub:
    """Answers the three questions `audit_adapted` asks, from a fixed upstream head."""

    def __init__(self, head_date: str, *, exists: bool = True) -> None:
        self.head_date = head_date
        self.exists = exists

    def path_exists(self, *_args: object, **_kwargs: object) -> bool:
        return self.exists

    def latest_commit(self, *_args: object, **_kwargs: object) -> dict:
        return {"commitSha": "f" * 40, "commitDate": self.head_date}

    def commit_rows(self, *_args: object, **_kwargs: object) -> list[dict]:
        return []
