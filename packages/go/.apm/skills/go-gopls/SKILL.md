---
name: "go-gopls"
description: "Drives the gopls MCP server to navigate, understand and safely edit Go code: workspace layout, symbol search, file and package API, references, rename and diagnostics. ALWAYS invoke before reading, searching or changing Go symbols, renaming Go identifiers, or checking Go build errors through gopls. Do not grep or read whole files to find Go definitions or references while the gopls tools are connected — use this first. Do not use it for Go source conventions (go-standards) or module and lint setup (go-tooling)."
metadata:
  provenance:
    authoritativeSpec:
      - "https://github.com/golang/tools/blob/49f6af56531cc1b998a34ad147e334e91d612ca2/gopls/doc/features/mcp.md"
    adaptedFrom:
      - url: "https://github.com/golang/tools/blob/ec8b6616d10668273a33b0ebd2a529832a179b65/gopls/internal/mcp/instructions.md"
        license: BSD-3-Clause
        fidelity: largely-derived
        took: "The read workflow's four steps (workspace layout, fuzzy symbol search, file context, package API), the editing workflow's steps (read first, references before a change, diagnostics after every change, fixing errors from diagnostics, vulnerability check after dependency edits, tests for changed packages only), and the rule that a skipped step is not recovered by skipping the next one."
---

# Go gopls

## Requirements

- `gopls` is on the harness's PATH and runs as the `gopls` MCP server (declared in this package's `apm.yml` as `gopls mcp`, stdio).
- Use gopls v0.25.0 or later: `gopls version`. Why: that release marks every MCP tool read-only, which is what lets the harness run them without prompts.
- Start the harness from the module root. Why: the gopls workspace is the directory it started in and does not change for the session.

If the `go_*` tools are not in the tool list, say so once and fall back to `go doc <pkg>.<Symbol>` and `go doc -all <pkg>` for APIs, `gopls definition`, `gopls references` and `gopls check` for navigation and diagnostics, and grep only for finding a name you have not located.

## Session start

1. Call `go_workspace` before any other gopls tool. Why: it reports whether the directory is a module, a workspace or GOPATH, which decides how every later call resolves paths.
2. Call `go_vulncheck` with `pattern` `./...` only when `go.mod` or `go.sum` changed in this session or the user asks about security. Why: it queries the Go vulnerability database and is slow on large modules.

## Read workflow

Use this workflow to understand code before answering or editing.

1. Find symbols with `go_search`, passing the name as `query`. It is fuzzy and returns at most 100 results, so narrow the query when the list is full.
2. Call `go_file_context` with `file` immediately after first reading any Go file, and again when its dependencies change. It lists the declarations from other files in the same package that this file uses.
3. Call `go_package_api` with `packagePaths` to read a package's exported API, including third-party and sibling-module packages.
4. Call `go_symbol_references` with `file` and `symbol` (`T.M` for methods) to find who uses a symbol.

## Edit workflow

Repeat these steps until the task is complete. Recover from a failed step by redoing it, not by skipping ahead.

1. Read first: run the read workflow on the code the change touches.
2. Call `go_symbol_references` for every symbol whose definition or signature will change, and read the files it lists. Why: the references show every edit the change forces.
3. Make all planned edits, including the references from step 2, before checking.
4. Call `go_diagnostics` with `files` set to every file edited in this step, after every modification.
5. Fix each reported error. Review any suggested quick-fix diff before applying it, then call `go_diagnostics` again. Ignore hint and info diagnostics unless they bear on the task. Why: diagnostic text can paraphrase the source, so match on file and position.
6. Rename identifiers with `go_rename_symbol` (`file`, `symbol`, `new_name`). It returns the edits as a diff and does not apply them: apply the diff, then run step 4.
7. Only after diagnostics are clean and `go.mod` changed: run `go_vulncheck` with `pattern` `./...`.
8. Run `go test` on the changed packages by path, never `./...` unless the user asks. Run `go build ./...` once before finishing.

## Notes

- Detached gopls sees saved files only. Save each edit before calling `go_diagnostics`.
- Formatting is not a gopls tool here: the `go-format` hook in this package formats edited `.go` files, so do not format by hand.
- The build gate at turn end runs `go build` and `go vet` again. A clean `go_diagnostics` does not replace it.
