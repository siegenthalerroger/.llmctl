---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/build-cover"
      - "https://go.dev/wiki/TestComments"
      - "https://pkg.go.dev/testing/synctest"
      - "https://pkg.go.dev/net/http/httptest"
      - "https://pkg.go.dev/os/exec"
      - "https://go.dev/doc/go1.24"
      - "https://go.dev/doc/go1.26"
      - "https://go.dev/doc/go1.27"
      - url: "https://github.com/stretchr/testify"
        tracking:
          revision: "87a7b9d57689f6579db2da795ab8deeab29cb724"
      - "https://onsi.github.io/ginkgo/"
      - "https://book.kubebuilder.io/cronjob-tutorial/writing-tests"
    adaptedFrom:
      - url: "https://github.com/samber/cc-skills-golang/blob/545e9d9aaf00df6a5ac8ff6c7bb3f977a6621bbf/skills/golang-testing/SKILL.md#L145-L171"
        license: MIT
        fidelity: partly-derived
        took: "The rule that an assertion object built from the parent t misreports subtest failures, generalised from testify to any helper bound to the parent t."
      - url: "https://github.com/samber/cc-skills-golang/blob/545e9d9aaf00df6a5ac8ff6c7bb3f977a6621bbf/skills/golang-testing/SKILL.md#L265"
        license: MIT
        fidelity: partly-derived
        took: "Pointing synctest HTTP tests at httptest.NewTestServer (Go 1.27); upstream omits its (t, handler) signature."
---

# Testing

**Contents:** [Flags](#flags) · [Coverage](#coverage) · [Integration coverage](#integration-coverage) · [Table tests](#table-tests) · [synctest](#synctest) · [Commands and child processes](#commands-and-child-processes) · [Fuzzing](#fuzzing) · [Benchmarks](#benchmarks) · [Examples](#examples) · [Assertions](#assertions) · [Integration tests](#integration-tests)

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
- **Inside `t.Run`, fail only through the subtest's `t`.** A helper closure or assertion object built from the parent (testify's `assert.New(t)`) marks the parent failed while the failing subtest prints PASS, and a parent `Fatal` or `require` call aborts with "subtest may have called FailNow on a parent test" (both verified with a stdlib helper bound to the parent `t`).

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
- Do not call `t.Run` or `t.Parallel` inside a bubble.
- **Serve HTTP with `httptest.NewTestServer(t, h)` (Go 1.27) and send through its `Client()`.** It uses an in-memory network that works inside a bubble and closes at test cleanup. `httptest.NewServer` listens on loopback, and a goroutine blocked on real network I/O keeps the bubble from going idle, so `synctest.Wait` and the fake clock stall.
- `synctest.Sleep` (Go 1.27) advances the fake clock.

## Commands and child processes

- **Test `run`, not `main`** ([commands.md](../../go-standards/references/commands.md#entry-point)): pass arguments, a `strings.Reader` for stdin, `bytes.Buffer`s for stdout and stderr and a context the test cancels, then assert the returned code and both streams. A `run` that takes `*os.File` cannot be given a buffer; take `io.Reader` and `io.Writer`.
- **Fake the child with the test binary.** Make the child's path injectable (here a `-tool` flag) and point it at `os.Executable()`; `TestMain` turns the binary into the fake child when an environment variable is set. This exercises exit codes, signals and cancellation without the real tool. Verified with `-race` against the supervisor in [commands.md](../../go-standards/references/commands.md#child-processes):

```go
// TestMain makes the test binary stand in for the child tool when
// FAKE_CHILD is set, so tests run without the real tool.
func TestMain(m *testing.M) {
	switch mode := os.Getenv("FAKE_CHILD"); mode {
	case "":
		os.Exit(m.Run())
	case "hang":
		time.Sleep(time.Hour) // ended by the test's cancellation
	default:
		code, _ := strconv.Atoi(mode)
		os.Exit(code)
	}
}

func TestRunExitStatus(t *testing.T) {
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	tests := []struct {
		name, child string
		cancelAfter time.Duration
		want        int
	}{
		{name: "child code passes through", child: "3", want: 3},
		{name: "cancel sends SIGTERM", child: "hang", cancelAfter: 100 * time.Millisecond, want: 128 + int(syscall.SIGTERM)},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("FAKE_CHILD", tc.child) // the child inherits the environment
			ctx := t.Context()
			if tc.cancelAfter > 0 {
				var cancel context.CancelFunc
				ctx, cancel = context.WithTimeout(ctx, tc.cancelAfter)
				defer cancel()
			}
			var stdout, stderr bytes.Buffer
			got := run(ctx, []string{"-tool", self}, strings.NewReader(""), &stdout, &stderr)
			if got != tc.want {
				t.Errorf("run() = %d, want %d; stderr:\n%s", got, tc.want, stderr.String())
			}
		})
	}
}
```

- `t.Setenv` reaches the child because `exec.Cmd` inherits the environment when `Env` is nil. It also rules out `t.Parallel` in those tests.
- **Assert exit codes on a built binary** (`go build -o`), never through `go run`, which exits 1 for every non-zero code (verified: a program exiting 3 made `go run` exit 1).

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

- **Respect the project's existing assertion library.** Where it has none, add none by default: compare whole values, print diffs with `github.com/google/go-cmp/cmp`, and keep got-before-want order, as the [Go wiki](https://go.dev/wiki/TestComments) advises.
- **When a project adopts a helper library for plain `go test`, use `github.com/stretchr/testify`** (pre-vetted in December 2026: the most adopted, five maintainers, releases in 2026, held at v1 with no breaking changes) and enable `testifylint`.
- **Where the project wants BDD-style specs, or is a Kubebuilder-scaffolded controller, use Ginkgo v2 with Gomega,** and write tables with `DescribeTable` and `Entry`.

## Integration tests

- Separate with a build tag (`//go:build integration`, run with `-tags=integration`) or `testing.Short()`. Pick one per repository and document it where the project documents how to run its tests.
- Use `testcontainers-go` when a real dependency is needed.
- `goleak` belongs in tests only; it checks for leaked goroutines after a test.
- Golden files live in `testdata/`, which the go command ignores as a package path.
