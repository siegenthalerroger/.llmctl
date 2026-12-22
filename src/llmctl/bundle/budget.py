"""How much each packed bundle puts in every session's context, before any skill runs.

Two surfaces, measured in characters on the packed bundle, upstream skills included:

- discovery: each listing entry the model reads -- `name`, `description` and,
  where set, `when_to_use` -- summed, over the bundle's skills and commands. An
  entry that sets `disable-model-invocation: true` is not listed and counts
  nothing. meta-steering's house target for all active skills together is 8,000
  characters.
- always-on: the instruction text every session carries, as `pi_delivery_expected`
  lists it: each always-on body, plus the path-scoped index lines baseline's
  SessionStart hook adds. No character target exists for it.

A report and a warning, never a failure: whether it becomes a gate
waits for the real numbers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from llmctl.core.markdown_frontmatter import (
    keys_yaml11_strict,
    without_fence_whitespace,
)

from . import always_on
from .manifest import CLAUDE_MANIFEST, read_claude_manifest

__all__ = ["COMMON", "TARGET", "Size", "combinations", "measure", "report", "table", "warnings"]

TARGET = 8_000

# Installed together in the common case, beside one domain package.
COMMON = ("llmctl-baseline", "llmctl-workflow")


@dataclass(frozen=True, slots=True, kw_only=True)
class Size:
    name: str
    listed: int
    discovery: int
    always_on: int


def listing_entry(entry: Path, *, name: str) -> int:
    """Characters one skill or command adds to the discovery listing; 0 when unlisted."""
    meta = keys_yaml11_strict(without_fence_whitespace(entry.read_text(encoding="utf-8")))
    if meta.get("disable-model-invocation") is True:
        return 0
    fields = [meta.get("description"), meta.get("when_to_use")]
    return len(str(meta.get("name") or name)) + sum(len(str(f).strip()) for f in fields if f)


def listing_entries(bundle_dir: Path) -> list[int]:
    """The size of every entry the bundle puts in the model's listing.

    A prompt is packed twice, as `commands/<name>.md` and as a skill of that name
    which the packer always hides from the model. Claude Code lists the pair once
    and reads the command, so the command decides whether the prompt is listed.
    """
    entries = {s.parent.name: s for s in sorted((bundle_dir / "skills").glob("*/SKILL.md"))}
    entries |= {c.stem: c for c in sorted((bundle_dir / "commands").glob("*.md"))}
    sizes = (listing_entry(entry, name=name) for name, entry in entries.items())
    return [size for size in sizes if size]


def measure(bundle_dir: Path) -> Size:
    """One packed bundle's sizes, named by its plugin.json `name`."""
    name = read_claude_manifest(bundle_dir)["name"]
    listed = listing_entries(bundle_dir)
    return Size(
        name=name,
        listed=len(listed),
        discovery=sum(listed),
        always_on=sum(len(t) for t in always_on.pi_delivery_expected(bundle_dir)),
    )


def combinations(sizes: Sequence[Size], common: Sequence[str] = COMMON) -> list[Size]:
    """`common` plus each other bundle, summed; none when a common bundle is missing."""
    by_name = {s.name: s for s in sizes}
    if not all(n in by_name for n in common):
        return []
    base = [by_name[n] for n in common]
    return [
        Size(
            name=" + ".join(_short(m.name) for m in [*base, other]),
            listed=sum(m.listed for m in [*base, other]),
            discovery=sum(m.discovery for m in [*base, other]),
            always_on=sum(m.always_on for m in [*base, other]),
        )
        for other in sizes
        if other.name not in common
    ]


def _short(name: str) -> str:
    return name.removeprefix("llmctl-")


def table(rows: Sequence[Size], target: int = TARGET) -> str:
    """A Markdown table, one row per bundle or combination, over-target rows marked."""
    lines = [
        "| Bundle | Listed | Discovery (chars) | Always-on (chars) |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in rows:
        mark = " ⚠" if row.discovery > target else ""
        lines.append(
            f"| {_short(row.name)} | {row.listed} | {row.discovery:,}{mark} | {row.always_on:,} |"
        )
    return "\n".join(lines)


def warnings(rows: Sequence[Size], target: int = TARGET) -> list[str]:
    return [
        f"{_short(r.name)}: skill discovery is {r.discovery:,} characters, "
        f"over the {target:,}-character house target"
        for r in rows
        if r.discovery > target
    ]


def report(plugins: Path) -> tuple[str, list[str]]:
    """The table and the over-target warnings for every bundle under `plugins`."""
    sizes = [measure(b) for b in sorted(plugins.iterdir()) if (b / CLAUDE_MANIFEST).is_file()]
    rows = [*sizes, *combinations(sizes)]
    return table(rows), warnings(rows)
