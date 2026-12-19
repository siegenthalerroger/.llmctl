---
name: "meta-steering"
description: "Authoring guide for skills, agents, instructions and prompts: frontmatter, description shape, discovery budgets, provenance. Use before creating or editing any of those. Not for hooks, MCP servers or plugin bundles — use meta-harness."
metadata:
  provenance:
    authoritativeSpec:
      # Skills — SKILL.md
      - "https://agentskills.io/"
      - "https://agentskills.io/specification"
      - "https://agentskills.io/skill-creation/optimizing-descriptions"
      - "https://code.claude.com/docs/en/skills"
      - "https://code.visualstudio.com/docs/agent-customization/agent-skills"
      - "https://code.visualstudio.com/docs/agents/reference/agent-skills-reference"
      - "https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills"
      - "https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference"
      - "https://learn.chatgpt.com/docs/build-skills"
      - "https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/skills.md"
      - "https://microsoft.github.io/apm/producer/write-primitives/"
      # Agents — *.agent.md
      - "https://code.claude.com/docs/en/sub-agents"
      - "https://code.claude.com/docs/en/agent-sdk/subagents"
      - "https://code.claude.com/docs/en/errors"
      - "https://code.visualstudio.com/docs/agent-customization/custom-agents"
      - "https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference"
      - "https://docs.github.com/en/copilot/reference/custom-agents-configuration"
      - "https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/create-custom-agents-for-cli"
      - "https://learn.chatgpt.com/docs/agent-configuration/subagents"
      - "https://developers.openai.com/api/docs/guides/agents/orchestration"
      - "https://github.com/github/copilot-cli/blob/main/changelog.md"
      - "https://github.com/nicobailon/pi-subagents/blob/main/docs/agents.md"
      # Instructions — *.instructions.md, AGENTS.md, CLAUDE.md
      - "https://agents.md/"
      - "https://code.claude.com/docs/en/memory"
      - "https://code.visualstudio.com/docs/agent-customization/custom-instructions"
      - "https://code.visualstudio.com/docs/agents/reference/custom-instructions-reference"
      - "https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions"
      - "https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions"
      - "https://learn.chatgpt.com/docs/agent-configuration/agents-md"
      - "https://microsoft.github.io/apm/producer/write-primitives/"
      # Memory — what each surface persists between sessions (references/memory.md)
      - "https://code.claude.com/docs/en/sub-agents"
      - "https://code.claude.com/docs/en/plugins/components"
      - "https://code.claude.com/docs/en/desktop"
      - "https://code.claude.com/docs/en/claude-code-on-the-web"
      - "https://support.claude.com/en/articles/11817273-use-claude-s-chat-search-and-memory-to-build-on-previous-context"
      - "https://support.claude.com/en/articles/12123587-import-and-export-your-memory-from-claude"
      - "https://support.claude.com/en/articles/16761823-claude-cowork-and-chat-are-one-claude"
      - "https://claude.com/docs/cowork/3p/data-storage"
      - "https://docs.github.com/en/copilot/concepts/agents/copilot-memory"
      - "https://docs.github.com/en/copilot/how-tos/use-copilot-agents/copilot-memory/create-memories"
      - "https://code.visualstudio.com/docs/agents/run/memory"
      - "https://learn.chatgpt.com/docs/customization/memories"
      - "https://help.openai.com/en/articles/8590148-memory-faq"
      # Prompts — *.prompt.md (deployed as slash commands)
      - "https://code.claude.com/docs/en/skills"
      - "https://code.visualstudio.com/docs/agent-customization/prompt-files"
      - "https://code.visualstudio.com/docs/agent-customization/migrate-customizations"
      - "https://docs.github.com/en/copilot/reference/customization-cheat-sheet"
      - "https://learn.chatgpt.com/docs/custom-prompts"
      - "https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/prompt-templates.md"
      - "https://microsoft.github.io/apm/producer/write-primitives/"
      # Deploy translation — what APM keeps, drops or reshapes per target
      - "https://microsoft.github.io/apm/reference/targets-matrix/"
      - "https://microsoft.github.io/apm/concepts/how-apm-works/"
      - "https://github.com/microsoft/apm/blob/0bed940a8fc4319254c7b32b29ef09de7eed03cc/src/apm_cli/integration/command_integrator.py"
      - "https://github.com/microsoft/apm/blob/0bed940a8fc4319254c7b32b29ef09de7eed03cc/src/apm_cli/integration/agent_integrator.py"
      - "https://github.com/microsoft/apm/blob/0bed940a8fc4319254c7b32b29ef09de7eed03cc/src/apm_cli/integration/instruction_integrator.py"
---

# Authoring Steering Files

Covers the four file types a harness **reads as prose**: skills, agents, instructions, prompts. The config a harness **executes or installs** — hooks, MCP servers, plugin bundles — is the [`meta-harness`](../meta-harness/SKILL.md) skill.

## 1) Pick the customization type first

Answer this before opening a file. Getting it wrong costs more than any amount of polish on the wrong artifact.

| What you need | Use | Decisive because |
|---|---|---|
| A task workflow, or domain knowledge with its own scripts and references, that the model pulls in when it becomes relevant | **Skill** | Model-triggered by description match; runs in the caller's context; carries its own resources |
| That same workflow, but needing a context of its own and a tool ceiling the caller must not hold | **Agent** | Session-scoped role; isolated context window, own tool policy |
| Durable conventions that must already be in force whenever a class of files is in scope | **Instruction** | Path-scoped (`applyTo` / `paths`) or always-on; steering only, no side effects |
| A task the *user* triggers by name, with inputs | **Prompt** | Explicitly invoked slash command; defines inputs, output shape and failure, nothing more |
| Something that must happen **every** time, independent of model judgment | **Hook** → [`meta-harness`](../meta-harness/SKILL.md#1-is-it-actually-harness-config) | Deterministic and event-triggered; prose cannot guarantee it |
| A new external capability — API, registry, browser, docs lookup | **MCP server** → [`meta-harness`](../meta-harness/SKILL.md#1-is-it-actually-harness-config) | Adds runtime tools; not a steering mechanism |
| One install surface for several of the above | **Plugin** → [`meta-harness`](../meta-harness/SKILL.md#1-is-it-actually-harness-config) | Versioned, marketplace-distributable bundle |

**When two rows match.** The four steering types overlap by design; three tiebreaks resolve almost every case.

- **Skill vs agent** — does the work need its own context window, or a tool policy the caller must not hold? Only then an agent. Default to one agent and make each new one clear the gate in [agent-guide.md](./references/agent-guide.md#default-to-one-agent).
- **Skill vs prompt** — who decides it runs? Model-triggered by relevance is a skill; user-triggered by name with arguments is a prompt.
- **Skill vs instruction** — is it a capability or a convention? Capabilities are skills. Instructions earn their place for durable conventions and for `applyTo`-driven skill loading — not as a home for procedures.

**The escalation gate.** Autonomous skill and instruction triggering is probabilistic. When something has to happen every single time, the answer is never stronger description prose — it is a hook or an explicit invocation (slash command, `Skill(name)` mention, path-scoped rule). Reach for [`meta-harness`](../meta-harness/SKILL.md#1-is-it-actually-harness-config) at that point rather than rewriting the description a third time.

## 2) Route to the detail

Read the row for the file being authored. Load the depth files only when the first file points at them.

| Authoring | Read first | Then, for depth |
|---|---|---|
| `SKILL.md` | [skills.md](./references/skills.md) | [skill-frontmatter.md](./references/skill-frontmatter.md), [skill-body.md](./references/skill-body.md), [skill-structure.md](./references/skill-structure.md), [skill-spec.md](./references/skill-spec.md) |
| `*.agent.md` | [agent-guide.md](./references/agent-guide.md) | [agent-frontmatter.md](./references/agent-frontmatter.md), [agent-tools.md](./references/agent-tools.md), [agent-subagent.md](./references/agent-subagent.md), [agent-patterns.md](./references/agent-patterns.md) |
| `*.instructions.md`, `AGENTS.md`, `CLAUDE.md` | [instructions.md](./references/instructions.md) | [instruction-bootstrapping.md](./references/instruction-bootstrapping.md) — writing a repository's *first* context files |
| `*.prompt.md` | [prompts.md](./references/prompts.md) | — |
| What an agent remembers between sessions, per surface: auto memory, product memory, who writes it, whether a plugin or instruction can steer it | [memory.md](./references/memory.md) | [instructions.md](./references/instructions.md) for the instruction files memory is not a substitute for |
| `metadata.provenance` or `license` on any of the four, or on a skill's reference pages, scripts and assets | [provenance.md](./references/provenance.md) | [skill-structure.md](./references/skill-structure.md#provenance-on-bundled-files) for a skill's bundled files |
| Any frontmatter key meant for more than one target, or a dropped-keys warning from `apm install` | [frontmatter-deploy.md](./references/frontmatter-deploy.md) | — |

## 3) Description craft — all four types

`name` and `description` are the discovery mechanism. On Claude Code and Copilot the model reads only these two to decide whether to load a file; on Codex it reads only the name and path by default ([budget table](#context-budget--four-distinct-surfaces)). The levers are a name that routes on its own and a description that says plainly when to act.

1. **Invest in the name first.** A discriminating, purpose-revealing name (`processing-invoices`, not `helper`) is the cheapest routing lever, and on Codex the only one the model sees before opening the file.
2. **Use this shape:**

   ```
   <What it does: the domain and what it produces>. Use when <concrete triggers, including ones where the user does not name the domain>. Not for <a sibling's scope> — use <sibling>.
   ```

3. **Plain directive voice, no capitals for emphasis.** Write "Use when…", not "ALWAYS invoke…" or "CRITICAL: you MUST…". Current Claude models follow their prompts closely and overtrigger on aggressive wording ([Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices)); Anthropic's skill-creator calls all-caps ALWAYS or NEVER a yellow flag and asks for the reason instead ([skill-creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md)); OpenAI keeps ALWAYS and NEVER for true invariants and gives judgment calls a decision rule ([OpenAI](https://developers.openai.com/api/docs/guides/prompt-guidance-gpt-5p6)). Whether a file is relevant is a judgment call.
4. **Be specific, and a little pushy, about when.** Skills under-trigger more often than they over-trigger, so name the situations the file applies to, including the ones where the user never names its domain ("even if they do not mention CSV"). Describe the user's intent, not the file's mechanics ([skill-creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md), [Agent Skills](https://github.com/agentskills/agentskills/blob/main/docs/skill-creation/optimizing-descriptions.mdx)).
5. **Never describe the procedure.** The first sentence names what the file covers and produces, not its steps. A description that summarises the workflow gets followed instead of the body: one that said "code review between tasks" produced one review where the body required two ([superpowers](https://github.com/obra/superpowers/blob/main/skills/writing-skills/references/discovery.md)).
6. **Front-load** the differentiating verb and scope: the entry may be truncated and must still match on its first part.
7. **State sibling negative space, naming the sibling.** Where two files overlap, say what each does not cover and which one does — overlapping descriptions make the model invoke every match or hesitate to invoke any. A "Do not <default action>" clause is no longer required; keep one only where the model's default is the specific hazard the file exists to prevent, and write it plainly.
8. **No `Keywords:` list.** Put the words a user would actually write — phrasings, symptoms, file types, error text — inside the "Use when" clause. A tail list adds nothing the clause cannot carry: keyword density showed no effect on activation ([650-trial study](https://scottspence.com/posts/how-to-make-claude-code-skills-activate-reliably)), adding the words of failed queries overfits ([Agent Skills](https://github.com/agentskills/agentskills/blob/main/docs/skill-creation/optimizing-descriptions.mdx)), and the list spends a listing budget that Claude Code enforces by dropping whole descriptions.
9. **Stronger wording is a per-file exception.** Capitals, "always" or a "Do not" clause go back in only for a file whose under-triggering has been measured with trigger evaluations (should-trigger and near-miss queries, several runs each, as the Agent Skills guide describes), with the measurement noted in a YAML comment above the description.
10. Third person, active voice, present tense. Spell out acronyms. No XML tags in `name` or `description`. No reserved words in `name`: Anthropic reserves `anthropic` and `claude`; this repository adds `copilot` and `openai`.
11. **Single-line YAML.** A multi-line or block-scalar `description` is spec-valid but silently registers as invisible to some loaders.

Per-type shading: agent descriptions are keyed against sibling *agents* and have their own length target ([agent-guide.md](./references/agent-guide.md#description-length)); instruction descriptions are metadata, since no target discovers an instruction by its description; prompt descriptions populate the slash-command menu, so lead with a verb.

### Context budget — four distinct surfaces

**Use the "Design to" column as a conservative repository target.** Per-field spec limits are requirements; aggregate targets are planning estimates, not a guarantee that every consumer will list every installed skill.

| Surface | Harness rule | Design to | Failure past the limit |
|---|---|---|---|
| One skill's `description` | agentskills.io spec: 1-1024 chars | **1024 chars** | Field is invalid |
| One skill's `description` + `when_to_use` | Claude Code: `skillListingMaxDescChars`, default 1536 chars | **1536 chars** | Cut at the cap in the listing |
| Codex: all installed skills together | 2% of the context window, or 8,000 chars when the window is unknown; `skills.max_context_tokens` sets it, capped at 10,000 tokens. By default only names and paths are listed: `omit_skill_descriptions` is stable and on (0.177.4) | **8,000 chars**, including paths | Descriptions shortened first (when shown), then skills left out of the initial list with a warning |
| Copilot CLI: active skills together | `SKILL_CHAR_BUDGET`, default 15,000 chars (default read from the 1.0.125 package; not in the docs) | **8,000 chars**, the shared house target | Skill information shortened or omitted, with a warning naming `SKILL_CHAR_BUDGET` (1.0.123) |
| Claude Code: all installed skills together | `skillListingBudgetFraction`, default 1% of the context window | **2,000 tokens, roughly 8,000 chars** (1% of a 200K window) | Every name stays; descriptions of the least-used skills are dropped first, which removes their trigger words |

- **Why 200K:** current Claude models run with a 1M window, but Claude Code holds them at 200K when 1M is disabled (`CLAUDE_CODE_DISABLE_1M_CONTEXT`) or unavailable on the plan. At 1M the budget is 10,000 tokens. The char figure assumes about 4 chars per token and is an estimate.
- **The aggregate budget is shared**, including skills from other packages. About 8,000 chars is a conservative house target; Claude's token estimate and Codex's unknown-window fallback are different accounting rules.
- **Codex shows the model no descriptions by default.** Its catalogue lists `name: (file: path)`; the model reads a description only after opening `SKILL.md`, so on Codex the name does all the routing (checked with `codex debug prompt-input` on 0.177.4; a consumer restores descriptions with `--disable omit_skill_descriptions`).
- **Overflow differs by harness.** Claude retains names while reducing the least-used descriptions. Codex shortens descriptions and may omit entire skills; its documentation does not establish least-invoked ordering. Keep bundles focused and front-load descriptions, then inspect the actual discovery list and warnings on the target.
- Claude consumers can raise the ceilings (`skillListingBudgetFraction`, `SLASH_COMMAND_TOOL_CHAR_BUDGET`, `skillListingMaxDescChars`). `skillOverrides` (`on`, `name-only`, `user-invocable-only`, `off`) demotes project and user skills only: plugin skills are not affected, and are managed through `/plugin`. `/skill-doctor` shows what each skill costs in context and how often it is used. None of these is portable, and an author cannot assume consumers changed them.
- **After compaction Claude Code re-attaches only the first 5,000 tokens of each invoked skill, 25,000 shared**, filled from the most recently invoked ([skills](https://code.claude.com/docs/en/skills#skill-content-lifecycle)). Put the instructions that must survive a long session near the top of `SKILL.md`.

Always-loaded instructions have their own shared budget: frontier models reliably follow ~150-200 instructions total and the harness system prompt already spends ~50. Every rule added anywhere degrades adherence to every other rule.

## 4) Frontmatter shared by all four types

**Provenance** — one convention for skills, agents, instructions and prompts: `metadata.provenance.authoritativeSpec` lists the binding normative sources that govern the file's subject (format specifications, technical contracts, operational requirements, organizational standards), and `metadata.provenance.adaptedFrom` records ordinary adaptations and borrowed material, both with `license`, `fidelity` and `took` where something was reproduced. A skill's reference pages declare their own copying. The rules, including how `fidelity` decides what `license` a file may carry and what `took` may and may not do, are in [provenance.md](./references/provenance.md). If the upstream is available as an APM package, consume it via `apm.yml` instead of copying it in.

Keys under `metadata.*` are this repository's conventions, except `metadata.short-description`, which Codex reads. `metadata.softReferences` lists skills or agents from another package that the body names only with a fallback for when they are missing; the `references` gate fails any other name that only an undeclared package carries. The agentskills.io spec types `metadata` as a string-to-string map, so nested `metadata.provenance` is not spec-shaped.

**Author against the harness specs, not against the deployer.** APM filters or reshapes frontmatter per target before the harness reads it, so classify every key per target: case 1 **honoured** (author it), case 2 **ignored or stripped** (author it anyway and restate its intent in the body; a dropped-keys warning is not a licence to delete) or case 3 **destructive** (omit it only with an observed failure recorded and a tracker linked). A key valid on no target is not a key; put the intent in the body. The type × target matrix, the Copilot CLI authoring baseline and APM's caveats are in [frontmatter-deploy.md](./references/frontmatter-deploy.md).

- **`tools:` on a dual-deployed agent** is the one case 3 on record. Omit it unless every entry is a Claude Code tool name that Copilot documents as an alias (`Read`, `Edit`, `Grep`, `Bash`, …) or an MCP tool (`mcp__server__tool`), which the packer renders per harness. Scope Claude with `disallowedTools:` instead: Claude's `tools:` drops every tool it does not list. See [agent-guide.md](./references/agent-guide.md#tools-field).
- **`applyTo` is load-bearing** on a scoped instruction: APM builds Claude's `paths` from `applyTo` alone. Write both, kept aligned.

## 5) Anti-patterns across all four types

- **Blurred requirements and defaults** — state hard boundaries unambiguously, without subjective escape hatches. Label preferences and defaults, and give concrete criteria for adapting them; "prefer" and "unless" are useful when that discretion is intended.
- **Skipping the consistency pass** — newer, more literal-following models are MORE damaged by contradictory instructions, not less. A lower-priority clause that conflicts with a higher one degrades adherence to both.
- **"When to use" sections in the body** — the body loads only after activation. All trigger text belongs in `description`.
- **Second person** ("you should") — use imperative mood.
- **Time-sensitive content** without an escape hatch, and **Windows-style paths** — always forward slashes.
- **Restating a tool's schema** — duplicated prose interferes with autonomous tool selection.
- **Polishing marginal content** — delete it. Coherent-but-irrelevant text measurably hurts more than incoherent filler.
- **Accumulating speculative rules** — recurring observed mistakes justify durable gotchas; first correct or consolidate existing guidance. Document established requirements and evidenced serious hazards without waiting for repeat failures, but do not append a rule after every wrong result.

**Model-generation effects** (current reasoning models): scope literally and in absolute terms ("exactly and only the files listed above") — models do not silently generalize a rule from one example to a whole class, nor infer unrequested work. Prefer positive output-style examples over "don't do X" lists in body prose; reserve negative constraints for sibling boundaries in a `description` and for hard guardrails.

## References

- [skills.md](./references/skills.md) · [agent-guide.md](./references/agent-guide.md) · [instructions.md](./references/instructions.md) · [prompts.md](./references/prompts.md) — the per-type guides; section 2 routes to the depth files behind each
- [frontmatter-deploy.md](./references/frontmatter-deploy.md): which keys each harness accepts and which survive APM, per type and target
- [`meta-harness`](../meta-harness/SKILL.md) — hooks, MCP servers, plugin bundles
- **Skills** — [Agent Skills spec](https://agentskills.io/) · [Claude Code](https://code.claude.com/docs/en/skills) · [VS Code](https://code.visualstudio.com/docs/agent-customization/agent-skills) · [Codex](https://learn.chatgpt.com/docs/build-skills) · [APM](https://microsoft.github.io/apm/producer/write-primitives/)
- **Agents** — [Claude Code subagents](https://code.claude.com/docs/en/sub-agents) · [VS Code custom agents](https://code.visualstudio.com/docs/agent-customization/custom-agents) · [Copilot config reference](https://docs.github.com/en/copilot/reference/custom-agents-configuration) · [APM](https://microsoft.github.io/apm/producer/write-primitives/)
- **Instructions** — [AGENTS.md convention](https://agents.md/) · [Claude Code memory](https://code.claude.com/docs/en/memory) · [VS Code custom instructions](https://code.visualstudio.com/docs/agent-customization/custom-instructions)
- **Prompts** — [Claude Code custom commands](https://code.claude.com/docs/en/skills) · [VS Code prompt files](https://code.visualstudio.com/docs/agent-customization/prompt-files) · [APM](https://microsoft.github.io/apm/producer/write-primitives/)
- [Context Rot research](https://www.trychroma.com/research/context-rot) — why coherent-but-irrelevant content still hurts
- **Description shape** — [Claude prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) · [skill-creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md) · [Agent Skills: optimizing descriptions](https://github.com/agentskills/agentskills/blob/main/docs/skill-creation/optimizing-descriptions.mdx) · [OpenAI prompt guidance](https://developers.openai.com/api/docs/guides/prompt-guidance-gpt-5p6) · [superpowers discovery note](https://github.com/obra/superpowers/blob/main/skills/writing-skills/references/discovery.md) · [650-trial activation study](https://scottspence.com/posts/how-to-make-claude-code-skills-activate-reliably)
