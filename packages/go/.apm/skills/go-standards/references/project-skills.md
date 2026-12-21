---
metadata:
  provenance:
    adaptedFrom:
      - url: "https://github.com/spf13/go-skills/blob/383c2f8916313b7f1260a6d15d92a468e4ecc89e/afero/SKILL.md"
        license: MIT
        fidelity: partly-derived
        took: "The MemMapFs-versus-disk differences and the layering table; the Afero caveats below restate them."
      - url: "https://github.com/spf13/go-skills/blob/383c2f8916313b7f1260a6d15d92a468e4ecc89e/cobra-viper/SKILL.md"
        license: MIT
        fidelity: partly-derived
        took: "The Viper binding hierarchy and the AutomaticEnv with Unmarshal gotcha."
      - url: "https://github.com/spf13/go-skills/blob/383c2f8916313b7f1260a6d15d92a468e4ecc89e/go-release/SKILL.md"
        license: MIT
        fidelity: partly-derived
        took: "The breaking-change table and the compatibility check before tagging a published module, with its tool pinned instead of run at @latest."
      - url: "https://github.com/sayeed1999/agent-skills/blob/a16018f963ea77c8e300263564ef2c2957378200/skills/go-ctx-management/SKILL.md"
        license: MIT
        fidelity: inspiration-only
        took: "The scope of a context audit: request deadlines, worker shutdown and cleanup after cancellation."
---

# Project-Specific Upstream Skills

Read this file only when the task matches a trigger below. None of these skills is installed by this package. Suggest one only when its trigger holds, and name its reviewed pin.

**Install in the project that needs it, never in a standard-library script:** `apm install <owner>/<repo>/<path>#<sha>`. A library skill pulls its library into the project, so suggest it only for a direct import or a task that asks for it.

| Skill | Pin | Trigger | Install |
|---|---|---|---|
| afero | `spf13/go-skills/afero` @ `383c2f8916313b7f1260a6d15d92a468e4ecc89e` | The project imports `github.com/spf13/afero`. | `apm install spf13/go-skills/afero#383c2f8916313b7f1260a6d15d92a468e4ecc89e` |
| cobra-viper | `spf13/go-skills/cobra-viper` @ `383c2f8916313b7f1260a6d15d92a468e4ecc89e` | The project imports `github.com/spf13/cobra` or `github.com/spf13/viper`. | `apm install spf13/go-skills/cobra-viper#383c2f8916313b7f1260a6d15d92a468e4ecc89e` |
| go-release | `spf13/go-skills/go-release` @ `383c2f8916313b7f1260a6d15d92a468e4ecc89e` | The task publishes or tags a module whose exported API must stay compatible. | `apm install spf13/go-skills/go-release#383c2f8916313b7f1260a6d15d92a468e4ecc89e` |
| go-ctx-management | `sayeed1999/agent-skills/skills/go-ctx-management` @ `a16018f963ea77c8e300263564ef2c2957378200` | A project-level audit of request deadlines, worker shutdown or cleanup after cancellation. | `apm install sayeed1999/agent-skills/skills/go-ctx-management#a16018f963ea77c8e300263564ef2c2957378200` |

## afero: in-memory is not a disk

Use the in-memory filesystem for logic; prove the filesystem contract on disk.

- `MemMapFs` creates missing parent directories, so a forgotten `MkdirAll` passes. Test directory creation on disk with `afero.NewBasePathFs(afero.NewOsFs(), t.TempDir())`.
- `MemMapFs` does not enforce permission bits. Test permission handling on disk, or with `ReadOnlyFs`.
- `data/x.txt` and `/data/x.txt` are different files. Build every path from one absolute root with `filepath.Join`.
- `afero.NewIOFS` is a weak `fs.FS`. Test `fs.FS` consumers with `fstest.MapFS`.
- For a `--dry-run` that must not write, inject `afero.Fs` in `main` only; nothing below `main` may import `os` for file access.

## cobra-viper: binding and environment

- Bind flags in `PersistentPreRunE` with `v.BindPFlags(cmd.Flags())`, not in `init()`, where two subcommands can bind the same key and the last one wins silently.
- Precedence, highest first: `Set()`, flags, environment variables, config file, defaults.
- `Unmarshal` walks only keys Viper already knows. A value set only through an environment variable is ignored unless each key has `v.SetDefault` or `v.BindEnv`.
- Dots and dashes in keys need `v.SetEnvKeyReplacer(strings.NewReplacer("-", "_", ".", "_"))`.
- Tag config structs for every format they are read from, and use `omitzero` for struct fields.
- Build dates and binary metadata belong to `go-tooling`, not here.

## go-release: compatibility before a tag

- Run an API compatibility check before every tag of a published module. Pin the tool with the `tool` directive (1.24+) and run it with `go tool`; do not run it at `@latest`.
- An application module with no importers has nothing to compare; skip the check there.
- Breaking changes include: an added method on an exported interface, a changed signature (including a new variadic parameter), a changed untyped constant, and a raised `go` directive.
- A major version needs a new module path (`/v2`). Prefer an additive change and a `// Deprecated:` note over a major version.

## go-ctx-management: audit leads, not verdicts

The skill's scanner reports missing deadlines and missing goleak checks, including on a standalone hello-world program. Treat each absence as a lead and verify it in the code before reporting it. The skill is for project-level audits only, not for routine edits.
