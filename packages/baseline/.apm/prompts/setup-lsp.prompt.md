---
description: "Converts language server definitions — names, pasted LSP config or a path to one — into an apm.yml dependencies.lsp block. Use when asked to add a language server (LSP) to a repository managed with APM. Not for the per-harness files (.lsp.json, .github/lsp.json), which APM generates."
argument-hint: "name language servers, paste an LSP config, or give a path to one"
---

Convert the language server definitions supplied with this command — `$ARGUMENTS`, server names, pasted config or a path to a config file; ask for them if it is empty — into an APM `dependencies.lsp` block for the target repository's `apm.yml`.

Load the [meta-harness skill](../skills/meta-harness/SKILL.md) and follow its [LSP reference](../skills/meta-harness/references/lsp.md) for the schema, the field mapping per target and the runtime rules. **Do not generate per-tool files** (`.lsp.json`, `.github/lsp.json`, `opencode.json`) — APM produces those on deploy.

Read the input file when given a path, and the target repository's `apm.yml` and existing LSP config to find servers already declared. Do not edit `apm.yml` or any other file — the block is the output, and the user pastes it.

## Steps

1. **Parse the input.** Accept a Claude Code plugin config (`.lsp.json`, or `lspServers` in `plugin.json`), a Copilot CLI config (`lsp-config.json` or `lsp.json`), a path to either, or a list of server names. If empty or unparseable, ask for the definitions and stop.
2. **Map each server** to an `apm.yml` entry in the reference's source form. Translate native field names back through its field mapping table. For a server given only by name, take the command, arguments and language IDs from that server's own documentation; mark any value that could not be read there as unverified instead of guessing it.
3. **Check each extension against the reference's runtime rules:** one server per extension, and the language ID the server documents. Compare with the servers the repository already declares.
4. **Keep secrets out.** Leave any credential-looking `env` value out of the block and name it in the output.

## Output

- A single fenced `yaml` block ready to paste under `dependencies.lsp` in the target repository's `apm.yml`.
- The binary each server needs on `PATH`, since APM writes configuration only.
- The APM targets that receive the configuration and the ones that do not, per the reference.
- A one-line flag for each of: an input field with no `apm.yml` equivalent, an extension another declared server already claims, a value marked unverified, a credential left out.

End with the reminder: run `apm install` and check the generated per-target file before relying on it.
