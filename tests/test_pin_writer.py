from __future__ import annotations

import difflib
import os
import re
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from llmctl.core import provenance as core_provenance
from llmctl.core.pin_writer import PinError, with_pin, write_pin

REPOSITORY = Path(__file__).resolve().parents[1]
GOLDEN = Path(__file__).parent / "golden" / "provenance"
GUIDE = "https://github.com/OWNER/REPO/blob/main/docs/guide.md"
OTHER = "https://github.com/OWNER/OTHER"
PAGE = "https://example.com/pages/12345"
REVISION = "0123456789abcdef0123456789abcdef01234567"
PIN = core_provenance.Pin(revision=REVISION)
PAGE_PIN = core_provenance.Pin(revision="95", attachment_versions={"64749645": 3, "64913464": 2})


def document(provenance: str) -> str:
    return (
        '---\nname: sample\ndescription: "Sample."\nmetadata:\n  provenance:\n'
        f"{provenance}---\n\n# Sample\n"
    )


def golden(name: str) -> str:
    with (GOLDEN / name).open(encoding="utf-8", newline="") as file:
        return file.read()


def changed_lines(before: str, after: str) -> list[tuple[int, int]]:
    """The half-open ranges of `before`'s lines that differ, insertions being empty."""
    matcher = difflib.SequenceMatcher(
        None, before.splitlines(keepends=True), after.splitlines(keepends=True), autojunk=False
    )
    return [(i1, i2) for tag, i1, i2, _, _ in matcher.get_opcodes() if tag != "equal"]


def entry_extent(text: str, kind: str, url: str) -> tuple[int, int]:
    """The offsets of the lines that declare `url` under `kind`: its own line and every
    deeper-indented one, without trailing blank or comment lines."""
    lines = text.splitlines(keepends=True)
    key = next(i for i, line in enumerate(lines) if line.strip().startswith(f"{kind}:"))
    declares = re.compile(rf"""(-|url:|{kind}:)\s+["']?{re.escape(url)}["']?\s*(#.*)?$""")
    first = next(i for i in range(key, len(lines)) if declares.search(lines[i].rstrip()))
    while lines[first].lstrip().startswith("url:"):
        first -= 1
    indent = len(lines[first]) - len(lines[first].lstrip())
    stop = first + 1
    for i in range(first + 1, len(lines)):
        content = lines[i].strip()
        if not content or content.startswith("#"):
            continue
        if len(lines[i]) - len(lines[i].lstrip()) <= indent:
            break
        stop = i + 1
    return len("".join(lines[:first])), len("".join(lines[:stop]))


def assert_only_the_entry_changed(
    case: unittest.TestCase, before: str, after: str, kind: str, url: str
) -> None:
    """`after` is `before` with one stretch inside the entry replaced, and within it only
    the line naming the URL and the pin fields are rewritten."""
    start, end = entry_extent(before, kind, url)
    head, tail = before[:start], before[end:]
    case.assertTrue(after.startswith(head), "changed a byte above the entry")
    case.assertTrue(after.endswith(tail), "changed a byte below the entry")
    case.assertGreaterEqual(len(after), len(head) + len(tail))
    old = before[start:end].splitlines(keepends=True)
    new = after[start : len(after) - len(tail)].splitlines(keepends=True)
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for line in old[i1:i2]:
            case.assertTrue(
                url in line or line.strip().startswith(("revision:", "attachmentVersions:")),
                f"rewrote or dropped a line of the entry: {line!r}",
            )
        for line in new[j1:j2]:
            case.assertTrue(
                url in line
                or line.strip().startswith(("tracking:", "revision:", "attachmentVersions:")),
                f"added an unexpected line: {line!r}",
            )


class WritingCase(unittest.TestCase):
    def assert_written(
        self,
        before: str,
        expected: str,
        *,
        first: str,
        last: str | None = None,
        kind: str = core_provenance.ADAPTED,
        url: str = GUIDE,
        pin: core_provenance.Pin = PIN,
    ) -> None:
        """Writing gives `expected`, touching only the entry's lines `first` to `last`,
        each named by a piece of text on it."""
        after = with_pin(before, kind=kind, url=url, pin=pin)
        self.assertEqual(expected, after)
        lines = before.splitlines(keepends=True)
        start = next(i for i, line in enumerate(lines) if first in line)
        stop = next(i for i in range(start, len(lines)) if (last or first) in lines[i]) + 1
        for i1, i2 in changed_lines(before, after):
            self.assertGreaterEqual(i1, start, "changed a line above the entry")
            self.assertLessEqual(i2, stop, "changed a line below the entry")
        self.assertEqual(after, with_pin(after, kind=kind, url=url, pin=pin))


class GoldenTest(WritingCase):
    def test_a_from_a_list_item(self) -> None:
        before = document(f'    adaptedFrom:\n      - "{GUIDE}"\n')
        self.assert_written(before, golden("pin-a.md"), first=GUIDE)

    def test_a_from_an_inline_url(self) -> None:
        before = document(f'    adaptedFrom: "{GUIDE}"\n')
        self.assert_written(before, golden("pin-a.md"), first=GUIDE)

    def test_b_from_an_authored_track(self) -> None:
        before = self.sample_b("          track: releases\n")
        self.assert_written(
            before,
            golden("pin-b.md"),
            first=GUIDE,
            last="track: releases",
            kind=core_provenance.BINDING,
        )

    def test_b_from_an_older_revision(self) -> None:
        before = self.sample_b('          track: releases\n          revision: "old"\n')
        self.assert_written(
            before, golden("pin-b.md"), first=GUIDE, last='"old"', kind=core_provenance.BINDING
        )

    def test_c(self) -> None:
        before = document(
            f'    authoritativeSpec:\n      - url: "{PAGE}"\n        license: NONE\n'
            '        fidelity: structural-echo\n        took: "The section order."\n'
            "        tracking:\n          type: paged\n"
        )
        self.assert_written(
            before,
            golden("pin-c.md"),
            first=PAGE,
            last="type: paged",
            kind=core_provenance.BINDING,
            url=PAGE,
            pin=PAGE_PIN,
        )

    @staticmethod
    def sample_b(tracking: str) -> str:
        return document(
            f'    authoritativeSpec:\n      - url: "{GUIDE}"\n        license: MIT\n'
            '        fidelity: partly-derived\n        took: "The review checklist."\n'
            f'        tracking:\n{tracking}      - "{OTHER}"\n'
        )


class WriterTest(WritingCase):
    def assert_pins(self, provenance: str, expected: str, **kwargs: Any) -> None:
        self.assert_written(document(provenance), document(expected), **kwargs)

    def test_quoting_of_a_bare_url(self) -> None:
        for authored in (GUIDE, f"'{GUIDE}'", f'"{GUIDE}"'):
            with self.subTest(authored=authored):
                self.assert_pins(
                    f"    adaptedFrom:\n      - {authored}\n",
                    f'    adaptedFrom:\n      - url: "{GUIDE}"\n        tracking:\n'
                    f'          revision: "{REVISION}"\n',
                    first=GUIDE,
                )
                self.assert_pins(
                    f"    adaptedFrom: {authored}\n",
                    f'    adaptedFrom:\n      - url: "{GUIDE}"\n        tracking:\n'
                    f'          revision: "{REVISION}"\n',
                    first=GUIDE,
                )

    def test_object_without_tracking(self) -> None:
        self.assert_pins(
            f"    adaptedFrom:\n      - url: {GUIDE}\n        license: MIT\n      - {OTHER}\n",
            f"    adaptedFrom:\n      - url: {GUIDE}\n        license: MIT\n"
            f'        tracking:\n          revision: "{REVISION}"\n      - {OTHER}\n',
            first=GUIDE,
            last="license: MIT",
        )

    def test_block_scalar_took(self) -> None:
        took = "        took: >-\n          Two\n          lines.\n"
        self.assert_pins(
            f"    adaptedFrom:\n      - url: {GUIDE}\n{took}\n  other: 1\n",
            f"    adaptedFrom:\n      - url: {GUIDE}\n{took}        tracking:\n"
            f'          revision: "{REVISION}"\n\n  other: 1\n',
            first=GUIDE,
            last="lines.",
        )

    def test_indentation_is_the_files_own(self) -> None:
        before = f"---\nmetadata:\n    provenance:\n        adaptedFrom:\n        - {GUIDE}\n---\n"
        expected = (
            "---\nmetadata:\n    provenance:\n        adaptedFrom:\n"
            f'        - url: "{GUIDE}"\n          tracking:\n'
            f'              revision: "{REVISION}"\n---\n'
        )
        self.assert_written(before, expected, first=GUIDE)

    def test_existing_pin_replaced_and_type_and_track_kept(self) -> None:
        entry = (
            f"    adaptedFrom:\n      - url: {GUIDE}\n        tracking:\n"
            "          type: git\n          revision: {}  # reviewed\n"
            "          track: releases\n        license: MIT\n"
        )
        self.assert_pins(
            entry.format("'old'"),
            entry.format(f'"{REVISION}"'),
            first="revision",
        )

    def test_tracking_without_a_revision_gets_one(self) -> None:
        entry = (
            f"    adaptedFrom:\n      - url: {GUIDE}\n        tracking:\n"
            "          type: git\n{}          track: releases\n"
        )
        before = document(entry.format(""))
        after = with_pin(before, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN)
        self.assertEqual(document(entry.format("") + f'          revision: "{REVISION}"\n'), after)
        assert_only_the_entry_changed(self, before, after, core_provenance.ADAPTED, GUIDE)

    def test_revision_is_added_above_existing_attachment_versions(self) -> None:
        head = f"    adaptedFrom:\n      - url: {PAGE}\n        tracking:\n"
        self.assert_pins(
            f'{head}          attachmentVersions: {{"1": 1}}\n',
            f'{head}          revision: "95"\n'
            '          attachmentVersions: {"64749645": 3, "64913464": 2}\n',
            first="attachmentVersions",
            url=PAGE,
            pin=PAGE_PIN,
        )

    def test_attachment_versions_are_added_replaced_and_removed(self) -> None:
        head = f"    adaptedFrom:\n      - url: {PAGE}\n        tracking:\n"
        revision = '          revision: "95"\n'
        versions = '          attachmentVersions: {"64749645": 3, "64913464": 2}\n'
        self.assert_pins(
            head + revision,
            head + revision + versions,
            first="revision",
            url=PAGE,
            pin=PAGE_PIN,
        )
        self.assert_pins(
            f'{head}{revision}          attachmentVersions:\n            "1": 1\n',
            head + revision + versions,
            first="attachmentVersions",
            last='"1": 1',
            url=PAGE,
            pin=PAGE_PIN,
        )
        self.assert_pins(
            head + revision + versions,
            head + revision,
            first="attachmentVersions",
            url=PAGE,
            pin=core_provenance.Pin(revision="95"),
        )

    def test_comments_are_kept(self) -> None:
        entry = (
            "    adaptedFrom:\n      # above\n      - {}  # trailing\n{}"
            f"      # between\n      - {OTHER}\n"
        )
        self.assert_pins(
            entry.format(GUIDE, ""),
            entry.format(
                f'url: "{GUIDE}"', f'        tracking:\n          revision: "{REVISION}"\n'
            ),
            first=GUIDE,
        )

    def test_comment_beside_an_inline_url_stays_on_the_key_line(self) -> None:
        self.assert_pins(
            f'    adaptedFrom: "{GUIDE}"  # why\n',
            f'    adaptedFrom:  # why\n      - url: "{GUIDE}"\n        tracking:\n'
            f'          revision: "{REVISION}"\n',
            first=GUIDE,
        )

    def test_url_is_matched_with_its_fragment(self) -> None:
        self.assert_pins(
            f"    adaptedFrom:\n      - {GUIDE}#L1\n      - {GUIDE}\n",
            f'    adaptedFrom:\n      - {GUIDE}#L1\n      - url: "{GUIDE}"\n'
            f'        tracking:\n          revision: "{REVISION}"\n',
            first=f"- {GUIDE}\n",
        )

    def test_crlf(self) -> None:
        for name, provenance in (
            ("item", f'    adaptedFrom:\n      - "{GUIDE}"\n'),
            ("inline", f'    adaptedFrom: "{GUIDE}"\n'),
        ):
            with self.subTest(name):
                self.assert_written(
                    document(provenance).replace("\n", "\r\n"),
                    golden("pin-a.md").replace("\n", "\r\n"),
                    first=GUIDE,
                )

    def test_mixed_line_endings_follow_the_edited_line(self) -> None:
        before = document(f"    adaptedFrom:\n      - {GUIDE}\n").replace(
            "# Sample\n", "# Sample\r\n"
        )
        expected = golden("pin-a.md").replace("# Sample\n", "# Sample\r\n")
        self.assert_written(before, expected, first=GUIDE)

    def test_inserted_lines_take_the_ending_of_the_line_they_follow(self) -> None:
        before = document(f"    adaptedFrom:\n      - url: {PAGE}\n        license: MIT\n")
        before = before.replace("license: MIT\n", "license: MIT\r\n")
        self.assert_written(
            before,
            before.replace("MIT\r\n", 'MIT\r\n        tracking:\r\n          revision: "95"\r\n'),
            first="license",
            url=PAGE,
            pin=core_provenance.Pin(revision="95"),
        )

    def test_a_current_pin_is_still_put_in_the_canonical_layout(self) -> None:
        head = f"    adaptedFrom:\n      - url: {PAGE}\n        tracking:\n"
        canonical = (
            '          revision: "95"\n'
            '          attachmentVersions: {"64749645": 3, "64913464": 2}\n'
        )
        for name, authored, first, last in (
            ("unquoted", canonical.replace('"95"', "a95"), "revision", None),
            ("single-quoted", canonical.replace('"95"', "'95'"), "revision", None),
            (
                "block",
                '          revision: "95"\n          attachmentVersions:\n'
                '            "64749645": 3\n            "64913464": 2\n',
                "attachmentVersions",
                '"64913464": 2',
            ),
        ):
            with self.subTest(name):
                revision = "a95" if name == "unquoted" else "95"
                pin = core_provenance.Pin(
                    revision=revision, attachment_versions=PAGE_PIN.attachment_versions
                )
                self.assert_pins(
                    head + authored,
                    head + canonical.replace('"95"', f'"{revision}"'),
                    first=first,
                    last=last,
                    url=PAGE,
                    pin=pin,
                )

    def test_a_current_pin_that_cannot_be_rewritten_is_left_alone(self) -> None:
        for authored in (
            f'    adaptedFrom:\n      - {{url: "{GUIDE}", tracking: {{revision: a1}}}}\n',
            f"    adaptedFrom:\n      - url: {GUIDE}\n        tracking: {{revision: a1}}\n",
        ):
            with self.subTest(authored=authored):
                before = document(authored)
                pin = core_provenance.Pin(revision="a1")
                self.assertEqual(
                    before, with_pin(before, kind=core_provenance.ADAPTED, url=GUIDE, pin=pin)
                )

    def test_non_ascii_text_and_no_final_newline(self) -> None:
        before = document(
            f'    adaptedFrom:\n      - url: {GUIDE}\n        took: "Überblick — 😀"\n'
        ).removesuffix("\n")
        expected = before.replace(
            '😀"\n', f'😀"\n        tracking:\n          revision: "{REVISION}"\n'
        )
        self.assert_written(before, expected, first=GUIDE, last="took")

    def test_a_written_pin_parses_back(self) -> None:
        before = document(f"    adaptedFrom:\n      - {PAGE}\n")
        after = with_pin(before, kind=core_provenance.ADAPTED, url=PAGE, pin=PAGE_PIN)
        entry = core_provenance.parse_text(after, "SKILL.md").entries[0]
        self.assertEqual(core_provenance.Tracking(pin=PAGE_PIN), entry.tracking)


class RefusalTest(unittest.TestCase):
    def assert_refused(
        self, provenance: str, reason: str, *, url: str = GUIDE, pin: core_provenance.Pin = PIN
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "SKILL.md"
            path.write_text(document(provenance), encoding="utf-8")
            with self.assertRaisesRegex(PinError, reason) as raised:
                write_pin(path, kind=core_provenance.ADAPTED, url=url, pin=pin)
            self.assertEqual(document(provenance), path.read_text(encoding="utf-8"))
        for part in (str(path), core_provenance.ADAPTED, url):
            self.assertIn(part, str(raised.exception))

    def test_malformed_provenance(self) -> None:
        self.assert_refused(
            f"    adaptedFrom:\n      - url: {GUIDE}\n        licence: MIT\n", "malformed"
        )

    def test_missing_declaration(self) -> None:
        self.assert_refused(f"    adaptedFrom:\n      - {OTHER}\n", "no such declaration")
        self.assert_refused(f"    authoritativeSpec:\n      - {GUIDE}\n", "no such declaration")

    def test_repeated_declaration(self) -> None:
        self.assert_refused(f"    adaptedFrom:\n      - {GUIDE}\n      - {GUIDE}\n", "2 times")

    def test_flow_list(self) -> None:
        self.assert_refused(f'    adaptedFrom: ["{GUIDE}", "{OTHER}"]\n', "flow style")

    def test_flow_entry(self) -> None:
        self.assert_refused(
            f'    adaptedFrom:\n      - {{url: "{GUIDE}"}}\n', "the entry is in flow style"
        )

    def test_flow_tracking(self) -> None:
        self.assert_refused(
            f'    adaptedFrom:\n      - url: {GUIDE}\n        tracking: {{revision: "x"}}\n',
            "`tracking` is in flow style",
        )

    def test_flow_provenance(self) -> None:
        text = f'---\nmetadata:\n  provenance: {{adaptedFrom: "{GUIDE}"}}\n---\n'
        with self.assertRaisesRegex(PinError, "`provenance` is in flow style"):
            with_pin(text, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN)

    def test_url_from_a_merge_key(self) -> None:
        self.assert_refused(
            f"    adaptedFrom:\n      - <<: *base\n  base: &base\n    url: {GUIDE}\n",
            "malformed|no place",
        )
        text = (
            f"---\nbase: &base\n  url: {GUIDE}\nmetadata:\n  provenance:\n"
            "    adaptedFrom:\n      - <<: *base\n---\n"
        )
        with self.assertRaisesRegex(PinError, "shares the YAML node `&base`"):
            with_pin(text, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN)
        self.assert_refused(f"    adaptedFrom:\n      - <<: {{url: {GUIDE}}}\n", "no place")

    def test_tracking_aliased_from_outside_the_entry(self) -> None:
        text = (
            "---\nshared: &t\n  type: git\nmetadata:\n  provenance:\n"
            f"    adaptedFrom:\n      - url: {GUIDE}\n        tracking: *t\n---\n"
        )
        with self.assertRaisesRegex(PinError, "shares the YAML node"):
            with_pin(text, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN)

    def test_entry_or_list_aliased_from_elsewhere(self) -> None:
        for shared, declared in (
            (f"u: &a {GUIDE}\n", "    adaptedFrom:\n      - *a\n"),
            (f"u: &a\n  url: {GUIDE}\n", "    adaptedFrom:\n      - *a\n"),
            (f"u: &a\n  - {GUIDE}\n", "    adaptedFrom: *a\n"),
            (f"u: &a {GUIDE}\n", "    adaptedFrom: *a\n"),
            (f"u: &a {GUIDE}\n", "    adaptedFrom:\n      - url: *a\n"),
        ):
            with self.subTest(declared=declared, shared=shared):
                text = f"---\n{shared}metadata:\n  provenance:\n{declared}---\n"
                with self.assertRaisesRegex(PinError, "shares the YAML node"):
                    with_pin(text, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN)

    def test_pin_without_a_revision(self) -> None:
        self.assert_refused(
            f"    adaptedFrom:\n      - {GUIDE}\n", "no revision", pin=core_provenance.Pin()
        )

    def test_removal_that_would_drop_a_comment(self) -> None:
        self.assert_refused(
            f"    adaptedFrom:\n      - url: {GUIDE}\n        tracking:\n"
            '          revision: "a"\n          attachmentVersions: {"1": 1}  # why\n',
            "drop a comment",
        )


class WritePinTest(unittest.TestCase):
    def test_second_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "SKILL.md"
            path.write_bytes(
                document(f"    adaptedFrom:\n      - {GUIDE}\n").replace("\n", "\r\n").encode()
            )
            self.assertTrue(write_pin(path, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN))
            written = path.read_bytes()
            self.assertEqual(golden("pin-a.md").replace("\n", "\r\n").encode(), written)
            os.utime(path, ns=(0, 0))
            self.assertFalse(write_pin(path, kind=core_provenance.ADAPTED, url=GUIDE, pin=PIN))
            self.assertEqual(0, path.stat().st_mtime_ns)
            self.assertEqual(written, path.read_bytes())


class RepositoryTest(unittest.TestCase):
    """Every declaration in the tree can be pinned; nothing is written to disk."""

    def test_every_declaration(self) -> None:
        pin = core_provenance.Pin(revision="0" * 40)
        refused: dict[str, str] = {}
        pinned = 0
        for path in core_provenance.iter_files(REPOSITORY):
            with Path(path).open(encoding="utf-8", newline="") as file:
                original = file.read()
            entries = core_provenance.parse(path).entries
            text = original
            for entry in entries:
                url = str(entry.url)
                try:
                    after = with_pin(text, kind=entry.kind, url=url, pin=pin)
                except PinError as err:
                    refused[f"{path}: {url}"] = str(err)
                    continue
                assert_only_the_entry_changed(self, text, after, entry.kind, url)
                text = after
                pinned += 1
            expected = tuple(
                replace(
                    entry,
                    form="object",
                    tracking=replace(entry.tracking or core_provenance.Tracking(), pin=pin),
                )
                for entry in entries
            )
            self.assertEqual(expected, core_provenance.parse_text(text, path).entries, path)
        self.assertEqual({}, refused)
        self.assertGreater(pinned, 0)


if __name__ == "__main__":
    unittest.main()
