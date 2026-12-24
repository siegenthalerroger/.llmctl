"""Write an accepted pin into one declaration, changing no other bytes.

The declaration is found through the positions of the YAML nodes and edited in place:
loading and dumping the frontmatter would reformat the whole of it. A bare URL becomes
the object form, and authored `type` and `track` stay. Anything that cannot be edited
that way -- including a flow-style `tracking`, list or entry, and anything reached
through a YAML alias or merge key -- is refused.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from ruamel.yaml.nodes import CollectionNode, MappingNode, Node, ScalarNode

from . import provenance as core_provenance
from .errors import LlmctlError
from .frontmatter_edits import Document, Edit, apply

__all__ = ["PinError", "pinned_bytes", "with_pin", "write_pin"]

_REVISION = "revision"
_ATTACHMENT_VERSIONS = "attachmentVersions"
_DASH_WIDTH = len("- ")
_BLOCK_SCALAR_STYLES = ("|", ">")


class PinError(LlmctlError):
    """A declaration that cannot be pinned without rewriting more than its pin."""


def write_pin(path: Path, *, kind: str, url: str, pin: core_provenance.Pin) -> bool:
    """`with_pin` on the file at `path`; False, leaving it untouched, when already current."""
    data = path.read_bytes()
    try:
        updated = pinned_bytes(data, kind=kind, url=url, pin=pin)
    except PinError as err:
        raise PinError(f"{path}: {err}") from err
    if updated == data:
        return False
    path.write_bytes(updated)
    return True


def pinned_bytes(data: bytes, *, kind: str, url: str, pin: core_provenance.Pin) -> bytes:
    """`with_pin` on a file's content as stored, so its line endings survive."""
    return with_pin(data.decode("utf-8"), kind=kind, url=url, pin=pin).encode("utf-8")


def with_pin(text: str, *, kind: str, url: str, pin: core_provenance.Pin) -> str:
    """`text` with `pin` recorded on the entry that declares `url` under `kind`."""
    where = f"{kind} -> {url}"
    if not pin.revision:
        raise PinError(f"{where}: the pin has no revision")
    before = _record(text)
    index = _declaration_index(before, kind, url, where)
    tracking = before.entries[index].tracking
    try:
        edits = _edits(Document.of(text), kind, url, pin, where)
    except PinError:
        # A current pin that cannot be laid out canonically is still recorded.
        if tracking and tracking.pin == pin:
            return text
        raise
    if not edits:
        return text
    updated = apply(text, edits)
    _verify(before, index, pin, updated, where)
    return updated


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


def _require_block(node: Node, what: str, where: str) -> None:
    if isinstance(node, CollectionNode) and node.flow_style:
        raise PinError(f"{where}: {what} is in flow style")


def _pairs(mapping: Node) -> dict[str, tuple[Node, Node]]:
    return {key.value: (key, value) for key, value in mapping.value}


def _require_written_after(node: Node, anchor: Node, where: str) -> None:
    """Refuse a node, or any part of it, that is an alias of text before `anchor`:
    editing it would change what was written elsewhere."""
    if node.start_mark.index < anchor.end_mark.index:
        raise PinError(f"{where}: the declaration uses a YAML alias")
    if isinstance(node, MappingNode):
        for key, value in node.value:
            _require_written_after(key, anchor, where)
            _require_written_after(value, key, where)
    elif isinstance(node, CollectionNode):
        for item in node.value:
            _require_written_after(item, anchor, where)


def _child(mapping: Node, name: str, where: str) -> tuple[Node, Node]:
    """The key and value of `name`, both written in place rather than aliased or merged."""
    pairs = _pairs(mapping)
    if name not in pairs:
        raise PinError(f"{where}: `{name}` has no place in the YAML tree (merge key?)")
    key, value = pairs[name]
    if value.start_mark.index < key.end_mark.index:
        raise PinError(f"{where}: `{name}` is a YAML alias")
    return key, value


def _edits(
    document: Document, kind: str, url: str, pin: core_provenance.Pin, where: str
) -> list[Edit]:
    _, metadata = _child(document.root, "metadata", where)
    provenance_key, provenance = _child(metadata, "provenance", where)
    _require_block(provenance, "`provenance`", where)
    key, value = _child(provenance, kind, where)
    unit = key.start_mark.column - provenance_key.start_mark.column
    if isinstance(value, ScalarNode):
        return _listed_inline_url(document, key, value, unit, pin, where)
    _require_block(value, "the list, which would need restructuring,", where)
    item = _find_entry_by_url(value, url, where)
    _require_written_after(item, key, where)
    if isinstance(item, ScalarNode):
        return _expanded_item(document, item, unit, pin, where)
    _require_block(item, "the entry", where)
    if "tracking" not in _pairs(item):
        column = item.value[0][0].start_mark.column
        lines = _tracking_lines(column, unit, pin)
        return [document.lines_after(document.content_end(item), lines)]
    return _changed_pin_fields(document, _pairs(item)["tracking"][1], pin, where)


def _find_entry_by_url(sequence: Node, url: str, where: str) -> Node:
    for item in sequence.value:
        if isinstance(item, ScalarNode):
            node = item
        elif "url" in _pairs(item):
            node = _pairs(item)["url"][1]
        else:
            continue
        if node.value.strip() == url:
            return item
    raise PinError(f"{where}: the declaration has no place in the YAML tree (merge key?)")


def _listed_inline_url(
    document: Document,
    key: Node,
    value: ScalarNode,
    unit: int,
    pin: core_provenance.Pin,
    where: str,
) -> list[Edit]:
    """`adaptedFrom: "<url>"` as a one-item list; a comment stays on the key's line."""
    if value.style in _BLOCK_SCALAR_STYLES or value.start_mark.line != key.start_mark.line:
        raise PinError(f"{where}: an inline URL must be on the line of its key")
    dash = key.start_mark.column + unit
    lines = [
        f"{' ' * dash}- {_url_field(value)}",
        *_tracking_lines(dash + _DASH_WIDTH, unit, pin),
    ]
    return [
        Edit(document.after_colon(key), document.end(value), ""),
        document.lines_after(document.end(value), lines),
    ]


def _expanded_item(
    document: Document, item: ScalarNode, unit: int, pin: core_provenance.Pin, where: str
) -> list[Edit]:
    if item.style in _BLOCK_SCALAR_STYLES:
        raise PinError(f"{where}: the URL is a block scalar")
    end = document.content_end(item)
    lines = _tracking_lines(item.start_mark.column, unit, pin)
    return [
        Edit(document.start(item), end, _url_field(item)),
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
    document: Document, node: Node, pin: core_provenance.Pin, where: str
) -> list[Edit]:
    """Edits for every pin field whose source text is not its canonical rendering."""
    _require_block(node, "`tracking`", where)
    pairs = _pairs(node)
    fields = _pin_fields(pin)
    edits = []
    for name in (_REVISION, _ATTACHMENT_VERSIONS):
        if name not in pairs:
            continue
        key, value = pairs[name]
        if name not in fields:
            edits.append(_removed_field(document, key, value, where))
        elif _source_of_value(document, key, value) != f" {fields[name]}":
            edits.append(_replaced_value(document, key, value, fields[name], where))
    missing = [name for name in fields if name not in pairs]
    if missing:
        edits.append(_added_fields(document, node, missing, fields))
    return edits


def _source_of_value(document: Document, key: Node, value: Node) -> str:
    return document.text[document.after_colon(key) : document.content_end(value, key)]


def _replaced_value(document: Document, key: Node, value: Node, rendered: str, where: str) -> Edit:
    start = document.after_colon(key)
    end = document.content_end(value, key)
    replaced = _source_of_value(document, key, value)
    if "\n" in replaced and "#" in replaced:
        raise PinError(f"{where}: replacing `{key.value}` would drop a comment")
    return Edit(start, end, f" {rendered}")


def _removed_field(document: Document, key: Node, value: Node, where: str) -> Edit:
    start = document.line_start(document.start(key))
    end = document.text.index("\n", document.content_end(value, key)) + 1
    if "#" in document.text[start:end]:
        raise PinError(f"{where}: removing `{key.value}` would drop a comment")
    return Edit(start, end, "")


def _added_fields(
    document: Document, node: Node, missing: list[str], fields: dict[str, str]
) -> Edit:
    """Keeps `revision` ahead of `attachmentVersions`, whichever of the two is new."""
    pairs = _pairs(node)
    indent = " " * node.value[0][0].start_mark.column
    lines = [f"{indent}{name}: {fields[name]}" for name in missing]
    if missing == [_REVISION] and _ATTACHMENT_VERSIONS in pairs:
        at = document.line_start(document.start(pairs[_ATTACHMENT_VERSIONS][0]))
        return Edit(at, at, lines[0] + document.newline_of(at))
    if missing == [_ATTACHMENT_VERSIONS] and _REVISION in pairs:
        key, value = pairs[_REVISION]
        return document.lines_after(document.content_end(value, key), lines)
    return document.lines_after(document.content_end(node), lines)
