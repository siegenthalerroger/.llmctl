---
name: "python-scripts"
description: "Single-file Python scripts: PEP 723 inline metadata as the only way a script declares dependencies, running and locking with uv, argument, stream and exit-code conventions, dry-run gating, and when a script becomes a project. Use when creating or editing a standalone .py file that is run rather than imported, such as automation, a one-off tool or a CI helper. Not for how the code inside is written — use python-standards; not for multi-file project tooling — use modern-python."
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://packaging.python.org/en/latest/specifications/inline-script-metadata/"
        tracking:
          revision: "2026-11-29T12:15:45Z"
      - url: "https://github.com/astral-sh/uv/blob/main/docs/guides/scripts.md"
        tracking:
          revision: "9cb8001d817c5f2116f656739774cac1b0eb715f"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/argparse.rst"
        tracking:
          revision: "61b9e318b2f6c3b271dd72e2b49f99535c16376e"
---

# Python Scripts

A standalone script is a self-contained artifact: someone copies the file, runs it, and it works, with no setup step. Everything below serves that property. Verified on uv 0.14.0 and Python 3.15.

[python-standards](../python-standards/SKILL.md) applies in full to the code inside.

## 1. Dependencies live in the file

A script that imports anything outside the standard library carries an inline metadata block. Never a `requirements.txt` beside it, a "run `pip install` first" comment, or an assumed global package.

```python
#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "httpx>=0.28",
# ]
# ///
"""One line saying what this does and what it prints."""
```

- **Let the tool write it:** `uv init --script x.py`, `uv add --script x.py httpx`. `uv add` records a lower bound for the version it resolved.
- **Always set `requires-python`,** also without dependencies. The runner provides that interpreter; without the line, the script runs on whichever one is found first.
- **The block goes after the shebang and before the docstring.** One `script` block per file.
- **Never name a script after a module it or its dependencies import** (`random.py`, `queue.py`): the script's directory comes first on the import path.

Fields, private indexes and other runners: [inline-metadata.md](./references/inline-metadata.md).

## 2. Running and checking

- **uv is the default runner:** `uv run --script x.py`. Another runner that reads the block is fine where the project already uses one. Never `python x.py` with packages that happen to be installed.
- **Directly executable:** the shebang above plus `chmod +x`. Leave both out where uv may be missing.
- **A script with a block is isolated** from the project around it. Without a block, `uv run x.py` uses the project's environment.
- **Unresolved imports from ty are expected here.** ty, its language server included, does not read the block by default. Check with `uv check --script x.py` (experimental in uv 0.14) before treating `import-not-found` as a defect.

## 3. Reproducibility

Lower bounds keep a script working; they do not make two runs identical. A script that runs unattended, or whose output is compared over time, is locked:

- **`uv lock --script x.py`** writes `x.py.lock`. Commit it.
- **Run it with `uv run --locked --script x.py`.** Without `--locked`, uv rewrites a stale lockfile and carries on.
- **A date cutoff goes in the block,** as `exclude-newer` under `[tool.uv]`. Passed on the command line, it is ignored when the script's cached environment already satisfies the block.

## 4. Structure

```python
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    ...
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- **`main(argv) -> int` with `raise SystemExit(main())`.** A test calls it without a subprocess, and the exit code is not lost.
- **The work is in named functions** that take values. `main` parses, calls and prints.
- **The docstring says what the script does and what it prints,** and doubles as `--help`. Make it raw (`r"""`) when it shows `\t` or `\n`.

Complete examples: [script-template.md](./references/script-template.md).

## 5. Arguments, streams and exit codes

- **`argparse`,** until there are subcommands or more than about six options; then `typer` or `click`, added to the block.
- **stdout is the result, stderr is everything else.** Machine-readable output sits behind `--json`, unless the script exists to be piped.
- **0 for success, 1 for a failure, 2 for a usage error** (what `argparse` uses). Another code only where a caller branches on it.
- **An unexpected exception keeps its traceback.** Never print a friendly message and return 0.
- **Secrets come from the environment,** never an argument: arguments show in the process list and shell history.

## 6. Destructive scripts

For anything that deletes, overwrites, moves, publishes or changes a remote system:

- **Dry run by default;** `--apply` acts. Both modes print the same list.
- **Validate every argument before the first change.**
- **Report each item as it is done,** so an interrupted run shows where it stopped. A second run is safe.

## 7. When it becomes a project

Set up a project with `modern-python` when any of these holds:

- A second file imports it, or several scripts share a `utils.py`.
- It is installed as a command, versioned or released.
- It holds more than one responsibility, or has grown past a few hundred lines.

A script that runs unattended or that others depend on has tests for its core function while it is still one file.

## 8. Finish

- Run it once through its runner, with the arguments its docstring promises, and once with a bad argument.
- Block complete, lockfile current if it has one, and the code meets [python-standards](../python-standards/SKILL.md).
