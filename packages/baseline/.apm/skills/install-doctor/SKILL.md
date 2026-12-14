---
name: "install-doctor"
description: "Checks the llmctl marketplace plugins installed on this machine against the latest published versions on every assistant that installed them, finds outdated pasted always-on instructions, copied Codex role files and llmctl content left in the wrong places, and lists the manual setup steps still open. Use when asked whether the llmctl plugins are current or need updating, after updating them, when a skill, agent or always-on rule from them seems missing or shows up twice, or after removing them. Not for authoring or packing plugins — use meta-harness."
argument-hint: "[--offline] [--update-codex-roles]"
metadata:
  provenance:
    authoritativeSpec:
      - "https://code.claude.com/docs/en/plugins/loading"
      - "https://code.claude.com/docs/en/plugins/install"
      - "https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-plugin-reference"
      - "https://developers.openai.com/plugins/build/plugins"
      - "https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md"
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

The script checks what can be told from files alone; it is not a complete inventory. Its **Leftovers and stray copies** section covers:
- cached plugin versions, plugin data and settings entries the harnesses kept for plugins no longer installed;
- skills, agents and commands in user or project folders (`~/.claude/skills`, `.agents/skills`, `.github/agents` and the like) that share a name with one an installed plugin carries.

A name match there is a lead, not proof: open the file and check whether it is a copy of llmctl's before calling it one. Look further when the symptoms point elsewhere, and report what you find in the same terms (what, where, a suggested fix):
- an older `apm install` of these packages (`~/.apm/`, or rules and agents it deployed into a harness's folders);
- a marketplace added twice under different names;
- a hook or MCP server from these plugins configured by hand as well;
- anything else that looks like llmctl content outside the plugin directories.

## Where no script can run

On claude.ai, the Claude desktop chat, ChatGPT or Copilot Chat on github.com, personal instructions are pasted text, not a file. A pasted copy of the always-on instructions starts with a comment like `<!-- llmctl-always-on llmctl-baseline 2026.12.2 sha256:… -->`. If that comment is in your context, report its version and compare it with the `llmctl-always-on` line of the same plugin in the marketplace's `ALWAYS_ON_INSTRUCTIONS.md`; a different hash means the pasted text is outdated. If it is not in your context, say that no marked copy is loaded.

## Gotchas

- **Pi loads what its settings select.** Pi installs the whole marketplace, and the object form of the package's entry in `~/.pi/agent/settings.json` narrows which skills, prompts and extensions load. The script applies that filter, but not resources switched off with `pi config`.
- **A plugin removed from the marketplace** shows as "no longer published"; uninstall it with the harness's own command.
- **A Codex role or pasted block without the marker** (copied before markers existed) is invisible to the script. Replace it with the current copy, markers included.
- **Installed with `apm install`** rather than from the marketplace, the skill has no marketplace manifest beside it, so name the marketplace clone with `--source`.
- **An "edited" copy** no longer hashes to its own marker. The script never overwrites one; show the user the difference and let them merge.
