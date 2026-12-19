---
name: "Load Go Skills"
description: "Loads the Go standards skill before any edit, plus the program, tooling and gopls skills when the task calls for them. Applies when writing, editing or reviewing .go files, go.mod or go.work."
# Copilot
applyTo: "**/*.go, **/go.mod, **/go.work"
# Claude Code
paths: ["**/*.go", "**/go.mod", "**/go.work"]
---

# Go Development

When working with Go files, load and read the following skills **before making any edits**. Do not defer loading until a later turn.

- [Go Standards and Patterns](../skills/go-standards/SKILL.md): how the source is written, from the language level in `go.mod` through errors, concurrency and tests. Applies to every `.go` file, including tests and the body of a program.
- [Go Script Standards](../skills/go-scripts/SKILL.md): additionally, whenever the file is a standalone program run directly, outside a module or under `//go:build ignore`.
- [Go Tooling](../skills/go-tooling/SKILL.md): additionally, whenever the task touches `go.mod`, `go.work`, golangci-lint, CI, release or a toolchain migration.
- [Go gopls](../skills/go-gopls/SKILL.md): additionally, whenever the gopls MCP tools are available for navigation, symbol search or diagnostics.
