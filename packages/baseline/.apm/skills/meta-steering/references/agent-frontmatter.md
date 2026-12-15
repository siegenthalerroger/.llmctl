# Agent Frontmatter Reference

**Contents:** [Required Fields](#required-fields) · [Optional Fields](#optional-fields) · [Claude Code-Specific Fields](#claude-code-specific-fields) · [Codex Fields](#codex-fields) · [Minimal Frontmatter Example](#minimal-frontmatter-example) · [Complete Frontmatter Example](#complete-frontmatter-example) · [Validation Rules](#validation-rules) · [Further Reading](#further-reading)

Field-by-field reference for `*.agent.md` frontmatter. Which runtime honours each field, and what APM delivers, is in [frontmatter-deploy.md](./frontmatter-deploy.md#the-matrix); the cross-runtime rules are in [agent-guide.md](./agent-guide.md#cross-tool-compatibility-copilot--claude-code). Verify against the vendor page before relying on a field this page marks as runtime-specific.

## Required Fields

### `description`

**Type:** String. **Required:** everywhere, including on a user-selected agent.

Routing text, not a capability summary. Shape and length: [agent-guide.md, Description length](./agent-guide.md#description-length).

### `name`

**Type:** String. **Required:** by Claude Code; optional on Copilot CLI, VS Code and cloud (defaults to the filename).

Claude Code uses `name` as the agent's **unique identifier** (hooks receive it as `agent_type`, and a name containing `:` is not loaded). Copilot runtimes show it as the display name. Keep it unique, stable and free of `:`; `agents:` lists and delegation prompts refer to it.

```yaml
name: "Security Audit Agent"
```

## Optional Fields

### `tools`

**Type:** Array of strings. **Required:** No (all tools when omitted).

**Dual-deployed files:** follow [agent-guide.md, Tools field](./agent-guide.md#tools-field) — prefer `disallowedTools`, and write `tools` only from Copilot-aliased Claude tool names and MCP tools (`mcp__server`, `mcp__server__tool`). Vocabulary and patterns for Copilot-only files: [agent-tools.md](./agent-tools.md).

### `model`, `effort` and `reasoning-effort`

**Type:** String. **Required:** No.

- **Claude Code** (primary harness): `model` is a single alias (`sonnet`/`opus`/`haiku`/`fable`), a full `claude-…` ID, or `inherit` (default); any other value fails the subagent. `effort` is `low`/`medium`/`high`/`xhigh`/`max`.
- **Copilot CLI** reads the same `model` key: one Copilot model ID or an ordered list, falling back to the session model when none is available, or deselecting the agent under `model-policy: required`. Its effort key is `reasoning-effort` (`none`…`max`). It logs `models`, `reasoningEffort` and `modelPolicy` as unknown and ignores them, though its reference table lists them.
- **Codex** reads `model` from a role TOML: one OpenAI slug, accepted unchecked. Its effort key is `model_reasoning_effort`, taking the levels the model advertises (`low`…`max`, some models `ultra`).
- **Pi** (pi-subagents) takes no model from the agent; its effort key is `thinking` (`off`…`max`).

One `reasoning-effort` reaches Copilot, Pi and Codex, so it has to be a level all three accept: `low`, `medium`, `high`, `xhigh` or `max`, the same scale as Claude's `effort`. The frontmatter gate refuses any other.

**Why `reasoning-effort` is written beside an equal `effort`.** The packer would fall back to `effort`, but `apm install` copies the source to Copilot verbatim, and Copilot reads only `reasoning-effort`. So every agent with an `effort` carries a `reasoning-effort` of the same level; the frontmatter gate warns when it is missing or differs.

The `model` values collide, so the source keeps Claude's value in `model` and the other harnesses' models in [`metadata.models`](#metadatamodels). Which copy each key reaches is the source-key table in [frontmatter-deploy.md](./frontmatter-deploy.md#bundle-renderings). `meta-update-models` writes all of it from `metadata.modelProfile`; the layout is the [complete example](#complete-frontmatter-example).

### `include-custom-instructions`

**Type:** Boolean. **Required:** No (default `false`). **Copilot CLI.**

When the agent runs as a subagent, include the repository's instruction files (`copilot-instructions.md`, `AGENTS.md`, `CLAUDE.md`). Set `true` on every agent whose work depends on repository conventions. Case 2 on Claude Code, which loads CLAUDE.md into subagents by default.

### `target`

**Type:** String. **Required:** No. **Cloud agent; not authored here.**

`"vscode"` or `"github-copilot"`; unset means both. The cloud agent hides an agent whose `target` is `vscode`, and VS Code reads the key only to pick the schema it validates the file against. The Copilot CLI does not read it and the packer drops it. Leave it unset; the frontmatter gate refuses `vscode`, which named the deprecated Local harness.

### Invocation

`infer`, `user-invocable` and `disable-model-invocation`, all booleans, decide who may start an agent. Copilot CLI reads `infer` (default `true`, auto-delegation by the main agent); VS Code and the cloud agent read the other two (`user-invocable`, default `true`, the agent picker; `disable-model-invocation`, default `false`, delegation by other agents). The cloud reference calls `infer` retired and VS Code deprecated, but the CLI still documents it, so a manual-only agent needs both spellings. Claude Code has no subagent equivalent: state the intent in the description.

| Intent | Write | Agents |
|---|---|---|
| Picker and delegation | nothing | Researcher (Advanced), Product Manager, UX Expert |
| Delegation only | `user-invocable: false` | the executors, Explore, Code Reviewer |
| Picker only (user-selected) | `infer: false` and `disable-model-invocation: true` | Plan, Meta Updater |

Use exactly these forms; never write a default value, and never set `disable-model-invocation` on an agent other agents delegate to. Copilot CLI has no key hiding an agent from `--agent`, so "delegation only" holds on VS Code and the cloud agent alone. The packer keeps all three keys in the Copilot copy; no other harness reads them.

### `agents`

**Type:** Array of strings. **Required:** No. **Read by the packer only.**

The subagents this agent hands work to, by their `name`. No harness reads it: VS Code's Copilot harness rejects it. A non-empty list tells the packer the agent delegates on purpose, so its Copilot copy keeps the `agent` tool group even when editing or the shell is denied ([bundle renderings](./frontmatter-deploy.md#bundle-renderings)). Write it only for that.

`handoffs` and `argument-hint` were agent keys of VS Code's Local harness, which is deprecated and "will be removed by February 2027" ([agent harnesses](https://code.visualstudio.com/docs/agents/run/agent-harnesses)); no other target reads them on an agent, and the frontmatter gate refuses them. Name the agent the user should select next in the body instead.

### `license`

Not an agent key on any target. The repository default for `*.md` (CC-BY-SA-4.0) applies; declare a top-level `license` only where an upstream obligation the default cannot satisfy forces another, which this repository's `licences` gate (`llmctl-check-licenses`) enforces. See [provenance.md](./provenance.md).

### `metadata`

**Type:** Object. **Required:** No.

This repository's private conventions. Copilot cloud accepts `metadata` for annotation; other runtimes ignore it.

- `metadata.provenance` — the shared provenance convention; see [provenance.md](./provenance.md).
- `metadata.models` and `metadata.modelProfile` — below.

#### `metadata.models`

**Type:** Object. Per-harness model selections whose values would collide in the shared `model` key. Only the packer reads it, and the frontmatter gate checks it; no harness does. Both entries are written by `meta-update-models`.

- `copilot`: ordered Copilot model IDs (`claude-haiku-4.5`, `gpt-6.2-sol`, not display names), rendered as the `model` list of the agent's Copilot copy. The frontmatter gate refuses anything but a list of IDs.
- `codex`: one OpenAI model slug as Codex's model catalogue lists it (`gpt-6.2-sol`), rendered as the `model` of the agent's Codex role. A role has no fallback list, so it is a string. The gate refuses a list, a display name and any Claude value, which Codex would send to OpenAI as written. Absent, the role carries no `model` and runs on the session model.

#### `metadata.modelProfile`

Declarative capability profile read by the `meta-update-models` skill to resolve `model:`, `effort:`, `reasoning-effort:` and `metadata.models`. Harnesses do not read it. Use it only in files that support a top-level `model` field.

| Field | Allowed values | Semantics |
|---|---|---|
| `specialisation` | `NONE` \| `CODE` \| `REASONING` \| `LONG-CONTEXT` | `CODE` prefers code-optimised models; `REASONING` prefers models labelled for extended reasoning; `LONG-CONTEXT` prefers context windows ≥200K tokens; `NONE` accepts general-purpose models |
| `cost` | `FREE` \| `LOW` \| `MEDIUM` \| `HIGH` | Abstract cost tier; `FREE` means truly zero incremental usage, not subscription-included |
| `latency` | `LOW` \| `MEDIUM` \| `HIGH` | `LOW` selects fastest/smallest models; tie-breaker |
| `minDate` | ISO 8601 date string | Exclude models trained before this date |

The resolution maps and ranking rules live only in `meta-update-models`.

```yaml
metadata:
  modelProfile:
    specialisation: CODE
    cost: LOW
    latency: LOW
    minDate: "2025-01-01"
```

## Claude Code-Specific Fields

Case 2 on Copilot and Codex: author them, and restate any restriction they carry in the body.

### `disallowedTools`

**Type:** Comma-separated string or list. Tools removed from the inherited pool; the dual-deployed way to restrict Claude Code. Resolution order and the spawn allowlist: [agent-guide.md, Tools field](./agent-guide.md#tools-field).

```yaml
disallowedTools: Edit, Write, NotebookEdit  # read-only agent
```

### `permissionMode`

**Type:** String. `default`, `acceptEdits`, `auto`, `dontAsk`, `bypassPermissions`, `plan`; `manual` is an alias for `default` ([sub-agents docs](https://code.claude.com/docs/en/sub-agents)).

### `skills`

**Type:** Array of strings. Injects the full content of each listed skill into the subagent's context at startup. It "controls which skills are preloaded, not which skills the subagent can access": without it, the subagent can still invoke skills through the Skill tool. A skill with `disable-model-invocation: true` cannot be preloaded.

### `memory`

**Type:** String. Persistent memory scope: `user`, `project` or `local`. The main conversation's auto memory is never loaded into a subagent.

### `hooks`

**Type:** Object. Lifecycle hooks scoped to the subagent. VS Code's Copilot harness and the Copilot CLI read an agent-scoped `hooks:` in Copilot's schema. See the `meta-harness` skill.

### `mcpServers`

**Type:** Object. MCP servers available to the subagent, by name or inline definition.

### Other Claude Code fields

- `maxTurns` (number): maximum agentic turns before stopping
- `background` (boolean): keep the subagent in the background; background subagents get a reduced built-in tool set. Background is the default: with nothing configured, a subagent other than `web-fetch` that Claude spawns from the main conversation starts in the background
- `autoCompactWindow` (number, at least 100000): lower the auto-compact window for this subagent (v2.1.296)
- Plugin agents in a subfolder register with the folder in their name: `agents/review/security.md` in plugin `my-plugin` is `my-plugin:review:security`. Project and user subfolders do not change the name
- `omitClaudeMd` (boolean): launch without user, project and local CLAUDE.md files
- `isolation` (`worktree`): run in a temporary git worktree
- `color`, `initialPrompt`, `experimental` — see the [sub-agents docs](https://code.claude.com/docs/en/sub-agents)

## Codex Fields

APM 0.39.2 to 1.0.0 compile an agent to TOML carrying `name`, `description`, `model`, `model_reasoning_effort` and the body as `developer_instructions`. Codex parses `sandbox_mode` and `mcp_servers` in a role file but they "don't override the parent configuration" ([Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)); APM drops them anyway. A Claude alias in `model` (`haiku`, `sonnet`, `opus`) reaches the TOML as written, with an install warning, and Codex does not recognise Claude models; what Codex then does with it is not established. Author a control the agent depends on (typically `sandbox_mode: read-only`) in source as case 2, with a YAML comment that APM does not deliver it, and restate it in the body.

The packer writes a complete role into the marketplace bundle instead ([bundle renderings](./frontmatter-deploy.md#bundle-renderings)): `model` from [`metadata.models.codex`](#metadatamodels), `model_reasoning_effort` from `reasoning-effort` (else `effort`), and `sandbox_mode` from the source's own value, else `read-only` when Edit and Write are denied. The gate refuses a `sandbox_mode` other than `read-only`, `workspace-write` or `danger-full-access`. Codex 0.172.0 loads the role but runs a spawned role in its parent's sandbox (openai/codex#45482), so on Codex the read-only sentence in the agent body is still the only thing that stops writes.

## Minimal Frontmatter Example

```yaml
---
name: "Security Auditor"
description: "Scans code for OWASP vulnerabilities before merges. Use before approving a PR that touches auth or input validation. Not for fixing what it finds — use security-fixer."
---
```

## Complete Frontmatter Example

A dual-deployed read-only agent. This is the template: blocks grouped by who reads each key, in this order, with only the blocks the agent needs.

```yaml
---
name: "Security Audit Agent"
description: "Scans code for OWASP vulnerabilities (injection, XSS, auth flaws) before merges and deployments. Use before approving a PR that touches auth, input validation or dependencies. Not for fixing what it finds — use security-fixer."
# Invocation (decision table: meta-steering agent-frontmatter.md#invocation)
user-invocable: false
# Rendered per harness by the packer
include-custom-instructions: true
disallowedTools: Edit, Write, NotebookEdit
reasoning-effort: high
sandbox_mode: read-only   # Codex role only; `apm install` does not deliver it
# Claude Code fields
model: sonnet
effort: high
permissionMode: plan   # ignored on a plugin agent; applies through apm install
# Metadata fields — the packer renders `models` for Copilot CLI and Codex
metadata:
  models:
    copilot: [example-copilot-model-id]
    codex: example-openai-slug
  provenance:
    authoritativeSpec:
      - "https://code.claude.com/docs/en/sub-agents"
      - "https://code.visualstudio.com/docs/agent-customization/custom-agents"
  modelProfile:
    specialisation: REASONING
    cost: MEDIUM
    latency: MEDIUM
    minDate: "2025-01-01"
---
```

No `tools:`, no `target:`, no `license:`. The body must say "Read-only: never create, edit or delete files", for the reasons in [bundle renderings](./frontmatter-deploy.md#bundle-renderings): `apm install` delivers no rendering, and neither a shell nor a spawned Codex role is covered.

## Validation Rules

The frontmatter gate (`llmctl-check-frontmatter`) enforces rules 3, 4 and 5; the rest are review.

1. **description**: present, single-line, shaped per [agent-guide.md](./agent-guide.md#description-length)
2. **name**: present, unique, no `:`
3. **tools** / **disallowedTools**:
   - `tools`: absent in a dual-deployed file, or only Copilot-aliased Claude tool names and MCP tools
   - `disallowedTools`: every entry mapped
   - a denied single MCP tool of a server the Copilot copy grants whole (`s/*`) is a warning: Copilot drops that server
4. **model** / **effort** / **reasoning-effort** / **metadata.models**: resolved by `meta-update-models` from `metadata.modelProfile`
   - `model`: a Claude alias, `claude-…` ID or `inherit`
   - `effort` / `reasoning-effort`: the same level, one every harness accepts (`low`…`max`)
   - `metadata.models.copilot`: a list of Copilot model IDs
   - `metadata.models.codex`: one non-Claude OpenAI slug
   - **sandbox_mode** (authored): `read-only`, `workspace-write` or `danger-full-access`
5. **handoffs**, **argument-hint**, `target: vscode`: absent
6. **infer**, **user-invocable**, **disable-model-invocation**: one row of the [invocation table](#invocation), matching the description's invocation claim

## Further Reading

- [agent-guide.md](./agent-guide.md) - cross-runtime rules and the `tools:` case 3
- [agent-tools.md](./agent-tools.md) - tool vocabulary and patterns
- [agent-subagent.md](./agent-subagent.md) - sub-agent orchestration
- [frontmatter-deploy.md](./frontmatter-deploy.md) - what APM delivers per target
