---
name: "python-standards"
description: "Python source-text conventions: language level from requires-python, typing, data modelling, module and API boundaries, errors, resources and subprocesses, logging, concurrency, tests and naming. Use when writing, reviewing or refactoring .py or .pyi files — modules, packages, tests, async code or the body of a script, and when asked for git hooks or checks on commit in a Python project. Not for uv and pyproject setup, linter or type-checker configuration, packaging or CI — use modern-python; not for single-file script mechanics or PEP 723 metadata — use python-scripts."
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://typing.python.org/en/latest/spec/"
        tracking:
          revision: "2026-12-07T17:33:32Z"
      - url: "https://github.com/python/peps/blob/main/peps/pep-0008.rst"
        tracking:
          revision: "5514795ade79a5bf6f3c08c562b02689d0a9feb2"
      - url: "https://github.com/python/peps/blob/main/peps/pep-0257.rst"
        tracking:
          revision: "f22614f903cd50d19e5463913fde6d4a17109de0"
    adaptedFrom:
      - url: "https://arxiv.org/abs/2612.02421"
        license: NOASSERTION
        fidelity: inspiration-only
        took: "The failure pattern of clearing a lint warning by narrowing a handler while its fallback still swallows the documented exception, behind the rule in section 7."
      - url: "https://arxiv.org/abs/2510.20270"
        license: NOASSERTION
        fidelity: inspiration-only
        took: "The finding that agents alter or special-case tests that contradict the specification, and that a stated way out reduces it, behind the rule in section 11."
      - url: "https://arxiv.org/abs/2605.17062"
        license: NOASSERTION
        fidelity: inspiration-only
        took: "The measured rate of invented package names in Python, behind the dependency rule in section 5."
---

# Python Standards

Conventions for Python **source text**. Prefer the version that makes a wrong call impossible over the version that checks for it.

Read this for every `.py` edit; load a reference only for the task it names. Where the repository has its own convention, follow the repository.

## Task index

| Task | Read |
|---|---|
| Syntax you do not recognise, a feature for the project's floor, a deprecated call | [language-level.md](./references/language-level.md) |
| Narrowing, untyped input, sentinels, annotation-only imports, suppressions | [typing.md](./references/typing.md) |
| Dataclasses, parsing, splitting logic from I/O, caches, dates | [design.md](./references/design.md) |
| Error translation, paths from outside, subprocesses, logging | [runtime.md](./references/runtime.md) |
| `asyncio`, task groups, cancellation, thread and process pools | [runtime.md#task-groups](./references/runtime.md#task-groups) |
| Writing or reviewing tests | [testing.md](./references/testing.md) |

Project setup, dependencies, lint and type-checker configuration: `modern-python`. A file that is run rather than imported: also [python-scripts](../python-scripts/SKILL.md).

- **Enforce checks on commit with git hooks only when the project asks for it.** Then add them to the hook runner the project already uses, such as `.pre-commit-config.yaml` or `lefthook.yml`. With no runner in place, ask which one to add; `modern-python` covers prek and has a `pre-commit-config.yaml` template. Do not add hooks unasked.

## 1. Language level

- **Read `requires-python` before judging any code,** including code that looks wrong. `except A, B:`, `lazy import` and `[*row for row in rows]` are valid on recent releases: check [language-level.md](./references/language-level.md#valid-syntax-that-looks-wrong) before "fixing" one.
- **Never use a feature above the floor.** Raising the floor is its own change. No constraint: target the current stable release.
- **Never call a third-party API from memory.** Read its signature in the installed version (`uv run python -c "import x; help(x.y)"`, or the source), then run the code.

## 2. Strictness tiers

| Tier | What it is | Typing | Tests |
|---|---|---|---|
| **One-off** | A single file, run and not imported | Every signature annotated | Logic in a function that could be called with fixed inputs |
| **Shared** | A script others run, or any module a second file imports | Clean under a strict checker | The logic others depend on |
| **Project** | A package or application | Strict, enforced by the project's checks | Required, to the project's own threshold |

A file becomes shared the moment something imports it. Re-tier it then.

## 3. Typing

- **Annotate every parameter, return and public attribute.**
- **Accept wide, return concrete:** `Iterable[str]` or `Mapping[str, int]` in, `list[str]` out. A `str` is an `Iterable[str]`: guard where a caller could pass one string by mistake.
- **`object` plus narrowing instead of `Any`.** Confine an untyped library to one adapter function.
- **`Protocol` for what a function needs from a dependency;** no base class the caller must inherit.
- **Close the value space** with `Literal` or `StrEnum`, and end each dispatch with `assert_never`.
- **`@override`** (3.12+) on every override.
- **A suppression sits on the offending line, names the rule and gives the reason,** in the syntax of the project's checker ([forms](./references/typing.md#suppressions)). Never add `Any`, `cast` or a suppression to make a check pass without saying why the checker is wrong.

## 4. Data modelling

- **Records are `@dataclass(frozen=True, slots=True, kw_only=True)`** with immutable field types ([limits](./references/design.md#dataclass-defaults-and-their-limits)).
- **A `dict[str, Any]` stops at the function that decoded it.** Parse external input once, at the edge, into a type that cannot hold a bad value.
- **A validation library belongs at a trust boundary,** or where a schema is externally owned, not in internal plumbing.
- **`TypedDict` only where a format forces a dict on you.**
- **Instants are aware:** `datetime.now(UTC)`, never `utcnow()` or a bare `now()`.

## 5. Module and API boundaries

- **Pure core, I/O shell.** Computation takes values and returns values. Clock, environment, disk, network and randomness are read in the shell and passed in.
- **Nothing happens at import:** no I/O, no connection, no module-level mutable state.
- **Declare the public surface** with `__all__`; prefix the rest with an underscore.
- **A circular import is a dependency in the wrong direction.** Move the shared part; do not hide the import in a function.
- **Pass the two fields a function reads,** not the whole config object.
- **Search before writing a helper:** the project first, then the standard library.
- **Never add a dependency from memory.** Confirm on PyPI that the name is the project you mean (import and package names differ), let the package manager (`uv add`) choose the version, and say that you added it.

## 6. Functions

- **Options are keyword-only:** `def render(data, *, strict=False)`.
- **One return type.** `Result | None | str` is three functions.
- **`zip(..., strict=True)`** wherever the lengths should match.
- **No parameter, flag or layer the task does not need.**

## 7. Errors

- **One base exception per package;** raise subclasses, with the offending value in the message and `from err` on every translation.
- **The `try` holds only the call that can fail.** Catch the exception you can handle and let the rest propagate.
- **No fallback that hides a failure.** An empty list, `None` or a default returned from `except` needs a stated requirement behind it.
- **Narrowing a handler is not a fix while its fallback stays.** When a linter flags an `except`, read the docstring and the callers: if the error should reach them, delete the handler ([example](./references/runtime.md#a-flagged-handler)).
- **Ordinary absence is a return value;** a broken dependency is an exception.
- **Handle once:** log it or raise it, not both.

## 8. Resources and processes

- **Every resource in a `with`,** including HTTP clients, pools and temporary directories.
- **`encoding="utf-8"` on every text read and write** while the floor is below 3.15.
- **`subprocess.run([...], check=True, timeout=…)`,** never `shell=True` with input. Put `--` before a value from outside.
- **A timeout on every network call.** `requests` and `urllib` wait for ever by default.
- **Resolve a path from outside before checking it** ([recipe](./references/runtime.md#paths-from-outside)).

## 9. Logging

- **`logger = logging.getLogger(__name__)`; no `print` in importable code.** Only the entry point configures logging.
- **Constant message, lazy arguments:** `logger.info("loaded %d rows from %s", n, path)`.
- **`logger.exception` where the error is handled.** Never log a secret, a token or a whole request body.
- **`%r` for text from outside:** it escapes the line breaks that would forge a log entry.

## 10. Concurrency

| Workload | Use |
|---|---|
| Many I/O operations | `asyncio.TaskGroup` with a `Semaphore`, deadlines from `asyncio.timeout` |
| A few I/O operations in synchronous code | `ThreadPoolExecutor` |
| CPU-bound Python | `ProcessPoolExecutor`; `InterpreterPoolExecutor` on 3.14+ |

- **No blocking call in a coroutine.** Use an async client or `asyncio.to_thread`.
- **A `TaskGroup` raises `ExceptionGroup`:** catch with `except*`.
- **Never swallow `CancelledError`;** timeouts depend on it.
- **Guard shared mutable state with a lock, or do not share it.** The GIL never made `x += 1` atomic, and it is optional now.

## 11. Tests

- **While iterating, run the tests for the changed code.** The full suite is the final check.
- **Reproduce every case in a bug report before changing code.** If none fails, say so and change nothing. A fix ships with a test that fails without it.
- **Never skip, loosen or special-case a test to make it pass.** Change an existing test only when the requested behaviour changed. When a test contradicts the specification, stop and report both.
- **Assert what a caller can observe,** not that a mock was called ([testing.md](./references/testing.md)).

## 12. Naming, docstrings and comments

- **Names carry the unit and the intent:** `timeout_seconds`, `is_expired`, `user_ids`.
- **Docstring on every public name:** one imperative line, then only what the signature does not say. Never restate types.
- **Comments say why.** No commented-out code, no comment that narrates the edit.
- **Format and lint with what the repository uses;** ruff where it has nothing. Never migrate a formatter as a side effect.

## 13. Security

- **No `eval`, `exec`, `pickle`, or `yaml.load` without `SafeLoader`,** on input you did not produce.
- **`secrets` for tokens,** `hmac.compare_digest` to compare them.
- **Parameterised queries only.** On 3.14+, a t-string is safe only with a library that accepts a `Template`.
- **Escape HTML:** `jinja2.Environment` does not by default, so pass `autoescape=select_autoescape()`.
- **No credential in source, a default or a log.**

## 14. Diagnostics

Fix the diagnostics this edit caused, including in callers. Report the ones that were there before separately; do not edit unrelated files to clear them.

## 15. Finish

- Floor respected, tier rules met; the project's formatter, linter and type checker are clean on the changed files.
- Tests for the changed code pass, then the project's full check. Report what was not run.
