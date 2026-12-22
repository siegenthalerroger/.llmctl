"""The one base every failure this tooling reports is raised under.

A command catches `LlmctlError` once, at its entry point, and prints the
message; nothing in between has to convert one module's error into another's
to get it there. A module still raises its own subclass, so a caller that can
do something about one kind of failure catches that kind.
"""

from __future__ import annotations

__all__ = ["LayoutError", "LlmctlError", "PackError", "WorkspaceError"]


class LlmctlError(Exception):
    """A failure to report to the user and exit on, rather than trace back."""


class WorkspaceError(LlmctlError):
    """Anything a caller should report and exit on, rather than trace back."""


class LayoutError(LlmctlError):
    """A bundle or marketplace that cannot be laid out for some harness."""


class PackError(LlmctlError):
    """A pack that cannot go on, or a marketplace it must not write."""
