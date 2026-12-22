---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/pgo"
      - "https://go.dev/doc/go1.25"
      - "https://go.dev/doc/go1.26"
      - "https://go.dev/doc/gc-guide"
      - "https://pkg.go.dev/runtime"
---

# Performance

Read this file for a change whose purpose is speed, allocation or profile-guided optimisation. Core rules: [go-standards §9](../SKILL.md#9-concurrency-and-context) for concurrency, [§3](../SKILL.md#3-types) for data shape.

- **Measure before optimising.** A claim about speed needs a benchmark, `benchstat` output or a profile. Benchmarks use `for b.Loop()` (1.24+); [testing.md](../../go-tooling/references/testing.md) has the harness.
- **Preallocate when the size is known:** `make([]T, 0, n)`, `make(map[K]V, n)`.
- **Build strings with `strings.Builder`,** and use `strconv` for primitive conversions rather than `fmt`.
- **Commit `default.pgo` for production binaries** once a profile of real load exists. The toolchain applies a `default.pgo` in the main package's directory automatically ([profile-guided optimization](https://go.dev/doc/pgo)).
- **Do not tune `GOGC` or `GOMAXPROCS`.** The runtime derives `GOMAXPROCS` from the container's CPU limit (`go` line 1.25+), and the Green Tea GC is the default (1.26+). A container memory limit needs `GOMEMLIMIT`: [build-and-release.md#containers](../../go-tooling/references/build-and-release.md#containers).
