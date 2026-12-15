# Frontmatter Across Harness and Deployer

**Contents:** [Three layers, not two](#three-layers-not-two) · [Classify every key](#classify-every-key) · [Degrade gracefully](#degrade-gracefully) · [The matrix](#the-matrix) · [Deployer caveats](#deployer-caveats) · [Bundle renderings](#bundle-renderings) · [Session-level permissions](#session-level-permissions) · [Upstream trackers](#upstream-trackers)

Whether a frontmatter key does anything is decided in three places. Author against the first; record the second as a caveat; never let the third leak into the source.

## Three layers, not two

| Layer | Question it answers | Source of truth |
|---|---|---|
| **Harness spec** | Is this key valid, and what does it do? | The vendor page cited under `authoritativeSpec` |
| **Deployer** | Does the key reach the harness at all? | APM's per-primitive pages, its source, and a probe |
| **This repo** | What does the author intend? | The source file under `packages/*/.apm/` |

"The harness ignores unknown keys" is a claim about layer 1 and says nothing about layer 2. APM filters or reshapes frontmatter per target **before** the harness reads the file, so a key can be valid for the harness and still never arrive.

The deployer layer has two routes. `apm install` copies a file to each target. **The packer** (`llmctl-pack-marketplace`) builds the marketplace: each **bundle** (one per package) carries, beside APM's Claude layout, a copy of every agent rendered per harness, and the marketplace root is the Pi package (see [Bundle renderings](#bundle-renderings)). **The frontmatter gate** (`llmctl-check-frontmatter`) checks the source against what the packer can render. Where a key collides between harnesses, the bundle is the route on which each harness gets its own value:

```mermaid
---
title: Which agent copy each harness reads, per route
config:
  theme: base
---
flowchart LR
    accTitle: Which agent copy each harness reads, per route
    accDescr {
      apm install copies the source agent verbatim to Claude Code and Copilot CLI and writes a Codex TOML.
      The packer keeps APM's Claude copy and adds a Copilot copy, a Codex role file no build reads yet, and a Pi copy.
    }
    src["*.agent.md (source)"] --> apm["apm install: per-target copy"]
    src --> pack["the packer: per-harness rendering"]
    apm --> c1[".claude/agents/ → Claude Code, verbatim"]
    apm --> g1[".github/agents/ → Copilot CLI, verbatim"]
    apm --> x1[".codex/agents/*.toml → Codex: name, description, model, effort, body"]
    pack --> c2["agents/ → Claude Code, APM's copy unchanged"]
    pack --> g2["com.github.copilot/agents/ → Copilot CLI"]
    pack --> x2["com.openai/agents/*.toml → no Codex build yet"]
    pack --> p2["pi/agents/ → pi-subagents, marketplace route only"]
```

**Author against the harness specs, not against the deployer.** APM is how this repository deploys today. Its gaps are not the authoring standard. Where the harness spec and the deployed result disagree, the spec wins for authoring and the gap becomes a documented caveat. The reverse never applies.

## Classify every key

For each key and each target the file deploys to, decide which case applies. The matrix's **Case** column uses exactly these values.

| Case | What happens on this target | Action |
|---|---|---|
| **1** | Valid and acted on | Author it |
| **2 (stripped)** | Valid on at least one deployed target; APM removes it before this target reads the file | **Author it anyway**; restate its intent in the body |
| **2 (ignored)** | Valid on at least one deployed target; it arrives here and this harness disregards it with no side effect | **Author it anyway** |
| **3** | Reaches this target and breaks or degrades it (observed) | Omit it, write down why in the guidance, link the tracker |
| **deployer input** | Read only by APM, which generates a harness key from it: `applyTo` → `paths` for Claude rules, `input` → `arguments` for Claude commands | Author it wherever that generation is wanted |
| **unestablished** | No documentation or probe settles the effect | Treat as case 2 |
| **n/a** | The type is not deployed to this target | Nothing to author |
| **Not a key** | Valid for **no** target and read by no deployer | Do not author it; express the intent in the body |

- **Case 2 is the default and the safe one.** A stripped or ignored key costs only that it did nothing on that one target. Deleting it from the source loses author intent, degrades every target that honours it, and silently stays lost after the deployer closes the gap.
- **A dropped-keys warning is not a licence to delete.** `apm install --verbose` lists them ("frontmatter keys not supported for claude commands and were dropped: …"). That describes layer 2. Check each named key against layer 1 before touching it.
- **Case 3 needs an observed failure, not a suspicion.** Record the error text or the documented behaviour, the harness version, and the tracker. Suspected harm is `unestablished`, and `unestablished` is treated as case 2.
- **Do not merge case 2 into case 3.** The case 3 on record for the deployed repo is [`tools:` on a dual-deployed agent](./agent-guide.md#tools-field): omit it unless every entry is a Claude Code tool name that Copilot documents as an alias, or an MCP tool.
- **Unknown-key behaviour differs per harness, type and distribution path.**
  - Claude Code documents "any other field is ignored without an error" for rules; skills and commands are observed to behave the same. It **skips** a subagent file whose YAML is malformed, and loads a rule with malformed YAML as if it had no `paths`, which makes it always-on.
  - claude.ai skill upload, the Skills API and `package_skill.py` hard-fail on any top-level key outside the Agent Skills spec ("Unexpected key(s) in SKILL.md frontmatter"). For a skill distributed that way, Claude Code-only keys (`when_to_use`, `hooks`, `effort`, `context`, …) are case 3 **on that path**, while staying case 1 for the APM-deployed copy.
  - GitHub documents particular ignored cloud-agent fields (`argument-hint`, `handoffs`), not a general unknown-key policy for every Copilot runtime. Missing CLI documentation is `unestablished`, not evidence of case 3.
  - The agentskills.io reference validator rejects extra fields; that does not establish runtime loading behaviour.

## Degrade gracefully

Where a key is case 2 on a target, express its behavioral intent a second time somewhere that survives stripping: body prose, an explicit relative link to a skill, or an instruction. Keep the valid source key. Distinguish a usable behavioral fallback from a runtime capability the deployed artifact no longer has.

- **This is deliberate, not redundancy.** Declare the better mechanism and stay correct when only the lesser one arrives. A reviewer who "tidies" the body copy away breaks the stripped target.
- **Binding a skill from a prompt has no frontmatter form on any current target**, so the body link is the only binding, not the fallback. `skills:` exists only on *agents* (Claude Code subagents, and Copilot custom agents, which preload the listed skills). VS Code prompt files and Claude commands do not document it (see the matrix). The pattern to write on purpose is: *load the `[skill-name](../skills/skill-name/SKILL.md)` skill before anything else*, as a relative link in the body.
- **Behavioral fallback:** for a prompt's stripped `tools` (and `agent` on a target that drops it), describe the role, required capabilities and confirmation policy in the body. This guides the model; it does not select an agent or enforce a tool allowlist.
- **Execution controls need a native mechanism.** A description cannot enforce `disable-model-invocation`, and an agent body cannot choose its executing model, effort or sandbox. Record the lost control and the supported harness configuration, spawn parameter or deployment fix needed when correctness depends on it. For example, use the harness's sandbox configuration for a Codex agent whose authored `sandbox_mode` APM strips. Do not claim prose restores the control or rely on it as a permission boundary.
- **Loss remains case 2.** Keep the source field and supplementary intent; describe the deployment limitation explicitly. It becomes case 3 only if a field reaches the harness and an observed failure demonstrates harm, not merely because an intended control was stripped. See [Claude invocation controls](https://code.claude.com/docs/en/skills) and [Codex agent configuration](https://learn.chatgpt.com/docs/agent-configuration/subagents).

## The matrix

Established on 2026-11-30 against APM 0.39.2 (`7c7f799`) with a scratch-package probe (one file per type declaring the union of every harness's keys, deployed per target, then authored and deployed frontmatter diffed). Re-run on 2026-12-14 against APM 0.40.3 (`83e9aff`): every claude, copilot, codex and agent-skills output was byte-identical to 0.39.2's, and the new `pi` target was added. Re-run on 2026-12-19 against APM 1.0.0 (`0bed940`): every claude, copilot, codex and agent-skills output was byte-identical to 0.40.3's, and `pi` prompts changed (see the row). `vscode` remains a deprecated alias for `copilot`; `--target agents` was removed in 1.0.0.

The agent rows for Claude Code, Copilot CLI, Codex and Pi were re-established on 2026-11-30 by **running** each harness against packed bundles, not from documentation: Claude Code 2.1.332, Copilot CLI 1.0.117, Codex 0.172.0, Pi 1.7.0 with pi-subagents 0.90.0. Where a vendor page and the running harness disagreed, the row records what the harness did.

**Copilot authoring baseline: Copilot CLI.** For new Copilot behavior, use only fields documented by the CLI-specific references below. VS Code and cloud rows record compatibility, not additional fields to introduce for new Copilot authoring. Preserve existing keys valid on another deployed target; a CLI baseline is not a reason to strip them. Future convergence is an authoring preference, not an established runtime fact. An APM target name selects output paths, not a single Copilot runtime contract.

The validity and classification columns were refined against vendor documentation on 2026-09-24; the deployment probe above was not repeated for each runtime. The same APM output can have different effects in the CLI, VS Code's Copilot harness and cloud.

| Type × target — keys valid per harness spec | Keys surviving `apm install` | Case | Established by |
|---|---|---|---|
| Skill → claude (`.claude/skills/`): `name` `description` `when_to_use` `argument-hint` `arguments` `disable-model-invocation` `user-invocable` `allowed-tools` `disallowed-tools` `model` `effort` `context` `agent` `background` `hooks` `paths` `shell` `metadata` `license` `compatibility` | **All keys, byte-for-byte** | 1 for behavioral keys; 2 (ignored) for runtime-inert `metadata`, `license`, `compatibility` and foreign fields | [Claude skills](https://code.claude.com/docs/en/skills), APM doc, probe |
| Skill → copilot, CLI baseline (`.agents/skills/`): `name` `description` `argument-hint` `allowed-tools` `user-invocable` `disable-model-invocation` `license` | All keys, byte-for-byte | 1 for documented behavior (`allowed-tools` pre-approves use, not a denylist); 2 (ignored) for `license`; unestablished for foreign keys | [CLI reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference), [CLI skills](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills), APM doc, deployment probe |
| Skill → copilot, VS Code compatibility: `name` `description` `argument-hint` `user-invocable` `disable-model-invocation` experimental `context` | Same skill output | 1 for documented fields; unestablished otherwise. Do not assume CLI supports `context: fork` | VS Code vendor doc, same APM deployment |
| Skill → codex (`.agents/skills/`): reads `name` `description` `metadata.short-description`. Behavior sidecar is `agents/openai.yaml`, not frontmatter | All keys, byte-for-byte | 1 for discovery fields; 2 (ignored) for other frontmatter (per Codex source) | Vendor doc, Codex source, probe |
| Skill → pi (`.agents/skills/`): `name` `description` `disable-model-invocation`, plus spec `license` `compatibility` `metadata` and `allowed-tools` (parsed, ignored) | All keys, byte-for-byte | 1 for `name`, `description`, `disable-model-invocation`; 2 (ignored) for the rest | [Pi skills](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md), probe on APM 0.40.3 |
| Skill → agent-skills (`.agents/skills/`): spec `name` `description` `license` `compatibility` `metadata` (string→string) experimental `allowed-tools` | All keys, byte-for-byte | unestablished: depends on the consumer; spec validity is not proof of a behavioral effect | Agent Skills spec, probe |
| Agent → claude (`.claude/agents/`): `name` `description` `tools` `disallowedTools` `model` `permissionMode` `maxTurns` `skills` `mcpServers` `hooks` `memory` `background` `omitClaudeMd` `autoCompactWindow` `effort` `isolation` `color` `initialPrompt` `experimental` | **All keys, verbatim** | 1 for supported fields; 2 (ignored, debug-log warning only) for foreign fields; **3 for `tools:` unless every entry is a Claude Code tool name Copilot documents as an alias or an MCP tool**; **3 for any `model` that is not a Claude alias, `claude-…` ID or `inherit`** (observed: the subagent fails with `model_not_found`, no fallback). On a plugin agent `permissionMode`, `hooks`, `mcpServers` and `initialPrompt` are ignored with a warning | Claude vendor doc, APM doc and source, probe, run on 2.1.332 |
| Agent → copilot, CLI baseline (`.github/agents/`, a plugin's `com.github.copilot/agents/`): `description` required; `name` `include-custom-instructions` `infer` `user-invocable` `disable-model-invocation` `mcp-servers` `model` (one ID or an ordered list) `model-policy` `reasoning-effort` `tools` `strict-tools-list` | `apm install`: all keys, verbatim; the CLI also discovers `.claude/agents/`, and `.github/agents/` wins at the same level. Marketplace bundle: the [rendered copy](#bundle-renderings), which keeps only these keys, writes its own `tools` and no `strict-tools-list` | 1 for these. 2 (ignored, logged as "unknown field ignored") for everything else, including `models`, `reasoningEffort` and `modelPolicy` despite the reference table, and every Claude key. A Claude alias in `model` falls back to the session model with a notice; `model-policy: required` with no available model deselects the agent. `tools` without `strict-tools-list` already withholds the groups it omits. A plugin agent's ID is `<plugin>:<file stem>` and is offered beside a built-in of the same name | [CLI reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference), [CLI agents](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli), [CLI changelog](https://github.com/github/copilot-cli/blob/main/changelog.md), run on 1.0.117 |
| Agent → copilot, VS Code compatibility (Copilot harness): `name` `description` `tools` `model` `user-invocable` `disable-model-invocation` `target` (`vscode`/`github-copilot`, read for editor validation only) `hooks`; `handoffs`, `agents` and `argument-hint` rejected | Same agent output; VS Code also discovers `.claude/agents/` | 1 for supported fields in the named runtime; 2 (ignored) for `mcp-servers` in IDE agents; unestablished for foreign keys and for duplicate handling | VS Code agent doc, GitHub configuration reference, same APM deployment |
| Agent → copilot, cloud compatibility: `name` `description` `target` `tools` `model` `disable-model-invocation` `user-invocable` `mcp-servers` `metadata` | Same agent output | 1 for supported fields; 2 (ignored) for documented `argument-hint` and `handoffs`; unestablished for other keys | GitHub configuration reference, same APM deployment |
| Agent → codex (`.codex/agents/*.toml`): TOML `name` `description` `developer_instructions` required, plus model settings (`model`, `model_reasoning_effort`, `model_reasoning_summary`, `model_verbosity`) and capability switches (`features.shell_tool`, `features.apps`, `features.plugins`, `features.memories`, `features.request_permissions_tool`, `skills.config`) | `apm install`: `name`, `description`, `model`, `model_reasoning_effort`; body → `developer_instructions`. Other frontmatter dropped, with a warning naming each field. A Claude alias in `model` is kept as written, with a warning. Marketplace bundle: the [rendered role](#bundle-renderings) in `com.openai/agents/`, which no Codex build reads, because a Codex **plugin** carries no agents | 1 for `model` and `model_reasoning_effort` (observed: the role ran on its own model and effort), but only for a model Codex has catalogue metadata for, and project roles load only in a trusted project. A Claude alias in `model` loads unchecked and is announced as the role's fixed model. **2 (ignored) for `sandbox_mode`**: the role file loads, but a spawned role runs with the parent's sandbox (documented since: `sandbox_mode`, `approval_policy`, `model_provider` and `mcp_servers` "don't override the parent configuration when placed in a custom agent file"; observed: a `read-only` role wrote a file under a `workspace-write` parent; Codex re-applies the parent's permission profile after the role layer, openai/codex#45482). Per-role `plugins."<plugin>".mcp_servers` policies load; their enforcement is unestablished (openai/codex#40130 reports them broken). Keep valid native controls in source; prose cannot restore their runtime effects | Vendor doc, APM doc and source, Codex source, probe, run on Codex 0.172.0 |
| Agent → pi, via pi-subagents (`pi/agents/` at the marketplace root): `name` `description` `model` `thinking` `tools` `excludeTools` `skills` `inheritSkills` `inheritProjectContext` | Marketplace only: the [rendered copy](#bundle-renderings). `model` is left out, because a Pi model ID depends on the user's provider | 1 for the rendered keys (observed: discovered with these values, `excludeTools` enforced, a `tools` entry `mcp:server/tool` enforced). With Pi's built-in MCP a subagent gets only the MCP tools its `mcp:` entries select, none otherwise, and a selected server the user has not configured fails the launch. Core Pi has no agents | [pi-subagents docs](https://github.com/nicobailon/pi-subagents/blob/main/docs/agents.md#mcp-tools), run on Pi 1.7.0 / pi-subagents 0.90.0 |
| Agent → agent-skills: no agent contract | Not deployed | n/a | Probe |
| Agent → pi (`apm install --target pi`): core Pi has no agents | Not deployed, with a warning | n/a | Probe on APM 0.40.3 |
| Instruction → claude (`.claude/rules/`): `paths` only (YAML list or comma-separated string) | `paths` **generated from `applyTo`**; authored `paths` overwritten; other fields dropped; no `applyTo` → no frontmatter | deployer input for `applyTo`; 1 for the generated `paths`; 2 (stripped) for authored `paths`, `name`, `description` | [Claude rules](https://code.claude.com/docs/en/memory), APM source, probe |
| Instruction → copilot, CLI baseline (`.github/instructions/`): `applyTo` as comma-separated globs; `excludeAgent` (`code-review`/`cloud-agent`) | All keys, verbatim | 1 for `applyTo`; `excludeAgent` is documented on the CLI page, which also ignores a file with `excludeAgent: "cloud-agent"`; 1 for `paths` on a `.claude/rules/` file, which the CLI reference documents beside `applyTo`; unestablished for `name` and `description`. Do not assume description-based activation | [CLI instructions](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions), APM doc, deployment probe |
| Instruction → copilot, compatibility: VS Code `applyTo` (comma-separated globs) `name` `description`; GitHub `applyTo` `excludeAgent` | Same instruction output; VS Code also reads `.claude/rules/` | 1 per documented runtime; unestablished for duplicate handling when both directories are deployed | VS Code and GitHub instruction docs, same APM deployment |
| Instruction → codex: `AGENTS.md` has no frontmatter and no path scoping | Not installed. `apm compile --target codex` consumes all frontmatter and turns `applyTo` into a "Files matching" heading plus directory placement | 2 (stripped) for every key (scoping degrades to prose) | Vendor doc, APM doc, probe |
| Instruction → pi: `AGENTS.md` has no frontmatter | Not installed. `apm compile --target pi` writes `AGENTS.md` as for Codex, `applyTo` becoming a "Files matching" heading | 2 (stripped) for every key | Probe on APM 0.40.3 |
| Instruction → agent-skills: no instruction contract | Not deployed | n/a | Probe |
| Prompt → claude (`.claude/commands/`): skill schema except `name` and `paths` | `description` `allowed-tools` `model` `argument-hint` `when_to_use` `disable-model-invocation` `user-invocable` `disallowed-tools` `effort` `context` `agent` `background` `shell`; `input` becomes `arguments` plus a generated hint, and an authored `arguments` survives only without `input`. Inline `hooks` withheld with a warning; others, `license` and `metadata` included, dropped silently (listed under `--verbose`) | 1 for delivered fields; deployer input for `input`; 2 (stripped) for `hooks` and other valid fields; `skills` is not a prompt key | Claude vendor doc, APM doc and source, probe |
| Prompt → copilot, CLI baseline: native `.claude/commands/*.md` accepts `argument-hint` `description` `allowed-tools` `disable-model-invocation`; filename supplies name | The `claude` target's `.claude/commands/` output, when deployed, carries `description` `argument-hint` `allowed-tools` `disable-model-invocation` (+`model` and the other Claude command keys). The `copilot` target writes `.github/prompts/` | 1 via `.claude/commands/`, `disable-model-invocation` included; the CLI does not load `.github/prompts/` (GitHub's [customization cheat sheet](https://docs.github.com/en/copilot/reference/customization-cheat-sheet) marks prompt files unsupported on the CLI). Author new CLI workflows as skills | [CLI reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference), APM doc and source, deployment probe |
| Prompt → copilot, VS Code: only the deprecated Local harness loads `.github/prompts/` ("Prompt files run only in Local harness sessions"; removal "by February 2027") | All keys, verbatim | n/a | VS Code prompt doc, APM doc, probe |
| Prompt → codex: deprecated native custom prompts in `~/.codex/prompts/` accept `description` `argument-hint` | No prompt artifact or frontmatter deployed by APM | 2 (stripped): valid native fields are not delivered; preserve them in source. Use skills for workflows distributed to Codex through APM | [Codex custom prompts](https://learn.chatgpt.com/docs/custom-prompts), APM source, deployment probe |
| Prompt → pi (`.pi/prompts/`): prompt templates read `description` and `argument-hint` | The shared command allowlist only: `description` `argument-hint` `allowed-tools` `model`. Since APM 1.0.0 `input` produces nothing (no `arguments`, no generated `argument-hint`) and `${input:name}` is kept as written, with a warning; 0.40.3 turned them into `arguments` and `$name`. Claude Code's own command keys are dropped | 1 for `description` and `argument-hint`; 2 (ignored) for the rest. **3 for a named `$name` or an `${input:name}` in the body**: Pi substitutes only `$1`…, `$@`, `$ARGUMENTS` and their `${…:-default}` forms, so either reaches the model as literal text. Write `$ARGUMENTS`, which Claude Code also substitutes; a bare `$1` is not portable, because Pi counts from 1 and Claude Code from 0 (`$0` is its first argument) | [Pi prompt templates](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/prompt-templates.md), probe on APM 1.0.0 |
| Prompt → agent-skills: no prompt contract | Not deployed | n/a | Probe |

**Documentation conflicts.** The CLI reference's frontmatter table lists `models`, `modelPolicy` and `reasoningEffort`; CLI 1.0.117 logs all three as unknown and reads `model` as a list, `model-policy` and `reasoning-effort` instead, as its changelog and its custom-agent how-to say. Follow the running CLI. The CLI reference documents agent `infer` (default true); the shared cloud configuration reference calls it retired. Follow the CLI reference for the CLI baseline and do not claim retirement across runtimes. The CLI instruction references disagree on absolute imports; use repository-contained relative imports until that conflict is resolved. The CLI agent fields (`model`, `model-policy`, `reasoning-effort`, `include-custom-instructions`) are owned by [agent-guide.md's CLI contract](./agent-guide.md#tool-specific-fields).

**Codex role files are strict**: a role TOML is parsed with `deny_unknown_fields`, so one unknown key drops that whole role with a startup warning while the others load (openai/codex `agent-roles/src/agent_role_config.rs` at rust-v0.177.4; observed: a role with an extra key was absent from `codex debug prompt-input`). Render only keys Codex reads.

Established by running the CLI: it ignores and logs every agent key it does not read, and it does **not** load a plugin's `com.github.copilot/rules/` (1.0.117), though its plugin reference names that location. Re-checked on 1.0.125 (2026-12-14) with `copilot instruction list`, which listed repository instructions and `.claude/rules/` files but no rule from an installed plugin, whether the rule carried `alwaysApply`, `globs`, `applyTo` or no frontmatter; the CLI changelog (1.0.106) describes plugin rules keyed on `globs` and `alwaysApply`, so the loader exists and what it needs is not established. The CLI also reads agent `skills`, agent-scoped `hooks` and `deferred-tool-loading`, which are missing from its reference table (changelog 1.0.108, 1.0.97, 1.0.52). Not established: unknown-key behavior in Copilot runtimes other than the CLI; CLI loading of APM's `.github/prompts/` output; how VS Code and the CLI resolve the same agent or rule arriving from both `.github/` and `.claude/`; unknown-key handling in `agents/openai.yaml`; the `-g` user-scope deploy. The deployment probe did not test runtime loading or resolve conflicts between vendor pages. None of these gaps is evidence of case 3.

## Deployer caveats

**Agents are copied, commands are filtered.** This asymmetry is why intuition from one type transfers wrongly to the other.

- **Agents:** copied verbatim to claude and copilot (also cursor, opencode, grok-build). The exceptions are Codex, which keeps `name`, `description`, `model` and `model_reasoning_effort` in TOML, and Kiro, which keeps `description`, `model` and `tools`. One agent file therefore delivers the *same* value of a shared key to both Claude and Copilot, which is exactly why a `tools:` value rarely suits both.
- **One source, several discoveries.** VS Code and the Copilot CLI also read `.claude/agents/`, both read `.claude/rules/` (the CLI since 1.0.89, delivering a path-scoped rule when a matching file is read or edited), the CLI reads `.claude/commands/` and `.claude/CLAUDE.md` (1.0.115), and both Claude Code (by default only when no `CLAUDE.md`, `.claude/CLAUDE.md` or `CLAUDE.local.md` exists) and the CLI read `AGENTS.md`. A dual deploy is therefore discovered twice by Copilot runtimes, and `apm compile` output can double-load next to `.claude/rules/`. The CLI gives `.github/agents/` precedence at the same level; VS Code's duplicate handling is not established.
- **Prompts → commands:** a fixed allowlist (`description`, `allowed-tools`, `model`, `argument-hint`, `input`, plus camelCase aliases) for every target using the shared command transformer: claude, cursor, grok-build, pi, and opencode and windsurf (`workflows/`) through the same code path. Since APM 1.0.0 only `claude` turns `input` into `arguments` with a generated `argument-hint`; the others write neither. The `claude` target alone also keeps Claude Code's own command keys (`when_to_use`, `disable-model-invocation`, `user-invocable`, `disallowed-tools`, `effort`, `context`, `agent`, `background`, `shell`) and withholds inline `hooks` with a warning. Gemini gets a separate TOML writer. Copilot receives the prompt verbatim.
- **`${input:…}` rewriting is conditional.** For the `claude` target APM rewrites `${input:name}` to `$name` whenever the prompt declares an `input:` key, whether or not it lists `name` (probed on 0.40.3 and 1.0.0), and only the placeholder-free form. Since APM 1.0.0 opencode gets `$1`…`$n` in `input:` order instead, unless the body already uses `$1` or `$ARGUMENTS`, and cursor, grok-build, windsurf and pi keep `${input:name}` as written, with a warning. `${input:name:placeholder}` and VS Code context variables (`${selection}`, `${file}`, …) reach the Claude command as literal text. Claude binds `arguments` by position, so `$name` receives one whitespace-separated token, not free text.
- **Links:** APM rewrites a relative body link that resolves into a package. Since 0.39.4 a link to a sibling skill points at the deployed skill copy (`../skills/<name>/SKILL.md` from a Claude command, checked on 0.40.3); 0.39.2 pointed it into `apm_modules/`. Other relative links are copied unchanged and break at the deployed location; link repository files by URL or by name instead.
- **Instructions → Claude rules:** always write `applyTo` on a scoped instruction. APM builds Claude's `paths` from `applyTo` alone, so an instruction carrying only `paths` deploys with no frontmatter and becomes **always-on** in Claude Code. Keep `paths` too, aligned with `applyTo`, because it is the valid key for Claude Code's own `.claude/rules/` and VS Code's reading of that directory.
- **`applyTo: "**"` is not always-on in Claude Code.** A path-scoped rule loads "when Claude reads files matching the pattern", so a `**` rule stays absent until the first file read. The only unconditional Claude rule APM can produce is one without `applyTo`, which in turn is not auto-applied by VS Code or the CLI; put always-on Copilot content in `copilot-instructions.md` or `AGENTS.md`.
- **APM deploys skills, agents and compiled instructions to Codex, but no prompts.** Codex's deprecated native prompt support is a separate harness capability.
- **Skills are the only type that arrives identically on every target.** Where one file must behave the same everywhere, a skill is the most faithful carrier.

## Bundle renderings

APM will not translate a key per target (microsoft/apm #3324 for `model`, #2483 for OpenCode's tools and model, #2108 for agent semantics, all declined), so the packer does it for the marketplace route, from the same source file. Each bundle carries:

| Harness | Reads | Output path |
|---|---|---|
| Claude Code, Desktop, Cowork | `.claude-plugin/plugin.json` | APM's layout (`agents/`, `skills/`, `commands/`, `hooks/`); agents naming a bundled MCP server also get its plugin tool name (below) |
| Copilot CLI and app | root `plugin.json` (Agent Plugins 1.0.0, preferred over `.claude-plugin/`), `mcp.json` | `com.github.copilot/agents/<stem>.agent.md`; `rules/` (copies); prompts as skills (below); `hooks/hooks.json`, APM's packed hooks in Copilot's format (`onFailure` dropped: Copilot has no such field, and its timeouts fail open), the only place Copilot reads a bundle's hooks once it declares the Agent Plugins schema |
| Codex | the same root manifest (its `interface` and `hooks` under `extensions.com.openai`), else `.codex-plugin/plugin.json` | Skills and MCP as packed; APM's packed Claude-format `hooks.json`, declared to Codex by `extensions.com.openai.hooks`, which Codex reads unchanged; `com.openai/agents/<stem>.toml`, which no Codex build reads: plugins cannot carry agents yet (openai/codex#18988, #18308). Until then a user copies a role file into `.codex/agents/` from the marketplace root's `codex/agents/`, where every role sits at a path that does not change between releases, marked with its plugin, version and content hash |
| Pi | the marketplace root's `package.json` | Every bundle's skills and commands, by glob; `pi/agents/<stem>.md` for pi-subagents; `pi/extensions/<plugin>.ts`, one generated extension per bundle carrying its always-on instructions, MCP servers and command hooks ([meta-harness hooks](../../meta-harness/references/hooks.md#pi-through-the-marketplace-extension)) |

**Prompts become skills for the harnesses without a command path.** Codex under a root Agent Plugins manifest loads only `./skills` and `./mcp.json`, and VS Code reads no prompt files from a plugin, so the packer writes each packed command as `skills/<name>/SKILL.md` too, `<name>` being the file stem, the identity the command path uses (a frontmatter `name` is ignored): `name`, `description`, `argument-hint`, `license` and `metadata` kept, `disable-model-invocation: true` added, `agent` and `skills` dropped, links rewritten, and `$ARGUMENTS` left as written. Codex ignores that key, so the skill also gets an `agents/openai.yaml` with `policy.allow_implicit_invocation: false`, which leaves it out of the model's catalogue (openai/codex `skills/src/metadata.rs`, `ext/skills/src/provider/host.rs`). The copy reaches every harness that reads `skills/`:

| Harness | Gets | Duplicate? |
|---|---|---|
| Claude Code | APM's `commands/<name>.md` and the skill | No: given a command and a skill of one name in a plugin, Claude Code 2.1.346 lists one `/<plugin>:<name>` and runs the command (probed with `--plugin-dir`), so `commands/` stays |
| Copilot CLI and app | the skill; `com.github.copilot/commands/` is no longer written | No. Skills are slash-invocable with arguments and `disable-model-invocation` is honoured (changelog); not run live |
| Codex | the skill, hidden from the model; the user invokes it as `$<plugin>:<name>` | No. On 0.177.4 the skill was absent from the model's catalogue, `$llmctl-baseline:reflect` loaded its body, and a bare `$reflect` did not resolve |
| VS Code | the skill | No |
| Pi | the prompt template from `commands/`; the root `package.json` excludes each bundle's prompt-skills (`!plugins/<bundle>/skills/<name>`, a pattern Pi's resolver matches against a skill's directory) | No. Not run on Pi |

A prompt whose name is a skill's name in the same bundle stops the pack, since one would shadow the other.

**Path-scoped instructions reach a plugin consumer only as a one-line index.** No plugin format carries rules that load by file path: Claude plugins have no rules component, Copilot CLI 1.0.125 loads none from `com.github.copilot/rules/`, and Codex and Pi have nothing. What each package's do instead:

| Package | Route | Always-on cost |
|---|---|---|
| `baseline` (documentation, meta, troubleshooting) | Its existing SessionStart hook adds each instruction's `description` under a "Path-scoped instructions" heading, on the plugin route only (`PLUGIN_ROOT` or `CLAUDE_PLUGIN_ROOT` set); under `apm install` the harness loads the files natively. Observed reaching the session on Claude Code 2.1.346 | about 230 tokens, taking the injection from about 1,270 to 1,500 (bytes ÷ 4), under Codex's 2,500-token spill threshold |
| `python`, `ops` (python, helm, tf loaders) | None. Their triggers already sit in the descriptions of the skills they load, which Claude, Copilot, VS Code and Pi show the model; Codex shows names only. A hook per package would add a Codex `/hooks` trust step per plugin and an unverified Copilot surface for about 60 tokens of "load before the first edit" each, so it is not worth it | 0 |

A loader instruction's description therefore has to name the skill it loads and the files it applies to, since on the plugin route the description is all that arrives. Chat products run no plugin hook and get neither. Pi gets the index from the same hook once the Pi package's extension runs it (it sets `LLMCTL_HARNESS=pi`, and the script then leaves out the bodies the extension already injects), so the hook script is the index's one source on every harness.

Claude Code ignores the Copilot, Codex and Pi paths: root `plugin.json`, `mcp.json`, `com.github.copilot/`, `com.openai/` and `package.json` left `claude plugin validate` passing and the session's agents, skills, commands and MCP servers unchanged (observed 2.1.346).

Each agent copy keeps only the keys its harness reads, rendered from the source keys (`s` is an MCP server, `t` one of its tools):

| Source key | Copilot copy | Pi copy | Codex role |
|---|---|---|---|
| `name`, `description` | kept | `name` = file stem; `description` kept | `name` = file stem; `description` kept; the body becomes `developer_instructions` |
| `include-custom-instructions` | kept, as are `infer`, `user-invocable`, `disable-model-invocation`, `mcp-servers`, `model-policy` | `inheritProjectContext` | — |
| `model` | not rendered: it is Claude's value | not rendered | not rendered |
| `metadata.models.copilot` | `model` (the list) | — | — |
| `metadata.models.codex` | — | — | `model` |
| `reasoning-effort`, else `effort` | `reasoning-effort` | `thinking` | `model_reasoning_effort` |
| `tools:`, Claude names | alias groups | Pi tool names | `sandbox_mode = "read-only"` if it names no file-writing tool; a warning that built-in tools stay |
| `tools:`, `mcp__s__t` | `s/t` | `mcp:s/t` | `enabled_tools = ["t"]` for `s`; every other known server `enabled = false` |
| `tools:`, `mcp__s` | `s/*` | `mcp:s` | every other known server `enabled = false` |
| `disallowedTools`, Claude names | `tools`: the alias groups minus the denied ones, plus every MCP server known at pack time | `excludeTools` | `sandbox_mode = "read-only"` if Edit and Write are denied; a warning for any other denied tool |
| `disallowedTools`, `mcp__s__t` | removes `s/t`, or drops all of `s` with a warning where the copy grants `s/*` (decision tree below) | `excludeTools: mcp__s__t` | `disabled_tools = ["t"]` for `s` |
| `disallowedTools`, `mcp__s` | drops all of `s` | a warning: `excludeTools` takes exact names | `enabled = false` for `s` |
| edit or shell denied, no `agents:` and no `Task` | drops the `agent` group | — | — |
| `sandbox_mode` | — | — | `sandbox_mode`, overriding the derived one |
| `skills` | — (Copilot CLI reads `skills:` to preload skills and warns when one is missing (1.0.x changelog), but how it resolves a skill bundled in the same plugin is not established: its plugin reference dedupes skills by their bare `name`, while 1.0.88 added "namespaced custom skills" without saying whether a plugin agent must write `<plugin>:<skill>`. The copy leaves it out until a logged-in run settles it) | `skills`, `inheritSkills: true` | — |

Codex keeps an MCP policy under `plugins."<plugin>@<marketplace>".mcp_servers.<s>`, the plugin that bundles `s`. A tool name with no mapping fails the gate and stops the pack.

The Claude copy is the source plus one addition. Installed from the marketplace, `s` is a plugin server, and Claude Code matches its tools only as `mcp__plugin_<plugin>_s__t` (every character outside `[A-Za-z0-9_-]` becomes `_`). Observed on 2.1.337: `disallowedTools: mcp__s__t` left `t` callable. So for each `mcp__s…` in `tools` or `disallowedTools` whose server a package declares, the packer lists the plugin name beside the source name. The source name stays for `apm install`, where `s` is a project server. Claude ignores the one that matches nothing, and the other renderers skip `mcp__plugin_` names.

Consequences for authoring:

- **`model` stays a Claude value in source.** Copilot and Codex read the same key with values Claude rejects, so their models go in `metadata.models`, which only the packer reads. The frontmatter gate refuses anything else in `model`.
- **`disallowedTools` is the single source for tool restriction.** A `tools:` allowlist renders too, but costs Claude more ([agent-guide.md](./agent-guide.md#tools-field)).
- **Copilot's MCP access follows from what the agent allows.** Copilot agents have no denylist, so the packer writes an allowlist and takes denials out of it. For a server `docs`:
  - **The agent restricts no tools:** the copy has no `tools` key and keeps every server, the user's own included.
  - **The agent restricts tools.** What denying `mcp__docs__write` does depends on what the allowlist grants `docs`:
    - **named tools** (`tools: [mcp__docs__read, mcp__docs__write]`): the packer keeps `docs/read`.
    - **the whole server**, `docs/*`: from `tools: [mcp__docs]`, or from `disallowedTools` alone, which grants every server known at pack time (each package's `dependencies.mcp` plus `github-mcp-server`). Copilot cannot express "all of `docs` but one tool", so the packer drops `docs`; the packer and the frontmatter gate warn.
    - **nothing**: an allowlist that does not name `docs`, or `disallowedTools` alone when `docs` was unknown at pack time, such as a server the user added. The agent has no `docs` tools on Copilot, denied or not. The second case is an accepted gap: the source is written for Claude first. An explicit allowlist renders as written, whether or not the packer knows the server.
- **Copilot drops delegation from an agent denied edits or the shell,** which could otherwise hand that work to another agent. Naming subagents in `agents:` or allowing `Task` keeps it.
- **An allowlist Pi has no tool for renders empty.** `tools: TodoWrite` (or `NotebookRead`) gives the Pi copy a `tools:` with no value. pi-subagents 0.90.0 reads that as granting nothing: the observed child had only its own `contact_supervisor`, where an absent key grants `read`, `bash`, `edit` and `write`. The packer warns.
- **Denying Bash on Pi leaves little.** Pi enables only `read`, `bash`, `edit` and `write` by default; `grep` and `find` are opt-in. A denylist agent without Bash therefore keeps only `read` there (observed: Explore, pi-subagents 0.90.0), while Claude and Copilot keep their search tools. Accepted for Explore.
- **Pi subagents reach MCP only through `mcp:` selectors** with Pi's built-in MCP: an agent that names no MCP tool in `tools:` gets none on Pi, where Claude gives it all. With pi-mcp-adapter, a background subagent without `tools` gets the adapter's direct tools minus `excludeTools`, which takes exact names, so a whole-server denial warns.
- **A Codex role cannot switch off writes or MCP.** The vendor page now states that a role file cannot override the parent's sandbox, approvals or MCP servers, and that role instructions "don't create a separate read-only sandbox"; what a role can turn off is the shell, apps, plugins, memories and individual skills (`features.*`, `skills.config`). The role file the packer renders still carries `sandbox_mode`, which has no effect when the role is spawned (see the matrix).
- **The shell is not covered by a read-only rendering.** Every harness lets an agent that keeps its shell write through it; the body's read-only rule is the only guard, on Claude too.
- **`apm install` gets none of this.** It still copies the source verbatim, so on that route Copilot sees `reasoning-effort` and nothing else from these keys.

**Why `com.openai/agents/`.** Codex has no convention for agents in a plugin: the open requests propose bundled role files that Codex registers into `~/.codex/agents/` (#18988) or a manifest-declared `agents` directory (#18308). The Agent Plugins 1.0.0 namespace convention (§8) puts a vendor's own files under its reverse-DNS directory, which the bundle already uses for Copilot and for the `com.openai` manifest extension. Move the roles when Codex picks a location.

## Session-level permissions

Agent frontmatter restricts one agent. What a whole session may run is set elsewhere, per harness, by the user:

| Harness | Where | Form |
|---|---|---|
| Claude Code | `permissions.allow`, `ask` and `deny` in a `settings.json` (user, project, local or managed) | Rules such as `Bash(git diff:*)`, `Edit`, `mcp__github__create_issue`; deny wins ([permissions](https://code.claude.com/docs/en/permissions)) |
| Copilot CLI | `--allow-tool` and `--deny-tool` per run; "don't ask again" answers saved in `~/.copilot/permissions-config.json` | `shell(git push)`, `write`, `<server>(<tool>)`; deny wins over every allow. `--available-tools` and `--excluded-tools` decide what the model sees at all (`copilot help permissions`, 1.0.117) |
| Codex | `sandbox_mode` and `approval_policy` in `config.toml`, or `--sandbox` and `--ask-for-approval`; named `[permissions]` profiles | `read-only`, `workspace-write`, `danger-full-access`; approval policy decides when to ask |
| Pi | None. Pi does not ask before a tool call | An extension's `tool_call` handler can block a call; a Pi package can ship one through `pi.extensions`, and this marketplace's runs each plugin's `PreToolUse` hooks there |

Claude Code, Copilot CLI and Codex plugin manifests have no permission component, so a marketplace cannot set any of the session-level controls in the table. A skill's `allowed-tools` only pre-approves tools for the turn that invokes it (Claude Code, Copilot CLI); it denies nothing. Claude Code's skill `disallowed-tools` removes tools while the skill is active, until the next user message. Deterministic enforcement shipped with a plugin has to be a hook or, on Pi, an extension (the marketplace generates one that runs the hooks) (see [`meta-harness`](../../meta-harness/SKILL.md)).

## Upstream trackers

- microsoft/apm [#2108](https://github.com/microsoft/apm/issues/2108): portable agent semantics without lossy vendor pivots (the `tools:` case). Closed as not planned on 2026-11-10.
- microsoft/apm [#3324](https://github.com/microsoft/apm/issues/3324): a different `model` per target in one agent file. Closed as not planned: "needs to come upstream".
- microsoft/apm [#2106](https://github.com/microsoft/apm/issues/2106): command semantics and per-target renderers, replacing the shared Claude-shaped subset. Closed as not planned.
- microsoft/apm [#2110](https://github.com/microsoft/apm/issues/2110): transformation and loss-report contract. Closed as not planned.
- openai/codex [#18988](https://github.com/openai/codex/issues/18988) and [#18308](https://github.com/openai/codex/issues/18308): agents in Codex plugins. Open, no maintainer reply as of 2026-12-01.
- openai/codex [#45482](https://github.com/openai/codex/issues/45482): a role's `sandbox_mode = "read-only"` is ignored when spawned; the child inherits the parent's sandbox. Open; reproduced on 0.172.0.
- openai/codex [#40130](https://github.com/openai/codex/issues/40130): per-agent MCP and sandbox restrictions broken since openai/codex#39299. Open.
