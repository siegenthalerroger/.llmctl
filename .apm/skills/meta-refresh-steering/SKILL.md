---
name: "meta-refresh-steering"
description: "Brings this repository's authoring guidance — the meta-steering and meta-harness skills — back in line with what the harness vendors document now, re-reading every page cited under authoritativeSpec and finding pages that should be cited and are not. Use when asked to refresh the steering guidance, check whether the authoring rules still match the harnesses, fold new vendor documentation into either skill, or find out what changed in how skills, agents or hooks should be written. Not for reviewing the steering files against the guidance — use meta-review-steering; not for dependencies or pins — use meta-update-repo."
compatibility: "Repo-local: needs `uv`, `git`, network access and a GitHub token, and drives this repository's `llmctl-check-updates`, `llmctl-accept-source`, `llmctl-check` and `llmctl-check-steering` commands. Both halves read vendor documentation, so without network access nothing here can run; say so and stop."
---

# meta-refresh-steering

Update the guidance itself. Everything else in this repository is written against `meta-steering` and `meta-harness`; this is the only procedure that moves those two.

Run it when you feel like it. Nothing schedules it, and nothing else depends on it having run — which is exactly why the guidance goes stale without a nudge.

## Scope

| In | Out |
| --- | --- |
| `packages/baseline/.apm/skills/meta-steering/` and its `references/` | every file those two govern — that is `meta-review-steering` |
| `packages/baseline/.apm/skills/meta-harness/` and its `references/` | `model:` and `effort:` selections — `meta-update-models` |
| the `authoritativeSpec` entries both skills declare, in `SKILL.md` **and in every `references/*.md` page** | pinned dependencies and `adaptedFrom` files, reference pages included — `meta-update-repo` |

**Nothing here commits.** Propose the diff and say what it is based on.

## Read the documentation in subagents

Phases 1 and 2 are the expensive part by a wide margin: a harness's documentation index, plus every page under it that a cited rule depends on, will fill a context window on its own — and most of what gets read turns out to be unchanged. Reading it all here spends the context that Phase 3 needs to decide anything with.

So dispatch one subagent per harness, each with the `authoritativeSpec` URLs this repository already cites for that harness and the local claims those URLs back. Build each brief from the Phase 1 rows:

- **Group the rows by host**, not by skill: `code.claude.com`, `code.visualstudio.com`, `docs.github.com`, `learn.chatgpt.com` with `developers.openai.com`, `agentskills.io`, `agent-plugins.org`, `microsoft.github.io/apm` with `github.com/microsoft/apm`. One host is one subagent.
- **Find the claims each URL backs** with `grep -rn "<url>" packages/baseline/.apm/skills/meta-steering packages/baseline/.apm/skills/meta-harness`. A URL cited only in frontmatter backs the section named by its comment heading there. Hand the subagent those file paths and lines, not a summary of them.

Ask each one back for a report, never the pages:

- for each cited page: what it now says about the specific claims the local file encodes, quoting only the lines that moved
- for the index: pages that are not cited and look like they should be — URL plus one line of why
- anything it could not open, said plainly, and nothing it is inferring from a page it did not read

Phase 3 stays here. A subagent reports what a page says; deciding whether that is a fact to copy or a technique to weigh needs the local rules and the reasons behind them in context, which is exactly what not reading the pages here preserves.

## Phase 1 — the sources already cited

```bash
uv run llmctl-check-updates --repo . --specs --json --include "packages/baseline/.apm/skills/meta-steering/"
uv run llmctl-check-updates --repo . --specs --json --include "packages/baseline/.apm/skills/meta-harness/"
```

Each include is the whole skill directory, so a reference page that declares its own `authoritativeSpec` is read with its `SKILL.md`. `meta-update-repo` phase D excludes these same two directories, which is what keeps every file audited by exactly one procedure. `--include` and `--exclude` filter the same way in every `llmctl-*` command: a pattern with a wildcard is a whole-path glob, and a bare word matches anywhere in the path. How each status arises is in [source-url-reference.md](../meta-update-repo/references/source-url-reference.md#statuses).

Each row is one `authoritativeSpec` entry of one file, which is a `SKILL.md` or a reference page. `update_available` means the source is no longer at the revision accepted for that file; `unpinned` means none has been accepted yet (a `bootstrap_*` recommendation), so the page is assessed whole.

**Treat a quiet run as no evidence, not as good news.** A non-GitHub page's revision is its `Last-Modified` header, and most vendor docs sites send no such header — they come back `not_trackable`. Some stamp it at deploy time and flag changes that are not there. A GitHub permalink pinned to a commit SHA (the `microsoft/apm` integrator sources) reports `up_to_date` forever, because an immutable ref never moves; re-pinning those follows an APM CLI bump and is `meta-update-repo`'s phase F. So read the ones that matter whether or not they were flagged, and let the flags decide the order rather than the scope.

A `source_missing` or `fetch_failed` row, or a row with a `warning` (a commit permalink that did not answer), is a finding in itself: open the URL in a browser before concluding it moved (some sites refuse scripted clients), then find its replacement under Phase 2.

## Phase 2 — the sources that should be cited and are not

The list is hand-maintained, so the thing most likely to matter is the thing it cannot see: a page that did not exist when the list was last written. Nothing detects this. Go and look.

For each harness the two skills already cite, open its documentation index and compare it against the URLs in the frontmatter:

- a customization type the guidance does not cover at all
- a page that replaced one already cited — the old URL may still resolve
- a capability the guidance says does not exist, or predates

Add what you find to the `authoritativeSpec` of the file whose subject it binds: `SKILL.md`, under the comment heading for its type and in the same order as the harnesses already listed there, when it binds the skill as a whole; the reference page itself when it binds only that page's subject ([skill-structure.md](../../../packages/baseline/.apm/skills/meta-steering/references/skill-structure.md#provenance-on-bundled-files)). These are binding sources: a bare URL cites one and reproduces nothing — see [meta-steering's provenance reference](../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md).

## Phase 3 — decide what a change means

Separate two things before editing, because they carry different burdens of proof:

| | What it is | What to do |
| --- | --- | --- |
| **Fact** | a field name, a character limit, an event name, a schema, a file location | update it directly; it is verifiable and being wrong is a defect |
| **Technique** | how a description should be shaped, when to split a skill, what makes discovery work | judgement — a vendor describes their own product's behaviour, which is evidence, not a rule |

Assess every changed or newly introduced normative statement on a cited page that bears on the declared subject of the file citing it (the skill as a whole for `SKILL.md`, that page's subject for a reference page); `took` records what was reproduced, not what is in scope, so it does not narrow that. The table sorts what each statement is worth, not whether it is read.

A vendor's house style is not automatically this repository's convention. Where the two disagree and the local rule was deliberate, keep the local rule and say why, in the file, where the next reader will meet it.

## Phase 4 — record and verify

- A spec whose wording or tables were reproduced keeps its `authoritativeSpec` entry and switches it to the object form with `license` and `fidelity`, as [meta-steering's provenance reference](../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md) says. Do not add an `adaptedFrom` entry for it. Declare it on the file that holds the copy: a reference page carries its own entry, and `SKILL.md` does not stand in for it. The `licences` gate can only enforce what is declared: a bare URL counts as `inspiration-only`, so reproduced wording under a bare URL passes unnoticed. Where the source grants no reuse rights, rewrite it in local words instead.
- After assessing a page, accept the revision that was read on each file assessed, **including when nothing needed changing**:

  ```bash
  uv run llmctl-accept-source --repo . --file <file> --url <url> --revision <current.revision from the row>
  ```

  Take `--revision` from the Phase 1 row that was reviewed, never "latest". Repeat `--file` only for files whose own subject was assessed. A page that could not be opened, or a change still undecided, keeps its old pin; a row with no `current` takes none. A pin-only commit releases `baseline`, so batch the pins into the commit that carries the guidance changes. The rule is [when a pin may move](../../../packages/baseline/.apm/skills/meta-steering/references/provenance.md#when-a-pin-may-move).
- After any frontmatter edit: `uv run llmctl-check --repo . --only frontmatter --only licences --only provenance`; before proposing the whole diff, `apm run check`.
- Editing the guidance is what makes every file it governs due for review. Say so at the end, and hand off to `meta-review-steering`.

**`llmctl-check-steering` measures committed guidance only.** It reads `git log`, so an edit that is still in the working tree — which is every edit this procedure makes, since nothing here commits — is invisible to it. Hand off in one of two ways:

- **Committed** (after confirmation, one commit per guidance skill, scope `baseline`): `uv run llmctl-check-steering --repo .` now shows what is behind.
- **Not committed**: give `meta-review-steering` the working-tree diff itself, and say which rules it changed:

  ```bash
  git diff -- packages/baseline/.apm/skills/meta-steering packages/baseline/.apm/skills/meta-harness
  git status --short -- packages/baseline/.apm/skills/meta-steering packages/baseline/.apm/skills/meta-harness   # new, untracked pages
  ```

Then `meta-review-steering` decides which governed files actually need a change.

## Report

Per skill: which cited pages moved and what in them moved, which sources were added and why, which changes were facts and which were techniques, what was deliberately not adopted and the reason, and what is now due for review.
