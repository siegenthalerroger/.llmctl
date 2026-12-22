"""The frontmatter of a steering file: one fence rule, three readers that differ on purpose.

`frontmatter_block` is the fence rule and `readable_frontmatter` applies it, refusing
a file whose fences cannot be read. Every reader below shares that refusal and differs
only in what it does with a block that is read but not usable:

- `keys_or_empty` reads YAML 1.2 (`yes` is the string `yes`) and gives no keys for a
  block that does not parse or is not a mapping. Use it to list or check files where
  an absent key is itself the finding.
- `keys_yaml11_strict` reads the YAML 1.1 scalars python-frontmatter reads (`yes` is
  `True`) and raises on a block that does not parse. Use it where the number is a
  measurement, so a broken file stops it instead of skewing it.
- `keys_of_packed_file` is `keys_or_empty` for a file in a packed bundle, which may
  come from a pinned upstream nobody here can edit: it reads past spaces or tabs
  after a fence, and `fence_whitespace_warnings` names the files it did that for.
- `field` and `field_raw` take one top-level value out of a block already read by
  either of the above; they do not read YAML and do not check the fences.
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
    "fence_whitespace_warnings",
    "field",
    "field_raw",
    "frontmatter_block",
    "keys_of_file",
    "keys_of_packed_file",
    "keys_or_empty",
    "keys_yaml11_strict",
    "readable_frontmatter",
    "without_fence_whitespace",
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


def readable_frontmatter(text: str) -> Frontmatter:
    """`frontmatter_block` of `text`, or LayoutError naming each fence problem.

    A block the fence rule cannot read has no keys to act on: a reader that went on
    without them would drop what they say in silence.
    """
    found = frontmatter_block(text)
    if found.problems:
        raise LayoutError("frontmatter cannot be read: " + "; ".join(found.problems))
    return found


def without_fence_whitespace(text: str) -> str:
    """`text` with the spaces and tabs after its opening and closing fence removed."""
    lines = text.split("\n")
    if lines[0].rstrip() != FENCE:
        return text
    closing = next((i for i in range(1, len(lines)) if lines[i].rstrip() == FENCE), None)
    for index in (0,) if closing is None else (0, closing):
        lines[index] = FENCE + ("\r" if lines[index].endswith("\r") else "")
    return "\n".join(lines)


def fence_whitespace_warnings(root: Path) -> list[str]:
    """One warning for each Markdown file under `root` read past whitespace after a fence."""
    return [
        f"{path.relative_to(root)}: whitespace follows a frontmatter fence; read without it"
        for path in sorted(root.rglob("*.md"))
        if (text := path.read_text(encoding="utf-8")) != without_fence_whitespace(text)
    ]


def keys_of_packed_file(path: Path) -> dict[str, object]:
    """`keys_or_empty` of a packed file, read past whitespace after a fence."""
    try:
        return keys_or_empty(without_fence_whitespace(path.read_text(encoding="utf-8")))
    except LayoutError as err:
        raise LayoutError(f"{path}: {err}") from err


def keys_of_file(path: Path) -> dict[str, object]:
    """`keys_or_empty` of the file at `path`, naming the file in a fence error."""
    try:
        return keys_or_empty(path.read_text(encoding="utf-8"))
    except LayoutError as err:
        raise LayoutError(f"{path}: {err}") from err


def keys_or_empty(text: str) -> dict[str, object]:
    """The frontmatter keys of `text` under YAML 1.2; empty when there is no block to
    read or the block is not a mapping or does not parse."""
    block = readable_frontmatter(text).block
    if not block:
        return {}
    try:
        data = YAML(typ="safe").load(block)
    except YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def keys_yaml11_strict(text: str) -> dict[str, object]:
    """The frontmatter keys of `text` as python-frontmatter reads them, YAML 1.1 scalars
    included; empty only when there is no block. A block that does not parse raises
    its YAML error, so a broken file stops the measurement rather than skewing it."""
    block = readable_frontmatter(text).block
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
