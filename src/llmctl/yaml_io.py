"""Reading and writing the YAML manifests and catalogues, with the round-trip settings they need:
comments, key order and quoting survive a load and a dump."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

__all__ = [
    "read_yaml",
    "write_yaml",
    "yaml_rt",
]


def yaml_rt() -> YAML:
    """A round-trip loader that keeps comments, order and quoting.

    Every apm.yml here is mostly comment -- the reasoning behind each pin lives
    there -- so a rewrite that dropped them would be a regression even when the
    data is right.
    """
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 4096
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def read_yaml(path: Path) -> Any:
    with Path(path).open(encoding="utf-8") as handle:
        return yaml_rt().load(handle)


def write_yaml(path: Path, data: Any, header: str = "") -> None:
    with Path(path).open("w", encoding="utf-8", newline="\n") as handle:
        if header:
            handle.write(header.rstrip("\n") + "\n")
        yaml_rt().dump(data, handle)
