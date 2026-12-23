"""The `tracking` mapping of a provenance entry: what was last checked, and how to read it.

Shape only -- field names, value types and placement. Which providers exist, and what a
revision looks like to each, are questions for the layers above.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from .shape_messages import allowed_names, did_you_mean, kind_of

__all__ = [
    "ATTRIBUTION_FIELDS",
    "TRACKING_FIELDS",
    "Pin",
    "Tracking",
    "parse_tracking",
]

ATTRIBUTION_FIELDS = ("url", "license", "fidelity", "took")
TRACKING_FIELDS = ("type", "track", "revision", "attachmentVersions")

_IGNORED_TRACKING = "`tracking` is ignored, so the source reads as not yet checked"
_IGNORED_FIELD = "the field is ignored, so the source is read without it"


@dataclass(frozen=True, slots=True, kw_only=True)
class Pin:
    """The state of a source that was last accepted or is current now."""

    revision: str | None = None
    attachment_versions: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        versions = MappingProxyType(dict(sorted(self.attachment_versions.items())))
        object.__setattr__(self, "attachment_versions", versions)

    # A mapping is unhashable, and pins are part of the audit's cache key.
    def __hash__(self) -> int:
        return hash((self.revision, tuple(self.attachment_versions.items())))


@dataclass(frozen=True, slots=True, kw_only=True)
class Tracking:
    """What an entry's `tracking` mapping declares."""

    type: str | None = None
    track: str | None = None
    pin: Pin = field(default_factory=Pin)


def parse_tracking(value: object, where: str) -> tuple[Tracking | None, list[str]]:
    """The `tracking` value of the entry `where` names, and every problem in it.

    A value that is not a non-empty mapping yields no `Tracking`. A bad field inside a
    mapping is reported and ignored while the rest is read, so one mistake does not drop
    the source from the drift audit. A bad attachment version discards all of
    `attachmentVersions`, because a partial set would compare as a change.
    """
    if not isinstance(value, dict) or not value:
        what = "empty" if value in (None, {}, [], "") else kind_of(value)
        return None, [
            f"{where}: `tracking` is {what}, not a mapping of "
            f"{allowed_names(TRACKING_FIELDS)} - {_IGNORED_TRACKING}"
        ]
    problems = [_misplaced_or_unknown(name) for name in value if name not in TRACKING_FIELDS]
    strings: dict[str, str] = {}
    for name in ("type", "track", "revision"):
        if name not in value:
            continue
        text, problem = _string(name, value[name])
        if problem:
            problems.append(problem)
        else:
            strings[name] = text
    versions: dict[str, int] = {}
    if "attachmentVersions" in value:
        versions, found = _attachment_versions(value["attachmentVersions"])
        problems += found
    pin = Pin(revision=strings.get("revision"), attachment_versions=versions)
    tracking = Tracking(type=strings.get("type"), track=strings.get("track"), pin=pin)
    return tracking, [f"{where}: {problem} - {_IGNORED_FIELD}" for problem in problems]


def _misplaced_or_unknown(name: object) -> str:
    if name in ATTRIBUTION_FIELDS:
        return f"`{name}` belongs beside `url`, not inside `tracking`"
    return (
        f"unknown field `tracking.{name}` (allowed: {allowed_names(TRACKING_FIELDS)}"
        f"{did_you_mean(name, TRACKING_FIELDS)})"
    )


def _string(name: str, raw: object) -> tuple[str, str | None]:
    if isinstance(raw, str) and raw.strip():
        return raw.strip(), None
    if raw is None or isinstance(raw, str):
        return "", f"`tracking.{name}` is empty, not a non-empty string"
    quote = "" if isinstance(raw, (list, dict)) else "; quote it"
    return "", f"`tracking.{name}` is {kind_of(raw)}, not a string{quote}"


def _attachment_versions(raw: object) -> tuple[dict[str, int], list[str]]:
    if not isinstance(raw, dict):
        return {}, [f"`tracking.attachmentVersions` is {kind_of(raw)}, not a mapping of IDs"]
    versions: dict[str, int] = {}
    problems = []
    for key, version in raw.items():
        if not isinstance(key, str) or not key.strip():
            problems.append(
                f"`tracking.attachmentVersions` has the ID `{key}`, not a non-empty string; "
                "quote it"
            )
        # `type` rather than `isinstance`: a boolean is an int and is not a version.
        elif type(version) is not int or version < 1:
            problems.append(
                f"`tracking.attachmentVersions` gives `{key}` the version `{version}`, "
                "not a positive integer"
            )
        else:
            versions[key] = version
    return ({} if problems else versions), problems
