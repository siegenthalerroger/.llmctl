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
      - "https://docs.docker.com/reference/dockerfile/"
      - "https://docs.docker.com/reference/cli/docker/container/stop/"
      - "https://kubernetes.io/docs/concepts/workloads/pods/pod-termination/"
      - "https://go.dev/doc/gc-guide"
      - "https://pkg.go.dev/runtime"
    adaptedFrom:
      - url: "https://github.com/spf13/go-skills/tree/main/go-release"
        license: MIT
        fidelity: inspiration-only
        took: "The reproducible-build rule in this file: stamp the commit date, not the build date, into artifacts; and the -trimpath and CGO_ENABLED=0 release flags."
        tracking:
          revision: "050ab39662451d0bba93f9ee01cee163b610e45d"
      - url: "https://github.com/samber/cc-skills-golang/blob/545e9d9aaf00df6a5ac8ff6c7bb3f977a6621bbf/skills/golang-performance/references/runtime.md#L36-L48"
        license: MIT
        fidelity: inspiration-only
        took: "Setting GOMEMLIMIT below a container memory limit; the headroom, the cases where it stays unset and the GOMAXPROCS limit-versus-request detail come from the Go GC guide and runtime docs."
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
- Post-build hooks run for each build target with `{{ .Path }}` set to the absolute binary path. A failing post hook fails the build before any publisher runs (GoReleaser v2.20.6, `internal/pipe/build/build.go`, "post hook failed"). For the vulnerability gate, the hook is `go tool govulncheck -mode binary "{{ .Path }}"`: a hook runs in GoReleaser's working directory unless it sets `dir`, so set `dir` to the module root when `.goreleaser.yaml` is elsewhere. Bare `govulncheck` needs a separate install, which a clean runner lacks and which can differ from the pinned version.
- Changelog generation needs the full git history, so the release checkout must not be shallow.
- The main package must declare the `version`, `commit` and `date` variables that `-X` targets.
- Pin the GoReleaser version exactly in every workflow that runs it.

## Containers

- `scratch` works only for a static binary that needs no CA certificates or timezone data in the image.
- **Use the exec form, `ENTRYPOINT ["/app"]`,** so the Go binary is PID 1 and receives the stop signal. The shell form runs it under `/bin/sh -c`, which does not pass signals on ([Dockerfile reference](https://docs.docker.com/reference/dockerfile/#entrypoint)). A wrapper script ends with `exec /app "$@"`.
- **Finish shutting down inside the platform's grace period.** SIGKILL follows SIGTERM after `terminationGracePeriodSeconds` on Kubernetes (30 s by default, [pod termination](https://kubernetes.io/docs/concepts/workloads/pods/pod-termination/)) and after 10 s for `docker stop` on a Linux container. An entrypoint that supervises a child sets its `WaitDelay` so the child's stop and its own flush end before then ([commands.md](../../go-standards/references/commands.md#child-processes)).
- **Set `GOMEMLIMIT` when the Go program is the only significant process under a container memory limit:** the limit minus 5–10% headroom (`GOMEMLIMIT=460MiB` under 512 MiB). The runtime does not read the cgroup memory limit; its default is no limit.
- **Leave it unset in a CLI, and do not derive it from the container limit when the Go process supervises a child in the same container:** the limit covers only the Go runtime's own memory. Never set it to rescue a program already near its limit; raise the container limit instead ([GC guide](https://go.dev/doc/gc-guide#Suggested_uses)).
- **Leave `GOMAXPROCS` unset when the `go` line is 1.25 or later.** The runtime derives it from the cgroup CPU limit, not the request.
