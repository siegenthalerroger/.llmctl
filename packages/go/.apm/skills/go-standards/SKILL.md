---
name: "go-standards"
description: "Authoring conventions for Go source text: language level from the go directive, zero values and types, package and API boundaries, errors, resources, concurrency and context, slog, tests and doc comments. ALWAYS invoke when writing, reviewing or refactoring .go files, including tests and the body of a standalone program. Do not write or review Go from recall or from an upstream Go skill alone — go.mod, golangci-lint, CI and release belong to go-tooling, and single-file program mechanics to go-scripts. Keywords: go, golang, errors, wrap, context, goroutine, generics, interface, slog, iterator, range, testing, gofmt, doc comment."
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
        took: "The review rules on error strings, initialisms, receiver names, getters, import renaming and interface placement, restated as §4, §6 and §11."
      - url: "https://google.github.io/styleguide/go/guide"
        license: CC-BY-3.0
        fidelity: inspiration-only
        took: "The least-mechanism principle that orders the strictness tiers."
      - url: "https://github.com/uber-go/guide/blob/master/style.md"
        license: Apache-2.0
        fidelity: inspiration-only
        took: "The advice on panics and init, restated as §4 and §6."
---

# Go Standards and Patterns

Conventions for Go **source text**: what the code says, how it is shaped, and where its boundaries sit. Prefer the version that makes a wrong call impossible over the version that checks for it.

Compile-checked ✅/❌ examples live in `references/` and are linked from each section. Load them on demand.

**Scope boundary.** This skill does not configure anything. `go.mod` and `go.work`, the golangci-lint configuration, CI, vulnerability scanning, module release and migrating a module's tooling are owned by the **`go-tooling`** skill. The single-file program form — `package main` outside a module, `//go:build ignore`, shebangs and exit codes — is owned by **`go-scripts`**. Upstream Go skills installed beside this package are reference material; where they disagree with this skill, this skill wins for the source text.

## 1. Language level first

Read the `go` directive in the module's `go.mod` before judging any code, including code that looks old.

- **Every version-gated rule names its version.** `1.22` means the rule applies only when the `go` directive is 1.22 or later. Loop-variable semantics, timer channels, generic aliases and printf checks all change with the directive (see [idioms.md](./references/idioms.md)).
- **Never use a feature above the directive.** Raising the directive is a deliberate change in its own commit, not a side effect of an edit.
- **Default for a module with no constraint:** the current stable release (1.27 today). Default for an existing module: keep its directive and use what it allows.
- **Do not carry shims for unsupported releases.** Go 1.25 is end-of-life; code that exists only to support it is dead weight.
- **Run `go version` before trusting an API.** Confirm a symbol exists in the installed toolchain with `go doc` rather than from memory.

## 2. Strictness tiers

Pick the tier from what the package *is*. Every later section applies at the tier it names.

| Tier | What it is | Required |
|---|---|---|
| **Program** | `package main`, run directly, not imported | `gofmt`, `go vet`, every error checked; `log.Fatal` in `main` is acceptable; no abstractions the program does not use |
| **Package** | Any package another package imports | Doc comment on every exported name; typed or sentinel errors where callers branch; no package-level mutable state; `go test -race` passes |
| **Service** | A long-running process or an API that crosses a network | Timeouts on every client and server; `log/slog`; context propagated; every goroutine has a stop condition |

The dangerous tier is the middle one. A program becomes a package the moment something imports it; treat "this started as a script" as history.

## 3. Types and data modelling

- **Make the zero value useful.** `var c Counter` must work without a constructor (`sync.Mutex`, `bytes.Buffer` are the model). A constructor is required only when the zero value is invalid, and then it returns a usable value. See [design.md](./references/design.md#zero-values).
- **Return `nil` for "no slice", test with `len(s) == 0`.** Never distinguish nil from empty in an API.
- **Model a closed set as a named type with `iota`.** Make the zero value a named `Unknown` so a forgotten assignment is visible. Default; may change when zero is a documented, sane state.
- **Use `time.Time` for instants and `time.Duration` for spans.** Where a format cannot carry a `Duration`, put the unit in the name: `TimeoutSeconds`.
- **Never copy a value that contains a mutex, a `WaitGroup` or a `bytes.Buffer`.** Pass a pointer. `go vet` reports the copy.
- **Use `any`, never `interface{}`.** Avoid `any` in a signature when a concrete type or a one-method interface works.
- **Use `new(expr)` (Go 1.26+) for optional pointer fields.** Do not write a `ptr[T]` helper or a temporary variable for it.
- **Tag every marshalled field.** `json:"name"` on each field so a rename cannot change the wire format; `omitzero` (1.24+) for structs such as `time.Time`, because `omitempty` never omits a struct.

## 4. Package and API boundaries

- **Consumer-side interfaces, small.** The package that calls a method declares the interface, with one to three methods. The producer returns a concrete type. Default; the producer exports an interface only when the interface is itself the product (a protocol).
- **Accept interfaces, return structs.** Callers receive the full API; implementers can add methods freely.
- **No interface for mocking on the implementer side.** Test through the real type's public API or a test double in a `_test` package.
- **Compile-time proof of satisfaction** for every exported type that must implement an interface: `var _ http.Handler = (*Handler)(nil)`.
- **Names:** lower-case, singular, no underscores, no stutter (`chubby.File`, not `chubby.ChubbyFile`). Never `util`, `common`, `helpers`, `misc`, `base`, `shared` or `lib`.
- **`internal/` for everything not meant for import.** The compiler enforces the boundary; a repo-wide `pkg/` directory is not a boundary.
- **No `init()`.** Default. If a stdlib-style registration requires it, keep it deterministic: no I/O, no environment reads, no goroutines, no dependence on another `init`.
- **No mutable package-level state** that controls behaviour. Pass dependencies as parameters or fields.
- **Options for optional settings.** Use functional options (`type Option func(*T)`) once a public constructor has three or more optional settings. Never put a `context.Context` in an options struct.
- **Never rename an import** unless two imports collide or the package name differs from its path's last element. Never use `import .`.

See [design.md](./references/design.md#package-and-api-boundaries) for ✅/❌ examples.

## 5. Functions and control flow

- **Handle the error first and return.** The happy path stays at the left margin; no `else` after a `return`.
- **Stay synchronous.** Return results and let the caller add `go` when it wants concurrency; the caller then owns the lifetime.
- **Name results only to document same-typed results or to change them in a `defer`.** No naked returns outside a short function.
- **Use `for i := range n`, `min`, `max`, `clear`, `slices` and `maps`** instead of hand loops (1.21+ and 1.22+).
- **Expose a large or lazy sequence as `iter.Seq` or `iter.Seq2` (1.23+).** Honour the `yield` return value: stop when it returns false. Return a slice when callers need random access.
- **Use `strings.Cut`, `CutPrefix` and `CutSuffix`** instead of `Index` plus slicing, and `strings.SplitSeq` (1.24+) in a range loop.
- **Use the comma-ok form of a type assertion** unless a panic is the intended failure.
- **Never shadow a predeclared identifier** (`len`, `new`, `max`, `error`, `string`).
- **Use `defer` for cleanup; never `defer` inside a loop body.** Extract the body into a function. Never call `os.Exit` where a `defer` is pending.
- **Comment an unclear literal argument** with `/* name */` or a named constant. A bare `true` or `0` in a call is unreadable.

## 6. Errors

- **Never discard an error with `_`** unless a comment states why it cannot fail (`(*bytes.Buffer).Write`).
- **Error strings are lower-case, unpunctuated, and state the action**: `load config "x": ...`. No "failed to", no "unable to". Default; the stdlib's `package: message` form is not the house style.
- **Wrap with `%w` last** so the message reads outward-in: `fmt.Errorf("load config %q: %w", path, err)`.
- **Use `%v` to hide a cause** that callers must not match. `%w` makes the wrapped error part of the API.
- **Add context the callee does not have.** Do not repeat what the wrapped error already says (`os` already says the path).
- **Match with `errors.Is` for values and `errors.AsType[E]` (1.26+) for types.** Never compare `err.Error()` strings.
- **Sentinel when callers branch on a category, typed when they need data.** An exported sentinel or type is API; document it and test that it survives wrapping.
- **Handle an error once:** return it, or log it at the top. Never both.
- **Use `errors.Join` for independent failures** that must all be reported.
- **Return `error`, never a concrete error pointer type, from an exported function.** A nil `*MyErr` stored in an `error` is non-nil. See [runtime.md](./references/runtime.md#errors).
- **Check `err` before using any other result of the same call.** Go 1.25 panics on a use-before-check that earlier releases let pass.
- **Panic only for programmer errors** and for `Must*` helpers called with constants. Default; a server's own recovery at its top boundary may be an explicit exception.
- **Never let a panic cross a package API.** A library that panics on bad input is a bug in the library.

## 7. Resources, I/O and processes

- **`defer f.Close()` right after a successful open.** For a writer, capture the `Close` error in a named result: it carries the final flush failure.
- **Use `os.OpenRoot` (1.24+) for any path that comes from outside the program.** `filepath.Join` with a prefix check is not containment; it races with symlinks.
- **`exec.CommandContext` with an argument list.** Never `sh -c` with interpolated input. Put `--` before user-supplied file or pattern arguments.
- **Use a shared `http.Client` with a `Timeout`, and `http.NewRequestWithContext`.** `http.Get` and `http.DefaultClient` have no timeout.
- **Close every response body and check the status code.**
- **Set `ReadHeaderTimeout`, `ReadTimeout`, `WriteTimeout` and `IdleTimeout` on every `http.Server`.** The zero server has none.
- **Use `os.ReadFile`, `os.WriteFile`, `io.ReadAll` and `io.Copy`.** `io/ioutil` is deprecated.
- **Bound request bodies** with `http.MaxBytesReader` before decoding.
- **Use `runtime.AddCleanup`, never `runtime.SetFinalizer`,** and only as a safety net. Never rely on either for correctness.

## 8. Logging

- **`log/slog` only** in application code. Build one `*slog.Logger` in `main` and pass it down.
- **Libraries never configure logging.** No `slog.SetDefault`, no handler installation, no level setting outside `main`.
- **Constant message, structured attributes:** `l.ErrorContext(ctx, "charge failed", "customer_id", id, "err", err)`. Never format values into the message.
- **Use `*Context` variants and `LogAttrs`** on hot paths.
- **Never log secrets, tokens or personal data.**
- **Initialisation failures return to `main`,** which prints an actionable message and exits non-zero. Do not call `log.Fatal` from deep code.

## 9. Concurrency and context

- **Every goroutine has a defined exit and a waiter.** State the stop condition in code (`ctx.Done()`) or in a comment when it is not obvious.
- **`ctx context.Context` is the first parameter.** Never store a context in a struct. Derive from the caller's context and `defer cancel()`.
- **`context.Background()` only in `main`, `init` and entry points.** Use `t.Context()` in tests. Use `context.WithoutCancel` to detach work that must outlive a request.
- **`context.WithCancelCause` and `context.Cause`** to say why something stopped. `context.AfterFunc` for cleanup on cancellation.
- **Start a group with `sync.WaitGroup.Go` (1.25+),** not `Add` and `Done` boilerplate. Its function must not panic. Keep `Wait` in the spawning function.
- **Sender closes the channel; receivers never do.** Declare channel direction in signatures. Size a channel to the number of senders when that number is known, so no send can block forever.
- **Put the mutex as a named field next to what it guards** (`mu sync.Mutex`), never embedded. Default: a plain `Mutex`, not `RWMutex`.
- **Use typed atomics** (`atomic.Int64`, `atomic.Bool`, `atomic.Pointer[T]`), not `atomic.AddInt64` on plain fields.
- **Serialise every concurrent access.** A data race is a bug even when it looks benign.
- **Channels orchestrate; mutexes guard state.** Default; a repository's existing choice wins.
- **Never call `t.Fatal` from a goroutine other than the test's.**

See [runtime.md](./references/runtime.md#concurrency-and-context) for ✅/❌ examples.

## 10. Tests as source

- **Table-driven tests with named subtests** (`t.Run(tc.name, ...)`). Name each case for the behaviour it checks.
- **Failure messages state got and want, with the input:** `t.Errorf("Parse(%q) = %v, want %v", in, got, want)`.
- **Assertions: the repository decides.** Default for new code with no existing convention: plain comparisons, and `cmp.Diff` from `github.com/google/go-cmp` for structures (the standard library `cmp` package has no `Diff`). Do not add an assertion library to a repository that does not already use one.
- **Test time-dependent code with `testing/synctest` (1.25+),** not `time.Sleep`. Use a fake clock inside the bubble.
- **Benchmarks use `for b.Loop()` (1.24+).** Compare results with `benchstat`; do not optimise before measuring.
- **Use `t.TempDir()`, `t.Setenv()` and `t.Chdir()`** (1.24+) instead of manual cleanup.
- **A bug fix ships with a test that fails before the fix.**

## 11. Comments and naming

- **Every exported name has a doc comment** that is a full sentence starting with the name and ending with a period. Package comments sit directly above `package`.
- **Doc comments use the godoc syntax** in [go.dev/doc/comment](https://go.dev/doc/comment): links, lists and `Deprecated:` paragraphs. Mark deprecations with `// Deprecated: use X.`
- **Comments explain why.** A comment that restates the line below it is noise.
- **No `TODO` without an owner or an issue.** No commented-out code.
- **MixedCaps, never underscores.** Initialisms keep one case: `ServeHTTP`, `userID`, `URL`.
- **Receivers: one or two letters, consistent per type.** Never `this`, `self` or `me`. Omit the name when unused.
- **Getters have no `Get` prefix** (`Owner()`, `SetOwner`). Use `Fetch` or `Compute` for a slow or fallible call.
- **Short names in short scopes** (`i`, `r`); descriptive names across a wide scope.
- **Do not repeat the package or type in a name.** `bytes.Buffer`, not `bytes.BytesBuffer`.
- **Error variables are `ErrX`; error types are `XError`.**

## 12. Security defaults

- **`crypto/rand` for keys, tokens and IDs.** Never `math/rand`, and never seed `math/rand`: `Seed` is a no-op since 1.24.
- **`html/template` for HTML,** never `text/template`.
- **No credentials in source, defaults or logs.** Read them from the environment or a secret store at the boundary.
- **Build network addresses with `net.JoinHostPort`,** never `fmt.Sprintf("%s:%d")`, and build URLs with `url.URL`, not string splicing.
- **Parameterised queries only.** No SQL or shell built from strings with input in them.
- **A suppression directive names the rule and gives a reason on the same line.** A bare `//nolint` or `#nosec` is a defect.

## 13. Performance

- **Measure before optimising.** A claim about speed needs a benchmark, `benchstat` output or a profile.
- **Preallocate when the size is known:** `make([]T, 0, n)`, `make(map[K]V, n)`.
- **Build strings with `strings.Builder`;** use `strconv` for primitive conversions, not `fmt`.
- **Commit `default.pgo` for production binaries** once a profile of real load exists. PGO is auto-applied from that file.
- **Do not tune the GC or `GOMAXPROCS`.** The runtime is container-aware (1.25+) and the Green Tea GC is the default (1.26+).

## 14. Formatting

**`gofmt` output is not negotiable.** Imports go in two groups: standard library first, then everything else. Lint configuration belongs to `go-tooling`.

## 15. Quality checklist

Before calling Go source work finished:

- [ ] `go` directive read; every feature used exists at that version (§1)
- [ ] Tier identified and the tier's requirements met (§2)
- [ ] Zero values usable; no `interface{}`; no copied locks (§3)
- [ ] Interfaces are consumer-side and small; no `util`/`common` package; no `init` side effects; no mutable package state (§4)
- [ ] Early returns; no `defer` in loops; no `os.Exit` with defers pending (§5)
- [ ] No `_`-discarded errors; `%w` wrapping with action context; `errors.Is`/`AsType` for matching; handled once (§6)
- [ ] `Close` errors captured for writers; `OpenRoot` for external paths; argument lists for `exec`; timeouts on clients and servers (§7)
- [ ] `slog` in `main` only; constant messages; no secrets logged (§8)
- [ ] Every goroutine has a stop condition and a waiter; `ctx` first and never stored; typed atomics (§9)
- [ ] Table tests with got/want messages; `synctest` instead of sleeps; `b.Loop` benchmarks (§10)
- [ ] Every exported name documented; no `Get` prefixes or stutter (§11)
- [ ] `gofmt` clean and `go test -race ./...` passes

## References

- **Design** — [zero values, types, generics, interfaces, packages](./references/design.md)
- **Runtime** — [errors, resources, concurrency, context, logging](./references/runtime.md)
- **Idioms by release** — [go1.21 to go1.27 feature table, outdated advice](./references/idioms.md)
- **Module and toolchain configuration** — the `go-tooling` skill
- **Single-file programs** — the `go-scripts` skill
