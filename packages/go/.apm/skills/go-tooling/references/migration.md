---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/blog/migrating-to-go-modules"
      - "https://pkg.go.dev/io/ioutil"
      - "https://github.com/pkg/errors"
      - "https://github.com/sirupsen/logrus"
      - "https://golangci-lint.run/docs/product/migration-guide/"
      - "https://go.dev/doc/go1.24"
      - "https://go.dev/doc/go1.26"
---

# Migration checklist

Run this only when the user asks for a migration. Report each legacy item found and leave it untouched otherwise.

| From | To | How |
|---|---|---|
| GOPATH, dep, glide | Go modules | `go mod init <path>` (converts dep or Godeps config), then `go mod tidy`, `go build ./...` and `go test ./...`. Tests that write into package directories or use relative paths to other modules need fixes. |
| `tools.go` blank imports | `tool` directive | `go get -tool <pkg>@<version>`, delete `tools.go`, run with `go tool <name>`. golangci-lint stays a pinned binary. |
| golangci-lint v1 config | v2 | `golangci-lint migrate`, review the `.bck` backup, add `version: "2"`, move formatters to `formatters:`, replace `issues.exclude-*` with `linters.exclusions`, drop `--disable-all` and `--fast`. |
| `io/ioutil` | `io` and `os` | `ioutil.ReadAll`, `Discard`, `NopCloser` to `io`; `ReadFile`, `WriteFile`, `ReadDir` to `os` (`ReadDir` returns `fs.DirEntry`); `TempFile` and `TempDir` to `os.CreateTemp` and `os.MkdirTemp`. |
| `github.com/pkg/errors` | stdlib | `fmt.Errorf("...: %w", err)`, `errors.Is`, `errors.As`, `errors.Join`. The pkg/errors README is in maintenance mode. |
| logrus | `log/slog` | Use `sloglint` to enforce the key-value style. logrus is in maintenance mode. |
| `interface{}` | `any` | `go fix` (the `any` fixer) or the gofmt rewrite rule in golangci's formatter settings. |
| `golang.org/x/exp/slices`, `maps` | `slices`, `maps`, `cmp` | The `exptostd` linter has an autofix. |
| `sort.Slice`, `sort.Ints` | `slices.SortFunc`, `slices.Sort` | `go fix` slicessort (basic types only). |
| Manual loop-variable copies, `strings.Index` plus slicing, map loops | Modern idioms | `go fix ./...` on a clean tree, run until it reports nothing. |
| Missing or old `go` line | Current stable for an application; the oldest supported release for a library | `go get go@<version>`; modernizers only fire when the `go` line allows the feature. |

After any row: `go build ./...`, `go vet ./...`, `go test -race -shuffle=on -count=1 ./...` and `go mod tidy -diff`.
