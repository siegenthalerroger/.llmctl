"""Fixtures shared by the tests: a throwaway workspace tree and a stand-in upstream."""

from __future__ import annotations

import os
import subprocess
import textwrap
from pathlib import Path

import httpx

from llmctl.core import github as core_github
from llmctl.sources.base import Provider
from llmctl.sources.registry import create_providers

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


OLD_SHA, NEW_SHA = "1" * 40, "2" * 40
# The `Last-Modified` header the fake pages send, and the revision it reads as.
MODIFIED = "Mon, 01 Jun 2026 00:00:00 GMT"
MODIFIED_REVISION = "2026-06-01T00:00:00Z"

_GITHUB_API = "api.github.test"
# The real host too, for a test that runs the clients `network_providers` builds.
_GITHUB_HOSTS = (_GITHUB_API, "api.github.com")


class FakeUpstream:
    """GitHub and the web behind one transport, recording every request.

    Every repository path's newest commit is `NEW_SHA`. A web page answers by its last path
    segment: `gone` is 404, `busy` is 429, `undated` sends no `Last-Modified`, and any
    other sends `MODIFIED`. A repository path named in `missing` is not found.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.missing: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.host in _GITHUB_HOSTS:
            return self._api(request)
        statuses = {"gone": 404, "busy": 429}
        leaf = request.url.path.rstrip("/").rsplit("/", 1)[-1]
        headers = {} if leaf == "undated" else {"Last-Modified": MODIFIED}
        return httpx.Response(statuses.get(leaf, 200), headers=headers)

    def _api(self, request: httpx.Request) -> httpx.Response:
        if "/contents/" in request.url.path:
            if request.url.path.split("/contents/", 1)[1] in self.missing:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"type": "file"})
        shas = [NEW_SHA, OLD_SHA][: int(request.url.params["per_page"])]
        return httpx.Response(200, json=[_api_commit(sha) for sha in shas])

    def providers(self, *, max_changes: int = 5) -> dict[str, Provider]:
        """The registered providers, all reading from this upstream."""
        transport = httpx.MockTransport(self)
        github = core_github.GitHub("", f"https://{_GITHUB_API}", transport=transport)
        return create_providers(github, httpx.Client(transport=transport), max_changes=max_changes)


def _api_commit(sha: str) -> dict:
    return {
        "sha": sha,
        "html_url": f"https://github.com/o/r/commit/{sha}",
        "commit": {
            "message": f"change {sha[0]}",
            "author": {"name": "A"},
            "committer": {"date": "2026-06-01T00:00:00Z"},
        },
    }
