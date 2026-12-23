"""Write an accepted pin into one declaration, changing no other bytes.

The declaration is found through the positions of the YAML nodes and edited in place:
loading and dumping the frontmatter would reformat the whole of it. A bare URL becomes
the object form, and authored `type` and `track` stay. Anything that cannot be edited
that way -- including a flow-style `tracking`, list or entry -- is refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.nodes import CollectionNode, MappingNode, Node, ScalarNode

from . import provenance as core_provenance
from .errors import LlmctlError
from .markdown_frontmatter import frontmatter_block

__all__ = ["PinError", "with_pin", "write_pin"]

_REVISION = "revision"
_ATTACHMENT_VERSIONS = "attachmentVersions"
_DASH_WIDTH = len("- ")
_BLOCK_SCALAR_STYLES = ("|", ">")


class PinError(LlmctlError):
    """A declaration that cannot be pinned without rewriting more than its pin."""


def write_pin(path: Path, *, kind: str, url: str, pin: core_provenance.Pin) -> bool:
    """`with_pin` on the file at `path`; False, leaving it untouched, when already current."""
    with path.open(encoding="utf-8", newline="") as file:
        text = file.read()
    try:
        updated = with_pin(text, kind=kind, url=url, pin=pin)
    except PinError as err:
        raise PinError(f"{path}: {err}") from err
    if updated == text:
        return False
    with path.open("w", encoding="utf-8", newline="") as file:
        file.write(updated)
    return True


def with_pin(text: str, *, kind: str, url: str, pin: core_provenance.Pin) -> str:
    """`text` with `pin` recorded on the entry that declares `url` under `kind`."""
    where = f"{kind} -> {url}"
    if not pin.revision:
        raise PinError(f"{where}: the pin has no revision")
    before = _record(text)
    index = _declaration_index(before, kind, url, where)
    tracking = before.entries[index].tracking
    if tracking and tracking.pin == pin:
        return text
    document = _Document.of(text)
    updated = _apply(text, _edits(document, kind, url, tracking, pin, where))
    _verify(before, index, pin, updated, where)
    return updated


# --- Checking the declarations ---------------------------------------------


def _record(text: str) -> core_provenance.Record:
    return core_provenance.parse_text(text.replace("\r\n", "\n"), "frontmatter.md")


def _declaration_index(record: core_provenance.Record, kind: str, url: str, where: str) -> int:
    if record.malformed:
        raise PinError(f"{where}: the provenance is malformed: {'; '.join(record.malformed)}")
    found = [i for i, entry in enumerate(record.entries) if (entry.kind, entry.url) == (kind, url)]
    if not found:
        raise PinError(f"{where}: no such declaration")
    if len(found) > 1:
        raise PinError(f"{where}: declared {len(found)} times, so the entry to pin is ambiguous")
    return found[0]


def _verify(
    before: core_provenance.Record, index: int, pin: core_provenance.Pin, updated: str, where: str
) -> None:
    entries = list(before.entries)
    tracking = replace(entries[index].tracking or core_provenance.Tracking(), pin=pin)
    entries[index] = replace(entries[index], form="object", tracking=tracking)
    after = _record(updated)
    if after.malformed or (after.declared, after.entries) != (before.declared, tuple(entries)):
        raise PinError(f"{where}: the edit would change more than this pin")


# --- Positions in the text -------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Edit:
    start: int
    end: int
    replacement: str


def _apply(text: str, edits: list[_Edit]) -> str:
    for edit in sorted(edits, key=lambda e: (e.start, e.end), reverse=True):
        text = text[: edit.start] + edit.replacement + text[edit.end :]
    return text


@dataclass(frozen=True, slots=True)
class _Document:
    """The file's text and the node tree of its frontmatter, addressed in text indexes."""

    text: str
    root: Node
    offset: int
    newline: str

    @classmethod
    def of(cls, text: str) -> _Document:
        block = frontmatter_block(text).block or ""
        root = YAML(typ="safe", pure=True).compose(block)
        newline = "\r\n" if "\r\n" in text else "\n"
        return cls(text, root, text.index("\n") + 1, newline)

    def start(self, node: Node) -> int:
        return self.offset + node.start_mark.index

    def end(self, node: Node) -> int:
        return self.offset + node.end_mark.index

    def after_colon(self, key: Node) -> int:
        return self.text.index(":", self.end(key)) + 1

    def content_end(self, node: Node, key: Node | None = None) -> int:
        """Past the last character of `node`; a block node's end mark runs further."""
        if isinstance(node, ScalarNode):
            if node.value == "" and node.style is None and key is not None:
                return self.after_colon(key)
            return len(self.text[: self.end(node)].rstrip())
        if isinstance(node, CollectionNode) and node.flow_style:
            return self.end(node)
        if isinstance(node, MappingNode):
            last_key, last_value = node.value[-1]
            return self.content_end(last_value, last_key)
        return self.content_end(node.value[-1])

    def line_start(self, index: int) -> int:
        return self.text.rfind("\n", 0, index) + 1

    def line_end(self, index: int) -> int:
        """Before the line ending of the line holding `index`."""
        end = self.text.index("\n", index)
        return end - 1 if self.text[end - 1] == "\r" else end

    def lines_after(self, index: int, lines: list[str]) -> _Edit:
        at = self.line_end(index)
        return _Edit(at, at, "".join(self.newline + line for line in lines))


def _require_block(node: Node, what: str, where: str) -> None:
    if isinstance(node, CollectionNode) and node.flow_style:
        raise PinError(f"{where}: {what} is in flow style")


def _pairs(mapping: Node) -> dict[str, tuple[Node, Node]]:
    return {key.value: (key, value) for key, value in mapping.value}


# --- Building the edits ----------------------------------------------------


def _edits(
    document: _Document,
    kind: str,
    url: str,
    tracking: core_provenance.Tracking | None,
    pin: core_provenance.Pin,
    where: str,
) -> list[_Edit]:
    provenance_key, provenance = _pairs(_pairs(document.root)["metadata"][1])["provenance"]
    _require_block(provenance, "`provenance`", where)
    key, value = _pairs(provenance)[kind]
    unit = key.start_mark.column - provenance_key.start_mark.column
    if isinstance(value, ScalarNode):
        return _listed_inline_url(document, key, value, unit, pin, where)
    _require_block(value, "the list, which would need restructuring,", where)
    item = _item(value, url, where)
    if isinstance(item, ScalarNode):
        return _expanded_item(document, item, unit, pin, where)
    _require_block(item, "the entry", where)
    if "tracking" not in _pairs(item):
        column = item.value[0][0].start_mark.column
        lines = _tracking_lines(column, unit, pin)
        return [document.lines_after(document.content_end(item), lines)]
    return _changed_pin_fields(document, _pairs(item)["tracking"][1], tracking, pin, where)


def _item(sequence: Node, url: str, where: str) -> Node:
    for item in sequence.value:
        node = item if isinstance(item, ScalarNode) else _pairs(item)["url"][1]
        if node.value.strip() == url:
            return item
    raise PinError(f"{where}: the declaration has no place in the YAML tree")


def _listed_inline_url(
    document: _Document,
    key: Node,
    value: ScalarNode,
    unit: int,
    pin: core_provenance.Pin,
    where: str,
) -> list[_Edit]:
    """`adaptedFrom: "<url>"` as a one-item list; a comment stays on the key's line."""
    if value.style in _BLOCK_SCALAR_STYLES or value.start_mark.line != key.start_mark.line:
        raise PinError(f"{where}: an inline URL must be on the line of its key")
    dash = key.start_mark.column + unit
    lines = [
        f"{' ' * dash}- {_url_field(value)}",
        *_tracking_lines(dash + _DASH_WIDTH, unit, pin),
    ]
    return [
        _Edit(document.after_colon(key), document.end(value), ""),
        document.lines_after(document.end(value), lines),
    ]


def _expanded_item(
    document: _Document, item: ScalarNode, unit: int, pin: core_provenance.Pin, where: str
) -> list[_Edit]:
    if item.style in _BLOCK_SCALAR_STYLES:
        raise PinError(f"{where}: the URL is a block scalar")
    end = document.content_end(item)
    lines = _tracking_lines(item.start_mark.column, unit, pin)
    return [
        _Edit(document.start(item), end, _url_field(item)),
        document.lines_after(end, lines),
    ]


def _url_field(url: ScalarNode) -> str:
    return f"url: {_quoted(url.value.strip())}"


def _quoted(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def _pin_fields(pin: core_provenance.Pin) -> dict[str, str]:
    """The pin's fields as written, in the order they are written."""
    fields = {_REVISION: _quoted(pin.revision or "")}
    if pin.attachment_versions:
        versions = dict(pin.attachment_versions)
        fields[_ATTACHMENT_VERSIONS] = json.dumps(versions, ensure_ascii=False)
    return fields


def _tracking_lines(column: int, unit: int, pin: core_provenance.Pin) -> list[str]:
    indent = " " * column
    child = indent + " " * unit
    return [
        f"{indent}tracking:",
        *(f"{child}{name}: {value}" for name, value in _pin_fields(pin).items()),
    ]


def _changed_pin_fields(
    document: _Document,
    node: Node,
    tracking: core_provenance.Tracking | None,
    pin: core_provenance.Pin,
    where: str,
) -> list[_Edit]:
    _require_block(node, "`tracking`", where)
    old = tracking.pin if tracking else core_provenance.Pin()
    changed = [
        name
        for name, differs in (
            (_REVISION, old.revision != pin.revision),
            (_ATTACHMENT_VERSIONS, old.attachment_versions != pin.attachment_versions),
        )
        if differs
    ]
    pairs = _pairs(node)
    fields = _pin_fields(pin)
    edits = [
        _replaced_value(document, *pairs[name], fields[name], where)
        if name in fields
        else _removed_field(document, *pairs[name], where)
        for name in changed
        if name in pairs
    ]
    missing = [name for name in changed if name in fields and name not in pairs]
    if missing:
        edits.append(_added_fields(document, node, missing, fields))
    return edits


def _replaced_value(
    document: _Document, key: Node, value: Node, rendered: str, where: str
) -> _Edit:
    start = document.after_colon(key)
    end = document.content_end(value, key)
    replaced = document.text[start:end]
    if "\n" in replaced and "#" in replaced:
        raise PinError(f"{where}: replacing `{key.value}` would drop a comment")
    return _Edit(start, end, f" {rendered}")


def _removed_field(document: _Document, key: Node, value: Node, where: str) -> _Edit:
    start = document.line_start(document.start(key))
    end = document.text.index("\n", document.content_end(value, key)) + 1
    if "#" in document.text[start:end]:
        raise PinError(f"{where}: removing `{key.value}` would drop a comment")
    return _Edit(start, end, "")


def _added_fields(
    document: _Document, node: Node, missing: list[str], fields: dict[str, str]
) -> _Edit:
    """Keeps `revision` ahead of `attachmentVersions`, whichever of the two is new."""
    pairs = _pairs(node)
    indent = " " * node.value[0][0].start_mark.column
    lines = [f"{indent}{name}: {fields[name]}" for name in missing]
    if missing == [_REVISION] and _ATTACHMENT_VERSIONS in pairs:
        at = document.line_start(document.start(pairs[_ATTACHMENT_VERSIONS][0]))
        return _Edit(at, at, lines[0] + document.newline)
    if missing == [_ATTACHMENT_VERSIONS] and _REVISION in pairs:
        key, value = pairs[_REVISION]
        return document.lines_after(document.content_end(value, key), lines)
    return document.lines_after(document.content_end(node), lines)
