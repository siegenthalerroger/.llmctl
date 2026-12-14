---
name: "install-doctor"
description: "Checks the llmctl marketplace plugins installed on this machine against the latest published versions on every assistant that installed them, finds outdated pasted always-on instructions and copied Codex role files, and lists the manual setup steps still open; with opt-in logging, also reports which installed skills went unused. Use when asked whether the llmctl plugins are current or need updating, after updating them, when a skill, agent or always-on rule from them seems missing, or before pruning skills. Not for authoring or packing plugins — use meta-harness."
argument-hint: "[--offline] [--update-codex-roles] [--usage --days N]"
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

Reports, for the marketplace this skill was installed from: which plugin versions each harness on this machine has against the latest published ones, whether pasted always-on instructions and copied Codex role files are outdated or edited, and which manual steps remain. It reads local files only and changes nothing unless asked.

## Run it

Run the bundled script with Python 3.9 or later, from the repository the user is working in (it also checks that repository's `AGENTS.md`, `CLAUDE.md` and `.codex/agents/`):

```sh
python3 <this skill's directory>/scripts/doctor.py
```

- It reads the latest versions from the marketplace on GitHub. Pass `--offline` to use only the marketplace clones the harnesses keep locally, or `--source <dir>` for a clone the user names.
- `--json` prints the same report as data.
- `--update-codex-roles` overwrites outdated role files that carry the `llmctl-role` marker and were not edited. Ask the user before passing it.

Relay the report grouped as the script prints it, then the manual steps as a short list. Do not run the update commands it names unless the user asks.

## Skill usage

`python3 <this skill's directory>/scripts/doctor.py --usage --days 30` lists every skill of this marketplace's plugins installed in Claude Code with its use count and last use over the period, unused and rarely used ones first. It reads the log the baseline plugin's skill-usage hook writes, one line per use: time, skill, plugin, session id and whether the model or the user invoked it, nothing else.

- **Logging is off until the log file exists.** If the report says so, tell the user how to turn it on: `mkdir -p ~/.local/state/llmctl && touch ~/.local/state/llmctl/skill-usage.jsonl`. Deleting the file turns it off. Do not create it without being asked.
- **Only Claude Code writes the log.** Copilot CLI's skill tool has another name and Codex loads no plugin hooks, so their use is not counted; say so when the user works there.
- **A short log reads as disuse.** The report says when logging began; treat a skill as unused only over a period the log fully covers.
- Claude Code also has `/skill-doctor` (opened under `/plugin`, **Stats**), which shows each skill's context cost and how often it is used, from Claude Code's own records.

## Where no script can run

On claude.ai, the Claude desktop chat, ChatGPT or Copilot Chat on github.com, personal instructions are pasted text, not a file. A pasted copy of the always-on instructions starts with a comment like `<!-- llmctl-always-on llmctl-baseline 2026.12.2 sha256:… -->`. If that comment is in your context, report its version and compare it with the `llmctl-always-on` line of the same plugin in the marketplace's `ALWAYS_ON_INSTRUCTIONS.md`; a different hash means the pasted text is outdated. If it is not in your context, say that no marked copy is loaded.

## Gotchas

- **Pi loads what its settings select.** Pi installs the whole marketplace, and the object form of the package's entry in `~/.pi/agent/settings.json` narrows which skills, prompts and extensions load. The script applies that filter, but not resources switched off with `pi config`.
- **A plugin removed from the marketplace** shows as "no longer published"; uninstall it with the harness's own command.
- **A Codex role or pasted block without the marker** (copied before markers existed) is invisible to the script. Replace it with the current copy, markers included.
- **Installed with `apm install`** rather than from the marketplace, the skill has no marketplace manifest beside it, so name the marketplace clone with `--source`.
- **An "edited" copy** no longer hashes to its own marker. The script never overwrites one; show the user the difference and let them merge.
