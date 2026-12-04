---
name: "meta-update-models"
description: "Resolves a metadata.modelProfile into an agent's model:, effort: and reasoning-effort: fields, the per-harness model selections under metadata.models, and a commented list of unify-chat-provider candidates, fetching authoritative model-provider docs at run-time. ALWAYS use when asked to update model lists, refresh model arrays, or regenerate model selections from a modelProfile. Do not hand-write or recall model selections from memory — apply the deterministic maps and fetch live provider docs. Keywords: model refresh, modelProfile, effort, reasoning effort, model alias, model ID, provider catalogue."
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
      - "https://api.kilo.ai/api/gateway/models"
---

# Update Models Skill

Reads a `metadata.modelProfile` block from any customization file that supports the top-level `model` frontmatter field and writes **three** things:

1. **Deterministic fields** ([Part A](#part-a--deterministic-fields-fixed-maps-no-fetch)): `model:` (a Claude alias), `effort:` and `reasoning-effort:`, from fixed maps; no network needed.
2. **Catalogue fields** ([Part B](#part-b--catalogue-fields-live-fetch)): `metadata.models.copilot` and `metadata.models.codex`, resolved from the live catalogues. Which harness reads each field is in the table below.
3. **The unify-chat-provider candidate comment** (Part B): the rest of the ranking as display names, kept for reference; no harness reads it.

| Harness | Reads | Accepts as model | On a bad model | Source in this file |
|---|---|---|---|---|
| Claude Code | `model`, `effort` | alias (`sonnet`, `opus`, `haiku`, `fable`), `claude-…` ID, `inherit` | subagent fails (`model_not_found`), no fallback | top-level `model`, `effort` |
| Copilot CLI | `model`, `reasoning-effort` | one model ID or an ordered list (`claude-haiku-4.5`, `gpt-6.2-sol`) | falls back to another model, with a notice | `metadata.models.copilot` (rendered as `model`), top-level `reasoning-effort` |
| Codex | role `model`, `model_reasoning_effort` | any string, unchecked | sent to OpenAI as written | `metadata.models.codex`, `reasoning-effort` (else `effort`) |
| Pi (pi-subagents) | `thinking`; no model | — | — | `reasoning-effort` (else `effort`) |

Claude and Copilot share the top-level `model:` key but accept disjoint values, so `model:` stays Claude's and the packer renders the other harnesses' values from `metadata.models`.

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

Copilot CLI reads `reasoning-effort` (hyphenated; it logs `reasoningEffort` as an unknown field and ignores it), and the packer renders the same value as Pi's `thinking` and the Codex role's `model_reasoning_effort`. One value reaches all three, so it must be a level all three accept; those are exactly Claude's five. Write the same value as `effort:`: one profile, the same thinking depth everywhere. The frontmatter gate refuses a level any harness lacks (`EFFORTS` in `src/llmctl/agent_render.py`) and warns when `reasoning-effort` and `effort` disagree.

---

## Part B — Catalogue fields (live fetch)

Part B writes `metadata.models.copilot` and `metadata.models.codex`, which the packer renders into functional `model` fields, and the candidate comment. Only the candidate comment is non-functional: keep it useful and current, but never place its entries in an active `model:` field.

### Step B1 — Fetch all providers in parallel

Fetch the model catalogue from **every supported provider** concurrently. The URLs are listed in this skill's `metadata.provenance.authoritativeSpec`. Do not rely on cached data — these pages change frequently.

| Provider | What to extract |
| --- | --- |
| **GitHub Copilot** | Model ID (the Copilot CLI reference's "Supported models" table; otherwise the display name lowercased with spaces as `-`, e.g. `GPT-6.1 Terra` → `gpt-6.1-terra`), release status, retirement date and suggested alternative (the supported-models page's retirement history), multiplier where one is published, plan inclusion, task guidance. The CLI table lags retirements, so the retirement history wins |
| **Claude Code** | Current Claude model names/families, availability or entitlement notes, usage/cost notes, and model-role guidance from Anthropic docs |
| **OpenAI Codex** | Current OpenAI model names/families available through Codex, including non-Codex models, plus availability or entitlement notes, usage/cost notes, preview status, and model-role guidance. For the slug, run `codex debug models` on a current Codex: each entry's `slug`, `visibility` (`list` only), `description` (the vendor's task guidance; "Legacy" and "Previous generation" rank below current models) and `supported_reasoning_levels` |
| **KiloCode** | `id`, `name`, `isFree`, context length, pricing fields, release status, and training date/knowledge cutoff fields when present |

> To add a new provider: fetch its model docs, add the URL to `metadata.provenance.authoritativeSpec` in this file, and add its entitlement/cost-band mapping to Step B2.

### Step B2 — Map cost bands to provider metrics

Translate the abstract `cost` tier to each provider's pricing or entitlement model. **This mapping is approximate** — pricing structures differ across providers and change over time. Use the table below as a starting point, but treat the boundaries as fuzzy:

| Cost tier | GitHub Copilot | Claude Code | OpenAI Codex | KiloCode |
| --- | --- | --- | --- | --- |
| `FREE` | Multiplier = 0; qualifying entries belong in the free-first prefix | Only models explicitly documented as zero-burn or otherwise truly free-to-use. Do **not** treat bundled subscription usage as `FREE` | Only models explicitly documented as zero-burn or otherwise truly free-to-use through Codex. Do **not** treat bundled subscription usage as `FREE` | `isFree = true` or all relevant pricing fields are `0` |
| `LOW` | Multiplier ≤ 0.33 | Lowest-burn models documented as available | Lowest-burn models documented as available through Codex | **Not allowed** |
| `MEDIUM` | Multiplier ≤ 1 | Standard generally available models with moderate usage burn | Standard generally available models with moderate usage burn through Codex | **Not allowed** |
| `HIGH` | Any multiplier | Any documented premium or add-on tier available | Any documented premium, preview, or credit-backed tier available through Codex | **Not allowed** |

GitHub now publishes premium-request multipliers only for annual-subscriber plans, and not for every model. Where a Copilot model has none, place it by its family's size class — the small, fast families (Haiku, Luna, Flash) are `LOW`, the general ones (Sonnet, Sol, Terra) `MEDIUM`, the largest (Opus, Astra) `HIGH` — and say in the report that the band was inferred.

Interpret `cost` as a **ceiling**, not as an instruction to maximize cheapness. Once candidates are inside the allowed cost band, task fit and specialization outweigh small cost savings.

Assume the user has **GitHub Copilot**, **Claude Code**, and **OpenAI Codex** subscriptions available. Do **not** treat models merely included in those subscriptions as `FREE`. By contrast, **KiloCode is hard-capped to truly free models only** — never spend KiloCode credits and never relax KiloCode above `isFree=true`.

**When the mapping is unclear**, do a targeted web search (e.g. `"KiloCode free models"`, `"OpenAI models available in Codex"`, `"Claude Code available models"`). Prefer recent community sources, changelogs, or official blog posts. Note any uncertainty in the summary reported to the user.

### Step B3 — Filter (per provider)

For each provider's catalogue, apply these filters **in order**, discarding models that fail any check:

| Filter | Rule |
| --- | --- |
| **Retired / unavailable** | Exclude any model with a retirement date on or before today's date, or any model no longer listed as available in the relevant product docs |
| **Training Date** | Exclude any model trained before `minDate`; ensures intrinsic knowledge up to that date |
| **Entitlement** | For Claude Code and OpenAI Codex, keep only models the current docs or user context show as available; for Copilot, keep models available; for KiloCode, keep only free models |
| **Cost band** | Apply the provider-specific mapping from Step B2. KiloCode remains free-only even when the profile cost is higher |
| **Specialisation** | `CODE` → keep only models described as code-optimised, coding-specialised, or agentic-coding-oriented in the docs, falling back to clear family identifiers only when the docs lack richer labels; `REASONING` → keep only models explicitly labeled for reasoning, thinking, deep debugging, or similar deliberate-reasoning tasks; `LONG-CONTEXT` → keep only models with context windows ≥ 200K tokens, sorted by context window size (largest first); `NONE` → keep all remaining models |
| **Task match** | Based on the agent's task descriptions, ensure the model is appropriate for that type of task using the product guidance in the fetched docs |

Apply the same capability bar to free and paid candidates. For `LOW`, `MEDIUM`, and `HIGH` profiles, a free candidate must be **explicitly validated as competitive** with the paid candidates for that task. "Acceptable" is not sufficient.

### Step B4 — Format model names

Format each model's display name and append the provider suffix used by this repository. Use the **exact accepted display strings**; preserve spelling and casing exactly; do **not** normalize names across providers when the working display strings differ. If the same working model name already appears elsewhere in the workspace, reuse that exact spelling/casing unless you have evidence it is broken.

All model names in this section are illustrative examples only. Always use the current names returned by the fetched live documentation or API.

- **GitHub Copilot:** the model **ID**, not the display name — `claude-haiku-4.5`, `gpt-6.2-sol` — because these entries become a functional `model:` list. A model retired or scheduled to retire before the next refresh is replaced by its suggested alternative from the retirement history, resolved to the newest GA model of that family ("Latest GPT Terra model" → `gpt-6.1-terra`).
- **Claude Code:** exact accepted unify-provider display name, append ` (unify-chat-provider)`. Usually omits vendor prefixes.
- **OpenAI Codex:** exact accepted unify-provider display name, append ` (unify-chat-provider)`. Usually omits vendor prefixes. The `metadata.models.codex` entry is the catalogue `slug` instead (`gpt-6.2-sol`), never a display name.
- **KiloCode / unify-backed non-Copilot entries:** start from the API/provider display name, **strip** vendor prefixes such as `Anthropic: `, `OpenAI: `, `Google: `, `xAI: `, `MiniMax: `, `Xiaomi: ` unless existing workspace usage shows the prefix is required, then append ` (unify-chat-provider)`.

The same model family can legitimately have different accepted strings across providers — e.g. the Copilot ID `gpt-6-luna` and `GPT-6 Luna (unify-chat-provider)` must not be normalized to match.

| API `name` field | Display name |
| --- | --- |
| `OpenAI: GPT-5.4 Mini` | `GPT-5.4 Mini (unify-chat-provider)` |
| `Anthropic: Claude Sonnet 4.6` | `Claude Sonnet 4.6 (unify-chat-provider)` |
| `xAI: Grok Code Fast 1 Optimized (experimental, free)` | `Grok Code Fast 1 Optimized (experimental, free) (unify-chat-provider)` |
| `Xiaomi: MiMo-V2-Pro (free)` | `MiMo-V2-Pro (free) (unify-chat-provider)` |

### Step B5 — Merge and rank

Combine the filtered lists into a single ordered pool, best first.

- For `FREE` profiles, validated free-capable candidates belong first (top KiloCode free model if genuinely good enough; qualifying multiplier-0 Copilot models).
- For `LOW`/`MEDIUM`/`HIGH` profiles, start with the strongest **paid** coverage in this order when candidates remain after cost filtering: top Claude Code-backed → top OpenAI-backed via Codex → top Copilot not already included. Append a free candidate only when explicitly validated as competitive.
- Within each provider group, sort by specialisation/task fit, then latency (`LOW`→smallest/fastest first, `HIGH`→largest/most capable, `MEDIUM`→neutral), then cost (tie-break only), then recency (GA over preview).

**Count rules:** include ≥1 Claude Code-backed, ≥1 OpenAI-backed via Codex, and ≥1 Copilot model when each still has a candidate after filtering; 0 KiloCode by default for non-`FREE` profiles; take the **top 1–8 models total**. The cap counts the whole pool, Copilot entries included.

**Split the pool:**

| Pool entry | Goes to | Form | Notes |
|---|---|---|---|
| Every Copilot entry, in pool order | `metadata.models.copilot` | Copilot model ID | Not in the comment. Copilot uses the first one the user can access |
| The top OpenAI entry whose `supported_reasoning_levels` include the agent's `reasoning-effort` | `metadata.models.codex` | catalogue slug | Also stays in the comment. A role names one model with no fallback. Omitted for a `FREE` profile (Codex has no free model), so the role runs on the session model |
| Every non-Copilot entry | the candidate comment | display name + ` (unify-chat-provider)` | |

---

### Step C — Write the frontmatter

Write the frontmatter in this order:

1. Under `# Claude Code fields`: `model:`, `effort:`, beside any other Claude keys.
2. Under `# Codex fields`, if present: leave untouched.
3. Under `# Copilot CLI, Pi and Codex fields (rendered by the packer)`: `reasoning-effort:`.
4. The `# unify-chat-provider candidates` comment, before `# Metadata fields`.
5. Under `metadata.models`, beside `modelProfile`: `copilot:` and `codex:`.

```yaml
# Claude Code fields
model: sonnet          # from modelProfile.cost (Step A1)
effort: high           # from modelProfile (Step A2)
# Copilot CLI, Pi and Codex fields (rendered by the packer)
reasoning-effort: high # = effort (Step A3)
# unify-chat-provider candidates — NON-FUNCTIONAL, for reference only.
# Regenerated by meta-update-models from metadata.modelProfile (Part B):
#   - Claude Sonnet 5.5 (unify-chat-provider)
#   - GPT-6.2 Sol (unify-chat-provider)
# Metadata fields — the packer renders `models` for Copilot CLI and Codex
metadata:
  models:
    copilot: [claude-sonnet-5.5, gpt-6.2-sol]   # Part B, Copilot IDs in pool order
    codex: gpt-6.2-sol                          # Part B, top OpenAI entry as a Codex slug
  modelProfile:
    ...
```

Rules:
- `model:` is a bare single value (alias / full ID / `inherit`), **not** a YAML array, and never a Copilot ID: Claude Code would fail the subagent. The gate refuses both.
- `metadata.models.copilot` holds model **IDs** only. The renderer writes it as the Copilot copy's `model:`; no harness reads it from the source.
- `metadata.models.codex` is one OpenAI slug, a string, never a list and never a Claude value: Codex would send it to OpenAI as written. The renderer writes it as the Codex role's `model`; without it the role carries no `model`.
- The comment is a **YAML comment block**, never an active field. Preserve the "NON-FUNCTIONAL, for reference only" label so no future edit promotes it to a live array. Copilot models never appear in it; they live only in `metadata.models.copilot`.
- If an old array-style `model: [...]` exists, replace the whole thing with this shape.
- Do **not** modify any other frontmatter fields. Do **not** remove `metadata.modelProfile` — it is the source of truth for future updates.

**Reasoning output (required):** when reporting to the user, state the resolved `model:`/`effort:`/`reasoning-effort:` and why (which map rows applied), then a brief `+`/`-` justification for each change in `metadata.models.copilot`, `metadata.models.codex` and the comment vs. the previous values, naming any retired model that was replaced.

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
- Part B (illustrative — real IDs come from live docs): the Copilot entries become `metadata.models.copilot`; the top OpenAI coding model becomes `metadata.models.codex` by slug; the top Claude and OpenAI coding models stay in the comment.

**Result:**

```yaml
# Claude Code fields
model: haiku
effort: low
# Copilot CLI, Pi and Codex fields (rendered by the packer)
reasoning-effort: low
# unify-chat-provider candidates — NON-FUNCTIONAL, for reference only.
# Regenerated by meta-update-models from metadata.modelProfile:
#   - Example Claude Coding Model (unify-chat-provider)
#   - Example OpenAI Codex Model (unify-chat-provider)
# Metadata fields — the packer renders `models` for Copilot CLI and Codex
metadata:
  models:
    copilot: [example-copilot-coding-model]
    codex: example-openai-coding-model
```

**Reasoning output:**
- `model: haiku` / `effort: low` / `reasoning-effort: low` — cost `LOW` → `haiku`; non-reasoning, latency `LOW` → `low`.
- `+ example-copilot-coding-model` — coding-specialized Copilot model within the `LOW` band.
- `+ Example Claude Coding Model (unify-chat-provider)` — best low-latency Claude coding fit.
- `+ Example OpenAI Codex Model (unify-chat-provider)` — CODE-specialized over a cheaper generic mini within band; its slug `example-openai-coding-model` is the Codex model, and it supports `low`.
- `- Example Free Model (unify-chat-provider)` — profile is non-`FREE`; free candidate not materially stronger.

## Bulk Updates

To update all supported customization files:

1. List all relevant customization files (`*.agent.md`, `SKILL.md`, `*.prompt.md`, `*.instructions.md`) under `packages/` and `.apm/`, skipping `apm_modules/` and the deploy mirrors (`.claude/`, `.agents/`, `.codex/`, `.github/`). A `modelProfile` inside a fenced example in a reference page is documentation, not a target
2. Keep only files that both contain `metadata.modelProfile` and support the top-level `model` frontmatter field; capture each file's current `model:`/`effort:`/`reasoning-effort:`, `metadata.models` and candidate comment from disk
3. For each target file, run Steps 1, A1–A3, B1–B5, C
4. Re-read or diff every changed file, then run `uv run llmctl-check --repo . --only frontmatter`, before preparing the final response
5. Report a summary table: file → old (model/effort/reasoning-effort) → new (model/effort/reasoning-effort) → Copilot list delta → Codex slug delta → candidate-comment delta

## Constraints

- Always fetch docs fresh for the candidate list — never rely on a cached or remembered model list
- The deterministic fields (`model:`, `effort:`, `reasoning-effort:`) come from the Part A maps and require no fetch
- Preserve all other frontmatter fields exactly as-is
- Never claim a file was "updated" until the edit has been applied and verified on disk
- If a target file changes after the initial read, re-read it before editing
- If any Step B1 web fetch fails, the pool cannot be ranked, so what is written depends only on whether `codex debug models` answers:

  | Local Codex catalogue | Write | Leave unchanged | Report |
  |---|---|---|---|
  | Answers | Part A fields; `metadata.models.codex`, from Steps B3–B5 over the catalogue's OpenAI entries alone, with the cost band inferred from the family's size class | `metadata.models.copilot`, the candidate comment | the failed fetch, and that the Codex slug came from the local catalogue alone |
  | Fails or is not installed | Part A fields | all of `metadata.models`, the candidate comment | the failed fetch and the catalogue error |

- Commit nothing without confirmation. A commit's scope is the one package it touches, or `meta` for the root `.apm/`; a bulk update across packages is one commit per package

## Provider-Specific Considerations

These apply to Part B: the candidate comment and the `metadata.models` entries.

### KiloCode Integration

1. **Pricing Data**: Consult `https://api.kilo.ai/api/gateway/models` for current pricing.
2. **Free-only policy**: Only select models where `isFree=true` or all relevant pricing fields are zero. Never relax KiloCode above free. For non-`FREE` profiles, default to excluding KiloCode entirely; include a free model only when genuinely competitive after the normal filters.
3. **Model Naming**: Derive display names from the API `name` field; strip the vendor prefix (everything up to and including `: `). Do NOT use `id` as the display name. Do NOT invent names.
   - ❌ `corethink:free (unify-chat-provider)` — fabricated
   - ✅ `Example Model (unify-chat-provider)` — from API `name: "Vendor: Example Model"`
4. **Model Compatibility**: code agents → models with `code`/`coder` in id or documented as code-optimized; research agents → larger context + general knowledge; general → balance.
5. **Knowledge Cutoff**: Use `training_date`/`knowledge_cutoff` to apply the `minDate` filter.

### Claude Code Integration

1. **Entitlement check**: Derive available Claude models from user context + current docs. Do not treat GA Claude models as `FREE` unless docs mark them zero-burn.
2. **Model Identification**: Use current Claude model names, appending `(unify-chat-provider)` in the candidate list. (The active `model:` alias is separate — from Part A.)
3. **Task Compatibility**: code → balanced/coding-oriented class before the smallest; research → largest context + strongest reasoning; general → balanced default; interactive/UX/planning → balanced or reasoning class on non-`FREE` MEDIUM/HIGH unless clearly lightweight.

### OpenAI Codex Integration

1. **Entitlement check**: Derive available OpenAI models from user context + current Codex/OpenAI docs. Do not treat GA models as `FREE` unless documented zero-burn through Codex.
2. **Model Identification**: Select from the full OpenAI catalogue available through Codex, not only names containing `Codex`. Append `(unify-chat-provider)` in the comment; `metadata.models.codex` takes the catalogue `slug`. The catalogue carries no prices, so place a model in a cost band by its family's size class, as for Copilot (Step B2), and say the band was inferred.
3. **Task Compatibility**: code → coding-specialized/agentic family first; low latency → lightest that still fits; deep reasoning → strongest within cost tier; reasoning-heavy planning → full reasoning models over mini by default.

### Copilot Integration

1. **Model Identification**: Use model IDs (Step B4), never display names; they land in `metadata.models.copilot`, not in the comment.
2. **Task Compatibility**: code → coding-specialized before generic mini; research → larger context + recent cutoff; general → balance; reasoning-heavy → deep-reasoning models before mini/latency-first variants.
