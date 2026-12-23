---
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/asyncio-task.rst"
        tracking:
          revision: "55e6b9f565a130cbf9820e0e12eff1890e1719c1"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/concurrent.futures.rst"
        tracking:
          revision: "ddb1a8e0ac71944abc3b313496ee34339c3ce5ec"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/subprocess.rst"
        tracking:
          revision: "b88ecf4e542e15c16f5d754b9aeab9d96beefee0"
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/logging.rst"
        tracking:
          revision: "f7614cc898e14dfc619c4433b222e8249384b0e5"
---

# Runtime

Detail for [python-standards §7](../SKILL.md#7-errors) to [§10](../SKILL.md#10-concurrency). Behaviour checked on Python 3.13 and 3.15.

**Contents:** [Errors](#errors) · [Paths from outside](#paths-from-outside) · [Subprocesses](#subprocesses) · [Context managers](#context-managers) · [Logging](#logging) · [Task groups](#task-groups) · [Cancellation and deadlines](#cancellation-and-deadlines) · [Limits and blocking calls](#limits-and-blocking-calls) · [Executors](#executors)

## Errors

Wrap only the call that can fail, translate it into the package's own exception, and keep the cause:

```python
class ConfigError(Exception):
    """Base for every failure this package raises."""


def load_config(path: Path) -> Config:
    text = path.read_text(encoding="utf-8")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as err:
        raise ConfigError(f"{path} is not valid JSON") from err
    return parse_config(raw)
```

`parse_config` sits outside the `try`, so a bug in it is not reported as bad JSON. `FileNotFoundError` passes through: it already names the path.

**Absence.** `find_user()` returns `User | None`; `get_user()` raises. Offer one per lookup and name it that way.

**A fallback hides a failure.** `except Exception: return []` makes an outage look like an empty result. Return a default only where the specification asks for one, for the named exception, with a log line.

### A flagged handler

The docstring says the error propagates, and a linter flags the bare `except`:

```python
def parse_quantity(text: str) -> int:
    """Return the quantity. Raises ValueError if text is not a number."""
    try:
        return int(text)
    except:
        return 0
```

Changing it to `except ValueError:` clears the warning and keeps the bug: bad input still becomes `0`. The fix is `return int(text)` with no handler, plus a test that `parse_quantity("x")` raises.

## Paths from outside

Joining an absolute path discards the base, and `is_relative_to` compares text, so resolve before comparing:

```python
def resolve_inside(root: Path, name: str) -> Path:
    base = root.resolve()
    target = (base / name).resolve()
    if not target.is_relative_to(base):
        raise ValueError(f"{name!r} is outside {base}")
    return target
```

This rejects `../secret`, `/etc/passwd` and a symlink that leads out. It does not stop another process swapping a directory between the check and the `open`.

## Subprocesses

```python
try:
    subprocess.run(
        ["git", "clone", "--", url, str(dest)],
        check=True, capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
except subprocess.CalledProcessError as err:
    raise CloneError(f"git clone {url} failed: {err.stderr.strip()}") from err
```

- `--` stops a URL that begins with `-` from being read as an option.
- `str(CalledProcessError)` leaves out `stderr`. With `capture_output=True`, nobody sees the reason unless the handler adds it.

## Context managers

A generator-based context manager needs `try`/`finally` around `yield`. Without it, an exception in the `with` body skips the teardown:

```python
@contextmanager
def lock_file(path: Path) -> Iterator[None]:
    path.touch(exist_ok=False)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)
```

## Logging

Handle an exception once. Either log it where it is dealt with, or let it propagate:

```python
logger = logging.getLogger(__name__)

for repo in repos:
    try:
        sync(repo)
    except SyncError:
        logger.exception("sync failed for %r", repo)
        failed.append(repo)
```

Only the entry point calls `basicConfig`, sets levels or adds handlers. A URL can carry a token in its query string: log the host and path when it comes from outside.

## Task groups

`TaskGroup` awaits every task and cancels the rest when one fails. Failures arrive as an `ExceptionGroup`, so a plain `except StorageError` around the group never matches:

```python
try:
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(fetch(url)) for url in urls]
except* StorageError as failures:
    raise SyncError(f"{len(failures.exceptions)} of {len(urls)} fetches failed") from failures
return [task.result() for task in tasks]
```

- **`SyncError` reaches the caller as itself only when every failure matched.** With any other failure it arrives inside a group beside it, so an entry point also handles `ExceptionGroup`.
- **`return`, `break` and `continue` are a `SyntaxError` inside `except*`.**
- **Partial results wanted:** catch inside each task and return the outcome, or use `asyncio.gather(..., return_exceptions=True)` and inspect every element.
- **Plain `asyncio.gather` leaves the siblings running** after the first failure.
- **Keep a reference to a task created outside a group.** The loop holds only a weak one, so the task can be collected before it finishes.

## Cancellation and deadlines

- **Let `CancelledError` propagate.** `asyncio.timeout` and `TaskGroup` work through it. After cleanup, `raise`; use `finally` where no branch is needed. `except Exception` does not catch it; `except BaseException` and a bare `except` do.
- **Put the deadline at the call site** with `async with asyncio.timeout(30):`, which raises `TimeoutError`.
- **Awaiting a task you cancelled raises `CancelledError`.** Suppress it for that one `await` only.

## Limits and blocking calls

A group over a long list starts everything at once. Bound it:

```python
limit = asyncio.Semaphore(10)

async def fetch_limited(url: str) -> bytes:
    async with limit:
        return await fetch(url)
```

Any synchronous I/O inside a coroutine stops every other task, including `requests`, `time.sleep`, `Path.read_text` and most database drivers. Use the async client, or `await asyncio.to_thread(path.read_text, encoding="utf-8")`. Cancelling that `await` does not stop the thread.

## Executors

```python
with ThreadPoolExecutor(max_workers=8) as pool:
    results = list(pool.map(fetch, urls))
```

- **Consume the iterator.** `pool.map(...)` whose result is dropped discards every exception.
- **Process pools pickle everything** and re-import the main module: pass module-level functions, keep the `__main__` guard, and hand state over with `initializer`.
- **CPU-bound pure Python:** `ProcessPoolExecutor`, or `InterpreterPoolExecutor` on 3.14+. Threads help only on a free-threaded build, which is supported since 3.14 but not the default; `sys._is_gil_enabled()` reports which is running.
