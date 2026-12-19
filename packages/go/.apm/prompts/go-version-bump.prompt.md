---
description: "Raises a Go module's go directive to a verified supported release in its own commit, runs go fix and the full check set, and reports deliberately deferred modernizations. Do not raise the directive to an unsupported or pre-release version, and do not fold it into a feature change; the rules live in go-tooling."
argument-hint: "target Go release, e.g. 1.27.5"
input: [version]
metadata:
  provenance:
    adaptedFrom:
      - url: "https://github.com/eduardo-sl/go-agent-skills"
        license: MIT
        fidelity: inspiration-only
        took: "The rule that a modernizer is not adopted above the go directive, the rule that a declined suggestion is not raised again in the same run, and the one-commit-per-change split, reworded for this prompt's steps."
---

Goal: raise the `go` directive of the Go module in the working directory to the release `${input:version}`, in a commit of its own, and report what was adopted and what was deferred.

Load [go-tooling](../skills/go-tooling/SKILL.md) before the first step. Its Modules and Lint sections govern the directive, the toolchain line and the fixers.

## Inputs

- `${input:version}`: a Go release such as `1.27.5`. When it is missing, stop and ask once for it, listing the supported releases found in step 1.
- The working directory must be the module root, or a directory containing the module the user names.

## Constraints

- The directive commit changes only `go.mod` (`go` and, for applications, `toolchain`). CI Go versions and `Dockerfile` `GO_VERSION` follow in their own commit.
- Do not edit a `go` line to unlock a modernizer. `go fix` already skips files the directive does not allow.
- Make only the commits the steps name, in the repository's conventional-commit format.
- Stop before step 2 when the working tree holds changes unrelated to this bump.

## Steps

1. **Confirm the target.** Read [go.dev/doc/devel/release](https://go.dev/doc/devel/release). `${input:version}` must be the current stable release, or the oldstable release, at its latest patch. A release candidate or a release below oldstable fails this step: stop and list the supported releases.
2. **Locate the module.** Find the `go.mod` files in scope. With more than one module and no named target, ask one question naming them.
3. **Raise the directive.** Run `go get go@${input:version}` and `go mod tidy`. Applications set `toolchain go${input:version}`; libraries have no `toolchain` line. Commit `go.mod` and `go.sum` alone as `build: raise go directive to ${input:version}`.
4. **Apply the fixers.** Run `go fix -diff ./...` and review it, then `go fix ./...`. Repeat until a run changes nothing. Read every hunk; a fix that changes behaviour is reverted and reported. Commit the result alone as `refactor: apply go fix for ${input:version}`.
5. **Verify.** Run, in this order: `go build ./...`, `go vet ./...`, `go test -race -shuffle=on -count=1 ./...`, the repository's golangci-lint configuration run with its pinned binary, `go mod tidy -diff`, `go mod verify`, and `go tool govulncheck ./...` when a `govulncheck` tool line exists. Each check must pass on the final commit.
6. **Update the follow-ons.** Set the Go version in CI workflow matrices (`go-version`) and `Dockerfile` `GO_VERSION` to `${input:version}` or to the `oldstable`/`stable` aliases the repository uses. `setup-go` reads `go.mod`, so a `go-version-file` workflow needs no edit. Commit as `ci: move Go version to ${input:version}`.

## Failure behaviour

- A failed check gets at most two fix attempts. A fix that changes behaviour is reverted, not patched around.
- A failure with an unrelated cause stops the run; report it and commit nothing further.
- Never commit a state where a check in step 5 is failing.

## Done when

- The directive, and the toolchain line for an application, equal the target.
- Every step-5 check passes on the final commit.
- CI matrices and the Dockerfile name the target.
- The report below is delivered.

## Report

| Section | Content |
| --- | --- |
| Directive | previous value, new value, module path |
| Commits | the three commit subjects in order, or the ones that ran |
| Fixers applied | count per fixer name from `go fix` output |
| Deferred | each feature or modernization not adopted, with its reason; do not re-raise these in this run |
| Unverified | checks not run and why, such as no network for govulncheck |
