---
metadata:
  provenance:
    authoritativeSpec:
      - url: "https://golangci-lint.run/docs/linters/configuration/"
        tracking:
          revision: "2026-12-22T22:11:43Z"
      - url: "https://golangci-lint.run/docs/product/migration-guide/"
        tracking:
          revision: "2026-12-22T22:11:43Z"
      - url: "https://golangci-lint.run/docs/welcome/install/local/"
        tracking:
          revision: "2026-12-22T22:11:43Z"
      - url: "https://golangci-lint.run/docs/linters/"
        tracking:
          revision: "2026-12-22T22:11:43Z"
      - url: "https://golangci-lint.run/docs/formatters/"
        tracking:
          revision: "2026-12-22T22:11:45Z"
      - url: "https://golangci-lint.run/jsonschema/golangci.jsonschema.json"
        tracking:
          revision: "2026-12-22T22:11:45Z"
      - "https://go.dev/doc/go1.27"
      - "https://go.dev/blog/gofix"
    adaptedFrom:
      - url: "https://github.com/samber/cc-skills-golang/blob/545e9d9aaf00df6a5ac8ff6c7bb3f977a6621bbf/skills/golang-lint/SKILL.md#L91-L94"
        license: MIT
        fidelity: inspiration-only
        took: "The nolint policy in this file: a suppression names its linter and gives a reason, and the gosec, bodyclose and sqlclosecheck findings are never suppressed."
---

# Lint, format and vet

**Contents:** [golangci-lint v2](#golangci-lint-v2) · [Formatting](#formatting) · [nolint policy](#nolint-policy) · [Choosing linters](#choosing-linters) · [go vet](#go-vet) · [go fix](#go-fix) · [staticcheck and gopls](#staticcheck-and-gopls)

## golangci-lint v2

- Pin the binary to v2.16.0 and install it from the release or a container. CI installs the same pinned binary.
- The config starts with `version: "2"`. Formatters live under `formatters:`, and `issues.exclude-*` became `linters.exclusions`.
- `golangci-lint run` lints; `golangci-lint fmt` formats; `golangci-lint config verify` validates the config against the schema.
- `linters.default: standard` enables errcheck, govet, ineffassign, staticcheck and unused. `gosimple` and `stylecheck` are merged into staticcheck.
- Adopt linters in tiers. Enable a new linter, fix or exclude its findings in one commit, then move to the next tier.
- Legacy repositories with many existing findings adopt with `issues.new-from-rev` so only new code is flagged. Remove it once the baseline is clean.

## Formatting

- `gofumpt` (v0.12.0, built on the Go 1.27 gofmt, needs Go 1.26+) and `goimports` with `local-prefixes` set to the module path.
- Skip `gci` (its section rules fight goimports) and `golines` (it reflows code and churns diffs).
- Go 1.27 changed alignment so output no longer varies by CPU architecture; a first format with 1.27 may change files.

## nolint policy

- Every `//nolint` names the linter and gives a reason: `//nolint:errcheck // Close on a read-only file cannot lose data`. `nolintlint` enforces both with `require-explanation` and `require-specific`.
- Fix the cause first. Suppress only a finding that is wrong for this code, and say why in the comment.
- Never suppress `gosec`, `bodyclose` or `sqlclosecheck`. Those findings are leaked resources or injection paths.
- Exclusions belong in `linters.exclusions.rules` with a path and a linter, not in scattered comments. Tests may need `gosec` and `forcetypeassert` relaxed.

## Choosing linters

- Start from `linters.default: standard`, which enables errcheck, govet, ineffassign, staticcheck and unused.
- Add linters for the risks this project has. Candidates, with what each catches ([linter reference](https://golangci-lint.run/docs/linters/)):

| Linter | Catches | Consider when |
| --- | --- | --- |
| `bodyclose` | HTTP response bodies that are not closed | the project makes HTTP requests |
| `noctx` | functions that make requests without an available context | services and clients |
| `contextcheck` | functions using a context not inherited from their caller | code that propagates contexts |
| `sqlclosecheck`, `rowserrcheck` | SQL rows, statements and `Rows.Err` left unclosed or unchecked | database code |
| `errorlint` | error comparisons and type assertions that break error wrapping | code that wraps errors |
| `errname` | sentinel errors without an `Err` prefix, error types without an `Error` suffix | exported errors |
| `nilerr` | returning nil after checking that an error is non-nil | error-heavy code |
| `forcetypeassert` | unchecked single-value type assertions | code with interfaces |
| `durationcheck` | two durations multiplied together | code with time arithmetic |
| `gosec` | security problems in the source | projects that handle input, files or crypto |
| `thelper`, `usetesting` | test helpers without `t.Helper()`; calls that have replacements in `testing` | test suites |
| `unconvert` | unnecessary type conversions | any project |
| `modernize` | simplifications from newer language and library features | after raising the `go` line |
| `sloglint` | inconsistent `log/slog` style | code that uses `log/slog` |

- Usually left off because they are opinionated or noisy (a judgement, not a sourced ranking): wrapcheck, varnamelen, ireturn, exhaustruct, mnd, gochecknoglobals, gochecknoinits, wsl, nlreturn, funlen, cyclop, gocognit, lll, godox, err113, depguard, nonamedreturns, paralleltest, testpackage, forbidigo, exhaustive. Add testifylint only where the project uses testify.

## go vet

- `go test` runs a high-confidence subset of vet: atomic, bools, buildtag, directive, errorsas, ifaceassert, nilfunc, printf, stdversion, stringintconv and tests.
- `go vet ./...` runs the full analyzer set; golangci's govet linter covers it in CI.
- Go 1.27 made `printf` flag `%w` with a pointer-to-error argument.

## go fix

- `go fix` hosts the modernizers. They apply only to files whose `go` line allows the feature, and they skip generated files.
- After raising the `go` line: clean tree, `go fix -diff ./...` to preview, `go fix ./...`, then run it again until it reports nothing. Repeat per GOOS and GOARCH only when build tags hide code.
- Read every hunk of the preview before applying. Revert a fix that changes behaviour and report it.
- Never raise the `go` line to unlock a fixer.
- Check the list with `go tool fix help`. Names change between releases (`waitgroup` became `waitgroupgo` in 1.27).
- Keep the `modernize` linter enabled to stop regressions; do not gate PRs on `go fix -diff`, because each toolchain can add fixers.

## staticcheck and gopls

- staticcheck runs through golangci's `staticcheck` linter. Standalone use is only needed outside golangci.
- gopls runs the editor-side analyzers, including a modernize suite; its defaults differ from `go fix`.
- gopls is the Go language server; the harness reports its diagnostics after edits.

## Linting tests and generated code

- golangci skips generated files when `exclusions.generated` is `lax` or `strict`. Generated files carry the `Code generated ... DO NOT EDIT.` header.
- Run linters on tests too (`run.tests: true`). Relax rules per path, not per file.
