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
| `llmctl-travel` | Destination timing checks, trip planning, entry requirements and itineraries |

`baseline` is the general starting point. Add `workflow` for code work, and the domain plugins where they fit.

Each plugin carries a calendar version, `YYYY.M.N` — the year, the month, and which release of that package it was within the month. The catalogue in [apm.yml](apm.yml) lists what is published.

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

Start a new Codex session after installation. Within a session, `/plugins` opens the plugin browser.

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

Start a new session after installation. Use `/plugin` to browse and manage plugins.

### GitHub Copilot

Install the [Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli), then run:

```sh
copilot plugin marketplace add siegenthalerroger/.llmctl-marketplace
copilot plugin install PLUGIN_NAME@llmctl-marketplace
```

Start a new session after installation. `/agents` lists the plugin's agents as `PLUGIN_NAME:agent-name`. The [GitHub Copilot app](https://docs.github.com/en/copilot/how-tos/github-copilot-app/customize-github-copilot-app) is built on the CLI and uses the same plugins; add the marketplace from its **Customize** page.

### Pi

[Pi](https://github.com/earendil-works/pi) installs the whole marketplace as one package: every plugin's skills and commands, and its agents. It cannot install a single plugin; turn off what you do not want with `pi config`. Agents need the [pi-subagents](https://github.com/nicobailon/pi-subagents) extension.

```sh
pi install git:github.com/siegenthalerroger/.llmctl-marketplace
pi install npm:pi-subagents
```

### APM

[APM](https://github.com/microsoft/apm#installation) installs these plugins from their source packages rather than from this marketplace: that is the full deploy, with each assistant's native agents, rules and MCP configuration. Recent APM versions also refuse or park the bundles here for some assistants. Follow the [source README's APM instructions](https://github.com/siegenthalerroger/.llmctl#deploy), for example:

```sh
apm install siegenthalerroger/.llmctl/packages/ops --target claude
```

## What to expect

Skills and commands are the main content to expect from these bundles everywhere. What else loads depends on the assistant:

| Assistant | Agents | Model and effort per agent | Tool limits per agent |
| --- | --- | --- | --- |
| Claude Code, Claude Desktop, Cowork | Yes (not in Claude chat) | Yes | Yes |
| GitHub Copilot CLI and app | Yes | Yes, from the agent's model list; if you have none of them, your session's model | Yes |
| Pi, with pi-subagents | Yes | Effort yes; model is your session's unless you set one (below) | Yes |
| Codex, ChatGPT desktop | Not yet: Codex plugins cannot carry agents. Each plugin with agents includes them as Codex agent files in `com.openai/agents/`; copy one into your project's `.codex/agents/` | Yes, once copied | No: Codex runs an agent with your session's permissions |

A read-only agent keeps its shell on every assistant, so it relies on its own instructions not to change files through it.

In Pi, the Explore agent has no shell and no search tool, so it can only read files it is pointed at. In the Copilot CLI and app, an agent with tool limits can use only the MCP servers these plugins bring, plus GitHub's; servers you added yourself are left out. Agents without limits keep all of yours. In Pi, agents get no MCP tools unless you use pi-mcp-adapter.

To run an agent on a model of your choosing in Pi, set it in `~/.pi/agent/settings.json`:

```json
{ "subagents": { "agentOverrides": { "explore": { "model": "provider/model-id" } } } }
```

In the Copilot CLI, `/subagents` sets each agent's model.

## Always-on instructions

Some plugins carry always-on instructions, such as `llmctl-baseline`'s writing and working style. No plugin host loads instruction files, and hosts that support plugins don't apply them from these bundles yet. To use them, copy the section for each plugin you installed from [ALWAYS_ON_INSTRUCTIONS.md](ALWAYS_ON_INSTRUCTIONS.md) into your personal settings:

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
