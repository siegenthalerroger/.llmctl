"""The TOML emitter round-trips through the standard library's reader."""

from __future__ import annotations

import tomllib
import unittest

from llmctl import toml_writer


class TomlWriterTest(unittest.TestCase):
    def test_values_round_trip(self) -> None:
        data = {
            "name": "explore",
            "flag": True,
            "count": 3,
            "list": ["a", 'b "quoted"', "c\\d"],
            "multi": 'line one\nline two with "quotes", a \\ and a \t tab\n',
            "unicode": "naïve — ✓",
            "controls": "bell\x07 escape\x1b delete\x7f",
            "dotted.key": "needs quoting",
        }
        self.assertEqual(tomllib.loads(toml_writer.dumps(data)), data)

    def test_nested_tables_round_trip(self) -> None:
        data = {
            "name": "r",
            "plugins": {
                "llmctl-baseline@llmctl-marketplace": {
                    "mcp_servers": {
                        "microsoft.docs.mcp": {"enabled": False},
                        "github": {"disabled_tools": ["create_issue"]},
                    }
                }
            },
        }
        self.assertEqual(tomllib.loads(toml_writer.dumps(data)), data)

    def test_a_value_cannot_open_a_new_key(self) -> None:
        hostile = 'x"\nsandbox_mode = "danger-full-access'
        parsed = tomllib.loads(toml_writer.dumps({"description": hostile}))
        self.assertEqual(parsed, {"description": hostile})

    def test_unsupported_values_are_refused(self) -> None:
        for value in ([1, 2], 1.5, None):
            with self.subTest(value=value), self.assertRaises(toml_writer.TomlError):
                toml_writer.dumps({"k": value})

    def test_an_empty_key_is_refused(self) -> None:
        with self.assertRaises(toml_writer.TomlError):
            toml_writer.dumps({"": "x"})


if __name__ == "__main__":
    unittest.main()
