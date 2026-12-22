---
name: "go-scripts"
description: "Single-file Go programs run with go run or the sh polyglot line: stdlib-only imports, invocation, the go run exit-code collapse, //go:build helper files inside a module, and the move into a module. Use when writing or editing a standalone .go file that is run rather than imported, such as automation, a one-off tool, a helper or a CI step. Not for main, flags, signals or exit codes — use go-standards; not for modules or CI — use go-tooling."
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/mod"
      - "https://go.dev/cmd/go"
---

# Go Scripts

A single-file Go program is a self-contained artifact: someone copies the file, runs it, and it works, with no setup step. Everything below serves that property. Verified on Go 1.27.5 unless marked otherwise.

**The command lifecycle is in go-standards [commands.md](../go-standards/references/commands.md)** and applies to a script unchanged: the `main`/`run` split, flags, streams, signals, exit codes, child processes and dry-run gating. This skill covers only what is specific to one file.

## 1. Dependencies: stdlib only

- **A single file imports only the standard library.** The toolchain has no inline dependency metadata: golang/go#61788 was closed as a duplicate of #36513, and no accepted proposal exists.
- **Anything with a third-party import lives in a module.** Put the helper under `scripts/` in the module with the build tag `//go:build helper`, and run it from the module root with `go run ./scripts/name.go`. Its versions come from the module's `go.mod` and `go.sum`. A helper with heavy dependencies gets its own `cmd/` package instead.
- **Do not use `//go:build ignore` for a helper that imports a module.** `go mod tidy` skips ignore-tagged files, so it deletes the `require` the helper needs, and the next `go run` fails with "replaced but not required" (reproduced on Go 1.27.5 with two local modules). Use `ignore` only when the module's other code already requires every import the helper uses.
- **Never write "run go get first".** A file that needs a `go get` is a module.

## 2. Invocation

- **Go rejects a `#!` line** (`illegal character U+0023 '#'`), so a `.go` file cannot be executed directly: `./script.go` exits 126. Do not set the executable bit on one.
- **Run it with `go run script.go`**, which works in any directory with stdlib imports.
- **For `sh script.go`, use the polyglot first line** from [script-template.md](./references/script-template.md). Leave a blank line between it and the `package` clause: gofmt otherwise attaches the line to the package doc and rewrites it.
- **Check a standalone file by name:** `go vet file.go`, then `go run file.go`. A file outside a module has no `./...` to test.
- Third-party shebang runners (gos, gorun, scriptisto, yaegi) were not run; gos needs a `#!` line that Go itself rejects, and yaegi does not support modules.

## 3. Exit codes under `go run`

- **`go run` and the polyglot line exit 1 whenever the program exits non-zero** (verified: a program exiting 7 makes `go run` exit 1). A caller that branches on the code needs a built binary: `go build -o bin/name script.go && bin/name`.
- Which codes to return is in [commands.md](../go-standards/references/commands.md#exit-codes).

## 4. Graduate into a module

Move the file into a module (`go mod init`, `cmd/<name>/main.go`, logic into `internal/`) when any of these holds:

- It gains a third-party import.
- It exceeds one file or about 200 lines.
- It needs tests; `go test` needs a package.
- Callers need the real exit code (`go run` collapses it to 1).
- A second repository or person depends on it.
- CI runs it, or it needs a pinned toolchain (`go` and `toolchain` lines live only in `go.mod`).

`run` moves into `cmd/<name>/main.go` unchanged. Then apply [go-tooling](../go-tooling/SKILL.md): lint, `go vet`, `go build -trimpath`.

## 5. Checklist

- [ ] Imports are stdlib only; no `go get` instructions
- [ ] No `#!` line and no executable bit; invoked as `go run` or `sh` with the polyglot line
- [ ] A helper that imports a module uses `//go:build helper`, not `ignore`, and `go mod tidy -diff` passes
- [ ] Blank line between the polyglot line and `package`
- [ ] Lifecycle per [commands.md](../go-standards/references/commands.md): `main` only calls `os.Exit(run(...))`, `flag.ContinueOnError`, results on stdout, destructive actions behind a dry run
- [ ] A caller that branches on the exit code runs a built binary, not `go run`
- [ ] Still one file and under the graduation criteria in section 4

## References

- [script-template.md](./references/script-template.md): the compile-checked template and the `//go:build helper` module helper pattern
- [commands.md](../go-standards/references/commands.md): `main` and `run`, flags, streams, signals, exit codes, child processes, dry runs
- [go-tooling](../go-tooling/SKILL.md): modules, lint, CI and release once a script graduates
