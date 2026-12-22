"""The frontmatter of a steering file: one fence rule, one way to read the YAML.

Every reader here used to split a file its own way, so one file could have a
block for the gate and none for the packer. `frontmatter_block` is the rule;
`mapping_of` is the lenient read for callers that only want the keys.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from frontmatter.default_handlers import YAMLHandler
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .errors import LayoutError

__all__ = [
    "FENCE",
    "Frontmatter",
    "field",
    "field_raw",
    "frontmatter_block",
    "keys_of_file",
    "mapping_of",
    "metadata_of",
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
    that is `---` at column zero. Nothing follows a fence on its line but the line
    ending, because the hook that reads these files at session start splits on the
    exact fence. Text that starts like a block but breaks that rule is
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
    elif not _is_fence(lines[0]):
        problems.append("whitespace follows the opening fence")
    closing = _closing_line(lines)
    if closing is None:
        return Frontmatter(None, (*problems, _missing_closing_fence(lines)), body=text)
    if problems:
        return Frontmatter(None, tuple(problems), body=text)
    return Frontmatter("\n".join(lines[1:closing]), body="\n".join(lines[closing + 1 :]))


def _closing_line(lines: list[str]) -> int | None:
    return next((i for i in range(1, len(lines)) if _is_fence(lines[i])), None)


def _is_fence(line: str) -> bool:
    return line.removesuffix("\r") == FENCE


def _missing_closing_fence(lines: list[str]) -> str:
    if any(line.rstrip() == FENCE for line in lines[1:]):
        return "whitespace follows the closing `---` fence"
    if any(line.strip() == FENCE for line in lines[1:]):
        return "the closing `---` fence is indented"
    return "no closing `---` fence"


def _readable_block(text: str) -> str | None:
    found = frontmatter_block(text)
    if found.problems:
        raise LayoutError("frontmatter cannot be read: " + "; ".join(found.problems))
    return found.block


def keys_of_file(path: Path) -> dict[str, object]:
    """`mapping_of` the file at `path`, naming the file in a fence error."""
    try:
        return mapping_of(path.read_text(encoding="utf-8"))
    except LayoutError as err:
        raise LayoutError(f"{path}: {err}") from err


def mapping_of(text: str) -> dict[str, object]:
    """The frontmatter keys of `text`; empty when it has no block, or the block is
    not a YAML mapping. A block the fence rule refuses is an error, not an empty one:
    a reader that went on without the keys would drop what they say in silence."""
    block = _readable_block(text)
    if not block:
        return {}
    try:
        data = YAML(typ="safe").load(block)
    except YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def metadata_of(text: str) -> dict[str, object]:
    """The frontmatter keys of `text` read as python-frontmatter reads them.

    Its YAML 1.1 scalars are the ones the discovery budget was measured with (`yes`
    is true), and a malformed block raises its YAML error rather than returning
    nothing, so a broken file stops the measurement instead of skewing it. A block
    the fence rule refuses stops it the same way: only a file with no block has no keys.
    """
    block = _readable_block(text)
    if block is None:
        return {}
    data = YAMLHandler().load(block)
    return data if isinstance(data, dict) else {}


def field_raw(frontmatter: str, key: str) -> str | None:
    """The unstripped remainder of a top-level field's line. None if absent."""
    found = re.search(rf"(?m)^{re.escape(key)}:\s*(.*)$", frontmatter)
    return found.group(1) if found else None


def field(frontmatter: str, key: str) -> str | None:
    """A top-level scalar value, unquoted. `<block>` for a block scalar."""
    raw = field_raw(frontmatter, key)
    if raw is None:
        return None
    value = raw.strip()
    if value == "" or value in ("|", ">", "|-", ">-"):
        return "" if value == "" else "<block>"
    if value[:1] in ('"', "'") and value.endswith(value[:1]) and len(value) > 1:
        value = value[1:-1]
    return value
