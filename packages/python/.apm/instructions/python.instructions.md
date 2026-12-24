---
name: "Load Python Skills"
description: "Loads the Python standards core before editing .py or .pyi files, and the script or tooling skills only when the task needs them."
# Copilot
applyTo: "**/*.py, **/*.pyi, **/pyproject.toml"
# Claude Code
paths: ["**/*.py", "**/*.pyi", "**/pyproject.toml"]
---

# Python Development

Before editing a `.py` or `.pyi` file, read [Python Standards](../skills/python-standards/SKILL.md). Its task index routes to references; load a reference only for the task it names.

Load other skills only when the task needs them:

- [Python Scripts](../skills/python-scripts/SKILL.md): a file that is run rather than imported, such as automation, a one-off tool or a CI helper.
- `modern-python`: changes to `pyproject.toml`, dependencies, the build backend, or linter and type-checker configuration. Git hooks for checks on commit follow the rule in [Python Standards](../skills/python-standards/SKILL.md).
