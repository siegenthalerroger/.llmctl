#!/usr/bin/env python3
"""Compare this marketplace's plugins as installed here with the latest published ones.

Reads, and changes nothing unless --update-codex-roles is given:
  - the version of every plugin from this marketplace that Claude Code, Codex,
    Copilot CLI and Pi have installed, from each harness's own records
  - pasted always-on instructions and copied Codex role files, by the
    `llmctl-always-on` / `llmctl-role` markers each copy carries
  - leftovers: cached versions, plugin data and settings entries a harness
    kept for plugins it no longer has, and skills, agents or commands outside
    the plugins that share a name with one an installed plugin carries
  - per harness: the registered marketplace source (published repository,
    fork, local path, pinned ref), auto-update, how far its marketplace clone
    is behind, and its CLI version against the features the bundles use
  - prerequisites: hook interpreters and tools, LLMCTL_HOOKS_OFF, Codex hook
    approval, MCP launchers, MCP servers also defined by hand, and Claude Code
    plugin options without a value (never the values themselves)
  - the manual steps each installed harness still needs; and, under Not checked,
    what could not be established here

The latest versions come from the marketplace on GitHub (one read-only GET per
file), or from a local clone with --source PATH, or, offline, from the clones
the harnesses keep. Nothing about this machine is sent anywhere.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ALWAYS_ON_TAG = "llmctl-always-on"
ROLE_TAG = "llmctl-role"
ROLES_DIR = "codex/agents"
HASH_CHARS = 12
TIMEOUT = 15

ALWAYS_ON_RE = re.compile(
    r"<!-- " + ALWAYS_ON_TAG + r" (?P<name>\S+) (?P<version>\S+) (?P<hash>sha256:[0-9a-f]+) -->"
    r"(?P<body>.*?)<!-- /" + ALWAYS_ON_TAG + r" (?P=name) -->",
    re.S,
)
ALWAYS_ON_START_RE = re.compile(r"<!-- " + ALWAYS_ON_TAG + r" (\S+) (\S+) (sha256:[0-9a-f]+) -->")
ROLE_RE = re.compile(
    r"\A# " + ROLE_TAG + r" (?P<plugin>\S+) (?P<version>\S+) (?P<stem>\S+) "
    r"(?P<hash>sha256:[0-9a-f]+)\n(?:#[^\n]*\n)?"
)


def content_hash(text: str) -> str:
    """Must agree with llmctl.bundle.always_on.content_hash (a test holds them together)."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    normalised = "\n".join(lines).strip("\n")
    return "sha256:" + hashlib.sha256(normalised.encode("utf-8")).hexdigest()[:HASH_CHARS]


def version_key(version: str) -> Tuple[int, ...]:
    return tuple(int(re.sub(r"\D.*$", "", p) or 0) for p in str(version).split("."))


def read_json(path: Path) -> Any:
    """JSON, tolerating the `//` comment lines Copilot writes into its config.json."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    try:
        return json.loads(text)
    except ValueError:
        return None


# --- What is published -------------------------------------------------------


class Source:
    """Where the latest marketplace files are read from: a URL prefix or a directory."""

    def __init__(self, where: str, label: str) -> None:
        self.where = where
        self.label = label

    def read(self, rel: str) -> Optional[str]:
        if self.where.startswith(("https://", "http://")):
            try:
                with urllib.request.urlopen(f"{self.where}/{rel}", timeout=TIMEOUT) as response:
                    return response.read().decode("utf-8")
            except (urllib.error.URLError, OSError, ValueError):
                return None
        try:
            return (Path(self.where) / rel).read_text(encoding="utf-8")
        except OSError:
            return None


def bundle_root() -> Path:
    """This script sits at <bundle>/skills/install-doctor/scripts/doctor.py."""
    return Path(__file__).resolve().parents[3]


def github_slug(bundle: Path) -> Optional[Tuple[str, str]]:
    """(owner, repo) of the marketplace, from this bundle's `homepage`."""
    manifest = read_json(bundle / ".claude-plugin" / "plugin.json") or {}
    match = re.search(r"github\.com/([^/]+)/([^/#?]+?)(?:\.git)?/?$", str(manifest.get("homepage", "")))
    return (match[1], match[2]) if match else None


def local_clones(home: Path, slug: Optional[Tuple[str, str]]) -> List[Path]:
    """Marketplace clones the harnesses keep, newest-updated first."""
    roots = [
        home / ".claude" / "plugins" / "marketplaces",
        Path(os.environ.get("CODEX_HOME", home / ".codex")) / ".tmp" / "marketplaces",
        home / ".cache" / "copilot" / "marketplaces",
    ]
    found = [d for root in roots if root.is_dir() for d in root.iterdir() if d.is_dir()]
    if slug:
        found.append(home / ".pi" / "agent" / "git" / "github.com" / slug[0] / slug[1])
    ours = []
    for clone in found:
        catalogue = read_json(clone / ".claude-plugin" / "marketplace.json") or {}
        homepages = {str(p.get("homepage", "")) for p in catalogue.get("plugins") or []}
        if not slug or any(slug[1] in h for h in homepages) or clone.name.endswith(slug[1]):
            ours.append(clone)
    return sorted((c for c in ours if (c / ".claude-plugin").is_dir()), key=lambda c: -c.stat().st_mtime)


class Latest:
    """The published catalogue, always-on markers and Codex roles."""

    def __init__(self, source: Source) -> None:
        self.source = source
        catalogue = json.loads(source.read(".claude-plugin/marketplace.json") or "{}")
        self.name: str = str(catalogue.get("name", ""))
        self.plugins: Dict[str, str] = {
            str(p["name"]): str(p.get("version", "")) for p in catalogue.get("plugins") or []
        }
        text = source.read("ALWAYS_ON_INSTRUCTIONS.md") or ""
        self.always_on: Dict[str, Tuple[str, str]] = {
            m["name"]: (m["version"], m["hash"]) for m in ALWAYS_ON_RE.finditer(text)
        }
        self._roles: Dict[str, Optional[Tuple[str, str, str]]] = {}

    def role(self, stem: str) -> Optional[Tuple[str, str, str]]:
        """(plugin, version, hash) of the published role `stem`, or None."""
        if stem not in self._roles:
            text = self.source.read(f"{ROLES_DIR}/{stem}.toml") or ""
            match = ROLE_RE.match(text)
            self._roles[stem] = (match["plugin"], match["version"], match["hash"]) if match else None
        return self._roles[stem]


def find_latest(args: argparse.Namespace, home: Path) -> Tuple[Optional[Latest], List[str]]:
    notes: List[str] = []
    slug = github_slug(bundle_root())
    sources: List[Source] = []
    if args.source:
        sources.append(Source(args.source, args.source))
    elif not args.offline and slug:
        url = f"https://raw.githubusercontent.com/{slug[0]}/{slug[1]}/HEAD"
        sources.append(Source(url, f"github.com/{slug[0]}/{slug[1]}"))
    sources += [Source(str(c), f"{c} (a local clone; may be older than GitHub)") for c in local_clones(home, slug)]
    for source in sources:
        latest = Latest(source)
        if latest.plugins:
            return latest, notes
        notes.append(f"could not read the catalogue from {source.label}")
    return None, notes


# --- What is installed ---------------------------------------------------------

Install = Dict[str, Any]  # plugin, version, enabled (bool|None), where


def claude_installs(home: Path, market: str) -> Tuple[List[Install], Dict[str, Any]]:
    root = Path(os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR", home / ".claude" / "plugins"))
    records = (read_json(root / "installed_plugins.json") or {}).get("plugins") or {}
    enabled = (read_json(home / ".claude" / "settings.json") or {}).get("enabledPlugins") or {}
    found = []
    for key, entries in records.items():
        plugin, _, owner = key.partition("@")
        if owner != market:
            continue
        for entry in entries or []:
            found.append(
                {
                    "plugin": plugin,
                    "version": str(entry.get("version", "")),
                    "enabled": enabled.get(key),
                    "where": f"{entry.get('scope', '?')} scope",
                    "path": str(entry.get("installPath", "")),
                }
            )
    known = (read_json(root / "known_marketplaces.json") or {}).get(market) or {}
    return found, {"known": bool(known), "autoUpdate": known.get("autoUpdate")}


def codex_home(home: Path) -> Path:
    return Path(os.environ.get("CODEX_HOME", home / ".codex"))


def codex_installs(home: Path, market: str) -> Tuple[List[Install], Dict[str, Any]]:
    base = codex_home(home)
    cache = base / "plugins" / "cache" / market
    config = ""
    try:
        config = (base / "config.toml").read_text(encoding="utf-8")
    except OSError:
        pass
    found = []
    for plugin_dir in sorted(cache.iterdir()) if cache.is_dir() else []:
        versions = sorted((d.name for d in plugin_dir.iterdir() if d.is_dir()), key=version_key)
        if not versions:
            continue
        section = re.search(
            r'^\[plugins\."' + re.escape(f"{plugin_dir.name}@{market}") + r'"\]\s*\n(?:[^\[]*?)enabled\s*=\s*(\w+)',
            config,
            re.M,
        )
        found.append(
            {
                "plugin": plugin_dir.name,
                "version": versions[-1],
                "enabled": (section[1] == "true") if section else None,
                "where": str(plugin_dir),
                "path": str(plugin_dir / versions[-1]),
            }
        )
    return found, {"known": f"[marketplaces.{market}]" in config}


def copilot_installs(home: Path, market: str) -> Tuple[List[Install], Dict[str, Any]]:
    base = home / ".copilot"
    records = (read_json(base / "config.json") or {}).get("installedPlugins") or []
    found = [
        {
            "plugin": str(r.get("name")),
            "version": str(r.get("version", "")),
            "enabled": r.get("enabled"),
            "where": str(r.get("cache_path", "")),
            "path": str(r.get("cache_path", "")),
        }
        for r in records
        if r.get("marketplace") == market
    ]
    settings = read_json(base / "settings.json") or {}
    entry = (settings.get("extraKnownMarketplaces") or {}).get(market) or {}
    return found, {"known": bool(entry), "autoUpdate": entry.get("autoUpdate")}


def pi_filter(patterns: Optional[List[str]], paths: List[str]) -> List[str]:
    """The `paths` a settings filter for one resource type selects.

    Pi's documented rules (docs/packages.md, "Select package resources"): no
    filter loads everything, `[]` loads none, `!pattern` excludes glob matches,
    `+path` includes and `-path` excludes one exact path. With no plain pattern
    the exclusions narrow everything; with one, only its matches are a start.
    """
    if patterns is None:
        return list(paths)
    plain = [p for p in patterns if not p.startswith(("!", "+", "-"))]
    if plain:
        chosen = [x for x in paths if any(fnmatch.fnmatch(x, p) for p in plain)]
    else:
        chosen = list(paths) if patterns else []
    for pattern in patterns:
        if pattern.startswith("!"):
            chosen = [x for x in chosen if not fnmatch.fnmatch(x, pattern[1:])]
        elif pattern.startswith("-"):
            chosen = [x for x in chosen if x != pattern[1:]]
        elif pattern.startswith("+") and pattern[1:] in paths and pattern[1:] not in chosen:
            chosen.append(pattern[1:])
    return chosen


def pi_installs(home: Path, slug: Optional[Tuple[str, str]]) -> Tuple[List[Install], Dict[str, Any]]:
    """The plugins Pi actually loads from the marketplace package, after the user's filters.

    The package entry in settings may be the object form, which narrows the
    skills, prompts and extensions loaded. A plugin none of whose resources
    survive it is not reported as installed; an extension it filters out does
    not count as delivering anything.
    """
    settings = read_json(home / ".pi" / "agent" / "settings.json") or {}
    entries = [p if isinstance(p, dict) else {"source": str(p)} for p in settings.get("packages") or []]
    subagents = any("pi-subagents" in str(e.get("source", "")) for e in entries)
    if not slug:
        return [], {"known": False, "subagents": subagents}
    owner, repo = slug
    ours = [e for e in entries if f"{owner}/{repo}" in str(e.get("source", ""))]
    if not ours:
        return [], {"known": False, "subagents": subagents}
    entry = ours[0]
    clone = home / ".pi" / "agent" / "git" / "github.com" / owner / repo
    pi_block = (read_json(clone / "package.json") or {}).get("pi") or {}
    declared = [str(e).removeprefix("./") for e in pi_block.get("extensions") or []]
    extensions = pi_filter(entry.get("extensions"), declared)
    found = []
    for bundle in sorted((clone / "plugins").iterdir()) if (clone / "plugins").is_dir() else []:
        manifest = read_json(bundle / ".claude-plugin" / "plugin.json") or {}
        if not manifest.get("name"):
            continue
        rel = f"plugins/{bundle.name}"
        skills = [f"{rel}/skills/{d.name}" for d in sorted((bundle / "skills").glob("*/")) if d.is_dir()]
        prompts = [f"{rel}/commands/{c.name}" for c in sorted((bundle / "commands").glob("*.md"))]
        extension = f"pi/extensions/{manifest['name']}.ts"
        selected = (
            pi_filter(entry.get("skills"), skills)
            or pi_filter(entry.get("prompts"), prompts)
            or extension in extensions
        )
        if not selected:
            continue
        found.append(
            {
                "plugin": manifest["name"],
                "version": str(manifest.get("version", "")),
                "enabled": None,
                "where": str(clone),
                "path": str(bundle),
            }
        )
    return found, {"known": True, "subagents": subagents, "extensions": extensions}


# --- Hand-copied files -----------------------------------------------------------


def always_on_files(home: Path, cwd: Path) -> Dict[str, Path]:
    """Every file a harness reads personal or repository instructions from."""
    return {
        "Claude Code (~/.claude/CLAUDE.md)": home / ".claude" / "CLAUDE.md",
        "Codex (AGENTS.md in CODEX_HOME)": codex_home(home) / "AGENTS.md",
        "Copilot CLI (~/.copilot/copilot-instructions.md)": home / ".copilot" / "copilot-instructions.md",
        "Pi (~/.pi/agent/AGENTS.md)": home / ".pi" / "agent" / "AGENTS.md",
        "this repository (AGENTS.md)": cwd / "AGENTS.md",
        "this repository (CLAUDE.md)": cwd / "CLAUDE.md",
    }


def check_always_on(text: str, latest: Optional[Latest]) -> List[Dict[str, str]]:
    """One finding per marked block in `text`: current, outdated, edited or unterminated."""
    findings = []
    closed = set()
    for match in ALWAYS_ON_RE.finditer(text):
        closed.add(match.start())
        name, version, recorded = match["name"], match["version"], match["hash"]
        state = "current"
        if content_hash(match["body"]) != recorded:
            state = "edited"
        if latest and name in latest.always_on and latest.always_on[name][1] != recorded:
            state = "outdated" if state == "current" else "edited and outdated"
        newest = latest.always_on.get(name, ("?", ""))[0] if latest else "?"
        findings.append({"plugin": name, "version": version, "latest": newest, "state": state})
    for start in ALWAYS_ON_START_RE.finditer(text):
        if start.start() not in closed:
            findings.append({"plugin": start[1], "version": start[2], "latest": "?", "state": "end marker missing"})
    return findings


def role_files(home: Path, cwd: Path) -> List[Path]:
    dirs = [cwd / ".codex" / "agents", codex_home(home) / "agents"]
    return [f for d in dirs if d.is_dir() for f in sorted(d.glob("*.toml"))]


def check_role(path: Path, latest: Optional[Latest]) -> Optional[Dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    match = ROLE_RE.match(text)
    if not match:
        return None
    state = "current" if content_hash(text[match.end():]) == match["hash"] else "edited"
    published = latest.role(match["stem"]) if latest else None
    if latest and published is None:
        state = "no longer published"
    elif published and published[2] != match["hash"]:
        state = "outdated" if state == "current" else "edited and outdated"
    return {
        "file": str(path),
        "stem": match["stem"],
        "plugin": match["plugin"],
        "version": match["version"],
        "latest": published[1] if published else "?",
        "state": state,
    }


def update_role(path: Path, latest: Latest) -> bool:
    """Overwrite one marked, unedited role file with the published one."""
    text = latest.source.read(f"{ROLES_DIR}/{path.stem}.toml")
    if not text or not ROLE_RE.match(text):
        return False
    path.write_text(text, encoding="utf-8")
    return True


# --- Report ----------------------------------------------------------------------------


def compare(installs: List[Install], latest: Optional[Latest]) -> List[Install]:
    for row in installs:
        newest = latest.plugins.get(row["plugin"]) if latest else None
        row["latest"] = newest or "?"
        if newest is None:
            row["state"] = "unknown" if latest is None else "no longer published"
        elif version_key(row["version"]) < version_key(newest):
            row["state"] = "update available"
        else:
            row["state"] = "current"
    return installs


FRONTMATTER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def carries_always_on(bundle: Path) -> bool:
    """Whether an installed bundle has an instruction without `applyTo`, the always-on kind."""
    for path in sorted((bundle / "instructions").glob("*.instructions.md")):
        try:
            text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        except OSError:
            continue
        front = FRONTMATTER_RE.match(text)
        if not front or not re.search(r"^applyTo\s*:", front[1], re.M):
            return True
    return False


def has_mcp_servers(bundle: Path) -> bool:
    return bool((read_json(bundle / ".mcp.json") or {}).get("mcpServers"))


def delivery(harness: str, row: Install, meta: Dict[str, Any]) -> Dict[str, Any]:
    """How the installed bundle in `row` reaches `harness`, read from the files it carries.

    always_on: "hook" (runs by itself), "hook-trust" (a hook the user must trust
    first), "extension" (a Pi extension adds it), "paste" (only a pasted copy
    works) or None (the plugin has none). mcp: "plugin", "extension", "manual" or None.
    """
    if row.get("enabled") is False:
        return {"always_on": None, "mcp": None}
    bundle = Path(row.get("path") or "")
    always_on = carries_always_on(bundle)
    mcp = has_mcp_servers(bundle)
    if harness == "Claude Code":
        return {"always_on": "hook" if always_on else None, "mcp": "plugin" if mcp else None}
    if harness == "Codex":
        root = read_json(bundle / "plugin.json") or {}
        hooks = ((root.get("extensions") or {}).get("com.openai") or {}).get("hooks")
        way = ("hook-trust" if hooks else "paste") if always_on else None
        return {"always_on": way, "mcp": "plugin" if mcp else None}
    if harness == "Copilot CLI":
        return {"always_on": "paste" if always_on else None, "mcp": "plugin" if mcp else None}
    extension = f"pi/extensions/{row['plugin']}.ts"
    has_extension = extension in (meta.get("extensions") or [])
    return {
        "always_on": ("extension" if has_extension else "paste") if always_on else None,
        "mcp": ("extension" if has_extension else "manual") if mcp else None,
    }


ALWAYS_ON_FILE = {
    "Claude Code": "Claude Code (~/.claude/CLAUDE.md)",
    "Codex": "Codex (AGENTS.md in CODEX_HOME)",
    "Copilot CLI": "Copilot CLI (~/.copilot/copilot-instructions.md)",
    "Pi": "Pi (~/.pi/agent/AGENTS.md)",
}
PASTE_TARGET = {
    "Claude Code": "~/.claude/CLAUDE.md",
    "Codex": "~/.codex/AGENTS.md",
    "Copilot CLI": "~/.copilot/copilot-instructions.md",
    "Pi": "~/.pi/agent/AGENTS.md",
}


def _always_on_steps(harness: str, rows: List[Install], report: Dict[str, Any]) -> List[str]:
    steps = []
    pasted = {r["plugin"] for r in report["always_on"].get(ALWAYS_ON_FILE[harness], [])}
    for row in rows:
        way, plugin = row["delivery"]["always_on"], row["plugin"]
        if way is None:
            continue
        if way == "paste" and plugin not in pasted:
            steps.append(
                f"{harness}: {plugin}'s always-on instructions reach {harness} only as pasted "
                f"text; paste its block from ALWAYS_ON_INSTRUCTIONS.md into {PASTE_TARGET[harness]}."
            )
        elif way != "paste" and plugin in pasted:
            steps.append(
                f"{harness}: {plugin}'s always-on instructions are both pasted in "
                f"{PASTE_TARGET[harness]} and added by the plugin, so the session gets them "
                "twice; remove the pasted block."
            )
        if way == "hook-trust":
            steps.append(
                f"Codex: {plugin} adds its always-on instructions with a session-start hook, which "
                "Codex runs only once you trust it: open /hooks in a Codex session and trust it."
            )
    return steps


def manual_steps(report: Dict[str, Any]) -> List[str]:
    steps = []
    harness = report["harnesses"]
    market = report["marketplace"]
    updates = report["marketplace_state"]["auto_update"]
    claude = updates.get("Claude Code", "")
    if harness["Claude Code"]["installs"] and not claude.startswith("on"):
        steps.append(
            f"Claude Code: auto-update is {claude or 'off'}; "
            + ("unset that variable or " if "is set" in claude else "turn it on in /plugin > Marketplaces, or ")
            + f"update with `claude plugin update <plugin>@{market}`."
        )
    if harness["Copilot CLI"]["installs"] and not updates.get("Copilot CLI", "").startswith("on"):
        steps.append(
            f'Copilot CLI: add "autoUpdate": true to extraKnownMarketplaces.{market} in '
            f"~/.copilot/settings.json, or run `copilot plugin update --all`."
        )
    codex = harness["Codex"]
    if codex["installs"]:
        have = {r["stem"] for r in report["roles"]}
        steps.append(
            "Codex: plugins cannot carry agents; copy the roles you want from "
            f"{ROLES_DIR}/ in the marketplace into .codex/agents/"
            + (f" (copied here: {', '.join(sorted(have))})." if have else " (none copied here yet).")
        )
    pi = harness["Pi"]
    if pi["installs"]:
        if not pi["meta"].get("subagents"):
            steps.append("Pi: agents need the pi-subagents extension: `pi install npm:pi-subagents`.")
        steps.append("Pi: updates are not automatic; run `pi update --extensions`.")
        manual = sorted(r["plugin"] for r in pi["installs"] if r["delivery"]["mcp"] == "manual")
        if manual:
            steps.append(
                f"Pi: the package does not configure the MCP servers of {', '.join(manual)}; "
                "add the ones you want to .pi/mcp.json or with `pi mcp add`."
            )
    for name, data in harness.items():
        for row in data["installs"]:
            if row.get("enabled") is False:
                steps.append(
                    f"{name}: {row['plugin']} is installed but disabled, so it delivers nothing "
                    "there; enable it or uninstall it."
                )
        steps += _always_on_steps(name, data["installs"], report)
    return steps


# --- Leftovers and stray copies ---------------------------------------------------------


def _claude_root(home: Path) -> Path:
    return Path(os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR", home / ".claude" / "plugins"))


def _dirs(path: Path) -> List[Path]:
    return sorted(d for d in path.iterdir() if d.is_dir()) if path.is_dir() else []


def _problem(what: str, where: Path, fix: str) -> Dict[str, str]:
    return {"what": what, "where": str(where), "fix": fix}


def leftover_installs(home: Path, market: str, harnesses: Dict[str, Any]) -> List[Dict[str, str]]:
    """Cached versions, data and settings a harness kept for plugins it no longer has installed."""
    found = []
    root = _claude_root(home)
    claude = harnesses["Claude Code"]["installs"]
    in_use = {Path(r["path"]).resolve() for r in claude if r.get("path")}
    installed = {r["plugin"] for r in claude}
    for plugin_dir in _dirs(root / "cache" / market):
        for version in _dirs(plugin_dir):
            if version.resolve() not in in_use:
                found.append(_problem(
                    f"Claude Code: cached {plugin_dir.name} {version.name}, which no install uses",
                    version,
                    "an open session may still use it; delete it once none does",
                ))
    for data in _dirs(root / "data"):
        suffix = "-" + re.sub(r"[^A-Za-z0-9_-]", "-", market)
        if data.name.endswith(suffix) and data.name[: -len(suffix)] not in installed:
            found.append(_problem(
                f"Claude Code: plugin data for {data.name[: -len(suffix)]}, which is not installed",
                data,
                "delete it unless you mean to reinstall that plugin",
            ))
    settings = read_json(home / ".claude" / "settings.json") or {}
    for key in settings.get("enabledPlugins") or {}:
        plugin, _, owner = key.partition("@")
        if owner == market and plugin not in installed:
            found.append(_problem(
                f"Claude Code: settings enable {key}, which is not installed",
                home / ".claude" / "settings.json",
                f"remove the entry, or run `claude plugin install {key}`",
            ))

    codex = codex_home(home)
    codex_installed = {r["plugin"] for r in harnesses["Codex"]["installs"]}
    for plugin_dir in _dirs(codex / "plugins" / "cache" / market):
        versions = sorted((d.name for d in _dirs(plugin_dir)), key=version_key)
        for old in versions[:-1]:
            found.append(_problem(
                f"Codex: cached {plugin_dir.name} {old}, older than the installed {versions[-1]}",
                plugin_dir / old,
                "delete it",
            ))
    try:
        config = (codex / "config.toml").read_text(encoding="utf-8")
    except OSError:
        config = ""
    for plugin in re.findall(r'^\[plugins\."([^"@]+)@' + re.escape(market) + r'"\]', config, re.M):
        if plugin not in codex_installed:
            found.append(_problem(
                f"Codex: config.toml configures {plugin}@{market}, which is not installed",
                codex / "config.toml",
                f"remove the section, or run `codex plugin add {plugin}@{market}`",
            ))

    copilot = home / ".copilot"
    copilot_installed = {r["plugin"] for r in harnesses["Copilot CLI"]["installs"]}
    for plugin_dir in _dirs(copilot / "installed-plugins" / market):
        if plugin_dir.name not in copilot_installed:
            found.append(_problem(
                f"Copilot CLI: files of {plugin_dir.name}, which config.json does not list as installed",
                plugin_dir,
                "delete the directory, or reinstall the plugin",
            ))
    for key in (read_json(copilot / "settings.json") or {}).get("enabledPlugins") or {}:
        plugin, _, owner = key.partition("@")
        if owner == market and plugin not in copilot_installed:
            found.append(_problem(
                f"Copilot CLI: settings enable {key}, which is not installed",
                copilot / "settings.json",
                f"remove the entry, or run `copilot plugin install {key}`",
            ))
    return found


def _components(harnesses: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """kind -> name -> plugin, for every skill, agent and command of an installed bundle."""
    names: Dict[str, Dict[str, str]] = {"skill": {}, "agent": {}, "command": {}}
    for data in harnesses.values():
        for row in data["installs"]:
            bundle = Path(row.get("path") or "")
            for d in _dirs(bundle / "skills"):
                names["skill"].setdefault(d.name, row["plugin"])
            for f in sorted((bundle / "agents").glob("*.agent.md")):
                names["agent"].setdefault(f.name.removesuffix(".agent.md"), row["plugin"])
            for f in sorted((bundle / "commands").glob("*.md")):
                names["command"].setdefault(f.stem, row["plugin"])
    return names


def stray_copies(home: Path, cwd: Path, harnesses: Dict[str, Any]) -> List[Dict[str, str]]:
    """Skills, agents and commands outside the plugins with the name of one an installed plugin carries.

    Usually a copy from `apm install` or by hand; beside the plugin it shadows or
    duplicates the plugin's own, and it does not update with it.
    """
    names = _components(harnesses)
    places = [
        ("skill", home / ".claude" / "skills", "{}"),
        ("agent", home / ".claude" / "agents", "{}.md"),
        ("command", home / ".claude" / "commands", "{}.md"),
        ("skill", cwd / ".claude" / "skills", "{}"),
        ("agent", cwd / ".claude" / "agents", "{}.md"),
        ("command", cwd / ".claude" / "commands", "{}.md"),
        ("skill", home / ".agents" / "skills", "{}"),
        ("skill", cwd / ".agents" / "skills", "{}"),
        ("skill", home / ".copilot" / "skills", "{}"),
        ("agent", home / ".copilot" / "agents", "{}.agent.md"),
        ("skill", cwd / ".github" / "skills", "{}"),
        ("agent", cwd / ".github" / "agents", "{}.agent.md"),
        ("skill", home / ".pi" / "agent" / "skills", "{}"),
        ("command", home / ".pi" / "agent" / "prompts", "{}.md"),
    ]
    found = []
    for kind, directory, pattern in places:
        for name, plugin in sorted(names[kind].items()):
            path = directory / pattern.format(name)
            if path.exists():
                found.append(_problem(
                    f"a {kind} named {name} outside the plugins, beside {plugin}'s own",
                    path,
                    "if it is a copy of llmctl's (from `apm install` or by hand), remove it: "
                    "it shadows or duplicates the plugin's and does not update with it",
                ))
    return found


def orphan_roles(roles: List[Dict[str, str]], harnesses: Dict[str, Any]) -> List[Dict[str, str]]:
    codex = {r["plugin"] for r in harnesses["Codex"]["installs"]}
    return [
        _problem(
            f"Codex role {r['stem']} from {r['plugin']}, which Codex does not have installed",
            Path(r["file"]),
            "keep it if you use it on its own; otherwise delete it",
        )
        for r in roles
        if codex and r["plugin"] not in codex
    ]


# --- Prerequisites ----------------------------------------------------------------------

WHICH_RE = re.compile(r"""shutil\.which\(\s*["']([\w.+-]+)["']""")
SCRIPT_RE = re.compile(r"""([^\s"']+\.(?:py|sh|js|mjs|ps1))""")
HOOKS_OFF = "LLMCTL_HOOKS_OFF"


def _bundle_hooks(bundle: Path) -> List[Tuple[str, str]]:
    """(event, command) for each command hook the bundle's Claude manifest declares."""
    manifest = read_json(bundle / ".claude-plugin" / "plugin.json") or {}
    declared = manifest.get("hooks")
    if not isinstance(declared, str):
        return []
    hooks = read_json(bundle / declared.removeprefix("./")) or {}
    found = []
    for event, groups in (hooks.get("hooks") or {}).items():
        for group in groups or []:
            for hook in (group or {}).get("hooks") or []:
                if hook.get("type") == "command" and hook.get("command"):
                    found.append((str(event), str(hook["command"])))
    return found


def _hook_script(bundle: Path, command: str) -> Optional[Path]:
    """The first script a hook command names, resolved inside the installed bundle."""
    for match in SCRIPT_RE.findall(command):
        rel = re.sub(r"^\$\{[A-Z_]+\}/", "", match).removeprefix(".apm/")
        path = bundle / rel
        if path.is_file():
            return path
    return None


def _installed_bundles(harnesses: Dict[str, Any]) -> Dict[str, Path]:
    """One installed copy per plugin, the first harness's, to read what it needs."""
    bundles: Dict[str, Path] = {}
    for data in harnesses.values():
        for row in data["installs"]:
            path = Path(row.get("path") or "")
            if row["plugin"] not in bundles and path.is_dir():
                bundles[row["plugin"]] = path
    return bundles


def hook_prerequisites(harnesses: Dict[str, Any], environ: Dict[str, str]) -> List[Dict[str, str]]:
    """Hooks whose interpreter or tools are not on PATH, and hooks LLMCTL_HOOKS_OFF switches off.

    A hook's tools are read from its script (`shutil.which("...")` calls), so a
    new hook declares its own; the script stays silent without them.
    """
    found = []
    off = {part.strip() for part in environ.get(HOOKS_OFF, "").split(",") if part.strip()}
    for plugin, bundle in sorted(_installed_bundles(harnesses).items()):
        for event, command in _bundle_hooks(bundle):
            script = _hook_script(bundle, command)
            name = script.stem if script else command.split()[0]
            interpreter = command.split()[0] if command.split() else ""
            if interpreter and not shutil.which(interpreter, path=environ.get("PATH")):
                found.append(_problem(
                    f"{plugin}'s {event} hook {name} runs `{interpreter}`, which is not on PATH",
                    bundle,
                    f"install {interpreter}, or the hook fails each time it runs",
                ))
            text = script.read_text(encoding="utf-8", errors="replace") if script else ""
            for tool in sorted(set(WHICH_RE.findall(text))):
                if not shutil.which(tool, path=environ.get("PATH")):
                    found.append(_problem(
                        f"{plugin}'s {name} hook uses `{tool}`, which is not on PATH",
                        script or bundle,
                        f"install {tool} if you want the check; without it the hook does nothing",
                    ))
            if HOOKS_OFF in text and (name in off or "all" in off):
                found.append(_problem(
                    f"{plugin}'s {name} hook is switched off by {HOOKS_OFF}={environ.get(HOOKS_OFF)}",
                    bundle,
                    f"unset {HOOKS_OFF} or remove {name} from it to run the check again",
                ))
    return found


def mcp_launchers(harnesses: Dict[str, Any], environ: Dict[str, str]) -> List[Dict[str, str]]:
    """Plugin stdio MCP servers whose launcher (gh, npx, uvx, ...) is not on PATH."""
    found = []
    for plugin, bundle in sorted(_installed_bundles(harnesses).items()):
        servers = (read_json(bundle / ".mcp.json") or {}).get("mcpServers") or {}
        for name, config in sorted(servers.items()):
            command = str((config or {}).get("command") or "")
            if command and not shutil.which(command, path=environ.get("PATH")):
                found.append(_problem(
                    f"{plugin}'s MCP server {name} starts with `{command}`, which is not on PATH",
                    bundle / ".mcp.json",
                    f"install {command}, or the server fails to start",
                ))
    return found


# --- Marketplace source, updates and harness versions ---------------------------------

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DEFAULT_REFS = {"", "main", "HEAD"}
NOT_CHECKED = "not checked"


def _toml_section(text: str, header: str) -> Dict[str, str]:
    """The `key = "value"` / `key = true` pairs of one TOML table, without a TOML parser.

    Python 3.9 has no tomllib; these sections hold only flat strings and booleans.
    """
    match = re.search(r"^\[" + re.escape(header) + r"\]\s*\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    pairs = {}
    for line in (match[1] if match else "").splitlines():
        kv = re.match(r'^\s*([\w-]+)\s*=\s*(?:"([^"]*)"|(\w+))', line)
        if kv:
            pairs[kv[1]] = kv[2] if kv[2] is not None else kv[3]
    return pairs


def classify_source(kind: str, where: str, ref: str, slug: Optional[Tuple[str, str]]) -> Dict[str, str]:
    """Whether a registered marketplace source is the published repository, and what it follows.

    `kind` is github, git or a local kind; `where` the repo slug, URL or path.
    """
    published = f"{slug[0]}/{slug[1]}".lower() if slug else ""
    if kind in ("directory", "file", "local", "path"):
        state = "a local path, which never receives the published releases"
    else:
        found = re.search(r"github\.com[/:]([^/]+/[^/#?@]+?)(?:\.git)?/?$", where) if kind != "github" else None
        repo = (where if kind == "github" else (found[1] if found else where)).lower()
        state = "the published repository" if published and repo == published else (
            f"{where}, not the published {published or 'repository'} (a fork or an old URL?)"
        )
    if ref and ref not in DEFAULT_REFS and "published" in state:
        state += (
            f", pinned to commit {ref[:12]}: it never moves" if SHA_RE.match(ref)
            else f", pinned to ref {ref}: it moves only if that ref does"
        )
    return {"source": where, "ref": ref, "state": state}


def marketplace_sources(home: Path, market: str, slug: Optional[Tuple[str, str]]) -> Dict[str, Dict[str, str]]:
    """Per harness, the registered source of this marketplace and what it follows.

    Claude Code and Copilot CLI record `source` objects ({source: github|git|directory,
    repo|url|path, ref}); Codex a `[marketplaces.<name>]` table (source_type, source,
    ref); Pi a package source (`git:host/owner/repo@ref` or a path).
    """
    found: Dict[str, Dict[str, str]] = {}
    for harness, records in (
        ("Claude Code", [
            ((read_json(home / ".claude" / "settings.json") or {}).get("extraKnownMarketplaces") or {}).get(market),
            ((read_json(_claude_root(home) / "known_marketplaces.json") or {}).get(market)),
        ]),
        ("Copilot CLI", [
            ((read_json(home / ".copilot" / "settings.json") or {}).get("extraKnownMarketplaces") or {}).get(market),
        ]),
    ):
        entry = next((r for r in records if r and r.get("source")), None)
        if entry:
            src = entry["source"]
            kind = str(src.get("source", ""))
            where = str(src.get("repo") or src.get("url") or src.get("path") or "")
            found[harness] = classify_source(kind, where, str(src.get("ref") or ""), slug)
    try:
        config = (codex_home(home) / "config.toml").read_text(encoding="utf-8")
    except OSError:
        config = ""
    codex = _toml_section(config, f"marketplaces.{market}")
    if codex.get("source"):
        found["Codex"] = classify_source(codex.get("source_type", "git"), codex["source"], codex.get("ref", ""), slug)
    settings = read_json(home / ".pi" / "agent" / "settings.json") or {}
    for entry in settings.get("packages") or []:
        source = str(entry if isinstance(entry, str) else (entry or {}).get("source", ""))
        if not slug or slug[1] not in source:
            continue
        if source.startswith("git:"):
            where, _, ref = source[4:].partition("@")
            found["Pi"] = classify_source("git", "https://" + where, ref, slug)
        else:
            found["Pi"] = classify_source("path", source, "", slug)
    return found


def auto_update(home: Path, market: str, environ: Dict[str, str]) -> Dict[str, str]:
    """Per harness, whether this marketplace's plugins update on their own."""
    out: Dict[str, str] = {}
    claude_entry = ((read_json(home / ".claude" / "settings.json") or {}).get("extraKnownMarketplaces") or {}).get(market)
    known = (read_json(_claude_root(home) / "known_marketplaces.json") or {}).get(market)
    if claude_entry is not None or known is not None:
        claude_entry, known = claude_entry or {}, known or {}
        on = claude_entry.get("autoUpdate", known.get("autoUpdate", False))
        blocked = [v for v in ("DISABLE_UPDATES", "DISABLE_AUTOUPDATER", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC") if environ.get(v)]
        if blocked and environ.get("FORCE_AUTOUPDATE_PLUGINS") != "1":
            out["Claude Code"] = f"off: {', '.join(blocked)} is set (FORCE_AUTOUPDATE_PLUGINS=1 overrides it)"
        else:
            out["Claude Code"] = "on" if on else "off (the default for a third-party marketplace)"
    copilot_entry = ((read_json(home / ".copilot" / "settings.json") or {}).get("extraKnownMarketplaces") or {}).get(market)
    if copilot_entry is not None:
        out["Copilot CLI"] = "on" if copilot_entry.get("autoUpdate") else "off (the default for a marketplace you added)"
    try:
        config = (codex_home(home) / "config.toml").read_text(encoding="utf-8")
    except OSError:
        config = ""
    codex = _toml_section(config, f"marketplaces.{market}")
    if codex:
        ref = codex.get("ref", "")
        out["Codex"] = (
            f"off: pinned to commit {ref[:12]}, so the startup upgrade does nothing" if SHA_RE.match(ref)
            else "on: Codex upgrades git marketplaces when it starts"
        )
    if (home / ".pi" / "agent" / "settings.json").is_file() and "Pi" not in out:
        out["Pi"] = "none: Pi only reports updates at startup; `pi update --extensions` installs them"
    return out


def clone_freshness(home: Path, market: str, slug: Optional[Tuple[str, str]], latest: Optional["Latest"], environ: Dict[str, str]) -> Dict[str, str]:
    """Per harness, how the plugin versions in its marketplace clone compare with the published ones."""
    if not latest:
        return {}
    clones: Dict[str, List[Path]] = {
        "Claude Code": [Path(str(((read_json(_claude_root(home) / "known_marketplaces.json") or {}).get(market) or {}).get("installLocation") or "/nonexistent"))],
        "Codex": [codex_home(home) / ".tmp" / "marketplaces" / market],
    }
    if slug:
        cache = Path(environ.get("COPILOT_CACHE_HOME") or home / ".cache" / "copilot") / "marketplaces"
        clones["Copilot CLI"] = [cache / f"{slug[0]}-{slug[1]}", *sorted((cache / "_pinned").glob(f"{slug[0]}-{slug[1]}-*"))]
        clones["Pi"] = [home / ".pi" / "agent" / "git" / "github.com" / slug[0] / slug[1]]
    out = {}
    for harness, paths in clones.items():
        clone = next((c for c in paths if (c / ".claude-plugin" / "marketplace.json").is_file()), None)
        if clone is None:
            continue
        listed = {str(x.get("name")): str(x.get("version", "")) for x in (read_json(clone / ".claude-plugin" / "marketplace.json") or {}).get("plugins") or []}
        behind = sorted(n for n, v in listed.items() if n in latest.plugins and version_key(v) < version_key(latest.plugins[n]))
        out[harness] = f"{len(behind)} plugin(s) behind the published versions ({', '.join(behind)})" if behind else "current"
    return out


VERSION_COMMANDS = {
    "Claude Code": ["claude", "--version"],
    "Codex": ["codex", "--version"],
    "Copilot CLI": ["copilot", "version"],
    "Pi": ["pi", "--version"],
}


def harness_version(harness: str, environ: Dict[str, str]) -> Optional[str]:
    """The installed CLI's version, from its own --version output; None when it is not on PATH."""
    command = VERSION_COMMANDS[harness]
    if not shutil.which(command[0], path=environ.get("PATH")):
        return None
    try:
        out = subprocess.run(command, capture_output=True, text=True, timeout=20, check=False, env=environ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+\.\d+\.\d+)", out)
    return match[1] if match else None


def required_versions(harness: str, bundle: Path, pi_extensions: List[str]) -> List[Tuple[str, str]]:
    """(minimum version, feature) the installed bundle relies on in `harness`.

    Each minimum is the first release the vendor's changelog or source shows the
    feature in: Claude Code userConfig 2.1.83 and dependencies 2.1.110 (the first
    changelog mention), Codex plugin hooks from the root manifest 0.146.0, Pi
    extensions registering MCP servers 0.99.0.
    """
    needs = []
    if harness == "Claude Code":
        manifest = read_json(bundle / ".claude-plugin" / "plugin.json") or {}
        if manifest.get("userConfig"):
            needs.append(("2.1.83", "plugin options (userConfig)"))
        if manifest.get("dependencies"):
            needs.append(("2.1.110", "plugin dependencies"))
    elif harness == "Codex":
        root = read_json(bundle / "plugin.json") or {}
        if ((root.get("extensions") or {}).get("com.openai") or {}).get("hooks"):
            needs.append(("0.146.0", "plugin hooks from the root manifest"))
    elif harness == "Pi" and pi_extensions:
        needs.append(("0.99.0", "extensions that register MCP servers"))
    return needs


def version_findings(harnesses: Dict[str, Any], environ: Dict[str, str]) -> Tuple[Dict[str, str], List[Dict[str, str]]]:
    versions: Dict[str, str] = {}
    found = []
    for harness, data in harnesses.items():
        if not data["installs"]:
            continue
        version = harness_version(harness, environ)
        versions[harness] = version or f"{NOT_CHECKED}: `{VERSION_COMMANDS[harness][0]}` is not on PATH or printed no version"
        if not version:
            continue
        needed = set()
        for row in data["installs"]:
            needed.update(required_versions(harness, Path(row.get("path") or ""), data["meta"].get("extensions") or []))
        for minimum, feature in sorted(needed):
            if version_key(version) < version_key(minimum):
                found.append(_problem(
                    f"{harness} {version} is older than {minimum}, which {feature} need",
                    Path(shutil.which(VERSION_COMMANDS[harness][0], path=environ.get("PATH")) or ""),
                    f"update {harness}; until then that part of the plugin does not work there",
                ))
    return versions, found


# --- MCP and hook state outside the bundles ------------------------------------------


def user_mcp_servers(home: Path, cwd: Path) -> Dict[str, Dict[Path, set]]:
    """Per harness, the MCP servers defined by hand, by file."""
    def names(path: Path, *keys: str) -> set:
        data = read_json(path) or {}
        for key in keys[:-1]:
            data = (data.get(key) or {}) if isinstance(data, dict) else {}
        return set((data.get(keys[-1]) or {}) if isinstance(data, dict) else {})

    def toml_servers(path: Path) -> set:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return set()
        return {m[1] for m in re.findall(r'^\[mcp_servers\.("?)([^"\]\.]+)\1\]', text, re.M)}

    claude_json = home / ".claude.json"
    return {
        "Claude Code": {
            claude_json: names(claude_json, "mcpServers") | names(claude_json, "projects", str(cwd), "mcpServers"),
            cwd / ".mcp.json": names(cwd / ".mcp.json", "mcpServers"),
        },
        "Codex": {
            codex_home(home) / "config.toml": toml_servers(codex_home(home) / "config.toml"),
            cwd / ".codex" / "config.toml": toml_servers(cwd / ".codex" / "config.toml"),
        },
        "Copilot CLI": {home / ".copilot" / "mcp-config.json": names(home / ".copilot" / "mcp-config.json", "mcpServers")},
        "Pi": {
            home / ".pi" / "agent" / "mcp.json": names(home / ".pi" / "agent" / "mcp.json", "mcpServers"),
            cwd / ".pi" / "mcp.json": names(cwd / ".pi" / "mcp.json", "mcpServers"),
        },
    }


def duplicate_servers(home: Path, cwd: Path, harnesses: Dict[str, Any]) -> List[Dict[str, str]]:
    """Plugin MCP servers also defined by hand in the same harness."""
    found = []
    by_hand = user_mcp_servers(home, cwd)
    for harness, data in harnesses.items():
        for row in data["installs"]:
            servers = (read_json(Path(row.get("path") or "") / ".mcp.json") or {}).get("mcpServers") or {}
            for name in sorted(servers):
                variants = {name, re.sub(r"[^A-Za-z0-9_-]", "_", name)}
                for path, defined in by_hand.get(harness, {}).items():
                    if variants & defined:
                        fix = (
                            "intended if you added it to configure the server (Pi uses your entry); otherwise remove it"
                            if harness == "Pi"
                            else "remove one: the two definitions compete, and which one wins depends on the harness"
                        )
                        found.append(_problem(
                            f"{harness}: {row['plugin']}'s MCP server {name} is also defined by hand", path, fix
                        ))
    return found


def claude_options(home: Path, market: str, harnesses: Dict[str, Any], platform: str) -> Tuple[List[Dict[str, str]], List[str]]:
    """Plugin options (userConfig) Claude Code has no value for. Never reads out a value.

    Non-sensitive values sit in settings.json `pluginConfigs`; sensitive ones in
    the macOS Keychain or, elsewhere, `~/.claude/.credentials.json` `pluginSecrets`.
    """
    found, unchecked = [], []
    settings = read_json(home / ".claude" / "settings.json") or {}
    secrets = (read_json(home / ".claude" / ".credentials.json") or {}).get("pluginSecrets") or {}
    for row in harnesses["Claude Code"]["installs"]:
        key = f"{row['plugin']}@{market}"
        options = (read_json(Path(row.get("path") or "") / ".claude-plugin" / "plugin.json") or {}).get("userConfig") or {}
        configured = ((settings.get("pluginConfigs") or {}).get(key) or {}).get("options") or {}
        for option, spec in sorted(options.items()):
            spec = spec or {}
            if spec.get("sensitive"):
                if bool((secrets.get(key) or {}).get(option)):
                    continue
                if platform == "darwin":
                    unchecked.append(f"Claude Code: whether {key} option {option} is set (macOS keeps it in the Keychain)")
                    continue
            elif option in configured:
                continue
            optional = "default" in spec
            found.append(_problem(
                f"Claude Code: {row['plugin']} option {option} has no value" + (" (it has a default, so this is optional)" if optional else ""),
                home / ".claude" / "settings.json",
                f"set it with `/plugin configure {key}` if you want it",
            ))
    return found, unchecked


def codex_hook_trust(home: Path, market: str, harnesses: Dict[str, Any]) -> Tuple[List[Dict[str, str]], List[str]]:
    """Codex plugin hooks never approved in /hooks, or switched off there.

    State sits in config.toml under `[hooks.state."<plugin>@<market>:<hooks file>:<event>:<i>:<j>"]`.
    Whether an approved hook has since been modified needs Codex's own hash of the
    declaration and the bundle, which is not reproduced here.
    """
    found, unchecked = [], []
    try:
        config = (codex_home(home) / "config.toml").read_text(encoding="utf-8")
    except OSError:
        config = ""
    for row in harnesses["Codex"]["installs"]:
        bundle = Path(row.get("path") or "")
        root = read_json(bundle / "plugin.json") or {}
        hooks_path = ((root.get("extensions") or {}).get("com.openai") or {}).get("hooks")
        if not hooks_path or row.get("enabled") is False:
            continue
        prefix = f"{row['plugin']}@{market}:"
        states = {
            key: _toml_section(config, f'hooks.state."{key}"')
            for key in re.findall(r'^\[hooks\.state\."(' + re.escape(prefix) + r'[^"]+)"\]', config, re.M)
        }
        if not states or not any(s.get("trusted_hash") for s in states.values()):
            found.append(_problem(
                f"Codex: {row['plugin']}'s hooks have never been trusted, so none of them run",
                codex_home(home) / "config.toml",
                "open /hooks in a Codex session and trust them",
            ))
        for key, state in sorted(states.items()):
            if state.get("enabled") == "false":
                found.append(_problem(f"Codex: hook {key} is switched off in /hooks", codex_home(home) / "config.toml", "switch it back on in /hooks if you want it"))
        if any(s.get("trusted_hash") for s in states.values()):
            unchecked.append(f"Codex: whether {row['plugin']}'s trusted hooks were modified since (open /hooks; a modified hook is marked there)")
    return found, unchecked


def build_report(args: argparse.Namespace) -> Dict[str, Any]:
    home, cwd = Path(args.home).expanduser(), Path(args.cwd)
    latest, notes = find_latest(args, home)
    slug = github_slug(bundle_root())
    market = latest.name if latest and latest.name else args.marketplace
    readers: Dict[str, Callable[[], Tuple[List[Install], Dict[str, Any]]]] = {
        "Claude Code": lambda: claude_installs(home, market),
        "Codex": lambda: codex_installs(home, market),
        "Copilot CLI": lambda: copilot_installs(home, market),
        "Pi": lambda: pi_installs(home, slug),
    }
    harnesses = {}
    for name, read in readers.items():
        installs, meta = read()
        for row in installs:
            row["delivery"] = delivery(name, row, meta)
        harnesses[name] = {"installs": compare(installs, latest), "meta": meta}
    always_on = {}
    for label, path in always_on_files(home, cwd).items():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        found = check_always_on(text, latest)
        if found:
            always_on[label] = found
    roles = [r for r in (check_role(p, latest) for p in role_files(home, cwd)) if r]
    if args.update_codex_roles and latest:
        for row in roles:
            if row["state"] == "outdated" and update_role(Path(row["file"]), latest):
                row["state"] = "updated now"
    report = {
        "marketplace": market,
        "compared_with": latest.source.label if latest else None,
        "notes": notes,
        "harnesses": harnesses,
        "always_on": always_on,
        "roles": roles,
    }
    environ = dict(os.environ)
    options, options_unchecked = claude_options(home, market, harnesses, sys.platform)
    trust, trust_unchecked = codex_hook_trust(home, market, harnesses)
    versions, too_old = version_findings(harnesses, environ)
    report["marketplace_state"] = {
        "source": marketplace_sources(home, market, slug),
        "auto_update": auto_update(home, market, environ),
        "clone": clone_freshness(home, market, slug, latest, environ),
        "harness_version": versions,
    }
    report["prerequisites"] = (
        too_old
        + hook_prerequisites(harnesses, environ)
        + trust
        + mcp_launchers(harnesses, environ)
        + duplicate_servers(home, cwd, harnesses)
        + options
    )
    report["manual_steps"] = manual_steps(report)
    report["not_checked"] = options_unchecked + trust_unchecked + [
        f"{h}: harness version ({v})" for h, v in versions.items() if v.startswith(NOT_CHECKED)
    ]
    report["problems"] = (
        leftover_installs(home, market, harnesses)
        + stray_copies(home, cwd, harnesses)
        + orphan_roles(roles, harnesses)
    )
    return report


def render(report: Dict[str, Any]) -> str:
    out = [f"Marketplace: {report['marketplace']}"]
    out.append(f"Latest versions from: {report['compared_with'] or 'nowhere (offline, no local clone)'}")
    out += [f"  note: {n}" for n in report["notes"]]
    out.append("\nInstalled plugins")
    any_install = False
    for name, data in report["harnesses"].items():
        for row in data["installs"]:
            any_install = True
            enabled = {True: "", False: ", disabled", None: ""}[row["enabled"]]
            out.append(f"  {name}: {row['plugin']} {row['version']} (latest {row['latest']}: {row['state']}{enabled})")
    if not any_install:
        out.append("  none found for this marketplace")
    out.append("\nPasted always-on instructions")
    if not report["always_on"]:
        out.append("  no marked copy found in the files harnesses read")
    for label, rows in report["always_on"].items():
        out += [f"  {label}: {r['plugin']} {r['version']} (latest {r['latest']}: {r['state']})" for r in rows]
    out.append("\nCopied Codex roles")
    if not report["roles"]:
        out.append("  no marked role file in .codex/agents/ here or in CODEX_HOME/agents/")
    out += [f"  {r['file']}: {r['plugin']} {r['version']} (latest {r['latest']}: {r['state']})" for r in report["roles"]]
    state = report["marketplace_state"]
    out.append("\nMarketplace and updates")
    harnesses_seen = sorted(set(state["source"]) | set(state["auto_update"]) | set(state["harness_version"]))
    for name in harnesses_seen:
        source = state["source"].get(name, {}).get("state", "no registered source found")
        out.append(f"  {name}: source {source}")
        out.append(f"    auto-update: {state['auto_update'].get(name, NOT_CHECKED)}")
        out.append(f"    marketplace clone: {state['clone'].get(name, NOT_CHECKED + ' (no clone found)')}")
        if name in state["harness_version"]:
            out.append(f"    {name} version: {state['harness_version'][name]}")
    if not harnesses_seen:
        out.append("  no harness has this marketplace registered")
    out.append("\nPrerequisites")
    out += [f"  - {p['what']}: {p['where']} ({p['fix']})" for p in report["prerequisites"]] or ["  none missing"]
    out.append("\nLeftovers and stray copies")
    out += [f"  - {p['what']}: {p['where']} ({p['fix']})" for p in report["problems"]] or ["  none found"]
    out.append("\nNot checked")
    out += [f"  - {n}" for n in report["not_checked"]] or ["  nothing"]
    out.append("\nManual steps")
    out += [f"  - {s}" for s in report["manual_steps"]] or ["  none"]
    return "\n".join(out) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", help="Marketplace directory or raw URL prefix to compare with.")
    parser.add_argument("--offline", action="store_true", help="Use only local marketplace clones.")
    parser.add_argument("--marketplace", default="llmctl-marketplace", help="Name when no catalogue is readable.")
    parser.add_argument("--home", default=str(Path.home()), help=argparse.SUPPRESS)
    parser.add_argument("--cwd", default=os.getcwd(), help="Repository to check for AGENTS.md and .codex/agents/.")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON.")
    parser.add_argument(
        "--update-codex-roles",
        action="store_true",
        help="Overwrite outdated, unedited marked role files with the published ones.",
    )
    args = parser.parse_args(argv)
    report = build_report(args)
    sys.stdout.write(json.dumps(report, indent=2) + "\n" if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
