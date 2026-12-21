# .llmctl marketplace

The installable side of [`.llmctl`](https://github.com/siegenthalerroger/.llmctl), my collection of guidance for AI assistants. The plugins cover research, coding, infrastructure, product work and design. Pick the ones you need; adding the marketplace does not install the whole collection.

Start with [Before you start](#before-you-start), then choose your setup:

| Where you work | Install with |
| --- | --- |
| ChatGPT desktop, including Codex | [Desktop setup](#chatgpt-desktop) |
| Claude Desktop or Cowork | [Desktop setup](#claude-desktop) |
| Codex in the terminal | [Codex CLI](#codex-cli) |
| Claude Code | [Claude Code](#claude-code) |
| GitHub Copilot CLI or the GitHub Copilot app | [GitHub Copilot](#github-copilot) |
| GitHub Copilot in VS Code | [VS Code](#vs-code) |
| Pi | [Pi](#pi) |
| A project managed with APM | [APM](#apm) |

## Pick your plugins

| Plugin | What it helps with |
| --- | --- |
| `llmctl-baseline` | Research, troubleshooting, planning work and writing agent guidance |
| `llmctl-workflow` | Code delivery: TDD, worktrees, reviews, merge conflicts and linting |
| `llmctl-ops` | Helm, Kubernetes and OpenTofu/Terraform |
| `llmctl-product` | Writing epic and feature PRDs |
| `llmctl-design` | Design direction, colour, typography and presentations |
| `llmctl-python` | Modern Python: source standards, single-file scripts, and uv, ruff and ty tooling |
| `llmctl-go` | Modern Go: source standards, single-file programs, modules, golangci-lint and gopls |
| `llmctl-travel` | Destination timing checks, trip planning, entry requirements and itineraries |

`baseline` is the general starting point. Add `workflow` for code work, and the domain plugins where they fit. [CATALOG.md](CATALOG.md) lists every skill, agent, prompt, hook and MCP server each plugin carries, and which assistant receives it. An assistant can read [llms.txt](llms.txt) for the same overview.

`llmctl-travel` requires `llmctl-baseline`, whose research skill and agent it hands work to. Claude Code installs it with `llmctl-travel`, at the same scope (so a user-scope `llmctl-baseline` gets a second, project-scope entry when you install `llmctl-travel` for one project), and refuses to disable it while `llmctl-travel` needs it. It does let you uninstall it with a warning, after which `llmctl-travel` stops loading; run `claude plugin install llmctl-travel@llmctl-marketplace` again to restore `llmctl-baseline`. Pi installs every plugin. Everywhere else, including Claude Desktop and claude.ai, install `llmctl-baseline` yourself. Other plugins mention skills or agents from plugins they do not require only where they say what to do without them.

Each plugin carries a calendar version, `YYYY.M.N` — the year, the month, and which release of that package it was within the month. The catalogue in [apm.yml](apm.yml) lists what is published, and [CHANGELOG.md](CHANGELOG.md) what changed in each plugin's recent releases.

## Language servers

`llmctl-python`, `llmctl-go` and `llmctl-ops` declare language servers, which the assistant starts so it sees type and schema errors after an edit. Each binary must be on the `PATH` of the shell that starts the assistant:

- Python: `uv`. The `ty` server starts through `uvx`.
- Go: `gopls`, from `go install golang.org/x/tools/gopls@latest`.
- Ops Helm and YAML: `helm_ls` serves the YAML files and `.tpl` templates. Install it from its own release, since it is not on npm. Install `yaml-language-server` from npm with `npm install -g yaml-language-server`: `helm_ls` starts it by name, so `npx` is not enough.
- Ops OpenTofu: `tofu-ls` from its own release, since it is not on npm.

A missing binary costs only that server: the rest of the plugin works, and Claude Code lists the server under Errors in `/plugin`. Each file extension goes to one server, so with `llmctl-ops` installed `helm_ls` serves every YAML file, in place of any other YAML server. Claude Code does not start language servers in cloud sessions.

## Before you start

Install or update the assistant you want to use and sign in to it. For ChatGPT desktop and the terminal options below, you also need [Git](https://git-scm.com/downloads) so the app can download the marketplace.

Check Git in Terminal on macOS/Linux or PowerShell on Windows:

```sh
git --version
```

If it is missing, install it with `brew install git` on macOS with Homebrew, or `winget install --id Git.Git -e --source winget` on Windows. On Linux, use your distribution's package manager. Reopen your terminal and fully quit and reopen the desktop app after installation.

This repository is public. You do not need a GitHub login to download it over HTTPS. [GitHub CLI](https://cli.github.com/) is useful if you want to open issues or contribute a pull request later; it is not an installation prerequisite.

## Desktop setup

### ChatGPT desktop

Open the [ChatGPT desktop app](https://learn.chatgpt.com/docs/app) and go to **Plugins**.

1. Choose **Add marketplace**.
2. Enter the source below, use `main` for **Git ref**, and leave **Sparse paths** empty.
3. Add the marketplace, then select `llmctl-marketplace` and install the plugins you want.
4. Start a new conversation to use them.

```text
https://github.com/siegenthalerroger/.llmctl-marketplace.git
```

The desktop app can use the plugins in Codex. You do not need the Codex CLI for this setup. See OpenAI's [plugin guide](https://learn.chatgpt.com/docs/plugins) for supported surfaces and plugin management.

### Claude desktop

In [Claude Desktop](https://claude.com/download), open **Customize → Plugins**. For Cowork, open the Cowork tab first.

1. Under **Personal plugins**, open **+ → Add marketplace** (some versions label this menu **Add**).
2. Choose to add from a repository and enter the URL below.
3. Sync the marketplace, browse its plugins and install the ones you want.
4. Start a new conversation to use them.

```text
https://github.com/siegenthalerroger/.llmctl-marketplace.git
```

See Claude's [plugin guide](https://support.claude.com/en/articles/13837440-use-plugins-in-claude) for the current menus and available features.

### Give it a try

With `llmctl-baseline` installed and enabled, start a new conversation and ask:

```text
Help me turn a recurring correction I give my assistant into a reusable skill.
```

The assistant should use the authoring guidance and help you decide what belongs in the skill. If it does not find that guidance, check that the plugin is enabled and start a fresh conversation.

## Terminal and project setup

Run the shell commands in your terminal. Replace `PLUGIN_NAME` with a name from the [plugin table](#pick-your-plugins), such as `llmctl-baseline`.

### Codex CLI

Install the [Codex CLI](https://developers.openai.com/codex/cli/) if you do not have it, then run:

```sh
codex plugin marketplace add https://github.com/siegenthalerroger/.llmctl-marketplace.git
codex plugin add PLUGIN_NAME@llmctl-marketplace
codex plugin list
```

Start a new Codex session after installation. Within a session, `/plugins` opens the plugin browser. `codex plugin list` should show each plugin as `installed, enabled` with its version. Codex updates the marketplace when it starts; `codex plugin marketplace upgrade` does it now.

If you installed with `--sparse .agents/plugins --sparse plugins/llmctl-<name>-<version>`, the upgrade fails with `plugin source path is not a directory`, and a retry keeps the old version. Change that one entry once: in Codex's `config.toml`, set `plugins/llmctl-<name>-<version>` in `[marketplaces.llmctl-marketplace].sparse_paths` to `plugins/llmctl-<name>`, keep `.agents/plugins`, then run `codex plugin marketplace upgrade`.

`llmctl-baseline` adds its [always-on instructions](#always-on-instructions) with a session-start hook, and Codex runs a plugin's hook only after you approve it. Open `/hooks`, choose **Session start**, select the `llmctl-baseline` hook marked *new* and trust it, then start a new session. Codex asks again whenever the plugin's files change, including after every update, and marks the hook *modified*; until you approve it, the hook does not run and nothing else changes.

### Claude Code

Install [Claude Code](https://code.claude.com/docs/en/setup), then run:

```sh
claude plugin marketplace add https://github.com/siegenthalerroger/.llmctl-marketplace.git
claude plugin install PLUGIN_NAME@llmctl-marketplace
```

If you already have a Claude Code conversation open, use these commands there instead:

```text
/plugin marketplace add https://github.com/siegenthalerroger/.llmctl-marketplace.git
/plugin install PLUGIN_NAME@llmctl-marketplace
```

Start a new session after installation. `claude plugin list` should show each plugin with its version and `enabled`, and in a session `/skills` lists its skills as `PLUGIN_NAME:skill-name`. Use `/plugin` to browse and manage plugins.

Claude Code does not update plugins from a third-party marketplace such as this one unless you turn that on: in `/plugin`, open the **Marketplaces** tab, select `llmctl-marketplace` and turn on auto-update. Updates then arrive during a later session; run `/reload-plugins` to apply them. To update by hand, run `claude plugin update PLUGIN_NAME@llmctl-marketplace`; `claude plugin marketplace update` alone refreshes the listing and leaves installed versions as they are. Setting `DISABLE_AUTOUPDATER` or `DISABLE_UPDATES` also stops plugin updates, unless you set `FORCE_AUTOUPDATE_PLUGINS=1` as well.

`llmctl-workflow` includes the Context7 documentation server, which works without an API key at a lower rate limit. To use your [Context7 key](https://context7.com/dashboard), run `/plugin configure llmctl-workflow@llmctl-marketplace` in a session, or in your shell:

```sh
echo '{"context7_api_key": "YOUR_KEY"}' | claude plugin configure llmctl-workflow@llmctl-marketplace --values-stdin
```

Claude Code keeps the key in its credential store. Start a new session afterwards. In other assistants the plugin's Context7 server runs without a key; to use one there, add the server yourself with your key in a `CONTEXT7_API_KEY` header.

**Claude Code on the web and claude.ai.** Plugins you install on your computer stay there: cloud sessions do not load them, and do not add marketplaces a repository lists in its `.claude/settings.json`. Add the marketplace to your claude.ai account instead: at [claude.ai/customize/plugins](https://claude.ai/customize/plugins), choose **Add → Add marketplace**, enter `siegenthalerroger/.llmctl-marketplace` and install the plugins you want. They then load in cloud sessions, in Cowork, in chat on the web, desktop and mobile (skills and commands only), and in Claude Code on any computer where you are signed in to that account, where they appear as `PLUGIN_NAME@synced`. Turn on **Sync automatically** for the marketplace there to receive updates. On Team and Enterprise plans an owner decides whether members may add marketplaces.

### GitHub Copilot

Install the [Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli), then run:

```sh
copilot plugin marketplace add siegenthalerroger/.llmctl-marketplace
copilot plugin install PLUGIN_NAME@llmctl-marketplace
```

Start a new session after installation. `copilot plugin list` should show each plugin with its version, and `/agents` lists the plugin's agents as `PLUGIN_NAME:agent-name`. Copilot updates only its own marketplace on its own. For this one, add `"autoUpdate": true` to the `llmctl-marketplace` entry under `extraKnownMarketplaces` in `~/.copilot/settings.json`, or run `copilot plugin update --all`. The [GitHub Copilot app](https://docs.github.com/en/copilot/how-tos/github-copilot-app/customize-github-copilot-app) is built on the CLI and uses the same plugins; add the marketplace from its **Customize** page.

### VS Code

In VS Code with GitHub Copilot and the `chat.plugins.enabled` setting on, open this link to add the marketplace, then install plugins from the **Agent Customizations** editor:

```text
vscode://chat-plugin/add-marketplace?ref=siegenthalerroger%2F.llmctl-marketplace
```

To install one plugin directly, open this link with `PLUGIN_NAME` replaced:

```text
vscode://chat-plugin/install?source=siegenthalerroger%2F.llmctl-marketplace&plugin=PLUGIN_NAME
```

### Pi

[Pi](https://github.com/earendil-works/pi) installs the whole marketplace as one package, with the skills, commands and agents of every plugin. Each plugin that has always-on instructions, MCP servers or hooks also brings an extension, `pi/extensions/<plugin>.ts`, which adds them to Pi. Agents need the [pi-subagents](https://github.com/nicobailon/pi-subagents) extension.

```sh
pi install git:github.com/siegenthalerroger/.llmctl-marketplace
pi install npm:pi-subagents
```

To load only some plugins, replace the package's entry in `~/.pi/agent/settings.json` with the object form, one pattern per plugin. List the plugins' extensions too: without an `extensions` key, every plugin's MCP servers and hooks still load. A plugin with nothing for its extension to add has no file there. Agents are not filtered this way; turn them off with `pi config`.

```json
{
  "packages": [
    {
      "source": "git:github.com/siegenthalerroger/.llmctl-marketplace",
      "skills": ["plugins/llmctl-baseline/**", "plugins/llmctl-travel/**"],
      "prompts": ["plugins/llmctl-baseline/**", "plugins/llmctl-travel/**"],
      "extensions": ["pi/extensions/llmctl-baseline.ts", "pi/extensions/llmctl-travel.ts"]
    }
  ]
}
```

Each plugin's folder is `plugins/<name>`, with no version in it. If you copied an earlier version of this example, its `plugins/<name>-<version>/**` patterns match nothing now; replace them with the ones above, and rewrite any `!plugins/<name>-<version>/…` exclusion the same way. An exclusion that still names the versioned folder silently stops excluding. After you change the filters and update the checkout, reload or restart Pi once: until then it can still load from the versioned folder.

What a plugin's extension adds:

- **Always-on instructions**, as a section of the system prompt, so they survive compaction.
- **MCP servers**, registered with Pi's built-in MCP support. A complete entry (with a `command` or `url`) of the same name in `~/.pi/agent/mcp.json` or `.pi/mcp.json` takes precedence, which is how to configure one; add `"enabled": false` to such an entry to turn it off. An entry holding only `"enabled": false` does not. With MCP turned off (`--no-mcp`), Pi reports one extension error per server the plugins register; they are harmless. Servers that need a credential arrive without one, as everywhere else: add it in `mcp.json` under the same name. Pi does not support SSE, so an SSE server is left out with a warning at startup, and a name Pi does not accept is spelled with `_` instead (`microsoft.docs.mcp` becomes `microsoft_docs_mcp`).
- **Hooks**, run as Claude Code runs them: the same command, before a tool call (and able to block it), after a successful one, or when a session starts. They need the hook's runtime, such as `python3`, on your `PATH`.

Agents run through pi-subagents get part of this. An agent run in the background gets the instructions and the hooks; one run in the foreground gets neither. No agent gets the MCP servers' tools.

`pi list` should show the package, and in a session the skills are available as `/skill:name`. Pi tells you at startup when the marketplace has changed; `pi update --extensions` installs the update.

### APM

[APM](https://github.com/microsoft/apm#installation) installs these plugins from their source packages, not from this marketplace. That is the full deploy, with each assistant's native agents, rules and MCP configuration. Recent APM versions can install the bundles here only for GitHub Copilot. Follow the [source README's APM instructions](https://github.com/siegenthalerroger/.llmctl#deploy). A plugin's source directory is its name without `llmctl-`; for example, for `llmctl-baseline`:

```sh
apm install siegenthalerroger/.llmctl/packages/baseline --target claude
```

For Pi, `--target pi` installs one plugin's skills, commands and MCP servers from its source package. Agents, hooks and always-on instructions are not included; use the [Pi](#pi) route for those.

A project whose `apm.yml` already installs a bundle from this marketplace by its path, `plugins/llmctl-<name>-<version>`, needs that path changed. `apm update` rewrites it only when the project's `apm.lock.yaml` records the dependency as installed from this marketplace. Without such a lock entry, as in a fresh copy with only its `apm.yml`, both `apm install` and `apm update` fail on the old path: edit the dependency's `path` to `plugins/llmctl-<name>` and run `apm install`. A local path dependency always needs that edit.

## What to expect

Skills and commands are the main content to expect from these bundles everywhere. A command such as `reflect` or `plan-trip` is a slash command in Claude Code and Pi and a skill you invoke by name elsewhere: in Codex mention it with its full name, such as `$llmctl-baseline:reflect`, in GitHub Copilot type `/` and its name. The assistant does not start it on its own. What else loads depends on the assistant:

| Assistant | Agents | Model and effort per agent | Tool limits per agent |
| --- | --- | --- | --- |
| Claude Code, Claude Desktop, Cowork | Yes (not in Claude chat) | Yes | Yes |
| GitHub Copilot CLI and app | Yes | Yes¹ | Yes |
| Pi, with pi-subagents | Yes | Effort only² | Yes |
| Codex, ChatGPT desktop | Copy a role file by hand³ | Yes, once copied | No |

Plan and Code Reviewer are meant to be read-only but keep their shell, so only their own instructions stop them changing files through it. Explore has no shell on Claude, Copilot or Pi.

**GitHub Copilot.** ¹ Each agent uses the first model in its list that you can use, otherwise your session's model; `/subagents` changes it per agent. An agent with tool limits sees only these plugins' MCP servers plus GitHub's; agents without limits keep all of yours.

**Pi.** ² Agents run on your session's model unless you set one in `~/.pi/agent/settings.json`:

```json
{ "subagents": { "agentOverrides": { "explore": { "model": "provider/model-id" } } } }
```

Explore has no shell or search tool there, so it can only read files it is pointed at. An agent gets only the MCP tools its own definition selects from the servers you have configured.

**Codex.** ³ Codex plugins cannot carry agents yet, so every plugin's agents are also published as Codex role files in [codex/agents/](codex/agents/), at a path that does not change between releases. Copy the ones you want into your project's `.codex/agents/`; Codex runs the agent with your session's permissions. Codex keeps its own clone of this marketplace and updates it at startup, so refreshing a role later is one copy (the command is also at the top of each role file):

```sh
cp ~/.codex/.tmp/marketplaces/llmctl-marketplace/codex/agents/plan.toml .codex/agents/
```

## Check your install

`llmctl-baseline` includes the `install-doctor` skill. Ask your assistant whether your llmctl plugins are up to date, or run its script yourself, from the project you work in:

```sh
python3 <plugin directory>/skills/install-doctor/scripts/doctor.py
```

It reports which plugin versions Claude Code, Codex, Copilot CLI and Pi have installed against the latest here, whether a pasted copy of the always-on instructions or a copied Codex role file is outdated, and which manual steps your setup still needs. It reads your local files and this repository, and sends nothing about your machine anywhere.

## Edit checks

Two plugins run a small check after the assistant edits a file. They stay silent unless they find something.

| Plugin | Check | What it does |
| --- | --- | --- |
| `llmctl-baseline` | `mermaid-check` | After a Markdown edit, reports errors in its Mermaid diagrams |
| `llmctl-python` | `ruff-format` | After a Python edit, formats the file with ruff if your project uses ruff and has it installed |

To switch a check off, set `LLMCTL_HOOKS_OFF` to its name before starting the assistant, for example `LLMCTL_HOOKS_OFF=ruff-format`. Separate several names with commas, or use `all`.

They run in Claude Code and need `python3` on your PATH (`mermaid-check` also needs Node.js). Codex runs them once you trust them in `/hooks`, as for the [session-start hook](#codex-cli), Pi runs them through each plugin's [extension](#pi), and GitHub Copilot CLI has not been seen running them.

Which skills you actually use is your assistant's to track, and these plugins record nothing. Claude Code shows it with `/skill-doctor`, marks plugins you have not used recently in `/plugin`, and shows a plugin's context cost with `claude plugin details PLUGIN_NAME` ([Measure plugin usage](https://code.claude.com/docs/en/plugins/measure)).

## Always-on instructions

`llmctl-baseline` carries always-on instructions: its code, writing and working style. No plugin host loads instruction files from a plugin, so the plugin adds them to each session with a session-start hook instead, together with a short index of its file-specific conventions (documentation and agent-guidance files). The file-specific conventions of `llmctl-python` and `llmctl-ops` are not added this way; their skills load when the assistant judges them relevant. Claude Code runs that hook. In Pi the plugin's [extension](#pi) puts the instructions themselves in the system prompt and runs the hook for the index only. Codex runs it once you have trusted it in `/hooks` ([Codex CLI](#codex-cli)). GitHub Copilot CLI has not been checked yet, and Claude on the web, desktop chat and mobile, ChatGPT and Copilot Chat on github.com run no plugin hooks. Where the hook does not run, copy the plugin's block from [ALWAYS_ON_INSTRUCTIONS.md](ALWAYS_ON_INSTRUCTIONS.md) into your personal settings, including its first and last comment lines: they carry the version, so [install-doctor](#check-your-install) can tell when your copy is out of date.

| Where you work | Paste into |
| --- | --- |
| Claude on the web, desktop and mobile | **Settings → Profile**, the personal preferences field |
| ChatGPT, and Codex in the ChatGPT desktop app | **Settings → Personalization → Custom instructions**. Codex keeps these in its global `AGENTS.md`. |
| Claude Code | `~/.claude/CLAUDE.md` |
| Codex CLI | `~/.codex/AGENTS.md` |
| Copilot CLI | `~/.copilot/copilot-instructions.md` |
| Copilot Chat on github.com | **Personal instructions** in the Copilot Chat profile menu |

Cloud agents such as Codex cloud tasks and Claude Code on the web read only the repository they work in, so add the text to that repository's `AGENTS.md` if you want it there.

## Improve the guidance

Corrections and ideas belong in [`.llmctl`](https://github.com/siegenthalerroger/.llmctl). Open an issue with what you asked the assistant to do and what needed correcting, or send a focused PR. A rough draft is welcome.

The plugin bundles, marketplace manifests and [third-party notices](THIRD-PARTY-NOTICES.md) are generated from that source. Edit the source files under `packages/`; the [development and publishing guide](https://github.com/siegenthalerroger/.llmctl#developing-and-publishing) explains how to work on them and regenerate this repository.

## Licensing

Split, inherited from `.llmctl` — **CC-BY-SA-4.0** for the markdown content (skills, agents, instructions, references) and **MIT** for scripts and config. See [LICENSE](LICENSE); full texts are in [LICENSES/](LICENSES/) and inside every bundle.

The content half is copyleft: adapt a skill from a bundle and your adaptation must be CC-BY-SA-4.0 too, with attribution and a note that you changed it. Using it as-is, commercially or not, is unrestricted.

Two things are **not** covered by that split, and both are enumerated in the generated [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md): files carrying their own `license:` frontmatter field, and the third-party skills bundles vendor as APM dependencies (MIT and Apache-2.0). Each bundle ships only the licence texts it actually needs, plus an `apm.lock.yaml` recording the upstream `repo_url`, resolved commit, and a SHA-256 for every file it carries.
