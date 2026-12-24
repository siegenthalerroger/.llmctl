"""What every provider is asked about a source, and what it answers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from llmctl.core.tracking import Pin

__all__ = [
    "Change",
    "Observation",
    "Provider",
    "Source",
    "Status",
    "compare_pins",
]


class Status(StrEnum):
    """Where a source stands against the revision last accepted for it."""

    UP_TO_DATE = "up_to_date"
    UPDATE_AVAILABLE = "update_available"
    UNPINNED = "unpinned"
    SOURCE_MISSING = "source_missing"
    FETCH_FAILED = "fetch_failed"
    NOT_TRACKABLE = "not_trackable"


@dataclass(frozen=True, slots=True, kw_only=True)
class Source:
    """One upstream and the state last accepted for it, hashable so it can key a cache."""

    url: str
    type: str
    # Not compared: a type spelled out or inferred is observed alike, so shares one reading.
    declared_type: str | None = field(default=None, compare=False)
    track: str | None = None
    accepted: Pin = field(default_factory=Pin)


@dataclass(frozen=True, slots=True, kw_only=True)
class Change:
    """One upstream revision newer than the accepted one."""

    revision: str
    date: str = ""
    author: str = ""
    message: str = ""
    url: str = ""


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    """What a provider found, free of anything about the files that declare the source."""

    status: Status
    reason: str
    current: Pin | None = None
    change_url: str = ""
    changes: tuple[Change, ...] = ()
    # Listing changes is a second request; its failure must not discard the verdict.
    changes_error: str = ""
    # Something wrong with the source that does not change its status.
    warning: str = ""


class Provider(Protocol):
    """One kind of source: what it may declare, and where it stands upstream."""

    def problems(self, source: Source) -> list[str]:
        """What is wrong with the declaration, found without any request."""
        ...

    def observe(self, source: Source, *, details: bool) -> Observation:
        """Where the source stands, with the changes behind a difference if `details`.

        A failure to read the source is an `Observation`, never an exception.
        """
        ...


def compare_pins(accepted: Pin, current: Pin) -> tuple[Status, str]:
    """The status and reason for a source whose current state was read."""
    if accepted.revision is None:
        return Status.UNPINNED, "no_accepted_revision"
    if accepted == current:
        return Status.UP_TO_DATE, "accepted_revision_is_current"
    return Status.UPDATE_AVAILABLE, "accepted_revision_is_not_current"
