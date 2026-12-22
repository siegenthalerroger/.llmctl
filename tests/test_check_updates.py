"""What `llmctl-check-updates` says when a run finds nothing to audit."""

from __future__ import annotations

import unittest

from llmctl import check_updates


class NoSourcesMessageTest(unittest.TestCase):
    def test_a_bare_run_names_only_the_mode(self) -> None:
        self.assertEqual(
            check_updates.no_sources_message("adaptedFrom", "", []),
            "no adaptedFrom sources found.\n",
        )

    def test_an_include_pattern_is_named_in_the_message(self) -> None:
        self.assertEqual(
            check_updates.no_sources_message("authoritativeSpec", "skills/*", []),
            "no authoritativeSpec sources found for --include 'skills/*'.\n",
        )

    def test_every_exclude_pattern_is_named_after_the_include(self) -> None:
        self.assertEqual(
            check_updates.no_sources_message("adaptedFrom", "skills/*", ["a", "b"]),
            "no adaptedFrom sources found for --include 'skills/*' after --exclude 'a' "
            "after --exclude 'b'.\n",
        )
