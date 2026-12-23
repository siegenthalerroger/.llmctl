---
name: "install-doctor"
description: "Checks installed llmctl plugins against the latest published versions and reports stale or misplaced llmctl files. Use when asked whether the plugins are current, or when their skills or rules seem missing or duplicated. Not for packing plugins — use meta-harness."
argument-hint: "[--offline] [--update-codex-roles]"
metadata:
  provenance:
    authoritativeSpec:
      - "https://code.claude.com/docs/en/plugins/loading"
      - "https://code.claude.com/docs/en/plugins/install"
      - "https://code.claude.com/docs/en/commands"
      - "https://code.claude.com/docs/en/costs"
      - "https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference"
      - "https://developers.openai.com/plugins/build/plugins"
      - url: "https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md"
        tracking:
          revision: "bec1e0f5a4957218a36a251811523c0ac2f8bf86"
---

# Install Doctor

Reports, for the marketplace this skill was installed from: which plugin versions each harness on this machine has against the latest published ones, whether pasted always-on instructions and copied Codex role files are outdated or edited, what the harnesses left behind or the user copied outside the plugins, and which manual steps remain. It reads local files only and changes nothing unless asked.

## Run it

Run the bundled script with Python 3.9 or later, from the repository the user is working in (it also checks that repository's `AGENTS.md`, `CLAUDE.md` and `.codex/agents/`):

```sh
python3 <this skill's directory>/scripts/doctor.py
```

- It reads the latest versions from the marketplace on GitHub. Pass `--offline` to use only the marketplace clones the harnesses keep locally, or `--source <dir>` for a clone the user names.
- `--json` prints the same report as data.
- `--update-codex-roles` overwrites outdated role files that carry the `llmctl-role` marker and were not edited. Ask the user before passing it.

Relay the report grouped as the script prints it, then the manual steps as a short list. Do not run the update commands it names, or delete anything it lists, unless the user asks.

## Beyond the script

The script checks what can be told from files and from each CLI's `--version`; it is not a complete inventory. Besides versions and copies it reports:
- **Marketplace and updates:** per harness, whether the registered source is the published repository or a fork, old URL, local path or pinned ref; whether auto-update is on; how far the harness's marketplace clone is behind; and the harness version.
- **Prerequisites:** a harness older than a feature a bundle uses; a hook's interpreter or tool not on PATH; hooks switched off by `LLMCTL_HOOKS_OFF`; Codex plugin hooks never trusted or switched off in `/hooks`; an MCP launcher (`gh`, `npx`, `uvx`) not on PATH; a plugin's MCP server also defined by hand; Claude Code plugin options with no value (never their values).
- **Leftovers and stray copies:** cached versions, plugin data and settings entries the harnesses kept for plugins no longer installed, and skills, agents or commands outside the plugins that share a name with a plugin's.

A name match is a lead, not proof: open the file before calling it a copy of llmctl's. The script prints a **Not checked** section for what it could not establish on this machine. Check these by hand, and report what you find in the same terms (what, where, a suggested fix):
- whether a Codex hook trusted earlier has since been modified (`/hooks` marks it);
- on macOS, whether a sensitive Claude Code plugin option is set (`/plugin configure <plugin>@<marketplace>` shows it without the value);
- duplicate MCP servers in Copilot CLI's project files (`.mcp.json`, `.github/mcp.json`);
- whether Copilot CLI's global `autoUpdate` setting or `COPILOT_AUTO_UPDATE` affects a marketplace you added;
- resources switched off with `pi config`;
- an older `apm install` of these packages (`~/.apm/`, or rules and agents it deployed into a harness's folders), a marketplace added twice under different names, and anything else that looks like llmctl content outside the plugin directories.

## Past sessions

After the report, suggest that the user run `/insights` in Claude Code to look for friction across past sessions. That command analyses the sessions through the session's model provider, whereas the doctor script never reads or sends session content. `/insights` is not available in cloud sessions. Only suggest it; never run it yourself.

## Where no script can run

On claude.ai, the Claude desktop chat, ChatGPT or Copilot Chat on github.com, personal instructions are pasted text, not a file. A pasted copy of the always-on instructions starts with a comment like `<!-- llmctl-always-on llmctl-baseline 2026.12.2 sha256:… -->`. If that comment is in your context, report its version and compare it with the `llmctl-always-on` line of the same plugin in the marketplace's `ALWAYS_ON_INSTRUCTIONS.md`; a different hash means the pasted text is outdated. If it is not in your context, say that no marked copy is loaded.

## Gotchas

- **Pi loads what its settings select.** Pi installs the whole marketplace, and the object form of the package's entry in `~/.pi/agent/settings.json` narrows which skills, prompts and extensions load. The script applies that filter, but not resources switched off with `pi config`.
- **A plugin removed from the marketplace** shows as "no longer published"; uninstall it with the harness's own command.
- **A Codex role or pasted block without the marker** (copied before markers existed) is invisible to the script. Replace it with the current copy, markers included.
- **Installed with `apm install`** rather than from the marketplace, the skill has no marketplace manifest beside it, so name the marketplace clone with `--source`.
- **An "edited" copy** no longer hashes to its own marker. The script never overwrites one; show the user the difference and let them merge.
