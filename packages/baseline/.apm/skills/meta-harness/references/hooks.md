# Lifecycle Hook Guidelines

**Contents:** [When to Use Hooks](#when-to-use-hooks) · [Cross-Tool Compatibility](#cross-tool-compatibility) · [Lifecycle Events](#lifecycle-events) · [Hook Configuration](#hook-configuration) · [File Layout](#file-layout) · [Common Patterns](#common-patterns) · [Quality Checklist](#quality-checklist) · [Anti-Patterns](#anti-patterns)

Guidance for creating reliable lifecycle hooks across Claude Code, Codex, Copilot CLI, VS Code Copilot, and APM-managed packages. In this repo the APM canonical form in `.apm/hooks/` is the source for every target; the native schemas below matter when reading generated output or hand-authoring outside APM.

> [!IMPORTANT]
> Hooks attach automation to lifecycle events. Use deterministic handlers for hard checks; model-based handlers do not provide deterministic decisions.
> Use instructions and skills for behavior steering, and use MCP/plugins for adding external capabilities.

For full event schemas and platform-specific JSON contracts, consult the authoritative docs:
- Claude Code: [Hooks reference](https://code.claude.com/docs/en/hooks), [Hooks guide](https://code.claude.com/docs/en/hooks-guide)
- Codex: [Hooks reference](https://learn.chatgpt.com/docs/hooks)
- Copilot CLI: [Use hooks](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-hooks)
- Copilot decisions and failures: [Hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference)
- VS Code Copilot: [Agent hooks](https://code.visualstudio.com/docs/agent-customization/hooks)
- APM: [Hooks and commands](https://microsoft.github.io/apm/producer/write-primitives/)

## When to Use Hooks

Use hooks when you need code to run automatically at lifecycle boundaries, independent of model judgment.

Typical fit:
- Blocking unsafe tool calls before execution
- Running validation or formatting after edits
- Injecting deterministic context at session start
- Emitting notifications or audit entries on completion

Do not use hooks for prompt steering or broad policy text.

### Decision Criteria

Hooks vs instructions vs skills vs MCP/plugins: the complete seven-way table is in [the `meta-steering` router, section 1](../../meta-steering/SKILL.md#1-pick-the-customization-type-first), and the harness-side half is in [the `meta-harness` router, section 1](../SKILL.md#1-is-it-actually-harness-config). For a required check, use a supported hook event with a deterministic handler and verify trust, rejection and timeout behavior — stronger description prose cannot supply those runtime controls.

## Cross-Tool Compatibility

### Configuration Surface

| Platform | Configuration | Location | Format |
|---|---|---|---|
| Claude Code | `hooks` in settings, plugin `hooks/hooks.json`, `hooks:` in skill or agent frontmatter | `~/.claude/settings.json`, `.claude/settings.json`, `.claude/settings.local.json`, managed policy, plugins, per-skill/agent | JSON/YAML |
| Codex | `hooks.json`, inline `[hooks]` config, or plugin hooks | `~/.codex/` and `<repo>/.codex/` (`hooks.json`, `config.toml`), installed plugins; non-managed definitions require trust | JSON/TOML |
| Copilot CLI | `version: 1`; camelCase events with camelCase fields, or PascalCase events with snake_case fields | `.github/hooks/*.json`, `~/.copilot/hooks/*.json`, `.github/copilot/settings.json`, **`.claude/settings.json`** (+ `.local.json` variants), `~/.copilot/settings.json`, policy dirs; loaded at startup | JSON |
| VS Code Copilot | The Copilot CLI's format, in the Copilot harness | `.github/hooks/*.json`, `~/.copilot/hooks/` (or `$COPILOT_HOME/hooks/`), `.github/copilot/settings.json` (+ `.local.json`), `~/.copilot/settings.json`, repository `.claude/settings.json` (+ `.local.json`), plugins | JSON |
| VS Code Copilot, Copilot CLI | `hooks:` in agent frontmatter | Travels with the agent file; VS Code's Copilot harness, plugin agents included; Copilot CLI since 1.0.97 (`command` and `http` hooks) | YAML/JSON |
| APM | `.apm/hooks/*.json` | Package-level | JSON |

### Compatibility Notes

- APM does not define a new runtime; it packages/transforms hooks into each target's native locations and naming conventions.
- Event names, decisions, handler types and trust semantics are target contracts, not universal ones. Claude Code has five handler types: `command`, `http`, `mcp_tool`, `prompt` and `agent`. Copilot CLI has `command`, `http` (an `https://` URL on `preToolUse` and `permissionRequest`) and `prompt`, the last only on `sessionStart`. Codex has `command` and `mcp_tool` (its schema also names `prompt` and `agent`, with no fields); a `command` handler takes `commandWindows`, `timeout`, `async`, `statusMessage`, `onFailure` and `additionalContextLimit` (openai/codex `protocol/src/hooks.rs` at rust-v0.177.4).
- Claude's common handler fields beyond `type`: `if` (exactly one permission rule, evaluated only on `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PermissionRequest`, `PermissionDenied` and `PreSkillShellCommand`; on any other event a hook with `if` does not run), `once` (honoured only in skill frontmatter), `timeout`, `statusMessage` and `onFailure` (see [Timeout and failure](#timeout-and-failure)).
- **Copilot CLI accepts Claude-style input.** It runs hooks under Claude event names (`PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Stop`, `SessionStart`, `PostToolUseFailure`, `SessionEnd`, `ErrorOccurred`, `SubagentStop`, `PreCompact`) on the matching Copilot events, reads repository `.claude/settings.json` and `.claude/settings.local.json` for them (`copilot help config`, `copilot help hooks`, CLI 1.0.125), and PascalCase events "apply Claude's matcher semantics"; `command` is a cross-platform fallback to `bash`/`powershell`; `timeout` is accepted, with `timeoutSec` taking precedence ([hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference)). `PermissionRequest` takes the same matcher semantics as `PreToolUse`. The nested `matcher` + `hooks` array shape is accepted: the reference does not describe it, but the [changelog](https://github.com/github/copilot-cli/blob/main/changelog.md) records it (1.0.6 "Hook config files now support Claude Code's nested matcher/hooks structure"; 1.0.115 "Claude Code hooks with an empty matcher now run for every matching event").
- **Double-run risk.** Copilot CLI also loads `.claude/settings.json`. A hook APM deploys to both the `claude` target (settings) and the `copilot` target (`.github/hooks/<pkg>-*.json`) can run twice in Copilot CLI; check before deploying to both.

> [!WARNING]
> Treat event names and fields as target contracts, not universal contracts. Always verify against current docs for your target version.

### Pi, through the marketplace extension

Pi has no hook configuration. This repository's packer gives each bundle a generated extension (`pi/extensions/<plugin>.ts` at the marketplace root, from the template `src/llmctl/pi_extension.ts`) that runs the bundle's packed Claude-format command hooks itself, from Pi's extension events ([extensions](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md), Pi 1.10.0):

| Claude event | Pi event | Carries |
|---|---|---|
| `PreToolUse` | `tool_call`, which can block | exit 2 and `permissionDecision: "deny"` (or legacy `decision: "block"`) block with the reason; `ask` and `defer` ask the user, and block where Pi has no UI; `additionalContext` is added to the tool's result; `onFailure: "block"` blocks on a crash, a timeout or any other exit code, which otherwise only warn |
| `PostToolUse` | `tool_result`, successful calls only | exit 2 stderr, `decision: "block"` with its `reason`, and `additionalContext` are added to the result as feedback; `continue: false` aborts the run after the tool |
| `SessionStart` | `session_start`, and `session_compact` for the `compact` source | `additionalContext` and plain stdout go into a system prompt section, so compaction keeps them and a resume does not repeat them; sources map `startup` (also Pi's `reload`), `resume`, `clear` (Pi's `new`), `fork`, `compact` |

Each hook gets Claude Code's stdin payload (`session_id`, `transcript_path`, `cwd`, `hook_event_name`, `tool_name`, `tool_input`, `tool_use_id`, `source`), `CLAUDE_PLUGIN_ROOT`, `PLUGIN_ROOT` and `CLAUDE_PROJECT_DIR`, and `LLMCTL_HARNESS=pi` so a script can tell where it runs. Pi's tools are named as Claude's before matching (`bash` → `Bash`, `edit` → `Edit`, or `MultiEdit` with several edits, `write` → `Write`, `read` → `Read`, `grep` → `Grep`, `find` → `Glob`, `ls` → `LS`; other tools, MCP ones included, keep Pi's name), and their input is reshaped (`path` → absolute `file_path`, `oldText`/`newText` → `old_string`/`new_string`, bash `timeout` seconds → milliseconds). Matchers follow Claude's rule: `*` or empty is everything, a matcher of letters, digits, `_`, `-`, spaces, `,` and `|` lists exact names, anything else is an unanchored regex. Matching hooks run in parallel, as on Claude.

What does not carry, and what happens instead:

- **Refused at pack time** (the pack fails, naming the bundle and hook): any other event; any handler type but `command`; `if`, `async`, `asyncRewake`, `once`, `shell` or any key other than `type`, `command`, `args`, `timeout`, `onFailure` and `statusMessage`; a SessionStart matcher naming another source. Failing rather than skipping is deliberate: hooks here exist to enforce something, and a Pi consumer silently without the check is the worse outcome. Add the translation, or declare the hook not for Pi.
- **Declared not for Pi**: a handler whose source sets `"x-llmctl-skip": {"pi": "<why>"}` is left out of the Pi extension whatever its event or keys, and the pack logs it with the reason; the generated file lists it under `skippedHooks`. The reason must be a non-empty string, so leaving a hook out is a statement in its source, not a default. Use it for hooks that are Claude-only by nature, such as a `Skill` matcher or a `UserPromptExpansion` event, never to get past a translation gap in a hook Pi users need. The key maps a harness to a reason; only `pi` is read today. APM 0.40.3 packs it unchanged, `claude plugin validate` accepts it (2.1.346), and the packer's Copilot copy drops it.

  ```json
  { "type": "command", "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/hooks/scripts/usage.py\"", "async": true,
    "x-llmctl-skip": { "pi": "Pi has no Skill tool or UserPromptExpansion event" } }
  ```
- **`updatedInput`** is refused at run time: the call is blocked with a reason, because mapping Claude's input back onto Pi's would be a guess.
- **`tool_response`** is Pi's result (`content`, `details`), not Claude's tool-specific object; `transcript_path` is Pi's session file, not a Claude transcript.
- **`continue: false` on `PreToolUse`** lets the call run and aborts the run when its result arrives; `stopReason` is not shown. `systemMessage` and failure messages appear as Pi warnings; `statusMessage` and `suppressOutput` do nothing.
- **pi-subagents foreground children** load none of the parent's ambient extensions, so hooks do not run inside them. Background children do load them (unless the agent sets `extensions` or a capability ceiling denies them), so the same hook guards a background child and not a foreground one. pi-subagents' own answer is `registerRequiredChildExtensions`, which loads an extension in every child ([agents.md](https://github.com/nicobailon/pi-subagents/blob/main/docs/agents.md), 0.90.0); the generated extension does not use it.

Observed on 2026-12-19 with Pi 1.10.0 and pi-subagents 0.90.0, on a scripted model (pi-ai's faux provider, registered from a probe extension that recorded every request), in a throwaway agent directory:

- **A `git:` install loads the same extensions.** `pi install git:github.com/<owner>/<marketplace>` clones the repository into `~/.pi/agent/git/` and loads every extension its `package.json` lists. The instructions section was in the system prompt once, with the SessionStart hook's path-scoped index in its own section beside it; all eleven servers of the five bundles were registered, each as an `mcp__<name>` codemode namespace; the three servers that were called (two HTTP, one stdio) answered with their tools; a `PostToolUse` hook formatted a written file, and its feedback on a file it could not format reached the write's result. Not seen connecting: the `github` server (the `gh` on that machine has no `mcp` command), three servers whose hosts its network refused, and four that were not called.
- **A foreground child gets nothing from the extension.** Its request had no instructions section, no SessionStart section and no MCP namespace or tool, only the agent's builtins with pi-subagents' own `bg_wait` and `contact_supervisor`, and a write the hook answers in the parent came back without feedback. An agent whose `tools` selects a registered server (`mcp:<name>`) is refused before it starts, with a message that says to run it in the background.
- **A background child gets the instructions and the hooks, not the servers' tools.** The extension loads in the runner: the child's request carried the instructions section and the SessionStart section, the same write came back with the hook's feedback, and `pi.getMcpServers()` listed all eleven servers there. Its request still held no MCP namespace or tool: the child's tool list had no `codemode`, the tool the parent reaches them through. Selecting a server with `mcp:<name>` did not help: the child failed within a second with "Selected built-in MCP tools did not register in the child session". That is not the generated extension's doing, since the same launch failed with a three-line extension registering one server and with the server in `mcp.json` instead, where a foreground child failed the same way; why was not established, so treat MCP tools in a Pi child as unavailable until a run shows otherwise.

## Lifecycle Events

Do not memorize every event schema; confirm exact names and fields in the platform docs. The core every harness here shares is `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `SubagentStop` and `Stop` (Copilot CLI: camelCase, with `userPromptSubmitted` and `agentStop`).

| Harness | Events, as documented | Checked |
|---|---|---|
| Claude Code | 35, the broadest set. Beyond the core: `Setup`, `SessionEnd`, `InstructionsLoaded`, `UserPromptExpansion`, `PreSkillShellCommand`, `PostToolUseFailure`, `PostToolBatch`, `PermissionRequest`, `PermissionDenied`, `Notification`, `MessageDisplay`, `Interrupt`, `StopFailure`, `SubagentStart`, `TaskCreated`, `TaskCompleted`, `TeammateIdle`, `PreCompact`, `PostCompact`, `PreModelSwitch`, `PostModelSwitch`, `ConfigChange`, `CwdChanged`, `DirectoryAdded`, `FileChanged`, `WorktreeCreate`, `WorktreeRemove`, `Elicitation`, `ElicitationResult` | [hooks reference](https://code.claude.com/docs/en/hooks), 2026-12-14 |
| Copilot CLI | `sessionStart`, `sessionEnd`, `userPromptSubmitted`, `userPromptTransformed`, `preToolUse`, `postToolUse`, `postToolUseFailure`, `permissionRequest`, `notification`, `errorOccurred`, `preCompact`, `subagentStart`, `subagentStop`, `agentStop` | [hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference), CLI 1.0.125 |
| Codex | `SessionStart`, `SessionEnd`, `UserPromptSubmit`, `PreModelRequest`, `PostModelRequest`, `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PreCompact`, `PostCompact`, `SubagentStart`, `SubagentStop`, `Stop`, `Interrupt` | openai/codex `hooks/src/lib.rs` at rust-v0.177.4 |

**What exit 2 can block on Claude**: `PreToolUse`, `UserPromptSubmit`, `UserPromptExpansion`, `PreSkillShellCommand`, `Stop`, `SubagentStop`, `TeammateIdle`, `TaskCreated`, `TaskCompleted`, `ConfigChange` (except policy settings), `PostToolBatch` (stops the loop before the next model call), `PreCompact`, `PreModelSwitch`, `Elicitation`, `ElicitationResult`, `WorktreeCreate` and `WorktreeRemove`. `PermissionRequest` ignores exit 2 and denies only through its JSON `decision`.

**File mutation has no portable event.** Use `PostToolUse` filtered to edit/write tools. Claude's `FileChanged` covers watched files; Kiro has `PostFileSave` / `PostFileCreate`. No harness defines a `PostFileWrite` event.

## Hook Configuration

### Matchers

Use matchers to scope hook execution narrowly:
- Tool-name matching for tool lifecycle events (`PreToolUse`, `PostToolUse`); Codex maps `Edit`/`Write` onto `apply_patch`
- Source/trigger matching for session or compaction events

Prefer specific matchers over wildcard `*`.

Tool names differ per harness (Codex reports every edit as `apply_patch`), so list each target's names in the matcher and filter by tool name in the script as well: a route that drops the matcher runs the hook on every tool.

VS Code's Copilot harness follows the Copilot hook rules ([VS Code hooks](https://code.visualstudio.com/docs/agent-customization/hooks)).

### Command Specification

Claude-style command fields, also used by APM's canonical source format:
- `type: "command"`
- `command`: shell command; with an `args` array Claude runs it in exec form (no shell interpretation) — use that unless pipes/globs are needed
- Optional: `timeout` (seconds), `async` / `asyncRewake`
- Copilot CLI uses `bash` / `powershell` + `timeoutSec` natively (default 30 s), or `exec` with `args` to run an executable without a shell; `exec` does not combine with `bash`, `powershell` or `command`

When hand-authoring Copilot config outside APM, use the [CLI schema](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-hooks). Through APM, author the canonical form: for the `copilot` target APM 0.40.3 renames events to camelCase, adds `version: 1`, writes each hook as a flat entry with `timeout` renamed `timeoutSec`, and **skips a group with a specific matcher, with a warning** (0.39.2 kept the nested shape and the matcher). That is APM's limit, not Copilot's: a native Copilot entry takes an optional `matcher` regex on `preToolUse`, `postToolUse`, `permissionRequest`, `notification`, `preCompact` and `subagentStart`, compiled as `^(?:PATTERN)$` against the whole value and matched against Copilot's tool names (`bash`, `edit`, `view`) under a camelCase event. A matcher-scoped hook therefore reaches Copilot only through `.claude/settings.json` or a plugin's own hooks file; inspect the generated `.github/hooks/<pkg>-*.json`.

### Input and Output Contract

- Input: JSON payload on stdin. No harness passes tool input as environment variables.
- Output: JSON on stdout (optional): `continue` / `stopReason` for session flow, event-specific `decision` / `reason` / `hookSpecificOutput` (permission decisions, `additionalContext`). Codex and Copilot parse stdout only on exit 0. Claude Code reads JSON that passes validation whatever the exit code ("Claude Code ignores the exit code, and the fields alone decide"), so a script that prints an allow decision and then fails still allows; with `onFailure: block` a non-zero exit other than 2 counts as a failure even then. Signal one way per hook: exit codes alone, or exit 0 with JSON.
- **A portable hook reads every payload shape it is deployed to and answers in the dialect it was asked in.** A hook that reads one shape silently no-ops on the others.

`PostToolUse` on an edit, per harness:

| Harness | Edited path in the payload | Feedback to the model | Exit 2 |
|---|---|---|---|
| Claude Code | `tool_input.file_path` | `{"decision": "block", "reason": "…"}`, or `hookSpecificOutput.additionalContext` for non-blocking notes | stderr shown to Claude; the tool already ran |
| Codex | `apply_patch`: none; `tool_input.command` holds the patch, with paths on its `*** Add File:` / `*** Update File:` / `*** Move to:` lines, relative to `cwd` | Same fields as Claude; `block` replaces the tool result with the feedback | stderr becomes blocking feedback |
| Copilot CLI (camelCase `postToolUse`) | `toolArgs`, a JSON **string** (`path` on edit tools) | Top-level `additionalContext` (or `modifiedResult`); `decision`/`reason` apply only to `agentStop` and `subagentStop`; `preToolUse` uses `permissionDecision`/`permissionDecisionReason` | Ignored: non-zero exits are logged and skipped |

Sources: [Claude hooks](https://code.claude.com/docs/en/hooks), [Codex hooks](https://learn.chatgpt.com/docs/hooks), [Copilot hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference). The Copilot reference says the event name selects the payload: a camelCase event gets camelCase fields, a PascalCase one gets snake_case fields with Claude tool names ("`tool_name` as the Claude tool name (for example, `Bash`, not `bash`)"). That is documented, not probed here; detect the shape from the payload (`toolArgs` present) rather than assuming it from the event name. This repository's [frontmatter hook](https://github.com/siegenthalerroger/.llmctl/blob/main/src/llmctl/check_frontmatter.py) implements the table.

### Exit Code Semantics

- `0`: success; stdout JSON is parsed if present.
- `2` blocks only where the event supports blocking. On Claude it blocks `PreToolUse` and prevents `Stop`; for `PostToolUse` the tool has already run.
- **`PostToolUse` + exit 2 on Claude** "shows stderr to Claude; the tool already ran" (exit-code table, checked 2026-12-14). It is feedback, not a block.
- Other non-zero codes are platform-specific: Copilot command `preToolUse` errors deny the call; Codex marks the run failed and continues.
- **For feedback after an edit, exit 0 and emit JSON.** It is the only form every harness reads; on `postToolUse` the Copilot CLI ignores exit 2 (it is a deny only on `preToolUse` and `permissionRequest`).

### Codex Trust and Decisions

[Codex hooks](https://learn.chatgpt.com/docs/hooks) require trust of the **exact non-managed hook definitions** before execution (manage it with `/hooks`). Trusting a workspace or having a plugin installed is not evidence that its hooks will run; changed definitions need their trust state checked again. A plugin hook's approval is pinned to a hash of the whole plugin's contents, so every plugin update that changes any file asks for it again (openai/codex `hooks/src/engine/plugin_trust.rs`). Observed on Codex 0.177.4: editing one skill file of an installed plugin turned its approved hook to *modified*, and it stopped injecting.

**Do not port Claude's `PreToolUse` approval decisions unchanged.** In Codex, `permissionDecision: "ask"` is parsed but unsupported: Codex "marks the hook run as failed, reports the error, and continues the tool call". Only `allow` and `deny` work; a warning or failed handler is not proof that the tool was blocked.

### Timeout and Failure

- **A failing hook fails open by default.** On Claude Code, "when a hook fails or times out, Claude Code still carries out the action" on most events, `PreToolUse` included: a policy hook with a wrong path or a crashing script lets everything through. Set `"onFailure": "block"` (values `continue` or `block`; v2.1.295, on `mcp_tool` v2.1.328) on a `command`, `http` or `mcp_tool` hook that enforces a policy. Leave it off a formatter or checker, whose failure should not stop the work. It does nothing on `Stop`, `SubagentStop`, `TaskCompleted`, `TeammateIdle` or async hooks, and on `PermissionRequest` a failure denies the request ([Claude hooks](https://code.claude.com/docs/en/hooks#block-the-action-when-a-hook-fails)). Codex has the same switch, `onFailure: continue | block` with `continue` the default; it refuses `block` on `SessionEnd`, `PreModelRequest`, `PostModelRequest` and on an async hook, skipping that handler with a load error (openai/codex `protocol/src/hooks.rs` at rust-v0.177.4).
- **Codex caps injected context at about 2,500 tokens per hook** (bytes ÷ 4). Above that it writes the full text to a temporary file and gives the model a truncated preview plus the file's path; `additionalContextLimit` raises or (0) removes the cap for a command hook. A `SessionStart` hook that injects instructions, as this repository's always-on hook does, has to fit under it or the model sees only head and tail.
- **Claude Code caps injected context at 10,000 characters** per hook (`additionalContext`, `systemMessage`, `initialUserMessage` and plain stdout). Above that it saves the output to a file and substitutes the path and a preview of up to 2,000 characters, and "doesn't ask Claude to read the file". The always-on `SessionStart` hook has to fit under this cap as well.
- **A Claude plugin's own MCP tools have a longer name.** A tool from a server the plugin declares is `mcp__plugin_<plugin>_<server>__<tool>`, so write that in the matcher: "A matcher on the server name alone never fires" ([components](https://code.claude.com/docs/en/plugins/components)). Pi replaces every character other than letters, digits and `_` in an MCP tool name with `_`, so a hyphenated server name does not match there under its Claude spelling.
- Set explicit per-hook timeouts; do not rely on defaults. Claude's is 600 s for a `command`, `http` or `mcp_tool` hook, 30 s for `prompt`, 60 s for `agent`, and lower on some events (`UserPromptSubmit` 30 s; `SessionEnd` hooks share 1.5 s). Copilot's is 30 s, with the same shared 1.5 s at `sessionEnd`.
- Keep synchronous hooks short and deterministic; use async modes only for non-critical side effects.
- Copilot timeouts fail open for every event, and Copilot has no `onFailure` or other failure-policy field to change that; this repository's packer drops `onFailure` from the Copilot copy of a hook. Its command `preToolUse` errors deny, while HTTP handler errors fail open; cloud treats an `ask` decision as deny. These are distinct failure paths, not a portable all-errors-block contract ([Copilot hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference)).

> [!IMPORTANT]
> Hook handlers must be non-interactive. Any command waiting on user input can deadlock agent progress.

## File Layout

### Copilot CLI

- Hooks load at startup; start a new CLI session after changing definitions before validating behavior.
- Portable plugin hook additions use `com.github.copilot/hooks/hooks.json`; see [plugins.md](./plugins.md).

### Codex

- Verify the effective definitions and their trust state, not just the existence of a generated file. Higher-precedence layers do not replace lower-precedence hooks.
- APM (0.39.2 to 1.0.0) merges hooks into `.codex/hooks.json` whenever `codex` is a resolved target (`--target` or `targets:`), creating `.codex/` if it is missing; an existing `.codex/` matters only when targets are auto-detected. Since 1.0.0 an auto-detected `.codex/` gets hooks only when git tracks it: an untracked one is a personal harness, which receives the package's files but no hooks and no MCP config (probed without an `apm.lock.yaml`; the same holds for `.claude/`).

### APM

- Author package hooks in `.apm/hooks/*.json`; `hooks/*.json` at the package root is also discovered.
- **Author one canonical hook and let APM transform it.** Write APM's canonical (Claude-Code-style) schema — a top-level `hooks` object keyed by lifecycle event, each entry carrying a `matcher` and a `hooks` array of `{ "type": "command", ... }`. Do not hand-maintain per-target variants.
- **Reference bundled scripts as `${CLAUDE_PLUGIN_ROOT}/…` or `./…`.** APM recognises `CLAUDE_PLUGIN_ROOT`, `PLUGIN_ROOT`, `CURSOR_PLUGIN_ROOT` and `KIRO_PLUGIN_ROOT`, copies the referenced script into each target, and rewrites the path (on Claude at project scope, to `"${CLAUDE_PROJECT_DIR}/.claude/hooks/<pkg>/…"`). Any other `${VAR}` — including `${CLAUDE_PROJECT_DIR}` — passes through unchanged and is expanded only by a harness that defines it.
- APM hook support is still maturing: inspect the deployed result after `apm install` before relying on it.

Source filenames (`*.hook.json`) follow [the repo convention](../SKILL.md#6-this-repositorys-conventions).

## Common Patterns

Adapt these; the handler script, not the matcher, carries portability (see [Input and Output Contract](#input-and-output-contract)).

### Protected File Blocking

Block writes to sensitive paths in `PreToolUse` (exit 2 or a `deny` decision).

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          { "type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}/scripts/block-protected-files.py\"", "timeout": 10 }
        ]
      }
    ]
  }
}
```

### Validate or Format After Edit

`PostToolUse` filtered to edit tools; the script reads the edited paths from stdin in every shape of the [contract table](#input-and-output-contract), exits 0, and reports problems as JSON in the matching dialect.

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          { "type": "command", "command": "\"${CLAUDE_PLUGIN_ROOT}/scripts/format-edited.py\"", "timeout": 20 }
        ]
      }
    ]
  }
}
```

Other common attachments: `SessionStart` with a `compact` matcher (Claude) or `PostCompact` (Codex) to re-inject critical context from a deterministic source, since Claude's `PostCompact` has no decision control and its output is discarded; `Stop` / `agentStop` or Claude's `Notification` to notify a human.

## Quality Checklist

- Hook command is idempotent and non-interactive.
- Hook has an explicit, reasonable timeout.
- Matchers are specific, and the script also filters where a target drops them (APM's `copilot` output).
- The script handles every target's payload shape it is deployed to, or the hook is scoped to one target.
- Exit code / JSON output behavior is intentional and tested per event; failure path is explicit (block vs warn vs continue).
- A hook that enforces a policy sets `onFailure: block` where the harness supports it, and its crash path is tested: a missing script must stop the action, not let it through.
- Hook logging is sufficient for debugging.
- Native discovery, trust, and rejection behavior are verified on each target; an APM deploy alone does not establish enforcement.

## Anti-Patterns

- Using hooks to steer behavior that belongs in instructions or skills.
- Long-running synchronous hooks that stall the agent loop.
- Hidden side effects without logs, making failures hard to diagnose.
- Depending on undocumented fields, invented event names, or environment variables a harness does not set.
- Fetching an unpinned remote ref (`@main`, `@latest`) inside a hook command — it runs new code on every event.

> [!WARNING]
> Avoid self-triggering file mutation loops: if a post-write hook edits the same file, add guards (path filter, checksum check, or reentry marker) so it only runs once per change.
