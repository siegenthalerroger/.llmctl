---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/modules/layout"
      - "https://go.dev/ref/mod"
      - "https://go.dev/doc/modules/release-workflow"
      - "https://pkg.go.dev/embed"
---

# Bootstrap and layout

**Contents:** [Layouts](#layouts) · [Generated code](#generated-code) · [Embedding](#embedding)

## Layouts

Follow [go.dev/doc/modules/layout](https://go.dev/doc/modules/layout). It describes these shapes:

| Shape | Layout |
|---|---|
| Library (one package) | Files at the module root |
| One command | `main.go` at the root, or `cmd/<name>/main.go` |
| Supporting code | `internal/<pkg>` |
| Several commands | `cmd/<name>/main.go` per binary |
| Library that also ships a CLI | Packages at the root plus `cmd/<name>/` |
| Server | Logic in `internal/`, binaries in `cmd/` |

- Start flat. Add `internal/` for code that must not be imported; add `cmd/<name>/` only for a second binary or a library that ships a CLI.
- Do not create `pkg/`. The official layout guide does not use it, and it adds a path segment to every import.
- The `golang-standards/project-layout` repository says in its own README that it is not an official standard. Its directory list is an option, not a requirement. Russ Cox's issue #117 on that repository makes the same point.
- Split reusable parts into their own modules only when a second module needs them.

## Generated code

- `//go:generate <cmd>` sits next to the code whose output it produces.
- Commit generated files, and gate with `go generate ./... && git diff --exit-code` in CI.
- Start generated files with `// Code generated ... DO NOT EDIT.` so linters and `go fix` skip them.

## Embedding

- `//go:embed` needs `import _ "embed"` (or `embed.FS` in the declaration), and paths are relative to the source file.
- Embedded files must be inside the module. Use `ignore` in `go.mod` to keep an asset tree out of `./...` while it still ships in the module zip.
