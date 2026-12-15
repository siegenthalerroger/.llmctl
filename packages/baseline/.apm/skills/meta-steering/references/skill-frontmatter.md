# SKILL.md Frontmatter Examples

**Contents:** [Description](#description) · [Third-Person Voice](#third-person-voice) · [Harness-Specific Fields](#harness-specific-fields)

## Description

What it does, when to use it, and what it leaves to a named sibling, in plain words. See [the router, section 3](../SKILL.md#3-description-craft--all-four-types) for the sources and the full rule set.

**Good description:**

```yaml
description: Tests local web applications in a real browser with Playwright (Chrome, Firefox, WebKit) and reports what it saw. Use when asked to verify frontend behaviour, debug a UI that misbehaves, capture screenshots, check for visual regressions or read browser console logs, including when the user only says a page "looks wrong". Not for unit tests of components without a browser — use component-testing.
```

**Poor description (vague):**

```yaml
description: Web testing helpers
```

Fails because it has no specific triggers, none of the words a user would actually say, and no stated capability.

**Poor description (keyword-stuffed but passive):**

```yaml
description: Playwright, testing, browser, UI, frontend, e2e, screenshots, visual regression, Chrome, Firefox, WebKit, console logs, automation, QA. Use when working with web testing.
```

Fails despite dense keyword coverage: it says nothing about what the skill produces or when it applies, and a keyword list has no measured effect on activation. Trigger words belong inside the "Use when" clause, as the phrasings a user would write.

**Poor description (summarises the procedure):**

```yaml
description: Tests web apps by starting the dev server, opening each route in Playwright, taking a screenshot and diffing it against the baseline.
```

Fails because the agent can follow the description instead of reading the body, and skip every step it does not mention.

**Poor description (shouted):**

```yaml
description: ALWAYS invoke for ANY web testing. You MUST use this skill — do NOT test without it.
```

Fails because current models overtrigger on capitals and absolute wording, and it names no trigger a model can match.

## Third-Person Voice

**Good (third person):**

```yaml
description: Processes Excel spreadsheets and generates summary reports. Use when working with .xlsx files, pivot tables or data aggregation, even if the user calls it a "sheet" or "workbook".
```

**Poor (first/second person):**

```yaml
description: I can help you process Excel files and create reports for you.
```

Use third person ("Processes", "Generates") — not first person ("I can") or second person ("You can use this to").

## Harness-Specific Fields

Not part of the portable spec — verify against current target docs before relying on them.

**`when_to_use` (Claude Code)** — overflow trigger phrases, appended to `description` in discovery (combined text truncates at 1536 chars):

```yaml
description: Toolkit for testing local web applications using Playwright.
when_to_use: When the user mentions flaky e2e tests, visual diffs, headless browser automation, or asks to reproduce a bug in Chrome/Firefox/WebKit.
```

**`paths` (Claude Code)** — restricts automatic activation to work on matching files; it narrows when the skill loads and does not force loading:

```yaml
paths:
  - "**/*.spec.ts"
  - "playwright.config.*"
```

**`model` (Claude Code)** applies only when the user runs the skill as `/name`. When Claude invokes it on its own the session keeps its model, and the same can happen in plan mode, in auto mode or under model restrictions; with `context: fork` it is the forked subagent's model. Do not rely on it to route autonomous use to a cheaper model.

**`hooks` (Claude Code)** in skill, command or agent frontmatter cannot approve a tool call in auto mode: since 2.1.345 auto mode ignores their approvals, while hooks in settings and plugins still approve.

**`context: fork` (Claude Code; VS Code, experimental)** — run the skill body as an isolated subagent instead of loading it inline:

```yaml
context: fork
```

**`user-invocable: false`** — background knowledge with no `/` menu entry (independent of `disable-model-invocation`, which blocks autonomous invocation):

```yaml
user-invocable: false
```

**`argument-hint`** — shown during `/` autocomplete, so it belongs only on a user-invocable skill:

```yaml
argument-hint: "[test-file]"
```
