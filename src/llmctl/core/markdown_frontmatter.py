"""The frontmatter of a steering file: one fence rule, one way to read the YAML.

Every reader here used to split a file its own way, so one file could have a
block for the gate and none for the packer. `frontmatter_block` is the rule;
`mapping_of` is the lenient read for callers that only want the keys.
"""

from __future__ import annotations

from dataclasses import dataclass

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

__all__ = [
    "FENCE",
    "Frontmatter",
    "frontmatter_block",
    "mapping_of",
]

FENCE = "---"
_BOM = "\ufeff"


@dataclass(frozen=True, slots=True)
class Frontmatter:
    """The YAML between a file's fences and the text after them, or what is wrong
    with the fences. Without a readable block the body is the whole text."""

    block: str | None
    problems: tuple[str, ...] = ()
    body: str = ""


def frontmatter_block(text: str) -> Frontmatter:
    """The YAML between the fences, or None with each fence problem.

    The one fence rule every reader applies: the opening `---` is the first line, at
    column zero, with nothing before it, and the block closes at the first later line
    that is `---` at column zero. Text that starts like a block but breaks that rule is
    a problem, not a file without frontmatter: a block that is silently skipped is the
    failure this exists to make loud.
    """
    head = text.removeprefix(_BOM)
    stripped = head.lstrip()
    lines = stripped.split("\n")
    if not lines[0].startswith(FENCE):
        return Frontmatter(None, body=text)
    problems = []
    if text.startswith(_BOM):
        problems.append("a byte order mark precedes the opening fence")
    if stripped != head:
        problems.append("leading whitespace precedes the opening fence")
    if lines[0].rstrip() != FENCE:
        problems.append(f"the opening fence is `{lines[0].rstrip()}`, not `---`")
    closing = _closing_line(lines)
    if closing is None:
        return Frontmatter(None, (*problems, _missing_closing_fence(lines)), body=text)
    if problems:
        return Frontmatter(None, tuple(problems), body=text)
    return Frontmatter("\n".join(lines[1:closing]), body="\n".join(lines[closing + 1 :]))


def _closing_line(lines: list[str]) -> int | None:
    return next((i for i in range(1, len(lines)) if lines[i].rstrip() == FENCE), None)


def _missing_closing_fence(lines: list[str]) -> str:
    if any(line.strip() == FENCE for line in lines[1:]):
        return "the closing `---` fence is indented"
    return "no closing `---` fence"


def mapping_of(text: str) -> dict[str, object]:
    """The frontmatter keys of `text`; empty when it has no block the rule reads,
    or the block is not a YAML mapping. For readers that leave reporting to the gate."""
    block = frontmatter_block(text).block
    if not block:
        return {}
    try:
        data = YAML(typ="safe").load(block)
    except YAMLError:
        return {}
    return data if isinstance(data, dict) else {}
