---
name: "Load Go Skills"
description: "Loads the Go standards core before editing .go, go.mod or go.work files, and the script or tooling skills only when the task needs them."
# Copilot
applyTo: "**/*.go, **/go.mod, **/go.work"
# Claude Code
paths: ["**/*.go", "**/go.mod", "**/go.work"]
---

# Go Development

Before editing a Go file, read [Go Standards and Patterns](../skills/go-standards/SKILL.md). Its task index routes to references; load a reference only for the task it names.

Load other skills only when the task needs them:

- [Go Script Standards](../skills/go-scripts/SKILL.md): a single-file program run with `go run`, outside a module or as a `//go:build helper` file inside one.
- [Go Tooling](../skills/go-tooling/SKILL.md): changes to `go.mod`, `go.work`, golangci-lint, CI, release or the toolchain.
