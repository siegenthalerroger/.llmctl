# LSP Server Configuration Reference

**Contents:** [Config Matrix](#config-matrix) · [APM Source Form (`apm.yml`)](#apm-source-form-apmyml) · [APM Target Behaviour (1.0.0)](#apm-target-behaviour-100) · [Field Mapping per APM Target](#field-mapping-per-apm-target) · [Native Form: Claude Code](#native-form-claude-code) · [Native Form: Copilot CLI](#native-form-copilot-cli) · [helm_ls and YAML Files](#helm_ls-and-yaml-files) · [Verification Record](#verification-record)

Reference for Language Server Protocol (LSP) servers that a harness starts so the agent gets code intelligence (diagnostics, definitions, references). An LSP entry makes the harness execute a local binary, so treat it as harness config, the same as an MCP server: review the command, and do not put secrets in `env`. For the decision criteria see [SKILL.md](../SKILL.md).

## Config Matrix

| Tool | File | Format | Key/Section | Source |
|---|---|---|---|---|
| Claude Code | Plugin only: `.lsp.json` at the plugin root, or `lspServers` in `plugin.json` (a path, an inline map, or an array of either). Both merge by server name; no user- or project-level key is documented | JSON | `lspServers.<name>`: `command` and `extensionToLanguage` required (at least one entry, keys start with a dot). Optional: `args`, `transport` (`stdio` default; `socket` accepted but run over stdio), `env`, `initializationOptions`, `settings`, `workspaceFolder`, `startupTimeout`, `shutdownTimeout`, `requestTimeout`, `restartOnCrash`, `maxRestarts`, `diagnostics`. Strict: an unknown key fails the plugin | [plugins-reference](https://code.claude.com/docs/en/plugins-reference.md); [code-intelligence](https://code.claude.com/docs/en/plugins/code-intelligence.md) |
| Copilot CLI | `~/.copilot/lsp-config.json` (user) and `.github/lsp.json` (repo). In a plugin: `com.github.copilot/lsp.json` when the root `plugin.json` declares the Agent Plugins 1.0 `$schema`; otherwise `lsp.json` or `.github/lsp.json` (observed on Copilot CLI 1.0.129). A repo entry overrides a same-named server from a lower-priority source and can disable one with `"disabled": true` | JSON | `lspServers.<name>`: `fileExtensions` required; one of `command`, `bash`, `powershell`. Optional: `args`, `cwd`, `env` (supports `${VAR}` and `${VAR:-default}`), `rootUri`, `initializationOptions`, `requestTimeoutMs`, `initializationTimeoutMs`, `spawnTimeoutMs`, `warmupTimeoutMs`. Session commands: `/lsp list` (or `show`), `/lsp test <name>`, `/lsp reload`, `/lsp logs` | [Add LSP servers](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/add-lsp-servers); [CLI plugin reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) |
| VS Code Copilot (Local/agent) | Not documented | n/a | Not documented. The agent-plugins, agent-tools and overview pages mention no LSP or language-server setting. VS Code's own language intelligence comes from installed language extensions, an editor feature rather than agent config. Unverified: no VS Code page states how agent mode consumes it | [agent-plugins](https://code.visualstudio.com/docs/agent-customization/agent-plugins), [agent-tools](https://code.visualstudio.com/docs/copilot/agents/agent-tools) |
| Codex CLI | Not documented | n/a | Not documented. No LSP mention in the config reference, advanced config or plugin build guide. The installed 0.177.4 binary contains no `lspServers` or language-server string | [config-reference](https://developers.openai.com/codex/config-reference), [config-advanced](https://developers.openai.com/codex/config-advanced), [plugins](https://developers.openai.com/plugins/build/plugins) |
| APM 1.0.0 | `apm.yml`; writes `.github/lsp.json` (copilot), `.claude/skills/apm-lsp/.claude-plugin/plugin.json` (claude) and `opencode.json` (opencode) | YAML in, per-target out | `dependencies.lsp`. Only `copilot`, `claude` and `opencode` deploy LSP config | Probed on APM 1.0.0, see [APM Target Behaviour](#apm-target-behaviour-100) |

Each cell cites the page it was read against, and the tool version where an observation was made. "Not documented" means no vendor page says so at the cited version, not that the feature is absent.

Corrections from re-reading the vendor pages: Copilot CLI documents no `copilot lsp` command (an earlier cell named one; the `/lsp` session commands are the documented surface). Copilot CLI 1.0.129 does ship `copilot lsp list`, which reads configured servers without a session. Claude Code's `lspServers` also takes `requestTimeout` and `diagnostics`, and the timeout names are the ones in the table above.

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

Probed on APM 1.0.0 (`apm --version` prints `Agent Package Manager (APM) CLI version 1.0.0`, the version pinned in `.github/actions/setup/action.yml`). Each run used a throwaway project whose `apm.yml` declared the entry above with a non-installed binary `probe-langserver`; APM did not check that the binary exists.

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

Validate with `claude plugin validate <dir>` after each edit. The validator checks an inline `lspServers` entry strictly: an unknown key fails with `Unrecognized key`. A root `.lsp.json` with the same unknown key passed validation, which reported the file as unreadable, so the strict check is not a guarantee for that file. The packer therefore writes the servers inline (see [Bundle Route](#bundle-route)).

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

## Bundle Route

`apm pack` (APM 1.0.0) carries a package's `dependencies.lsp` as a root `.lsp.json` in the flat Claude shape. The packer's shape guard refused that file until layout 3, which moves it: Claude Code gets `lspServers` inline in `.claude-plugin/plugin.json`, and Copilot CLI gets `com.github.copilot/lsp.json` with `fileExtensions`. Codex and Pi document no LSP surface and get nothing.

| Harness | Reads from the bundle | Observed |
|---|---|---|
| Claude Code 2.1.353 | inline `lspServers` in `plugin.json` | `claude plugin validate`: `lspServers: ty uvx ["ty","server"]`, passed. `claude plugin details`: `LSP servers (1) ty`, after a user-scope install into a throwaway config |
| Copilot CLI 1.0.129 | `com.github.copilot/lsp.json` (the root `plugin.json` declares the v1 `$schema`) | `copilot lsp list`: `ty (.py, .pyi) [from llmctl-python]`, no warning |

Copilot's file locations, observed with `copilot plugin install <dir>` into a throwaway `COPILOT_HOME` on Copilot CLI 1.0.129:

- A plugin with the v1 `$schema` in its root `plugin.json` reads only `com.github.copilot/lsp.json`. A root `lsp.json` was not read and gave a warning that it is no longer read.
- A plugin without the schema reads root `lsp.json` and `.github/lsp.json`, and ignores `com.github.copilot/lsp.json`.
- A root `.lsp.json` in Claude's flat shape is read by Copilot and rejected with `lspServers must be an object`, so the packer removes it.

Not observed: a server starting in either harness. Claude Code starts a language server lazily, on the first edit of a file with a matching extension, so two `claude -p --debug` runs (one per config, no edit) show no LSP line. `copilot lsp list` reads configuration only; `/lsp test` needs an interactive session, which was not run.

A server starts on the first Write or Edit of a file with one of its extensions, and its diagnostics reach the model on the next turn; reading a file, or creating one from the shell, starts nothing (Claude Code 2.1.353). Plugin language servers do not start in cloud sessions, which Claude Code documents.

**A missing binary is a notice, not a failure.** With a server whose command is not on `PATH`, the plugin still installed, validated and showed as enabled, and its skill, its hooks, its other server and a second plugin all worked. Nothing reached the model or the session output; the debug log recorded `Executable not found in $PATH: "<binary>"` on every matching Write or Edit, and the docs say the same line appears in the `/plugin` Errors tab (not observed). A missing server still holds its extension: a working server declared behind it for the same extension never started.

**Claude Code gives each extension to one server: the first registered.** With two servers on `.yaml`, only the first key in `lspServers` started; the language ID sent and the diagnostics the model saw were that server's, and the other was named only in the debug log (`extension .yaml already handled by … will not be used`). Across plugins the first in `enabledPlugins` won, which rests on a single probe. `claude plugin validate`, `plugin list` and `plugin details` say nothing about the overlap, and the docs do not cover it. Neither harness scopes a server by path: Claude Code's `extensionToLanguage` and Copilot CLI's `fileExtensions` map extensions to language IDs only.

**Copilot CLI 1.0.129 does the same: first declared wins.** In a logged-in session with two stub servers on `.yaml`, only the first key in `lspServers` started and received the file, with its own language ID, in either order and on every repeat. Between two plugins the one loaded first won. A plugin's server won over the repository's `.github/lsp.json` for the same extension. A server whose command was missing did not stop another server, on another extension, from working. `copilot lsp list` lists every declared server, the ones that will never start included, without a warning, and it does not list servers from a plugin loaded with `--plugin-dir` although the session uses them. Not observed: a missing server declared first on a shared extension.

So declare one server per extension, and claim an extension only in the package whose subject that file type is. A claim is exclusive beyond the package: it takes the extension from every other plugin enabled after it, and on Copilot CLI from the project's own `.github/lsp.json`. A general-purpose package that is installed everywhere should claim none. The ops package does: helm_ls alone claims `.yaml`, `.yml` and `.tpl` (see [helm_ls and YAML Files](#helm_ls-and-yaml-files)).

Servers started by hand over stdio with a driver script (initialize, `didOpen`, read `publishDiagnostics`); no harness was involved:

| Server | Command | Input | Result |
|---|---|---|---|
| ty 1.5.0 | `uvx ty server` | `x: int = "not an int"` | `invalid-assignment` |
| yaml-language-server 2.0.0 | `npx -y yaml-language-server --stdio` | duplicate key | `Map keys must be unique` |
| helm_ls (go install of mrjosh/helm-ls, binary symlinked) | `helm_ls serve` | unclosed action in `templates/cm.yaml` | error diagnostic on line 4 |
| tofu-ls 0.5.3 (built from opentofu/tofu-ls) | `tofu-ls serve` | `resource` with no name | error diagnostic on line 0 |
| tofu-ls | `tofu-ls serve`, `opentofu-vars` | `x = = 1` in a `.tfvars` | no diagnostic published |

Prerequisites on PATH:

| Package | Server | Needs |
|---|---|---|
| python | `uvx ty server` | uv |
| ops | `helm_ls serve` (serves `.yaml`, `.yml`, `.tpl`) | a `helm_ls` binary. `go install github.com/mrjosh/helm-ls` installs `helm-ls`, so rename it or use a release download |
| ops | `yaml-language-server`, started by helm_ls | Node.js and npm, then `npm install -g yaml-language-server`. `npx` does not put the binary on PATH, and helm_ls with only `npx` on PATH reported nothing for a chart template |
| ops | `tofu-ls serve` | a `tofu-ls` binary, not on npm; build from `opentofu/tofu-ls` or use a release |

APM scope checks (1.0.0): `apm pack` on a package with `dependencies.lsp` writes `.lsp.json` at the bundle root. `apm install --no-frozen` records `lsp_configs` and `lsp_servers` in `apm.lock.yaml`, which the `lockfiles` gate ignores because it compares only `dependencies.apm` pins. `apm install --frozen` fails on the committed lockfile with or without the `lsp` entry (it predates the APM 1.0.0 file records), so the entry adds no new frozen failure.

## helm_ls and YAML Files

Observed on helm-ls v0.5.5 (the version the binary was built from), yaml-language-server 2.0.0 and helm v3.17.3, through `helm_ls serve` and `yaml-language-server --stdio` over stdio. No harness was involved.

The handler is chosen by the language ID the editor sends, not by the file name (helm-ls v0.5.5 `DocumentTypeForFile`):

- An ID containing `yaml` goes to helm_ls's YAML handler. That handler turns yaml-language-server diagnostics off and reports only its own parse errors.
- Any other ID goes to the template handler. It converts each template to YAML, sends it to yaml-language-server (for `*.{yaml,yml}` by default) and publishes those diagnostics. Chart files also get helm lint.
- A values file (`values*.{yaml,yml}` outside `templates/`) goes to the YAML handler whatever the ID.

So `.yaml` must map to `helm` for helm_ls to proxy yaml-language-server. Mapped to `yaml`, it reports parse errors only.

| Case | helm_ls, ID `helm` | helm_ls, ID `yaml` | yaml-language-server alone |
|---|---|---|---|
| (a) chart template `templates/deploy.yaml` with `{{ include }}`, `{{ .Values }}` and whole-line `{{- if }}` / `{{- end }}` | `Yamlls: Missing property "selector"` (line 5), the only diagnostic; no false errors | `could not find expected ':'` on line 12, the `{{- if }}` line | 9 errors, all on lines 12 and 14 (`Implicit keys need to be on a single line`, `Block collections are not allowed within flow collections`, and others); none on the inline actions |
| (b) `values.yaml` with an unclosed flow sequence | `did not find expected ',' or ']'` on line 1 | not run on a broken file (the source routes values files by path) | `Flow sequence in block collection must be sufficiently indented and end with a ]` on line 2 |
| (b) `Chart.yaml` | `Helm lint: icon is recommended` (information, line 1) | not run | not run |
| (c) plain Kubernetes manifest outside a chart, invalid, no schema | no diagnostic (`Chart not found ... Using fallback`) | no diagnostic | no diagnostic: no schema is attached by default |
| (c) same manifest with `# yaml-language-server: $schema=` modeline | `Yamlls: Missing property "selector"` | not run | `Missing property "selector"` |
| (d) GitHub workflow missing `runs-on` | `Yamlls: Missing property "runs-on"`, schema `GitHub Workflow` | no diagnostic | `Missing property "runs-on"`, schema `GitHub Workflow` |
| (d) GitHub workflow with a flow-sequence syntax error | `Yamlls: Flow sequence ...`, line 3 | not run | `Flow sequence ...`, line 3 |
| (e) valid non-chart YAML that contains `{{`: GitHub workflow with `${{ github.sha }}`, PrometheusRule with `{{ $labels.instance }}`, Ansible play with `{{ var \| upper }}` and `{% if %}` | no diagnostic | not run | no diagnostic |
| (e) valid `kustomization.yaml`, Compose file, multi-document manifest | no diagnostic; hover on `resources` returns the kustomization schema text | not run | no diagnostic; same hover |
| (f) `values.yaml` in a chart | hover names the schema helm-ls generates from the chart's values; references on a key list the templates that use it; go-to-definition from `.Values.x` in a template lands on the key | not run | no hover, no references |

Notes on the table:

- Without yaml-language-server on PATH, helm_ls starts and a chart template gets no diagnostics. With only `npx` on PATH, the result is the same.
- helm_ls's own parse error for a broken values file lands on line 1, yaml-language-server's on line 2. The ID does not change this.
- In a YAML file outside a chart, completion offers Go template snippets (`{{- /* */ -}}` and the like) that do not belong there. That is the one thing helm_ls adds to a non-chart file; it reports no false diagnostic on any format in the table.
- A plain manifest gets no schema from either server unless it carries a modeline. helm_ls's default `kubernetes = "templates/**"` mapping applies to files under a `templates/` directory, which the plain manifest is not.
- helm-ls's README (read from `master`, not v0.5.5) calls the yaml-language-server integration experimental and notes that broken template syntax, such as while typing, shows as yaml-language-server errors.

Consequence for the mapping: helm_ls alone with `.yaml`, `.yml` → `helm` and `.tpl` → `helm` gives a chart template one correct diagnostic and no false errors, where yaml-language-server alone gave nine. The other cases match yaml-language-server alone or add helm lint and the values handler. This is why the ops package declares helm_ls only and no separate yaml-language-server entry.

Not verified: the language ID each harness actually sends for `extensionToLanguage` and `fileExtensions` (the docs say the map gives the ID, but no run was made in a session), and the behaviour of helm-ls's YAML proxy on Helm releases other than v0.5.5.

## Verification Record

- Claude Code `lspServers` and Copilot CLI `lspServers` rows re-read against the cited pages. Corrections applied above.
- helm_ls and YAML Files: helm-ls v0.5.5 source, helm-ls README from `master`, and the case table above, on helm-ls v0.5.5, yaml-language-server 2.0.0 and helm v3.17.3. Two-server bundle checked with Claude Code 2.1.353 and Copilot CLI 1.0.129.
- APM 1.0.0 probe re-run, all results in the tables above. The earlier 0.40.3 results agree on the core behaviour (per-target files, the unsupported-target failure, transitive survival and root override); the 1.0.0 target list is longer.
- Bundle route and Copilot file locations observed on Claude Code 2.1.353 and Copilot CLI 1.0.129; see [Bundle Route](#bundle-route).
- The remaining cells come from the cited pages and were not re-read after the versions above.
