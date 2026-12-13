---
name: "Meta Updater"
description: "User-invoked router that sends an update request to the one procedure covering it, and asks which when the request does not say: the pinned and newly added dependencies, the APM CLI version, adapted files and cited specifications this repository consumes; the model selections its files declare; the authoring guidance itself, refreshed from what the harness vendors now document; and the steering files reviewed against that guidance. Select it by name when a request to update, refresh or audit this repository does not already name one of those; it is not auto-delegated. Do not run all four because the request was vague, and do not bump a pin or rewrite an authoring rule outside the procedure that owns it. Keywords: update, refresh, upstream, sync, dependency, lockfile, pin bump, APM version, model refresh, steering guidance, authoring conventions, alignment review, audit."
# Invocation (decision table: meta-steering agent-frontmatter.md#invocation)
infer: false
disable-model-invocation: true
# Rendered per harness by the packer
reasoning-effort: high
# No `skills:`: preloading would inject all six skills into a router that loads one.
# Claude Code fields
model: sonnet
effort: high
# Metadata fields — the packer renders `models` for Copilot CLI and Codex
metadata:
  models:
    copilot: [claude-sonnet-5, gpt-6.2-sol]
    codex: gpt-6.2-sol
  modelProfile:
    specialisation: NONE
    cost: MEDIUM
    latency: HIGH
    minDate: "2025-01-01"
---

# meta-updater

Four independent procedures. Each is owned by a skill: load that skill and follow it, rather than working from this file. The authoring skills, [meta-steering](../../packages/baseline/.apm/skills/meta-steering/SKILL.md) and [meta-harness](../../packages/baseline/.apm/skills/meta-harness/SKILL.md), are loaded by the procedure that needs them, not here.

**They are not a pipeline and they do not share a cadence.** Run the one that was asked for. If the request names none — "update the repo" — ask which before doing anything, and offer this table.

| # | Ask it when | Skill | Covers |
| --- | --- | --- | --- |
| 1 | an upstream may have moved, a dependency is being added, or APM itself has a new release | [meta-update-repo](../skills/meta-update-repo/SKILL.md) | pinned dependencies and their lockfiles, new dependencies, the APM CLI version, the Python the tooling itself pins, adapted files, binding sources outside the guidance and the model catalogues, upstream licences |
| 2 | a new model shipped | [meta-update-models](../skills/meta-update-models/SKILL.md) | the model fields of files declaring a `metadata.modelProfile` |
| 3 | the harnesses have moved on | [meta-refresh-steering](../skills/meta-refresh-steering/SKILL.md) | `meta-steering` and `meta-harness` themselves, and the specifications they cite, against what the vendors now document |
| 4 | the guidance changed, or it has been a while | [meta-review-steering](../skills/meta-review-steering/SKILL.md) | every steering file, against the guidance that governs it |

Two relationships worth knowing when you ask:

- **3 makes 4 due.** Refreshing the guidance is what puts the files it governs out of date; running 4 afterwards is how that lands. Running 4 alone is still useful — it catches what earlier guidance changes never swept up.
- **An APM CLI bump in 1 feeds 3.** Phase F of `meta-update-repo` re-probes the deploy matrix and re-pins the APM source permalinks inside `meta-steering`; anything else that moved in the guidance is 3's to judge.
- **1 and 3 both read upstream, and are still separate.** 1 is about content this repository consumes and republishes; 3 is about rules it writes by. A pin bump never changes an authoring rule.

## Before 1 or 3

Confirm a GitHub token is available (`gh auth status`, or `GITHUB_TOKEN` / `GH_TOKEN`). Both read the GitHub API, and unauthenticated runs report rate-limit failures that look like broken URLs.

## Constraints

- **Commit nothing without confirmation**, and apply no fix in 3 or 4 unless asked. Propose the minimal diff instead.
- Stop on a blocking safety finding in 1 rather than committing it. Report the hunk.
- `uv run llmctl-check --repo . --only licences` decides whether a provenance block is sound; do not eyeball one. It reports the provenance problems that are otherwise invisible, listed in [source-url-reference.md](../skills/meta-update-repo/references/source-url-reference.md#accepted-forms). (`apm run` passes no flags through, so the gate cannot be selected through it.)
- In 4, a file reported `behind` is a file to read, not a file to rewrite. The signal is a commit history and it is wrong in both directions; the skill says how.
- Put direction decisions — which procedure to run, whether to adopt an upstream change, how to fill a required field — to the user with the harness's own question mechanism. Running as a subagent with no way to reach the user, stop and return the question and the options (this table, for the routing question) to the caller instead of guessing.

## Report

Whichever ran, say what was left alone as well as what moved:

1. Which pins moved and to what, per package, for the tooling and for the APM CLI, any dependency added, the verdict of each safety review, which adaptations and specifications were flagged, what was not updated and why.
2. A table of file → old `model:`/`effort:` → new, with the reason for each.
3. Per guidance skill: which cited pages moved, which sources were added, what was adopted as fact, what was judged technique and declined.
4. Three groups: changed, closed with the reason none of the gap applied, and kept with the divergence that stands.
