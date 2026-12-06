"""Keep relative Markdown links working in a copy that lives in another directory."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Final

__all__ = ["relink"]

# `[text](target)`, with the target captured; a target holding a space or a
# closing parenthesis is not a link this rewrites.
_MARKDOWN_LINK: Final = re.compile(r"(\]\s*)\(([^)\s]+)\)")
# A URL with a scheme, an in-page anchor or an absolute path: resolves the same
# from anywhere, so it is left alone.
_NON_RELATIVE_TARGET: Final = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#|/)")
# A code fence line (CommonMark): up to three spaces, then three or more
# backticks or tildes. A closing fence repeats the character at least as often
# and carries nothing after it.
_FENCE: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_CLOSING_FENCE: Final = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
# An inline code span: a run of backticks closed by a run of the same length.
_CODE_SPAN: Final = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)


def relink(text: str, *, source_dir: Path, target_dir: Path) -> str:
    """Rewrite relative Markdown links so they resolve from `target_dir`.

    A copy one level deeper (`com.github.copilot/commands/`) would otherwise
    point its `../skills/...` links at a directory that does not exist. Fenced
    code blocks and inline code spans are left as written: `f(x)` after a `]`
    there is code, not a link.
    """

    def fix(match: re.Match[str]) -> str:
        target = match.group(2)
        if _NON_RELATIVE_TARGET.match(target):
            return match.group(0)
        path, sep, fragment = target.partition("#")
        resolved = os.path.normpath(source_dir / path)
        moved = Path(os.path.relpath(resolved, target_dir)).as_posix()
        return f"{match.group(1)}({moved}{sep}{fragment})"

    def fix_prose(prose: str) -> str:
        pieces: list[str] = []
        end = 0
        for span in _CODE_SPAN.finditer(prose):
            pieces += [_MARKDOWN_LINK.sub(fix, prose[end : span.start()]), span.group(0)]
            end = span.end()
        return "".join([*pieces, _MARKDOWN_LINK.sub(fix, prose[end:])])

    out: list[str] = []
    prose: list[str] = []
    fence: str | None = None
    for line in text.splitlines(keepends=True):
        if fence is None and (opening := _FENCE.match(line)):
            out.append(fix_prose("".join(prose)))
            prose = []
            fence = opening.group(1)
        elif fence is None:
            prose.append(line)
            continue
        elif (closing := _CLOSING_FENCE.match(line.rstrip("\r\n"))) and (
            closing.group(1)[0] == fence[0] and len(closing.group(1)) >= len(fence)
        ):
            fence = None
        out.append(line)
    out.append(fix_prose("".join(prose)))
    return "".join(out)
