---
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://github.com/pytest-dev/pytest/blob/main/doc/en/how-to/parametrize.rst"
        tracking:
          revision: "e4df84170844318ceaef7650ce45deeb6f882396"
      - url: "https://github.com/pytest-dev/pytest/blob/main/doc/en/how-to/skipping.rst"
        tracking:
          revision: "9ccaf9df2ba287d92b4e25588ec7dbe7e1d34ebc"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/unittest.mock.rst"
        tracking:
          revision: "1c487de1156484b651418f98c4018cd66ac59eef"
    adaptedFrom:
      - url: "https://arxiv.org/abs/2606.18168"
        license: NOASSERTION
        fidelity: inspiration-only
        took: "The finding that most agent-written test patches carry weak or no explicit assertions, behind the rule on observable results."
      - url: "https://arxiv.org/abs/2602.00409"
        license: NOASSERTION
        fidelity: inspiration-only
        took: "The finding that agents add mocks more often than other authors, behind the rule on where to fake."
---

# Testing

Detail for [python-standards §11](../SKILL.md#11-tests). Use the framework the project has; pytest where it has none. Examples checked with pytest 9.2.

**Contents:** [Cases as data](#cases-as-data) · [Observable results](#observable-results) · [Fakes and mocks](#fakes-and-mocks) · [Time, files and environment](#time-files-and-environment) · [Known failures](#known-failures) · [Properties](#properties)

## Cases as data

One behaviour per test function, its cases in a table with readable ids. Rejected input gets its own table:

```python
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("1", 1, id="lowest"),
        pytest.param("65535", 65535, id="highest"),
        pytest.param(" 80 ", 80, id="surrounding-space"),
    ],
)
def test_parse_port(text: str, expected: int) -> None:
    assert parse_port(text) == expected


@pytest.mark.parametrize("text", ["0", "65536", "-1"])
def test_parse_port_rejects_out_of_range(text: str) -> None:
    with pytest.raises(ValueError, match="1-65535"):
        parse_port(text)
```

An `if` inside a parametrised test means two behaviours share a table. Split it.

## Observable results

- **Assert the value, the state or the raised error a caller sees.** A test that only runs the code, checks `is not None`, or checks that a mock was called passes for a wrong implementation.
- **Take the expected value from the specification or by hand,** never from the function under test or a copy of its formula.
- **Check that the test can fail:** run it against the unfixed code, or break the line it covers.
- **Cover the error path of every handler you touch,** including that an exception documented as raised does reach the caller.
- **`pytest.raises` wraps the one call that should raise,** with `match=`. For a `TaskGroup`, use `pytest.RaisesGroup(StorageError)`.

## Fakes and mocks

- **Pass a pure function plain values.** Code that needs three patches wants its I/O moved to the caller.
- **Fake only what crosses the process boundary:** network, clock, third-party service. Use the real thing for the project's own classes, files and an in-memory database.
- **Prefer a small fake that implements the `Protocol`.** Where a mock is needed, `create_autospec(Mailer, instance=True)` rejects a wrong name or signature; a bare `Mock()` accepts any.
- **Patch the name where it is looked up:** `billing.send_mail`, not `mail.send_mail`, after `from mail import send_mail`.

## Time, files and environment

Pass `now` in as an argument. Use `tmp_path` for files, `monkeypatch.setenv` for the environment, `capsys` for output, `caplog` for log records. Wait for a condition with a deadline, never for a fixed `sleep`.

## Known failures

`@pytest.mark.xfail(strict=True, reason="…")` fails the run once the bug is fixed, so the marker gets removed. Without `strict`, an unexpected pass goes unnoticed.

## Properties

Where the project already uses Hypothesis, state a property for round trips, ordering and parsers. Build valid input with the strategy rather than filtering with `assume()`, and keep a shrunk failure as an `@example`. Do not restate the implementation as the property. Adding Hypothesis to a project is the user's call.
