"""Which provider reads a source: the one place types are inferred and registered."""

from __future__ import annotations

from collections.abc import Callable, Mapping

import httpx

from llmctl.core import github as core_github
from llmctl.core.provenance import Entry
from llmctl.core.shape_messages import allowed_names, did_you_mean
from llmctl.core.tracking import Pin

from .base import Observation, Provider, Source, Status
from .git import DEFAULT_MAX_CHANGES, GitProvider, is_github, names_repository_content
from .web import WebProvider

__all__ = [
    "GIT",
    "PROVIDERS",
    "UNKNOWN",
    "WEB",
    "create_providers",
    "entry_problems",
    "observe",
    "offline_providers",
    "provider_for",
    "source_for",
]

GIT = "git"
WEB = "web"
# A declared type saying no provider reads the source; it stays listed and takes no pin.
UNKNOWN = "unknown"

Factory = Callable[[core_github.GitHub, httpx.Client, int], Provider]

PROVIDERS: Mapping[str, Factory] = {
    GIT: lambda github, _http, max_changes: GitProvider(github, max_changes=max_changes),
    WEB: lambda _github, http, _max_changes: WebProvider(http),
}


def create_providers(
    github: core_github.GitHub,
    http: httpx.Client,
    *,
    max_changes: int = DEFAULT_MAX_CHANGES,
) -> dict[str, Provider]:
    """One provider of each registered type, over the clients given."""
    return {name: factory(github, http, max_changes) for name, factory in PROVIDERS.items()}


def offline_providers() -> dict[str, Provider]:
    """Providers for checking declarations only: `problems` makes no request."""
    return create_providers(core_github.GitHub(), httpx.Client())


def _declared_type(entry: Entry) -> str | None:
    return entry.tracking.type if entry.tracking else None


def _source_type(entry: Entry) -> str:
    # `web` is only the fallback, so a declaration overrides it; on GitHub the URL wins,
    # except that one the git provider cannot read may be declared as read by nothing.
    url = entry.url or ""
    declared = _declared_type(entry)
    if is_github(url) and (declared != UNKNOWN or names_repository_content(url)):
        return GIT
    return declared or WEB


def source_for(entry: Entry) -> Source:
    """The entry as a provider reads it."""
    tracking = entry.tracking
    return Source(
        url=entry.url or "",
        type=_source_type(entry),
        track=tracking.track if tracking else None,
        accepted=tracking.pin if tracking else Pin(),
    )


def provider_for(entry: Entry, providers: Mapping[str, Provider]) -> Provider | None:
    """The provider that reads the entry, or None when none does."""
    return providers.get(_source_type(entry))


def observe(source: Source, providers: Mapping[str, Provider], *, details: bool) -> Observation:
    """Where the source stands, including a source that no provider reads."""
    provider = providers.get(source.type)
    if provider is None:
        return Observation(status=Status.NOT_TRACKABLE, reason="type_has_no_provider")
    return provider.observe(source, details=details)


def entry_problems(entry: Entry, providers: Mapping[str, Provider]) -> list[str]:
    """Everything wrong with how the entry is tracked, found without any request."""
    declared = _declared_type(entry)
    source = source_for(entry)
    provider = provider_for(entry, providers)
    found = []
    if declared and declared != UNKNOWN and declared not in providers:
        allowed = (*providers, UNKNOWN)
        found.append(
            f"unknown type `{declared}` (allowed: {allowed_names(allowed)}"
            f"{did_you_mean(declared, allowed)})"
        )
    if declared and source.type == GIT and declared != GIT:
        found.append(f"type `{declared}` contradicts the URL, which is a `{GIT}` source")
    if provider:
        found += provider.problems(source)
    elif source.type == UNKNOWN:
        found += _unread_problems(source)
    return [f"{entry.kind} -> {source.url}: {problem}" for problem in found]


def _unread_problems(source: Source) -> list[str]:
    found = []
    if source.accepted != Pin():
        found.append(f"a source of type `{UNKNOWN}` takes no pin")
    if source.track is not None:
        found.append(f"a source of type `{UNKNOWN}` takes no `track`")
    return found
