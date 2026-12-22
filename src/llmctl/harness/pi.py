"""Make the marketplace root itself the Pi package.

Pi installs a package from the root of a git repository (`pi install git:...`)
and reads a `pi` key in its package.json; it has no notion of a plugin
marketplace or of selecting a subdirectory. Its package.json points Pi at every
bundle's skills and commands by glob. Agents differ: the pi-subagents extension
reads `pi.subagents.agents`, which takes directories, not globs, so every
bundle's agents are rendered into one flat directory, and agent names must be
unique across bundles.

Everything else a bundle carries for Claude Code that Pi can run -- its
always-on instructions, its MCP servers and its command hooks -- goes into one
generated extension per bundle, so a consumer narrowing the package to some
plugins (`extensions` in the object form of `settings.packages`) gets only
those plugins' servers and hooks. Each is the one template, pi_extension.ts,
with the bundle's data written in; Pi loads TypeScript directly, and the
template imports only Node built-ins and Pi's own types, so nothing is built or
installed on the consumer's side.

    package.json                    Pi                            write_pi_package
    pi/agents/*.md                  pi-subagents                  write_pi_agents
    pi/extensions/<plugin>.ts       Pi                            write_pi_extensions
    pi/CHANGELOG.md                 Pi                            changelog.write_pi
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Mapping, Sequence
from importlib import resources
from pathlib import Path
from typing import Any, Final

from llmctl.agents import render as agent_render
from llmctl.bundle.manifest import (
    PLUGINS_DIR,
    bundle_dir,
    read_claude_manifest,
    version_key,
    write_json,
)
from llmctl.core import proc
from llmctl.core.cli_options import Log
from llmctl.core.errors import LayoutError
from llmctl.core.workspace import Catalogue

from .agents import AgentTarget, read_agents, write_agent_copies
from .prompts import prompt_skill_names

__all__ = [
    "AGENTS_DIR",
    "EXTENSIONS_DIR",
    "PI_CHANGELOG",
    "ROOT_ENTRIES",
    "SKIP_KEY",
    "check_delivery",
    "extension_data",
    "node_command",
    "pi_hooks",
    "pi_mcp_servers",
    "render_extension",
    "skip_reason",
    "write_pi_agents",
    "write_pi_extensions",
    "write_pi_package",
]

# Pi reads this file from the marketplace root's package, so it sits under pi/,
# the one directory the Pi package owns beside its agents and extensions.
PI_CHANGELOG = "pi/CHANGELOG.md"

AGENTS_DIR: Final = Path("pi") / "agents"
EXTENSIONS_DIR: Final = Path("pi") / "extensions"
# What the Pi package adds at the marketplace root.
ROOT_ENTRIES: Final = frozenset({"package.json", AGENTS_DIR.parts[0]})

TEMPLATE: Final = "pi_extension.ts"
# Loads a generated extension against a stand-in for Pi's ExtensionAPI and
# fires Pi's events at it; check_delivery and the tests drive it.
HARNESS: Final = "pi_extension_harness.mjs"
PLACEHOLDER: Final = "__PLUGIN__"


def write_pi_agents(marketplace: Path, bundles: Sequence[str], *, log: Log = print) -> None:
    """Render every bundle's agents into the flat directory pi-subagents reads.

    `bundles` are the bundle directory names under `plugins/`. Every name is
    checked before anything is written, so a clash stops the pack before one
    bundle's copy overwrites another's.
    """
    agents = {bundle: read_agents(bundle_dir(marketplace, bundle) / "agents") for bundle in bundles}
    owners: dict[str, str] = {}
    for bundle, files in agents.items():
        for source in files:
            first = owners.setdefault(source.agent.stem, bundle)
            if first != bundle:
                raise LayoutError(
                    f"agent {source.agent.stem!r} is in both {first} and {bundle}; "
                    "pi-subagents has one namespace, so rename one of them"
                )
    target = AgentTarget(
        directory=marketplace / AGENTS_DIR,
        suffix=".md",
        render=agent_render.render_pi,
        rewrites_links=True,
    )
    if target.directory.exists():
        shutil.rmtree(target.directory)
    target.directory.mkdir(parents=True)
    for files in agents.values():
        write_agent_copies(files, target, log=log)


def write_pi_package(
    marketplace: Path,
    catalogue: Catalogue,
    *,
    name: str,
    versions: Mapping[str, str],
    extensions: Sequence[str] = (),
) -> None:
    """Write the package.json that makes the marketplace root installable in Pi.

    Its version is the newest bundle's, so it changes whenever a release does.
    `extensions` are the paths `write_pi_extensions` returned. Each prompt is
    in a bundle twice, as a command and as the skill packed for harnesses
    without a command path; Pi takes the command as a prompt template and
    leaves that skill out, so it lists the prompt once.
    """
    plugins = marketplace / PLUGINS_DIR
    prompt_skills = [
        f"!plugins/{bundle.name}/skills/{name}"
        for bundle in sorted(plugins.iterdir() if plugins.is_dir() else [])
        for name in prompt_skill_names(bundle)
    ]
    manifest: dict[str, Any] = {
        "skills": ["./plugins/*/skills", *prompt_skills],
        "prompts": ["./plugins/*/commands/*.md"],
    }
    if extensions:
        manifest["extensions"] = [f"./{path}" for path in extensions]
    manifest["subagents"] = {"agents": [f"./{AGENTS_DIR.as_posix()}"]}
    # Pi shows this file's `## <version>` sections after an update to a version
    # it has not shown yet. Its headings are this package's versions, so they
    # move with `version` above (changelog.pi_sections).
    manifest["changelogPath"] = PI_CHANGELOG
    package = {
        "name": name,
        "version": max(versions.values(), key=version_key, default="0.0.0"),
        "private": True,
        "description": str(catalogue.get("description", "")),
        "license": str(catalogue.get("license", "")),
        "keywords": ["pi-package"],
        "pi": manifest,
    }
    write_json(marketplace / "package.json", package)


# --- The generated extension ---------------------------------------------------

# The Claude Code hook events the extension runs, and the Pi event each runs on.
# Any other event stops the pack: a hook is usually there to enforce something,
# and a Pi consumer silently without it is worse than a pack that says so.
HOOK_EVENTS: Final = {
    "PreToolUse": "tool_call",
    "PostToolUse": "tool_result",
    "SessionStart": "session_start",
}
# The keys of a command hook the extension honours. `statusMessage` only labels
# the hook in Claude Code's UI. Anything else (`if`, `async`, `once`, `shell`,
# ...) changes when or how the hook runs, and stops the pack.
HOOK_KEYS: Final = frozenset({"type", "command", "args", "timeout", "onFailure", "statusMessage"})
# The key a hook handler sets in its source to stay out of a harness's copy:
# {"pi": "<why>"}. APM packs it unchanged, and Claude Code ignores it.
SKIP_KEY: Final = "x-llmctl-skip"
# Claude Code's SessionStart sources, which its matcher selects from.
SESSION_SOURCES: Final = frozenset({"startup", "resume", "clear", "compact", "fork"})
# Claude Code's default for a command hook, in seconds.
DEFAULT_HOOK_TIMEOUT: Final = 600
# A matcher of these characters is a list of exact names; anything else is a regex.
EXACT_MATCHER: Final = re.compile(r"[A-Za-z0-9_\- ,|]*")

# What Pi takes in an `mcpServers` entry that a packed `.mcp.json` can hold.
MCP_KEYS: Final = frozenset({"type", "command", "args", "env", "cwd", "url", "headers", "oauth"})
PI_SERVER_NAME: Final = re.compile(r"[A-Za-z0-9_-]+")
# A Pi system prompt section name, which the extension derives from the plugin's.
SECTION_NAME: Final = re.compile(r"[a-z][a-z0-9_-]*")


def _matcher(event: str, matcher: str, where: str) -> str:
    if event == "SessionStart":
        sources = {part.strip() for part in re.split(r"[|,]", matcher) if part.strip()}
        if matcher not in ("", "*") and (
            not EXACT_MATCHER.fullmatch(matcher) or not sources <= SESSION_SOURCES
        ):
            raise LayoutError(
                f"{where}: SessionStart matcher {matcher!r} names no source Pi can tell "
                f"apart; use {', '.join(sorted(SESSION_SOURCES))}"
            )
        return matcher
    if not EXACT_MATCHER.fullmatch(matcher):
        try:
            re.compile(matcher)
        except re.error as error:
            raise LayoutError(f"{where}: matcher {matcher!r} is not a regex: {error}") from error
    return matcher


def _pi_hook(event: str, matcher: str, hook: Mapping[str, Any], where: str) -> dict[str, Any]:
    if hook.get("type") != "command":
        raise LayoutError(
            f"{where}: a {hook.get('type')!r} hook has no Pi equivalent; "
            "the extension runs command hooks only"
        )
    if extra := sorted(set(hook) - HOOK_KEYS):
        raise LayoutError(
            f"{where}: the hook sets {', '.join(extra)}, which the Pi extension cannot honour"
        )
    if not hook.get("command"):
        raise LayoutError(f"{where}: a command hook has no `command`")
    timeout = hook.get("timeout", DEFAULT_HOOK_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or timeout <= 0:
        raise LayoutError(f"{where}: timeout {timeout!r} is not a positive number of seconds")
    on_failure = hook.get("onFailure", "continue")
    if on_failure not in ("continue", "block"):
        raise LayoutError(f"{where}: onFailure {on_failure!r} is not `continue` or `block`")
    translated: dict[str, Any] = {
        "matcher": _matcher(event, matcher, where),
        "command": str(hook["command"]),
    }
    if "args" in hook:
        args = hook["args"]
        if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            raise LayoutError(f"{where}: args must be a list of strings")
        translated["args"] = args
    translated["timeout"] = timeout
    translated["onFailure"] = on_failure
    return translated


def skip_reason(hook: Mapping[str, Any], where: str) -> str | None:
    """Why the hook's source says it is not for Pi, or None when it does not say so.

    `SKIP_KEY` maps a harness to the reason the hook is left out there; only
    the `pi` entry is read today. The reason has to be written out, so leaving
    a hook out is a statement in its source rather than a silent default.
    """
    declared = hook.get(SKIP_KEY)
    if declared is None:
        return None
    if not isinstance(declared, Mapping) or not all(
        isinstance(reason, str) and reason.strip() for reason in declared.values()
    ):
        raise LayoutError(f'{where}: {SKIP_KEY} must map a harness to a reason, as {{"pi": "why"}}')
    reason = declared.get("pi")
    return reason.strip() if reason else None


def pi_hooks(
    claude_hooks: Mapping[str, Any], *, bundle: str, log: Log = print
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, str]]]:
    """APM's packed Claude-format hooks.json as the hooks the extension runs.

    Returns the hooks by event, and the hooks left out because their source
    declares them not for Pi (`SKIP_KEY`), with the reason. What carries, and
    what Pi does with it, is in pi_extension.ts. Any other hook that cannot be
    run as Claude Code would run it raises LayoutError, which stops the pack,
    rather than reaching Pi consumers without the check it exists for.
    """
    translated: dict[str, list[dict[str, Any]]] = {event: [] for event in HOOK_EVENTS}
    skipped: list[dict[str, str]] = []
    for event, groups in (claude_hooks.get("hooks") or {}).items():
        where = f"{bundle}: {event}"
        for group in groups or []:
            if extra := sorted(set(group) - {"matcher", "hooks"}):
                raise LayoutError(f"{where}: a hook group sets {', '.join(extra)}")
            matcher = str(group.get("matcher") or "")
            for hook in group.get("hooks") or []:
                if (reason := skip_reason(hook, where)) is not None:
                    command = str(hook.get("command", hook.get("type", "")))
                    skipped.append({"event": event, "command": command, "reason": reason})
                    log(f"       pi: {where} hook `{command}` left out: {reason}")
                    continue
                if event not in HOOK_EVENTS:
                    raise LayoutError(
                        f"{where} hook has no Pi event to run on; the extension runs "
                        f"{', '.join(HOOK_EVENTS)} hooks only. If the hook is not meant "
                        f'for Pi, say so in its source with {SKIP_KEY}: {{"pi": "<why>"}}'
                    )
                translated[event].append(
                    _pi_hook(
                        event, matcher, {k: v for k, v in hook.items() if k != SKIP_KEY}, where
                    )
                )
    return translated, skipped


def pi_mcp_servers(
    servers: Mapping[str, Mapping[str, Any]], *, bundle: str, log: Log = print
) -> tuple[dict[str, dict[str, Any]], list[str], dict[str, str]]:
    """A packed `.mcp.json`'s servers as `pi.registerMcpServer` configs, notes for the user,
    and each registered name's source name.

    `apm pack` drops every `env` and `headers` block, so no credential reaches
    a bundle; one that does is passed on as written, `${VAR}` references
    included, which Pi expands. Pi refuses SSE, so an SSE server is left out
    with a note the extension shows at startup. A name Pi refuses is written
    with `_` for each character it does not take, which is also how Pi spells
    such a server in its tool names.
    """
    registered: dict[str, dict[str, Any]] = {}
    notes: list[str] = []
    sources: dict[str, str] = {}
    for name, config in servers.items():
        kind = config.get("type") or ("stdio" if "command" in config else "http")
        if kind == "sse":
            note = f"MCP server {name} uses SSE, which Pi does not support; it is not registered"
            log(f"       pi: {bundle}: {note}")
            notes.append(note)
            continue
        if kind not in ("stdio", "http", "streamable-http"):
            raise LayoutError(f"{bundle}: MCP server {name!r} has transport {kind!r}")
        for key in ("env", "headers"):
            for field, value in (config.get(key) or {}).items():
                if str(value).startswith("!"):
                    raise LayoutError(
                        f"{bundle}: MCP server {name!r} {key}.{field} starts with `!`, "
                        "which Pi would run as a command"
                    )
        pi_name = name if PI_SERVER_NAME.fullmatch(name) else re.sub(r"[^A-Za-z0-9_-]", "_", name)
        if pi_name != name:
            log(f"       pi: {bundle}: MCP server {name} registered as {pi_name}")
        if pi_name in registered:
            raise LayoutError(f"{bundle}: two MCP servers are both {pi_name!r} on Pi")
        if dropped := sorted(set(config) - MCP_KEYS):
            log(f"       pi: {bundle}: MCP server {name}: {', '.join(dropped)} not carried")
        registered[pi_name] = {key: config[key] for key in sorted(MCP_KEYS) if key in config}
        sources[pi_name] = name
    return registered, notes, sources


def _declared_hooks(bundle_dir: Path) -> dict[str, Any]:
    """The hooks.json the bundle's Claude manifest declares, or none.

    `write_copilot_hooks` has already refused every other declaration shape.
    """
    declared = read_claude_manifest(bundle_dir).get("hooks")
    if not isinstance(declared, str):
        return {}
    return json.loads((bundle_dir / declared).read_text(encoding="utf-8"))


def extension_data(
    bundle_dir: Path, *, instructions: str, log: Log = print
) -> dict[str, Any] | None:
    """What the extension for one bundle carries, or None when it would carry nothing."""
    name = str(read_claude_manifest(bundle_dir)["name"])
    if not SECTION_NAME.fullmatch(name.lower()):
        raise LayoutError(f"plugin name {name!r} cannot name a Pi system prompt section")
    mcp = bundle_dir / ".mcp.json"
    packed = json.loads(mcp.read_text(encoding="utf-8")) if mcp.is_file() else {}
    servers = (packed or {}).get("mcpServers") or {}
    registered, notes, sources = pi_mcp_servers(servers, bundle=bundle_dir.name, log=log)
    hooks, skipped = pi_hooks(_declared_hooks(bundle_dir), bundle=bundle_dir.name, log=log)
    if not (instructions or registered or notes or any(hooks.values())):
        return None
    return {
        "name": name,
        "root": f"plugins/{bundle_dir.name}",
        "instructions": instructions,
        "mcpServers": registered,
        # Pi name -> the name the package declares, for tools that match them back.
        "mcpSourceNames": sources,
        "notes": notes,
        "hooks": hooks,
        "skippedHooks": skipped,
    }


def render_extension(data: Mapping[str, Any]) -> str:
    """The template with `data` written in for PLACEHOLDER."""
    template = resources.files("llmctl").joinpath(TEMPLATE).read_text(encoding="utf-8")
    if template.count(PLACEHOLDER) != 1:
        raise LayoutError(f"{TEMPLATE} must hold {PLACEHOLDER} exactly once")
    return template.replace(PLACEHOLDER, json.dumps(data, indent="\t", ensure_ascii=False))


def write_pi_extensions(
    marketplace: Path,
    bundles: Sequence[str],
    *,
    instructions: Mapping[str, str],
    log: Log = print,
) -> list[str]:
    """Write one extension per bundle that has something for it; return their paths.

    `instructions` maps a bundle to its always-on instruction text, the same
    text ALWAYS_ON_INSTRUCTIONS.md carries. Every bundle is read before anything
    is written, so a hook that stops the pack leaves no partial directory.
    """
    rendered: dict[str, str] = {}
    servers: dict[str, str] = {}
    for bundle in bundles:
        data = extension_data(
            bundle_dir(marketplace, bundle), instructions=instructions.get(bundle, ""), log=log
        )
        if data is None:
            continue
        for server in data["mcpServers"]:
            first = servers.setdefault(server.replace("-", "_"), bundle)
            if first != bundle:
                raise LayoutError(
                    f"MCP server {server!r} of {bundle} is the same server as one of {first} on Pi"
                )
        rendered[f"{data['name']}.ts"] = render_extension(data)
    directory = marketplace / EXTENSIONS_DIR
    if directory.exists():
        shutil.rmtree(directory)
    if rendered:
        directory.mkdir(parents=True)
    paths = []
    for filename, text in sorted(rendered.items()):
        (directory / filename).write_text(text, encoding="utf-8")
        paths.append((EXTENSIONS_DIR / filename).as_posix())
    if paths:
        log(f"       pi/extensions: {', '.join(Path(path).name for path in paths)}")
    return paths


# --- Checking what a generated extension delivers ------------------------------


def node_command() -> list[str] | None:
    """A Node that runs TypeScript by stripping its types, or None.

    Node 22.18 strips types by default; 22.6 to 22.17 need the flag.
    """
    node = shutil.which("node")
    if not node:
        return None
    try:
        out = proc.run_text([node, "--version"])
        if out.returncode != 0:
            return None
        major, minor = (int(part) for part in out.stdout.strip().lstrip("v").split(".")[:2])
    except (OSError, ValueError):
        return None
    if (major, minor) >= (22, 18):
        return [node]
    if (major, minor) >= (22, 6):
        return [node, "--experimental-strip-types"]
    return None


def drive_extension(
    node: list[str], extension: Path, scenario: Mapping[str, Any], scratch: Path
) -> dict[str, Any]:
    """Run HARNESS on `extension` with `scenario`; its JSON report."""
    harness = resources.files("llmctl").joinpath(HARNESS)
    scenario_file = scratch / "pi-scenario.json"
    scenario_file.write_text(json.dumps(scenario), encoding="utf-8")
    with resources.as_file(harness) as harness_path:
        result = proc.run_text(
            [*node, str(harness_path), str(extension), str(scenario_file)],
            env={**os.environ, "NODE_NO_WARNINGS": "1"},
        )
    if result.returncode != 0:
        raise LayoutError(f"{extension.name}: the harness failed: {result.stderr.strip()[:300]}")
    return json.loads(result.stdout)


def check_delivery(
    marketplace: Path,
    plugin: str,
    *,
    expected: Sequence[str],
    node: list[str],
    scratch: Path,
) -> list[str]:
    """Start a session with one plugin's generated extension and check its system prompt.

    The extension runs the plugin's real SessionStart hooks, so this covers the
    extension and the hooks together. Every text in `expected` (an always-on
    body, a line of the path-scoped index) must appear exactly once across the
    sections the extension adds. Returns the problems, empty when there are none.
    """
    extension = marketplace / EXTENSIONS_DIR / f"{plugin}.ts"
    if not extension.is_file():
        return [f"{plugin}: no Pi extension was generated"] if expected else []
    cwd = scratch / "pi-session"
    cwd.mkdir(parents=True, exist_ok=True)
    report = drive_extension(
        node,
        extension,
        {
            "cwd": str(cwd),
            "steps": [
                {"event": "session_start", "payload": {"reason": "startup"}},
                {"event": "before_agent_start", "payload": {}},
            ],
        },
        scratch,
    )
    sections = report["results"][1]
    prompt = "\n\n".join(sections.values())
    problems = [
        f"{plugin}: {count} copies in the Pi system prompt of: {text.splitlines()[0][:80]}"
        for text in expected
        if (count := prompt.count(text)) != 1
    ]
    problems += [f"{plugin}: {note['message']}" for note in report["notifications"]]
    return problems
