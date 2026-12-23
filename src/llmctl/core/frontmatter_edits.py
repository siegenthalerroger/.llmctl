"""Splice text into a file at the positions of its frontmatter's YAML nodes.

Loading and dumping the frontmatter would reformat the whole of it; these edits leave
every byte outside them as it was.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ruamel.yaml import YAML
from ruamel.yaml.nodes import CollectionNode, MappingNode, Node, ScalarNode

from .markdown_frontmatter import frontmatter_block

__all__ = ["Document", "Edit", "apply"]


@dataclass(frozen=True, slots=True)
class Edit:
    """Replace `text[start:end]`."""

    start: int
    end: int
    replacement: str


def apply(text: str, edits: Iterable[Edit]) -> str:
    for edit in sorted(edits, key=lambda e: (e.start, e.end), reverse=True):
        text = text[: edit.start] + edit.replacement + text[edit.end :]
    return text


@dataclass(frozen=True, slots=True)
class Document:
    """The file's text and the node tree of its frontmatter, addressed in text indexes."""

    text: str
    root: Node
    offset: int

    @classmethod
    def of(cls, text: str) -> Document:
        block = frontmatter_block(text).block or ""
        root = YAML(typ="safe", pure=True).compose(block)
        return cls(text, root, text.index("\n") + 1)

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

    def newline_of(self, index: int) -> str:
        """The ending of the line holding `index`; a file may mix both kinds."""
        return "\r\n" if self.text.startswith("\r\n", self.line_end(index)) else "\n"

    def lines_after(self, index: int, lines: list[str]) -> Edit:
        at = self.line_end(index)
        newline = self.newline_of(index)
        return Edit(at, at, "".join(newline + line for line in lines))
