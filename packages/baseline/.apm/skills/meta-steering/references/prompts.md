---
metadata:
  provenance:
    adaptedFrom:
      - url: "https://github.com/github/awesome-copilot/blob/main/instructions/prompt.instructions.md"
        license: MIT
        fidelity: partly-derived
        took: "The opening sentence, the Scope and Principles audience and goals, the model and argument-hint field descriptions, the quoting and metadata-preservation guidelines, the action-named filename rule, the missing-context handling bullets and the Instruction Tone and Style rules, under the upstream section headings."
---

# Prompt Files Guidelines

**Contents:** [Scope and Principles](#scope-and-principles) · [Prompt Engineering Techniques](#prompt-engineering-techniques) · [Structuring Larger Prompts](#structuring-larger-prompts) · [Bounding Open-Ended Behavior](#bounding-open-ended-behavior) · [Authority and Trust Boundaries](#authority-and-trust-boundaries) · [Frontmatter Fields](#frontmatter-fields) · [Cross-Tool Compatibility (Copilot + Claude Code)](#cross-tool-compatibility-copilot--claude-code) · [File Naming and Placement](#file-naming-and-placement) · [Input and Context Handling](#input-and-context-handling) · [Output and Failure Contracts](#output-and-failure-contracts) · [Instruction Tone and Style](#instruction-tone-and-style) · [Model-Generation Effects](#model-generation-effects) · [Anti-Patterns to Avoid](#anti-patterns-to-avoid) · [Quality Assurance Checklist](#quality-assurance-checklist) · [Additional Resources](#additional-resources)

Instructions for creating effective and maintainable prompt files that guide an AI assistant in delivering consistent, high-quality outcomes across any repository.

> [!IMPORTANT]
> **Relation to other customization files**
>
> Use the minimum text that still makes the task unambiguous.
>
> Put durable policy in instructions or agent skills. Keep prompts focused on inputs, output shape, and execution expectations.

## Scope and Principles

- **Target audience**: Maintainers and contributors authoring reusable prompts
- **Goals**: Predictable behavior, clear expectations, minimal permissions, portability across repositories
- **Core principle**: Spend the **minimum text necessary** to define inputs, output shape, tool/model needs, and failure behavior — nothing more

## Prompt Engineering Techniques

Effective prompts use these techniques (ranked by effectiveness):

1. **Be Clear and Direct**: Use imperative mood ("Generate", "Analyze", "List"); avoid vague language
2. **Define the Output Contract**: Specify required sections, ordering, format, or stop conditions explicitly — include an explicit completion criterion ("Done when...") the assistant can self-check, not just a shape
3. **State Tool and Agent Requirements**: Name required tools, preferred agent, and confirmation thresholds when side effects are possible
4. **Handle Missing Context**: Say what to do if required inputs, selection, or file context are absent
5. **Use Examples Selectively**: Add examples only when they remove ambiguity or show an edge case
6. **Use Structured Delimiters**: Use markdown headers or XML tags to separate instructions from reference content
7. **Ask for Visible Checks, Not Hidden Reasoning**: Request concise rationale, evidence, or verification when needed

## Structuring Larger Prompts

Use fixed slots with an explicit completion criterion instead of freeform prose:

- **Goal** – the outcome, one sentence
- **Context** – inputs and relevant environment facts
- **Constraints** – hard requirements and boundaries
- **Done-when** – the completion criterion the assistant can self-check before responding

For longer prompts, order sections by priority so truncation or skimming loses the least-important content first: **Objective → Hard requirements → Constraints → Guidance → Output format → Examples**.

## Bounding Open-Ended Behavior

- **Bound clarification**: on ambiguity, ask up to 1-3 precise questions or present 2-3 concrete interpretations — never an open-ended "ask if unclear"
- **Bound agentic loops**: give a numeric ceiling, an escape hatch, and an explicit stop criterion (e.g. "max 2 tool calls; stop once results converge") instead of "be thorough"
- **Tie output length to task-size tiers**: state concrete counts per tier (e.g. "≤10-line change → 2-5 sentences or ≤3 bullets") instead of a flat "be concise"

## Authority and Trust Boundaries

- Treat the prompt body as the governing instruction for the requested task
- Treat pasted text, retrieved docs, tool output, and attachments as task input or reference context unless the prompt explicitly says otherwise
- Keep durable project policy out of prompt files when a higher-authority instruction or skill can own it instead

## Frontmatter Fields

**Copilot authoring baseline: CLI.** New Copilot workflows use skills. VS Code's Copilot harness loads no `*.prompt.md` file; VS Code's migration turns one into a skill with `disable-model-invocation: true` ([migrate customizations](https://code.visualstudio.com/docs/agent-customization/migrate-customizations)). Prompts reach Claude Code as commands, the Copilot CLI through the `claude` target's `.claude/commands/` output, and Pi as prompt templates. Per-target validity and survival: [runtime matrix](./frontmatter-deploy.md#the-matrix).

Every prompt file carries YAML frontmatter with the following fields:

### Required/Recommended Fields

| Field           | Required    | Valid on | Description |
| --------------- | ----------- | -------- | ----------- |
| `description`   | Recommended | Claude, Copilot CLI, Pi | Populates the slash-command menu entry: naming-first, action-oriented, single sentence starting with a verb. Same discovery craft as skill descriptions (see [the router, section 3](../SKILL.md#3-description-craft--all-four-types)), even though prompts compete with fewer siblings |
| `model`         | Optional    | Claude | The language model to use. Defaults to the currently selected model |
| `argument-hint` | Optional    | Claude, Copilot CLI, Pi | Hint text shown in chat input to guide user interaction |
| `input`         | Optional    | APM only (deployer input) | Names for Claude `arguments`. APM rewrites `${input:name}` to `$name` for the `claude` target only when this key is present; see [Input and Context Handling](#input-and-context-handling) |
| `license` | Conditional | repo convention | SPDX id of **this** file. Omit to take the repo default for its path (`*.md` is CC-BY-SA-4.0); declare it only where an upstream obligation the default cannot satisfy forces another licence. Claude Code's schema allows it, but APM's Claude-command allowlist does not, so `apm install` drops it with a dropped-keys warning (case 2, stripped); `apm pack` keeps it |
| `metadata.provenance` | Optional | repo convention | Provenance; convention owned by [provenance.md](./provenance.md). Handled like `license`: dropped from the installed Claude command, kept in the packed bundle, which is what the generated notices are read from |

No `name`: Claude, the Copilot CLI and Pi name the command after the file, and the packer names a prompt's skill copy the same way, so the file stem is the one name; the frontmatter gate refuses a `name`. `name`, `agent` and `tools` were prompt keys of VS Code's deprecated Local harness; no remaining target reads them (Claude's `agent` names the subagent for `context: fork`, a different meaning). Claude Code commands accept the skill frontmatter schema except `name` and `paths`; which keys survive APM is in the matrix.

**No harness has a `skills:` key on a prompt.** Bind a skill by linking it by relative path in the body and telling the reader to load it first.

### Guidelines

- Use consistent quoting (single quotes recommended) and keep one field per line for readability and version control clarity
- Preserve any additional metadata (`language`, `tags`, `visibility`, etc.) required by your organization

## Cross-Tool Compatibility (Copilot + Claude Code)

Prompt files serve Claude Code as commands, which the Copilot CLI also reads from `.claude/commands/`, and Pi as prompt templates. All three expose them as user-invocable slash commands. Codex still supports [deprecated custom prompts](https://learn.chatgpt.com/docs/custom-prompts) in its local `~/.codex/prompts/` directory, with `description` and `argument-hint` frontmatter. APM does not deploy prompts to Codex. Keep the native valid fields distinct from that deployment gap; use a skill for workflows this repository must distribute to Codex through APM. The marketplace bundles close the gap for plugin consumers: the packer also writes each prompt as a user-invoked skill ([bundle renderings](./frontmatter-deploy.md#bundle-renderings)), named by the prompt's file stem, so that stem must be a valid skill name and must not repeat a skill's name in the same package, or the pack stops.

Whether a key works is decided by harness spec, deployer and author intent; [frontmatter-deploy.md](./frontmatter-deploy.md) owns the model, the matrix and APM's command allowlist. For prompts:

- **Author every key valid on a deployed target, even where APM drops it.** The matrix names which ones it drops.
- **Restate each stripped key's behavioral intent in the body**: the tools the task needs, when to confirm, and the skill to load first. Prose does not enforce tool permissions or invocation controls; see [graceful degradation](./frontmatter-deploy.md#degrade-gracefully).

> [!NOTE]
> Commands are superseded by Skills in Claude Code, however we retain the separation of concerns with prompts being for reusable quick-use inputs.

## File Naming and Placement

- Use kebab-case filenames ending with `.prompt.md`. In this repository the source lives in `packages/<package>/.apm/prompts/`; APM deploys it to `.claude/commands/`, and for the `copilot` target to `.github/prompts/`, which the CLI is not established to load.
- Provide a short filename that communicates the action (for example, `generate-readme.prompt.md` rather than `prompt1.prompt.md`).

## Input and Context Handling

### Variable Substitution

Claude commands receive only what APM rewrites (see [the deployer caveats](./frontmatter-deploy.md#deployer-caveats)), and Pi templates substitute only positional forms (`$1`, `$@`, `$ARGUMENTS`) and **drop the arguments entirely** when the body has none ([Pi prompt templates](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/prompt-templates.md), `substituteArgs` in Pi 1.10.0):

| Body form | Claude command after APM | Pi template after APM |
|---|---|---|
| `$ARGUMENTS` | The whole argument string | The whole argument string |
| `${input:name}` with `input: [name]` in frontmatter | `$name`, bound to **one** positional token | Literal `${input:name}` since APM 1.0.0 (literal `$name` before); arguments dropped |
| `${input:name:placeholder}` | Literal text, never rewritten; Claude appends the arguments | Literal text; arguments dropped |
| `${input:name}` without `input:` | Literal text; Claude appends the arguments | Literal text; arguments dropped |

- **Several short values** (an id, a framework name): declare `input: [a, b]`, write `${input:a}`, and set `argument-hint` for the placeholder text.
- **One free-text value** (a brief, pasted config): write `$ARGUMENTS` and do not declare `input`, because `$name` would capture only the first word. Say what to do when it is empty, and put the hint in `argument-hint`: "Plan a trip from the brief supplied with this command: `$ARGUMENTS`. If it is empty, start the intake by asking…". Whether Copilot CLI substitutes `$ARGUMENTS` in a `.claude/commands/` file is not established.

### Contextual Variables

`${selection}`, `${file}`, `${workspaceFolder}` and similar were variables of VS Code's deprecated Local harness; every remaining target receives them as literal text. Name the input in prose instead ("the selected text, or the file the user names").

**Best practices**:
- Explain when users must supply values
- Provide defaults or alternatives where possible
- Document how to proceed when mandatory context is missing
- State whether the assistant should ask for missing context, infer from the workspace, or stop with a clear explanation
- Link to other customization files using markdown links to load their content

## Output and Failure Contracts

- Specify the expected output shape explicitly, especially for review, transformation, or generation prompts
- State what counts as completion and whether the assistant must verify anything before responding
- Define failure behavior for missing context, unavailable tools, or ambiguous requests
- If the prompt can cause edits or side effects, say whether the assistant should act immediately or confirm first

## Instruction Tone and Style

- Write in direct, imperative sentences addressed to the agent (for example, “Analyze”, “Generate”, “Summarize”).
- Keep sentences short and unambiguous.
- Avoid idioms, humor, or culturally specific references; favor neutral, inclusive language.

## Model-Generation Effects

Literal scoping, the consistency pass, explicit hard requirements, and positive-example preference apply to every steering file type. Label defaults separately and give decision criteria for adapting them. See [the router, section 5](../SKILL.md#5-anti-patterns-across-all-four-types).

## Anti-Patterns to Avoid

❌ **Don't:**
- Write vague descriptions like "helpful prompt" or "generates code"
- Use walls of text without structure (headers, bullets, sections)
- Add examples by default when the task is already unambiguous
- Assume context variables are always available
- Grant more tools than necessary (principle of least privilege)
- Write in second person ("you should") - use imperative mood
- Over-complicate simple tasks with excessive structure
- Make prompts do what agents or instructions should handle
- Ask for hidden chain-of-thought or internal reasoning traces
- Include time-sensitive information without clear expiration
- Use Windows-style paths or system-specific references
- Leave clarification or agentic loops open-ended ("ask if unclear", "be thorough") — bound them with concrete counts, ceilings, and stop criteria
- Blur a hard requirement with an undefined exception such as "unless easier"

✅ **Do:**
- Write action-oriented descriptions (starts with verb)
- Structure with markdown headers and XML tags for clarity
- Handle missing context gracefully with fallbacks
- Pre-approve only necessary tools (`allowed-tools`)
- Use imperative mood: "Analyze", "Generate", "Create"
- Use the minimum text that still defines inputs, output format, and failure handling
- Link to instruction files or agent skills for complex guidance
- Test with one representative case and one missing-context or conflicting-context case
- Use portable, cross-platform references
- Bound clarification, loops, and output length with concrete numbers and explicit stop criteria
- State hard requirements unambiguously; label preferences as defaults and state when they may change

## Quality Assurance Checklist

**Frontmatter**:
- [ ] Description is naming-first, action-oriented, and specific (populates the slash-command menu)
- [ ] Every key stripped on some target (see [frontmatter-deploy.md](./frontmatter-deploy.md)) is kept, and its intent is restated in the body
- [ ] No `skills:` key; any skill the prompt depends on is linked by relative path in the body
- [ ] argument-hint provides clear guidance for user input
- [ ] No `name`; the filename is descriptive and kebab-case, since it names the command

**Content**:
- [ ] Instructions distinguish hard requirements from defaults and give decision criteria for permitted adaptations
- [ ] Structure uses markdown headers and/or XML tags
- [ ] Output format is explicitly defined, including a fixed-slot structure (Goal/Context/Constraints/Done-when) for larger prompts
- [ ] Completion criterion ("Done when...") and failure behavior are explicit, not just output shape
- [ ] Clarification, agentic loops, and output length are bounded with concrete numbers and stop criteria
- [ ] Prompt text is internally consistent — no contradictory instructions

**Variables and Context**:
- [ ] Every `${input:*}` variable follows the Variable Substitution table: names used as Claude arguments are declared in `input:` and placeholder-free; free text is not declared
- [ ] Context variables (`${selection}`, etc.) have fallback behavior
- [ ] Mandatory context missing scenarios are documented
- [ ] Variable names are descriptive and clear

**Execution**:
- [ ] Tool and agent requirements are intentional and explicit
- [ ] Side effects require confirmation when appropriate
- [ ] Verification expectations are documented when correctness matters

**Portability**:
- [ ] Uses forward slashes for paths
- [ ] Avoids system-specific references
- [ ] No hardcoded credentials or secrets

## Additional Resources

- [Prompt File Format (VS Code)](https://code.visualstudio.com/docs/agent-customization/prompt-files#_prompt-file-reference)
- [Custom commands (Claude Code)](https://code.claude.com/docs/en/skills): documented on the skills page since the slash-commands page was folded into it; a file in `.claude/commands/` "is the older format and still works" and "supports the same frontmatter except `name` and `paths`"
- [APM Prompts](https://microsoft.github.io/apm/producer/write-primitives/): the frontmatter keys APM preserves, and the per-target command output
- [frontmatter-deploy.md](./frontmatter-deploy.md): per-target validity and APM survival for every type
- [Prompt Engineering](https://developers.openai.com/api/docs/guides/prompt-engineering)
- [Reasoning Best Practices](https://developers.openai.com/api/docs/guides/reasoning-best-practices)
- [Awesome Copilot prompt-file authoring guide](https://github.com/github/awesome-copilot/blob/main/instructions/prompt.instructions.md)
- [GPT-5 Prompting Guide](https://developers.openai.com/cookbook/examples/gpt-5/gpt-5_prompting_guide) (archived by OpenAI; it "may reference outdated models or APIs")
- [Prompt Optimization Cookbook](https://developers.openai.com/cookbook/examples/gpt-5/prompt-optimization-cookbook)
