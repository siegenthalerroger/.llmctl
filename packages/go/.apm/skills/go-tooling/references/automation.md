---
metadata:
  provenance:
    authoritativeSpec:
      - "https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax"
      - "https://docs.github.com/en/code-security/dependabot/working-with-dependabot/dependabot-options-reference"
      - "https://github.com/actions/setup-go"
      - "https://github.com/golangci/golangci-lint-action"
      - "https://github.com/goreleaser/goreleaser-action"
      - "https://taskfile.dev/docs/reference/schema"
      - "https://docs.renovatebot.com/modules/manager/gomod/"
---

# Task runner, CI, updates and hooks

**Contents:** [Task runner](#task-runner) · [CI workflows](#ci-workflows) · [Action versions](#action-versions) · [Setup-go caching](#setup-go-caching) · [Dependency updates](#dependency-updates) · [Local hooks](#local-hooks)

## Task runner

- Makefile by default: universal, no install, fine for six to eight targets. The template is [Makefile](../templates/Makefile).
- Taskfile (v3) when the project must run on Windows or caches work by `sources:` and `generates:`. Its schema uses `version: '3'` and task keys such as `desc`, `cmds`, `deps`, `sources`, `generates` and `preconditions`.
- mage only when targets need real Go logic. just is fine but adds an install.
- Minimal target set: `fmt`, `lint`, `test`, `cover`, `vuln`, `build`, `tidy`, `tidy-check`, `generate-check`, `ci`.

## CI workflows

The templates are [ci.yml](../templates/ci.yml) and [release.yml](../templates/release.yml).

- Top-level `permissions: contents: read`; widen per job only where needed (`contents: write` for a release).
- `persist-credentials: false` on every checkout.
- `concurrency` with `cancel-in-progress: true` on the workflow.
- `GOTOOLCHAIN: local` at the workflow level.
- Lint runs in its own job so a lint failure does not hide test results, and the reverse.
- Test with `go-version-file: go.mod` by default. Add an `oldstable` matrix row only for a library whose `go` line is at or below oldstable: with `GOTOOLCHAIN: local`, an older toolchain fails on a newer `go` line.
- `merge_group` runs with `only-new-issues` need `fetch-depth: 0`. Windows runners need `*.go text eol=lf` in `.gitattributes`.

## Action versions

| Action | Pinned in templates | Note |
|---|---|---|
| actions/checkout | v7.0.1 | |
| actions/setup-go | v7.1.0 | Node 24 runtime |
| golangci/golangci-lint-action | v9.3.0 | v10.0.0 was published 2026-12-19 and its README still shows v9; move to v10 after its examples and follow-up commits settle |
| goreleaser/goreleaser-action | v7.3.0 | `version:` takes an exact release (`v2.20.6`) or a range; a range resolves to the highest match, so pin the exact release |
| actions/attest | v4.2.2 | |

Resolve each SHA with `git ls-remote https://github.com/OWNER/REPO 'refs/tags/vX.Y.Z*'`. Use the `^{}` line for an annotated tag; that is the commit.

## Setup-go caching

- `go-version-file: go.mod` reads the `toolchain` line first, then `go`. An explicit `go-version` wins over the file.
- The cache key file is `go.mod` in the v7.1.0 README and source, and `go.sum` in an older design note. Set `cache-dependency-path: go.sum` explicitly.

## Dependency updates

- Dependabot for `gomod` and `github-actions`, weekly, grouped minor and patch, `cooldown.default-days: 7`. The template is [dependabot.yml](../templates/dependabot.yml).
- Add a `docker` ecosystem entry when a Dockerfile exists.
- Renovate when `gomodTidy` post-update runs are needed. Its `gomod` manager updates the `toolchain` line by default and does not update the `golang` dependency type by default.
- Use `directories:` with globs for multi-module repositories.

## Local hooks

- Hooks stay fast; CI is authoritative. Local set: `golangci-lint fmt`, `golangci-lint config verify`, `go mod tidy -diff`.
- The golangci-lint repository ships pre-commit hooks (`golangci-lint-fmt`, `golangci-lint-config-verify`). Its `language: golang` hook builds from source; use a `repo: local` hook with `language: system` when a pinned binary is on PATH.
- lefthook (a Go binary) and prek (a Rust drop-in for pre-commit that reads the same config) are alternatives. Neither has a Go-specific hook catalogue.
