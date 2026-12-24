"""Licence handling is per file: the gate, the notices and the packed bundle's licence set."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from llmctl import check_licenses, gen_notices
from llmctl.bundle import licenses as bundle_licenses
from llmctl.core import github as core_github
from llmctl.core import provenance as core_provenance

from .support import SKILLS, block, frontmatter, write

URL = "https://github.com/example/up/blob/main/spec.md"


def entry(key: str, license_: str | None, fidelity: str | None, took: str | None = None) -> str:
    fields = {"license": license_, "fidelity": fidelity, "took": took}
    return block(key, {"url": URL, **{k: v for k, v in fields.items() if v}})


class GateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def reference(self, body: str, **kwargs: str) -> check_licenses.Report:
        write(self.root, f"{SKILLS}/references/r.md", frontmatter(body, **kwargs))
        return check_licenses.check(self.root)

    def test_a_reference_copying_apache_material_must_declare_its_own_licence(self) -> None:
        body = entry("authoritativeSpec", "Apache-2.0", "largely-derived")
        (error,) = self.reference(body).errors
        self.assertIn("requires this file to be one of [Apache-2.0]", error[1])
        self.assertEqual(self.reference(body, license_="Apache-2.0").errors, [])

    def test_skill_md_licence_does_not_cover_a_sibling_reference(self) -> None:
        body = entry("authoritativeSpec", "Apache-2.0", "largely-derived")
        write(self.root, f"{SKILLS}/SKILL.md", frontmatter(body, license_="Apache-2.0", name="s"))
        report = self.reference(body)
        self.assertEqual([rel for rel, _ in report.errors], [f"{SKILLS}/references/r.md"])

    def test_a_copied_binding_source_is_judged_like_an_adaptation(self) -> None:
        # Authority is the key; copying is the fields. The gate must not care which key a
        # copied source sits under, so nobody has to duplicate it into the other.
        for license_, fidelity, declared in (
            ("MIT", "partly-derived", None),
            ("Apache-2.0", "largely-derived", None),
            ("Apache-2.0", "largely-derived", "Apache-2.0"),
            ("NONE", "partly-derived", None),
        ):
            outcomes = []
            for key in core_provenance.PROVENANCE_KEYS:
                report = self.reference(
                    entry(key, license_, fidelity), **({"license_": declared} if declared else {})
                )
                outcomes.append([message.replace(key, "KEY") for _, message in report.errors])
            self.assertEqual(outcomes[0], outcomes[1], (license_, fidelity, declared))

    def test_took_on_a_binding_source_must_state_its_fidelity(self) -> None:
        # `took` says something was borrowed; the binding default says nothing was. The
        # gate does not guess which from the prose, and a recorded licence does not decide it.
        for license_ in (None, "MIT"):
            report = self.reference(entry("authoritativeSpec", license_, None, "The limits table."))
            self.assertEqual(report.warnings, [], license_)
            (error,) = report.errors
            self.assertIn("`fidelity` is not", error[1])
        # An empty `fidelity:` is not a stated one.
        empty = block("authoritativeSpec", {"url": URL, "took": "The limits table."})
        (error,) = self.reference(empty + "\n        fidelity:").errors
        self.assertIn("`fidelity` is not", error[1])

    def test_a_binding_source_that_records_no_borrowing_needs_no_fidelity(self) -> None:
        for body in (
            block("authoritativeSpec", URL),
            entry("authoritativeSpec", None, None),
            entry("authoritativeSpec", "MIT", None),
        ):
            report = self.reference(body)
            self.assertEqual((report.errors, report.warnings), ([], []), body)

    def test_took_with_a_stated_fidelity_is_judged_by_that_fidelity(self) -> None:
        took = "The limits table."
        for body in (
            entry("authoritativeSpec", None, "inspiration-only", took),
            entry("authoritativeSpec", None, "structural-echo", took),
            entry("authoritativeSpec", "MIT", "partly-derived", took),
        ):
            report = self.reference(body)
            self.assertEqual((report.errors, report.warnings), ([], []), body)
        (error,) = self.reference(entry("authoritativeSpec", None, "partly-derived", took)).errors
        self.assertIn("the upstream `license:` is required", error[1])

    def test_an_adaptation_keeps_its_whole_file_default_whatever_took_says(self) -> None:
        (error,) = self.reference(entry("adaptedFrom", None, None, "The tiers.")).errors
        self.assertIn("fidelity `largely-derived` copies expression", error[1])
        report = self.reference(entry("adaptedFrom", "MIT", None, "The tiers."))
        self.assertEqual((report.errors, report.warnings), ([], []))

    def test_a_block_the_parser_does_not_read_fails_the_gate(self) -> None:
        report = self.reference(block("authoritativeSpec", URL), under="provenance")
        self.assertEqual(report.records[0].entries, ())
        (error,) = report.errors
        self.assertEqual(error[0], f"{SKILLS}/references/r.md")
        self.assertIn("`metadata.provenance`", error[1])

    def test_a_misspelt_licence_fails_the_gate_and_is_not_read_as_one(self) -> None:
        body = block("adaptedFrom", {"url": URL, "licence": "MIT", "fidelity": "partly-derived"})
        report = self.reference(body)
        self.assertEqual([e.url for e in report.tracked], [URL])
        (field, required) = [message for _, message in report.errors]
        self.assertIn("`licence`", field)
        self.assertNotIn("parses to nothing", field)
        self.assertIn("the upstream `license:` is required", required)


class NoticesHeadingTest(unittest.TestCase):
    """The notices name each bundle `name-version`, read from the manifest in its folder."""

    def test_collect_reads_name_and_version_from_the_manifest(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(
            root,
            "plugins/llmctl-demo/.claude-plugin/plugin.json",
            json.dumps({"name": "llmctl-demo", "version": "2026.12.1"}),
        )
        write(
            root, "plugins/llmctl-demo/apm.lock.yaml", "lockfile_version: '1'\ndependencies: []\n"
        )
        (bundle,) = gen_notices.collect(root)
        self.assertEqual(bundle["release"], "llmctl-demo-2026.12.1")

    def test_a_bundle_section_is_headed_name_and_version(self) -> None:
        lines: list[str] = []
        gen_notices.bundle_section(lines.append, "llmctl-demo-2026.12.1", [], [])
        self.assertEqual(lines[0], "## llmctl-demo-2026.12.1")


class BundleTest(unittest.TestCase):
    """A packed bundle is judged file by file, references, prompts and instructions included."""

    def setUp(self) -> None:
        self.bundle = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(
            self.bundle, "skills/s/SKILL.md", frontmatter(block("authoritativeSpec", URL), name="s")
        )
        copied = {
            "skills/s/references/r.md": "Apache-2.0",
            "commands/c.md": "MPL-2.0",
            "instructions/i.instructions.md": "GPL-3.0",
        }
        for rel, spdx in copied.items():
            body = entry("adaptedFrom", spdx, "largely-derived")
            write(self.bundle, rel, frontmatter(body, license_=spdx))

    def test_provenance_on_every_packed_type_reaches_the_notices(self) -> None:
        files = gen_notices.bundle_provenance(str(self.bundle))
        ack: dict = {}
        _, exceptions = gen_notices.bundle_rows({"deps": [], "files": files}, {}, ack)
        self.assertEqual(
            sorted(row[0] for row in exceptions),
            ["commands/c.md", "instructions/i.instructions.md", "skills/s/references/r.md"],
        )
        # The bare binding URL in SKILL.md is credited, not noticed.
        self.assertEqual([url for _, url in ack.values()], [URL])

    def test_an_adaptation_with_no_recorded_copyright_holder_fails_the_pack_gate(self) -> None:
        files = gen_notices.bundle_provenance(str(self.bundle))
        bundle = {"release": "b", "deps": [], "files": files}
        bare = gen_notices.render([bundle], {})
        self.assertEqual(gen_notices.unrecorded(bare), ["example/up"])
        held = {"github.com/example/up": {"spdx": "Apache-2.0", "holder": "Copyright Example"}}
        self.assertEqual(gen_notices.unrecorded(gen_notices.render([bundle], held)), [])

    def test_each_files_own_licence_decides_which_texts_the_bundle_ships(self) -> None:
        needed = bundle_licenses.licenses_needed(self.bundle, set())
        self.assertEqual({"Apache-2.0", "MPL-2.0", "GPL-3.0"} - set(needed), set())


class LicenceClient:
    """Answers `repo_license` from a fixed map, and records each repository it was asked about."""

    def __init__(self, reported: dict[str, str], failing: frozenset[str] = frozenset()) -> None:
        self.reported = reported
        self.failing = failing
        self.asked: list[str] = []

    def repo_license(self, owner: str, repo: str) -> str:
        key = f"{owner}/{repo}"
        self.asked.append(key)
        if key in self.failing:
            raise core_github.ApiError("rate limited", 403)
        return self.reported[key]


UPSTREAM_LICENCES = {
    "github.com/o/same": {"spdx": "MIT"},
    "github.com/o/unclassified": {"spdx": "MIT"},
    "github.com/o/moved": {"spdx": "MIT"},
    "github.com/o/unreachable": {"spdx": "MIT"},
    "docs.example.org/terms": {"spdx": "CC-BY-4.0", "note": "terms on the site"},
}
UPSTREAM_REPORTED = {
    "o/same": "MIT",
    "o/unclassified": "NOASSERTION",
    "o/moved": "Apache-2.0",
}


class RelicensingTest(unittest.TestCase):
    def checked(self) -> tuple[dict[str, gen_notices.Checked], LicenceClient]:
        client = LicenceClient(UPSTREAM_REPORTED, failing=frozenset({"o/unreachable"}))
        rows = gen_notices.relicensing(UPSTREAM_LICENCES, client)
        return {row.key: row for row in rows}, client

    def test_each_upstream_is_judged_against_what_its_host_reports(self) -> None:
        rows, _ = self.checked()
        self.assertEqual(rows["github.com/o/same"].status, "ok")
        self.assertEqual(
            rows["github.com/o/unclassified"].status,
            "ok (API cannot classify it; see note)",
        )

    def test_a_different_reported_licence_is_drift_and_keeps_what_was_reported(self) -> None:
        rows, _ = self.checked()
        self.assertEqual(
            (rows["github.com/o/moved"].status, rows["github.com/o/moved"].reported),
            ("drift", "Apache-2.0"),
        )

    def test_an_upstream_that_cannot_be_queried_says_why(self) -> None:
        rows, _ = self.checked()
        self.assertTrue(rows["github.com/o/unreachable"].status.startswith("could not query"))

    def test_a_documentation_host_is_not_queried_at_all(self) -> None:
        rows, client = self.checked()
        self.assertEqual(rows["docs.example.org/terms"].status, "not a repository")
        self.assertNotIn("example.org/terms", client.asked)


class VerifyTest(unittest.TestCase):
    def test_drift_is_printed_and_counted_as_the_exit_code(self) -> None:
        lines: list[str] = []
        licences = {"github.com/o/moved": {"spdx": "MIT"}}
        code = gen_notices.verify(licences, LicenceClient({"o/moved": "Apache-2.0"}), lines.append)
        self.assertEqual(code, 1)
        self.assertIn("1 upstream(s) may have relicensed", "\n".join(lines))

    def test_no_drift_is_exit_zero(self) -> None:
        licences = {"github.com/o/same": {"spdx": "MIT"}}
        self.assertEqual(
            gen_notices.verify(licences, LicenceClient({"o/same": "MIT"}), lambda _line: None), 0
        )


class LicenceRuleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def reference(self, body: str, **kwargs: str) -> check_licenses.Report:
        write(self.root, f"{SKILLS}/references/r.md", frontmatter(body, **kwargs))
        return check_licenses.check(self.root)

    def test_an_upstream_with_no_grant_of_rights_cannot_be_borrowed_at_partial_fidelity(
        self,
    ) -> None:
        (error,) = self.reference(entry("adaptedFrom", "NONE", "partly-derived")).errors
        self.assertIn("no grant of rights", error[1])

    def test_an_unknown_fidelity_is_an_error_and_names_the_value(self) -> None:
        (error,) = self.reference(entry("adaptedFrom", "MIT", "copied")).errors
        self.assertIn("unknown fidelity `copied`", error[1])

    def test_an_unrecognised_licence_on_an_unobligated_borrowing_is_only_a_warning(self) -> None:
        report = self.reference(entry("adaptedFrom", "Nope", "inspiration-only"))
        self.assertEqual(report.errors, [])
        (warning,) = report.warnings
        self.assertIn("unrecognised licence `Nope`", warning[1])

    def test_a_file_declaring_an_unknown_licence_is_an_error(self) -> None:
        body = entry("adaptedFrom", "MIT", "inspiration-only")
        (error,) = self.reference(body, license_="Nope").errors
        self.assertIn("declares unknown licence `Nope`", error[1])


class BundleLicenceKeysTest(unittest.TestCase):
    def test_a_github_url_collapses_to_its_owner_and_repository(self) -> None:
        self.assertEqual(
            bundle_licenses.slug("https://github.com/owner/repo.git"), "github.com/owner/repo"
        )

    def test_a_bare_owner_and_repository_is_a_github_key(self) -> None:
        self.assertEqual(bundle_licenses.slug("owner/repo"), "github.com/owner/repo")

    def test_a_documentation_site_keeps_its_host_and_no_path(self) -> None:
        self.assertEqual(bundle_licenses.slug("https://helm.sh/docs/topics/charts/"), "helm.sh")

    def test_an_identifier_resolver_keys_each_work_by_its_identifier(self) -> None:
        first = bundle_licenses.slug("https://openlibrary.org/works/OL1W")
        second = bundle_licenses.slug("https://openlibrary.org/works/OL2W")
        self.assertEqual(first, "openlibrary.org/works/OL1W")
        self.assertNotEqual(first, second)

    def test_a_key_already_in_the_map_is_returned_as_it_is(self) -> None:
        licenses = {"github.com/Owner/Repo": "MIT"}
        self.assertEqual(
            bundle_licenses.canonical("github.com/Owner/Repo", licenses), "github.com/Owner/Repo"
        )

    def test_case_is_folded_to_the_map_key_spelling(self) -> None:
        licenses = {"github.com/Owner/Repo": "MIT"}
        self.assertEqual(
            bundle_licenses.canonical("github.com/owner/repo", licenses), "github.com/Owner/Repo"
        )

    def test_a_key_the_map_does_not_hold_is_returned_unchanged(self) -> None:
        self.assertEqual(
            bundle_licenses.canonical("github.com/Other/Repo", {}), "github.com/Other/Repo"
        )
