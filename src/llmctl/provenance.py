"""Shared provenance/licence model for the gates, the notices and the drift audit.

One parse of `metadata.provenance`, one obligation table, one path->default-licence
rule, so the four consumers cannot disagree about what a file claims. Anything outside
the documented shape -- a block that yields no entries, an entry with no `url`, a block
or a file licence written somewhere the parser does not read, an unknown key or field --
is reported as malformed rather than skipped: a file that silently stops being tracked
is the failure this exists to make loud. The convention itself is in
CONTRIBUTING.md#repository-frontmatter-provenance-convention.
"""

from __future__ import annotations

import difflib
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import frontmatter
from ruamel.yaml import YAML
from ruamel.yaml.constructor import SafeConstructor

from .workspace import INSTALL_OUTPUT

__all__ = [
    "ADAPTED",
    "BINDING",
    "DEFAULT_CODE",
    "DEFAULT_CONTENT",
    "ENTRY_FIELDS",
    "FENCE",
    "FIDELITIES",
    "KNOWN_LICENSES",
    "OBLIGATION",
    "PERMITTED_OUTBOUND",
    "PROVENANCE_KEYS",
    "Entry",
    "Frontmatter",
    "Record",
    "default_license_for",
    "effective_fidelity",
    "frontmatter_block",
    "is_content",
    "iter_files",
    "parse",
]

# --- The licence model -----------------------------------------------------

# Repo defaults by path. Content is CC-BY-SA-4.0, tooling is MIT; see LICENSE.
DEFAULT_CONTENT = "CC-BY-SA-4.0"
DEFAULT_CODE = "MIT"

# Fidelity -> does upstream expression travel into the local file?
# Ideas and structure are not protected expression, so the first two attach nothing.
OBLIGATION = {
    "inspiration-only": False,
    "structural-echo": False,
    "partly-derived": True,
    "largely-derived": True,
}
FIDELITIES = tuple(OBLIGATION)

# Upstream licence -> what the local file may be licensed under, when terms attach.
# MIT permits sublicensing, so an MIT upstream can be carried under either default
# as long as the notice travels. The copyleft licences permit only themselves.
PERMITTED_OUTBOUND = {
    "MIT": ("MIT", "CC-BY-SA-4.0"),
    "BSD-2-Clause": ("MIT", "CC-BY-SA-4.0"),
    "BSD-3-Clause": ("MIT", "CC-BY-SA-4.0"),
    "ISC": ("MIT", "CC-BY-SA-4.0"),
    "Apache-2.0": ("Apache-2.0",),
    "CC-BY-4.0": ("CC-BY-4.0", "CC-BY-SA-4.0"),
    "CC-BY-SA-4.0": ("CC-BY-SA-4.0",),
    "GPL-3.0": ("GPL-3.0",),
    "MPL-2.0": ("MPL-2.0",),
    # Public-domain dedications reserve nothing, so any outbound licence is
    # permitted and no notice has to travel. Still recorded, and still credited
    # under Acknowledgements, because attribution is a courtesy we keep.
    "Unlicense": ("MIT", "CC-BY-SA-4.0"),
    "CC0-1.0": ("MIT", "CC-BY-SA-4.0"),
    # CC-BY-NC-4.0 permits copying with attribution but forbids commercial use,
    # which neither repo default can absorb: CC-BY-SA-4.0's ShareAlike requires
    # the adaptation be licensed CC-BY-SA, which permits commercial use, and MIT
    # cannot carry an NC restriction either. Listed with no permitted outbound,
    # so a source under it is usable only at a fidelity that attaches nothing --
    # take the shape, never the prose -- and anything above `structural-echo`
    # fails the gate rather than silently relicensing.
    "CC-BY-NC-4.0": (),
    # W3C-20150513 permits copying and porting with the full notice carried, so
    # in isolation it would sit with the permissive licences above. It is listed
    # with no permitted outbound deliberately, to force a re-read of LICENSE.md
    # before anything above `structural-echo` is used.
    "W3C-20150513": (),
    # No grant of rights at all -- nothing is permitted. Such a source is usable
    # only at a fidelity that attaches no obligation (`inspiration-only` or
    # `structural-echo`): take the idea or the shape, never the wording. `NONE`
    # is a source that states no licence (a repository without LICENSE, a book,
    # a blog), `Proprietary` a vendor documentation site that reserves all rights,
    # `NOASSERTION` a licence not yet established. Reproducing any of them has
    # no licensable remedy, so the only fix is rewriting.
    "NONE": (),
    "NOASSERTION": (),
    "Proprietary": (),
}
KNOWN_LICENSES = tuple(PERMITTED_OUTBOUND)

# Files carrying steering content. Everything else in the tree is code/config.
# Markdown, in any case and under either extension: the customization types
# (`*.agent.md`, `*.prompt.md`, `*.instructions.md`, `SKILL.md`) are all Markdown,
# and so are the `references/` files they link to -- which is where a reproduced
# spec table is most likely to land. Listing the four types would exclude exactly
# those, and every consumer (licence gate, notices, drift audit) reads them all alike:
# a reference page declares its own upstream, and `SKILL.md` never stands in for it.
CONTENT_SUFFIXES = (".md", ".markdown")

# `authoritativeSpec` holds binding normative sources; `adaptedFrom` holds ordinary
# adaptations and borrowed material. The key says which, whether or not anything
# was copied -- so a drift review of the former assesses every normative change
# relevant to the declared subject, and `took` never narrows it.
BINDING = "authoritativeSpec"
ADAPTED = "adaptedFrom"
PROVENANCE_KEYS = (ADAPTED, BINDING)

# The fields an object entry may carry. Anything else is a misspelling (`licence`,
# `fidelty`), not an extension, and reading past it would judge the entry without it.
ENTRY_FIELDS = ("url", "license", "fidelity", "took")

# Names a misplaced block or file licence goes by, compared by `_resembles`, so a case,
# separator, dotted or near-miss spelling of a key in the wrong place is caught with it.
_METADATA_NAMES = ("metadata",)
_PROVENANCE_NAMES = ("provenance", "adaptedfrom", "authoritativespec")
_LICENSE_NAMES = ("license", "licence", "licenses", "licences")
# SequenceMatcher ratio from which a key counts as a typo of one of those names: one
# dropped or swapped letter (`provenace`, `metdata`) clears it, unrelated keys do not.
_NEAR_MISS = 0.85

# What each kind of malformed declaration costs, said in the message that reports it.
_BLOCK = "nothing in it is tracked"
_ENTRY = "this entry is not tracked"
_FIELD = "the field is ignored, so the entry is judged without it"
_UNREAD = "none of this frontmatter is read, so the file declares no provenance and no licence"
# The block starts on the line after the opening fence, which is line 1.
_FIRST_BLOCK_LINE = 2


def is_content(path: str | Path) -> bool:
    """Whether a file name is Markdown steering content, whatever its case."""
    return Path(path).name.lower().endswith(CONTENT_SUFFIXES)


def default_license_for(path: str | Path) -> str:
    """The repo default for a path, before any per-file `license:` override."""
    return DEFAULT_CONTENT if is_content(path) else DEFAULT_CODE


# --- Frontmatter fences ----------------------------------------------------

FENCE = "---"
_BOM = "\ufeff"


@dataclass(frozen=True, slots=True)
class Frontmatter:
    """The YAML between a file's fences, or what is wrong with the fences."""

    block: str | None
    problems: tuple[str, ...] = ()


def frontmatter_block(text: str) -> Frontmatter:
    """The YAML between the fences, or None with each fence problem.

    The one fence rule both readers apply: the opening `---` is the first line, at
    column zero, with nothing before it, and the block closes at the first later line
    that is `---` at column zero. Text that starts like a block but breaks that rule is
    a problem, not a file without frontmatter: a block that is silently skipped is the
    failure this exists to make loud.
    """
    head = text.removeprefix(_BOM)
    body = head.lstrip()
    lines = body.split("\n")
    if not lines[0].startswith(FENCE):
        return Frontmatter(None)
    problems = []
    if text.startswith(_BOM):
        problems.append("a byte order mark precedes the opening fence")
    if body != head:
        problems.append("leading whitespace precedes the opening fence")
    if lines[0].rstrip() != FENCE:
        problems.append(f"the opening fence is `{lines[0].rstrip()}`, not `---`")
    closing = _closing_line(lines)
    if closing is None:
        return Frontmatter(None, (*problems, _missing_closing_fence(lines)))
    if problems:
        return Frontmatter(None, tuple(problems))
    return Frontmatter("\n".join(lines[1:closing]))


def _closing_line(lines: list[str]) -> int | None:
    return next((i for i in range(1, len(lines)) if lines[i].rstrip() == FENCE), None)


def _missing_closing_fence(lines: list[str]) -> str:
    if any(line.strip() == FENCE for line in lines[1:]):
        return "the closing `---` fence is indented"
    return "no closing `---` fence"


# --- Frontmatter parsing ---------------------------------------------------


class _RepeatedKeys(SafeConstructor):
    """Loads a block as ruamel does, recording each key a mapping sets twice.

    ruamel raises on the first repeat. The parser needs every one, and keeps the last
    value through python-frontmatter, so the value loaded here is read only for its shape.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.repeated: list[tuple[str, int]] = []

    # ruamel's signature names every argument and ty checks the override against it,
    # so the names stay even though only `key_node` and `mapping` are read.
    def check_mapping_key(
        self,
        node: Any,  # noqa: ARG002
        key_node: Any,
        mapping: Any,
        key: Any,
        value: Any,  # noqa: ARG002
    ) -> bool:
        if key not in mapping:
            return True
        self.repeated.append((str(key), key_node.start_mark.line + _FIRST_BLOCK_LINE))
        return False


def _block_value(block: str) -> tuple[Any, list[str]]:
    """The block's YAML value, and a problem for each key it sets more than once."""
    yaml = YAML(typ="safe", pure=True)
    yaml.Constructor = _RepeatedKeys
    value = yaml.load(block)
    repeated = [
        f"`{key}` is set again at line {line}: the parser keeps the last value, "
        "so the earlier one is ignored"
        for key, line in yaml.constructor.repeated
    ]
    return ({} if value is None else value), repeated


def _unread(path: str | Path, default: str, problems: tuple[str, ...]) -> Record:
    return Record(str(path), None, default, malformed=tuple(f"{p} - {_UNREAD}" for p in problems))


@dataclass(frozen=True, slots=True)
class Entry:
    """One upstream a file declares, under the provenance key it came from."""

    url: str | None
    form: Literal["string", "object"]
    kind: str = ""
    license: str | None = None
    fidelity: str | None = None
    took: str | None = None


@dataclass(frozen=True, slots=True)
class Record:
    """One file's provenance: what it claims, and what it got wrong claiming it."""

    path: str
    declared: str | None
    effective: str
    entries: tuple[Entry, ...] = ()
    malformed: tuple[str, ...] = ()


def _resembles(key: object, names: tuple[str, ...]) -> bool:
    """Whether `key`'s last dotted segment is one of `names` under some spelling.

    Case and separators are dropped, a prefix (`metadata_provenance`) still ends in the
    name, and a near-miss typo (`provenace`) is close enough. YAML keys need not be
    strings.
    """
    last = "".join(c for c in str(key).split(".")[-1].lower() if c.isalpha())
    return any(
        last.endswith(name) or difflib.SequenceMatcher(None, last, name).ratio() >= _NEAR_MISS
        for name in names
    )


def _kind_of(value: object) -> str:
    """How a value that is not the expected type reads in a message."""
    if value is None:
        return "empty"
    for types, name in (
        (bool, "a boolean"),  # before int: bool is an int
        ((int, float), "a number"),
        (str, "a string"),
        (list, "a list"),
        (dict, "a mapping"),
    ):
        if isinstance(value, types):
            return name
    return f"a {type(value).__name__}"


def _hint(name: object, allowed: tuple[str, ...]) -> str:
    folded = {a.lower(): a for a in allowed}
    close = difflib.get_close_matches(str(name).lower(), folded, n=1)
    return f"; did you mean `{folded[close[0]]}`?" if close else ""


def _allowed(names: tuple[str, ...]) -> str:
    return ", ".join(f"`{n}`" for n in names)


def _is_http_url(url: str) -> bool:
    """One absolute http(s) URL: a scheme and a host, and no whitespace to hold a second."""
    parts = urlsplit(url)
    return (
        parts.scheme in ("http", "https")
        and bool(parts.netloc)
        and not any(char.isspace() for char in url)
    )


def _url_problem(url: str, kind: str) -> str:
    return f"`{kind}` has an entry whose url `{url}` is not one absolute http(s) URL - {_ENTRY}"


def _entries(value: object, kind: str) -> tuple[list[Entry], list[str]]:
    """Normalise one provenance key's value into entries, and every problem found doing it.

    Three forms are accepted, as documented in source-url-reference.md: a URL string, a
    list of URL strings, or a list of objects carrying `url` plus any of `license` /
    `fidelity` / `took`. An entry with no usable `url` is reported and dropped.
    """
    if isinstance(value, str):
        value = [value]
    elif not isinstance(value, list):
        return [], [f"`{kind}` is {_kind_of(value)}, not a URL or a list of entries - {_BLOCK}"]
    if not value:
        return [], [f"`{kind}` yields no entries - {_BLOCK}"]
    entries, problems = [], []
    for item in value:
        if isinstance(item, dict):
            entry, found = _object_entry(item, kind)
            problems += found
        elif isinstance(item, str) and item.strip():
            url = item.strip()
            entry = Entry(url, "string", kind) if _is_http_url(url) else None
            if entry is None:
                problems.append(_url_problem(url, kind))
        else:
            entry = None
            problems.append(f"`{kind}` has an entry with no url - {_ENTRY}")
        if entry:
            entries.append(entry)
    return entries, problems


def _object_entry(item: dict, kind: str) -> tuple[Entry | None, list[str]]:
    """One object-form entry, or None when it has no usable `url`, and its problems.

    A field outside `ENTRY_FIELDS`, or one that is not a string, is reported and ignored
    while the entry is kept, so the drift audit still tracks it.
    """
    url = item.get("url")
    if url is not None and not isinstance(url, str):
        return None, [
            f"`{kind}` has an entry whose `url` is {_kind_of(url)}, not a string - {_ENTRY}"
        ]
    url = (url or "").strip()
    where = f"{kind} -> {url}" if url else f"`{kind}` entry with no url"
    problems = [
        f"{where}: unknown field `{name}` (allowed: {_allowed(ENTRY_FIELDS)}"
        f"{_hint(name, ENTRY_FIELDS)}) - {_FIELD if url else _ENTRY}"
        for name in item
        if name not in ENTRY_FIELDS
    ]
    if not url:
        return None, [*problems, f"`{kind}` has an entry with no url - {_ENTRY}"]
    if not _is_http_url(url):
        return None, [_url_problem(url, kind)]
    fields: dict[str, str | None] = {}
    for name in ("license", "fidelity", "took"):
        raw = item.get(name)
        if raw is None or isinstance(raw, str):
            fields[name] = _text(raw)
            continue
        # str() of a list or a YAML 1.1 boolean (`took: no`) reads as text, and a truthy
        # `took` would claim a borrowing nobody recorded.
        problems.append(f"{where}: `{name}` is {_kind_of(raw)}, not a string - {_FIELD}")
        fields[name] = None
    entry = Entry(url, "object", kind, fields["license"], fields["fidelity"], fields["took"])
    return entry, problems


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _declared(provenance: dict) -> tuple[tuple[Entry, ...], tuple[str, ...]]:
    """Every entry under a provenance key, and every problem found reading the block.

    A key that is not one of `PROVENANCE_KEYS` is reported, never read as the key it
    resembles; the valid keys beside it are still read.
    """
    entries, malformed = [], []
    for key, value in provenance.items():
        if key not in PROVENANCE_KEYS:
            malformed.append(
                f"`metadata.provenance.{key}` is not a provenance key (allowed: "
                f"{_allowed(PROVENANCE_KEYS)}{_hint(key, PROVENANCE_KEYS)}) - {_BLOCK}"
            )
            continue
        found, problems = _entries(value, key)
        entries += found
        malformed += problems
    malformed += _shared_urls(entries)
    return tuple(entries), tuple(malformed)


def _shared_urls(entries: list[Entry]) -> list[str]:
    """Each URL a file records under both provenance keys, reported once per URL."""
    adapted = {entry.url for entry in entries if entry.kind == ADAPTED}
    binding = {entry.url for entry in entries if entry.kind == BINDING}
    return [
        f"`{url}` is under both `{ADAPTED}` and `{BINDING}`: a source sits under one key, "
        "and this file judges it twice, so one entry is redundant"
        for url in sorted(adapted & binding, key=str)
    ]


def _misplaced(metadata: dict, licence: str) -> list[str]:
    """Provenance and file-licence keys written where the parser does not read them.

    The whole frontmatter outside `metadata.provenance` is searched, so a block pasted
    one level too deep (`metadata.metadata.provenance`) is caught as well. Reported even
    beside a valid `metadata.provenance`, which is still read: the canonical placement
    is the only format, so a second one is an error, not an input.
    """
    elsewhere = f"provenance belongs under `metadata.provenance` - {_BLOCK}"
    misread = f"the file's own licence is the top-level `license` field, so it stays `{licence}`"
    found: list[str] = []

    def walk(node: object, path: tuple[str, ...]) -> None:
        for item in node if isinstance(node, list) else ():
            walk(item, path)
        for key, value in node.items() if isinstance(node, dict) else ():
            where = ".".join((*path, str(key)))
            if (path, key) in (((), "license"), (("metadata",), "provenance")):
                continue
            if (path, key) == ((), "metadata"):
                walk(value, ("metadata",))
            elif not path and _resembles(key, _METADATA_NAMES):
                found.append(f"`{where}` is not read: the key is `metadata`, and {elsewhere}")
            elif _resembles(key, _PROVENANCE_NAMES):
                found.append(f"`{where}` is not read: {elsewhere}")
            elif path in ((), ("metadata",)) and _resembles(key, _LICENSE_NAMES):
                found.append(f"`{where}` is not read: {misread}")
            else:
                walk(value, (*path, str(key)))

    walk(metadata, ())
    return found


def parse(path: str | Path) -> Record:
    """Read one file's provenance.

    A block that yields no entries, an entry with no `url`, a `metadata.provenance` that
    is not a non-empty mapping, and a provenance block or file licence written anywhere
    the parser does not read, all land in `malformed` rather than being dropped: a file
    that silently stops being tracked is the failure this exists to make loud. So do the
    fence and shape problems `frontmatter_block` and the YAML load report.
    """
    default = default_license_for(path)
    text = Path(path).read_text(encoding="utf-8")
    fence = frontmatter_block(text)
    if fence.problems:
        return _unread(path, default, fence.problems)
    if fence.block is None:
        return Record(str(path), None, default)
    try:
        value, repeated = _block_value(fence.block)
        metadata = frontmatter.loads(text).metadata
    except Exception as exc:  # YAML errors surface as several exception types
        reason = str(exc).split("\n")[0]
        return _unread(path, default, (f"frontmatter does not parse as YAML: {reason}",))
    if not isinstance(value, dict):
        return _unread(
            path, default, (f"the frontmatter is {_kind_of(value)}, not a mapping of keys",)
        )

    declared = _text(metadata.get("license"))
    malformed = [*repeated, *_misplaced(metadata, declared or default)]
    entries: tuple[Entry, ...] = ()
    container = metadata.get("metadata")
    if container is not None and not isinstance(container, dict):
        malformed.append(
            f"`metadata` is {_kind_of(container)}, not a mapping - `metadata.provenance` "
            f"cannot be read, so {_BLOCK}"
        )
    elif isinstance(container, dict) and "provenance" in container:
        provenance = container["provenance"]
        if isinstance(provenance, dict) and provenance:
            entries, problems = _declared(provenance)
            malformed += problems
        else:
            what = "empty" if provenance in (None, {}, [], "") else _kind_of(provenance)
            malformed.append(
                f"`metadata.provenance` is {what}, not a mapping of "
                f"{_allowed(PROVENANCE_KEYS)} - {_BLOCK}"
            )
    return Record(str(path), declared, declared or default, entries, tuple(malformed))


def effective_fidelity(entry: Entry) -> str:
    """The fidelity to judge an entry by, applying the documented defaults.

    A bare `authoritativeSpec` URL asserts a citation -- nothing reproduced -- and
    so does an object entry that states no fidelity. The licence gate rejects such an
    object when it records `took`, so this default never judges a recorded borrowing.
    A bare `adaptedFrom` URL asserts whole-file derivation.
    """
    if entry.fidelity:
        return entry.fidelity
    if entry.kind == BINDING:
        return "inspiration-only"
    return "largely-derived"


# Copies rather than sources: APM dependencies, and the deploy mirrors `apm install`
# writes beside a package. A vendored upstream carries its own adaptedFrom and a
# deployed mirror carries the same one twice, so walking either would attribute an
# upstream's provenance to this repository. `build/` and `LICENSES/` are not here: the
# pack writes them at the repository root and inside bundles, outside this walk, so an
# authored directory of either name under `packages/` or `.apm/` is read.
SKIP_DIRS = {".git", "node_modules", "__pycache__", *INSTALL_OUTPUT}


def iter_files(root: str | Path) -> Iterator[str]:
    """Every authored content file under `packages/` and `.apm/`.

    Repo-root docs carry no provenance, so there is nothing to check on them.
    """
    for base in ("packages", ".apm"):
        top = Path(root) / base
        if not top.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(top):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            for name in sorted(filenames):
                if is_content(name):
                    yield str(Path(dirpath) / name)
