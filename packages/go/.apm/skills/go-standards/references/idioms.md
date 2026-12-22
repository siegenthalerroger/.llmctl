---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/go1.21"
      - "https://go.dev/doc/go1.22"
      - "https://go.dev/doc/go1.23"
      - "https://go.dev/doc/go1.24"
      - "https://go.dev/doc/go1.25"
      - "https://go.dev/doc/go1.26"
      - "https://go.dev/doc/go1.27"
      - "https://go.dev/doc/devel/release"
      - "https://go.dev/blog/gofix"
      - "https://go.dev/blog/loopvar-preview"
    adaptedFrom:
      - url: "https://github.com/xobotyi/cc-foundry/blob/a112645863b7423438173367b3f8d8b1c3471b09/plugins/golang/skills/golang/references/versions/go1.27.md#L17-L71"
        license: MIT
        fidelity: inspiration-only
        took: "Pointers to three Go 1.27 changes, each re-verified against go.dev/doc/go1.27 and go1.27.5: promoted-field struct-literal keys (its dotted-path example does not compile), the json/v2 inline-to-embed rename, and asynctimerchan's removal at every go line."
---

# Idioms by Release

Feature-to-idiom map for [go-standards §1](../SKILL.md#1-language-level). Each row's **Min `go`** is the `go` directive that makes the feature safe to use, because language semantics and vet checks depend on the directive as well as the toolchain. The ✅ code compiles under `go 1.27`; the loop-variable pair compiles under both directives.

**Contents:** [Feature table](#feature-table) · [Loop variables](#loop-variables) · [Outdated advice](#outdated-advice)

## Feature table

| Release | Feature | Idiom | Replaces | Min `go` |
|---|---|---|---|---|
| 1.21 | `min`, `max`, `clear` | `min(max(x, 0), 100)`, `clear(m)` | hand-written clamps and delete loops | 1.21 |
| 1.21 | `slices`, `maps`, `cmp` | `slices.Sort`, `slices.Contains`, `maps.Clone`, `cmp.Compare` | `sort.Slice`, `x/exp/slices` | 1.21 |
| 1.21 | `log/slog` | structured, levelled logging | `log.Printf` as the default | 1.21 |
| 1.21 | `sync.OnceValue`, `OnceValues` | lazy value in one expression | `sync.Once` plus a package variable | 1.21 |
| 1.21 | `context.WithoutCancel`, `AfterFunc`, `WithCancelCause` | detach work, cleanup on cancel, reason for cancel | a goroutine blocked on `<-ctx.Done()` | 1.21 |
| 1.21 | `toolchain` directive; strict `go` line | `go` is the minimum toolchain | treating `go` as advisory | 1.21 |
| 1.21 | `panic(nil)` panics with `*runtime.PanicNilError` | `recover() != nil` is reliable | assuming `panic(nil)` is a no-op | 1.21 |
| 1.22 | per-iteration loop variables | closures capture the right value | `v := v` copies | 1.22 |
| 1.22 | `for i := range n` | counting loops | `for i := 0; i < n; i++` | 1.22 |
| 1.22 | `math/rand/v2` | `rand.IntN`, auto-seeded | `math/rand` with `Seed` | 1.22 |
| 1.22 | `ServeMux` method and wildcard patterns | `mux.HandleFunc("GET /items/{id}", h)` | a router dependency for simple routes | 1.22 |
| 1.22 | `cmp.Or` | first non-zero value | chained `if x == ""` defaults | 1.22 |
| 1.23 | `iter.Seq`, `iter.Seq2`, range over function | `for x := range seq` | callbacks like `Walk(func(T) bool)` | 1.23 |
| 1.23 | `slices.All`, `Sorted`, `Collect`, `maps.Keys` | `slices.Sorted(maps.Keys(m))` | collect keys, then sort | 1.23 |
| 1.23 | timers and channels are collectable and synchronous | `time.After` in a loop does not leak | draining `t.C` before `Reset` | 1.23 |
| 1.23 | `unique.Make` | canonical handles | hand-rolled intern maps | 1.23 |
| 1.24 | generic type aliases | `type Set[T comparable] = map[T]struct{}` | non-generic aliases | 1.24 |
| 1.24 | `os.Root`, `os.OpenRoot` | traversal-resistant file access | `filepath.Join` with prefix checks | 1.24 |
| 1.24 | `testing.B.Loop`, `T.Context`, `T.Chdir` | `for b.Loop()`, `t.Context()` | `b.N` loops; `context.Background()` in tests | 1.24 |
| 1.24 | `runtime.AddCleanup`, `weak` | cleanup and weak caches | `runtime.SetFinalizer` | 1.24 |
| 1.24 | `omitzero` JSON tag | omits zero `time.Time` | `omitempty` (never omits a struct) | 1.24 |
| 1.24 | `strings.SplitSeq`, `FieldsSeq`, `Lines` | range without a slice | `range strings.Split(...)` | 1.24 |
| 1.24 | `tool` directive, `go tool` | tools tracked in `go.mod` | `tools.go` with blank imports | 1.24 |
| 1.24 | `rand.Text`, `crypto/rand` never errors | tokens from `rand.Text()` | base64 of `rand.Read` | 1.24 |
| 1.25 | `sync.WaitGroup.Go` | `wg.Go(func() { ... })` | `Add(1)`, `go`, `defer Done()` | 1.25 |
| 1.25 | `testing/synctest` GA | deterministic time in tests | `time.Sleep` in tests | 1.25 |
| 1.25 | container-aware `GOMAXPROCS` | no tuning in containers | manual `GOMAXPROCS` or third-party packages | 1.25 |
| 1.25 | nil-check ordering fix | check `err` before using results that are invalid on error | code that relied on the delayed nil dereference | 1.25 |
| 1.25 | `net.JoinHostPort` (vet `hostport`) | host and port | `fmt.Sprintf("%s:%d")` | 1.25 |
| 1.26 | `new(expr)` | `new(yearsSince(born))`, `new("x")` | `ptr[T]` helpers and temporaries | 1.26 |
| 1.26 | `errors.AsType[E]` | typed match with the value returned | `var e *T; errors.As(err, &e)` | 1.26 |
| 1.26 | `go fix` modernizers, `//go:fix inline` | run `go fix ./...` on each toolchain bump | hand upgrades | 1.26 |
| 1.26 | `slog.NewMultiHandler` | fan-out logging | custom fan-out handlers | 1.26 |
| 1.26 | `B.Loop` no longer blocks inlining | benchmarks measure the body | `b.N` benchmarks | 1.26 |
| 1.26 | self-referential generic constraints | `type Adder[A Adder[A]] interface{ Add(A) A }` | extra type parameters as workarounds | 1.26 |
| 1.27 | generic methods | `func (s *Set[E]) Map[F comparable](...)` | package-level generic functions for every operation | 1.27 |
| 1.27 | promoted fields as struct-literal keys | `Config{Addr: ":8080"}` where `Config` embeds `Server` by value; not through a pointer embed, and not beside a `Server:` key | `Config{Server: Server{Addr: ":8080"}}` | 1.27 |
| 1.27 | `encoding/json/v2` GA; `encoding/json` backed by v2 | `jsonv2.Marshal`, `UnmarshalRead` rejects trailing data; `,embed` inlines a named field (v2 silently ignores the experiment's `,inline`) | `json.NewDecoder` that ignores trailing junk | 1.27 |
| 1.27 | `httptest.NewTestServer(t, h)` | in-memory test server, shut down by `t.Cleanup` and usable inside a `synctest` bubble | `httptest.NewServer` on loopback with a manual `Close` | 1.27 |
| 1.27 | `goroutineleak` profile GA | leak detection in tests and pprof | guessing from goroutine dumps | 1.27 |
| 1.27 | `uuid` package in the standard library (listed in the 1.27 release notes) | `uuid.NewV7` | `github.com/google/uuid` for new code | 1.27 |
| 1.27 | `strings.CutLast`, `net/url.URL.Clone` | last-occurrence split, URL copy | `LastIndex` plus slicing | 1.27 |
| 1.27 | `asynctimerchan` GODEBUG removed | timer channels are synchronous for every module; `godebug asynctimerchan=1` fails to load | the old opt-out | any: the 1.27 toolchain ignores the `go` line here |

Source for every row: the release notes linked in the frontmatter.

`go fix` rewrites many of these mechanically. On go1.27.5 it rewrote `errors.As` to `errors.AsType`, `sort.Slice` to `slices.Sort`, `strings.Split` loops to `SplitSeq`, `HasPrefix` plus `TrimPrefix` to `CutPrefix`, `interface{}` to `any` and `wg.Add`/`go`/`Done` to `wg.Go`. It did not rewrite every clamp or key-collection loop; review `go fix -diff ./...` rather than trusting it to find everything.

## Loop variables

Per-iteration loop variables depend on the `go` directive. The same source produces different results:

```go
for _, v := range []string{"a", "b", "c"} {
	go func() { use(v) }()
}
```

With `go 1.21`, every goroutine can see `c`. With `go 1.22` or later, each sees its own `v`. Read the directive before judging a `v := v` copy: it is required below 1.22 and dead code at 1.22 and later.

## Outdated advice

These patterns still appear in generated code and blog posts. Replace them when the module's directive allows the replacement.

| Outdated | Replacement | Since |
|---|---|---|
| `v := v` before capturing a loop variable | none needed | `go` 1.22 |
| "never `time.After` in a loop" | still avoid in hot loops; the leak is gone | `go` 1.23 |
| `rand.Seed(time.Now().UnixNano())` | `math/rand/v2`; `Seed` is a no-op | 1.22; 1.24 |
| `interface{}` | `any` | 1.18 |
| `sort.Slice`, `sort.Strings` | `slices.Sort`, `slices.SortFunc` | 1.21 |
| `x/exp/slices`, `x/exp/maps` | `slices`, `maps` | 1.21 |
| `log.Printf` as the default for new code | `log/slog` | 1.21 |
| `sync.Once` plus a variable | `sync.OnceValue` | 1.21 |
| `wg.Add(1)`, `go func() { defer wg.Done() }()` | `wg.Go` | 1.25 |
| `for i := 0; i < b.N; i++` | `for b.Loop()` | 1.24 |
| `errors.As(err, &target)` | `errors.AsType[E]` | 1.26 |
| `ptr[T]` helper | `new(expr)` | 1.26 |
| `omitempty` on `time.Time` | `omitzero` | 1.24 |
| `runtime.SetFinalizer` | `runtime.AddCleanup` | 1.24 |
| `tools.go` with blank imports | `tool` directive | 1.24 |
| `context.Background()` in tests | `t.Context()` | 1.24 |
| `go.uber.org/atomic` | `sync/atomic` typed values | 1.19 |
| `io/ioutil` | `io` and `os` | 1.16 |
| `ReverseProxy.Director` | `Rewrite`; `Director` is deprecated | 1.20; 1.26 |
| `// +build` | `//go:build` | 1.17 |
| "Go has no generic methods" | generic methods on generic types | 1.27 |
| "Go has no stdlib UUID" | `uuid` package | 1.27 |
| "The `go` line is advisory" | a strict minimum toolchain | 1.21 |
| Using a result before checking its `err`, where the result is invalid on error | check `err` immediately; `io.Reader` results are the exception (use `n` first) | 1.25 panics |
| `Effective Go` as the style reference | a 2009 document, not updated for later releases | n/a |
