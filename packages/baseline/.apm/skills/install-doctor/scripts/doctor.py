#!/usr/bin/env python3
"""Compare this marketplace's plugins as installed here with the latest published ones.

Reads, and changes nothing unless --update-codex-roles is given:
  - the version of every plugin from this marketplace that Claude Code, Codex,
    Copilot CLI and Pi have installed, from each harness's own records
  - pasted always-on instructions and copied Codex role files, by the
    `llmctl-always-on` / `llmctl-role` markers each copy carries
  - the manual steps each installed harness still needs

The latest versions come from the marketplace on GitHub (one read-only GET per
file), or from a local clone with --source PATH, or, offline, from the clones
the harnesses keep. Nothing about this machine is sent anywhere.

With --usage it instead reports which installed skills were used how often,
from the log the baseline plugin's opt-in skill-usage hook writes.

Standard library only, Python 3.9+.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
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
    """Must agree with llmctl.install_markers.content_hash (a test holds them together)."""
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
    claude = harness["Claude Code"]
    if claude["installs"] and not claude["meta"].get("autoUpdate"):
        steps.append(
            f"Claude Code: auto-update is off for {market}; turn it on in /plugin > Marketplaces, "
            f"or update with `claude plugin update <plugin>@{market}`."
        )
    copilot = harness["Copilot CLI"]
    if copilot["installs"] and not copilot["meta"].get("autoUpdate"):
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
    report["manual_steps"] = manual_steps(report)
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
    out.append("\nManual steps")
    out += [f"  - {s}" for s in report["manual_steps"]] or ["  none"]
    return "\n".join(out) + "\n"


# --- Skill usage ---------------------------------------------------------------------


def usage_log_path() -> Path:
    """Must agree with the skill-usage hook's log_path()."""
    override = os.environ.get("LLMCTL_SKILL_LOG")
    if override:
        return Path(override).expanduser()
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "llmctl" / "skill-usage.jsonl"


def installed_skills(home: Path, market: str) -> Dict[str, List[str]]:
    """Plugin -> skill names, for this marketplace's plugins Claude Code has installed."""
    skills: Dict[str, List[str]] = {}
    for row in claude_installs(home, market)[0]:
        root = Path(row.get("path") or "")
        names = sorted(d.parent.name for d in root.glob("skills/*/SKILL.md"))
        if names:
            skills[row["plugin"]] = sorted(set(skills.get(row["plugin"], []) + names))
    return skills


def usage_report(log: Path, skills: Dict[str, List[str]], days: int, rare: int) -> Dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    counts: Dict[Tuple[str, str], int] = {}
    last: Dict[Tuple[str, str], str] = {}
    first_seen = None
    try:
        lines = log.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
            when = datetime.strptime(row["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (ValueError, KeyError, TypeError):
            continue
        first_seen = min(first_seen or when, when)
        if when < since:
            continue
        key = (str(row.get("plugin") or ""), str(row.get("skill") or ""))
        counts[key] = counts.get(key, 0) + 1
        last[key] = max(last.get(key, ""), row["ts"])
    plugins = sorted(set(skills) | {p for p, _ in counts if p in skills})
    rows = []
    for plugin in plugins:
        for skill in skills.get(plugin, []):
            n = counts.get((plugin, skill), 0)
            rows.append(
                {
                    "plugin": plugin,
                    "skill": skill,
                    "uses": n,
                    "last": last.get((plugin, skill)),
                    "flag": "never" if n == 0 else ("rare" if n < rare else ""),
                }
            )
    return {
        "log": str(log),
        "enabled": log.is_file(),
        "days": days,
        "logging_since": first_seen.strftime("%Y-%m-%d") if first_seen else None,
        "rows": sorted(rows, key=lambda r: (r["uses"], r["plugin"], r["skill"])),
    }


def render_usage(report: Dict[str, Any]) -> str:
    if not report["enabled"]:
        return (
            f"Skill-usage logging is off: {report['log']} does not exist.\n"
            "Turn it on (Claude Code only) by creating that file, for example:\n"
            "  mkdir -p ~/.local/state/llmctl && touch ~/.local/state/llmctl/skill-usage.jsonl\n"
        )
    out = [
        f"Skill use over the last {report['days']} days, from {report['log']}",
        f"(logging since {report['logging_since'] or 'no entry yet'}; a skill logged for less "
        "than the period may read as unused)",
    ]
    if not report["rows"]:
        out.append("No installed plugin skills found for this marketplace in Claude Code.")
    for row in report["rows"]:
        flag = f"  [{row['flag']}]" if row["flag"] else ""
        when = f", last {row['last'][:10]}" if row["last"] else ""
        out.append(f"  {row['plugin']}:{row['skill']}  {row['uses']} use(s){when}{flag}")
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
    parser.add_argument("--usage", action="store_true", help="Report skill use from the opt-in log.")
    parser.add_argument("--days", type=int, default=30, help="With --usage: the period, in days.")
    parser.add_argument("--rare", type=int, default=3, help="With --usage: fewer uses than this is rare.")
    args = parser.parse_args(argv)
    if args.usage:
        home = Path(args.home).expanduser()
        args.offline = True  # the marketplace name is all it needs; local clones have it
        latest, _ = find_latest(args, home)
        market = latest.name if latest and latest.name else args.marketplace
        usage = usage_report(usage_log_path(), installed_skills(home, market), args.days, args.rare)
        sys.stdout.write(json.dumps(usage, indent=2) + "\n" if args.json else render_usage(usage))
        return 0
    report = build_report(args)
    sys.stdout.write(json.dumps(report, indent=2) + "\n" if args.json else render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
