---
name: "go-scripts"
description: "Single-file Go program discipline: a stdlib-only file run with go run or the sh polyglot line, a run/main split for exit codes, flag and signal handling, and the criteria for moving the file into a module. ALWAYS invoke before creating or editing a standalone .go file that is run rather than imported, such as automation, a one-off, a helper or a CI step. Do not add a third-party import to a single file, promise an executable or self-contained file, or tell the user to go get anything first; a dependency goes into a module. Source conventions belong to go-standards; modules, lint, CI and release to go-tooling. Keywords: script, standalone, one-off, go run, shebang, polyglot, single file, exit code, flag, signal, go:build ignore."
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/mod"
      - "https://go.dev/cmd/go"
      - "https://pkg.go.dev/flag"
      - "https://pkg.go.dev/os/signal"
---

# Go Scripts

A single-file Go program is a self-contained artifact: someone copies the file, runs it, and it works, with no setup step. Everything below serves that property. Verified on Go 1.27.5 unless marked otherwise.

## 1. Dependencies: stdlib only

- **A single file imports only the standard library.** The toolchain has no inline dependency metadata: golang/go#61788 was closed as a duplicate of #36513, and no accepted proposal exists.
- **Anything with a third-party import lives in a module.** Put a `//go:build ignore` helper under `scripts/` in the module and run it from the module root with `go run ./scripts/name.go`. Its versions come from the module's `go.mod` and `go.sum`. A helper with heavy dependencies gets its own `cmd/` package instead.
- **Never write "run go get first".** A file that needs a `go get` is a module.

## 2. Invocation

- **Go rejects a `#!` line** (`illegal character U+0023 '#'`), so a `.go` file cannot be executed directly: `./script.go` exits 126. Do not set the executable bit on one.
- **Run it with `go run script.go`**, which works in any directory with stdlib imports.
- **For `sh script.go`, use the polyglot first line** from [script-template.md](./references/script-template.md). Leave a blank line between it and the `package` clause: gofmt otherwise attaches the line to the package doc and rewrites it.
- Third-party shebang runners (gos, gorun, scriptisto, yaegi) were not run; gos needs a `#!` line that Go itself rejects, and yaegi does not support modules.

## 3. Exit codes

- **`go run` exits 1 whenever the program exits non-zero** (verified: a program exiting 7 makes `go run` exit 1). A caller that branches on the code needs a built binary: `go build -o bin/name script.go && bin/name`.
- **`log.Fatal` and `os.Exit` skip deferred calls.** Put the work in `run(args, stdout, stderr) int` with its defers, and have `main` only call `os.Exit(run(...))`.
- **Use 0 for success, 1 for runtime failure, 2 for a usage error** from `flag` parsing. Use `flag.ErrHelp` to exit 0 on `-h`.

## 4. Arguments, signals and streams

- **Parse with `flag.NewFlagSet(name, flag.ContinueOnError)`** and set its output to stderr. `ContinueOnError` lets `run` decide the exit code instead of `flag` calling `os.Exit`.
- **Cancel on `SIGINT` and `SIGTERM`** with `signal.NotifyContext`, `defer stop()`, and pass the context to everything that blocks.
- **Results go to stdout; diagnostics go to stderr.** A piped script must not interleave logs into its output.
- **Read secrets from the environment**, never from a flag: flags appear in the process list and in shell history.

## 5. Destructive scripts

- **Default to a dry run** when the script deletes, overwrites, moves or publishes. Require an explicit `-apply` (or `-yes`) to act.
- **Validate every argument before the first side effect.**
- **Report each item**, and stop on the first failure unless the operator asked for continue-on-error. A half-finished run must show where it stopped.

## 6. Graduate into a module

Move the file into a module (`go mod init`, `cmd/<name>/main.go`, logic into `internal/`) when any of these holds:

- It gains a third-party import.
- It exceeds one file or about 200 lines.
- It needs tests; `go test` needs a package.
- Callers need the real exit code (`go run` collapses it to 1).
- A second repository or person depends on it.
- CI runs it, or it needs a pinned toolchain (`go` and `toolchain` lines live only in `go.mod`).

Then apply [go-tooling](../go-tooling/SKILL.md): lint, `go vet`, `go build -trimpath`.

## 7. Checklist

- [ ] Imports are stdlib only; no `go get` instructions
- [ ] No `#!` line and no executable bit; invoked as `go run` or `sh` with the polyglot line
- [ ] Blank line between the polyglot line and `package`
- [ ] `main` calls `os.Exit(run(...))`; defers live in `run`
- [ ] `flag.ContinueOnError`; usage errors exit 2
- [ ] Results on stdout, diagnostics on stderr
- [ ] Destructive actions gated behind a dry run
- [ ] Still one file and under the graduation criteria in section 6

## References

- [script-template.md](./references/script-template.md): the compile-checked template and the `//go:build ignore` helper pattern
- [go-tooling](../go-tooling/SKILL.md): modules, lint, CI and release once a script graduates
