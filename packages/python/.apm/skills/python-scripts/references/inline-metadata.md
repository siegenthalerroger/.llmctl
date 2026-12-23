---
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://github.com/astral-sh/uv/blob/main/docs/concepts/indexes.md"
        tracking:
          revision: "9de221e15f794d549ce79906db2246b43759a6fb"
      - url: "https://github.com/astral-sh/ty/blob/main/docs/scripts.md"
        tracking:
          revision: "0378ec0d57df63b3a1f2fa207b9b604d4168c9f8"
---

# Inline Script Metadata

Detail for [python-scripts §1](../SKILL.md#1-dependencies-live-in-the-file) to [§3](../SKILL.md#3-reproducibility). The format is the packaging specification *inline script metadata*, which began as PEP 723. Runners implement it.

## The block

| Field | Value |
|---|---|
| `requires-python` | A version specifier, `">=3.14"` |
| `dependencies` | A list of requirement strings, each with a lower bound |
| `[tool.<name>]` | Settings for one tool; others ignore them |

- The first line is exactly `# /// script`, the last exactly `# ///`.
- Every line between is `# ` and then TOML, or a bare `#`. A missing space or a second `script` block is an error.
- To the interpreter it is only comments. `python x.py` ignores it.

## Runners

| Runner | Command |
|---|---|
| uv | `uv run --script x.py` |
| pipx | `pipx run x.py` |
| hatch | `hatch run x.py` |
| pdm | `pdm run x.py` |
| pip 26+ | `pip install --requirements-from-script x.py`: installs into the current environment and does not run the script |

uv keeps one environment per script, outside the repository. Its progress goes to stderr, so stdout stays clean; add `--quiet` to the shebang only where stderr is captured too.

`uv run --with ipdb x.py` adds a package for one run. Never use it in place of declaring a dependency.

## Locking

```bash
uv lock --script x.py              # writes x.py.lock
uv run --locked --script x.py      # fails if the lock is stale
uv lock --script x.py --upgrade    # moves the versions
```

A cutoff, with or without a lockfile:

```python
# /// script
# requires-python = ">=3.14"
# dependencies = ["httpx>=0.28"]
#
# [tool.uv]
# exclude-newer = "7 days"
# ///
```

A fixed date (`"2026-09-01T00:00:00Z"`) replays an old resolution. A duration keeps out releases too new to have been vetted. Set the cutoff before adding dependencies: `uv add` writes a lower bound for the newest version it may use.

`UV_LOCKED=1` or `UV_FROZEN=1` in the environment makes a script without a lockfile fail.

## Private indexes

Tie the package to its index, so that a public package of the same name can never be installed instead:

```python
# /// script
# requires-python = ">=3.14"
# dependencies = ["internal-client>=2"]
#
# [[tool.uv.index]]
# name = "internal"
# url = "https://pypi.internal.example/simple"
# explicit = true
#
# [tool.uv.sources]
# internal-client = { index = "internal" }
# ///
```

Credentials never go in the block; uv reads them from the environment.

## Type checking

`uv check --script x.py` runs ty with the script's dependencies. For the editor and plain `ty check`, set this in the project's `pyproject.toml`:

```toml
[tool.ty.project-manager]
script = "uv"
```

It is in preview, and it installs a script's dependencies when the file is opened. Leave it off in repositories you do not trust.
