"""The shared parser: the defaults it applies and how a block fails loudly."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check_frontmatter, check_licenses
from llmctl.core import provenance as core_provenance
from llmctl.core.markdown_frontmatter import frontmatter_block

from .support import SKILLS, block, frontmatter, nest, write

URL = "https://github.com/example/up/blob/main/a.md"
FIELDS = ("url", "license", "fidelity", "took")
# What each malformed message must end with: the cost of the mistake, not a generic tail.
BLOCK = "nothing in it is tracked"
ENTRY = "this entry is not tracked"
FIELD = "the field is ignored, so the entry is judged without it"


class ProvenanceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def record(self, body: str, **kwargs: str) -> core_provenance.Record:
        return core_provenance.parse(
            write(self.root, f"{SKILLS}/SKILL.md", frontmatter(body, **kwargs))
        )

    def entries(self, body: str) -> list[core_provenance.Entry]:
        return list(self.record(body).entries)

    def test_fidelity_defaults_depend_on_the_key(self) -> None:
        # A bare adaptedFrom URL is a whole-file derivation; a bare authoritativeSpec URL, or
        # an object under it that states no fidelity, is a citation that attaches no terms.
        adapted = self.entries(block("adaptedFrom", URL))
        cited = self.entries(block("authoritativeSpec", URL))
        unstated = self.entries(block("authoritativeSpec", {"url": URL, "license": "MIT"}))
        self.assertEqual(core_provenance.effective_fidelity(adapted[0]), "largely-derived")
        self.assertEqual(core_provenance.effective_fidelity(cited[0]), "inspiration-only")
        self.assertEqual(core_provenance.effective_fidelity(unstated[0]), "inspiration-only")

    def test_a_block_that_tracks_nothing_is_reported_not_dropped(self) -> None:
        for body, problem in (
            (block("adaptedFrom", {"license": "MIT"}), "has an entry with no url"),
            ("    authoritativeSpec: []", "yields no entries"),
        ):
            path = write(self.root, f"{SKILLS}/SKILL.md", frontmatter(body))
            record = core_provenance.parse(path)
            self.assertEqual(record.entries, (), body)
            self.assertTrue(any(problem in message for message in record.malformed), body)
            self.assertTrue(all(m.endswith((BLOCK, ENTRY)) for m in record.malformed), body)

    def test_a_block_outside_metadata_provenance_is_reported_and_not_read(self) -> None:
        # The convention has one location. Every other placement used to parse to nothing
        # and say nothing, so the file dropped out of the gate, the notices and the audit.
        for under, key, where in (
            ("provenance", "adaptedFrom", "provenance"),
            ("Provenance", "adaptedFrom", "Provenance"),
            ("", "adaptedFrom", "adaptedFrom"),
            ("", "authoritativeSpec", "authoritativeSpec"),
            ("metadata", "adaptedFrom", "metadata.adaptedFrom"),
            ("metadata", "authoritativeSpec", "metadata.authoritativeSpec"),
            ("metadata.Provenance", "adaptedFrom", "metadata.Provenance"),
            ("Metadata.provenance", "adaptedFrom", "Metadata"),
            ("metadata_provenance", "adaptedFrom", "metadata_provenance"),
            ("provenace", "adaptedFrom", "provenace"),
            ("metadata.provenace", "adaptedFrom", "metadata.provenace"),
            ("metdata.provenance", "adaptedFrom", "metdata"),
            # Pasted one level too deep, under a block that already exists.
            ("metadata.metadata.provenance", "adaptedFrom", "metadata.metadata.provenance"),
            ("metadata.apm.provenance", "adaptedFrom", "metadata.apm.provenance"),
        ):
            record = self.record(block(key, URL), under=under)
            self.assertEqual((record.entries, len(record.malformed)), ((), 1), record.malformed)
            self.assertIn(f"`{where}`", record.malformed[0], under)
            self.assertIn("`metadata.provenance`", record.malformed[0], under)
            self.assertTrue(record.malformed[0].endswith(BLOCK), record.malformed[0])
        # The dotted path the docs name the field by, written as one literal key.
        record = self.record(f'metadata.provenance.adaptedFrom: "{URL}"', under="")
        self.assertEqual(record.entries, ())
        (problem,) = record.malformed
        self.assertIn("`metadata.provenance.adaptedFrom`", problem)

    def test_a_misplaced_block_is_reported_beside_a_nested_one(self) -> None:
        body = nest("provenance", block("adaptedFrom", URL))
        body += "\n" + nest("metadata.provenance", block("authoritativeSpec", URL))
        record = self.record(body, under="")
        # The stray block uses the other key, so an adaptedFrom entry would prove it was read.
        self.assertEqual([(e.kind, e.url) for e in record.entries], [("authoritativeSpec", URL)])
        (problem,) = record.malformed
        self.assertIn("`provenance`", problem)

    def test_a_file_with_nothing_misplaced_reports_nothing(self) -> None:
        for body, under in (
            (block("adaptedFrom", URL), "metadata.provenance"),
            ('modelProfile: {cost: "LOW"}', "metadata"),
            ("metadata:", ""),
            ("", ""),
        ):
            record = self.record(body, under=under, name="s", license_="MIT")
            self.assertEqual(record.malformed, (), body)

    def test_provenance_that_is_not_a_mapping_of_keys_is_reported(self) -> None:
        for body, under in (
            (f'provenance: "{URL}"', "metadata"),
            (f'provenance: ["{URL}"]', "metadata"),
            ("provenance:", "metadata"),
            ("provenance: {}", "metadata"),
            (f'metadata: ["{URL}"]', ""),
            (f'metadata: "{URL}"', ""),
        ):
            record = self.record(body, under=under)
            self.assertEqual((record.entries, len(record.malformed)), ((), 1), record.malformed)
            self.assertIn("`metadata", record.malformed[0], body)
            self.assertIn("not a mapping", record.malformed[0], body)
            self.assertTrue(record.malformed[0].endswith(BLOCK), record.malformed[0])

    def test_an_unknown_key_under_provenance_is_reported(self) -> None:
        for key in ("adapted_from", "adaptedfrom", "authoritative_spec", "license"):
            record = self.record(block("adaptedFrom", URL) + "\n" + block(key, URL))
            # The valid key beside it is still read; the near-miss is not read as the key
            # it resembles.
            self.assertEqual([e.kind for e in record.entries], ["adaptedFrom"], key)
            self.assertEqual(len(record.malformed), 1, record.malformed)
            for name in (key, *core_provenance.PROVENANCE_KEYS):
                self.assertIn(name, record.malformed[0], key)
            self.assertTrue(record.malformed[0].endswith(BLOCK), record.malformed[0])

    def test_an_unknown_field_is_reported_and_its_entry_still_tracked(self) -> None:
        # The url is good, so the entry stays in the drift audit; the misspelt field is not
        # read as the one it resembles, so it cannot satisfy a licence requirement.
        for field, value in (("licence", "MIT"), ("fidelty", "partly-derived"), ("Took", "x")):
            record = self.record(block("adaptedFrom", {"url": URL, field: value}))
            self.assertEqual(
                record.entries, (core_provenance.Entry(URL, "object", "adaptedFrom"),), field
            )
            self.assertEqual(len(record.malformed), 1, record.malformed)
            for name in (field, *FIELDS):
                self.assertIn(f"`{name}`", record.malformed[0], field)
            self.assertTrue(record.malformed[0].endswith(FIELD), record.malformed[0])

    def test_a_field_that_is_not_a_string_is_ignored_and_reported(self) -> None:
        # str() of a list or a YAML 1.1 boolean reads as text; under a binding key it would
        # then claim a borrowing nobody recorded.
        for field, value in (("took", "[]"), ("took", "no"), ("license", "[MIT]")):
            body = nest("authoritativeSpec", f'- url: "{URL}"\n  {field}: {value}')
            record = self.record(body)
            self.assertEqual((len(record.entries), len(record.malformed)), (1, 1), (field, value))
            self.assertIsNone(getattr(record.entries[0], field), (field, value))
            self.assertIn(f"`{field}` is a", record.malformed[0], (field, value))
            self.assertTrue(record.malformed[0].endswith(FIELD), record.malformed[0])
        record = self.record(nest("adaptedFrom", f'- url: ["{URL}"]'))
        self.assertEqual(record.entries, ())
        (problem,) = record.malformed
        self.assertIn("`url` is a list", problem)
        self.assertTrue(problem.endswith(ENTRY), problem)

    def test_a_misplaced_file_licence_is_reported_and_not_read(self) -> None:
        for body, under, key in (
            ("license: MIT", "metadata", "metadata.license"),
            ("licence: MIT", "metadata", "metadata.licence"),
            ("licence: MIT", "", "licence"),
            ("License: MIT", "", "License"),
        ):
            record = self.record(body, under=under)
            self.assertEqual(
                (record.declared, record.effective), (None, core_provenance.DEFAULT_CONTENT)
            )
            self.assertEqual(len(record.malformed), 1, record.malformed)
            self.assertIn(f"`{key}`", record.malformed[0], key)
            self.assertIn("top-level `license`", record.malformed[0], key)
            self.assertTrue(
                record.malformed[0].endswith(f"`{core_provenance.DEFAULT_CONTENT}`"), key
            )
        # Beside a declared licence, the message names the licence the file actually has.
        record = self.record("licence: Apache-2.0", under="metadata", license_="MIT")
        self.assertEqual(record.effective, "MIT")
        (problem,) = record.malformed
        self.assertTrue(problem.endswith("it stays `MIT`"), problem)
        self.assertEqual(self.record("", under="", license_="MIT").malformed, ())

    def test_a_reference_page_needs_no_name_or_description(self) -> None:
        # Frontmatter validation is for primitives. A reference carrying only provenance and
        # a licence is neither validated nor an error.
        spec = block(
            "authoritativeSpec", {"url": URL, "license": "MIT", "fidelity": "partly-derived"}
        )
        write(self.root, f"{SKILLS}/SKILL.md", frontmatter(block("adaptedFrom", URL), name="s"))
        write(self.root, f"{SKILLS}/references/spec.md", frontmatter(spec, license_="MIT"))
        report = check_frontmatter.check(self.root)
        self.assertEqual((report.errors, report.files), ([], [f"{SKILLS}/SKILL.md"]))


TEXT = f"{SKILLS}/SKILL.md"
CLEAN = frontmatter(block("adaptedFrom", URL), name="s")
# One fence shape per entry: the text the gate must report, and the phrase its message carries.
FENCE_SHAPES = (
    ("a byte order mark", "\ufeff" + CLEAN, "byte order mark"),
    ("leading spaces", "  " + CLEAN, "leading whitespace"),
    ("a leading blank line", "\n" + CLEAN, "leading whitespace"),
    ("a comment on the opening fence", CLEAN.replace("---\n", "--- # x\n", 1), "opening fence is"),
    ("an unclosed block", CLEAN.replace("\n---\n", "\n", 1), "no closing `---` fence"),
    ("an indented closing fence", CLEAN.replace("\n---\n", "\n  ---\n", 1), "is indented"),
    ("a list-shaped block", "---\n- a\n- b\n---\n\n# Body\n", "not a mapping"),
)


class FrontmatterShapeTest(unittest.TestCase):
    """Each shape the parser used to skip silently is a `licences` error, and one fence rule."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def licences(self, text: str, rel: str = TEXT) -> list[str]:
        write(self.root, rel, text)
        return [message for _, message in check_licenses.check(self.root).errors]

    def assertReported(self, text: str, phrase: str, rel: str = TEXT) -> None:
        messages = self.licences(text, rel)
        self.assertTrue(any(phrase in message for message in messages), (phrase, messages))

    def test_each_fence_shape_is_a_licences_error(self) -> None:
        for name, text, phrase in FENCE_SHAPES:
            with self.subTest(name):
                self.assertReported(text, phrase)
                self.assertEqual(core_provenance.parse(self.root / TEXT).entries, ())

    def test_the_frontmatter_fence_is_one_rule_for_both_readers(self) -> None:
        self.assertEqual(check_frontmatter.extract(CLEAN), frontmatter_block(CLEAN).block)
        self.assertIsNotNone(check_frontmatter.extract(CLEAN))
        for name, text, _ in FENCE_SHAPES:
            if name == "a list-shaped block":
                continue
            with self.subTest(name):
                self.assertIsNone(check_frontmatter.extract(text))
                self.assertIsNone(frontmatter_block(text).block)

    def test_a_duplicate_key_is_a_licences_error_and_the_last_value_is_still_read(self) -> None:
        text = (
            "---\n"
            'name: "s"\n'
            'description: "s description."\n'
            "metadata:\n"
            "  provenance:\n"
            f'    adaptedFrom: "{URL}"\n'
            "metadata:\n"
            "  provenance:\n"
            f'    authoritativeSpec: "{URL}"\n'
            "---\n\n# Body\n"
        )
        self.assertReported(text, "`metadata` is set again at line 7")
        record = core_provenance.parse(write(self.root, TEXT, text))
        self.assertEqual([entry.kind for entry in record.entries], ["authoritativeSpec"])

    def test_a_duplicate_provenance_key_is_reported(self) -> None:
        text = "\n".join(
            [
                "---",
                'name: "s"',
                'description: "s description."',
                "metadata:",
                "  provenance:",
                f'    adaptedFrom: "{URL}"',
                "  provenance:",
                f'    adaptedFrom: "{URL}"',
                "---",
                "",
                "# Body",
                "",
            ]
        )
        self.assertReported(text, "`provenance` is set again")

    def test_a_url_that_is_not_one_absolute_http_url_is_a_licences_error(self) -> None:
        for url in (
            "spec.md",
            "ftp://example.com/spec",
            "https://example.com/a https://example.com/b",
            "https://",
            "https:example.com/spec",
        ):
            with self.subTest(url):
                self.assertReported(frontmatter(block("adaptedFrom", url), name="s"), "absolute")
        self.assertReported(
            frontmatter(block("authoritativeSpec", {"url": "spec.md", "license": "MIT"}), name="s"),
            "absolute http(s) URL",
        )

    def test_one_url_under_both_keys_is_a_licences_error(self) -> None:
        body = block("adaptedFrom", URL) + "\n" + block("authoritativeSpec", URL)
        self.assertReported(frontmatter(body, name="s"), "under both `adaptedFrom`")

    def test_authored_build_and_licences_directories_are_read(self) -> None:
        for rel in (f"{SKILLS}/build/notes.md", "packages/p/LICENSES/notes.md"):
            with self.subTest(rel):
                self.assertReported("\ufeff" + CLEAN, "byte order mark", rel)

    def test_upper_case_and_long_markdown_suffixes_are_read(self) -> None:
        for suffix in ("MD", "markdown"):
            rel = f"{SKILLS}/references/r.{suffix}"
            with self.subTest(suffix):
                self.assertReported("\ufeff" + CLEAN, "byte order mark", rel)
                self.assertEqual(
                    core_provenance.default_license_for(rel), core_provenance.DEFAULT_CONTENT
                )
