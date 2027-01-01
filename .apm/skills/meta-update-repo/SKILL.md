---
name: "meta-update-repo"
description: "Refreshes this repository's upstream inputs — pinned APM dependencies and their lockfiles, a new APM dependency, the APM CLI version the gates run on, the tooling's Python dependencies, files adapted via metadata.provenance.adaptedFrom and binding sources under authoritativeSpec — through the repository's own update and audit commands, with a safety review of every diff before anything is committed. Use when asked to update dependencies, add or bump a pin, sync upstream, refresh a lockfile, move the APM version, raise a Python pin or check adapted files for drift; apm update, uv lock --upgrade and hand-edited SHAs skip that review. Not for model selections — use meta-update-models; not for the authoring guidance — use meta-refresh-steering."
compatibility: "Repo-local: needs `apm`, `uv`, `git`, `gh` and a GitHub token, and drives this repository's `llmctl-update`, `llmctl-check-updates`, `llmctl-accept-source` and `llmctl-check` commands plus `uv lock`, none of which are bundled with the skill. If they cannot be run, reproduce each step with equivalent repository or MCP tools and report the fallback used."
---

# meta-update-repo

Bring this repository's third-party inputs up to date deliberately, and read every diff before it lands.

## Scope

Each kind of upstream is audited separately, because each fails in a different way:

| Input | Declared in | Phase |
| --- | --- | --- |
| APM dependencies, existing | `dependencies.apm` in `packages/*/apm.yml`, resolved in `packages/*/apm.lock.yaml` | [A](#phase-a--pinned-dependencies) |
| Tooling dependencies | `[project.dependencies]` and `[dependency-groups] dev` in `pyproject.toml`, resolved in `uv.lock` | [B](#phase-b--the-toolings-own-dependencies) |
| Adapted content | `metadata.provenance.adaptedFrom` in the frontmatter of a primitive or of a skill's reference page | [C](#phase-c--adapted-content) |
| Binding sources | `metadata.provenance.authoritativeSpec` in the same files, except under the three skill directories whose owners audit their own | [D](#phase-d--binding-sources) |
| APM dependencies, new | a `dependencies.apm` entry that has no lockfile record yet | [E](#phase-e--a-new-apm-dependency) |
| The APM CLI | the `apm-version` default in `.github/actions/setup/action.yml` | [F](#phase-f--the-apm-cli-version) |

Out of scope, and owned elsewhere:
- Model selections belong to `meta-update-models`.
- Description and structure conventions belong to `meta-steering` and `meta-harness`.
- The binding sources declared by those two skills, in `SKILL.md` and in every reference page, belong to `meta-refresh-steering`.

**Nothing here commits.** Every command writes the working tree at most. Deciding what to keep is the judgement this skill exists to support.

## Prerequisites

- A GitHub token in `GITHUB_TOKEN`/`GH_TOKEN`, passed with `--github-token`, or from `gh auth login` (the default). A fine-grained token needs only `Contents: Read-only`. Without a token the diffs cannot be fetched, which is most of the point, and the audits report rate-limit rows that look like broken URLs.
- Run `git fetch --tags`, and start from a tree with no uncommitted change under `packages/`. The update measures every move against `HEAD`, so an uncommitted edit there gets mixed into what looks like an upstream move. If `git status --short packages/` is not empty, stop and ask whether to commit or stash first.

## Phase A — pinned dependencies

```bash
uv run llmctl-update --repo . --dry-run          # what would move; writes nothing
apm run update                                   # every package
uv run llmctl-update --repo . --package baseline # or one
```

Per package, the command:
1. moves each pin as far as it goes
2. installs
3. proves the lockfile followed
4. scans what was materialised with `apm audit`
5. for everything that moved, reports an upstream whose identity changed since the old pin (`!! identity:` lines: transferred or renamed, archived, or created after the pinned commit), then prints the upstream's own diff, filtered to the path this repository consumes

It deliberately does not do two things. It never bumps a tagged upstream to HEAD: where `apm update` declines, the pin stays. And it commits nothing.

`apm update` resolves a full-SHA pin only to the newest *annotated* semver tag. An upstream that publishes none (`blader/humanizer` and `rshade/agent-skills` today) gets the HEAD bump that `update.py` applies for exactly that case. Where a tag does exist, APM rewrites the pin and appends the tag as a comment (`#<sha> # v1.2.3`).

An `!! identity:` line is a finding of the owner row of the safety review and blocks the bump until it is resolved; "creation-date check unavailable" means that part has to be checked by hand. Its absence does not clear that row: an archive that was lifted again, or a dormant account that changed hands without a rename, does not show in the API.

**Then read every diff**, against [references/safety-review.md](references/safety-review.md), which says what to look for and what each finding means. This is the step the command exists to set up. A pinned dependency is content an agent loads as instructions, and some of it ships hooks and scripts that run locally. `apm approve` gates execution, not content.

The printed diff is not always the whole diff:

- It holds at most `--max-files` patches per pin (default 10). When it says "and N more file(s)", re-run `uv run llmctl-update --repo . --review-only --package <dir> --max-files <N+10>`.
- A file printed as "(no textual patch: binary or too large)" has not been read. Fetch it at the new SHA and read it whole: `gh api repos/<owner>/<repo>/contents/<path>?ref=<sha> --jq .content | base64 -d`.
- The diff is filtered to the consumed subpath, so it cannot show scope creep. List every file the bump touched with `gh api repos/<owner>/<repo>/compare/<before>...<after> --jq '.files[].filename'`, and judge it against the scope-creep row of the safety review.

To keep a package, commit its two files together:

```bash
git add packages/<dir>/apm.yml packages/<dir>/apm.lock.yaml
git commit -m "build(<dir>): bump <dependency> to <sha7>"
```

To reject one, run `git checkout -- packages/<dir>` and say why.

### When a package cannot be updated

**`apm update` failed.** The run carries on with the other packages, then exits non-zero and lists the failed package under "could not be updated". Read the error tail it printed.

- "Expected exactly one apm.yml entry for `<sha>`, found N": APM cannot move a package that pins two or more subpaths of one repository at the same commit when the owner/repo is written in mixed case (`Owner/Repo/…`), and it writes nothing. It tells the shared-SHA lines apart by searching each for the dependency key case-sensitively, so a lowercase owner/repo updates at any count. Reproduced on APM 0.39.2, on 0.40.3 (2026-12-14), on 1.0.0 (2026-12-19) and on 1.0.2 (2027-01-01); 0.40.3's fix for `apm update <key>` (#5925) covers a different case. Report the package, the repository and N. Do not work around it by hand-editing the SHAs, because a hand-moved pin skips the tag `apm update` would have chosen.
- Anything else, including APM's refusal to install a package that deploys to no target: run `git diff packages/<dir>` to see whether the manifest or lockfile was partly written. Report the error and the state of the files, and revert with `git checkout -- packages/<dir>` if either moved.

**`apm install` failed after an untagged HEAD bump.** The run **stops**. Packages processed earlier keep their moved pins in the working tree, and their diffs were never printed. Do not start another update over them. Then:

1. Revert the failing package with `git checkout -- packages/<dir>` and record its error.
2. Print the diffs of what already moved: `uv run llmctl-update --repo . --review-only`. This measures the working tree against `HEAD` and installs nothing.
3. Continue with the remaining packages one at a time, using `--package`.

## Phase B — the tooling's own dependencies

The release tooling is a uv project, so it pins third-party Python the way a package pins APM content:
- exact versions in [pyproject.toml](../../../pyproject.toml)
- resolved with hashes in `uv.lock`
- under a `[tool.uv] exclude-newer` cutoff that bounds what the resolver may even see

Two tables move together:
- `[project.dependencies]`, which is what a workspace installing from git resolves against
- `[dependency-groups] dev`, which holds ruff and ty for this checkout and CI, and PyYAML for the tests

**`uv lock --upgrade` on its own reports "No lockfile changes detected" no matter what has been released, and that is not an answer.** The `==` pins and the cutoff each hold it back independently, so both have to move:

```bash
# in pyproject.toml: raise exclude-newer to today, and relax each `==` to `>=`
uv lock --upgrade      # names the cutoff it ignored, then re-resolves
git diff uv.lock       # what moved, including transitive packages nothing pins
```

Read what moved before keeping it. These are not content an agent reads. They are code that runs wherever a gate or a release runs, including CI with a token in the environment, so the question is supply chain rather than instruction:
- Read each project's own release notes for the range.
- Treat a change of maintainer or build system as the thing to look at.
- Check anything surprising against the source.

`uv.lock` records a hash per artefact; keep it that way.

Then pin back, with `==` at exactly what `uv.lock` resolved, so a consumer installing from git gets this resolution and not a newer one. Then re-lock:

```bash
uv lock && uv run llmctl-check --repo . --only tooling
```

A ruff or ty bump is the one that can fail on more than the lockfile. A new release adds rules and tightens inference, so the gate's `ruff check` and `ty check` halves are where it surfaces. Fix what the new version found. Where a rule is wrong for this code rather than right, add it to the `ignore` list in `pyproject.toml` **with the reason in a comment beside it**. An ignore nobody can explain later is how a linter stops meaning anything.

Keep it as one commit with both files, since either alone fails that gate:

```bash
git add pyproject.toml uv.lock
git commit -m "build(tooling): bump <package> to <version>"
```

A `uv pip list --outdated` run reports the project itself as outdated against an unrelated `llmctl` on PyPI. That is a name collision, not a finding.

### When the Python guidance moves

`packages/python` carries the rules this tooling is written to: `python-standards` and `python-scripts` locally, and `modern-python` pinned upstream. When phase A moves that pin, or either local skill changes, re-read what moved and check `src/llmctl/` and `pyproject.toml` against it. Look for:
- a build-backend or dependency-group convention
- a typing or error-handling rule
- a project-layout rule
- a ruff rule family the `select` list does not yet enable
- a linter or type-checker the repository does not yet run

Report the outcome either way. "Nothing to change" is a result, and an unrecorded one gets re-derived next time.

This is the question `meta-review-steering` asks of steering files, asked of the code instead. Neither skill covers the other's files.

## Phase C — adapted content

```bash
apm run check-updates                                                          # broad
uv run llmctl-check-updates --repo . --include "<pattern>" --change-details --json
```

When the target is known, scope directly with `--include` and never run a broad scan first. This applies even when the request is indirect: if a specific file can be identified from context, treat it as an identified target. `kind`, `took`, `license`, `fidelity`, `accepted`, `current` and `change_url` appear only in `--json`, so use it whenever a row is going to be reviewed. Reference pages (`references/*.md`) that declare provenance are rows like any other: a reference declares its own upstream, and `SKILL.md` never stands in for it.

| Case | Status | Action |
| --- | --- | --- |
| APM-eligible upstream: a git repository whose path APM can install as a subdirectory dependency (`owner/repo/path#<sha>`) | `update_available` | recommend converting it to an APM dependency ([phase E](#phase-e--a-new-apm-dependency)) instead of merging |
| Single source | `update_available` | merge review |
| Multi-source | one or more `update_available` | synthesised merge review across all changed upstreams |
| Nonbinding, specific `took` | `update_available` | read the whole upstream change, then decide what falls inside the declared borrowing. A change wholly outside it may be closed as needing no integration: say so, and name what you read. `took` informs that call; it does not make it |
| `took` missing or vague (names no rule, table, section, procedure or concept) | `update_available` | no scoping: review the whole change. Never dismiss a change on the strength of a missing or vague `took`; tighten the `took` in the same edit if the file is selective |
| No revision accepted yet | `unpinned` | first review: there is no diff, so read the source at `current.revision` against the local file (the `bootstrap_*` recommendation), then [record it](#recording-a-reviewed-revision) |
| Upstream path gone | `source_missing` | re-point the URL, or drop the provenance entry if nothing of it remains |
| Request failed | `fetch_failed` | check the token (`Auth:` line) and that the URL still answers (a web page that refuses scripted clients lands here too), then re-run that file alone. Report it if it still fails |
| Declaration breaks a provider rule | `not_trackable`, `fix_provenance_declaration` | fix what the reason names |
| URL names a commit that no longer answers | `up_to_date` with a `warning` | `source_does_not_answer`: repoint or drop the citation. `source_not_checked` (a refusal or network error): re-run with a token first |
| any | `up_to_date`, `not_trackable` otherwise | no action |

For a stub or empty local file, fetch the full upstream content: commit summaries alone are not reviewable when there is nothing local to diff against. For GitHub sources, prefer a GitHub API tool or `gh api` over a generic web fetch.

**Multi-source files** are checked per upstream, one row each. When more than one flags `update_available`:
1. Run the detailed check for each.
2. Compare the changes against the local file to separate overlapping sections from independent ones.
3. Recommend a **single merged update**.
4. Flag any conflict where two upstreams changed the same idea differently.

**After any merge, re-check `fidelity` and `license` in the same edit**, against [meta-steering's provenance rules](../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md). Never leave that to a follow-up.

### Recording a reviewed revision

This applies to phase D too. After reviewing a row, accept the revision that was read, **including when nothing needed changing**, or the same change is flagged again:

```bash
uv run llmctl-accept-source --repo . --file <file> --url <url> --revision <current.revision from the row>
```

- Take `--revision` from the row that was reviewed, never "latest": upstream may have moved since.
- One `--file` per subject that was reviewed (repeat the flag). A URL cited by several files is not accepted on those whose subject was not assessed.
- A change not yet integrated or assessed keeps its old pin.
- A row with no `current`, which includes every web page, takes none.
- A pin changes a shipped file, so a pin-only commit releases its package. Batch a package's pins into one commit, with the merge edits where there are any.

When a pin may move is defined in [meta-steering's provenance reference](../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md#when-a-pin-may-move).

## Phase D — binding sources

```bash
uv run llmctl-check-updates --repo . --specs --json \
  --exclude packages/baseline/.apm/skills/meta-steering/ \
  --exclude packages/baseline/.apm/skills/meta-harness/ \
  --exclude .apm/skills/meta-update-models/
```

The three excluded directories audit their own binding sources, `SKILL.md` and every reference page under each: `meta-refresh-steering` owns the first two (its Phase 1 includes the same two paths) and `meta-update-models` the third. A row under one of them is not this phase's to act on. Whole directories are excluded so that a reference page there is neither missed nor audited twice.

A GitHub source's revision is the newest commit touching the declared path; no revision of a web page is tracked. How each status arises is in [references/source-url-reference.md](references/source-url-reference.md#statuses).

- `update_available` means the source is no longer at the accepted revision; `unpinned` means none has been accepted yet, so the whole source is assessed. Assess **all** changed or newly introduced normative content relevant to the declared subject: what the declaring file says it governs. For a source declared in `SKILL.md` that is the skill as a whole, references included; for one declared in a reference page it is that page's subject. A requirement, limit, schema, default or deprecation counts whether or not `took` mentions it, and `took` never excludes a new binding requirement. Record, per change, whether the local file already satisfies it, needs an edit, or is unaffected and why.
- `source_missing` needs a re-point. Open the URL in a browser first, because a site may answer a scripted client with an error of its own.
- `not_trackable` means no revision could be read, not that nothing changed. Leave it, unless the request was specifically about that file or the reason is `invalid_declaration`.

Record the outcome either way, and [the reviewed revision](#recording-a-reviewed-revision) on each file assessed. Edit only when asked: a request for a report alone gets the revisions to accept, not the edits.

## Phase E — a new APM dependency

Adding a dependency is a bump from nothing, so it gets the same reading as any bump, over **all** of the content rather than a diff. `apm install -g` is not how a package gains a dependency: it writes `~/.apm/`, never `packages/<dir>/apm.lock.yaml`.

1. **Place it** by the [packaging rules](../../../CONTRIBUTING.md#rules): the package whose work needs it, in the git subdir form `owner/repo/path/to/skill`, never a vendored copy. A Claude-format plugin takes the object form with `skills: ["*"]` instead (see the [packaging rules](../../../CONTRIBUTING.md#rules)). Confirm there is no local `adaptedFrom` copy of the same upstream. If there is, this conversion replaces it.
2. **Pin a full commit SHA.** Use the newest annotated semver tag where the upstream publishes one (`git ls-remote --tags https://github.com/<owner>/<repo>`, rows ending `^{}`), otherwise HEAD. Add the tag comment if there is one (`#<sha> # v1.2.3`). Above the entry, record why this upstream was chosen and what was deliberately left behind.
3. **Materialise it in the package**, then drop the deploy output:
   ```bash
   cd packages/<dir> && apm install --target claude
   ```
   This writes the package's `apm.lock.yaml` and what it deployed. The deploy output (`.claude/`, `apm_modules/` and the others in `workspace.INSTALL_OUTPUT`) is git-ignored. Delete it once read.
4. **Read all of it** against [references/safety-review.md](references/safety-review.md): every file under `packages/<dir>/apm_modules/<owner>/<repo>/<path>`, not a sample. Every row applies, and the executable-surface row most of all. Run `apm audit --ci --no-policy` in the package too.
5. **Record its licence** in [dependency-licenses.yml](../../../dependency-licenses.yml). Read the upstream `LICENSE` itself rather than trusting the GitHub label.
6. **Verify** with `uv run llmctl-check --repo . --only lockfiles --only licences`, then the full [phase G](#phase-g--verify).

Commit `apm.yml`, `apm.lock.yaml` and `dependency-licenses.yml` together, as `build(<dir>): add <dependency> at <sha7>`.

## Phase F — the APM CLI version

What a bundle contains depends on the APM that packed it, and several documents record behaviour observed on one APM version. So a CLI bump is a change to the tooling's input like any other, and it is kept or rejected on evidence.

1. **Read the release notes** for every version in the range (`gh api repos/microsoft/apm/releases --jq '.[] | .tag_name, .body'`), looking for breaking changes to `install`, `update`, `pack`, `audit` and frontmatter translation. List what each one touches here: `update.py` and `pack_marketplace.py` shell out to `apm install`, `apm update` and `apm audit`, and CI runs `apm install`.
2. **Install the new CLI locally.** Move the pin: the `apm-version` default in [.github/actions/setup/action.yml](../../../.github/actions/setup/action.yml).
3. **Run every gate** with `uv run llmctl-check --repo .`, once with `CI=true` set, as GitHub Actions sets it: that alone makes a plain `apm install` frozen whenever a lockfile exists, so CI can fail where a local run passes. Run the workflows' deploy step the same way first. The pack gate is the one that exercises the packer, and it fails when `apm pack` output no longer has the layout in [bundle/shape.py](../../../src/llmctl/bundle/shape.py), which the golden pack test's canned bundle also follows; its message says what to update.
   Then **diff the bundles** the old and the new CLI pack from the same tree (`diff -r`), because the gates check that bundles are valid, not that they hold the same content. A skill that leaves a bundle is a regression only this shows.
4. **Re-run the frontmatter probe** that produced meta-steering's deploy matrix. It is described under "The matrix" in [frontmatter-deploy.md](../../../packages/baseline/.apm/skills/meta-steering/references/frontmatter-deploy.md#the-matrix): one scratch package outside this repo, one file per type declaring the union of every harness's keys, deployed per target, with authored and deployed frontmatter diffed. Update any row whose result changed, and the "Established … against APM …" line with the new version, short SHA and date.
5. **Re-pin the APM source permalinks** in the `authoritativeSpec` of [meta-steering](../../../packages/baseline/.apm/skills/meta-steering/SKILL.md), the `apm_cli/integration/*_integrator.py` URLs, to the commit the new release tag points at. They are SHA-pinned, so the spec audit reports them `up_to_date` forever. Re-pinning is the only way they move. Diff each file across the range (`gh api repos/microsoft/apm/compare/<old>...<new> --jq '.files[].filename'`) and re-read the ones that changed.
6. **Re-test every recorded APM workaround**, and update or close what changed:
   - The multi-subpath `apm update` failure ([phase A](#when-a-package-cannot-be-updated)): `apm update --dry-run` stops before the manifest rewrite where it fails, so run a real `apm update --yes` in a scratch package. Pin two subpaths of a repository that publishes annotated semver tags at an older tag's commit, with the owner/repo in mixed case (as `Obra/Superpowers/skills/<a>` and `<b>` at the `v6.4.2` commit), and the same in lowercase as the control. Record whether the mixed-case run still fails.
   - The issues that wait on APM: [#91](https://github.com/siegenthalerroger/.llmctl/issues/91), [#93](https://github.com/siegenthalerroger/.llmctl/issues/93), [#94](https://github.com/siegenthalerroger/.llmctl/issues/94), [#95](https://github.com/siegenthalerroger/.llmctl/issues/95) and [#106](https://github.com/siegenthalerroger/.llmctl/issues/106).
   - The matcher-scoped hook gap for Copilot CLI, with the re-test in [CONTRIBUTING.md](../../../CONTRIBUTING.md#hooks-hookjson).
7. **Update the version strings** that name the old version: `grep -rn "APM 0\.\|on 0\.[0-9]" --include='*.md' --include='*.py' --include='*.yml' . | grep -v apm_modules`.

Commit as `ci: move APM to <version>`, with the doc updates in their own commits scoped to what they touch.

## Phase G — verify

```bash
apm run check
```

`check` runs every gate except `commits`, which it skips without `--since`. The pack gate installs every package into a scratch export, so it needs `apm` and the network. When a gate fails:
- **`lockfiles`**: a pin moved without its lockfile, or the reverse. Re-run the phase that moved it; never hand-edit the lockfile.
- **`licences`**: a provenance block the parser does not read or that sits outside `metadata.provenance`, an unknown key or entry field, a malformed `tracking`, an `authoritativeSpec` entry with `took` and no `fidelity`, an unknown `fidelity` or licence, an obligation-bearing entry with no upstream `license`, or a file licence that cannot carry an upstream's terms. Every shape the parser reports is listed in [references/source-url-reference.md](references/source-url-reference.md#accepted-forms). Fix the block for all but the last; for the last, declare a top-level `license:` the upstream permits, lower the borrowing to a fidelity that attaches no terms, or rewrite. See [meta-steering's provenance reference](../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md).
- **`provenance`**: a declaration breaks its provider's rules (unknown or contradicting type, `track`, revision format) or a file declares one URL twice. See [provider rules](references/source-url-reference.md#types-and-provider-rules).
- **`pack`**: installing moved a locked commit, or APM refused the package. The first line names it. Read the error, and if it is APM's rather than the package's, record it against [phase F](#phase-f--the-apm-cli-version) rather than working around it.

Then report:
- which pins moved and to what, per package and for the tooling
- which dependency was added, if any
- the verdict of each safety review
- which adaptations and specifications were flagged
- what the Python guidance asked of the code, if it moved
- what was deliberately left alone, and why

## Guidelines

- Propose, do not apply: commit nothing without confirmation.
- Never record a pin for a source that was not read.
- One package per commit, with `apm.yml` and `apm.lock.yaml` together. Either without the other fails the `lockfiles` gate.
- Never hand-edit `apm.lock.yaml`. It is generated.
- A provenance block or entry the parser cannot read drops out of the audit and the notices silently, with no row ([the full list](references/source-url-reference.md#accepted-forms)). After editing any provenance block, run `uv run llmctl-check --repo . --only licences`, which is the one place that failure shows.
- Treat `adaptedFrom` entries as merge-review candidates, never blind replacements.
- When an upstream change alters workflow, process or opinionated behaviour rather than correcting a fact, ask before replicating it.
- Report unknown or unreachable sources explicitly rather than omitting them.
- A licence that moved upstream is reported at the end of phase A. Update `dependency-licenses.yml`, then re-run `apm run check`.

## Notes

- How the audit parses provenance, which files it reads, and every status it reports are in [references/source-url-reference.md](references/source-url-reference.md). It parses through the same [provenance.py](../../../src/llmctl/core/provenance.py) as the licence gate, so the two cannot disagree about what is tracked.
- `authoritativeSpec` declares the binding sources a file conforms to, which is a separate question from what was copied, so it is audited in phase D and not in phase C. A bare URL cites without reproducing; an object entry carries `license`, `fidelity` and `took` for material that was reproduced, and the `licences` gate reads it like an `adaptedFrom` entry, except that a `took` there needs an explicit `fidelity`. Do not move such an entry to `adaptedFrom` because it was copied.
- Another workspace runs these commands from this repository's git, the same way it runs the rest: `uvx --from git+https://github.com/siegenthalerroger/.llmctl@main llmctl-update --repo .`.
