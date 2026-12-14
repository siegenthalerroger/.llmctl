---
name: "troubleshooting"
description: "Diagnoses failures to their root cause before anything is changed: failing or hanging commands, tool quirks, version skew and Docker container problems. Use when a command fails, hangs or behaves unexpectedly, before editing configuration to fix it, and when an error message is all there is to go on. Not for planning new work — use the Plan agent."
---

# Troubleshooting Workflow

## Execute, Don't Suggest
- Run **diagnostic** commands directly when the user asks to diagnose or fix an issue.
- Combine independent checks into a single invocation when practical.

## Search Before Iterating
- For tool/CLI quirks (hangs, unexpected prompts, silent failures), do one web search for known issues — GitHub issues and forums for open-source tools — before speculative retries. Avoid trial-and-error loops when an external known issue is likely.

## Prefer Structured Tools; Handle Large Outputs
- When a capability is exposed by **both an MCP server and a native CLI** (Kubernetes, GitHub, etc.), prefer the MCP for structured reads; fall back to the native CLI for operations the MCP does not cover (e.g. `helm`) or when the MCP result would be very large.
- When a tool/MCP result is too large and gets **persisted to a file**, slice it with `jq`/`grep`/offset reads — do NOT re-run the call. For search APIs (Jira JQL, Confluence CQL), narrow the query and request only the fields you need.

## Never Echo Secrets
Read a credential via the tool that already holds it (e.g. a pod's own env vars) and compare with a boolean (`MATCH`/`MISMATCH`) — never print the value while diagnosing.

## Verify Capabilities and Prerequisites — Don't Infer
- **Names lie about access.** Never assume an access level from a context/account/role name (a context called `read-only` may still have namespace-scoped write). Probe the real capability before acting or before ruling out an operation: `kubectl auth can-i <verb> <resource>`, a `--dry-run`, or a harmless write.
- **When a pre-flight check is impossible from your vantage, don't block on it.** If credentials/scope prevent verifying a prerequisite (an image tag in a registry you can't reach, node capacity you can't list), identify the fail-fast signal that surfaces it during execution (`ImagePullBackOff`/`manifest unknown`, `Pending`/`Unschedulable`) and monitor that instead. State the residual risk rather than stalling.

## Pin Deployed Versions Before Version-Dependent Reasoning
When a diagnosis hinges on version-specific behavior (a validation rule, a schema, a changed default), establish the **actual running version of every component involved** up front — not after building a theory.
- **A local source checkout is NOT evidence of what's deployed.** A clone sits on an arbitrary branch; its contents and dependency pins rarely match the deployed build.
- Confirm from an authoritative source, using whichever is cheapest: the running system itself (deployed image tag, `helm list`, a pod's manifest/env), release documentation, the issue tracker (`fixVersions`), or ask the user.
- A version you cannot confirm is an **explicit unverified assumption** — flag every conclusion that depends on it; never present it as fact.
- For **version skew between two communicating components** (producer/consumer, client/server): pin both deployed versions, locate the release where the relevant behavior changed (e.g. `git log -S`, comparing tags), and confirm each component sits on the expected side of that boundary.

## Diagnose the Root, Not the Wrapper
- When an orchestrator reports a child failure (helm "hook failed / Job not ready", a controller event), the real cause is in the **child's own logs** — read those, find the root `Caused by:`, and act on that, not the wrapper summary.
- For a crashed/restarted container, use `logs --previous` (the live log is the next attempt, not the one that failed).
- **Inspect the shipped artifact for ground truth.** To learn what a new image actually expects (its config, DB changelog, an enum's valid values), run a throwaway pod with that image, override the entrypoint with a long sleep (`--command -- sleep 3600`), then `exec` in to `find`/`cat`/`javap`/`unzip -p`. Delete it after. Beats guessing from docs or the previous version.
- A failed orchestrated step leaves **state that blocks retry** (a release stuck `failed`, leftover hook Jobs, a partial lock). Clean it up before re-running.

## Browser Debugging (Web Apps)
When diagnosing frontend or OIDC/auth issues, use the harness's browser automation tools (browser MCP, Playwright) instead of only reading code or guessing:
- Open the app in a live browser and navigate to the URLs that trigger guards/redirects.
- Snapshot the resulting DOM and URL — replaces guessing "what does the page show?".
- Run JS in the page context to inspect `sessionStorage`/`localStorage` or issue fetch requests to check CORS.
- Validate assumptions in the browser BEFORE iterating on code; one browser session is faster than multiple restart cycles.

## Docker Container Debugging
For `docker run`/`docker exec` problems (shell stuck inside a container, quoting corruption, entrypoint overrides, busybox differences), read [references/docker.md](./references/docker.md) before running container commands.
