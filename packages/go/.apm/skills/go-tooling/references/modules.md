---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/mod"
      - "https://go.dev/doc/toolchain"
      - "https://go.dev/doc/modules/gomod-ref"
      - "https://go.dev/doc/tutorial/workspaces"
---

# Modules, toolchains and workspaces

**Contents:** [go and toolchain](#go-and-toolchain) · [tool directive](#tool-directive) · [tidy and verify](#tidy-and-verify) · [Workspaces](#workspaces) · [Private modules](#private-modules) · [Vendoring](#vendoring) · [Major versions and retraction](#major-versions-and-retraction) · [ignore](#ignore)

## go and toolchain

- The `go` line is the minimum language version and the floor every dependent inherits. Dependencies can raise it: `go get dep@version` may bump the module's `go` line.
- Choose the value by module kind. An application uses the release its deployment and build environment require. A library uses the oldest Go release its supported consumers use, by default the oldest supported release.
- The `toolchain` line names the release to prefer. It takes precedence over `go` when choosing a toolchain, and is implicitly `go<V>` when absent.
- Toolchains refuse to build a module whose `go` line is newer than themselves.
- `GOTOOLCHAIN=local` always uses the bundled toolchain. `auto` (the default) may download one. Set `local` in CI.
- Since Go 1.25 the `go` command does not add a `toolchain` line when it raises `go`.
- Edit both lines with `go get go@1.26.0 toolchain@none` or `go work edit -toolchain=none`.
- `GODEBUG=toolchaintrace=1` shows how the toolchain was chosen.

## tool directive

- `go get -tool <pkg>@<version>` records a `tool` line and its `require`. `go tool <name>` runs it; `go get tool` upgrades every tool.
- Use it for small, pure-Go developer tools: `govulncheck`, `stringer`, `mockgen`.
- Do not use it for golangci-lint. Its install docs say `go tool` and `go install` are unsupported. Pin the release binary instead, or isolate it with `go get -tool -modfile=golangci-lint.mod github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0` and run `go tool -modfile=golangci-lint.mod golangci-lint run`.
- Renovate's `gomod` manager updates `tool` lines. Dependabot's handling of them is not verified.

## tidy and verify

- `go mod tidy -diff` prints the change and exits non-zero when `go.mod` or `go.sum` is out of date. It is the CI form of `go mod tidy`.
- `go mod verify` re-hashes the module cache against recorded hashes. Run it in CI after `tidy -diff`.
- `go fix -diff` also exits non-zero when it would change files, but its result depends on the toolchain; see [lint-and-format.md](./lint-and-format.md#go-fix).

## Workspaces

- `go.work` lists local modules to build together, with `go work init`, `use` and `sync`.
- The modules reference calls committing `go.work` "generally inadvisable": it can override a parent directory's workspace and make CI test the wrong versions. Commit it only for a monorepo whose modules are built only together.
- Prefer a local `go.work` to `replace` directives. Never commit a `replace` that points at a local path.

## Private modules

- Set `GOPRIVATE=github.com/OWNER/*` locally. It also sets `GONOPROXY` and `GONOSUMDB` for those paths.
- In CI, supply credentials through `GOAUTH` or a netrc file, and keep the checksum database on.
- `GOINSECURE` does not disable checksum verification, and `GOSUMDB=off` is never the fix for an authentication error.
- `GOFLAGS=-modcacherw` makes the module cache removable without `chmod`.

## Vendoring

- Default: do not vendor. The module proxy, the checksum database and `go mod verify` already protect the build.
- Vendor only for air-gapped builds or an audit that requires reviewing every dependency's source in the repository.
- A vendored tree needs `go mod vendor` after every `go.mod` change, and CI should run `go mod vendor && git diff --exit-code`.

## Major versions and retraction

- From `v2` the module path ends `/vN`. The `/vN` suffix is not used on v0 or v1 (`gopkg.in` is the exception).
- A major bump is a new module line: change the `module` directive, update imports, tag `v2.0.0`. See [release-workflow](https://go.dev/doc/modules/release-workflow).
- `retract v1.2.3 // reason` hides a bad release from the `latest` selection. Retracted versions stay downloadable; `go list -m -versions -retracted` shows them.
- Pre-releases such as `v0.2.1-beta.1` are chosen only when named explicitly.

## ignore

- `ignore` (Go 1.25) excludes directories from `./...` and `all` while keeping them in the module zip. Use it for `node_modules`, generated assets or vendored non-Go trees.
- Paths starting with `./` are relative to the module root. A bare name matches at any depth. Only the main module's `ignore` applies.
