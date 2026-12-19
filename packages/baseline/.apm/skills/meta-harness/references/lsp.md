# LSP Server Configuration Reference

**Contents:** [Config Matrix](#config-matrix) · [APM Source Form (`apm.yml`)](#apm-source-form-apmyml) · [APM Target Behaviour (1.0.0)](#apm-target-behaviour-100) · [Field Mapping per APM Target](#field-mapping-per-apm-target) · [Native Form: Claude Code](#native-form-claude-code) · [Native Form: Copilot CLI](#native-form-copilot-cli) · [Verification Record](#verification-record)

Reference for Language Server Protocol (LSP) servers that a harness starts so the agent gets code intelligence (diagnostics, definitions, references). An LSP entry makes the harness execute a local binary, so treat it as harness config, the same as an MCP server: review the command, and do not put secrets in `env`. For the decision criteria see [SKILL.md](../SKILL.md).

## Config Matrix

| Tool | File | Format | Key/Section | Source (date read) |
|---|---|---|---|---|
| Claude Code | Plugin only: `.lsp.json` at the plugin root, or `lspServers` in `plugin.json` (a path, an inline map, or an array of either). No user- or project-level key is documented | JSON | `lspServers.<name>`: `command` and `extensionToLanguage` required (at least one entry, keys start with a dot). Optional: `args`, `transport` (`stdio` default; `socket` accepted but run over stdio), `env`, `initializationOptions`, `settings`, `workspaceFolder`, `startupTimeout`, `shutdownTimeout`, `requestTimeout`, `restartOnCrash`, `maxRestarts`, `diagnostics`. Strict: an unknown key fails the plugin | [plugins-reference](https://code.claude.com/docs/en/plugins-reference.md) (2026-12-19); [code-intelligence](https://code.claude.com/docs/en/plugins/code-intelligence.md) (2026-12-14, not re-read) |
| Copilot CLI | `~/.copilot/lsp-config.json` (user) and `.github/lsp.json` (repo). In a plugin: `lsp.json`, `.github/lsp.json` (legacy) or `com.github.copilot/lsp.json` (Agent Plugins 1.0). A repo entry overrides a same-named server from a lower-priority source and can disable one with `"disabled": true` | JSON | `lspServers.<name>`: `fileExtensions` required; one of `command`, `bash`, `powershell`. Optional: `args`, `cwd`, `env` (supports `${VAR}` and `${VAR:-default}`), `rootUri`, `initializationOptions`, `requestTimeoutMs`, `initializationTimeoutMs`, `spawnTimeoutMs`, `warmupTimeoutMs`. Session commands: `/lsp list` (or `show`), `/lsp test <name>`, `/lsp reload`, `/lsp logs` | [Add LSP servers](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/add-lsp-servers) (2026-12-19); [CLI plugin reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) (2026-12-14, not re-read) |
| VS Code Copilot (Local/agent) | Not documented | n/a | Not documented. The agent-plugins, agent-tools and overview pages mention no LSP or language-server setting. VS Code's own language intelligence comes from installed language extensions, an editor feature rather than agent config. Unverified: no VS Code page states how agent mode consumes it | [agent-plugins](https://code.visualstudio.com/docs/agent-customization/agent-plugins), [agent-tools](https://code.visualstudio.com/docs/copilot/agents/agent-tools) (both 2026-12-14, not re-read) |
| Codex CLI | Not documented | n/a | Not documented. No LSP mention in the config reference, advanced config or plugin build guide. The installed 0.177.4 binary contains no `lspServers` or language-server string | [config-reference](https://developers.openai.com/codex/config-reference), [config-advanced](https://developers.openai.com/codex/config-advanced), [plugins](https://developers.openai.com/plugins/build/plugins) (all 2026-12-14, not re-read) |
| APM 1.0.0 | `apm.yml`; writes `.github/lsp.json` (copilot), `.claude/skills/apm-lsp/.claude-plugin/plugin.json` (claude) and `opencode.json` (opencode) | YAML in, per-target out | `dependencies.lsp`. Only `copilot`, `claude` and `opencode` deploy LSP config | Probed 2026-12-19, see [APM Target Behaviour](#apm-target-behaviour-100) |

The 2026-12-14 cells were not re-read today. A cell dated 2026-12-19 was read against the cited page that day. "Not documented" means no page the vendor publishes says so as of the read date, not that the feature is absent.

Corrections from the 2026-12-19 re-read: Copilot CLI documents no `copilot lsp` command (the 2026-12-14 cell named one; the `/lsp` session commands are the documented surface). Claude Code's `lspServers` also takes `requestTimeout` and `diagnostics`, and the timeout names are the ones in the table above.

## APM Source Form (`apm.yml`)

Declare each LSP server once under `dependencies.lsp`. APM writes it into every supported target's native file on `apm install`.

```yaml
dependencies:
  lsp:
    - name: pyright                  # server key in the generated file
      command: pyright-langserver
      args: ["--stdio"]
      extensionToLanguage:
        ".py": python
      startupTimeout: 5000
```

Required by APM's model: `name`, `command` and `extensionToLanguage`. The model accepts the camelCase names shown above; an unknown key is ignored, per the `from_dict` docstring in APM's source (not probed).

A bare string entry (`- pyright`) names a server without declaring it, and must match a server declared elsewhere.

## APM Target Behaviour (1.0.0)

Probed on APM 1.0.0 (`apm --version` prints `Agent Package Manager (APM) CLI version 1.0.0`, the version pinned in `.github/actions/setup/action.yml`) on 2026-12-19. Each run used a throwaway project whose `apm.yml` declared the entry above with a non-installed binary `probe-langserver`; APM did not check that the binary exists.

| `--target` | Exit | Result |
|---|---|---|
| `copilot` | 0 | Writes `.github/lsp.json` |
| `claude` | 0 | Writes `.claude/skills/apm-lsp/.claude-plugin/plugin.json` (a pseudo-plugin named `apm-lsp`); prints "run /reload-plugins or restart Claude Code to activate" |
| `opencode` | 0 | Writes `opencode.json` |
| `copilot,claude,opencode` | 0 | Writes all three |
| `all` | 0 | Writes the same three; `codex`, `pi`, `cursor`, `gemini` and `windsurf` contribute nothing |
| `codex,copilot` | 0 | Writes `.github/lsp.json` only; the unsupported target is skipped silently |
| `codex` | 1 | Fails: `LSP dependencies are declared, but no effective target supports LSP configuration. Choose --target copilot, --target claude or --target opencode, then retry.` |
| `pi`, `cursor`, `gemini`, `windsurf` | 1 | Same failure as `codex` |

Install commands run: `apm install --target <name>` in each directory. Antigravity, Kiro, Hermes and the other targets were not probed.

Scope checks on 1.0.0:

- A transitive local dependency's `dependencies.lsp` survives. A root `apm.yml` that depends on `./dep-pkg`, where `dep-pkg` declares `dep-ls`, produced `dep-ls` in `.github/lsp.json` with no extra flag. A remote transitive dependency was not tested.
- A root declaration overrides a dependency's server of the same name. The root's `dep-ls` (`root-langserver`) replaced the dependency's `dep-ls` (`dep-langserver`) in the generated file.
- Whether a Copilot CLI session or a Claude Code session loads the generated file was not tested. Copilot CLI is not installed in the probe environment, and a Claude session needs a model call.

## Field Mapping per APM Target

Observed with one entry that sets every optional field (`args`, `transport`, `env`, `initializationOptions`, `settings`, `workspaceFolder`, `startupTimeout`, `shutdownTimeout`, `restartOnCrash`, `maxRestarts`):

| `apm.yml` field | Copilot (`.github/lsp.json`) | Claude (`apm-lsp` plugin.json) | OpenCode (`opencode.json`) |
|---|---|---|---|
| `command` + `args` | `command`, `args` | `command`, `args` | one array: `command: ["probe-langserver", "--stdio"]` |
| `extensionToLanguage` | `fileExtensions` | `extensionToLanguage` | `extensions`: the keys only; language IDs are dropped |
| `transport` | `transport` | `transport` | dropped |
| `env` | `env` | `env` | `env` |
| `initializationOptions` | `initializationOptions` | `initializationOptions` | `initialization` |
| `settings` | `settings` | `settings` | dropped |
| `workspaceFolder` | `workspaceFolder` | `workspaceFolder` | dropped |
| `startupTimeout` | `warmupTimeoutMs` | `startupTimeout` | dropped |
| `shutdownTimeout`, `restartOnCrash`, `maxRestarts` | same names | same names | dropped |

Notes on the mapping:

- Copilot's `startupTimeout` to `warmupTimeoutMs` is APM's choice, not a documented equivalence. The Copilot page defines `warmupTimeoutMs` as the warmup-phase timeout and `initializationTimeoutMs` as the startup handshake. Set the Copilot-native names directly in a Copilot-authored file if the difference matters.
- OpenCode drops fields without a warning in the install output. A `transport: socket` entry is skipped for OpenCode according to APM's source (`_SkipServer`, not probed).
- A literal `env` value is written verbatim into the generated file (observed with a literal). Whether APM passes `${VAR}` placeholders through unexpanded was not tested. Keep secrets out of `env`.

## Native Form: Claude Code

Claude Code reads LSP servers only from a plugin. A plugin's `.lsp.json` (root) or the `lspServers` key in `plugin.json` (path, inline map, or array) supplies them. Paths start with `./` and must stay inside the plugin root.

```json
{
  "lspServers": {
    "go": {
      "command": "gopls",
      "args": ["serve"],
      "extensionToLanguage": { ".go": "go" }
    }
  }
}
```

Validate with `claude plugin validate <dir>`. A server config that fails validation stops the plugin from loading, so run the validator after each edit.

## Native Form: Copilot CLI

Copilot CLI reads `~/.copilot/lsp-config.json` for the user and `.github/lsp.json` for the repository. The repository file overrides a same-named server from a lower-priority source.

```json
{
  "lspServers": {
    "pyright": {
      "command": "pyright-langserver",
      "args": ["--stdio"],
      "fileExtensions": { ".py": "python" }
    }
  }
}
```

A `bash` or `powershell` value replaces `command` when the server needs shell features. Use `/lsp test pyright` in a session to check that the server starts, and `/lsp reload` after editing the file.

## Verification Record

- 2026-12-19: vendor rows for Claude Code `lspServers` and Copilot CLI `lspServers` re-read against the cited pages. Corrections applied above.
- 2026-12-19: APM 1.0.0 probe re-run, all results in the tables above. The earlier 0.40.3 results agree on the core behaviour (per-target files, the unsupported-target failure, transitive survival and root override); the 1.0.0 target list is longer.
- 2026-12-14: remaining cells, not re-read today.
