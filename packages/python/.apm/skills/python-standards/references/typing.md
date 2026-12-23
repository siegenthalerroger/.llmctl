---
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://github.com/python/cpython/blob/3.15/Doc/library/typing.rst"
        tracking:
          revision: "7f70c2f0e2daa7fa5138f1a988a02537fd823735"
      - url: "https://github.com/astral-sh/ty/blob/main/docs/suppression.md"
        tracking:
          revision: "2d5b396259ff6ad582b7abed950163f9a9a7c298"
---

# Typing

Detail for [python-standards §3](../SKILL.md#3-typing). Checked with ty 1.5.0 and `mypy --strict`.

**Contents:** [Untyped data at the edge](#untyped-data-at-the-edge) · [Narrowing](#narrowing) · [Exhaustive dispatch](#exhaustive-dispatch) · [Absent versus `None`](#absent-versus-none) · [Annotation-only imports](#annotation-only-imports) · [Suppressions](#suppressions)

## Untyped data at the edge

One function converts; everything after it is typed. Type the input as `object`, not `Any`, so the checker insists on the narrowing:

```python
def parse_user(payload: Mapping[str, object]) -> User:
    match payload:
        case {"name": str(name), "id": int(user_id)}:
            return User(name=name, user_id=user_id)
        case _:
            raise PayloadError(f"user payload needs str name and int id, got keys {sorted(payload)}")
```

The message names the keys, not the values: a payload may hold personal data or credentials. `bool` is a subclass of `int`, so `int()` also matches `True`; add `case {"id": bool()}` first where that matters.

`cast()` checks nothing at run time. Use it only where the line above proves the type and the checker cannot follow.

## Narrowing

`TypeIs` (3.13+) narrows both branches, and requires the narrowed type to be a subtype of the input:

```python
def is_int(value: object) -> TypeIs[int]:
    return isinstance(value, int)
```

`TypeGuard` narrows only the positive branch, and is the one to use when the target is not a subtype. `list` is invariant, so `list[str]` is not a subtype of `list[object]`, and checkers reject `TypeIs` here:

```python
def is_str_list(value: list[object]) -> TypeGuard[list[str]]:
    return all(isinstance(item, str) for item in value)
```

A `TypeIs` that returns `False` for some values of its type narrows the `else` branch wrongly, and no checker reports it. A check such as "is a positive int" is a `TypeGuard`.

## Exhaustive dispatch

`assert_never` turns a forgotten member into a type error at every dispatch site when the set grows:

```python
type Format = Literal["json", "table"]

def render(rows: Sequence[str], fmt: Format) -> str:
    match fmt:
        case "json":
            return json.dumps(rows)
        case "table":
            return "\n".join(rows)
        case _:
            assert_never(fmt)
```

## Absent versus `None`

Where `None` is a value the caller may pass, mark "not given" with a sentinel the checker understands:

```python
MISSING = sentinel("MISSING")  # 3.15+ builtin

def set_limit(value: int | None | MISSING = MISSING) -> None: ...
```

Below 3.15, use a one-member enum: `class _Missing(Enum): MISSING = auto()`, annotated `int | None | _Missing`, compared with `is`.

## Annotation-only imports

| Floor | Form |
|---|---|
| 3.15 | `lazy from decimal import Decimal`: never loaded unless something evaluates the annotation |
| 3.14 | `if TYPE_CHECKING:`, with no quotes and no future import |
| below 3.14 | `if TYPE_CHECKING:` plus `from __future__ import annotations` |

Import normally when a library reads the annotations at run time (Pydantic, FastAPI, Typer, `dataclass`-driven serialisers): a name that exists only under `TYPE_CHECKING` fails there with `NameError`.

## Suppressions

On the offending line, with the rule and the reason, in the syntax of the checker the project runs:

| Checker | Form |
|---|---|
| ty | `# ty: ignore[invalid-argument-type]  # vendor stub is wrong, vendor/client#412` |
| mypy | `# type: ignore[arg-type]  # …` |
| pyright | `# pyright: ignore[reportArgumentType]  # …` |
| ty and mypy | `# type: ignore[arg-type, ty:invalid-argument-type]  # …` |

ty does not act on a mypy code, and mypy ignores a comment placed on its own line above the code.
