---
name: "go-tooling"
description: "Go project tooling: go.mod and toolchain lines, the tool directive, golangci-lint v2, govulncheck, tests, GoReleaser, and CI, Dependabot and Makefile templates. Use when bootstrapping a Go module, editing go.mod or go.work, configuring golangci-lint, or writing a workflow, release config, Dockerfile or Makefile that builds or tests Go. Not for Go source style or single-file programs — use go-standards or go-scripts."
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/ref/mod"
      - "https://go.dev/doc/toolchain"
      - "https://go.dev/doc/modules/layout"
      - "https://go.dev/doc/modules/release-workflow"
      - "https://go.dev/doc/security/vuln/"
      - "https://go.dev/doc/build-cover"
      - "https://go.dev/doc/pgo"
      - "https://go.dev/doc/go1.27"
      - "https://go.dev/wiki/TestComments"
      - "https://golangci-lint.run/docs/linters/configuration/"
      - "https://golangci-lint.run/docs/product/migration-guide/"
      - "https://golangci-lint.run/docs/welcome/install/local/"
      - "https://golangci-lint.run/jsonschema/golangci.jsonschema.json"
      - "https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax"
      - "https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference"
      - "https://goreleaser.com/customization/builds/go/"
      - "https://goreleaser.com/customization/builds/hooks/"
      - "https://goreleaser.com/deprecations/"
      - "https://github.com/actions/setup-go"
    adaptedFrom:
      - url: "https://github.com/trailofbits/skills/tree/main/plugins/modern-python/skills/modern-python"
        license: CC-BY-SA-4.0
        fidelity: structural-echo
        took: "The section order of the router (tooling overview, bootstrap, config, testing), the references split by concern, and the templates/ directory of starter configs."
      - url: "https://github.com/samber/cc-skills-golang/tree/main/skills/golang-lint"
        license: MIT
        fidelity: inspiration-only
        took: "templates/.golangci.yml: the nolintlint require-explanation and require-specific settings; the rule that a suppression names its linter and gives a reason, in the nolint policy of references/lint-and-format.md."
      - url: "https://github.com/spf13/go-skills/tree/main/go-release"
        license: MIT
        fidelity: inspiration-only
        took: "The reproducible-build rule of references/build-and-release.md: stamp the commit date, not the build date, into artifacts."
---

# Go Tooling

Project-level Go tooling: modules, lint, supply chain, tests, build, release and CI. Source-level style is `go-standards`; single-file programs are `go-scripts`.

## Policy

- **Follow the repository's configured tooling.** Apply the defaults below only where nothing is configured; when a default conflicts with existing config, keep the config and state the difference.
- **Pin every tool to an exact version** in CI, hooks and the Makefile. Never `@latest`: an unpinned install changes results without a commit.
- **Pin every GitHub Action to a full commit SHA** with a `# vX.Y.Z` comment.
- **Test scope:** while iterating, run the tests of the changed packages. The full suite (`go test -race -shuffle=on -count=1 ./...`) is the project's final check (its Makefile `test` target or CI job) or the step 5 check of the bump prompt; run `./...` at any other time only when the user asks. A standalone file outside a module is checked by name: `go vet file.go`, `go run file.go`.
- Versions below were verified on 2026-12-19, and GoReleaser v2.20.6 on 2026-12-21. Recheck them against the release pages before writing them into a repository.

## 1. Bootstrap

1. `go mod init <import path>`, where the path is the repository URL (`github.com/OWNER/REPO`). The toolchain writes its own version into `go` (verified: `go 1.27.5` on go1.27.5). Set the line by module kind, as in section 2: an application keeps the release its deployment requires, a library gets the oldest supported release with `go get go@1.26.0`, because dependents inherit the floor.
2. Layout follows [go.dev/doc/modules/layout](https://go.dev/doc/modules/layout). See [bootstrap-and-layout.md](./references/bootstrap-and-layout.md).
3. Add dev tools with `go get -tool golang.org/x/vuln/cmd/govulncheck@v1.11.0`, not a `tools.go` file.
4. `.gitignore`: `go.work`, `go.work.sum`, `bin/`, `cover.out`, `dist/`.
5. Copy only the templates the project needs from [templates/](./templates/): `.golangci.yml`, `ci.yml`, `release.yml`, `dependabot.yml`, `.goreleaser.yaml`, `Dockerfile`, `Makefile`. Replace `OWNER/REPO` and the `cmd/app` path.

## 2. Modules and toolchain

Details and rationale in [modules.md](./references/modules.md).

- **Set the `go` line by module kind.** An application's `go` line is the release its deployment and build environment require, not automatically the newest. A library's `go` line is the oldest Go release its supported consumers use, by default the oldest supported release, because every dependent inherits the floor. Raising it forces every consumer forward; raise it only in its own commit, through the `go-version-bump` prompt.
- **Add a `toolchain` line only in applications, and only for a deliberately different preference.** Go infers the matching toolchain from `go`; `go mod tidy` removes a `toolchain` line that merely repeats it. Libraries never carry one.
- **Set `GOTOOLCHAIN=local` in CI and Docker builds.** A silent toolchain download can hide a version mismatch.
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
- **Run `go fix ./...` after raising the `go` line**, then keep the `modernize` linter on to stop regressions.

## 4. Security and supply chain

Details in [security-and-supply-chain.md](./references/security-and-supply-chain.md).

- **Gate pull requests on `go tool govulncheck ./...`** and run it weekly on a cron; new advisories appear without code changes.
- **Run `govulncheck -mode binary` on release artifacts.** Source mode reports only reachable calls; binary mode checks what was shipped. The GoReleaser template runs it as a post-build hook on each binary, so a finding stops the release before publication.
- **Parse the output when a gate uses `-json` or SARIF.** Those formats exit 0 even when findings exist.
- **Attest `checksums.txt` with `actions/attest`** and verify with `gh attestation verify`.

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
- **Release with GoReleaser v2 (`version: 2`), with the action pinned to an exact GoReleaser release** (`version: v2.20.6`). Stamp `{{ .CommitDate }}`, not the build date, so rebuilds match.
- **Ship a multi-stage build to `distroless/static-debian13:nonroot`**, or use ko when the image needs no shell or extra files.

## 7. Automation

Details in [automation.md](./references/automation.md).

- **Use a Makefile** for six to eight targets; a Taskfile only for Windows or file-change caching.
- **Set top-level `permissions: contents: read` and `persist-credentials: false`** in every workflow.
- **Keep lint in its own job** and tests in another, so a lint change cannot hide a test failure.
- **Run Dependabot for `gomod` and `github-actions` with a 7-day cooldown and grouped minor and patch updates.**
- **Keep local hooks fast**: `golangci-lint fmt` and `go mod tidy -diff`. CI runs the rest.

## Templates

| Template | Use |
|---|---|
| [.golangci.yml](./templates/.golangci.yml) | golangci-lint v2.16.0 config, validated against the v2.16.0 JSON schema |
| [ci.yml](./templates/ci.yml) | test, lint, hygiene and vulnerability jobs |
| [release.yml](./templates/release.yml) | GoReleaser release with attestation on tag push |
| [dependabot.yml](./templates/dependabot.yml) | gomod and github-actions updates, grouped, 7-day cooldown |
| [.goreleaser.yaml](./templates/.goreleaser.yaml) | GoReleaser v2 build, binary vulnerability scan hook, archive and checksum config |
| [Dockerfile](./templates/Dockerfile) | multi-stage static build on distroless nonroot |
| [Makefile](./templates/Makefile) | local entry points that mirror the CI jobs |

## Gotchas

- **`go run` exits 1 for every failure of the program it runs.** Build the binary when a caller branches on the exit code.
- **`go tool` and `tool` directives do not replace the pinned golangci-lint binary.** Use the `-modfile` isolation route in [modules.md](./references/modules.md#tool-directive) if the version must live in `go.mod`.
- **`go fix -diff` changes with every toolchain release.** Use it for preview, not as a CI gate.
- **`go mod init` writes the toolchain's own version into `go`** on this toolchain. Check the line after every init.
- **The `setup-go` cache key file is `go.mod` in its README and `go.sum` in its older ADR.** The templates set `cache-dependency-path: go.sum` explicitly.
- **golangci-lint-action v10.0.0 was published on 2026-12-19 and its README still documents v9.** The templates pin v9.3.0 until v10 settles.
