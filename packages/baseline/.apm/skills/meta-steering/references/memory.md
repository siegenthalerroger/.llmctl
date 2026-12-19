# Agent Memory Across Surfaces

**Contents:** [Layers](#layers) · [The matrix](#the-matrix) · [Per-surface notes](#per-surface-notes) · [Common ground](#common-ground) · [Not established](#not-established) · [Sources](#sources)

What each surface that installs this repository's plugins persists between sessions, who writes it, whether a plugin or an instruction can steer it, and whether it travels. Read it before writing guidance that tells an agent to remember something, and before assuming a note saved on one surface is visible on another. Every cell was read from the vendor's documentation on 2026-12-19; the bracketed keys resolve in [Sources](#sources), each with the page and the date it was read. "Not documented" is a finding: the page was read and does not say. Versions inspected locally: Claude Code 2.1.353, Codex CLI 0.179.0, Pi 1.10.0.

## Layers

Three different things get called memory. Keep them apart, because the vendors do.

| Layer | Written by | Loaded | Example |
|---|---|---|---|
| Instruction files | The user, or the agent when asked to edit them | In full at session start (size caps apply) | `CLAUDE.md`, `AGENTS.md`, `.github/copilot-instructions.md` — see [instructions.md](./instructions.md) |
| Agent-written notes | The agent, on its own judgement or when asked | An index at session start, topic files on demand | Claude Code auto memory, Codex memories, VS Code `/memories/` |
| Product memory | The product, from chat history or saved facts | Selected server-side, outside the file system | Claude chat memory, ChatGPT memory, Copilot Memory |

## The matrix

| Surface | Where it lives | Who writes it | Can a plugin or an instruction steer it | Travels between surfaces |
|---|---|---|---|---|
| **Claude Code** (CLI, IDE, Desktop Code tab) | Auto memory: `~/.claude/projects/<project>/memory/`, a `MEMORY.md` index plus topic files; `<project>` comes from the git repository, so worktrees share it. Instructions: `CLAUDE.md` at managed, user, project and local scope [CC1] | Auto memory: Claude, from corrections and preferences, four types (`user`, `feedback`, `project`, `reference`); a `modified` timestamp is added on write. Instructions: the user [CC1] | Instruction: asking Claude to "remember" saves to auto memory, "add this to CLAUDE.md" writes the file [CC1]. Settings `autoMemoryEnabled`, `autoMemoryDirectory`, env `CLAUDE_CODE_DISABLE_AUTO_MEMORY` [CC1]. Plugin: a plugin agent may declare `memory:` (`user`, `project`, `local`), which gives it its own `agent-memory/<name>/` directory; no other plugin component is documented as touching memory [CC2][CC3] | Same machine and repository: CLI and the Desktop Code tab read the same files [CC1][CC4]. Not shared with claude.ai chat memory (not documented) [CC4]. Cloud sessions: not documented [CC5] |
| **Claude Code on the web** (cloud sessions) | Not documented | Not documented | Not documented | Not documented [CC5] |
| **Claude chat** (claude.ai, Desktop chat, mobile) | Server-side topics under Settings > Your Claude; one set for chats outside projects, one per project [CH1] | Claude, as topics during the chat; the user can ask Claude to save, change or forget, and edits topics in settings [CH1] | Plugin and instruction: not documented [CH1]. Settings: memory on or off, per-chat off, incognito, per-project "Use account memory" [CH1] | Web, Desktop and mobile share it; Cowork shares it only when the task runs in the cloud; zip export and paste-in import move it between products [CH1][CH2]. Not Claude Code (not documented) |
| **Cowork** | Local tasks: memory stays with those tasks and is not the chat memory. Cloud tasks: the chat memory. Projects: each project has its own memory and its own instructions [CH1][CH3]. Desktop with a third-party provider keeps a `CLAUDE.md` plus a `memory/` folder of Markdown notes under `local-agent-mode-sessions/` [CH4] | Claude, during tasks; the user edits or deletes notes in Settings > Your Claude [CH4]. Project instructions: the user [CH3] | Project instructions guide tasks [CH3]; a task can switch memory off before its first message [CH3]. An administrator can switch memory off for a third-party deployment with `disabledBuiltinTools` [CH4]. Plugin: not documented | Local task memory stays on the device and is not synced to a server (third-party deployment) [CH4]; cloud tasks share chat memory [CH1]. Layout for the standard Desktop app: not documented |
| **Copilot CLI** | Copilot Memory, held by GitHub rather than on disk: repository facts (shared with collaborators, one repository) and user preferences (follow the user) [GH1] | Copilot, as it works, or when asked; only the root agent can store, subagents may read [GH2]. Bulk import with `copilot memories import FILE` (JSONL) [GH2][GH3] | Instruction: the user can state a preference or ask Copilot to remember, and says whether it applies to the repository or to them [GH1][GH2]. GitHub tells authors to put rules that must hold in custom instructions, because neither mechanism guarantees compliance [GH1][GH2]. Interactive sessions: a local setting, on by default; programmatic: `--enable-memory` per run [GH1]. Plugin: not documented | Shared with the other Copilot surfaces: app, Chat, VS Code, code review, cloud agent, Agentic Autofix, GitHub Mobile, Slack, Teams [GH1]. Code review and Agentic Autofix never apply user-level preferences [GH1] |
| **VS Code Copilot** | Copilot harness: the same Copilot Memory as above, on automatically subject to account and organisation policy. The deprecated Local harness has a file tool: `/memories/` (user), `/memories/repo/`, `/memories/session/`, on the machine [VS1][VS2] | Copilot Memory: Copilot [GH1]. Local tool: the agent writes from natural-language requests and picks the scope [VS1] | Instruction files `.github/copilot-instructions.md`, `AGENTS.md`, `CLAUDE.md`, `*.instructions.md` carry reviewed guidance; memory files are not shared project guidance [VS1][VS2]. Plugin: not documented | Copilot Memory is shared with Copilot CLI, cloud agent and code review [VS1][GH1]. Local files: not documented as synced; the experimental `chat.copilot.memory.local.enabled` store lives in the working tree [VS1] |
| **Codex CLI** | `$CODEX_HOME/memories_v2/` in a fresh profile, `$CODEX_HOME/memories/` where that directory already exists (default home `~/.codex`) [OA1]. The 0.179.0 binary names `MEMORY.md`, `memory_summary.md`, `raw_memories.md` and `rollout_summaries/` in that store [L2] | Codex, in the background: it summarises idle, eligible chats and consolidates them; secrets are redacted from generated fields [OA1]. Off by default (feature `memories`, stable, `false` in 0.179.0) [OA1][L2] | `memories.*` config keys (`generate_memories`, `use_memories`, `disable_on_external_context`, model overrides) and `/memories` per chat [OA1]. Instruction: OpenAI says to keep required guidance in `AGENTS.md` or checked-in docs and treat memories as a recall layer [OA1]; Codex reads `AGENTS.md` up to 32 KiB, and nothing documents it writing there [OA2]. Plugin: not documented | CLI, desktop app and IDE share the store of the host they run on; it does not move between machines, and ChatGPT web uses a separate system [OA1] |
| **ChatGPT desktop / Codex app** | Codex tasks: the local Codex store above, enabled in Settings > Personalization [OA1]. Chat: ChatGPT memory, saved memories plus reference chat history, managed under Settings > Personalization > Memory [OA3] | Codex store: Codex [OA1]. ChatGPT: ChatGPT, or when asked; the user edits, deletes or turns it off [OA3] | Codex: as the CLI. ChatGPT: the user asks it to remember or forget; project-only memory limits a project to its own chats [OA3]. Plugin: not documented [OA1][OA3] | Codex store: per host, same as the CLI [OA1]. ChatGPT memory: the OpenAI help page does not say whether Codex reads it; OpenAI's Codex page says the web client uses ChatGPT memory and local clients a separate store [OA1][OA3] |
| **Pi** | No memory store documented. Sessions are saved automatically unless `--no-session`; context files `AGENTS.md`, `AGENTS.override.md`, `CLAUDE.md` load from the agent directory (`~/.pi/agent/`) and project directories [PI1] | Sessions: Pi. Context files: the user [PI1] | An extension can inject or write anything (extension API), but no memory convention is documented [PI1]; this repository's generated Pi extension carries the bundle's always-on instructions [R1] | Sessions and context files stay on the machine; nothing documented moves them [PI1] |

## Per-surface notes

- **Claude Code limits.** The first 200 lines or 25 KB of `MEMORY.md` load at session start, whichever comes first; topic files load on demand. Past the limit a write still succeeds and Claude Code returns an error telling Claude to rewrite the index. Memory files are excluded from the transcript retention sweep. Subagent `memory:` is part of auto memory: turning auto memory off disables it, and Read, Write and Edit are added to the subagent's tools [CC1][CC2]. Plugins: a `CLAUDE.md` at a plugin root is not loaded as context [CC3], so a plugin carries standing instructions as a skill or, in this repository, a session-start hook; `${CLAUDE_PLUGIN_DATA}` is a plugin's own persistent directory, documented for dependencies and caches, not as memory [CC3].
- **Claude chat.** Memory is not applied in projects with account memory off, in Cowork tasks that run locally, in shared chats or in incognito chats. Deleted topics stay recoverable for up to 30 days. The legacy experience summarises every 24 hours instead of saving topics; Enterprise organisations on it cannot import or export [CH1][CH2].
- **Copilot Memory.** You cannot create or edit an individual memory on GitHub.com; users with write access view and delete repository facts in repository settings. Asking Copilot to forget only downvotes; deletion is a settings action. Expiry: the default is 90 days and an upvote resets it; owners may set repository facts between 7 and 180 days [GH1][GH2]. In Business and Enterprise, user-level preferences stay off until an owner enables the policy [GH1].
- **Codex store.** Two models write it in two phases (per-chat extraction, then global consolidation), so a note appears after a chat goes idle, not at once [OA1]. `memories.disable_on_external_context` keeps chats that used MCP tools or web search out of generation [OA1]. The 0.179.0 binary lists a stable `external_agent_memory_import` feature and an under-development `chronicle` feature; the page read does not describe the first [L2].

## Common ground

What the survey shows across vendors, independent of any one surface.

1. **Two kinds of content, split the same way everywhere.** Instructions are written by people, loaded whole and meant for rules; notes are written by the agent, indexed and meant for learned context. Anthropic, GitHub, Microsoft and OpenAI each say that a rule which must hold belongs in the instruction file, not in memory [CC1][GH1][VS1][OA1].
2. **The agent decides what to save, and nothing guarantees it.** Claude "decides what's worth remembering"; GitHub states that asking Copilot to store a memory does not guarantee it [CC1][GH2].
3. **Three scopes recur:** the user across projects, the repository or project, and the session or task [CC1][CC2][GH1][VS1][CH1].
4. **Notes are derived-context only.** Claude skips what the code or `CLAUDE.md` already shows; VS Code says memory files are not shared project guidance; Codex calls memories a recall layer [CC1][VS1][OA1].
5. **Staleness is handled by the product, not by the author:** an index size cap that forces curation and a `modified` stamp (Claude Code), expiry that an upvote resets (Copilot), consolidation (Codex) [CC1][GH1][OA1].
6. **Nothing stored is portable between vendors.** The only cross-product movement is import and export: a zip of Markdown from Claude chat, a paste-in import, a JSONL import for Copilot [CH2][GH2][GH3].
7. **No surface documents a plugin API for memory.** The nearest is the `memory:` field of a Claude Code plugin agent [CC3]. An instruction is the only portable lever, and the only documented effect of one is the agent being asked to remember or to edit a file.
8. **Do not save secrets.** VS Code says so outright; Codex redacts [VS1][OA1].
9. **Locality splits the surfaces.** Claude Code, Codex and the VS Code Local harness keep files on the machine; Claude chat, ChatGPT and Copilot Memory keep the store server-side.

## Not established

- Claude Code on the web: whether cloud sessions keep or load auto memory is not on the page read [CC5].
- Whether Claude Code and claude.ai chat memory ever meet: neither page mentions the other [CC4][CH1].
- The on-disk layout of Cowork memory on the standard Desktop app: only the third-party deployment page documents paths [CH4].
- Copilot CLI's `/memory` slash command and `--enable-memory` flag by name: the flag is stated on the Copilot Memory page [GH1]; the command reference page returned no memory entry beyond `copilot memories import` in the part read, and the slash-command table was cut off [GH3]. A GitHub changelog said to describe `/memory on|off|show` was not read.
- Copilot expiry: the Copilot Memory page says 90 days, the VS Code memory page says unused entries are deleted after 28 days. The GitHub page is the service owner's and is weighted higher; the VS Code page may predate the change [GH1][VS1].
- `autoMemoryDirectory` and `CLAUDE_CODE_PROJECT_DIR_NAME`: documented on the Claude Code memory page [CC1], but neither string occurs in the installed 2.1.353 `cli.js`, while `autoMemoryEnabled`, `CLAUDE_CODE_DISABLE_AUTO_MEMORY` and `agent-memory-local` do [L1]. Treat both as unverified on that build.
- Pi: no memory documentation exists in the 1.10.0 package docs; community extensions were not surveyed.
- ChatGPT desktop chat memory versus the Codex store: not documented in one place [OA1][OA3].

## Sources

All read on 2026-12-19. Pages marked local were read from the installed package or binary.

| Key | Page | What it established |
|---|---|---|
| CC1 | [Claude Code: How Claude remembers your project](https://code.claude.com/docs/en/memory) | CLAUDE.md scopes, auto memory paths, types, limits, settings, `/memory` |
| CC2 | [Claude Code: Subagents, enable persistent memory](https://code.claude.com/docs/en/sub-agents) | The `memory:` field, three scopes, paths, tool additions |
| CC3 | [Claude Code: Add components to a plugin](https://code.claude.com/docs/en/plugins/components) | Plugin agent fields (`memory` supported), `CLAUDE.md` at a plugin root not loaded, `${CLAUDE_PLUGIN_DATA}` |
| CC4 | [Claude Code Desktop](https://code.claude.com/docs/en/desktop) | The Code tab shows Instructions and Memory of the folder; Cowork sources configuration from claude.ai |
| CC5 | [Claude Code on the web](https://code.claude.com/docs/en/claude-code-on-the-web) | No mention of memory (searched) |
| CH1 | [Claude help: chat search and memory](https://support.claude.com/en/articles/11817273-use-claude-s-chat-search-and-memory-to-build-on-previous-context) | Chat memory authorship, scopes, surfaces, controls |
| CH2 | [Claude help: import and export your memory](https://support.claude.com/en/articles/12123587-import-and-export-your-memory-from-claude) | Zip export, paste-in import, plan limits |
| CH3 | [Claude help: Cowork and chat are one Claude](https://support.claude.com/en/articles/16761823-claude-cowork-and-chat-are-one-claude) | Local Cowork task memory stays local; project instructions |
| CH4 | [Claude Desktop on third-party platforms: user identity and local data](https://claude.com/docs/cowork/3p/data-storage) | Third-party deployment only: memory paths, controls, `disabledBuiltinTools` |
| GH1 | [GitHub Docs: About GitHub Copilot Memory](https://docs.github.com/en/copilot/concepts/agents/copilot-memory) | Scopes, surfaces, expiry, enablement, editing |
| GH2 | [GitHub Docs: Creating memories](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/copilot-memory/create-memories) | Who stores, approvals, bulk import, delete versus forget |
| GH3 | [GitHub Docs: Copilot CLI command reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference) | `copilot memories import`; no other memory entry in the part read |
| VS1 | [VS Code: Memory in agents](https://code.visualstudio.com/docs/agents/run/memory.md) | Local file scopes, Copilot Memory relation, 28-day figure, no-secrets rule |
| VS2 | [VS Code: Custom instructions](https://code.visualstudio.com/docs/agent-customization/custom-instructions) | Instruction files per harness; no memory content |
| OA1 | [OpenAI: Memories](https://learn.chatgpt.com/docs/customization/memories.md) | Codex store location, enablement, config keys, surfaces, redaction |
| OA2 | [OpenAI: AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md) | Instruction chain, 32 KiB cap, no documented agent writes |
| OA3 | [OpenAI Help: Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq) | ChatGPT saved memories and chat history, controls |
| PI1 | Pi 1.10.0 package docs, local: `docs/configuration.md`, `docs/sessions.md`, `docs/cli.md`, searched for memory | Context files, session persistence, no memory feature |
| L1 | Claude Code 2.1.353 `cli.js`, local | Which memory settings the build contains |
| L2 | Codex CLI 0.179.0, `codex features list` and the binary's strings, local | `memories` and `external_agent_memory_import` features, store file names |
| R1 | [README.marketplace.md](https://github.com/siegenthalerroger/.llmctl/blob/main/README.marketplace.md) | Always-on instructions delivered through a session-start hook and the Pi extension |
