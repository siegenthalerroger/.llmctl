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


def relink(text: str, *, source_dir: Path, target_dir: Path) -> str:
    """Rewrite relative Markdown links so they resolve from `target_dir`.

    A copy one level deeper (`com.github.copilot/commands/`) would otherwise
    point its `../skills/...` links at a directory that does not exist.
    """

    def fix(match: re.Match[str]) -> str:
        target = match.group(2)
        if _NON_RELATIVE_TARGET.match(target):
            return match.group(0)
        path, sep, fragment = target.partition("#")
        resolved = os.path.normpath(source_dir / path)
        moved = Path(os.path.relpath(resolved, target_dir)).as_posix()
        return f"{match.group(1)}({moved}{sep}{fragment})"

    return _MARKDOWN_LINK.sub(fix, text)
