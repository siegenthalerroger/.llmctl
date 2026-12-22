---
metadata:
  provenance:
    authoritativeSpec:
      - "https://pkg.go.dev/flag"
      - "https://pkg.go.dev/os/signal"
      - "https://go.dev/ref/mod"
---

# Script template

Compile-checked on Go 1.27.5 (`gofmt -l` clean, `go vet` clean, built, run through `go run`, `sh`, and direct build, with exit codes observed).

## Single file, stdlib only

```go
//usr/bin/env go run "$0" "$@"; exit "$?"

// Command hello greets a name. Usage errors exit 2, write failures exit 1.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
)

func main() { os.Exit(run(context.Background(), os.Args[1:], os.Stdout, os.Stderr)) }

// run owns the defers; main only turns its result into an exit status, because
// os.Exit and log.Fatal skip deferred calls. The streams are io.Writers so a
// test can pass buffers once the file moves into a module.
func run(ctx context.Context, args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("hello", flag.ContinueOnError)
	fs.SetOutput(stderr)
	name := fs.String("name", "world", "who to greet")
	if err := fs.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return 0
		}
		return 2
	}

	ctx, stop := signal.NotifyContext(ctx, os.Interrupt, syscall.SIGTERM)
	defer stop()
	context.AfterFunc(ctx, stop) // a second signal ends a hung shutdown
	_ = ctx                      // pass ctx to anything that blocks

	if _, err := fmt.Fprintln(stdout, "hello", *name); err != nil {
		fmt.Fprintln(stderr, "error:", err)
		return 1
	}
	return 0
}
```

Run it with `go run hello.go -name ada`, or `sh hello.go -name ada`. Do not run it as `./hello.go`: there is no `#!` line, and the file exits 126. The polyglot line works only because `//usr/bin/env` is a path and `exit "$?"` stops the shell before it reads Go source.

## Exit codes

| Invocation | Exit status for a program that returns 7 |
|---|---|
| Built binary: `go build -o bin/hello hello.go && bin/hello` | 7 |
| `go run hello.go` | 1 |
| `sh hello.go` | 1 |

Build the binary when a caller branches on the code.

## Helper inside a module with third-party imports

Layout: `go.mod` at the module root, `scripts/rebuild-index.go` beside the code it uses.

```go
//go:build helper

// Command rebuild-index regenerates the index. Run from the module root:
//
//	go run ./scripts/rebuild-index.go
package main

import (
	"fmt"
	"os"
)

func main() {
	if _, err := fmt.Fprintln(os.Stdout, "index rebuilt"); err != nil {
		os.Exit(1)
	}
}
```

- `//go:build helper` keeps the file out of `go build ./...`, `go vet ./...` and `go test ./...`, because no `-tags helper` is passed.
- Use `helper`, not `ignore`, when the helper imports a module. `go mod tidy` ignores files tagged `ignore`, so it deletes the `require` the helper needs and the next run fails with "replaced but not required". With `helper`, tidy keeps the `require` and the run passes.
- Its imports resolve against the module's `go.mod`, so a third-party import is versioned by the module, not by the script.
- `go run ./scripts/rebuild-index.go` works from the module root; the helper can import `example.com/module/internal/...` packages.
- Verified on Go 1.27.5 with a second local module and a `replace`: `ignore` fails after `go mod tidy`; `helper` passes `go mod tidy -diff`, `go run ./scripts/helper.go` and the named-file `go run scripts/helper.go`.
