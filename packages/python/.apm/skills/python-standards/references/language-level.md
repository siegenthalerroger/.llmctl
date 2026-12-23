---
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://github.com/python/cpython/blob/3.15/Doc/whatsnew/3.12.rst"
        tracking:
          revision: "33f8ba42da4d5baf99513984a4e96d19eeac0cb5"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/whatsnew/3.13.rst"
        tracking:
          revision: "8fe7cfad87b37fdbdf553b49d8eb5de6fb213110"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/whatsnew/3.14.rst"
        tracking:
          revision: "a5ba97d9cebdf8bdfbc389c632c418a1cb4fe9bd"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/whatsnew/3.15.rst"
        tracking:
          revision: "44a82722a50b52bba52e5b98ac819b5258ab387c"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/deprecations/pending-removal-in-3.16.rst"
        tracking:
          revision: "d590685297165d16df41003c3566b75a0a4ced61"
---

# Python by Release

Lookup for [python-standards §1](../SKILL.md#1-language-level). **Floor** is the lowest `requires-python` at which a row applies. Everything in 3.11 (`StrEnum`, `Self`, `TaskGroup`, `asyncio.timeout`, `except*`, `datetime.UTC`, `tomllib`) is available on every supported release, because 3.10 reached end of life in October 2026.

**Contents:** [Valid syntax that looks wrong](#valid-syntax-that-looks-wrong) · [Behaviour that changed](#behaviour-that-changed) · [Idioms by floor](#idioms-by-floor) · [Removed or ending](#removed-or-ending)

## Valid syntax that looks wrong

Leave these alone when the floor allows them. A rewrite to the older form is churn, and the formatter may undo it.

| Code | Floor | What it means |
|---|---|---|
| `except ValueError, KeyError:` | 3.14 | Catches both. Parentheses are still required with `as`. `ruff format` removes them itself at a `py314` target |
| `lazy import x`, `lazy from x import y` | 3.15 | Loaded on first use. Module scope only: a `SyntaxError` inside a function, class or `try` |
| `[*row for row in rows]`, `{**d for d in dicts}` | 3.15 | Flattens one level |
| `t"… {value}"` | 3.14 | A `string.templatelib.Template`, not a `str`: the receiver decides how to escape `value` |
| `def f(node: Node)` above `class Node` | 3.14 | Annotations are evaluated on demand, so a forward reference needs no quotes and no future import |
| `type Rows = list[Row]`, `class Cache[T]:`, `def first[T](…)` | 3.12 | Aliases and generics without `TypeAlias`, `TypeVar` or `Generic` |
| `f"{row["name"]}"` | 3.12 | Quotes may be reused inside an f-string |

## Behaviour that changed

The same source does something different across these releases. Check the floor and the interpreter that will run it.

| Area | Since | Now | Consequence |
|---|---|---|---|
| Process pools on Linux | 3.14 | `forkserver`, not `fork`, is the default start method | Workers no longer inherit module globals set at runtime. Pass state as picklable arguments or through `initializer`, and keep the `__main__` guard |
| `asyncio.get_event_loop()` | 3.14 | Raises `RuntimeError` when no loop is running | Use `asyncio.run(main())`; inside a coroutine, `asyncio.get_running_loop()` |
| `return`, `break`, `continue` leaving a `finally` | 3.14 | `SyntaxWarning` | It discards the exception in flight. Move it out of the `finally` |
| Reading annotations | 3.14 | Built on demand; absent from a metaclass's namespace argument | Read them with `annotationlib.get_annotations(obj)`, never from `__dict__` |
| `tarfile` extraction | 3.14 | Defaults to the `data` filter | Below 3.14, pass `filter="data"` |
| Default text encoding | 3.15 | UTF-8 on every platform | Below 3.15 it follows the locale, so keep `encoding=` explicit until the floor is 3.15 |
| `strptime` with `%d` and no year | 3.15 | `ValueError` | Parse with an explicit year: `strptime(f"{year}-{text}", "%Y-%m-%d")` |
| `sqlite3.connect` | 3.15 | Every parameter after the database is keyword-only | `connect(path, timeout=5.0)` |
| A `@contextmanager` used as a decorator on an `async def` or generator | 3.15 | Stays open while the body runs | Below 3.15 it closes before the body starts. Use `with` inside the function |
| `argparse` options `-f` plus `-foo` | 3.15 | `dest` comes from `-foo` | Pass `dest=` explicitly |

## Idioms by floor

| Floor | Use | Instead of |
|---|---|---|
| 3.15 | `MISSING = sentinel("MISSING")`, annotated `int \| MISSING` | `object()` typed as `Any`, or overloading `None` |
| 3.15 | `frozendict` for a constant or hashable mapping | `MappingProxyType`, or a dict nobody may touch |
| 3.15 | `lazy import` for a heavy or annotation-only dependency | an import inside a function, `if TYPE_CHECKING:` |
| 3.15 | `TaskGroup.cancel()` to stop a group early | raising a private exception to break out |
| 3.15 | `class Payload(TypedDict, closed=True)`, or `extra_items=str` | a `TypedDict` that silently admits any key |
| 3.15 | `python -m profiling.sampling attach <pid>` | restarting the process under `cProfile` |
| 3.14 | `uuid.uuid7()` for sortable identifiers | `uuid4` as a database key, a third-party package |
| 3.14 | `Path.copy()`, `Path.move()` | `shutil.copy2`, `shutil.move` |
| 3.14 | `Executor.map(fn, items, buffersize=n)` | submitting an unbounded iterable at once |
| 3.14 | `InterpreterPoolExecutor` for pure-Python CPU work | a process pool, when every extension module supports subinterpreters |
| 3.13 | `TypeIs`, `ReadOnly`, `class Box[T = int]` | `TypeGuard`, a comment, a second overload |
| 3.13 | `@warnings.deprecated("use g()")` | a docstring note: checkers report callers of the decorated function |
| 3.13 | `copy.replace(obj, field=value)` | `dataclasses.replace` for one type and `_replace` for another |
| 3.12 | `@override`, `itertools.batched`, `Path.walk` | an unchecked override, a slicing loop, `os.walk` |

## Removed or ending

| Old | Use | State |
|---|---|---|
| `datetime.utcnow()`, `utcfromtimestamp()` | `datetime.now(UTC)`, `datetime.fromtimestamp(ts, UTC)` | Deprecated in 3.12. The old forms return a naive value that later code reads as local time |
| `from __future__ import annotations` | nothing, at floor 3.14 | Deprecated. Below 3.14, still the way to defer annotations. It turns every annotation into a string, which breaks code that inspects them |
| `asyncio.set_event_loop_policy()` | `asyncio.run(main(), loop_factory=…)` | Removed in 3.16 |
| `asyncio.iscoroutinefunction()` | `inspect.iscoroutinefunction()` | Removed in 3.16 |
| `pkg_resources` | `importlib.metadata`, `importlib.resources` | Removed in setuptools 82 |
| `distutils`, `imp`, `asyncore` | `packaging` or `setuptools`, `importlib`, `asyncio` | Removed in 3.12 |
| `cgi`, `crypt`, `imghdr`, `pipes`, `telnetlib` | a maintained package from PyPI | Removed in 3.13 |
| `ast.Num`, `ast.Str` | `ast.Constant` | Removed in 3.14 |
