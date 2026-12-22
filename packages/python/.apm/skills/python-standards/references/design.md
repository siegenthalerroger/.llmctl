# Design

Detail for [python-standards §4](../SKILL.md#4-data-modelling) and [§5](../SKILL.md#5-module-and-api-boundaries).

**Contents:** [Dataclass defaults and their limits](#dataclass-defaults-and-their-limits) · [Parse once](#parse-once) · [Functional core, imperative shell](#functional-core-imperative-shell) · [State with an owner](#state-with-an-owner) · [Instants and durations](#instants-and-durations)

## Dataclass defaults and their limits

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class Job:
    name: str
    tags: tuple[str, ...] = ()
    created_at: datetime
```

`kw_only` lets a required field follow a default, and lets a later field be added without reordering call sites.

- **`frozen` is shallow.** A `list` field can still be appended to, and it makes the instance unhashable. Use `tuple`, `frozenset`, or `frozendict` (3.15+).
- **`slots=True` removes `__dict__`,** so `functools.cached_property` raises `TypeError` on first access. Compute the value in the function that builds the object, or drop `slots`.
- **`slots=True` builds a new class.** Below 3.13, zero-argument `super()` in its methods raises `TypeError`; call the base class by name.
- **Change a copy:** `copy.replace(job, name="x")` (3.13+), or `dataclasses.replace`.
- **Annotations are not checked at run time.** `Job(name=3)` succeeds. Validation belongs in the parser that builds it.

## Parse once

Convert external input at the edge into a type that cannot hold a bad value, and pass that type from there on. A function that receives `Config` never re-checks it.

```python
def parse_config(raw: Mapping[str, object]) -> Config:
    """Convert untrusted input into a Config, or raise ConfigError."""

def run(config: Config) -> None:
    for _ in range(config.retries):
        ...
```

A second `isinstance` or `.get(key, default)` further in means the parsed type is too loose. Tighten it there. A default invented at the point of use hides the missing key from everyone.

## Functional core, imperative shell

The shell reads the clock, the disk and the network, and passes values to a core that only computes:

```python
def total_since(entries: Iterable[Entry], cutoff: datetime) -> Decimal:
    return sum((e.amount for e in entries if e.at > cutoff), start=Decimal(0))


def publish_report(source: Path, now: datetime, sink: Sink) -> None:
    entries = parse_entries(source.read_text(encoding="utf-8"))
    sink.publish(total_since(entries, now - timedelta(days=30)))
```

The core is tested with a literal list. `now` is a parameter, so no test patches the clock.

## State with an owner

A module-level dict that functions write to is shared by every caller, test and thread in the process, and nothing resets it. Give it an owner:

```python
class ResultCache:
    def __init__(self) -> None:
        self._entries: dict[str, Result] = {}
```

`functools.cache` is the exception for a pure module-level function with few distinct arguments: it never evicts. On a method it keeps every `self` alive for the life of the process.

## Instants and durations

- **An instant is an aware `datetime`.** Create it with `datetime.now(UTC)`; reject or convert naive values in the parser. Comparing naive with aware raises `TypeError`, but subtracting two naive values from different zones returns a wrong answer without one.
- **Arithmetic on a `ZoneInfo` datetime is wall-clock arithmetic.** Across a daylight-saving change, `start + timedelta(hours=24)` is not 24 hours later. Convert to UTC, add, convert back.
- **Measure elapsed time with `time.monotonic()`.** The wall clock can move backwards.
