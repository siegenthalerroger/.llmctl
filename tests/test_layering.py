"""The dependency direction between `src/llmctl/`'s packages, enforced from the source.

Every module is parsed with `ast`, its `llmctl` imports resolved to the module they
name, and each edge checked against the layers: a module imports only from its own
layer or a lower one, the two peer packages never import each other, and a package
module never imports a top-level command module. Moving code down is the fix; an
edge listed in KNOWN_EXCEPTIONS needs a reason beside it.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "llmctl"

# Lowest first. A tuple groups peers that must not import each other.
LAYERS: tuple[str | tuple[str, ...], ...] = (
    "core",
    "sources",
    "agents",
    "bundle",
    "harness",
    "pack",
    ("gates", "releases"),
)

# Command modules and the one shared entry point that sit above every package.
TOP_LEVEL = frozenset(
    {
        "__init__",
        "accept_source",
        "check",
        "check_frontmatter",
        "check_links",
        "check_licenses",
        "check_provenance",
        "check_steering",
        "check_updates",
        "gen_notices",
        "install_markers",
        "pack_marketplace",
        "release",
        "update",
        "versions",
    }
)

# (importer, imported) dotted module names, each with its reason. Empty: an edge
# that would cross a layer is resolved by moving the code it needs down.
KNOWN_EXCEPTIONS: frozenset[tuple[str, str]] = frozenset()


def _rank_of_package() -> dict[str, int]:
    ranks: dict[str, int] = {}
    for rank, layer in enumerate(LAYERS):
        for package in layer if isinstance(layer, tuple) else (layer,):
            ranks[package] = rank
    return ranks


RANK = _rank_of_package()


def _module_parts(path: Path) -> tuple[str, ...]:
    parts = path.relative_to(ROOT).with_suffix("").parts
    return parts[:-1] if parts[-1] == "__init__" else parts


def _modules() -> dict[tuple[str, ...], Path]:
    found = {}
    for path in ROOT.rglob("*.py"):
        parts = _module_parts(path)
        if parts:
            found[parts] = path
    return found


def _targets(parts: tuple[str, ...], node: ast.ImportFrom | ast.Import, known: set) -> list:
    """The `llmctl` modules one import statement names, as dotted-part tuples."""
    if isinstance(node, ast.Import):
        return [tuple(a.name.split(".")[1:]) for a in node.names if a.name.startswith("llmctl.")]
    package = parts[:-1]
    if node.level:
        base = package[: len(package) - (node.level - 1)]
        module = base + tuple(node.module.split(".") if node.module else ())
    elif node.module and node.module.split(".")[0] == "llmctl":
        module = tuple(node.module.split(".")[1:])
    else:
        return []
    targets = []
    for alias in node.names:
        candidate = (*module, alias.name)
        if candidate in known:
            targets.append(candidate)
        elif module in known:
            targets.append(module)
    return targets


def _edges() -> set[tuple[str, str]]:
    modules = _modules()
    known = set(modules)
    edges = set()
    for parts, path in modules.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for target in _targets(parts, node, known):
                if target != parts:
                    edges.add((".".join(parts), ".".join(target)))
    return edges


def _violation(importer: str, imported: str) -> str | None:
    importer_top = importer.split(".", maxsplit=1)[0]
    imported_top = imported.split(".", maxsplit=1)[0]
    if importer_top in TOP_LEVEL:
        return None
    if imported_top in TOP_LEVEL:
        return "a package module imports a top-level command module"
    if importer_top == imported_top:
        return None
    if RANK[importer_top] < RANK[imported_top]:
        return "imports from a higher layer"
    if RANK[importer_top] == RANK[imported_top]:
        return "peer packages import each other"
    return None


class LayeringTest(unittest.TestCase):
    def test_no_module_imports_from_a_higher_layer(self) -> None:
        offending = []
        for importer, imported in sorted(_edges()):
            if (importer, imported) in KNOWN_EXCEPTIONS:
                continue
            reason = _violation(importer, imported)
            if reason:
                offending.append(f"{importer} -> {imported} ({reason})")
        self.assertEqual(offending, [], "layering violations:\n" + "\n".join(offending))


class PlacementTest(unittest.TestCase):
    def test_every_module_is_in_a_layer_package_or_listed_at_top_level(self) -> None:
        unplaced = []
        for parts in _modules():
            if parts[0] in RANK or (len(parts) == 1 and parts[0] in TOP_LEVEL):
                continue
            unplaced.append(".".join(parts))
        self.assertEqual(unplaced, [], "place each new module in a package or TOP_LEVEL")
