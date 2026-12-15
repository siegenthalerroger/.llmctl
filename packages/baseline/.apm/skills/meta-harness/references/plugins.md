# Plugin Authoring and Packaging Guidelines

**Contents:** [When to Use Plugins](#when-to-use-plugins) · [Cross-Tool Compatibility](#cross-tool-compatibility) · [Plugin Manifest Schema (`plugin.json`)](#plugin-manifest-schema-pluginjson) · [Component Types](#component-types) · [Distribution Models](#distribution-models) · [Local Development Workflow](#local-development-workflow) · [Quality Checklist](#quality-checklist) · [Anti-Patterns](#anti-patterns) · [Reference Links](#reference-links)

Read this when packaging and distributing multiple customizations together, not when authoring a single skill, agent, or hook in isolation.

For volatile schema details and CLI flags, verify against the [Reference Links](#reference-links) below and the `authoritativeSpec` list in [SKILL.md](../SKILL.md).

## When to Use Plugins

Plugins are the packaging and distribution mechanism, not the capability mechanism.

A plugin never substitutes for a component — it ships components that already exist. Settle each component's type against [the `meta-steering` router, section 1](../../meta-steering/SKILL.md#1-pick-the-customization-type-first) first, then decide whether they travel together.

Reach for a plugin when at least one of these is true:

- You need one install surface for multiple components.
- You need versioned releases and upgrade semantics.
- You need marketplace distribution or private internal catalogs.
- You need portable packaging across projects, teams, or tools.

> Keep plugin scope cohesive: one clear domain or problem per plugin, never a kitchen-sink bundle.

Every bundled skill spends the consumer's shared discovery budget — design the installed listing to about 8,000 chars and front-load descriptions ([meta-steering's budget table](../../meta-steering/SKILL.md#context-budget--four-distinct-surfaces)).

## Cross-Tool Compatibility

| Platform | Manifest | Components supported | Installation |
| --- | --- | --- | --- |
| Claude Code | `plugin.json` (typically `.claude-plugin/plugin.json`) | skills, commands, agents, hooks, MCP servers, LSP, output styles, workflows; themes, monitors and evals under `experimental` | `--plugin-dir` / `--plugin-url` for local testing, or marketplace install |
| Codex / ChatGPT | Root `plugin.json` declaring Agent Plugins **1.0.0** (other versions rejected), then `.codex-plugin/plugin.json`, then `.claude-plugin/plugin.json` (no `interface` there) | skills and MCP; **no agents** in any format (openai/codex#18988). Under a root manifest, hooks, apps and an onboarding skill come only from `extensions.com.openai` (the legacy manifest's `hooks` are then ignored), and commands are not turned into skills (openai/codex `core-plugins` at rust-v0.177.4); hook processes get `PLUGIN_ROOT` and `CLAUDE_PLUGIN_ROOT`. Marketplaces are found at `.agents/plugins/marketplace.json`, `.agents/plugins/api_marketplace.json`, `.claude-plugin/marketplace.json`, then `.cursor-plugin/marketplace.json`, first one present | Native plugin discovery/install surfaces; shared ChatGPT/Codex directory |
| Copilot CLI and the GitHub Copilot app | Root `plugin.json` declaring a recognised Agent Plugins `$schema` version wins (agent-plugins.org publishes only 1.0.0; an unsupported version is rejected); legacy order `.plugin/`, `plugin.json`, `.github/plugin/`, `.claude-plugin/` (the legacy format is not deprecated) | portable skills/MCP; agents, commands, hooks, LSP from `com.github.copilot/`. Rules are documented there but 1.0.117 does not load them (probed) | Native CLI plugin install/discovery; a local path install warns that only `plugin@marketplace` installs will stay supported |
| Pi | No plugin format: a git, npm or local-path package whose root `package.json` may carry a `pi` key (`skills`, `prompts`, `extensions`, `themes`); without one Pi discovers the conventional `extensions/`, `skills/`, `prompts/` and `themes/` directories; no subdirectory selection, but a consumer narrows what loads with the object form of `settings.packages` (per-type globs, checked on 1.10.0) | skills, prompt templates, extensions; MCP is built in (`.pi/mcp.json`, stdio and streamable HTTP); a package declares no servers, but its extension can register them (`pi.registerMcpServer`). No hooks or instruction files: an extension handles `tool_call`, `tool_result`, `session_start` and edits the system prompt in `before_agent_start`. Agents only through an extension such as pi-subagents | `pi install git:…` / `npm:…` |
| VS Code Copilot | Agent Plugins 1.0 root `plugin.json`; Claude and legacy formats remain supported | portable skills/MCP; Copilot agents/hooks and other additions under `com.github.copilot/` and `extensions.com.github.copilot` | Agent Plugins UI / source install |
| APM | `apm.yml` source; `apm pack` defaults to `claude-plugin`, or `--format agent-plugin`. With `targets:` naming `codex` or `copilot` it also writes `.codex-plugin/plugin.json` or `.github/plugin/plugin.json`, into the source tree rather than the bundle, and the Codex one with no `interface`, `skills` or `displayName` (0.40.3) | Claude bundle has Claude component layout; Agent Plugins 1.0 output carries only skills and MCP | `apm pack` produces a distributable. Consuming an Agent Plugins v1 package via `apm install` registers it only for the `copilot` target; since APM 0.31 the install exits 1 when that exclusion leaves nothing deployed |

The portable Agent Plugins 1.0 contract and each vendor's extensions are distinct from Claude-format compatibility. Keep runtime-specific components explicit. Supporting a format does not establish that every runtime executes every bundled component.

## Plugin Manifest Schema (`plugin.json`)

Treat this section as a structural map. Do not hardcode full schema copies in local docs; field definitions are in the [Reference Links](#reference-links).

### Portable Agent Plugins 1.0 and Vendor Extensions

Use the [canonical manifest schema](https://agent-plugins.org/plugin-authors/manifest) for root `plugin.json`, with `$schema: "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"`. Portable component discovery uses fixed `skills/` and `mcp.json` locations; do not copy Claude's component path fields into the portable manifest and assume equivalent behavior.

When hand-authoring Copilot content, use the [Copilot CLI plugin contract](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference) as the baseline. Its additions live under `com.github.copilot/` (`agents/`, `commands/`, `rules/`, `hooks/hooks.json`, `lsp.json`), with manifest metadata in `extensions.com.github.copilot`. VS Code supports this format alongside Claude and legacy compatibility formats; verify [VS Code's runtime support](https://code.visualstudio.com/docs/agent-customization/agent-plugins) independently. OpenAI's portable manifest additions live under `extensions.com.openai`; Codex also accepts the compatibility `.codex-plugin/plugin.json` format ([OpenAI's plugin guide](https://developers.openai.com/plugins/build/plugins)). This is current authoring guidance, not a request to migrate existing repository bundles.

### Claude-Compatible Manifests

Claude Code's [manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference), checked 2026-12-14:

- Identity: `name` (the only required key, and the namespace anchor), `displayName` (the title a UI shows), `version`, `description`; optional `author`, `homepage`, `repository`, `license`, `keywords`, `metadata`. Directory-listing fields Claude Code itself does not read: `icon`, `documentationUrl`, `supportUrl`, `privacyPolicyUrl`, `termsOfServiceUrl`. Marketplace-facing metadata can live in the marketplace entry instead.
- Behaviour: `defaultEnabled`, `engines` (minimum Claude Code version), `dependencies` (other plugins), `network` (declared hosts; it allows and blocks nothing), `userConfig` (values the user is asked for), `channels`.
- Components: `skills`, `commands` (a path, a list, or an object map), `agents`, `hooks`, `mcpServers`, `lspServers`, `outputStyles`, `workflows`, and `experimental` holding `themes`, `monitors` and `evals`.
- **How a component key combines with its default directory differs.** `skills` **adds** to the default `skills/` scan; `commands`, `agents`, `outputStyles`, `workflows`, `experimental.themes` and `experimental.monitors` **replace** theirs; `hooks`, `mcpServers` and `lspServers` **merge** with their default files.
- **`agents` entries are `.md` files, never directories**: `claude plugin validate` rejects `"agents": "./agents/"` (2.1.346). To keep the default scan, leave the key out; to add files, list each one.
- **`version` is a plain string, not checked against semver, and pins every install until it changes**: a plugin that sets it reaches existing users only when the string moves. If the marketplace entry and `plugin.json` both set it, `plugin.json` wins and `claude plugin validate` warns on a relative-path entry.

### Root tokens and runtime variables

| Token | Format | Resolves to |
|---|---|---|
| `${CLAUDE_PLUGIN_ROOT}` | Claude (also expanded by VS Code for Claude/Copilot formats) | Plugin install directory |
| `${CLAUDE_PLUGIN_DATA}` | Claude | Persistent per-plugin data directory that survives updates |
| `${CLAUDE_PROJECT_DIR}` | Claude | Project root |
| `${PLUGIN_ROOT}` / `${PLUGIN_DATA}` | Agent Plugins 1.0 (VS Code also accepts `${PLUGIN_ROOT}` in the Copilot format; for the Claude format it documents only `${CLAUDE_PLUGIN_ROOT}`) | Plugin root / data directory |
| `${COPILOT_PLUGIN_ROOT}` / `${COPILOT_PLUGIN_DATA}` | Copilot CLI, which also exports `PLUGIN_ROOT` and `CLAUDE_PLUGIN_ROOT` to plugin hooks (1.0.26) | Plugin root / data directory |

Claude exports its three as environment variables to hook, MCP and LSP processes. Prefer root tokens over absolute paths; install locations differ by platform, scope, and marketplace source.

## Component Types

- **Skills:** `skills/<skill-name>/SKILL.md`, with scripts/resources beside the skill.
- **Agents:** `agents/` in Claude-compatible bundles; the vendor extension layout in portable bundles. Claude ignores `hooks`, `mcpServers`, `permissionMode` and `initialPrompt` on a plugin agent.
- **Hooks:** hook configuration plus the scripts it references; respect each runtime's event set.
- **MCP servers:** portable Agent Plugins use `mcp.json`; Claude-compatible bundles use `.mcp.json` or manifest `mcpServers`. Choose the declaration for the actual format.
- **LSP and monitors:** Claude Code plugin features; treat them as Claude-specific in cross-tool plugins.

## Distribution Models

### Local development

- Claude Code: load via `--plugin-dir` for fast iteration.
- VS Code: install plugin from source or marketplace while developing.
- Use local installs to validate hooks, MCP startup, and component discovery.

### Marketplace distribution

- Publish via marketplace indexes (`marketplace.json`) and versioned entries.
- Claude source types: a relative path (same repo, resolved from the marketplace root), `github`, `url`, `git-subdir`, `npm`, and in recent versions `archive` and `command` ([plugin sources](https://code.claude.com/docs/en/plugins/marketplace-reference#plugin-sources)).
- Use pinned versions/refs (`ref`, `sha`) and dependency constraints for reproducibility.
- Claude's `marketplace.json` ([reference](https://code.claude.com/docs/en/plugins/marketplace-reference), 2026-12-14): top-level `description` (validate warns when it is missing; `metadata.description` is an alternate location), `renames` (a former plugin name to its current one, or `null`), `forceRemoveDeletedPlugins`, `allowCrossMarketplaceDependenciesOn`; per entry `relevance` and `defaultEnabled`, which overrides the plugin's own.

### APM packaging

- `apm pack` defaults to a Claude-format bundle (`--format claude-plugin`). `apm pack --format agent-plugin` emits Agent Plugins 1.0 — root `plugin.json`, `skills/` and `mcp.json` only — and rejects primitives it cannot represent. This is an APM packaging limit, not a limit on native vendor extensions; inspect the [current pack contract](https://microsoft.github.io/apm/producer/build-a-plugin/) before choosing the format.
- `apm pack` ALSO generates the marketplace index from a `marketplace:` block in `apm.yml` — emitting `.claude-plugin/marketplace.json` (Claude) and, when `outputs` includes `codex`, `.agents/plugins/marketplace.json`. The marketplace is NOT authored/hosted out-of-band; APM builds it. `apm marketplace init` scaffolds the block, `apm marketplace check` validates entries resolve, and `claude plugin validate .` checks the emitted manifest.
- Use APM over direct `plugin.json` authoring when you need repeatable builds, dependency handling and integrity metadata; direct authoring suits quick local iteration.

### Consumer reach and fidelity

Claude Code plugin facts last checked against 2.1.346 (2026-12-14). A Claude plugin marketplace reaches **Claude Code CLI, the Claude Desktop app, claude.ai's Cowork surface, and claude.ai Chat** — each loads a different subset ([platform support](https://claude.com/docs/plugins/platform-support)). Chat loads skills, loads commands as skills, and lists remote MCP servers on the plugin's Connectors tab; it ignores local MCP servers, and agents and hooks too "except in a conversation with the unified Claude experience". Cowork loads agents and hooks too. LSP servers, output styles, themes and settings load only in Claude Code, and a top-level `bin/` makes Chat and Cowork refuse the whole plugin. OpenAI now has a native plugin ecosystem with a shared ChatGPT/Codex directory; a Claude marketplace alone does not establish publication there. Follow [OpenAI's build and distribution contract](https://developers.openai.com/plugins/build/plugins), and verify each component's availability in the consuming surface.

- **Claude Code on the web (cloud sessions)** loads no plugin installed on a computer at user or local scope, and does not add the marketplaces a repository lists under `extraKnownMarketplaces`, because that needs the workspace trust dialog. Add the plugin to the claude.ai account at claude.ai/customize/plugins, then start a new session ([install](https://code.claude.com/docs/en/plugins/install), [loading](https://code.claude.com/docs/en/plugins/loading)). claude.ai plugins also reach Cowork.
- **Third-party marketplaces do not auto-update by default.** Auto-update is on only for Anthropic's official marketplaces (not `knowledge-work-plugins` or `first-party-plugins`) and for marketplaces added from claude.ai; "every other marketplace, including the community marketplace, third-party marketplaces, and local development marketplaces" is off ([install](https://code.claude.com/docs/en/plugins/install)). A consumer turns it on per marketplace in `/plugin`, or an administrator with `autoUpdate` on the managed `extraKnownMarketplaces` entry.
- **Cowork "Add marketplace"** takes a **Git repository** (`owner/repo` or an `https://…` git URL; GitLab/Bitbucket public too) — NOT a GitHub Pages / static `marketplace.json` URL (that is Claude Code CLI-only), and its UI exposes **no branch field** (tracks the default branch; pin versions at the plugin-source level instead).
- **A marketplace added by direct `marketplace.json` URL cannot use relative-path sources** — Claude Code downloads only that file, so relative paths do not resolve. Use `github`, `url`, `npm` or `archive` sources for URL-based distribution.
- **The default APM Claude bundle has reduced fidelity vs. `apm install`.** It carries **skills** (`skills` field accepts a directory) and **commands** (`commands` field; APM writes each `*.prompt.md` to `commands/` as `*.md`). It does NOT carry **instructions** (no plugin component — `apm pack` copies them in but Claude ignores them; this repository's `baseline` re-delivers its always-on ones, and an index of its path-scoped ones, through its SessionStart hook — [bundle renderings](../../meta-steering/references/frontmatter-deploy.md#bundle-renderings)). **MCP servers** from `apm.yml` `dependencies.mcp` are packed into the bundle's `.mcp.json`, merged with any project-root `.mcp.json`, but `apm pack` drops every server's `env` and `headers`, `${VAR}` placeholders included, by design ([pack reference](https://github.com/microsoft/apm/blob/main/docs/src/content/docs/reference/cli/pack.md)): a server that needs a credential arrives without one. Passthrough keys such as `oauth` are kept since 0.39.4. This repository's packer restores them for Claude only: each `${VAR}` becomes a sensitive `userConfig` option (default empty) and the server is repeated inline in the Claude manifest with `${user_config.var}`, which overrides the `.mcp.json` copy; `.mcp.json` and `mcp.json` stay without it for the harnesses that have no such substitution. Observed on Claude Code 2.1.346: the value is asked for on enable, kept in `.credentials.json`, set non-interactively with `claude plugin configure <plugin> --values-stdin`, and sent as the header; an unset option sends an empty header. Cowork asks for nothing and drops a server whose option has no default, hence the empty default; Chat ignores such a server only when the URL holds the reference ([platform support](https://claude.com/docs/plugins/platform-support)). **Hooks** are declared in the manifest (`"hooks": "./hooks.json"`), with the scripts they reference copied in and their `${CLAUDE_PLUGIN_ROOT}` paths rewritten. **Agents** load from the plugin's `agents/` directory or the `agents` field, subject to the ignored fields listed under [Component Types](#component-types). Use `apm install` where native deployment is needed, and verify that the installed APM version preserves the required behavior. These caveats do not describe every native plugin format.
- **This repository's bundles add per-harness copies on top.** The packer (`llmctl-pack-marketplace`) renders each agent for Copilot CLI and Pi, and as a Codex role file that waits in the bundle until Codex plugins carry agents; writes each prompt as a user-invoked skill, which is how a prompt reaches Codex, Copilot and VS Code; and declares the bundle's hooks to Codex under `extensions.com.openai.hooks`. Claude ignores all of it. For Pi it also generates one extension per bundle at the marketplace root, carrying the bundle's always-on instructions, MCP servers and command hooks ([hooks.md](./hooks.md#pi-through-the-marketplace-extension)). What each bundle and copy contains: [meta-steering's bundle renderings](../../meta-steering/references/frontmatter-deploy.md#bundle-renderings).
- **Only Claude has plugin dependencies.** A Claude manifest's `dependencies` lists other plugins, by bare name in the same marketplace, `name@marketplace`, or an object with a semver `version` range resolved against `<name>--v<version>` tags ([dependencies](https://code.claude.com/docs/en/plugins/dependencies)). Observed on 2.1.346 with this repository's `llmctl-travel`: `claude plugin install` added `llmctl-baseline` ("+ 1 dependency"), and `claude plugin disable llmctl-baseline` was refused while `llmctl-travel` was installed. Agent Plugins 1.0, Codex (`plugin-materialization` manifest fields) and the Copilot CLI plugin reference have no dependency field, so there the requirement is documentation. Mixed scopes on 2.1.346: installing a dependant at one scope writes a second install record of an already-installed dependency at that scope (it still loads once); disabling a needed dependency is refused, uninstalling it is allowed with a warning and leaves the dependant failing to load until its install is re-run. A dependency in another marketplace needs `allowCrossMarketplaceDependenciesOn` in the depending marketplace, which APM cannot emit (this repository's TODO 3s).
- **APM cannot install these bundles for every target.** APM 1.0.0 installs an Agent Plugins bundle, which every bundle here is, only for the `copilot` target, as a declared dependency or by `name@marketplace`; for `claude` and `codex` it exits 1 and names a skill that could be installed loose. A Claude-format bundle carrying `displayName` is no longer parked: since 0.39.3 it installs as a native Claude plugin (checked on 1.0.0). Install through APM from the source packages instead.

### Private/managed marketplaces

- Limit approved sources with managed settings (Claude: `strictKnownMarketplaces` allowlist, `blockedMarketplaces`).
- Validate manifests and enforce provenance before rollout.
- Prefer internal review gates for plugins with hooks/MCP executables.

> Plugins can execute code through hooks and MCP servers. Treat plugin installation as code execution trust, not just metadata import.

## Local Development Workflow

### Minimal Claude-Compatible Plugin Structure

```text
my-plugin/
  .claude-plugin/
    plugin.json
  skills/
    my-skill/
      SKILL.md
  agents/
    helper.md
  hooks/
    hooks.json
  .mcp.json
  scripts/
    run-check.py
```

### Suggested workflow

1. Start with the smallest vertical slice (manifest + one skill).
2. Load locally (`--plugin-dir` or equivalent install-from-source flow).
3. Verify component discovery (skills, agents, hooks, MCP servers).
4. After edits, run `/reload-plugins`: it reloads skills, agents, hooks, plugin MCP servers and LSP servers (Claude Code). Restart the session for a monitor that changed mid-session; in `-p`, SDK and desktop sessions the reload does not connect or disconnect plugin MCP servers, and a reload that changes MCP tools needs `--force`.
5. Validate behavior with representative tasks and failure cases.
6. Package only after local validation passes.

### Debugging plugin load issues

- Validate manifest path and required fields first (`claude plugin validate .`).
- Confirm every configured component path exists and is relative.
- Check for format mismatches (`.claude-plugin/plugin.json` vs root `plugin.json`).
- Verify hook/MCP scripts have executable permissions where required.

## Quality Checklist

- Manifest contains required identity fields and valid naming.
- Component paths are valid, relative, and exist; root tokens used instead of absolute or user-home paths.
- Plugin is tested locally before any distribution step.
- `version` changes with every publishable change: Claude Code does not check it against semver, but an install stays on the old string until it moves. Set it in `plugin.json` or the marketplace entry, not both.
- Hooks/MCP components were reviewed as executable trust boundaries.
- Bundle does not flood the consumer's skill-discovery budget.

## Anti-Patterns

- Bundling unrelated domains in one plugin instead of focused packages.
- Shipping content changes without a version bump.
- Duplicating components that should be shared via APM dependencies.
- Overloading plugin docs with copied full schemas that quickly drift from upstream.

## Reference Links

- [Copilot CLI plugin reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference)
- [Claude plugins guide](https://code.claude.com/docs/en/plugins/overview)
- [Claude plugins reference](https://code.claude.com/docs/en/plugins/manifest-reference)
- [Claude plugin marketplaces](https://code.claude.com/docs/en/plugins/create-marketplace)
- [VS Code agent plugins](https://code.visualstudio.com/docs/agent-customization/agent-plugins)
- [Agent Plugins manifest](https://agent-plugins.org/plugin-authors/manifest)
- [Codex plugins](https://learn.chatgpt.com/docs/build-plugins)
- [OpenAI plugins](https://developers.openai.com/plugins/build/plugins)
- [APM pack a bundle](https://microsoft.github.io/apm/producer/build-a-plugin/)
- [APM package types](https://microsoft.github.io/apm/reference/package-types/)
