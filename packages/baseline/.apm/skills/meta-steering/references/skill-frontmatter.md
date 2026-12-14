# SKILL.md Frontmatter Examples

**Contents:** [Description](#description) · [Third-Person Voice](#third-person-voice) · [Harness-Specific Fields](#harness-specific-fields)

## Description

Shape beats keyword density — directive phrasing with an explicit negative constraint is the dominant activation lever. See [the router, section 3](../SKILL.md#3-description-craft--all-four-types) for the empirical basis and full rule set.

**Good description (directive + negative constraint):**

```yaml
description: Toolkit for testing local web applications using Playwright (Chrome, Firefox, WebKit). ALWAYS invoke when asked to verify frontend functionality, debug UI behavior, capture browser screenshots, check for visual regressions, or read browser console logs. Do not hand-write Playwright scripts or guess at UI state from source alone — use this skill first.
```

**Poor description (vague):**

```yaml
description: Web testing helpers
```

Fails because it has no specific triggers, no keywords a user would actually say, and no stated capability.

**Poor description (keyword-stuffed but passive):**

```yaml
description: Playwright, testing, browser, UI, frontend, e2e, screenshots, visual regression, Chrome, Firefox, WebKit, console logs, automation, QA. Use when working with web testing.
```

Fails despite dense keyword coverage — it is passive capability-list phrasing with no directive verb and no negative constraint, the shape [section 3](../SKILL.md#3-description-craft--all-four-types) shows activating least reliably. Keywords belong inside the trigger clause of a directive sentence, not as a standalone list.

## Third-Person Voice

**Good (third person):**

```yaml
description: Processes Excel spreadsheets and generates summary reports. ALWAYS invoke when working with .xlsx files, pivot tables, or data aggregation tasks.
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

**`model` (Claude Code)** applies only when the user runs the skill as `/name`. When Claude invokes it on its own, or in plan or auto mode, the session keeps its model; with `context: fork` it is the forked subagent's model. Do not rely on it to route autonomous use to a cheaper model.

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
