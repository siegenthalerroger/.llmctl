---
name: "go-standards"
description: "Go source-text conventions: language level from the go directive, types and zero values, package and API boundaries, errors, resources, concurrency and context, logging, test policy and naming. Use when writing, reviewing or refactoring .go files, including _test.go files, HTTP handlers and clients, command entry points, goroutines and error paths. Not for go.mod, go.work, golangci-lint, CI or releases — use go-tooling; not for single-file program mechanics — use go-scripts."
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/spec"
      - "https://go.dev/ref/mem"
      - "https://go.dev/doc/devel/release"
      - "https://go.dev/doc/go1.21"
      - "https://go.dev/doc/go1.22"
      - "https://go.dev/doc/go1.23"
      - "https://go.dev/doc/go1.24"
      - "https://go.dev/doc/go1.25"
      - "https://go.dev/doc/go1.26"
      - "https://go.dev/doc/go1.27"
      - "https://go.dev/doc/comment"
      - "https://go.dev/doc/modules/layout"
      - "https://go.dev/doc/toolchain"
    adaptedFrom:
      - url: "https://go.dev/wiki/CodeReviewComments"
        license: CC-BY-4.0
        fidelity: inspiration-only
        took: "The review rules on error strings, initialisms, receiver names, getters, import renaming and interface placement, restated in sections 3, 4, 6 and 11."
      - url: "https://google.github.io/styleguide/go/guide"
        license: CC-BY-3.0
        fidelity: inspiration-only
        took: "The least-mechanism principle that orders the strictness tiers."
      - url: "https://github.com/uber-go/guide/blob/master/style.md"
        license: Apache-2.0
        fidelity: inspiration-only
        took: "The advice on panics and init, restated in sections 4 and 6."
        tracking:
          revision: "37c45b52bf9adf36ccff5db54187cdf4d45e0cc9"
      - url: "https://github.com/spf13/go-skills/blob/383c2f8916313b7f1260a6d15d92a468e4ecc89e/go/SKILL.md#L89-L115"
        license: MIT
        fidelity: inspiration-only
        took: "The dependency order of the necessity ladder's rungs 3 to 5: standard library, then a module go.mod already requires, before a new module."
      - url: "https://github.com/xobotyi/cc-foundry/blob/a112645863b7423438173367b3f8d8b1c3471b09/plugins/golang/skills/golang/SKILL.md#L117-L137"
        license: MIT
        fidelity: partly-derived
        took: "The inner-block := shadowing gotcha, and the shared-backing-array append gotcha with copying slices and maps at API boundaries."
---

# Go Standards

Conventions for Go **source text**. Prefer the version that makes a wrong call impossible over the version that checks for it.

Read this for every `.go` edit; load a reference only for the task it names.

## Task index

| Task | Read |
|---|---|
| Generic methods (1.27), `new(expr)` optional pointers (1.26) | [design.md](./references/design.md) |
| Error mapping at an HTTP boundary | [runtime.md#errors](./references/runtime.md#errors) |
| Commands: `main`, exit codes, flags, signals, child processes | [commands.md](./references/commands.md) |
| Files from outside, processes, writers | [runtime.md#resources](./references/runtime.md#resources) |
| HTTP clients and servers, timeouts, bodies, transport, shutdown | [runtime.md#network-and-http](./references/runtime.md#network-and-http) |
| Service logging and `slog` setup | [runtime.md#logging](./references/runtime.md#logging) |
| Channels, mutexes, context, limits | [runtime.md#concurrency-and-context](./references/runtime.md#concurrency-and-context) |
| Goroutine ownership, shutdown, leaks | the `go-concurrency-lifecycle` skill, installed beside this one |
| Feature for the module's `go` directive | [idioms.md](./references/idioms.md) |
| Speed, benchmarks, PGO | [performance.md](./references/performance.md) |
| Writing or reviewing tests | [testing.md](../go-tooling/references/testing.md) |
| afero, Cobra or Viper, module publishing, context audit | [project-skills.md](./references/project-skills.md) |

Module, lint, CI and release work: `go-tooling`. Single-file programs: `go-scripts`.

## 1. Language level

- Read the `go` directive in `go.mod` before judging any code, including code that looks old.
- Never use a feature above the directive. Raising it is its own change.
- No constraint: target the current stable release. Confirm a symbol with `go doc` before relying on it.

## 2. Strictness tiers

| Tier | What it is | Also applies |
|---|---|---|
| **Program** | `package main`, run directly | `gofmt`, `go vet`, every error checked; `main` only calls `os.Exit(run(...))` ([commands.md](./references/commands.md)) |
| **Package** | Imported by another package | Doc comment on every exported name; sentinel or typed errors where callers branch; no mutable package state |
| **Service** | Long-running or networked | [Network and HTTP](./references/runtime.md#network-and-http) timeouts; [logging](./references/runtime.md#logging); a stop condition for every goroutine |

A program becomes a package the moment something imports it. Re-tier it then.

## 3. Types

- **Zero value useful.** `var c Counter` works without a constructor. A constructor only when zero is invalid.
- **Keep nil versus empty where the API exposes it.** `encoding/json` turns a nil `[]string` into `null`. Use `len(s) == 0` only where that is immaterial.
- **Closed sets: `iota` types with a named `Unknown` zero value.**
- **`time.Time` for instants, `time.Duration` for spans;** put a unit in the name when a `Duration` cannot be used (`TimeoutSeconds`).
- **Never copy a value holding a mutex or `WaitGroup`. Use `any`, never `interface{}`.**
- **Slices and maps share their backing store.** Return `slices.Clone` or `maps.Clone` of internal or mutex-guarded state, and clone a shared base slice before `append`: with spare capacity, the second append overwrites the first.
- **`new(expr)` (1.26+) for optional pointer fields.** Tag every marshalled field; `omitzero` (1.24+) for structs.

## 4. Package and API boundaries

- **Interfaces are consumer-side and small;** accept interfaces, return structs.
- **Names:** lower-case, singular, no stutter. Never `util`, `common`, `helpers`, `misc`, `base`, `shared` or `lib`.
- **`internal/` for everything not meant for import.** No `init()`, no mutable package state that controls behaviour.
- **Functional options** at three or more optional settings. Never a `context.Context` in options.
- **Add a module only for what the standard library, an existing `require` or a few lines cannot do.** Check [idioms.md](./references/idioms.md) for the standard-library replacement first.

## 5. Control flow

- **Handle the error first and return.** No `else` after a `return`.
- **Stay synchronous;** the caller adds `go`. **`defer` never in a loop body;** never `os.Exit` with a `defer` pending.
- **Never shadow a predeclared identifier. Assign with `=` when the target is an outer variable;** `:=` in an inner block declares a new one, and `go vet` does not report it.

## 6. Errors

- **Never discard an error with `_`** unless a comment says why it cannot fail.
- **Lower-case strings that state the action:** `load config "x": ...`. Put `%w` last, except a sentinel that names the category, which goes first (`%w: user %s`); `%v` hides a cause callers must not match.
- **Add context the callee lacks;** do not repeat what the wrapped error says.
- **Match with `errors.Is`, or `errors.AsType[E]` (1.26+).** Never compare `err.Error()` strings.
- **Handle once:** return it, or log it at the top. `errors.Join` for independent failures. Return `error`, never a concrete error pointer.
- **Check `err` before using results invalid on error.** `io.Reader` may return `n > 0` with an error: use those bytes first.
- **Panic only for programmer errors** and `Must*` with constants. Never let a panic cross a package API.

## 7. Resources and processes

- **`defer f.Close()` after a successful open;** a writer captures the `Close` error in a named result.
- **`os.OpenRoot` (1.24+) for any path from outside.** A prefix check is not containment.
- **`exec.CommandContext` with an argument list,** never `sh -c` with input. Cancelling it sends SIGKILL: a child that must stop cleanly gets `cmd.Cancel` and `cmd.WaitDelay` ([commands.md](./references/commands.md#child-processes)). Put `--` before operands taken from input when the tool supports it.
- **Timeouts and body bounds** for clients and servers: [runtime.md#network-and-http](./references/runtime.md#network-and-http).

## 8. Logging

- **`log/slog` only.** Build one `*slog.Logger` in `main` and pass it down. Libraries never configure logging.
- **Constant message, structured attributes.** Never log secrets, tokens or personal data.
- **Setup and hot paths:** [runtime.md#logging](./references/runtime.md#logging).

## 9. Concurrency and context

- **Every goroutine has a stop condition and a waiter.** Ownership and shutdown reviews: `go-concurrency-lifecycle`.
- **`ctx` is the first parameter and is never stored.** `context.Background()` only in `main`, `init` and entry points.
- **`sync.WaitGroup.Go` (1.25+)** for groups; `Wait` stays in the spawner.
- **Sender closes the channel.** Size a channel to the sends only when each sender sends exactly once; a stream needs a cancellation-aware send ([runtime.md](./references/runtime.md#producers-stop-on-context)).
- **Named mutex fields,** never embedded; typed atomics; every concurrent access serialised.
- **Never call `t.Fatal` from another goroutine.**

## 10. Tests

- **During iteration, run the tests of the changed packages,** with `-race` where the project uses it.
- **The full suite belongs to go-tooling's final check set**, which the project's task runner or CI runs. Do not run `go test ./...` as an iteration step.
- **A standalone file outside a module is checked by name:** `go vet file.go`, `go run file.go`.
- Conventions: [testing.md](../go-tooling/references/testing.md). A bug fix ships with a test that fails before the fix.

## 11. Comments, naming and format

- **Every exported name has a godoc comment** ([syntax](https://go.dev/doc/comment)). Comments explain why.
- **MixedCaps; initialisms keep one case** (`userID`, `URL`). Receivers are one or two letters. Getters have no `Get` prefix.
- **`gofmt` output is not negotiable;** imports form two groups, standard library first.

## 12. Security

- **`crypto/rand` for secrets;** parameterised queries; `html/template` for HTML; no credentials in source or logs.
- **`net.JoinHostPort` and `url.URL`,** never string splicing. A suppression names the rule and a reason.

## 13. Diagnostics

Fix only diagnostics this edit caused, from the language server or a build, including affected callers. Report pre-existing failures separately; do not edit unrelated packages to clear them.

## 14. Finish

- `go` directive respected; tier rules met; `gofmt` and `go vet` clean.
- Tests of changed packages pass (`-race` where used); the full suite is the project's final check.
