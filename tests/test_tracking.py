"""The `tracking` mapping: what parses, and how each wrong shape is reported."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check_licenses
from llmctl.core import provenance as core_provenance

from .support import SKILLS, frontmatter, nest, write

URL = "https://github.com/example/up/blob/main/a.md"
SHA = "0123456789abcdef0123456789abcdef01234567"
GUIDE = "https://github.com/OWNER/REPO/blob/main/docs/guide.md"
GOLDEN = Path(__file__).parent / "golden" / "provenance"
ENTRY = "this entry is not tracked"
FIELD = "the field is ignored, so the source is read without it"
TRACKING = "`tracking` is ignored, so the source reads as not yet checked"


class TrackingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def record(self, entry: str) -> core_provenance.Record:
        body = nest("adaptedFrom", entry)
        return core_provenance.parse(write(self.root, f"{SKILLS}/SKILL.md", frontmatter(body)))

    def tracked(self, tracking: str) -> core_provenance.Record:
        return self.record(f'- url: "{URL}"\n  tracking:{tracking}')

    def tracking(self, record: core_provenance.Record) -> core_provenance.Tracking:
        tracking = record.entries[0].tracking
        if tracking is None:
            self.fail(f"no tracking: {record.malformed}")
        return tracking

    def only_problem(self, record: core_provenance.Record, *parts: str) -> str:
        self.assertEqual(len(record.malformed), 1, record.malformed)
        (problem,) = record.malformed
        for part in parts:
            self.assertIn(part, problem)
        return problem

    def test_every_field_is_read(self) -> None:
        record = self.tracked(
            '\n    type: paged\n    track: releases\n    revision: "95"\n'
            '    attachmentVersions: {"b": 2, "a": 3}'
        )
        self.assertEqual(record.malformed, ())
        self.assertEqual(
            record.entries[0].tracking,
            core_provenance.Tracking(
                type="paged",
                track="releases",
                pin=core_provenance.Pin(revision="95", attachment_versions={"a": 3, "b": 2}),
            ),
        )

    def test_absence_means_not_checked(self) -> None:
        for entry in (f'- "{URL}"', f'- url: "{URL}"'):
            record = self.record(entry)
            self.assertEqual((record.entries[0].tracking, record.malformed), (None, ()), entry)

    def test_a_pin_is_immutable_hashable_and_order_independent(self) -> None:
        versions = {"b": 2, "a": 1}
        pin = core_provenance.Pin(revision="1", attachment_versions=versions)
        versions["a"] = 9
        same = core_provenance.Pin(revision="1", attachment_versions={"a": 1, "b": 2})
        self.assertEqual((pin, hash(pin)), (same, hash(same)))
        with self.assertRaises(TypeError):
            pin.attachment_versions["a"] = 9  # ty: ignore[invalid-assignment]
        other = core_provenance.Pin(revision="1", attachment_versions={"a": 1, "b": 3})
        self.assertNotEqual(pin, other)
        entry = core_provenance.Entry(URL, "object", tracking=core_provenance.Tracking(pin=pin))
        self.assertEqual(len({entry, entry}), 1)

    def test_a_tracking_field_beside_url_is_told_where_it_belongs(self) -> None:
        for name in ("type", "track", "revision", "attachmentVersions"):
            record = self.record(f'- url: "{URL}"\n  {name}: "x"')
            problem = self.only_problem(
                record, f"adaptedFrom -> {URL}", f"`{name}` belongs inside `tracking`"
            )
            self.assertTrue(problem.endswith("the entry is judged without it"), problem)
            self.assertIsNone(record.entries[0].tracking)

    def test_an_attribution_field_inside_tracking_is_told_where_it_belongs(self) -> None:
        for name in ("url", "license", "fidelity", "took"):
            record = self.tracked(f'\n    {name}: "x"\n    revision: "{SHA}"')
            problem = self.only_problem(
                record, f"adaptedFrom -> {URL}", f"`{name}` belongs beside `url`"
            )
            self.assertTrue(problem.endswith(FIELD), problem)
            self.assertEqual(self.tracking(record).pin.revision, SHA, name)

    def test_an_unknown_name_gets_the_allowed_names_and_a_suggestion(self) -> None:
        record = self.tracked(f'\n    revison: "{SHA}"')
        self.only_problem(
            record,
            "unknown field `tracking.revison`",
            "`type`, `track`, `revision`, `attachmentVersions`",
            "did you mean `revision`?",
        )
        self.assertEqual(record.entries[0].tracking, core_provenance.Tracking())

    def test_a_misspelt_tracking_key_is_suggested(self) -> None:
        record = self.record(f'- url: "{URL}"\n  trackng:\n    revision: "{SHA}"')
        self.only_problem(record, "unknown field `trackng`", "did you mean `tracking`?")

    def test_a_wrong_type_is_reported_and_the_rest_is_read(self) -> None:
        for field, value, what in (
            ("type", "[git]", "`tracking.type` is a list"),
            ("type", '""', "`tracking.type` is empty"),
            ("track", "yes", "`tracking.track` is a boolean"),
            ("track", "", "`tracking.track` is empty"),
            ("revision", "{}", "`tracking.revision` is a mapping"),
            ("revision", '"  "', "`tracking.revision` is empty"),
        ):
            other = '\n    type: "web"' if field != "type" else '\n    track: "releases"'
            record = self.tracked(f"{other}\n    {field}: {value}")
            self.assertTrue(self.only_problem(record, what).endswith(FIELD))
            tracking = self.tracking(record)
            self.assertIn("web" if field != "type" else "releases", (tracking.type, tracking.track))

    def test_an_unquoted_numeric_or_date_revision_must_be_quoted(self) -> None:
        for value in ("95", "1.5", "2026-04-20T09:00:00Z"):
            record = self.tracked(f"\n    revision: {value}")
            self.only_problem(record, "`tracking.revision` is a", "quote it")
            self.assertEqual(record.entries[0].tracking, core_provenance.Tracking(), value)

    def test_bad_attachment_versions_discard_the_whole_field(self) -> None:
        for value, what in (
            ("[1]", "is a list, not a mapping"),
            ("", "is empty, not a mapping"),
            ("{64749645: 3}", "the ID `64749645`"),
            ('{"": 3}', "the ID ``"),
            ('{"a": 0}', "version `0`"),
            ('{"a": -1}', "version `-1`"),
            ('{"a": "3"}', "version `3`"),
            ('{"a": true}', "version `True`"),
            ('{"a": 1.5}', "version `1.5`"),
        ):
            record = self.tracked(f'\n    revision: "1"\n    attachmentVersions: {value}')
            self.assertTrue(self.only_problem(record, what).endswith(FIELD))
            self.assertEqual(self.tracking(record).pin, core_provenance.Pin(revision="1"), value)
        record = self.tracked('\n    attachmentVersions: {"a": 1, "b": 0}')
        self.assertEqual(record.entries[0].tracking, core_provenance.Tracking())

    def test_tracking_must_be_a_non_empty_mapping(self) -> None:
        for value, what in (
            ("", "is empty"),
            (" {}", "is empty"),
            (" []", "is empty"),
            (f' "{SHA}"', "is a string"),
            (" [releases]", "is a list"),
            (" 3", "is a number"),
        ):
            record = self.tracked(value)
            problem = self.only_problem(record, f"adaptedFrom -> {URL}: `tracking` {what}")
            self.assertTrue(problem.endswith(TRACKING), problem)
            self.assertIsNone(record.entries[0].tracking, value)

    def test_tracking_on_an_entry_without_a_url_drops_the_entry(self) -> None:
        record = self.record(f'- tracking:\n    revision: "{SHA}"')
        self.assertEqual(record.entries, ())
        self.assertTrue(self.only_problem(record, "has an entry with no url").endswith(ENTRY))
        record = self.record('- url: "not a url"\n  tracking: {}')
        self.assertEqual(record.entries, ())
        self.assertTrue(self.only_problem(record, "not one absolute http(s) URL").endswith(ENTRY))

    def test_the_licences_gate_fails_and_names_the_file(self) -> None:
        # MIT, so the licence obligation of an adaptedFrom entry adds no second error.
        self.record(f'- url: "{URL}"\n  license: MIT\n  tracking:\n    revision: 95')
        report = check_licenses.check(self.root)
        ((path, message),) = report.errors
        self.assertEqual(path, f"{SKILLS}/SKILL.md")
        self.assertIn(URL, message)


class GoldenParsingTest(unittest.TestCase):
    def entries(self, name: str) -> tuple[core_provenance.Entry, ...]:
        record = core_provenance.parse(GOLDEN / name)
        self.assertEqual(record.malformed, ())
        return record.entries

    def test_a_pinned_bare_url(self) -> None:
        pin = core_provenance.Pin(revision=SHA)
        self.assertEqual(
            self.entries("pin-a.md"),
            (
                core_provenance.Entry(
                    GUIDE,
                    "object",
                    core_provenance.ADAPTED,
                    tracking=core_provenance.Tracking(pin=pin),
                ),
            ),
        )

    def test_a_tracked_object_beside_a_bare_url(self) -> None:
        tracking = core_provenance.Tracking(track="releases", pin=core_provenance.Pin(revision=SHA))
        self.assertEqual(
            self.entries("pin-b.md"),
            (
                core_provenance.Entry(
                    GUIDE,
                    "object",
                    core_provenance.BINDING,
                    "MIT",
                    "partly-derived",
                    "The review checklist.",
                    tracking,
                ),
                core_provenance.Entry(
                    "https://github.com/OWNER/OTHER", "string", core_provenance.BINDING
                ),
            ),
        )

    def test_integer_versions_with_attachments(self) -> None:
        pin = core_provenance.Pin(revision="95", attachment_versions={"64749645": 3, "64913464": 2})
        self.assertEqual(
            self.entries("pin-c.md"),
            (
                core_provenance.Entry(
                    "https://example.com/pages/12345",
                    "object",
                    core_provenance.BINDING,
                    "NONE",
                    "structural-echo",
                    "The section order.",
                    core_provenance.Tracking(type="paged", pin=pin),
                ),
            ),
        )
