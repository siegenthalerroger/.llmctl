---
description: "Raises a Go module's go directive to a target release in its own commit, runs go fix and the check set."
disable-model-invocation: true
argument-hint: "target Go release, e.g. 1.27.5"
metadata:
  provenance:
    adaptedFrom:
      - url: "https://github.com/eduardo-sl/go-agent-skills"
        license: MIT
        fidelity: inspiration-only
        took: "The rule that a modernizer is not adopted above the go directive, the rule that a declined suggestion is not raised again in the same run, and the one-commit-per-change split, reworded for this prompt's steps."
        tracking:
          revision: "e25b517bbd0c11db35f75a83a14f18848c1abdb0"
---

Goal: raise the `go` directive of the Go module in the working directory to the release `$ARGUMENTS`, in a commit of its own, and report what was adopted and what was deferred.

Load [go-tooling](../skills/go-tooling/SKILL.md) before the first step. Its Policy, Modules, Lint and Security sections own the target rules by module kind, the toolchain line, the fixers and the final check set; this prompt states only the bump procedure.

## Inputs

- `$ARGUMENTS`: a Go release such as `1.27.5`. When it is empty, stop and ask once for it, listing the supported releases found in step 1.
- The working directory must be the module root, or a directory containing the module the user names.

## Constraints

- Make only the commits the steps name, in the repository's conventional-commit format.
- Stop before step 2 when the working tree holds changes unrelated to this bump.

## Steps

1. **Confirm the target.** `$ARGUMENTS` must be a target that go-tooling accepts for this module kind. Check the supported releases at [go.dev/doc/devel/release](https://go.dev/doc/devel/release). A target that fails stops the run: list the supported releases.
2. **Locate the module and compare the floor.** Find the `go.mod` files in scope; with more than one module and no named target, ask one question naming them. Read the current `go` line with `go mod edit -json`, then compare it with the target before any `go get`:
   - Equal: return without changes.
   - Target lower than the current line: stop and report.
   - Target higher: continue.
3. **Raise the directive.** Run `go get go@$ARGUMENTS` and `go mod tidy`. Do not add a `toolchain` line; keep an existing one only when it states a deliberately different preference. Commit `go.mod` and `go.sum` alone as `build: raise go directive to $ARGUMENTS`.
4. **Apply the fixers.** Run `go fix -diff ./...`, read every hunk, then `go fix ./...`. Repeat until a run changes nothing. Revert any fix that changes behaviour and report it. Commit the result alone as `refactor: apply go fix for $ARGUMENTS`.
5. **Verify.** Run the final check set from go-tooling's Policy section. Each check must pass on the final commit.
6. **Update the follow-ons.** Find every other place that pins a Go version (CI configuration, container base images, tool-version files) and set it to `$ARGUMENTS`, or to the stable or oldstable alias the repository uses. Commit as `ci: move Go version to $ARGUMENTS`, one commit for all of them.

## Failure behaviour

- A failed check gets at most two fix attempts. A fix that changes behaviour is reverted, not patched around.
- A failure with an unrelated cause stops the run; report it and commit nothing further.
- Never commit a state where a check in step 5 is failing.

## Done when

- The `go` directive equals the target. No `toolchain` line remains unless it states a deliberately different preference.
- Every step-5 check passes on the final commit.
- Every other Go version pin names the target.
- The report below is delivered.

## Report

| Section | Content |
| --- | --- |
| Directive | previous value, new value, module path |
| Commits | the three commit subjects in order, or the ones that ran |
| Fixers applied | count per fixer name from `go fix` output |
| Deferred | each feature or modernization not adopted, with its reason; do not re-raise these in this run |
| Unverified | checks not run and why, such as no network for govulncheck |
