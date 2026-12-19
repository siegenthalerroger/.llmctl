---
metadata:
  provenance:
    authoritativeSpec:
      - "https://golangci-lint.run/docs/linters/configuration/"
      - "https://golangci-lint.run/docs/product/migration-guide/"
      - "https://golangci-lint.run/docs/welcome/install/local/"
      - "https://golangci-lint.run/docs/formatters/"
      - "https://golangci-lint.run/jsonschema/golangci.jsonschema.json"
      - "https://go.dev/doc/go1.27"
      - "https://go.dev/blog/gofix"
    adaptedFrom:
      - url: "https://github.com/samber/cc-skills-golang/tree/main/skills/golang-lint"
        license: MIT
        fidelity: inspiration-only
        took: "The nolint policy in this file: a suppression names its linter and gives a reason, and the gosec, bodyclose and sqlclosecheck findings are never suppressed."
---

# Lint, format and vet

**Contents:** [golangci-lint v2](#golangci-lint-v2) · [Formatting](#formatting) · [nolint policy](#nolint-policy) · [Linter set](#linter-set) · [go vet](#go-vet) · [go fix](#go-fix) · [staticcheck and gopls](#staticcheck-and-gopls)

## golangci-lint v2

- Pin the binary to v2.16.0 and install it from the release or a container. CI installs it through `golangci/golangci-lint-action` with `version: v2.16.0`.
- The config starts with `version: "2"`. Formatters live under `formatters:`, and `issues.exclude-*` became `linters.exclusions`.
- `golangci-lint run` lints; `golangci-lint fmt` formats; `golangci-lint config verify` validates the config against the schema.
- `golangci-lint migrate` converts a v1 config. It writes a `.bck` backup and drops comments, so review the result.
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

## Linter set

The template enables this set on top of `standard`: bodyclose, contextcheck, copyloopvar, durationcheck, errname, errorlint, exptostd, fatcontext, forcetypeassert, gocheckcompilerdirectives, gocritic, gosec, intrange, misspell, modernize, nilerr, noctx, nolintlint, perfsprint, predeclared, reassign, revive, rowserrcheck, sloglint, sqlclosecheck, tparallel, thelper, unconvert, usestdlibvars, usetesting, wastedassign.

Leave these off by default because they are opinionated or noisy: wrapcheck, varnamelen, ireturn, exhaustruct_v5, mnd, gochecknoglobals, gochecknoinits, wsl_v5, nlreturn, funlen, cyclop, gocognit, lll, godox, err113, depguard (it denies everything outside the standard library until rules exist), nonamedreturns, paralleltest, testpackage, forbidigo (needs a pattern), exhaustive, and testifylint (only with testify). The choice is a judgement, not a ranking from a primary source.

`govet` runs with `enable-all: true` minus `fieldalignment` (reorders structs for size, hurts grouping) and `shadow` (noisy).

## go vet

- `go test` runs a high-confidence subset of vet: atomic, bools, buildtag, directive, errorsas, ifaceassert, nilfunc, printf, stdversion, stringintconv and tests.
- `go vet ./...` runs the full analyzer set; golangci's govet linter covers it in CI.
- Go 1.27 made `printf` flag `%w` with a pointer-to-error argument.

## go fix

- `go fix` hosts the modernizers. They apply only to files whose `go` line allows the feature, and they skip generated files.
- After raising the `go` line: clean tree, `go fix -diff ./...` to preview, `go fix ./...`, then run it again until it reports nothing. Repeat per GOOS and GOARCH only when build tags hide code.
- Check the list with `go tool fix help`. Names change between releases (`waitgroup` became `waitgroupgo` in 1.27).
- Keep the `modernize` linter enabled to stop regressions; do not gate PRs on `go fix -diff`, because each toolchain can add fixers.

## staticcheck and gopls

- staticcheck runs through golangci's `staticcheck` linter. Standalone use is only needed outside golangci.
- gopls runs the editor-side analyzers, including a modernize suite; its defaults differ from `go fix`.
- The `gopls` MCP server (`gopls mcp`) is experimental in its docs; check its status before wiring it into an agent.

## Linting tests and generated code

- golangci skips generated files when `exclusions.generated` is `lax` or `strict`. Generated files carry the `Code generated ... DO NOT EDIT.` header.
- Run linters on tests too (`run.tests: true`). Relax rules per path, not per file.
