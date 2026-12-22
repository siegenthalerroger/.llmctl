---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/build-cover"
      - "https://go.dev/wiki/TestComments"
      - "https://pkg.go.dev/testing/synctest"
      - "https://go.dev/doc/go1.24"
      - "https://go.dev/doc/go1.26"
      - "https://go.dev/doc/go1.27"
---

# Testing

**Contents:** [Flags](#flags) · [Coverage](#coverage) · [Integration coverage](#integration-coverage) · [Table tests](#table-tests) · [synctest](#synctest) · [Fuzzing](#fuzzing) · [Benchmarks](#benchmarks) · [Examples](#examples) · [Assertions](#assertions) · [Integration tests](#integration-tests)

## Flags

- `go test -race -shuffle=on -count=1 ./...` is the full suite, run only where [SKILL.md](../SKILL.md#policy) places it. `-race` surfaces data races, `-shuffle=on` exposes order dependence, and `-count=1` bypasses the test cache.
- While iterating, run the changed packages: `go test -count=1 ./pkg/changed`.
- `-race` makes `-covermode` default to `atomic`.
- Set `-vet=off` only to isolate a vet failure while debugging. Do not disable it in CI.
- `go test -run xxx -bench . -benchtime=1x ./...` compiles and runs each benchmark once; it is a cheap CI check that benchmarks still build.

## Coverage

```sh
go test -race -shuffle=on -count=1 -covermode=atomic -coverpkg=./... -coverprofile=cover.out ./...
go tool cover -func=cover.out | tail -1
```

- `-coverpkg=./...` counts a package's statements when other packages' tests exercise them. Without it, a package with no tests reports 0%.
- Measure the total, not the per-package numbers, when you set a gate.

## Integration coverage

Coverage of a built binary running an end-to-end test (Go 1.20+):

```sh
go build -cover -o bin/app-cov ./cmd/app
mkdir -p covdata && GOCOVERDIR=$PWD/covdata ./bin/app-cov
go tool covdata percent -i=covdata
go tool covdata textfmt -i=covdata -o=cover-int.txt
```

- Data is written only on a normal exit (return from `main` or `os.Exit`). A panic or a signal loses it.
- `-coverpkg` on `go build -cover` widens beyond the main module's packages.
- Merge runs with `go tool covdata merge -i=dir1,dir2 -o=merged`.

## Table tests

Verified on Go 1.27.5 with `-race -shuffle=on`:

```go
func TestFormat(t *testing.T) {
	t.Parallel()
	tests := []struct {
		name, version, revision, want string
	}{
		{name: "unset version", revision: "abc", want: "app devel (abc) 2026-12-19T00:00:00Z"},
		{name: "tagged", version: "v1.2.3", revision: "def", want: "app v1.2.3 (def) 2026-12-19T00:00:00Z"},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			if got := Format(Fixed(), tc.version, tc.revision); got != tc.want {
				t.Errorf("Format() = %q, want %q", got, tc.want)
			}
		})
	}
}
```

- Since Go 1.22 each loop iteration has its own variable. Do not write `tc := tc`; the `copyloopvar` linter flags it.
- Use `t.Error` for independent checks and `t.Fatal` only when later checks cannot run.

## synctest

```go
synctest.Test(t, func(t *testing.T) {
	start := time.Now()
	ch := Delay(2 * time.Second)
	synctest.Wait()
	<-ch
	if got := time.Since(start); got != 2*time.Second {
		t.Fatalf("elapsed = %v, want 2s", got)
	}
})
```

- `synctest.Test` runs the function in a bubble with a fake clock that starts at midnight UTC 2000-01-01. Goroutines started inside belong to the bubble.
- `synctest.Wait` blocks until every bubble goroutine is durably blocked. Mutexes, I/O and syscalls do not count as durably blocked.
- Do not call `t.Run` or `t.Parallel` inside a bubble. Real network I/O does not run on the fake clock; use `httptest` for in-memory servers.
- `synctest.Sleep` (Go 1.27) advances the fake clock.

## Fuzzing

```go
func FuzzFormat(f *testing.F) {
	f.Add("v1", "abc")
	f.Fuzz(func(t *testing.T, version, revision string) {
		if got := Format(Fixed(), version, revision); got == "" {
			t.Fatal("empty output")
		}
	})
}
```

- Run with `go test -fuzz=FuzzFormat -fuzztime=30s ./pkg`. Failing inputs are written to `testdata/fuzz/FuzzFormat/` and replayed by plain `go test`. Commit them.
- Seed the corpus with `f.Add` for every input shape that matters.

## Benchmarks

- Use `for b.Loop() { ... }` (Go 1.24). It no longer blocks inlining as of Go 1.26, and it replaces `for i := 0; i < b.N; i++`.
- Compare changes with `go test -run xxx -bench . -benchmem -count=10 > new.txt` and `benchstat old.txt new.txt`. Ten runs is the minimum for a stable comparison.
- Profile a benchmark with `go test -run xxx -bench BenchmarkName -cpuprofile cpu.out`, then `go tool pprof cpu.out`.
- Profile a running local service through its `net/http/pprof` endpoint with `go tool pprof http://localhost:6060/debug/pprof/profile?seconds=30`.

## Examples

- An `ExampleXxx` with a trailing `// Output:` comment runs and is checked. Without the comment it compiles only.
- `go doc -ex` lists executable examples (Go 1.27).

## Assertions

- Respect the project's existing assertion library. Where it has none, the Go wiki advises against assertion libraries: compare whole values, print diffs, and keep got-before-want order.
- When a project adopts a test helper library, choose one that is widely adopted, well supported and continuously developed, and prefer one that supports declarative table-driven test cases.
- Where the project already depends on testify, enable `testifylint` with it.

## Integration tests

- Separate with a build tag (`//go:build integration`, run with `-tags=integration`) or `testing.Short()`. Pick one per repository and document it where the project documents how to run its tests.
- Use `testcontainers-go` when a real dependency is needed.
- `goleak` belongs in tests only; it checks for leaked goroutines after a test.
- Golden files live in `testdata/`, which the go command ignores as a package path.
