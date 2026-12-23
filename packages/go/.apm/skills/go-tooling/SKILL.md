---
name: "go-tooling"
description: "Go project tooling: go.mod go and toolchain lines, the tool directive, golangci-lint v2, govulncheck, test and build flags, GoReleaser config, and task-runner and CI entry points. Use when bootstrapping a Go module, editing go.mod or go.work, bumping the go line, configuring golangci-lint, or writing a release config or build, test, lint or vulnerability steps, and when asked for git hooks or checks on commit in a Go project. Not for Go source style or single-file programs — use go-standards or go-scripts."
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/mod"
      - "https://go.dev/doc/toolchain"
      - "https://go.dev/doc/modules/layout"
      - "https://go.dev/doc/devel/release"
      - "https://go.dev/doc/security/vuln/"
      - url: "https://golangci-lint.run/docs/product/migration-guide/"
        tracking:
          revision: "2026-12-22T22:11:43Z"
      - url: "https://golangci-lint.run/jsonschema/golangci.jsonschema.json"
        tracking:
          revision: "2026-12-22T22:11:45Z"
      - "https://goreleaser.com/customization/builds/go/"
      - "https://goreleaser.com/customization/builds/hooks/"
      - "https://goreleaser.com/deprecations/"
      - "https://docs.renovatebot.com/modules/manager/gomod/"
    adaptedFrom:
      - url: "https://github.com/trailofbits/skills/tree/main/plugins/modern-python/skills/modern-python"
        license: CC-BY-SA-4.0
        fidelity: structural-echo
        took: "The section order of the router (tooling overview, bootstrap, config, testing) and the references split by concern."
        tracking:
          revision: "123037ec8aed26f0d86327cc39137ee5043e5deb"
      - url: "https://github.com/samber/cc-skills-golang/blob/545e9d9aaf00df6a5ac8ff6c7bb3f977a6621bbf/skills/golang-lint/SKILL.md#L91-L94"
        license: MIT
        fidelity: inspiration-only
        took: "The nolint policy in references/lint-and-format.md: a suppression names its linter and gives a reason."
      - url: "https://github.com/spf13/go-skills/tree/main/go-release"
        license: MIT
        fidelity: inspiration-only
        took: "The reproducible-build rule of references/build-and-release.md: stamp the commit date, not the build date, into artifacts."
        tracking:
          revision: "050ab39662451d0bba93f9ee01cee163b610e45d"
---

# Go Tooling

Project-level Go tooling: modules, lint, supply chain, tests, build, release and the project's task-runner and CI entry points. Source-level style is `go-standards`; single-file programs are `go-scripts`.

## Policy

- **Follow the repository's configured tooling.** Apply the defaults below only where nothing is configured; when a default conflicts with existing config, keep the config and state the difference.
- **Pin every tool and CI dependency to an exact version or immutable reference.** Never `@latest`: an unpinned install changes results without a commit.
- **Test scope:** while iterating, run the tests of the changed packages. Run `go test ./...` only in the final check set or when the user asks. A standalone file outside a module is checked by name: `go vet file.go`, `go run file.go`.
- **Final check set**, run in this order, each passing on the final commit: `go build ./...`, `go vet ./...`, `go test -race -shuffle=on -count=1 ./...`, the project's golangci-lint configuration with its pinned binary, `go mod tidy -diff`, `go mod verify`, and `go tool govulncheck ./...` when a `govulncheck` tool line exists.
- Versions below were verified on 2026-12-19, and GoReleaser v2.20.6 on 2026-12-21. Recheck them against the release pages before writing them into a repository.

## 1. Bootstrap

1. `go mod init <import path>`, where the path is the repository URL (`github.com/OWNER/REPO`). The toolchain writes its own version into `go` (verified: `go 1.27.5` on go1.27.5). Set the line by module kind, as in section 2.
2. Layout follows [go.dev/doc/modules/layout](https://go.dev/doc/modules/layout). See [bootstrap-and-layout.md](./references/bootstrap-and-layout.md).
3. Add dev tools with `go get -tool golang.org/x/vuln/cmd/govulncheck@v1.11.0`, not a `tools.go` file.
4. `.gitignore`: `go.work`, `go.work.sum`, `bin/`, `cover.out`, `dist/`.
5. Write the project's own task-runner and CI entry points (build, vet, test, lint, vulnerability scan) and its golangci-lint configuration for that project's requirements. Do not copy them from a static template.

## 2. Modules and toolchain

Details and rationale in [modules.md](./references/modules.md).

- **Set the `go` line by module kind.** An application's `go` line is the release its deployment and build environment require, not automatically the newest. A library's `go` line is the oldest Go release its supported consumers use, by default the oldest supported release, because every dependent inherits the floor.
- **Target a release that is current stable or oldstable at its latest patch.** Release candidates and releases below oldstable are not targets. Go supports each major release until two newer major releases are out ([release policy](https://go.dev/doc/devel/release)).
- **Raise the `go` line only in its own commit** (the user's `/go-version-bump` command runs the whole procedure). Never lower it: `go get go@<lower>` downgrades or removes requirements that need a newer Go ([toolchain](https://go.dev/doc/toolchain)).
- **Commit a `go` line change alone** (`go.mod` and `go.sum`). Fixers and other version pins are separate commits.
- **Move every other place that pins a Go version** (CI configuration, container base images, tool-version files) in its own commit after the `go` line. A container build's Go version is at or above the `go` line.
- **Add a `toolchain` line only in applications, and only for a deliberately different preference.** Go infers the matching toolchain from `go`; `go mod tidy` removes a `toolchain` line that merely repeats it. Libraries never carry one.
- **Set `GOTOOLCHAIN=local` in CI and image builds.** A silent toolchain download can hide a version mismatch.
- **Test every Go release the module supports.** A library's oldest supported release is in its test matrix; with `GOTOOLCHAIN=local`, an older toolchain fails on a newer `go` line.
- **Run `go mod tidy -diff` and `go mod verify` in CI.** Never run `go mod tidy` in CI itself.
- **Never commit `go.work` by default.** Use it locally in place of `replace` directives.
- **Never set `GOSUMDB=off` to get past a private module.** Use `GOPRIVATE` and a credential through `GOAUTH` or netrc.
- **Keep helper-only dependencies in `go.mod`.** A `//go:build ignore` file is invisible to `go mod tidy`, which then deletes its `require`. Put a helper that imports a module in a `cmd/<name>` package, or give it a non-ignore build tag, as [go-scripts](../go-scripts/SKILL.md) describes.

## 3. Lint and format

Details in [lint-and-format.md](./references/lint-and-format.md).

- **Use golangci-lint v2.16.0, installed as a pinned binary.** Its docs say `go tool` and `go install` installs are not supported for it.
- **Use `version: "2"` and `golangci-lint fmt`** for gofumpt and goimports.
- **Name the linter and the reason in every `//nolint`.** `nolintlint` enforces it; fix the cause first.
- **Never suppress `gosec`, `bodyclose` or `sqlclosecheck` with a nolint.** These findings are leaks or injection paths.
- **After raising the `go` line, preview with `go fix -diff ./...`, read every hunk, then run `go fix ./...`.** Never raise the `go` line to unlock a fixer.
- **Enforce formatting and lint on commit with git hooks only when the project asks for it.** Then add the checks to the hook runner the project already uses, such as `lefthook.yml` or `.pre-commit-config.yaml`. With no runner in place, ask which one to add; do not add hooks unasked.

## 4. Security and supply chain

Details in [security-and-supply-chain.md](./references/security-and-supply-chain.md).

- **Gate changes on `go tool govulncheck ./...`** and run it on a schedule too; new advisories appear without code changes.
- **Run `go tool govulncheck -mode binary` on release artifacts.** Source mode reports only reachable calls; binary mode checks what was shipped. A GoReleaser post-build hook can run it on each binary so a finding stops the release.
- **Parse the output when a gate uses `-json` or SARIF.** Those formats exit 0 even when findings exist.

## 5. Tests

Details in [testing.md](./references/testing.md). The scope of a test run is set by the Policy section.

- **Use `-count=1` in CI** so the result cache cannot mask a failure. The flags of the full suite are `-race -shuffle=on`.
- **Measure coverage with `-coverpkg=./...`**, or the figure counts only the package's own tests.
- **Use `t.Context`, `t.TempDir`, `t.Setenv` and `t.Chdir`** instead of their `context.Background`, `os` and cleanup equivalents.
- **Put time-dependent and goroutine-driven tests in `testing/synctest`.** It fakes the clock inside its bubble.
- **Compare benchmarks with `benchstat`** over at least ten runs; one run is noise.

## 6. Build and release

Details in [build-and-release.md](./references/build-and-release.md).

- **Build with `-trimpath`, and `CGO_ENABLED=0` unless cgo is required.**
- **Read the version from `debug.ReadBuildInfo`.** Inject `-X main.version` only in release builds.
- **Release with GoReleaser v2 (`version: 2`), and pin its version exactly** (`v2.20.6`). Stamp `{{ .CommitDate }}`, not the build date, so rebuilds match.

## 7. Task runner and CI

- **The task runner and CI call the same entry points**, and those run the final check set.
- **Run lint and tests as separate steps or jobs**, so a lint failure cannot hide a test failure, and the reverse.
- **Renovate's gomod manager proposes `toolchain` line updates by default, not `go` line updates.** Remove a `toolchain` line a bot adds unless it states a deliberate preference.

## Gotchas

- **`go run` exits 1 for every failure of the program it runs.** Build the binary when a caller branches on the exit code.
- **`go tool` and `tool` directives do not replace the pinned golangci-lint binary.** Use the `-modfile` isolation route in [modules.md](./references/modules.md#tool-directive) if the version must live in `go.mod`.
- **`go fix -diff` changes with every toolchain release.** Use it for preview, not as a CI gate.
- **`go mod init` writes the toolchain's own version into `go`** on this toolchain. Check the line after every init.
