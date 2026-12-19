---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/effective_go"
      - "https://go.dev/blog/when-generics"
      - "https://go.dev/blog/generic-methods"
      - "https://go.dev/doc/modules/layout"
---

# Design Examples

Worked ✅/❌ pairs for [go-standards §3](../SKILL.md#3-types-and-data-modelling) and [§4](../SKILL.md#4-package-and-api-boundaries). The ✅ code compiles and vets under `go 1.27.5` with a `go 1.27` directive.

**Contents:** [Zero values](#zero-values) · [Closed sets](#closed-sets) · [Package and API boundaries](#package-and-api-boundaries) · [Generics](#generics) · [Optional fields](#optional-fields)

## Zero values

❌ **BAD** — the zero value is an invalid state, and every method must guard it:

```go
type Counter struct{ n *int }

func (c *Counter) Inc() {
	if c.n == nil {
		c.n = new(int) // every method repeats this guard
	}
	*c.n++
}
```

✅ **GOOD** — the zero value is ready to use:

```go
type Counter struct {
	n int
}

func (c *Counter) Inc()       { c.n++ }
func (c *Counter) Value() int { return c.n }
```

`var c Counter` works without a constructor. Add a constructor only when the zero value is invalid.

## Closed sets

❌ **BAD** — the zero value silently means a real state:

```go
type Status int

const (
	Active Status = iota // 0: an unset field is "active"
	Disabled
)
```

✅ **GOOD** — the zero value is a named `Unknown`:

```go
type Status uint8

const (
	StatusUnknown Status = iota
	StatusActive
	StatusDisabled
)
```

A forgotten assignment now surfaces as `StatusUnknown`. Use the `Active = 0` form only when the zero value is a documented, sane state.

## Package and API boundaries

### Consumer-side interfaces

❌ **BAD** — the producer exports an interface nobody needs, and the consumer depends on the whole surface:

```go
// package store
type Store interface {
	GetUser(ctx context.Context, id string) (User, error)
	SaveUser(ctx context.Context, u User) error
	DeleteUser(ctx context.Context, id string) error
}
```

✅ **GOOD** — the consumer declares the one method it calls, and the producer returns its concrete type:

```go
// package notify
type UserGetter interface {
	GetUser(ctx context.Context, id string) (User, error)
}

func Notify(ctx context.Context, users UserGetter, id string) error {
	u, err := users.GetUser(ctx, id)
	if err != nil {
		return fmt.Errorf("notify user %q: %w", id, err)
	}
	if u.Status != StatusActive {
		return fmt.Errorf("notify user %q: status %v", id, u.Status)
	}
	return nil
}
```

The producer returns `*MemStore`, not an interface. Callers receive every method, and the store can add methods without breaking anyone.

### Compile-time satisfaction

✅ Declare the proof next to the type when a contract must hold:

```go
var _ UserGetter = (*MemStore)(nil)
```

A broken method signature then fails the build, not a runtime type assertion.

### Options for optional settings

✅ Use functional options once a constructor has several optional settings:

```go
type Option func(*Client)

func WithRetries(n int) Option {
	return func(c *Client) { c.retries = n }
}

func NewClient(endpoint string, opts ...Option) *Client {
	c := &Client{endpoint: endpoint, retries: 3}
	for _, opt := range opts {
		opt(c)
	}
	return c
}
```

Never put a `context.Context` in an options struct: it is a per-call value, not configuration.

### Package names

❌ `util.Retry`, `common.Logger`, `models.User` in a package called `models`. A call site reads `util.` and learns nothing.

✅ `retry.Do`, `logs.New`, `user.User`. Name a package for what it provides; `user.User` is acceptable and `user.UserRecord` is a stutter.

## Generics

Start with the concrete function. Add a type parameter only when the second copy with a different type exists.

❌ **BAD** — a generic function with one caller and a constraint that adds nothing:

```go
func Sum[T int | int64 | float64](xs []T) T {
	var total T
	for _, x := range xs {
		total += x
	}
	return total
}
```

✅ **GOOD** — the concrete function when only one type is used:

```go
func SumInts(xs []int) int {
	total := 0
	for _, x := range xs {
		total += x
	}
	return total
}
```

### Generic types with generic methods (Go 1.27+)

✅ Operations that belong to a generic type are methods. A method may add its own type parameter, which requires a `go 1.27` directive:

```go
type Set[E comparable] struct {
	m map[E]struct{}
}

func (s *Set[E]) Add(v E) {
	if s.m == nil {
		s.m = make(map[E]struct{})
	}
	s.m[v] = struct{}{}
}

func (s *Set[E]) Map[F comparable](f func(E) F) *Set[F] {
	out := &Set[F]{}
	for v := range s.m {
		out.Add(f(v))
	}
	return out
}
```

Interface methods still cannot have type parameters. A method that must be on an interface uses a concrete type parameter or a function value instead.

### Do not use generics for these

- DSLs, assertion frameworks or error-handling frameworks: the reader pays for the constraint and the failure messages get worse.
- Code where the body calls only one method: an interface is the right tool.
- Code that uses reflection because the types differ and have no methods: the mechanism is `any` with a documented contract, or a function parameter.

## Optional fields

✅ `new(expr)` (Go 1.26+) sets an optional pointer in one expression:

```go
func NewProfile(born time.Time) Profile {
	return Profile{
		Nickname: new("guest"),
		Age:      new(yearsSince(born, time.Now())),
	}
}
```

❌ A `ptr[T any](v T) *T` helper or a temporary variable written only to take its address.
