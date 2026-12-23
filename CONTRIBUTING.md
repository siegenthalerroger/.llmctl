# Contributing

## Packaging Model

`.llmctl` is an APM **monorepo**: one repository that exposes several independently installable, context-scoped sub-packages under `packages/`, plus repo-local dev tooling at the root. This keeps every context loading only what it needs instead of the whole collection.

| Package | Scope | Contents | Typical install |
|---|---|---|---|
| `packages/baseline` | Global baseline | Domain-neutral agents (plan, explore, executor-\*, researcher); troubleshooting/batch/research/mermaid skills; the `meta-steering` + `meta-harness` authoring skills; documentation, troubleshooting + meta instructions; `reflect`, `setup-mcp` + `setup-lsp` prompts; the Mermaid edit-check hook; universal MCP servers | `apm install -g <repo-location>/packages/baseline` |
| `packages/workflow` | Global (code work) | The `code-reviewer` agent; delivery-discipline skills sourced upstream (TDD, git worktrees, merge conflicts, code-review reception, lint pipelines) | `apm install -g <repo-location>/packages/workflow` |
| `packages/ops` | Per-project (ops/infra) | Helm/K8s/OpenTofu skills; helm, k8s + tf instructions; cloud/IaC doc MCP servers | `apm install <repo>/packages/ops` |
| `packages/product` | Per-project (product) | PRD skills; product-manager + ux-expert agents | `apm install <repo>/packages/product` |
| `packages/design` | Per-project (design) | `choosing-design-direction`, `deriving-colour-palettes`, `designing-typography`, `building-presentations` skills; upstream layout/identity/dataviz practice | `apm install <repo>/packages/design` |
| `packages/python` | Per-project (Python) | `python-standards` + `python-scripts` skills; python instructions; upstream `modern-python` project tooling | `apm install <repo>/packages/python` |
| `packages/go` | Per-project (Go) | `go-standards`, `go-tooling` + `go-scripts` skills; go instructions; `go-version-bump` prompt; the gopls language server; upstream `go-concurrency-lifecycle` skill | `apm install <repo>/packages/go` |
| `packages/travel` | Per-project (travel) | `destination-calendar` (scripted holiday/event check), `trip-planning`, `travel-entry-requirements` (scripted Schengen count), `itinerary-authoring` skills; the `plan-trip` prompt; flight / hotel / ferry / stay MCP servers |
| root `.apm/` | Repo-local only | `meta-updater` dispatcher + the `meta-update-repo` / `meta-update-models` / `meta-refresh-steering` / `meta-review-steering`  procedures, the frontmatter-validation and commit-message hooks | Deployed only when developing this repo |

### Rules

- **Each sub-package uses the `.apm/` layout.** A package is `packages/<name>/apm.yml` + `packages/<name>/.apm/{agents,skills,prompts,instructions,hooks}/`. Everything must live under `.apm/`: it is the only layout both `apm install` and `apm pack` read in full. A package with root-level directories deploys only its skills — agents, instructions, prompts and hooks are dropped for every target without a warning — and `apm pack` drops its prompts from the bundle.
- **`name` is the plugin identifier; `displayName` is its title.** `name` is `llmctl-<directory>`, lowercase kebab-case, because every host namespaces the package's skills and agents under it (`llmctl-baseline:troubleshooting`) and Copilot accepts nothing looser. The optional `displayName:` in the package's `apm.yml` is what a plugin UI shows instead. APM ignores that key, so [`llmctl-pack-marketplace`](src/llmctl/pack_marketplace.py) copies it into the bundle's Claude and Codex manifests. Every package also carries `author` as an object (`name` plus the GitHub profile `url`), `homepage` (the marketplace, where the plugin is consumed from), `repository` (this repository, its source), `keywords` and `category`. APM carries those into the Claude manifest itself, and the packer copies them into the Codex one, using `homepage` for `interface.websiteURL`. The marketplace catalogue is generated from the same manifests: each entry takes the package's `name`, `description` and `category`, so `apm.marketplace.yml` holds only the marketplace's own fields. Renaming a package changes its plugin identity: installed copies have to be uninstalled and the new name installed.
- **The root workspace depends on `packages/baseline`, `packages/python` and `packages/workflow`.** Those are the three an agent editing this repo needs in context: `baseline` carries `meta-steering` and `meta-harness`, which every steering file here is written against, plus the prose and research skills the docs get written with; `python` carries the standards `src/llmctl/` is held to; `workflow` carries the delivery skills the editing itself runs on — worktrees, TDD, merge-conflict resolution, receiving code review, lint pipelines — and the `code-reviewer` agent for `src/llmctl/`. Deploying the root [apm.yml](apm.yml) therefore brings all three along beside the repo-local procedures. Nothing else is added — `ops`, `product` and `design` are domain steering for work that does not happen in this repository.
- **Place a new primitive by scope, not by type.** Ask: universal and domain-neutral (baseline, which also owns the authoring guidance), code-specific (workflow), domain-specific (ops/product/design or a new package), or operates on *this repo's own files* (root `.apm/`)? `baseline` loads in *every* context, including ones with no code in them — anything that presumes a codebase belongs in `workflow`.
- **Scope each MCP server to the package whose work needs it.** The universal server (`github`, used in non-code work too) lives in `packages/baseline/apm.yml`, code-specific ones (`context7`) in `packages/workflow/apm.yml`; domain servers live in their domain package (cloud/IaC doc servers in `packages/ops/apm.yml`). A server loads only where its package is installed, so keep global tool surface minimal.
- **Consume upstream content as a pinned `dependencies.apm` entry, never a vendored copy** (see the APM-first rule below). Use the git subdir form to take a single skill out of a larger repo — `owner/repo/path/to/skill#<sha>` — and always pin a commit or tag; an unpinned entry tracks the default branch and drifts. A Claude-format plugin (a repository with `.claude-plugin/plugin.json`) takes the object form instead — `git: owner/repo`, `ref: <sha>`, `skills: ["*"]` — because APM otherwise installs it whole as a native plugin, which `apm pack` leaves out of the bundle ([#95](https://github.com/siegenthalerroger/.llmctl/issues/95) has the audit caveat). Scope the dependency to the package whose work needs it, exactly like MCP servers, and record in a comment why that upstream was chosen and what was deliberately left behind. Bump through the `meta-update-repo` skill, which runs that loop per package, reads the diff of everything that moved before it is committed, and keeps `apm.yml` and `apm.lock.yaml` in one commit. **Every pin is a full commit SHA and every package commits its `apm.lock.yaml`** — see [Lockfiles](#lockfiles).
- **The marketplace is a separate repository.** Manifests and packed plugin bundles live in [`.llmctl-marketplace`](https://github.com/siegenthalerroger/.llmctl-marketplace), not here. A plugin host (claude.ai Cowork, Claude Desktop/Code) clones the marketplace repo and reads each `packages[].source` path *as committed* — it never runs `apm install` — so any package carrying APM dependencies has to be published as a bundle with those skills already vendored into it. Keeping that generated output out of this repo is the point of the split; `apm pack` also refuses to write a manifest across a `..` boundary, which rules out generating it here.
- **The marketplace repository holds nothing that is authored there.** Its `README.md`, `LICENSE`, `.gitignore` and `apm.yml` all have a source in this workspace — `README.marketplace.md`, `LICENSE.marketplace`, `.gitignore.marketplace`, `apm.marketplace.yml` — and [`llmctl-pack-marketplace`](src/llmctl/pack_marketplace.py) writes them out beside the bundles it packs, adding one catalogue entry per package with its `source` and `version`. Anything else it finds in that tree is **deleted**, so "everything there is generated" is enforced rather than asserted. Edit the sources here and regenerate; never edit the marketplace. Three more files are written from what was packed, never from the workspace: `CATALOG.md` and `llms.txt` ([pack/catalog.py](src/llmctl/pack/catalog.py)) list every component of every bundle and mark a harness only where the bundle carries the copy that harness reads, and `CHANGELOG.md` comes from the release tags (see [Commit Convention](#commit-convention)).
- **A release publishes; it does not commit here.** [`llmctl-release`](src/llmctl/release.py) (or `apm run release`, which previews) derives each package's calendar version, packs from a scratch export of the whole `HEAD` tree (every input the pack and the plan read comes from that commit, so an uncommitted edit changes nothing), commits and pushes the marketplace, and records the version as an annotated `<name>@<version>` tag plus the GitHub release beside it. Both roots are explicit flags with no defaults — `--repo` for the workspace being released and `--marketplace` for the repo it publishes into — because a derived marketplace path would silently publish into the wrong repo; [apm.yml](apm.yml) supplies them. **Packages version independently** (`per_package`); see [Releasing](#releasing).
- **Content that cannot be public lives in a separate workspace, never in `packages/` here.** This repo and its marketplace are public. A private package gets its own private source repo and its own private marketplace, laid out identically but holding none of this tooling — it runs this repo's commands from git and shares nothing else. `LICENSES/` and `dependency-licenses.yml` are read from the workspace being released, so a private repo carries its own copies rather than resolving against this one. See [Releasing another workspace](#releasing-another-workspace).
- **Each bundle carries a copy per harness; Pi reads the marketplace root.** Beside APM's Claude layout, the packer ([`harness/layout`](src/llmctl/harness/layout.py)) writes into every bundle each agent rendered for Copilot CLI by [`agents/render`](src/llmctl/agents/render.py), and each agent as a Codex role file, and writes a Pi package at the marketplace root, with one generated extension per bundle for its always-on instructions, MCP servers and hooks ([`harness/pi`](src/llmctl/harness/pi.py)). That is how an agent's model, effort and tool restriction work beyond Claude without a marketplace per harness. The root Agent Plugins `plugin.json` is the exception: it is not written while `ROOT_AGENT_PLUGIN_MANIFEST` in [`harness/layout`](src/llmctl/harness/layout.py) is off, because APM 1.0 refuses a package that has one unless `copilot` is among the consumer's targets and never reads `.claude-plugin/` beside it; upstream has the precedence [open](https://github.com/microsoft/apm/issues/3094#issuecomment-7060102519), and Copilot CLI and Codex fall back to the other manifests meanwhile. Which harness reads which file, and the authoring rules that follow from it, are in [meta-steering's bundle renderings](packages/baseline/.apm/skills/meta-steering/references/frontmatter-deploy.md#bundle-renderings).
- **The plugin path is reduced-fidelity; `apm install` remains the full deploy.** What a marketplace consumer actually receives, per primitive, is in [meta-harness](packages/baseline/.apm/skills/meta-harness/SKILL.md#6-this-repositorys-conventions). `apm install` copies a source file verbatim, so it carries no per-harness rendering.

### Package dependencies

A plugin is installed on its own, so steering that names a skill or agent from another package works only where that package is installed too. The `references` gate ([gates/references.py](src/llmctl/gates/references.py)) holds every package to what it carries itself, the upstream skills and agents its lockfile deploys, and what the plugins in its `pluginDependencies:` carry. A reference is a backticked name followed by "skill" or "agent", an agent's display name followed by "agent", or a link into `skills/<name>/` or `agents/<name>.agent.md`; a name no workspace package owns is not checked.

For each edge, decide:

- **Declare it** when the package is built on the other one: add the plugin name to `pluginDependencies:` in the package's `apm.yml`. APM ignores the key; the packer writes it into the Claude manifest's `dependencies`, so Claude Code installs the dependency with the plugin and refuses to disable it while the plugin needs it. No other harness has a dependency field, so README.marketplace.md states the requirement for them. Bare names only: a version range resolves against `<name>--v<version>` tags, and releases here are tagged `<name>@<version>`. A plugin in another marketplace (`name@marketplace`) is refused by the gate and the packer until APM can emit the allowlist Claude Code needs for it ([#102](https://github.com/siegenthalerroger/.llmctl/issues/102)).
- **Make it soft** when the text works without the other package: say what to do when it is missing ("if it is available; otherwise …") and list the name under `metadata.softReferences` in the file's frontmatter. A skill's own list covers its `references/` pages.

`baseline` loads in every context and depends on nothing; its references to domain packages are soft. `travel` depends on `baseline`.

### Deterministic checks

The owner's decision of 2026-12-23 on [#142](https://github.com/siegenthalerroger/.llmctl/issues/142): language packages ship no deterministic checks as agent hooks, and `packages/python`'s `ruff-format` hook is removed. Nothing generic is provided: it is a project-level concern, and a project that wants it adds it.

The comparison behind it. Each agent hook compared below runs on PostToolUse, after the edit has happened, so it reports what it finds and cannot prevent the edit. Sources: [Exit Code Semantics](packages/baseline/.apm/skills/meta-harness/references/hooks.md#exit-code-semantics), [Timeout and failure](packages/baseline/.apm/skills/meta-harness/references/hooks.md#timeout-and-failure), [Codex trust](packages/baseline/.apm/skills/meta-harness/references/hooks.md#codex-trust-and-decisions), [Pi](packages/baseline/.apm/skills/meta-harness/references/hooks.md#pi-through-the-marketplace-extension) and [pi_extension.ts](src/llmctl/pi_extension.ts).

| Option | When the check runs | Who it covers | How it fails | What installing it costs |
| --- | --- | --- | --- | --- |
| Claude Code, agent hook | PostToolUse, after the edit tool has run | The assistant's edits through Claude's edit tools; not human edits or other tools | A crash or timeout does not stop the work; leave `onFailure` off a checker | Plugin install; `python3` on PATH, plus Node.js for `mermaid-check` |
| Codex, agent hook | PostToolUse, after `apply_patch` | Edits made through `apply_patch` | A finding (exit 2, or `decision: block`) becomes feedback that replaces the tool result; any other failure marks the run failed and the run continues (`onFailure` defaults to `continue`) | Plugin install; `python3` on PATH, plus Node.js for `mermaid-check`; trust in `/hooks` for the exact definition, asked again after a plugin update that changes any file |
| Copilot CLI, agent hook | PostToolUse, if one of two unobserved routes delivers it: a Claude-target install's `.claude/settings.json`, or the plugin's `com.github.copilot/hooks/hooks.json` (see the Copilot note under [Hooks](#hooks-hookjson)) | None observed | Not delivered by the `.github/hooks` group that `apm install` writes: APM skips it with a warning, so a check that does not arrive does not run; if a route delivers it, timeouts fail open for every event | Install through one of the two routes; a hook deployed to both the `claude` and `copilot` targets can run twice |
| Pi, agent hook | PostToolUse on a successful call; findings are added to the tool result | Calls Pi makes with its edit and write tools; a foreground sub-agent gets no hooks, a background one does | A crash or timeout is only a warning in the session; the result is returned unchanged | Install the marketplace package; no hook configuration; `python3` on PATH, plus Node.js for `mermaid-check` |
| Git hook (pre-commit, lefthook or prek), project | Before each commit | Every commit made in a clone that installed it, by any editor, human or agent | A failing check stops the commit; [`git commit --no-verify`](https://git-scm.com/docs/git-commit) bypasses it | A config file in the project; one install command per clone; the tool on each developer's PATH |

## Content Strategy: APM-First

APM is the primary mechanism for consuming upstream content. Prefer declaring upstream packages in `apm.yml` and installing them into the git-ignored `apm_modules/` directory. Only create local copies when upstream content cannot be managed by APM.

| Category | When to use | Provenance field | Storage / update |
|---|---:|---|---|
| APM dependency (default) | Upstream package available as APM | none required (declare in `apm.yml`) | Installed to `apm_modules/` (git-ignored). Added and bumped through `meta-update-repo` |
| Adapted / synthesised (local) | Any local copy of upstream material, from a light borrowing to a near-verbatim carry-over — only if APM cannot manage it | `metadata.provenance.adaptedFrom`, or an object entry under `authoritativeSpec` when the source is also binding | Tracked by `meta-update-repo` for drift detection (`meta-refresh-steering` for the authoring guidance's own binding sources); file lives in repo |

### APM dependency (default)

- Default for any content available from an APM-compatible upstream source.
- To add one, follow the `meta-update-repo` skill's new-dependency phase: it pins a full SHA, writes the package's `apm.lock.yaml`, reads the whole upstream content before it is kept, and records its licence. `apm install -g` is not the way in: it writes `~/.apm/`, never the package's lockfile.
- Installed into `apm_modules/` (git-ignored). No `metadata.provenance` tracking is required for pure APM dependencies.
- Do NOT vendor upstream content by copying files into this repository.

### Adapted / synthesised (local)

- Use whenever anything at all was taken from an upstream file that APM cannot manage — whether the local file restructures the material for local conventions, synthesises several sources, or carries most of one upstream across near-verbatim.
- Add `metadata.provenance.adaptedFrom` listing upstream sources, and set each entry's `fidelity` to say how much was taken plus its `license` wherever that fidelity copies expression. These files are tracked by `meta-update-repo` for drift and merge-review workflows.
- A source the file must conform to (a format specification, technical contract, operational requirement or organizational standard) is *binding*, and belongs under `authoritativeSpec` even when text was copied from it: copying is recorded by the same object-entry fields, never by a second entry under `adaptedFrom`.
- A copy is declared by the file that holds it. A `references/*.md` page declares its own upstream, and `SKILL.md` does not stand in for it; a script or asset, which cannot carry frontmatter, is attributed in the owning `SKILL.md` with `took` naming its path.
- Before adding one, verify the upstream isn't available as an APM package.
- Run `apm run check` afterwards. Its `licences` gate is the only thing that catches a provenance block that parses to nothing or that sits outside `metadata.provenance` — a file that stops being tracked looks exactly like one with nothing to track. Its `provenance` gate checks each source's `tracking` against its provider's rules.

Local-only skills (not available upstream) remain directly in this repository.

## Authoring Customization Files

The authoring rules live in two skills, and nowhere else. Load the one that owns the file before editing it:

- [`meta-steering`](packages/baseline/.apm/skills/meta-steering/SKILL.md): skills, agents, instructions, prompts. It covers frontmatter per harness, which keys survive APM's deploy to each target ([frontmatter-deploy.md](packages/baseline/.apm/skills/meta-steering/references/frontmatter-deploy.md)), description shape and budgets, and provenance fields.
- [`meta-harness`](packages/baseline/.apm/skills/meta-harness/SKILL.md): hooks, MCP servers, plugin bundles.

This file keeps only what is specific to working in this repository.

### Hooks (`*.hook.json`)

Hook authoring, including the `*.hook.json` naming convention, is in [meta-harness](packages/baseline/.apm/skills/meta-harness/references/hooks.md). Two repository facts stay here:

- **Do not commit machine-generated hook wiring.** APM deploys hooks into each target's native location — `.claude/settings.json` and `.claude/apm-hooks.json` at project scope, `~/.claude/settings.json` at user scope, and the `.codex/` and `.agents/` equivalents. All of it is output, so `.claude/`, `.codex/` and `.agents/` are git-ignored in full and a clone gets its own by running `apm install`. The consequence: this repository's own frontmatter hook is not wired until that first install.
- APM cannot yet deploy into the `settings.local.json` variant, so there is no committed `settings.json` to hold shared project settings alongside the generated wiring. [#91](https://github.com/siegenthalerroger/.llmctl/issues/91) tracks the upstream issue.
- **Copilot CLI gets no matcher-scoped hook through `apm install`.** An accepted gap, decided 2026-12-14; the matchers stay. APM 0.40.3 skips, with a warning, every hook group that carries a `matcher` for the `copilot` target, because Copilot hook entries take none, so `.github/hooks/<pkg>-*.json` comes out empty for `mermaid-check` and the repository's `commit-message-guard` (0.40.1 still wrote the nested shape, matcher included). Dropping the matchers would reach Copilot, since each script already filters by tool name, but it was rejected: every tool call on every harness would then start a Python interpreter, and Copilot could run each hook twice, because it also reads `.claude/settings.json`. Copilot can still reach the hooks two ways, neither observed: through a Claude-target install's `.claude/settings.json` (PascalCase events "apply Claude's matcher semantics"; which payload shape it sends there is not established), and through a plugin's `com.github.copilot/hooks/hooks.json`, which keeps the matcher ([#98](https://github.com/siegenthalerroger/.llmctl/issues/98)). **Re-test on each APM or Copilot CLI bump:** `apm install` with `targets: [claude, codex, copilot]` in a scratch project that depends on `packages/baseline`, then check whether `.github/hooks/baseline-mermaid-check.hook.json` holds the hook; and, in a live Copilot session, whether editing a Markdown file with a broken diagram reports it, and which payload the hook receives.

## Repository Frontmatter Provenance Convention

`metadata.provenance.adaptedFrom` and `metadata.provenance.authoritativeSpec` are a convention of this repository, not a universal standard. They are defined once, in two halves:

- **What to write** (where the block lives, which key a source belongs under, the three forms, what `fidelity`, `license`, `took` and `tracking` mean, when a pin may move, what `took` may and may not close in a drift review, and where reference pages and companion files declare theirs): [meta-steering's provenance reference](packages/baseline/.apm/skills/meta-steering/references/provenance.md).
- **How the tooling reads it** (which files are audited, reference pages included; both audit modes and what each recommends; supported URL forms; type inference and provider rules; every status; what the parser reports instead of reading, and how an entry silently drops out of the audit): [source-url-reference.md](.apm/skills/meta-update-repo/references/source-url-reference.md).

[`llmctl-check-licenses`](src/llmctl/check_licenses.py) enforces the licence half; see [Licensing](#licensing). [`llmctl-check-provenance`](src/llmctl/check_provenance.py) enforces the tracking rules, and [`llmctl-accept-source`](src/llmctl/accept_source.py) records a reviewed revision.

## Model Profile Convention (`metadata.modelProfile`)

A file whose type supports the top-level `model` frontmatter field may declare `metadata.modelProfile` instead of hard-coding a model. The [`meta-update-models`](.apm/skills/meta-update-models/SKILL.md) skill resolves it into `model`, `effort`, `reasoning-effort` and `metadata.models`. It owns their meanings and maps, so change them there. The schema table for authors is in [agent-frontmatter.md](packages/baseline/.apm/skills/meta-steering/references/agent-frontmatter.md); which harness copy each field reaches is the source-key table in [bundle renderings](packages/baseline/.apm/skills/meta-steering/references/frontmatter-deploy.md#bundle-renderings).

## Upstream Update Tooling

Four maintenance procedures, run separately and never as a pipeline — dependencies, pins, the APM CLI and adapted files; model selections; the authoring guidance; the steering files against it. The [`meta-updater`](.apm/agents/meta-updater.agent.md) agent routes a request to the one that owns it; each command and its caveats live in that procedure's skill.

## Licensing

`.llmctl` is licensed under a split, because it is two different kinds of thing — see [LICENSE](LICENSE) for the authoritative statement:

| What | Licence |
| --- | --- |
| Every `*.md` file — skills, agents, prompts, instructions, `references/`, repo docs | **CC-BY-SA-4.0** |
| Everything else — `src/`, hooks, `*.py`, `*.ps1`, `*.json`, `*.yml` | **MIT** |

Three rules follow from that. The `licences` gate ([`llmctl-check-licenses`](src/llmctl/check_licenses.py)) enforces the second, except for scripts and assets, and the `pack` gate enforces the third:

- **The content half is copyleft.** Adapting a `*.md` file from here means releasing your adaptation under CC-BY-SA-4.0 too. That is deliberate.
- **A file's provenance decides its licence, file by file.** A reference page is judged on its own declaration and a file with none carries no upstream obligation, so `SKILL.md` never covers its references; a script or asset takes the path default (MIT) and is attributed through its owning `SKILL.md`, so only upstreams MIT can carry may be recorded for one (the gate judges that entry against the `SKILL.md`'s licence, so it cannot catch a violation). Where `metadata.provenance` records an obligation-bearing `fidelity`, the upstream's `license` constrains what the local file may be licensed under: MIT upstream permits either default; CC-BY-SA-4.0 upstream forces CC-BY-SA-4.0; Apache-2.0 and GPL-3.0 upstreams force their own licence and need a per-file override; `NONE`, `Proprietary` and `NOASSERTION` grant nothing, so such an upstream is usable only at `inspiration-only` or `structural-echo`. Declare an override with a **top-level `license:` field** in the file's frontmatter — that always wins over the table above.
- **Attribution is generated, never hand-written.** `THIRD-PARTY-NOTICES.md` in the marketplace repo is produced by [`llmctl-gen-notices`](src/llmctl/gen_notices.py) from provenance metadata plus each bundle's `apm.lock.yaml`. Sources whose terms attach land under *Notices*; everything else, including `inspiration-only` sources and upstreams with no licence at all, is still credited under *Acknowledgements*.

`CC-BY-NC-4.0` is recognised inbound with **no permitted outbound**. Its NonCommercial term is one neither default can carry — CC-BY-SA-4.0's ShareAlike requires the adaptation permit commercial use, and MIT cannot express the restriction at all — so such an upstream is usable only at a fidelity that attaches nothing. Take the shape, never the prose; `partly-derived` or above fails the `licences` gate by design rather than silently relicensing.

Adding a dependency or an adaptation from a **new** upstream means recording its licence and copyright `holder` in [dependency-licenses.yml](dependency-licenses.yml). The entry's `license:` field is enough only for a source whose terms do not attach: the notices take the copyright line from the map, and the `pack` gate fails on an obligation-bearing upstream that has none. Run `apm run check` before opening a pull request.

## Tracking Work

Work is tracked in [GitHub issues](https://github.com/siegenthalerroger/.llmctl/issues), not in a file, so parallel pull requests have no shared backlog to conflict on. This is a convention of this repository and its private workspace; no package carries it.

Type and priority are an issue's own type and `Priority` field; the other axes are labels.

| Axis | Values | Meaning |
| --- | --- | --- |
| Type | `Epic` | A goal met only when its sub-issues land. Never worked directly; it closes with its last sub-issue |
| | `Feature`, `Task`, `Bug` | One piece of work that closes with one pull request, one decision or one upstream event |
| Size | `small` | A fix, improvement or probe that fits one pull request and needs no plan |
| Readiness | `ready` | An agent can take it unattended |
| | `needs-plan` | Design it with the owner first |
| | `needs-decision` | The owner chooses before work starts |
| | `needs-owner` | Needs the owner's hands: a logged-in product session, or an issue filed on another repository |
| | `blocked` | Waits on another issue here, or on an upstream when it also carries `upstream` |
| Priority (issue field) | `High`, `Medium`, `Low` | `Urgent` is kept for bugs |
| Area | a package name, or `tooling`, `ci`, `docs`, `meta`, `repo` | The [commit scopes](#commit-convention) |

- **One issue is one thing that closes on its own.** Items that only ship together share an issue; steps that are meaningless without the previous one are a checklist in one issue; unrelated items that share a theme get no parent, only a label.
- **An issue is a prompt.** It states the context, the acceptance criteria and what it is blocked by, with links to the files rather than copies of them. The [task template](.github/ISSUE_TEMPLATE/task.yml) asks for those.
- **A pull request closes its issue** with `Closes #N` in the body. Work found along the way becomes a new issue, never an edit to a shared file.
- **Knowledge stays in the repository.** An issue says what to do; a finding an agent needs while working goes into the reference page or the section of this file it belongs to, in the pull request that closes the issue.
- **Only `ready` issues are taken unattended**, `small` ones first. Size and readiness are separate: a `small` issue waiting on an upstream is `small` and `blocked`.

### Declined proposals

Declined in the 2026-12-14 review, and not re-proposed without new evidence: splitting `ops`; routing to `humanizer` (a skill may be manual-only); new workflow skills for verification, debugging, requesting review, handoff, finishing a branch, release notes and security review; skills or loaders for GitHub Actions, shell, Docker, YAML and Typst; the remaining per-package additions (ADRs, session handoff, Python testing, GitOps, web accessibility, travel budget, further prompts and agents); a per-project learning store; a single harness capability table driving code and docs; a pre-release channel and rollback; pinning the private workspace's tooling to a ref; a canary job on APM-latest (two monthly scheduled Claude tasks, the full `meta-update-repo` and `meta-refresh-steering`, each ending in a draft pull request, took its place); running the gates once instead of twice; softening the packer's hard error on an MCP header secret (a loud failure is accepted, to be handled if APM stops stripping headers).

## Commit Convention

Commits are **conventional**:

```text
<type>(<scope>): <description>
```

- `type` — `feat` `fix` `docs` `refactor` `chore` `test` `build` `ci`. Append `!` before the colon for a breaking change (`refactor(baseline)!: …`).
- `scope` — optional. For a change under `packages/`, the package directory: `baseline`, `design`, `ops`, `product`, `python`, `travel`, `workflow`. Outside it, the area the paths belong to: `tooling` (`src/`, `tests/`, `pyproject.toml`, `uv.lock`), `ci` (`.github/`), `meta` (the root `.apm/`), `docs` (a root `*.md`), `repo` (root config — `apm.yml`, `apm.lock.yaml`, `.gitignore`, `dependency-licenses.yml` — plus `LICENSE*`, `LICENSES/` and the `*.marketplace.*` sources). The mapping is [core/commits.py](src/llmctl/core/commits.py)'s `AREAS`.

**The type sizes nothing.** Versions are calendar-derived, so `feat` and `fix` no longer mean "minor" and "patch"; they decide which heading a commit lands under in the generated release notes, and nothing else. That is worth keeping, so the convention is now *enforced* rather than merely read: the `commits` gate refuses a subject outside the type list, and refuses a scope that names nothing the commit touched.

**Which package a commit releases is decided by the paths it touched, not by the scope.** Paths are what actually changed and cannot be mistyped. A scope is optional; when present it has to name a package or an area from the list above that the commit actually touched.

The gate lints a range, not all of history: CI passes the pull request's base (and its title), and a run with no range reports the gate skipped rather than inventing one. Locally: `uv run llmctl-check --repo . --since origin/main`.

**Prose for the release notes goes in the pull request body**, under a `## Release notes` heading. The release copies that section, and only that section, into the GitHub release of every package the pull request touched; ordinary review discussion in the same body stays out. The same notes are recorded in the release tag's annotation, and the marketplace's generated `CHANGELOG.md` is rebuilt from those annotations on every pack, the newest releases of each package first ([releases/changelog.py](src/llmctl/releases/changelog.py)). That is the only place a consumer of the marketplace, or of a private workspace that cannot publish release pages, sees them. Tags cut before notes were recorded get theirs rebuilt from the commits. The Pi package's `pi/CHANGELOG.md` is the same notes read the other way: one `## <version>` section per version of the Pi package (its `version` is the newest any plugin has reached), each listing the plugin releases made while the package was at that version, so Pi's `changelogPath` matches its headings against `package.json`'s `version`.

## Releasing

Versions are **calendar-derived**: `YYYY.M.N`, where `N` counts that package's releases within the UTC month, from 1. `llmctl-baseline@2026.9.1`, then `2026.9.2`. No zero padding, so the string stays semver-shaped for the hosts that parse it as one.

There is no API to break here and no consumer who can act on "minor" versus "patch"; what a reader of a steering package wants to know is how old it is. The commit types are still enforced, but they group the release notes rather than sizing a number.

Packages version **independently** (`marketplace.versioning.strategy: per_package`). A change to `ops` releases `ops` only, so a version always means something in that package's bundle changed. The one change that reaches across packages is the MCP server list: adding or removing a server in any package also releases every package with a restricted agent, because that agent's Copilot and Codex copies name servers from every package. Moving a server to another package does the same, since the Claude copy names a server by the plugin that bundles it, and so does renaming the marketplace (`name` in `apm.marketplace.yml`), because a Codex role files each server's policy under the `<package>@<marketplace>` plugin ID. Its release notes name the change.

The other is the packer's own output. Everything the packer writes into a bundle beside the package's content — the per-harness manifests and copies — has a layout number, `LAYOUT` in [harness/layout.py](src/llmctl/harness/layout.py), and every release tag records the one it was packed with (`Packer-Layout:` in its annotation; a tag without one counts as layout 0). Raise `LAYOUT` in the commit that changes that shape. Every package whose last tag records an older layout is then released at a new version, with notes saying it was re-packed and its content did not change, followed by the steps `LAYOUT_NOTES` gives for the layouts it moved through. A user-facing migration belongs in that table and in the marketplace README, not only in the commit. A plugin host such as Claude Code keeps an installed plugin on its version until the version string moves, so re-packing at the same version would never reach existing installs.

### A release writes nothing to this repository

`packages/*/apm.yml` carries `version: 0.0.0`, a placeholder. The real version is stamped into a scratch export at pack time, and the record of it is the annotated `<name>@<version>` tag plus the GitHub release beside it.

That is what lets a release run on a push to protected `main` with no pull request, no bypass and no second CI cycle — pushing a tag is not pushing a branch.

The tag and the release page are two writes, so they can end up out of step: the tag pushes, then the release is created against the commit the tag points at. Re-running finishes the job rather than reporting nothing to do — `ensure_releases` asks for each package's newest tag and creates only what is missing, so a release that landed half-way heals on the next run without re-packing anything.

What a failed page does to the run depends on the status, because the two kinds say different things:

- **403** — this token may not create releases here, and no re-run changes that. The run says so and carries on green: the tags and bundles it published are the whole release it is allowed to make, and failing every future run over a permission that is not the tooling's to grant would leave the workspace permanently red with nothing to fix. `.llmctl-private` is in exactly this state, holding `Contents: write` and still refused `POST /releases`.
- **anything else** — the request was wrong, which *is* the tooling's. The run fails and names every tag still missing a page. This is not hypothetical: a 422 hid here for a whole release, a tag name sent where a commitish belongs, because a failed page only ever warned.

The marketplace is the opposite case: it is generated output, entirely, so it is committed and pushed directly. Protecting it would gate a robot against itself.

The workspace tags and the marketplace push are two writes as well, and the next run finishes a release that died between them (or before the workspace push), whether or not it has anything new to release: each package's newest tag that the marketplace's origin does not carry gets its bundle packed if the marketplace lacks it, is tagged in the marketplace, and both halves are pushed again, workspace first. A tag origin lacks still counts as published while the checked-out marketplace holds its bundle and has no such tag, which is what a release cut before the marketplace was tagged looks like. A fully released state packs and pushes nothing, and a run that cannot list the marketplace origin's tags fails before it pushes anything.

```bash
apm run check       # every gate, over this workspace alone
apm run versions    # what each package's next version would be, and why
apm run release     # what a release would publish, and its notes. Writes nothing
```

The real release runs in CI, on a push to `main`. To rehearse the whole thing locally against a throwaway clone of the marketplace:

```bash
uv run llmctl-release --repo . --marketplace ../scratch-marketplace --no-push
```

A layout change ignores `--package`: every package whose last tag records an older layout is released with the named ones, so no bundle is left at an old layout with an unchanged version. `--package NAME --force` re-releases a package with no commits; `--package NAME --version 2026.9.7` releases it at an exact version, which must be unused and must sort above its last tag — the highest tag is the baseline, so a lower one would be invisible to the next run.

**Tags are the baseline, and the clone has to have them.** Versions are derived from *local* tags, so a clone fetched without them measures from nothing: every package reads its entire history. Shallow clones and `--no-tags` fetches both land there — which is why the plan runs `git fetch --tags` first. Run releases from a full clone as well; `git log` on a shallow one cannot see past the fetch depth.

The tags created are annotated, because the marketplace is pushed with `--follow-tags`, which carries annotated tags only. Mixing them with the lightweight tags already on the remotes is harmless: `--sort=-v:refname` and `<tag>..HEAD` treat them alike, and version sort puts `2026.9.1` above `0.4.0` without a special case.

A repo that has **never** been released has no baseline for a package with no commits to release. Seed one by hand, once:

```bash
git tag -a llmctl-personal@2026.9.1 -m "llmctl-personal 2026.9.1" <commit>
git push origin --tags
```

### Lockfiles

Every package commits `apm.lock.yaml`, and it is the record of which upstream commit each pinned dependency resolved to. Packing installs from it and refuses to continue if installing moves any of those commits, so a bundle cannot ship something nobody reviewed.

**`apm install --frozen` is not what enforces that**, and this is the one place that fact is written down. A frozen install refuses a moved pin, but it also refuses a lockfile that is out of sync with what the running APM would record, which one written by an older APM can be until `meta-update-repo` refreshes it. And a plain `apm install` turns frozen by itself whenever `CI` is set and a lockfile exists. So packing and the workflows' deploy step pass `--no-frozen` explicitly, and packing compares the resolved commits before and after. The `lockfiles` gate compares manifest against lockfile directly, offline, and refuses any pin that is not a full commit SHA. `apm audit --ci` checks the same thing where a package is already installed, and the pack gate runs it over each scratch export.

New lockfiles carry no `generated_at`, so two independent runs produce the same bytes. Deleting that line from an older one is permanent; APM does not add it back.

A lockfile moves only through the `meta-update-repo` skill — `apm run update` for a bump, its new-dependency phase for an addition — and always in the same commit as the `apm.yml` pin it belongs to. Never hand-edit one.

### Releasing another workspace

Nothing in this tooling is specific to this repo. A private sibling laid out the same way — its own `packages/`, `LICENSE`, `LICENSES/`, `dependency-licenses.yml` and `*.marketplace.*` sources, none of this code — runs the same commands straight from this repository's git, with the flags pointed at itself:

```bash
uvx --from git+https://github.com/siegenthalerroger/.llmctl@main llmctl-release --repo . --marketplace ../<its-marketplace>
```

`uvx` builds the project at that ref and runs the command, so nothing is cloned or installed by hand; the private workspace's `apm.yml` carries that one-liner for every command, and its workflows hand the same requirement to this repository's composite actions. Nothing is shared but the code. Licence texts, dependency records and marketplace sources are read from the workspace only, so a private repo's upstreams never resolve against this one's.

## Continuous Integration

GitHub Actions runs the same entry points a contributor runs. The tooling is a locked uv project, so here every step is `uv run --locked` and nothing is installed first; the private workspace runs the same commands through `uvx --from` a git ref.

| Workflow | Trigger | What it runs | Locally |
| --- | --- | --- | --- |
| [checks.yml](.github/workflows/checks.yml) | pull request, manual | every gate | `apm run check` |
| [release.yml](.github/workflows/release.yml) | push to `main`, manual | every gate, then the release | `apm run release` (previews) |

**There is one gate set, and it lives in [check.py](src/llmctl/check.py).** The marketplace-shaped gates pack into a scratch directory and validate that, so one checkout runs everything — the tooling's own lint, frontmatter conventions, cross-package references, the always-on hook's file list, the commit convention, licence obligations, provenance declarations against their providers' rules, lockfiles against their pins, and a full pack that every bundle must survive.

The `tooling` gate is `uv lock --check`, `ruff format --check`, `ruff check`, `ty check` and the unit tests under `tests/`, in that order. Ruff covers `src/` and `tests/`; `ty` covers `src/`. Both linters read their configuration out of `pyproject.toml`, and `uv.lock` only exists beside it, so the gate skips with its reason stated in a workspace running the tooling from git — there is nothing there to lint, and linting an installed copy against default rules it was never written for would report noise rather than findings.

The `links` gate ([check_links.py](src/llmctl/check_links.py)) fails on a relative Markdown link in the repository's own `*.md` files whose target does not exist, or whose `#fragment` names no heading in a Markdown target (GitHub's slugs, or an explicit `<a id>`). Links in code, URLs and absolute paths are skipped, and so are `README.marketplace.md` and the snapshots under `tests/golden/`, whose links resolve at the marketplace root. A link that works here but breaks once a prompt or agent is deployed is a different rule, in the `frontmatter` gate.

A push to `main` runs those same gates inside `release.yml`, immediately before publishing what they passed on, so `checks.yml` does not duplicate it.

A gate declares what it needs, and the runner decides what a missing need means: no `--since` skips the commit gate and says so, a missing `claude` CLI skips `claude plugin validate --strict` and says so (the [setup action](.github/actions/setup/action.yml) installs the one pinned as its `claude-code-version` default, which needs no login), a Node older than 22.6 skips the Pi delivery check (each plugin's generated extension and its SessionStart hooks must put every always-on text into a Pi session exactly once) and says so, a missing `apm` fails the pack gate outright. Each bundle's Agent Plugins `plugin.json` and `mcp.json` are checked offline, with no tool to skip, against the schemas vendored under [src/llmctl/schemas/](src/llmctl/schemas/agent-plugins-1.0.0) ([bundle/schema.py](src/llmctl/bundle/schema.py)). Skipped is never silent and never green-by-omission.

Both workflows here, and the private workspace's two, are thin: the shared steps live in composite actions under [.github/actions/](.github/actions/), referenced by path here and as `siegenthalerroger/.llmctl/.github/actions/<name>@main` from the private workspace. This repository is public, so that needs no checkout there and no cross-repository Actions permission.

The private workspace holds none of this code. Its workflows pass the actions a `tooling` requirement — `git+https://github.com/siegenthalerroger/.llmctl@main` — which they hand to `uvx --from`, exactly as its `apm.yml` does locally. No checkout, no secret and no pinned ref: the default branch is what runs, there as here.

**One APM version, pinned in one place.** What a bundle contains depends on the packer that made it, so the gates have to pass on the version that will pack it: the pin is the `apm-version` default in [.github/actions/setup](.github/actions/setup/action.yml), and every workflow in both workspaces inherits it. Moving it is a commit, and the gates on that commit are the proof — not a scheduled run against whatever was newest that morning. The `meta-update-repo` skill's APM CLI phase is the procedure: release notes, gates, the frontmatter deploy probe, and every recorded workaround re-tested.

**The marketplace repositories have no CI at all.** There is nothing left there to check: every file in them is regenerated from this repository on every release, and anything else is deleted.

### Secrets

- **`MARKETPLACE_TOKEN`** — `contents: write` on the marketplace repo. Set on this repo and on the private workspace. A release regenerates and pushes the marketplace, so even a dry run has to read it.

The release needs no token of its own beyond the workflow's: it pushes tags and creates releases, both of which `contents: write` on `GITHUB_TOKEN` covers.
