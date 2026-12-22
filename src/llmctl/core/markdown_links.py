"""Keep relative Markdown links working in a copy that lives in another directory."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Final

__all__ = ["link_targets", "relative_targets", "relink", "write_relinked_copy"]

# `[text](target)` or `[text](target "title")`: the opening, the target, the rest.
# A target holding a space is not a link this rewrites.
_INLINE_LINK: Final = re.compile(
    r"""(\]\s*\()([^)\s]+)((?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?\s*\))"""
)
# `[label]: target`, a link reference definition, at the start of its line.
_REFERENCE_DEFINITION: Final = re.compile(r"^( {0,3}\[[^\]]+\]:[ \t]*<?)([^\s<>]+)", re.MULTILINE)
# A URL with a scheme, an in-page anchor or query, or an absolute path: resolves
# the same from anywhere, so it is left alone.
_NON_RELATIVE_TARGET: Final = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|[#?/])")
_OPENING_FENCE: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_CLOSING_FENCE: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_CODE_SPAN: Final = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)
# A blank line, which ends a paragraph and so any code span opened in it.
_PARAGRAPH_BREAK: Final = re.compile(r"(\r?\n[ \t]*\r?\n)")


def _fence_blocks(text: str) -> Iterator[tuple[str, bool]]:
    """`text` cut into (chunk, is_fenced_code) runs of whole lines, in order."""
    lines: list[str] = []
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        if fence is None and (opening := _OPENING_FENCE.match(line)):
            yield "".join(lines), False
            lines = [line]
            fence = opening.group(1)
            continue
        lines.append(line)
        if fence is None:
            continue
        closing = _CLOSING_FENCE.match(line.rstrip("\r\n"))
        if closing and closing.group(1)[0] == fence[0] and len(closing.group(1)) >= len(fence):
            yield "".join(lines), True
            lines = []
            fence = None
    # An unclosed fence runs to the end of the document.
    yield "".join(lines), fence is not None


def _prose_segments(text: str) -> Iterator[tuple[str, bool]]:
    """`text` cut into (segment, is_code) runs: fenced blocks and code spans are code.

    A code span cannot cross a blank line, so an unmatched backtick shields
    nothing beyond its own paragraph.
    """
    for block, fenced in _fence_blocks(text):
        if fenced:
            yield block, True
            continue
        for paragraph in _PARAGRAPH_BREAK.split(block):
            end = 0
            for span in _CODE_SPAN.finditer(paragraph):
                yield paragraph[end : span.start()], False
                yield span.group(0), True
                end = span.end()
            yield paragraph[end:], False


def _retarget(target: str, *, source_dir: Path, target_dir: Path) -> str:
    """`target` as written in `source_dir`, resolved again from `target_dir`."""
    if _NON_RELATIVE_TARGET.match(target):
        return target
    path = re.split(r"[?#]", target, maxsplit=1)[0]
    resolved = os.path.normpath(source_dir / path)
    return Path(os.path.relpath(resolved, target_dir)).as_posix() + target[len(path) :]


def relink(text: str, *, source_dir: Path, target_dir: Path) -> str:
    """Rewrite relative Markdown links so they resolve from `target_dir`.

    A copy one level deeper (`com.github.copilot/commands/`) would otherwise
    point its `../skills/...` links at a directory that does not exist. Inline
    links, titled or not, and reference definitions are rewritten; fenced code
    blocks and inline code spans are left as written, since `f(x)` after a `]`
    there is code, not a link.
    """

    def inline(match: re.Match[str]) -> str:
        moved = _retarget(match.group(2), source_dir=source_dir, target_dir=target_dir)
        return f"{match.group(1)}{moved}{match.group(3)}"

    def reference(match: re.Match[str]) -> str:
        moved = _retarget(match.group(2), source_dir=source_dir, target_dir=target_dir)
        return f"{match.group(1)}{moved}"

    return "".join(
        segment
        if is_code
        else _REFERENCE_DEFINITION.sub(reference, _INLINE_LINK.sub(inline, segment))
        for segment, is_code in _prose_segments(text)
    )


def relative_targets(text: str) -> Iterator[str]:
    """The relative link targets in `text`, as written.

    The same links `relink` would rewrite: inline links and reference
    definitions outside code, minus URLs, anchors, queries and absolute paths.
    """
    for segment, is_code in _prose_segments(text):
        if is_code:
            continue
        for match in _INLINE_LINK.finditer(segment):
            if not _NON_RELATIVE_TARGET.match(match.group(2)):
                yield match.group(2)
        for match in _REFERENCE_DEFINITION.finditer(segment):
            if not _NON_RELATIVE_TARGET.match(match.group(2)):
                yield match.group(2)


def link_targets(text: str) -> Iterator[str]:
    """Every link target in `text`, in order, as written: inline links, images and definitions.

    Unlike `relative_targets` it keeps URLs and in-page anchors, for a caller that
    sorts them itself. Fenced code blocks and inline code spans are skipped.
    """
    for segment, is_code in _prose_segments(text):
        if is_code:
            continue
        for match in _INLINE_LINK.finditer(segment):
            yield match.group(2)
        for match in _REFERENCE_DEFINITION.finditer(segment):
            yield match.group(2)


def write_relinked_copy(text: str, *, source_dir: Path, target: Path, rewrites_links: bool) -> None:
    """Write `text` to `target`, its relative links rewritten when it is Markdown."""
    if rewrites_links:
        text = relink(text, source_dir=source_dir, target_dir=target.parent)
    target.write_text(text, encoding="utf-8", newline="\n")
