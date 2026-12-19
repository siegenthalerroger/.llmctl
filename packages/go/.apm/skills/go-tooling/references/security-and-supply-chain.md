---
metadata:
  provenance:
    authoritativeSpec:
      - "https://go.dev/doc/security/vuln/"
      - "https://pkg.go.dev/golang.org/x/vuln/cmd/govulncheck"
      - "https://github.com/google/osv-scanner"
      - "https://github.com/CycloneDX/cyclonedx-gomod"
      - "https://goreleaser.com/customization/sbom/"
      - "https://goreleaser.com/customization/attestations/"
      - "https://docs.github.com/en/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds"
---

# Security and supply chain

**Contents:** [govulncheck](#govulncheck) · [gosec](#gosec) · [osv-scanner](#osv-scanner) · [SBOM](#sbom) · [Attestations](#attestations) · [Dependency updates](#dependency-updates)

## govulncheck

- Pin it: `go get -tool golang.org/x/vuln/cmd/govulncheck@v1.11.0` and run `go tool govulncheck ./...`. Do not use `@latest` or the `govulncheck-action` default, which installs the latest release.
- Source mode (`./...`) reports vulnerabilities whose vulnerable function is reachable from your code. This is the pull-request gate.
- Binary mode (`govulncheck -mode binary ./bin/app`) checks the shipped binary. Run it on release artifacts.
- Exit status is non-zero when findings exist in text mode. With `-json`, `-format sarif` or `-format openvex` it exits 0 regardless, so a gate on those formats must read the output.
- The Go vulnerability database has no severity labels by design. Do not invent a severity threshold.
- Run a weekly scheduled job as well as on pull requests: advisories appear for code that has not changed.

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

- Grant `id-token: write` and `attestations: write`, then run `actions/attest` with `subject-checksums: ./dist/checksums.txt` after GoReleaser.
- Verify a downloaded artifact with `gh attestation verify --owner OWNER <file>`.
- This page does not cover cosign signing or SLSA generator workflows; they were not verified here.

## Dependency updates

- Dependabot `gomod` and `github-actions` updates with `cooldown.default-days: 7` for version updates. Cooldown does not delay security updates.
- Group minor and patch updates into one pull request per ecosystem.
- Renovate is the choice when `postUpdateOptions: ["gomodTidy"]` or tool-directive handling matters. Dependabot's handling of `tool` lines is not verified.
