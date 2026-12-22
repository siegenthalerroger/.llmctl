---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/blog/generic-methods"
---

# Generic Methods and Optional Fields

Worked examples for two recent type features that code written from habit misses: generic methods (1.27) and `new(expr)` (1.26). The rest of types and package API is [go-standards §3](../SKILL.md#3-types) and [§4](../SKILL.md#4-package-and-api-boundaries). The ✅ code compiles and vets under `go 1.27.5` with a `go 1.27` directive.

**Contents:** [Generic methods](#generic-methods) · [Optional fields](#optional-fields)

## Generic methods

A method may declare its own type parameters (Go 1.27+), on a generic or a plain receiver. Below a `go 1.27` directive the build fails with `generic method requires go1.27 or later`.

❌ **BAD** at `go 1.27` — the earlier workaround, a package-level function that takes the receiver: `func MapSet[E, F comparable](s *Set[E], f func(E) F) *Set[F]`, `func Load[T any](c *Cache, key string) (T, error)`.

✅ **GOOD** — an operation that belongs to the type is a method:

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

✅ **GOOD** — a plain type, where `T` appears only in the result, so the caller names it: `u, err := cache.Load[User]("user:1")`.

```go
type Cache struct {
	raw map[string][]byte
}

func (c *Cache) Load[T any](key string) (T, error) {
	var v T
	b, ok := c.raw[key]
	if !ok {
		return v, fmt.Errorf("load %q: %w", key, ErrNotFound)
	}
	if err := json.Unmarshal(b, &v); err != nil {
		return v, fmt.Errorf("load %q: %w", key, err)
	}
	return v, nil
}
```

- **A generic method satisfies no interface.** Interface methods cannot declare type parameters, and `*Cache` above does not implement `interface{ Load(string) (User, error) }`. Keep a method that an interface must reach non-generic.
- **Reflection does not see it.** `reflect.Type.NumMethod` leaves it out, so `text/template` and other reflection-based callers cannot call it.
- **Instantiate it before using it as a value:** `load := cache.Load[User]`. Arguments infer type parameters as for functions: `s.Map(strconv.Itoa)`.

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
