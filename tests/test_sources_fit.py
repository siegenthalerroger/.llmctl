"""The provider interface fits integer versions with separately versioned attachments."""

from __future__ import annotations

import unittest

from llmctl.core import provenance as core_provenance
from llmctl.core.pin_writer import with_pin
from llmctl.core.provenance import Entry
from llmctl.core.tracking import Pin, Tracking
from llmctl.sources import registry
from llmctl.sources.base import Observation, Source, Status, compare_pins

URL = "https://example.com/pages/12345"
ACCEPTED = Pin(revision="95", attachment_versions={"64749645": 3, "64913464": 2})


class PagedProvider:
    """A kind of source that exists only here: numbered page versions with attachments."""

    def __init__(self, current: Pin) -> None:
        self.current = current

    def problems(self, source: Source) -> list[str]:
        revision = source.accepted.revision
        if revision is None or revision.isdigit():
            return []
        return [f"`revision` is `{revision}`, not a page version"]

    def observe(self, source: Source, *, details: bool) -> Observation:  # noqa: ARG002
        status, reason = compare_pins(source.accepted, self.current)
        return Observation(status=status, reason=reason, current=self.current)


class PagedProviderFitTest(unittest.TestCase):
    entry = Entry(URL, "object", "authoritativeSpec", tracking=Tracking(type="paged", pin=ACCEPTED))

    def observe(self, current: Pin) -> Observation:
        providers = {"paged": PagedProvider(current)}
        source = registry.source_for(self.entry)
        self.assertEqual(registry.entry_problems(self.entry.kind, source, providers), [])
        return registry.observe(source, providers, details=False)

    def test_the_same_page_and_attachment_versions_are_up_to_date(self) -> None:
        reordered = Pin(revision="95", attachment_versions={"64913464": 2, "64749645": 3})
        self.assertEqual(self.observe(reordered).status, Status.UP_TO_DATE)

    def test_changing_only_one_attachment_version_is_an_update(self) -> None:
        current = Pin(revision="95", attachment_versions={"64749645": 4, "64913464": 2})
        seen = self.observe(current)
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
        self.assertEqual(seen.current, current)

    def test_the_pin_survives_the_writer_and_still_detects_an_attachment_change(self) -> None:
        unpinned = (
            "---\nmetadata:\n  provenance:\n    authoritativeSpec:\n"
            f'      - url: "{URL}"\n        tracking:\n          type: paged\n---\n'
        )
        written = with_pin(unpinned, kind=core_provenance.BINDING, url=URL, pin=ACCEPTED)
        (entry,) = core_provenance.parse_text(written, "page.md").entries
        self.assertEqual(entry.tracking, Tracking(type="paged", pin=ACCEPTED))

        changed = Pin(revision="95", attachment_versions={"64749645": 3, "64913464": 3})
        seen = registry.observe(
            registry.source_for(entry), {"paged": PagedProvider(changed)}, details=False
        )
        self.assertEqual(seen.status, Status.UPDATE_AVAILABLE)
