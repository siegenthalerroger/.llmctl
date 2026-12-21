---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/mem"
      - "https://go.dev/blog/go1.13-errors"
      - "https://go.dev/blog/context-and-structs"
      - "https://go.dev/blog/slog"
      - "https://go.dev/blog/osroot"
      - "https://go.dev/doc/security/best-practices"
      - "https://go.dev/doc/go1.27#runtime"
    adaptedFrom:
      - url: "https://github.com/leeovery/agentic-skills/blob/8fa2f27054d05ce007c37b09f60594c032543c12/go/skills/go-errors/SKILL.md#L59-L72"
        license: MIT
        fidelity: partly-derived
        took: "The status mapping at the HTTP edge: one function that maps domain errors with errors.Is and errors.AsType, and returns 500 for anything unmapped."
      - url: "https://github.com/cosmix/loom/blob/41ad00a80704553c36a93bea5eb25b1603457bd9/skills/loom-golang/SKILL.md"
        license: MIT
        fidelity: partly-derived
        took: "The unexported context key type, and the rule to drain and close HTTP response bodies so connections are reused."
      - url: "https://github.com/spf13/go-skills/blob/383c2f8916313b7f1260a6d15d92a468e4ecc89e/go/SKILL.md"
        license: MIT
        fidelity: partly-derived
        took: "The bounded-concurrency example with errgroup.SetLimit, and the advice to prefer it over a hand-rolled semaphore."
---

# Runtime Examples

Worked ✅/❌ pairs for [go-standards §6](../SKILL.md#6-errors) through [§9](../SKILL.md#9-concurrency-and-context), plus HTTP timeouts that the core routes here. The ✅ code compiles under `go 1.27.5` with a `go 1.27` directive unless a note says otherwise.

**Contents:** [Errors](#errors) · [Resources](#resources) · [Network and HTTP](#network-and-http) · [Concurrency and context](#concurrency-and-context) · [Logging](#logging)

## Errors

### Wrap with context and `%w`

❌ **BAD** — `%v` flattens the cause, so `errors.Is(err, fs.ErrNotExist)` is false for every caller:

```go
return fmt.Errorf("failed to load config: %v", err)
```

✅ **GOOD** — the action names the context, `%w` keeps the chain:

```go
return nil, fmt.Errorf("load config %q: %w", path, err)
```

### Sentinel first when the category matters

✅ Put the sentinel at the start so the category is visible at a glance:

```go
var ErrNotFound = errors.New("not found")

func FindUser(id string) error {
	return fmt.Errorf("%w: user %s", ErrNotFound, id)
}
```

### Match by value or by type

❌ **BAD** — breaks on any rewording or wrapping:

```go
return strings.Contains(err.Error(), "not found")
```

✅ **GOOD** — values with `errors.Is`, data with `errors.AsType` (1.26+):

```go
if errors.Is(err, ErrNotFound) { /* ... */ }

if ve, ok := errors.AsType[*ValidationError](err); ok {
	_ = ve.Field
}
```

Before 1.26, `errors.As(err, &target)` with a pre-declared target is the equivalent. Use it only when the `go` directive is below 1.26.

### Return the interface's nil

❌ **BAD** — a nil `*MyErr` stored in an `error` is non-nil:

```go
func Check(fail bool) error {
	var p *MyErr
	if fail {
		p = &MyErr{}
	}
	return p // non-nil even when fail is false
}
```

✅ **GOOD** — return the literal `nil`:

```go
func Check(fail bool) error {
	if fail {
		return &MyErr{}
	}
	return nil
}
```

### Collect independent failures

✅ `errors.Join` keeps every failure and returns nil when none occurred:

```go
func RunAll(steps ...func() error) error {
	var errs []error
	for _, step := range steps {
		if err := step(); err != nil {
			errs = append(errs, err)
		}
	}
	return errors.Join(errs...)
}
```

### Map domain errors at the boundary

✅ The HTTP edge maps each domain error in one place. Anything unmapped is a 500, and the detail is logged there rather than sent to the client:

```go
func statusFor(err error) int {
	if errors.Is(err, ErrNotFound) {
		return http.StatusNotFound
	}
	if _, ok := errors.AsType[*ConflictError](err); ok {
		return http.StatusConflict
	}
	return http.StatusInternalServerError
}
```

Use the same shape for exit codes in a command: `main` maps errors to codes and nothing below it calls `os.Exit`.

## Resources

### Report the Close error on writes

❌ **BAD** — `defer f.Close()` discards the flush failure, the one error a writer cannot lose:

```go
f, err := os.Create(path)
if err != nil {
	return err
}
defer f.Close()
_, err = f.Write(data)
return err
```

✅ **GOOD** — a named result captures `Close`:

```go
func WriteFile(path string, data []byte) (err error) {
	f, err := os.Create(path)
	if err != nil {
		return fmt.Errorf("create %q: %w", path, err)
	}
	defer func() {
		if cerr := f.Close(); err == nil && cerr != nil {
			err = fmt.Errorf("close %q: %w", path, cerr)
		}
	}()
	_, err = f.Write(data)
	return err
}
```

### Contain paths that come from outside

❌ **BAD** — a lexical prefix check cannot see symlinks, so the path it approves can resolve outside `dir`:

```go
p := filepath.Join(dir, name)
if !strings.HasPrefix(p, dir) {
	return nil, errors.New("escape")
}
return os.ReadFile(p)
```

✅ **GOOD** — `os.OpenRoot` (1.24+) refuses anything outside the directory, including through symlinks:

```go
func ReadInside(dir, name string) ([]byte, error) {
	root, err := os.OpenRoot(dir)
	if err != nil {
		return nil, fmt.Errorf("open root %q: %w", dir, err)
	}
	defer root.Close()

	f, err := root.Open(name)
	if err != nil {
		return nil, fmt.Errorf("open %q in %q: %w", name, dir, err)
	}
	defer f.Close()
	return io.ReadAll(f)
}
```

### Run processes without a shell

❌ **BAD** — `sh -c` with interpolated input is command injection:

```go
exec.Command("sh", "-c", "grep "+pattern+" "+file).Output()
```

✅ **GOOD** — an argument list, a context, and `--` before user input:

```go
func Grep(ctx context.Context, pattern, file string) ([]byte, error) {
	return exec.CommandContext(ctx, "grep", "-e", pattern, "--", file).Output()
}
```

## Network and HTTP

Read this section for any service that makes or accepts network requests.

### Client timeouts and status

❌ **BAD** — `http.Get` uses `http.DefaultClient`, which never times out:

```go
resp, err := http.Get(url)
```

✅ **GOOD** — a shared client with a timeout, a per-call context, a status check:

```go
var client = &http.Client{Timeout: 10 * time.Second}

func Get(ctx context.Context, url string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()

	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, fmt.Errorf("build request: %w", err)
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("get %s: %w", url, err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("get %s: unexpected status %s", url, resp.Status)
	}
	return io.ReadAll(resp.Body)
}
```

### Drain and close response bodies

A body that is not read to EOF and closed may keep its connection from being reused. `io.Copy(io.Discard, resp.Body)` drains a body the caller does not need:

```go
defer resp.Body.Close()
if resp.StatusCode != http.StatusOK {
	_, _ = io.Copy(io.Discard, resp.Body) // best effort: the status error is the one to report
	return fmt.Errorf("get %s: unexpected status %s", url, resp.Status)
}
```

### Server timeouts

✅ Servers set every timeout explicitly, because the zero `http.Server` has none:

```go
srv := &http.Server{
	Addr:              ":8080",
	Handler:           h,
	ReadHeaderTimeout: 5 * time.Second,
	ReadTimeout:       30 * time.Second,
	WriteTimeout:      30 * time.Second,
	IdleTimeout:       2 * time.Minute,
}
```

Bound each request body with `http.MaxBytesReader` before decoding it.

## Concurrency and context

Ownership and shutdown reviews belong to the `go-concurrency-lifecycle` skill; this section holds the code patterns.

### Every goroutine has a waiter

❌ **BAD** — the sends block forever after an early return, because the channel is unbuffered and nobody receives:

```go
ch := make(chan result)
for _, it := range items {
	go func() { ch <- work(it) }()
}
return <-ch // leaks every other worker
```

✅ **GOOD** — a buffer the size of the senders, and `WaitGroup.Go` (1.25+) with `Wait` in the spawning function:

```go
func Run(ctx context.Context, items []string, work func(context.Context, string) error) error {
	errCh := make(chan error, len(items))
	var wg sync.WaitGroup
	for _, it := range items {
		wg.Go(func() { errCh <- work(ctx, it) })
	}
	wg.Wait()
	close(errCh) // Run owns errCh and closes it after every sender has finished

	var errs []error
	for err := range errCh {
		if err != nil {
			errs = append(errs, err)
		}
	}
	return errors.Join(errs...)
}
```

The buffer is correct here only because each worker sends exactly once. A second send into a full buffer blocks as soon as the receiver has gone.

### Producers stop on context

✅ For a stream of values, every send races against `ctx.Done()`. The sender closes the channel it owns, and the goroutine exits when the context is done:

```go
func Produce(ctx context.Context, n int) <-chan int {
	out := make(chan int)
	go func() {
		defer close(out)
		for i := range n {
			select {
			case out <- i:
			case <-ctx.Done():
				return
			}
		}
	}()
	return out
}
```

### Bound concurrency

✅ Use `errgroup.SetLimit` from `golang.org/x/sync/errgroup` when the module already requires that package. `Go` blocks until a slot is free, and the first error cancels the context:

```go
func FetchAll(ctx context.Context, urls []string, maxConcurrent int) error {
	g, ctx := errgroup.WithContext(ctx)
	g.SetLimit(maxConcurrent)
	for _, u := range urls {
		g.Go(func() error {
			return fetch(ctx, u)
		})
	}
	return g.Wait()
}
```

Without that dependency, do not add it for this alone: bound the work with a buffered channel of the same capacity, and say so in a comment.

### Context is the first parameter and is never stored

❌ **BAD** — a stored context outlives the request it was created for:

```go
type Service struct{ ctx context.Context }
```

✅ **GOOD** — passed per call:

```go
func Lookup(ctx context.Context, id string) (string, error) {
	if err := ctx.Err(); err != nil {
		return "", context.Cause(ctx)
	}
	return "value-" + id, nil
}
```

Use `context.WithCancelCause` when the reason for cancellation matters, and `context.WithoutCancel` to detach work that must outlive the request while keeping its values.

### Context keys have an unexported type

❌ **BAD** — a built-in key type lets any package read or shadow the value:

```go
ctx = context.WithValue(ctx, "user-id", id)
```

✅ **GOOD** — an unexported type that only this package can name:

```go
type ctxKey struct{}

func WithUserID(ctx context.Context, id string) context.Context {
	return context.WithValue(ctx, ctxKey{}, id)
}
```

### Mutex placement and typed atomics

❌ **BAD** — an embedded mutex exports `Lock` and `Unlock`, and a value receiver copies the lock:

```go
type Stats struct {
	sync.Mutex
	n int64
}

func (s Stats) Value() int64 { return s.n }
```

✅ **GOOD** — a named field, a pointer receiver, a typed atomic:

```go
type Stats struct {
	mu   sync.Mutex
	seen map[string]int
	done atomic.Int64
}

func (s *Stats) Record(key string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.seen == nil {
		s.seen = make(map[string]int)
	}
	s.seen[key]++
	s.done.Add(1)
}

func (s *Stats) Done() int64 { return s.done.Load() }
```

## Logging

✅ `main` builds the logger once; code below `main` receives it:

```go
func NewLogger() *slog.Logger {
	return slog.New(slog.NewJSONHandler(os.Stderr, nil))
}
```

❌ **BAD** — values formatted into the message cannot be queried:

```go
logger.Error(fmt.Sprintf("charge failed for %s: %v", id, err))
```

✅ **GOOD** — a constant message and attributes:

```go
func ChargeFailed(ctx context.Context, l *slog.Logger, customerID string, err error) {
	l.ErrorContext(ctx, "charge failed", "customer_id", customerID, "err", err)
}
```

Use `l.LogAttrs(ctx, level, msg, slog.Int("rows", n))` on hot paths to avoid the variadic allocation.
