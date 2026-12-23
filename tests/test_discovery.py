"""What the drift audit finds, and what it recommends once it finds it."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from llmctl import check_updates
from llmctl.core import provenance as core_provenance
from llmctl.core.tracking import Pin, Tracking

from .support import ROOT, SKILLS, FakeUpstream, block, frontmatter, write

GH = "https://github.com/example/up/blob/main/a.md"
OLD = "1" * 40


class DiscoveryTest(unittest.TestCase):
    def test_reference_pages_are_audited_and_installed_copies_are_not(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        skill = block("authoritativeSpec", f"{GH}1") + "\n"
        skill += block("adaptedFrom", {"url": f"{GH}2", "took": "The tiers."})
        write(root, f"{SKILLS}/SKILL.md", frontmatter(skill, name="s"))
        spec = {"url": f"{GH}3", "license": "MIT", "fidelity": "partly-derived"}
        write(root, f"{SKILLS}/references/spec.md", frontmatter(block("authoritativeSpec", spec)))
        write(root, f"{SKILLS}/references/borrowed.md", frontmatter(block("adaptedFrom", f"{GH}4")))
        write(
            root, "packages/p/apm_modules/up/SKILL.md", frontmatter(block("adaptedFrom", f"{GH}5"))
        )
        write(root, "README.md", frontmatter(block("adaptedFrom", f"{GH}6")))

        found = {
            kind: {(d.file, d.entry.url): d for d in check_updates.tracked_entries(root, kind)}
            for kind in core_provenance.PROVENANCE_KEYS
        }
        self.assertEqual(
            set(found["authoritativeSpec"]),
            {(f"{SKILLS}/SKILL.md", f"{GH}1"), (f"{SKILLS}/references/spec.md", f"{GH}3")},
        )
        self.assertEqual(
            set(found["adaptedFrom"]),
            {(f"{SKILLS}/SKILL.md", f"{GH}2"), (f"{SKILLS}/references/borrowed.md", f"{GH}4")},
        )
        declaration = found["authoritativeSpec"][(f"{SKILLS}/references/spec.md", f"{GH}3")]
        self.assertEqual(declaration.entry.kind, "authoritativeSpec")

    def test_every_provenance_bearing_file_in_this_repository_is_audited(self) -> None:
        # The audit once skipped everything that was not a primitive, which hid a
        # near-verbatim copy of a specification from drift review.
        declared = {
            Path(p).relative_to(ROOT).as_posix()
            for p in core_provenance.iter_files(ROOT)
            if core_provenance.parse(p).entries
        }
        audited = {
            d.file
            for kind in core_provenance.PROVENANCE_KEYS
            for d in check_updates.tracked_entries(ROOT, kind)
        }
        self.assertEqual(declared - audited, set())


def declaration(
    kind: str, took: str = "", *, url: str = GH, revision: str | None = OLD
) -> check_updates.Declaration:
    tracking = Tracking(pin=Pin(revision=revision)) if revision else None
    entry = core_provenance.Entry(url, "object", kind, took=took or None, tracking=tracking)
    return check_updates.Declaration(f"{SKILLS}/references/r.md", entry)


def audit(declared: check_updates.Declaration) -> check_updates.Row:
    (row,) = check_updates.audit_all([declared], FakeUpstream().providers(), details=False)
    return row


class RecommendationTest(unittest.TestCase):
    """A binding source is assessed in full; `took` is not consulted for either key."""

    def test_binding_source_is_assessed_in_full_whatever_took_says(self) -> None:
        for took in ("", "The limits table.", "The general approach."):
            row = audit(declaration("authoritativeSpec", took))
            self.assertEqual(row["status"], "update_available")
            self.assertEqual(row["recommendation"], "assess_all_normative_content", took)

    def test_binding_source_on_a_plain_web_page_gets_the_same_recommendation(self) -> None:
        row = audit(
            declaration(
                "authoritativeSpec",
                "The limits table.",
                url="https://example.com/spec",
                revision="2026-01-01T00:00:00Z",
            )
        )
        self.assertEqual(row["status"], "update_available")
        self.assertEqual(row["recommendation"], "assess_all_normative_content")

    def test_adapted_source_is_still_merged_and_took_does_not_change_the_row(self) -> None:
        plain = audit(declaration("adaptedFrom"))
        scoped = audit(declaration("adaptedFrom", "The tiers."))
        for row in (plain, scoped):
            self.assertEqual(row["recommendation"], "review_and_merge_from_upstream")
        self.assertEqual(plain["status"], scoped["status"])

    def test_bootstrap_keeps_the_same_split(self) -> None:
        for kind, expected in (
            ("authoritativeSpec", "bootstrap_assess_all_normative_content"),
            ("adaptedFrom", "bootstrap_review_and_merge_from_upstream"),
        ):
            row = audit(declaration(kind, revision=None))
            self.assertEqual(row["recommendation"], expected)
