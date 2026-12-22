---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/pgo"
      - "https://go.dev/doc/go1.24"
      - "https://goreleaser.com/customization/builds/go/"
      - "https://goreleaser.com/customization/builds/hooks/"
      - "https://goreleaser.com/customization/archive/"
      - "https://goreleaser.com/deprecations/"
    adaptedFrom:
      - url: "https://github.com/spf13/go-skills/tree/main/go-release"
        license: MIT
        fidelity: inspiration-only
        took: "The reproducible-build rule in this file: stamp the commit date, not the build date, into artifacts; and the -trimpath and CGO_ENABLED=0 release flags."
---

# Build and release

**Contents:** [Build flags](#build-flags) · [Version stamping](#version-stamping) · [PGO](#pgo) · [GoReleaser](#goreleaser) · [Containers](#containers)

## Build flags

```sh
CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o bin/app ./cmd/app
```

- `-trimpath` removes local file-system paths from the binary, so builds from different checkouts match.
- `CGO_ENABLED=0` produces a static binary. Keep cgo only when a C library is required.
- `-buildvcs=false` opts out of VCS stamping, which is on by default in Go 1.24+ when building in a repository.
- Cross-compile with `GOOS=linux GOARCH=arm64`; no other tooling is needed.

## Version stamping

- Since Go 1.24 `go build` records the main module version and the VCS revision, with a `+dirty` suffix when the tree has changes.
- Read it with `debug.ReadBuildInfo()` and fall back to `devel` when the info is `(devel)`.
- Use `-ldflags "-X main.version=..."` only in release builds. Do not hard-code a version in source.
- A container build without `.git` stamps nothing: pass the version as a build argument.

## PGO

- Since Go 1.21 `-pgo=auto` (the default) uses `default.pgo` in the main package directory when present.
- Commit the profile. Collect a 30-second CPU profile from production (`/debug/pprof/profile?seconds=30`); merge several with `go tool pprof -proto a b > merged.pprof`.
- Worth it only for long-running CPU-bound services. Builds get slower and binaries grow slightly. Refresh the profile periodically.

## GoReleaser

- Start the file with `version: 2`. Run `goreleaser check` after every edit; it reports deprecated keys.
- Deprecated keys to avoid: `archives.format` (use `formats`), `snapshot.name_template` (use `version_template`), `brews` (use `homebrew_casks`), `dockers` (use `dockers_v2`).
- Stamp `mod_timestamp: "{{ .CommitTimestamp }}"` and `{{ .CommitDate }}` so a rebuild of the same commit is byte-identical.
- Post-build hooks run for each build target with `{{ .Path }}` set to the absolute binary path. A failing post hook fails the build before any publisher runs (GoReleaser v2.20.6, `internal/pipe/build/build.go`, "post hook failed"). For the vulnerability gate, the hook is `govulncheck -mode binary "{{ .Path }}"`.
- Changelog generation needs the full git history, so the release checkout must not be shallow.
- The main package must declare the `version`, `commit` and `date` variables that `-X` targets.
- Pin the GoReleaser version exactly in every workflow that runs it.

## Containers

- `scratch` works only for a static binary that needs no CA certificates or timezone data in the image.
