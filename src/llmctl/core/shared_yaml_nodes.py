"""Provenance entries whose YAML an alias ties to another place in the frontmatter.

This reads the composed node graph, where an alias is the very node its anchor names;
loading the block would copy that identity away.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

from ruamel.yaml import YAML
from ruamel.yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

__all__ = ["shared_node_problems"]

_MERGE_TAG = "tag:yaml.org,2002:merge"


def shared_node_problems(block: str, provenance_keys: tuple[str, ...]) -> list[str]:
    """One problem for each anchored node an entry shares, entries in document order."""
    root = YAML(typ="safe", pure=True).compose(block)
    references = _reference_counts(root)
    return [
        _problem(kind, entry, anchor)
        for kind, entry, path in _entries(root, provenance_keys)
        for anchor in _shared_anchors((*path, *_reachable(entry)), references)
    ]


def _problem(kind: str, entry: Node, anchor: str) -> str:
    url = _url(entry)
    where = f"{kind} -> {url}" if url else f"`{kind}` entry with no url"
    return (
        f"{where}: the entry shares the YAML node `&{anchor}` with another place in the "
        "frontmatter through an alias - a revision recorded there would change both"
    )


def _shared_anchors(nodes: tuple[Node, ...], references: Counter[int]) -> list[str]:
    return list(dict.fromkeys(node.anchor for node in nodes if references[id(node)] > 1))


def _children(node: Node) -> Iterator[Node]:
    if isinstance(node, MappingNode):
        for key, value in node.value:
            yield key
            yield value
    elif isinstance(node, SequenceNode):
        yield from node.value


def _reachable(start: Node) -> list[Node]:
    """`start` and everything under it, each once, so a recursive alias ends."""
    found: dict[int, Node] = {}
    pending = [start]
    while pending:
        node = pending.pop()
        if id(node) not in found:
            found[id(node)] = node
            pending += reversed(list(_children(node)))
    return list(found.values())


def _reference_counts(root: Node) -> Counter[int]:
    """How many places in the block hold each node; more than one takes an alias."""
    counts = Counter([id(root)])
    for node in _reachable(root):
        counts.update(id(child) for child in _children(node))
    return counts


def _lookup(mapping: Node, name: str, seen: frozenset[int] = frozenset()) -> tuple[Node, ...]:
    """The nodes passed from `mapping` to its value for `name`, merge keys followed;
    empty when it has none. The value is last."""
    if not isinstance(mapping, MappingNode) or id(mapping) in seen:
        return ()
    for key, value in reversed(mapping.value):
        if isinstance(key, ScalarNode) and key.value == name:
            return (key, value)
    seen |= {id(mapping)}
    for key, value in mapping.value:
        if key.tag != _MERGE_TAG:
            continue
        sources = value.value if isinstance(value, SequenceNode) else [value]
        for source in sources:
            if found := _lookup(source, name, seen):
                return (value, source, *found)
    return ()


def _entries(
    root: Node, provenance_keys: tuple[str, ...]
) -> Iterator[tuple[str, Node, tuple[Node, ...]]]:
    """Each entry node under a provenance key, with the nodes that lead to it."""
    to_metadata = _lookup(root, "metadata")
    if not to_metadata:
        return
    to_provenance = _lookup(to_metadata[-1], "provenance")
    if not to_provenance:
        return
    for kind in provenance_keys:
        to_value = _lookup(to_provenance[-1], kind)
        if not to_value:
            continue
        path = (root, *to_metadata, *to_provenance, *to_value)
        value = to_value[-1]
        for entry in value.value if isinstance(value, SequenceNode) else [value]:
            yield kind, entry, path


def _url(entry: Node) -> str:
    if not isinstance(entry, ScalarNode):
        found = _lookup(entry, "url")
        if not found:
            return ""
        entry = found[-1]
    return entry.value.strip() if isinstance(entry, ScalarNode) else ""
