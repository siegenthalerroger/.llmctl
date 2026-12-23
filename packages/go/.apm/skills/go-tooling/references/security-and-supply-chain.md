---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/security/vuln/"
      - "https://pkg.go.dev/golang.org/x/vuln/cmd/govulncheck"
      - url: "https://github.com/google/osv-scanner"
        tracking:
          revision: "39c075afd740cfff8a573a85e51547500e22147d"
      - url: "https://github.com/CycloneDX/cyclonedx-gomod"
        tracking:
          revision: "fa31933f854c36405a98e89169fa65333d12b073"
      - "https://goreleaser.com/customization/sbom/"
---

# Security and supply chain

**Contents:** [govulncheck](#govulncheck) · [gosec](#gosec) · [osv-scanner](#osv-scanner) · [SBOM](#sbom) · [Attestations](#attestations)

## govulncheck

- Pin it: `go get -tool golang.org/x/vuln/cmd/govulncheck@v1.11.0` and run `go tool govulncheck ./...`. Do not use `@latest`.
- Source mode (`./...`) reports vulnerabilities whose vulnerable function is reachable from your code. This is the gate on changes.
- Binary mode (`go tool govulncheck -mode binary ./bin/app`) checks the shipped binary. Run it on release artifacts.
- Exit status is non-zero when findings exist in text mode. With `-json`, `-format sarif` or `-format openvex` it exits 0 regardless, so a gate on those formats must read the output.
- The Go vulnerability database has no severity labels by design. Do not invent a severity threshold.
- Run it on a schedule as well as on each change: advisories appear for code that has not changed.

## gosec

- Runs through golangci's `gosec` linter. Exclude `G104` when `errcheck` is on, because both report unchecked errors.
- Findings are high-value: fix them. Suppress only with a named rule and a reason (see the nolint policy in [lint-and-format.md](./lint-and-format.md#nolint-policy)).

## osv-scanner

- `osv-scanner scan source -r .` reads `go.mod` and `go.sum` against the OSV database, which is wider than the Go database.
- Use it as a second opinion on dependency advisories. govulncheck remains the gate for reachable code.

## SBOM

- `cyclonedx-gomod app -json -output bom.json -licenses -main cmd/app .` lists the modules reachable from the application. Use `app` for distributed binaries, `mod` for a library's dependency list.
- GoReleaser `sboms:` runs syft against archives (default spdx-json). Syft must be on PATH. Container images are not covered by that mechanism.
- `go version -m ./bin/app` prints the embedded build info, including module versions and VCS settings.

## Attestations

- Attest the release checksums file with the release platform's provenance tooling, and verify the attestation of a downloaded artifact before using it. The commands depend on the platform.
