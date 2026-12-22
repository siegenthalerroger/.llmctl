"""A packed bundle's always-on instructions: the ones without `applyTo`, which
every session loads.

One discovery feeds ALWAYS_ON_INSTRUCTIONS.md, the Pi extension and the check
of what a Pi session must carry.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from pathlib import Path

from llmctl.core.errors import LayoutError
from llmctl.core.markdown_frontmatter import Frontmatter, field, frontmatter_block

from .manifest import bundle_dir, read_claude_manifest

__all__ = [
    "ALWAYS_ON_INSTRUCTIONS",
    "ALWAYS_ON_TAG",
    "always_on_block",
    "always_on_body",
    "always_on_text",
    "content_hash",
    "fenced",
    "path_scoped_index_line",
    "pi_delivery_expected",
    "write_always_on_instructions",
]

ALWAYS_ON_INSTRUCTIONS = "ALWAYS_ON_INSTRUCTIONS.md"
ALWAYS_ON_TAG = "llmctl-always-on"
HASH_CHARS = 12


def always_on_body(text: str) -> str | None:
    """The body of an instruction without `applyTo`, the ones every session loads."""
    frontmatter = _well_fenced(text)
    if _is_path_scoped(frontmatter.block):
        return None
    return frontmatter.body.strip() or None


def _well_fenced(text: str) -> Frontmatter:
    """The frontmatter of `text`, refusing a block the fence rule cannot read.

    A block that is not read has no `applyTo`, so its file would be packed whole,
    YAML included, as an instruction for every session.
    """
    frontmatter = frontmatter_block(text)
    if frontmatter.problems:
        raise LayoutError("frontmatter cannot be read: " + "; ".join(frontmatter.problems))
    return frontmatter


def _instruction_texts(bundle_dir: Path) -> list[str]:
    texts = []
    for file in sorted((bundle_dir / "instructions").glob("*.instructions.md")):
        text = file.read_text(encoding="utf-8")
        try:
            _well_fenced(text)
        except LayoutError as err:
            raise LayoutError(f"{bundle_dir.name}/instructions/{file.name}: {err}") from err
        texts.append(text)
    return texts


def _is_path_scoped(block: str | None) -> bool:
    return block is not None and field(block, "applyTo") is not None


def path_scoped_index_line(text: str) -> str | None:
    """The `- <description>` line the SessionStart hook adds for a path-scoped instruction."""
    block = _well_fenced(text).block
    if block is None or not _is_path_scoped(block):
        return None
    description = field(block, "description")
    return f"- {description}" if description else None


def fenced(text: str) -> str:
    """`text` in a Markdown fence longer than any backtick run inside it."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}markdown\n{text}\n{fence}"


def always_on_text(bundle_dir: Path) -> str:
    """A bundle's always-on instructions, joined in file order; "" when it has none.

    The one discovery both ALWAYS_ON_INSTRUCTIONS.md and the Pi extension read.
    """
    bodies = [b for t in _instruction_texts(bundle_dir) if (b := always_on_body(t))]
    return "\n\n".join(bodies)


def pi_delivery_expected(bundle_dir: Path) -> list[str]:
    """What a Pi session with the bundle's extension must carry exactly once.

    Each always-on body, which the extension adds; and, when the bundle runs a
    SessionStart hook, each path-scoped instruction's index line, which
    baseline's always-on hook adds there (`- <description>`).
    """
    texts = _instruction_texts(bundle_dir)
    expected = [b for t in texts if (b := always_on_body(t))]
    hooks = bundle_dir / "hooks.json"
    if hooks.is_file() and "SessionStart" in (json.loads(hooks.read_text()).get("hooks") or {}):
        expected.extend(line for t in texts if (line := path_scoped_index_line(t)))
    return expected


def write_always_on_instructions(marketplace: Path, bundles: Sequence[str]) -> None:
    """Collect each bundle's always-on instructions for surfaces that load no plugin.

    claude.ai, ChatGPT and github.com take personal instructions only as text
    pasted into their settings. Generated from the bundles rather than the
    workspace so the text matches the released version of each plugin.
    """
    sections = []
    for bundle in bundles:
        folder = bundle_dir(marketplace, bundle)
        text = always_on_text(folder)
        if not text:
            continue
        manifest = read_claude_manifest(folder)
        block = always_on_block(manifest["name"], manifest["version"], text)
        sections.append(f"## {manifest['name']}\n\n" + fenced(block))
    header = (
        "# Always-on instructions\n\n"
        "The always-on instructions each plugin carries, for pasting into the personal "
        "settings of a surface that loads no plugins. Where to paste them is in the "
        "[README](README.md#always-on-instructions). Copy each block whole, its two "
        "`llmctl-always-on` comment lines included: they let the install-doctor skill tell "
        "a pasted copy's version. Generated by llmctl-pack-marketplace; do not edit here.\n"
    )
    text = header + "".join(f"\n{section}\n" for section in sections)
    (marketplace / ALWAYS_ON_INSTRUCTIONS).write_text(text, encoding="utf-8")


def content_hash(text: str) -> str:
    """sha256 of `text` with line endings, trailing spaces and outer blank lines
    normalised, so a paste through a settings field still matches."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    normalised = "\n".join(lines).strip("\n")
    return "sha256:" + hashlib.sha256(normalised.encode("utf-8")).hexdigest()[:HASH_CHARS]


def always_on_block(name: str, version: str, body: str) -> str:
    """`body` between the start and end markers a pasted copy is recognised by."""
    return (
        f"<!-- {ALWAYS_ON_TAG} {name} {version} {content_hash(body)} -->\n\n"
        f"{body.strip()}\n\n"
        f"<!-- /{ALWAYS_ON_TAG} {name} -->"
    )
