---
name: "meta-update-models"
description: "Resolves a metadata.modelProfile into an agent's model:, effort: and reasoning-effort: fields, and the per-harness model selections under metadata.models, fetching authoritative model-provider docs at run-time. ALWAYS use when asked to update model lists, refresh model arrays, or regenerate model selections from a modelProfile. Do not hand-write or recall model selections from memory — apply the deterministic maps and fetch live provider docs. Keywords: model refresh, modelProfile, effort, reasoning effort, model alias, model ID, provider catalogue."
metadata:
  provenance:
    authoritativeSpec:
      - "https://code.claude.com/docs/en/sub-agents"
      - "https://docs.github.com/en/copilot/reference/ai-models/supported-models"
      - "https://docs.github.com/en/copilot/reference/ai-models/model-comparison"
      - "https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference"
      - "https://claude.com/pricing"
      - "https://platform.claude.com/docs/en/about-claude/models/choosing-a-model#model-selection-matrix"
      - "https://developers.openai.com/codex/pricing"
      - "https://developers.openai.com/api/docs/models"
---

# Update Models Skill

Reads a `metadata.modelProfile` block from any customization file that supports the top-level `model` frontmatter field and writes **two** things:

1. **Deterministic fields** ([Part A](#part-a--deterministic-fields-fixed-maps-no-fetch)): `model:` (a Claude alias), `effort:` and `reasoning-effort:`, from fixed maps; no network needed.
2. **Catalogue fields** ([Part B](#part-b--catalogue-fields-live-fetch)): `metadata.models.copilot` and `metadata.models.codex`, resolved from the live catalogues.

Which harness copy each field reaches is the source-key table in meta-steering's [bundle renderings](../../../packages/baseline/.apm/skills/meta-steering/references/frontmatter-deploy.md#bundle-renderings); the values each harness accepts are in [agent-frontmatter.md](../../../packages/baseline/.apm/skills/meta-steering/references/agent-frontmatter.md#model-effort-and-reasoning-effort). `model:` stays Claude's because Claude and Copilot share the key with disjoint values.

`cost`, `latency`, and `specialisation` are abstract tiers. Part A maps them via the fixed tables below; Part B maps them to each provider's pricing/entitlement model at run-time (approximate — see Step B2).

Use the current on-disk file contents as the only source of truth. Read every target file before changing it, apply the edit, and verify the saved file before reporting completion. Never describe a proposed selection as if it has already been applied.

## Authority and Freshness

- Treat live provider docs and API responses as higher authority than examples in this skill
- Prefer current provider capability labels and product guidance over hard-coded model families
- Treat concrete model names in examples as illustrative snapshots only; do not encode them as durable ranking rules
- The **`model:` alias, `effort:` and `reasoning-effort:`** come from the deterministic maps (Part A), not from live docs — aliases auto-track the current model generation

## Supported Scenarios

- User asks to "update models", "refresh model lists", or "regenerate model arrays"
- A customization file both supports the `model` frontmatter field and contains a `metadata.modelProfile` block, but a field this skill writes is stale or missing
- Bulk-refreshing every agent to bring the whole repo up to date

## Schema Documentation Locations

This skill owns the `modelProfile` semantics and the resolution maps. Two authoring pages describe the schema for authors and must agree with it; when adding or changing allowed values, field meanings or map rows, update **all** of these in a single pass:

| File | What to update |
|---|---|
| `.apm/skills/meta-update-models/SKILL.md` | Step 1 profile example, Part A maps, Part B filter rules |
| `packages/baseline/.apm/skills/meta-steering/references/agent-guide.md` | Model field section (defers to this skill) |
| `packages/baseline/.apm/skills/meta-steering/references/agent-frontmatter.md` | `metadata.modelProfile` schema table + `model`/`effort`/`reasoning-effort`/`metadata.models` field docs |
| `src/llmctl/agent_render.py` | The value vocabularies the gate and the packer enforce (`CLAUDE_MODEL`, `MODEL_ID`, `EFFORTS`, the effort levels per harness) — code, so change it with its tests |

`CONTRIBUTING.md` only points here; it restates nothing. Before starting, catch any other location with `grep -rn "specialisation" --include='*.md' packages .apm CONTRIBUTING.md` — the deploy mirrors and `apm_modules/` are copies, not locations.

## Process

### Step 1 — Validate the target and read the profile

Read the target file, confirm it supports the top-level `model` frontmatter field, and extract `metadata.modelProfile`:

```yaml
metadata:
  modelProfile:
    specialisation: NONE   # NONE | CODE | REASONING | LONG-CONTEXT
    cost: MEDIUM           # FREE | LOW | MEDIUM | HIGH
    latency: LOW           # LOW | MEDIUM | HIGH
    minDate: "2025-01-01"
```

If no `modelProfile` is present, or the file does not support the `model` frontmatter field, stop and ask the user how to proceed, using a tool if available.

---

## Part A — Deterministic fields (fixed maps, no fetch)

`model:`, `effort:` and `reasoning-effort:` come from the fixed maps below. Do not fetch.

### Step A1 — `model:` alias from `cost`

| `cost` | `model:` alias |
|--------|----------------|
| `HIGH` | `opus` |
| `MEDIUM` | `sonnet` |
| `LOW` | `haiku` |
| `FREE` | `haiku` |

Use aliases (not full model IDs) so the value auto-tracks the current generation and needs no churn. Use `inherit` **only** for an agent that must deliberately follow the session model (record the intent in a comment); the default is the cost-mapped alias.

### Step A2 — `effort:` from `specialisation` + `latency`

| profile signal | `effort:` |
|---|---|
| `specialisation: REASONING` | `high` (→ `xhigh` when `cost: HIGH`) |
| `latency: HIGH` | `high` |
| `latency: MEDIUM` | `medium` |
| `latency: LOW` | `low` |

`specialisation: REASONING` overrides the latency row. Claude Code reads `effort` with values `low | medium | high | xhigh | max`.

### Step A3 — `reasoning-effort:` equals `effort:`

Write the same level as `effort:`. Why the key is written at all is in [agent-frontmatter.md](../../../packages/baseline/.apm/skills/meta-steering/references/agent-frontmatter.md#model-effort-and-reasoning-effort); the frontmatter gate warns when it is missing or differs, and refuses a level any harness lacks.

---

## Part B — Catalogue fields (live fetch)

Part B writes `metadata.models.copilot` and `metadata.models.codex`, which the packer renders into the Copilot copy's and the Codex role file's `model`.

### Step B1 — Fetch all providers in parallel

Fetch every source concurrently. The URLs are listed in this skill's `metadata.provenance.authoritativeSpec`. Do not rely on cached data — these pages change frequently.

| Source | What to extract |
| --- | --- |
| **GitHub Copilot** | Model ID (the Copilot CLI reference's "Supported models" table; otherwise the display name lowercased with spaces as `-`, e.g. `GPT-6.1 Terra` → `gpt-6.1-terra`), release status, retirement date and suggested alternative (the supported-models page's retirement history), multiplier where one is published, plan inclusion, task guidance. The CLI table lags retirements, so the retirement history wins |
| **OpenAI Codex** | Run `codex debug models` on a current Codex: each entry's `slug`, `visibility` (`list` only), `description` (the vendor's task guidance; "Legacy" and "Previous generation" rank below current models) and `supported_reasoning_levels`. The OpenAI docs add availability and preview status |
| **Anthropic** | Model-role guidance for the Claude models in the Copilot catalogue |

> To add a harness with its own model catalogue: fetch its model docs, add the URL to `metadata.provenance.authoritativeSpec` in this file, add its cost-band mapping to Step B2, and give it a `metadata.models` entry the packer renders.

### Step B2 — Map cost bands to provider metrics

Translate the abstract `cost` tier to each catalogue's pricing or entitlement model. **This mapping is approximate** — pricing structures change over time. Treat the boundaries as fuzzy:

| Cost tier | GitHub Copilot | OpenAI Codex |
| --- | --- | --- |
| `FREE` | Multiplier = 0; qualifying entries come first | None: Codex has no free model, so `metadata.models.codex` is omitted |
| `LOW` | Multiplier ≤ 0.33 | Lowest-burn models documented as available through Codex |
| `MEDIUM` | Multiplier ≤ 1 | Standard generally available models with moderate usage burn |
| `HIGH` | Any multiplier | Any documented premium, preview, or credit-backed tier |

GitHub now publishes premium-request multipliers only for annual-subscriber plans, and not for every model. Where a Copilot model has none, place it by its family's size class — the small, fast families (Haiku, Luna, Flash) are `LOW`, the general ones (Sonnet, Sol, Terra) `MEDIUM`, the largest (Opus, Astra) `HIGH` — and say in the report that the band was inferred. The Codex catalogue carries no prices, so place its models the same way.

Interpret `cost` as a **ceiling**, not as an instruction to maximize cheapness. Once candidates are inside the allowed cost band, task fit and specialization outweigh small cost savings. Assume the user has **GitHub Copilot** and **OpenAI Codex** subscriptions; a model merely included in one is not `FREE`.

**When the mapping is unclear**, do a targeted web search (e.g. `"OpenAI models available in Codex"`). Prefer recent changelogs or official blog posts. Note any uncertainty in the summary reported to the user.

### Step B3 — Filter (per provider)

For each catalogue, apply these filters **in order**, discarding models that fail any check:

| Filter | Rule |
| --- | --- |
| **Retired / unavailable** | Exclude any model with a retirement date on or before today's date, or any model no longer listed as available in the relevant product docs |
| **Training Date** | Exclude any model trained before `minDate`; ensures intrinsic knowledge up to that date |
| **Entitlement** | Keep only models the current docs or user context show as available |
| **Cost band** | Apply the mapping from Step B2 |
| **Specialisation** | `CODE` → keep only models described as code-optimised, coding-specialised, or agentic-coding-oriented in the docs, falling back to clear family identifiers only when the docs lack richer labels; `REASONING` → keep only models explicitly labeled for reasoning, thinking, deep debugging, or similar deliberate-reasoning tasks; `LONG-CONTEXT` → keep only models with context windows ≥ 200K tokens, sorted by context window size (largest first); `NONE` → keep all remaining models |
| **Task match** | Based on the agent's task descriptions, ensure the model is appropriate for that type of task using the product guidance in the fetched docs |

Apply the same capability bar to free and paid candidates. For `LOW`, `MEDIUM`, and `HIGH` profiles, a free Copilot model must be **explicitly validated as competitive** with the paid candidates for that task. "Acceptable" is not sufficient.

### Step B4 — Write identifiers, never display names

- **GitHub Copilot:** the model **ID** — `claude-haiku-4.5`, `gpt-6.2-sol`. A model retired or scheduled to retire before the next refresh is replaced by its suggested alternative from the retirement history, resolved to the newest GA model of that family ("Latest GPT Terra model" → `gpt-6.1-terra`).
- **OpenAI Codex:** the catalogue `slug` (`gpt-6.2-sol`).

Where both catalogues list a family, name the same generation in both unless one lacks it; the frontmatter gate warns when they differ.

### Step B5 — Rank

Rank each catalogue's survivors by specialisation/task fit, then latency (`LOW`→smallest/fastest first, `HIGH`→largest/most capable, `MEDIUM`→neutral), then cost (tie-break only), then recency (GA over preview). For `FREE`, validated multiplier-0 Copilot models come first.

| Field | Value |
|---|---|
| `metadata.models.copilot` | The top 1–8 Copilot IDs in rank order, with at least one Claude and one OpenAI model when each family still has a candidate. Copilot uses the first one the user can access |
| `metadata.models.codex` | The top Codex slug whose `supported_reasoning_levels` include the agent's `reasoning-effort`. A role names one model with no fallback. Omitted for a `FREE` profile, so the role runs on the session model |

---

### Step C — Write the frontmatter

Write the fields into the blocks of the frontmatter template in [agent-frontmatter.md](../../../packages/baseline/.apm/skills/meta-steering/references/agent-frontmatter.md#complete-frontmatter-example):

1. Under `# Rendered per harness by the packer`: `reasoning-effort:`.
2. Under `# Claude Code fields`: `model:`, `effort:`.
3. Under `metadata.models`, beside `modelProfile`: `copilot:` and `codex:`.

```yaml
# Rendered per harness by the packer
reasoning-effort: high
# Claude Code fields
model: sonnet
effort: high
# Metadata fields — the packer renders `models` for Copilot CLI and Codex
metadata:
  models:
    copilot: [claude-sonnet-5.5, gpt-6.2-sol]
    codex: gpt-6.2-sol
  modelProfile:
    ...
```

Rules:
- `model:` is a bare single value (alias / full ID / `inherit`), **not** a YAML array, and never a Copilot ID: Claude Code would fail the subagent. The gate refuses both.
- `metadata.models.copilot` holds model **IDs** only.
- `metadata.models.codex` is one OpenAI slug, a string, never a list and never a Claude value: Codex would send it to OpenAI as written. Without it the role file carries no `model`.
- If an old array-style `model: [...]` exists, replace the whole thing with this shape. Remove any `# unify-chat-provider candidates` comment left from an earlier version of this skill.
- Do **not** modify any other frontmatter fields. Do **not** remove `metadata.modelProfile` — it is the source of truth for future updates.

**Reasoning output (required):** when reporting to the user, state the resolved `model:`/`effort:`/`reasoning-effort:` and why (which map rows applied), then a brief `+`/`-` justification for each change in `metadata.models.copilot` and `metadata.models.codex` vs. the previous values, naming any retired model that was replaced.

## Example

**Profile:**

```yaml
metadata:
  modelProfile:
    specialisation: CODE
    cost: LOW
    latency: LOW
    minDate: "2025-01-01"
```

**Resolution:**

- `model:` → `haiku` (cost `LOW`, Step A1).
- `effort:` and `reasoning-effort:` → `low` (not REASONING; latency `LOW`, Steps A2–A3).
- Part B (illustrative — real IDs come from live docs): the ranked Copilot IDs become `metadata.models.copilot`; the top Codex coding model becomes `metadata.models.codex` by slug.

**Result:**

```yaml
# Rendered per harness by the packer
reasoning-effort: low
# Claude Code fields
model: haiku
effort: low
# Metadata fields — the packer renders `models` for Copilot CLI and Codex
metadata:
  models:
    copilot: [example-copilot-coding-model]
    codex: example-openai-coding-model
```

**Reasoning output:**
- `model: haiku` / `effort: low` / `reasoning-effort: low` — cost `LOW` → `haiku`; non-reasoning, latency `LOW` → `low`.
- `+ example-copilot-coding-model` — coding-specialized Copilot model within the `LOW` band.
- `+ example-openai-coding-model` (Codex) — CODE-specialized over a cheaper generic mini within band, and it supports `low`.
- `- example-free-model` (Copilot) — profile is non-`FREE`; the free model is not materially stronger.

## Bulk Updates

To update all supported customization files:

1. List all relevant customization files (`*.agent.md`, `SKILL.md`, `*.prompt.md`, `*.instructions.md`) under `packages/` and `.apm/`, skipping `apm_modules/` and the deploy mirrors (`.claude/`, `.agents/`, `.codex/`, `.github/`). A `modelProfile` inside a fenced example in a reference page is documentation, not a target
2. Keep only files that both contain `metadata.modelProfile` and support the top-level `model` frontmatter field; capture each file's current `model:`/`effort:`/`reasoning-effort:` and `metadata.models` from disk
3. For each target file, run Steps 1, A1–A3, B1–B5, C
4. Re-read or diff every changed file, then run `uv run llmctl-check --repo . --only frontmatter`, before preparing the final response
5. Report a summary table: file → old (model/effort/reasoning-effort) → new (model/effort/reasoning-effort) → Copilot list delta → Codex slug delta

## Constraints

- Always fetch docs fresh for Part B — never rely on a cached or remembered model list
- The deterministic fields (`model:`, `effort:`, `reasoning-effort:`) come from the Part A maps and require no fetch
- Preserve all other frontmatter fields exactly as-is
- Never claim a file was "updated" until the edit has been applied and verified on disk
- If a target file changes after the initial read, re-read it before editing
- If any Step B1 web fetch fails, the pool cannot be ranked, so what is written depends only on whether `codex debug models` answers:

  | Local Codex catalogue | Write | Leave unchanged | Report |
  |---|---|---|---|
  | Answers | Part A fields; `metadata.models.codex`, from Steps B3–B5 over the local catalogue | `metadata.models.copilot` | the failed fetch, and that the Codex slug came from the local catalogue alone |
  | Fails or is not installed | Part A fields | all of `metadata.models` | the failed fetch and the catalogue error |

- Commit nothing without confirmation. A commit's scope is the one package it touches, or `meta` for the root `.apm/`; a bulk update across packages is one commit per package

## Provider-Specific Considerations

These apply to Part B.

### OpenAI Codex Integration

1. **Entitlement check**: Derive available OpenAI models from user context + current Codex/OpenAI docs. Do not treat GA models as `FREE` unless documented zero-burn through Codex.
2. **Model Identification**: Select from the full OpenAI catalogue available through Codex, not only names containing `Codex`, and write the catalogue `slug`.
3. **Task Compatibility**: code → coding-specialized/agentic family first; low latency → lightest that still fits; deep reasoning → strongest within cost tier; reasoning-heavy planning → full reasoning models over mini by default.

### Copilot Integration

1. **Model Identification**: Use model IDs (Step B4), never display names.
2. **Task Compatibility**: code → coding-specialized before generic mini; research → larger context + recent cutoff; general → balance; reasoning-heavy → deep-reasoning models before mini/latency-first variants; interactive/UX/planning → a balanced or reasoning Claude model on non-`FREE` MEDIUM/HIGH unless clearly lightweight.
