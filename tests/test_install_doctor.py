"""The install-doctor script: what it reads per harness, and the markers it shares with the packer.

The script ships inside the baseline bundle and runs on a consumer's machine, so it
cannot import llmctl; these tests hold its copy of the marker logic to the packer's.
The harness records are the shapes observed on Claude Code 2.1.346, Codex 0.177.4,
Copilot CLI 1.0.125 and Pi 1.10.0.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

from llmctl import install_markers

from .support import ROOT, write

SCRIPT = ROOT / "packages/baseline/.apm/skills/install-doctor/scripts/doctor.py"
MARKET = "llmctl-marketplace"
ROLE_TOML = 'name = "plan"\ndescription = "Plans."\ndeveloper_instructions = """Plan."""\n'


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("install_doctor", SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


doctor = load()


def published(root: Path, *, baseline: str = "2026.12.2", style: str = "Be brief.") -> Path:
    """A marketplace tree with the files the doctor reads."""
    catalogue = {"name": MARKET, "plugins": [{"name": "llmctl-baseline", "version": baseline}]}
    write(root, ".claude-plugin/marketplace.json", json.dumps(catalogue))
    block = install_markers.always_on_block("llmctl-baseline", baseline, style)
    write(root, "ALWAYS_ON_INSTRUCTIONS.md", f"# Always-on\n\n```markdown\n{block}\n```\n")
    role = install_markers.role_file(
        "llmctl-baseline", baseline, "plan", ROLE_TOML, "cp x .codex/agents/"
    )
    write(root, "codex/agents/plan.toml", role)
    return root


def bundle(root: Path, codex_hooks: bool = False) -> Path:
    """An installed bundle with an always-on instruction and an MCP server; with
    `codex_hooks`, a root manifest that declares its hooks for Codex."""
    write(root, "instructions/style.instructions.md", "---\ndescription: Style.\n---\nBe brief.\n")
    write(root, ".mcp.json", json.dumps({"mcpServers": {"docs": {"url": "https://d.example"}}}))
    extensions = {"com.openai": {"hooks": "./hooks.json"}} if codex_hooks else {}
    write(root, "plugin.json", json.dumps({"name": "llmctl-baseline", "extensions": extensions}))
    return root


def args(home: Path, source: Path, cwd: Path, **extra: object) -> object:
    parser_defaults = {
        "source": str(source),
        "offline": False,
        "marketplace": MARKET,
        "home": str(home),
        "cwd": str(cwd),
        "json": False,
        "update_codex_roles": False,
    }
    return type("Args", (), {**parser_defaults, **extra})()


HARNESS_CLIS = ("claude", "codex", "copilot", "pi")
HARNESS_LOCATIONS = ("CODEX_HOME", "CLAUDE_CODE_PLUGIN_CACHE_DIR")


def environ_without_harnesses() -> dict[str, str]:
    """This process's environment as a machine with no harness installed would have it.

    The doctor asks each harness CLI on PATH for its version and reads these
    variables for where a harness keeps its plugins, so a developer's own
    installs would otherwise decide what a report built from a scratch home says.
    """
    directories = os.environ.get("PATH", "").split(os.pathsep)
    without_clis = [
        directory
        for directory in directories
        if not any((Path(directory) / cli).exists() for cli in HARNESS_CLIS)
    ]
    kept = {name: value for name, value in os.environ.items() if name not in HARNESS_LOCATIONS}
    return {**kept, "PATH": os.pathsep.join(without_clis)}


def setUpModule() -> None:
    isolation = mock.patch.dict(os.environ, environ_without_harnesses(), clear=True)
    isolation.start()
    unittest.addModuleCleanup(isolation.stop)


class MarkerAgreementTest(unittest.TestCase):
    def test_hashes_agree_with_the_packer(self) -> None:
        for text in ("a\r\nb  \n\n", "\n\nx", ""):
            self.assertEqual(doctor.content_hash(text), install_markers.content_hash(text))

    def test_a_pasted_block_reads_as_current_until_it_changes(self) -> None:
        block = install_markers.always_on_block("llmctl-baseline", "1", "Rule one.\nRule two.")
        (found,) = doctor.check_always_on(f"mine\n\n{block}\n\nmore", None)
        self.assertEqual(found["state"], "current")
        (edited,) = doctor.check_always_on(block.replace("Rule two.", "Rule 2."), None)
        self.assertEqual(edited["state"], "edited")

    def test_a_block_cut_short_is_reported(self) -> None:
        block = install_markers.always_on_block("llmctl-baseline", "1", "Rule.")
        (found,) = doctor.check_always_on(block.rsplit("<!--", 1)[0], None)
        self.assertEqual(found["state"], "end marker missing")

    def test_a_role_file_parses_back_to_its_marker(self) -> None:
        text = install_markers.role_file("p", "1", "plan", ROLE_TOML, "cp a b")
        match = doctor.ROLE_RE.match(text)
        self.assertEqual((match["plugin"], match["stem"]), ("p", "plan"))
        self.assertEqual(text[match.end() :], ROLE_TOML)


class _Home(unittest.TestCase):
    """A scratch HOME and repository, a published marketplace, and installs on demand."""

    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home, self.cwd = tmp / "home", tmp / "repo"
        self.cwd.mkdir()
        self.source = published(tmp / "market", baseline="2026.12.3", style="Be briefer.")

    def install_everywhere(
        self, version: str = "2026.12.2", *, codex_hooks: bool = False, codex_enabled: bool = True
    ) -> None:
        home, key = self.home, f"llmctl-baseline@{MARKET}"
        claude = bundle(home / f".claude/plugins/cache/{MARKET}/llmctl-baseline/{version}")
        record = {"scope": "user", "version": version, "installPath": str(claude)}
        write(
            home, ".claude/plugins/installed_plugins.json", json.dumps({"plugins": {key: [record]}})
        )
        write(home, ".claude/plugins/known_marketplaces.json", json.dumps({MARKET: {}}))
        write(home, ".claude/settings.json", json.dumps({"enabledPlugins": {key: True}}))
        bundle(home / f".codex/plugins/cache/{MARKET}/llmctl-baseline/{version}", codex_hooks)
        write(
            home,
            ".codex/config.toml",
            f'[plugins."{key}"]\nenabled = {str(codex_enabled).lower()}\n',
        )
        copilot_dir = bundle(home / f".copilot/installed-plugins/{MARKET}/llmctl-baseline")
        copilot = {
            "installedPlugins": [
                {
                    "name": "llmctl-baseline",
                    "marketplace": MARKET,
                    "version": version,
                    "cache_path": str(copilot_dir),
                }
            ]
        }
        write(home, ".copilot/config.json", "// managed\n" + json.dumps(copilot))
        write(home, ".pi/agent/settings.json", json.dumps({"packages": ["git:github.com/o/r"]}))

    def steps(self) -> str:
        return "\n".join(self.report()["manual_steps"])

    def report(self, **extra: object) -> dict:
        return doctor.build_report(args(self.home, self.source, self.cwd, **extra))


class DoctorTest(_Home):
    def test_versions_are_read_from_every_harness_and_compared(self) -> None:
        self.install_everywhere()
        report = self.report()
        rows = {name: data["installs"] for name, data in report["harnesses"].items()}
        for harness in ("Claude Code", "Codex", "Copilot CLI"):
            (row,) = rows[harness]
            self.assertEqual((row["version"], row["latest"]), ("2026.12.2", "2026.12.3"))
            self.assertEqual(row["state"], "update available")
        self.assertTrue(rows["Codex"][0]["enabled"])
        self.assertEqual(rows["Pi"], [])

    def test_an_outdated_paste_and_role_are_found_and_the_role_updated(self) -> None:
        old = install_markers.always_on_block("llmctl-baseline", "2026.12.2", "Be brief.")
        write(self.home, ".claude/CLAUDE.md", f"# Mine\n\n{old}\n")
        role = install_markers.role_file("llmctl-baseline", "2026.12.2", "plan", "old = 1\n", "cp")
        path = write(self.cwd, ".codex/agents/plan.toml", role)
        report = self.report(update_codex_roles=True)
        (paste,) = report["always_on"]["Claude Code (~/.claude/CLAUDE.md)"]
        self.assertEqual((paste["state"], paste["latest"]), ("outdated", "2026.12.3"))
        (row,) = report["roles"]
        self.assertEqual(row["state"], "updated now")
        self.assertEqual(
            path.read_text(encoding="utf-8"),
            (self.source / "codex/agents/plan.toml").read_text(encoding="utf-8"),
        )

    def test_an_edited_role_is_never_overwritten(self) -> None:
        role = install_markers.role_file("llmctl-baseline", "2026.12.2", "plan", "old = 1\n", "cp")
        path = write(self.cwd, ".codex/agents/plan.toml", role + "mine = 2\n")
        (row,) = self.report(update_codex_roles=True)["roles"]
        self.assertEqual(row["state"], "edited and outdated")
        self.assertIn("mine = 2", path.read_text(encoding="utf-8"))

    def test_manual_steps_follow_what_is_installed(self) -> None:
        self.assertEqual(self.report()["manual_steps"], [])
        self.install_everywhere()
        steps = self.steps()
        self.assertIn("auto-update is off", steps)
        self.assertIn("into ~/.codex/AGENTS.md", steps)
        self.assertIn("into ~/.copilot/copilot-instructions.md", steps)
        self.assertNotIn("into ~/.claude/CLAUDE.md", steps)  # Claude runs the plugin's hook
        self.assertNotIn("/hooks", steps)

    def test_a_codex_bundle_declaring_its_hooks_asks_for_trust_not_a_paste(self) -> None:
        self.install_everywhere(codex_hooks=True)
        steps = self.steps()
        self.assertIn("open /hooks in a Codex session and trust it", steps)
        self.assertNotIn("into ~/.codex/AGENTS.md", steps)

    def test_a_disabled_plugin_gets_no_delivery_guidance(self) -> None:
        self.install_everywhere(codex_hooks=True, codex_enabled=False)
        steps = self.steps()
        self.assertNotIn("/hooks", steps)
        self.assertNotIn("into ~/.codex/AGENTS.md", steps)
        self.assertIn("Codex: llmctl-baseline is installed but disabled", steps)

    def test_a_paste_beside_a_delivering_plugin_is_reported_as_doubled(self) -> None:
        self.install_everywhere(codex_hooks=True)
        block = install_markers.always_on_block("llmctl-baseline", "2026.12.3", "Be briefer.")
        write(self.home, ".codex/AGENTS.md", block)
        write(self.home, ".claude/CLAUDE.md", block)
        write(self.home, ".copilot/copilot-instructions.md", block)
        steps = self.steps()
        self.assertIn("pasted in ~/.codex/AGENTS.md and added by the plugin", steps)
        self.assertIn("pasted in ~/.claude/CLAUDE.md and added by the plugin", steps)
        self.assertNotIn("copilot-instructions.md", steps)  # pasting is how Copilot gets it

    def pi_clone(self, entry: object) -> None:
        clone = self.home / ".pi/agent/git/github.com/o/r"
        for name in ("llmctl-baseline", "llmctl-travel"):
            bundle(clone / f"plugins/{name}")
            write(clone, f"plugins/{name}/.claude-plugin/plugin.json", json.dumps({"name": name}))
            write(clone, f"plugins/{name}/skills/s/SKILL.md", "x")
        extensions = ["./pi/extensions/llmctl-baseline.ts", "./pi/extensions/llmctl-travel.ts"]
        write(clone, "package.json", json.dumps({"pi": {"extensions": extensions}}))
        write(self.home, ".pi/agent/settings.json", json.dumps({"packages": [entry]}))

    def pi_rows(self) -> dict[str, dict]:
        rows, meta = doctor.pi_installs(self.home, ("o", "r"))
        return {r["plugin"]: doctor.delivery("Pi", r, meta) for r in rows}

    def test_pi_without_a_filter_loads_every_plugin_and_extension(self) -> None:
        self.pi_clone("git:github.com/o/r")
        expected = {"always_on": "extension", "mcp": "extension"}
        self.assertEqual(self.pi_rows(), {"llmctl-baseline": expected, "llmctl-travel": expected})

    def test_a_pi_filter_selecting_only_travel_leaves_baseline_out(self) -> None:
        travel = "plugins/llmctl-travel/**"
        self.pi_clone(
            {
                "source": "git:github.com/o/r",
                "skills": [travel],
                "prompts": [travel],
                "extensions": ["pi/extensions/llmctl-travel.ts"],
            }
        )
        self.assertEqual(list(self.pi_rows()), ["llmctl-travel"])

    def test_a_pi_filter_without_extensions_listed_keeps_them_all(self) -> None:
        travel = "plugins/llmctl-travel/**"
        self.pi_clone({"source": "git:github.com/o/r", "skills": [travel], "prompts": []})
        rows = self.pi_rows()
        self.assertEqual(rows["llmctl-baseline"]["always_on"], "extension")  # its extension loads

    def test_a_pi_skill_selection_without_the_extension_falls_back_to_paste(self) -> None:
        self.pi_clone({"source": "git:github.com/o/r", "extensions": []})
        self.assertEqual(self.pi_rows()["llmctl-baseline"], {"always_on": "paste", "mcp": "manual"})

    def test_pi_filter_rules(self) -> None:
        paths = ["a/x", "a/y", "b/x"]
        self.assertEqual(doctor.pi_filter(None, paths), paths)
        self.assertEqual(doctor.pi_filter([], paths), [])
        self.assertEqual(doctor.pi_filter(["a/*", "!a/y"], paths), ["a/x"])
        self.assertEqual(doctor.pi_filter(["-a/y"], paths), ["a/x", "b/x"])
        self.assertEqual(doctor.pi_filter(["b/*", "+a/y"], paths), ["b/x", "a/y"])

    def test_pi_delivery_follows_the_package_extensions(self) -> None:
        pi_bundle = bundle(self.home / "clone/plugins/llmctl-baseline")
        row = {"plugin": "llmctl-baseline", "path": str(pi_bundle)}
        with_extension = {"extensions": ["pi/extensions/llmctl-baseline.ts"]}
        self.assertEqual(
            doctor.delivery("Pi", row, with_extension),
            {"always_on": "extension", "mcp": "extension"},
        )
        self.assertEqual(doctor.delivery("Pi", row, {}), {"always_on": "paste", "mcp": "manual"})

    def test_a_scoped_instruction_is_not_always_on(self) -> None:
        scoped = self.home / "scoped"
        write(scoped, "instructions/tf.instructions.md", '---\napplyTo: "**/*.tf"\n---\nTF.\n')
        self.assertFalse(doctor.carries_always_on(scoped))

    def test_the_text_report_renders(self) -> None:
        self.install_everywhere()
        text = doctor.render(self.report())
        self.assertIn(
            "Claude Code: llmctl-baseline 2026.12.2 (latest 2026.12.3: update available)", text
        )


class ProblemsTest(_Home):
    """Leftovers the harnesses keep and llmctl content found outside the plugins."""

    def problems(self) -> str:
        return "\n".join(f"{p['what']} @ {p['where']}" for p in self.report()["problems"])

    def test_a_clean_install_has_no_problems(self) -> None:
        self.install_everywhere()
        self.assertEqual(self.report()["problems"], [])

    def test_leftover_versions_data_and_settings_are_found(self) -> None:
        self.install_everywhere()
        home, key = self.home, f"{MARKET}"
        write(home, f".claude/plugins/cache/{key}/llmctl-baseline/2026.11.1/x", "")
        write(home, f".claude/plugins/data/llmctl-travel-{key}/state", "")
        write(home, f".claude/plugins/data/llmctl-baseline-{key}/state", "")
        settings = {"enabledPlugins": {f"llmctl-baseline@{key}": True, f"llmctl-ops@{key}": True}}
        write(home, ".claude/settings.json", json.dumps(settings))
        write(home, f".codex/plugins/cache/{key}/llmctl-baseline/2026.11.1/x", "")
        config = (home / ".codex/config.toml").read_text(encoding="utf-8")
        write(
            home, ".codex/config.toml", config + f'[plugins."llmctl-ops@{key}"]\nenabled = true\n'
        )
        write(home, f".copilot/installed-plugins/{key}/llmctl-ops/x", "")
        found = self.problems()
        self.assertIn("Claude Code: cached llmctl-baseline 2026.11.1, which no install uses", found)
        self.assertIn("Claude Code: plugin data for llmctl-travel, which is not installed", found)
        self.assertNotIn("plugin data for llmctl-baseline", found)
        self.assertIn(f"Claude Code: settings enable llmctl-ops@{key}", found)
        self.assertIn(
            "Codex: cached llmctl-baseline 2026.11.1, older than the installed 2026.12.2", found
        )
        self.assertIn(f"Codex: config.toml configures llmctl-ops@{key}", found)
        self.assertIn("Copilot CLI: files of llmctl-ops", found)

    def test_a_copy_of_a_plugin_skill_outside_the_plugins_is_found(self) -> None:
        self.install_everywhere()
        write(
            self.home,
            f".claude/plugins/cache/{MARKET}/llmctl-baseline/2026.12.2/skills/grill/SKILL.md",
            "x",
        )
        write(self.home, ".claude/skills/grill/SKILL.md", "x")
        write(self.cwd, ".agents/skills/grill/SKILL.md", "x")
        write(self.home, ".claude/skills/mine/SKILL.md", "x")
        found = self.problems()
        self.assertIn(
            "a skill named grill outside the plugins, beside llmctl-baseline's own", found
        )
        self.assertIn(str(self.cwd / ".agents/skills/grill"), found)
        self.assertNotIn("mine", found)

    def test_a_role_from_a_plugin_codex_lacks_is_an_orphan(self) -> None:
        self.install_everywhere()
        role = install_markers.role_file("llmctl-product", "1", "pm", ROLE_TOML, "cp")
        write(self.cwd, ".codex/agents/pm.toml", role)
        self.assertIn("Codex role pm from llmctl-product", self.problems())


class PrerequisitesTest(unittest.TestCase):
    """What an installed bundle's hooks and MCP servers need on PATH, read from the bundle."""

    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = tmp / "bin"
        self.bin.mkdir()
        self.bundle = tmp / "bundle"
        manifest = {"name": "p", "hooks": "./hooks.json"}
        write(self.bundle, ".claude-plugin/plugin.json", json.dumps(manifest))
        command = 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/lint-check.py" x'
        hooks = {"hooks": {"PostToolUse": [{"hooks": [{"type": "command", "command": command}]}]}}
        write(self.bundle, "hooks.json", json.dumps(hooks))
        script = 'import os, shutil\nos.environ.get("LLMCTL_HOOKS_OFF")\nshutil.which("linty")\n'
        write(self.bundle, "hooks/scripts/lint-check.py", script)
        servers = {
            "mcpServers": {"docs": {"command": "uvx", "args": ["docs"]}, "web": {"url": "u"}}
        }
        write(self.bundle, ".mcp.json", json.dumps(servers))
        self.harnesses = {"Claude Code": {"installs": [{"plugin": "p", "path": str(self.bundle)}]}}

    def tool(self, name: str) -> None:
        path = write(self.bin, name, "#!/bin/sh\n")
        path.chmod(0o755)

    def found(self, **env: str) -> str:
        environ = {"PATH": str(self.bin), **env}
        rows = doctor.hook_prerequisites(self.harnesses, environ) + doctor.mcp_launchers(
            self.harnesses, environ
        )
        return "\n".join(r["what"] for r in rows)

    def test_missing_interpreter_tool_and_launcher_are_reported(self) -> None:
        found = self.found()
        self.assertIn("p's PostToolUse hook lint-check runs `python3`, which is not on PATH", found)
        self.assertIn("p's lint-check hook uses `linty`, which is not on PATH", found)
        self.assertIn("p's MCP server docs starts with `uvx`, which is not on PATH", found)
        self.assertNotIn("web", found)

    def test_nothing_is_reported_when_everything_is_on_path(self) -> None:
        for name in ("python3", "linty", "uvx"):
            self.tool(name)
        self.assertEqual(self.found(), "")

    def test_a_hook_switched_off_is_reported(self) -> None:
        for name in ("python3", "linty", "uvx"):
            self.tool(name)
        self.assertIn(
            "switched off by LLMCTL_HOOKS_OFF=lint-check", self.found(LLMCTL_HOOKS_OFF="lint-check")
        )
        self.assertIn("LLMCTL_HOOKS_OFF=all", self.found(LLMCTL_HOOKS_OFF="all"))
        self.assertEqual(self.found(LLMCTL_HOOKS_OFF="other"), "")


SLUG = ("o", "r")
SHA = "a" * 40


class MarketplaceStateTest(unittest.TestCase):
    """Where each harness has the marketplace from, whether it updates, and its versions."""

    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def claude(self, source: dict, **entry: object) -> None:
        write(
            self.home,
            ".claude/plugins/known_marketplaces.json",
            json.dumps({MARKET: {"source": source, **entry}}),
        )

    def sources(self) -> dict:
        return {
            h: v["state"] for h, v in doctor.marketplace_sources(self.home, MARKET, SLUG).items()
        }

    def test_the_published_repository_in_every_record_shape(self) -> None:
        self.claude({"source": "git", "url": "https://github.com/o/r.git"})
        settings = {
            "extraKnownMarketplaces": {MARKET: {"source": {"source": "github", "repo": "o/r"}}}
        }
        write(self.home, ".copilot/settings.json", json.dumps(settings))
        write(
            self.home,
            ".codex/config.toml",
            f'[marketplaces.{MARKET}]\nsource_type = "git"\nsource = "https://github.com/o/r.git"\n',
        )
        write(
            self.home, ".pi/agent/settings.json", json.dumps({"packages": ["git:github.com/o/r"]})
        )
        self.assertEqual(set(self.sources().values()), {"the published repository"})

    def test_a_pin_a_fork_and_a_local_path_are_named(self) -> None:
        self.claude({"source": "github", "repo": "o/r", "ref": SHA})
        settings = {
            "extraKnownMarketplaces": {
                MARKET: {"source": {"source": "directory", "path": "/src/r"}}
            }
        }
        write(self.home, ".copilot/settings.json", json.dumps(settings))
        write(
            self.home,
            ".codex/config.toml",
            f'[marketplaces.{MARKET}]\nsource_type = "git"\nsource = "https://github.com/fork/r.git"\n',
        )
        write(
            self.home,
            ".pi/agent/settings.json",
            json.dumps({"packages": ["git:github.com/o/r@v1"]}),
        )
        found = self.sources()
        self.assertIn("pinned to commit aaaaaaaaaaaa: it never moves", found["Claude Code"])
        self.assertIn("a local path", found["Copilot CLI"])
        self.assertIn("not the published o/r", found["Codex"])
        self.assertIn("pinned to ref v1", found["Pi"])

    def test_auto_update_per_harness(self) -> None:
        self.claude({"source": "github", "repo": "o/r"}, autoUpdate=True)
        write(
            self.home,
            ".copilot/settings.json",
            json.dumps({"extraKnownMarketplaces": {MARKET: {"source": {}}}}),
        )
        write(
            self.home,
            ".codex/config.toml",
            f'[marketplaces.{MARKET}]\nsource = "x"\nref = "{SHA}"\n',
        )
        write(self.home, ".pi/agent/settings.json", "{}")
        found = doctor.auto_update(self.home, MARKET, {})
        self.assertEqual(found["Claude Code"], "on")
        self.assertTrue(found["Copilot CLI"].startswith("off"))
        self.assertIn("pinned to commit", found["Codex"])
        self.assertTrue(found["Pi"].startswith("none"))
        blocked = doctor.auto_update(self.home, MARKET, {"DISABLE_AUTOUPDATER": "1"})
        self.assertIn("DISABLE_AUTOUPDATER is set", blocked["Claude Code"])
        forced = doctor.auto_update(
            self.home, MARKET, {"DISABLE_AUTOUPDATER": "1", "FORCE_AUTOUPDATE_PLUGINS": "1"}
        )
        self.assertEqual(forced["Claude Code"], "on")

    def test_a_clone_behind_the_published_versions(self) -> None:
        clone = self.home / "clone"
        catalogue = {
            "plugins": [{"name": "a", "version": "2026.1.1"}, {"name": "b", "version": "2026.2.1"}]
        }
        write(clone, ".claude-plugin/marketplace.json", json.dumps(catalogue))
        self.claude({"source": "github", "repo": "o/r"}, installLocation=str(clone))
        latest = type("L", (), {"plugins": {"a": "2026.2.1", "b": "2026.2.1"}})()
        found = doctor.clone_freshness(self.home, MARKET, SLUG, latest, {})
        self.assertEqual(found["Claude Code"], "1 plugin(s) behind the published versions (a)")

    def test_a_harness_older_than_a_feature_the_bundle_uses(self) -> None:
        bin_dir = self.home / "bin"
        tool = write(bin_dir, "codex", "#!/bin/sh\necho 'codex-cli 0.140.2'\n")
        tool.chmod(0o755)
        bundle = self.home / "b"
        write(
            bundle,
            "plugin.json",
            json.dumps({"extensions": {"com.openai": {"hooks": "./hooks.json"}}}),
        )
        harnesses = {
            "Claude Code": {"installs": [], "meta": {}},
            "Codex": {"installs": [{"plugin": "p", "path": str(bundle)}], "meta": {}},
        }
        versions, found = doctor.version_findings(harnesses, {"PATH": str(bin_dir)})
        self.assertEqual(versions, {"Codex": "0.140.2"})
        self.assertIn(
            "Codex 0.140.2 is older than 0.146.0, which plugin hooks from the root manifest need",
            found[0]["what"],
        )

    def test_a_harness_cli_not_on_path_is_not_checked(self) -> None:
        harnesses = {"Pi": {"installs": [{"plugin": "p", "path": ""}], "meta": {}}}
        versions, found = doctor.version_findings(harnesses, {"PATH": str(self.home)})
        self.assertTrue(versions["Pi"].startswith(doctor.NOT_CHECKED))
        self.assertEqual(found, [])


class McpAndTrustTest(unittest.TestCase):
    """Plugin servers defined by hand too, unset plugin options, and Codex hook approval."""

    def setUp(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home, self.cwd, self.bundle = tmp / "home", tmp / "repo", tmp / "bundle"
        write(self.bundle, ".mcp.json", json.dumps({"mcpServers": {"docs": {}, "my.web": {}}}))
        options = {"key": {"type": "string", "sensitive": True}, "mode": {"type": "string"}}
        write(
            self.bundle,
            ".claude-plugin/plugin.json",
            json.dumps({"name": "p", "userConfig": options}),
        )
        hooks = {"com.openai": {"hooks": "./hooks.json"}}
        write(self.bundle, "plugin.json", json.dumps({"extensions": hooks}))
        row = {"plugin": "p", "path": str(self.bundle)}
        self.harnesses = {
            name: {"installs": [dict(row)], "meta": {}} for name in doctor.VERSION_COMMANDS
        }

    def test_a_server_defined_by_hand_is_reported_per_harness(self) -> None:
        write(self.home, ".claude.json", json.dumps({"mcpServers": {"docs": {}}}))
        write(self.home, ".codex/config.toml", '[mcp_servers.docs]\ncommand = "x"\n')
        write(self.home, ".pi/agent/mcp.json", json.dumps({"mcpServers": {"my_web": {}}}))
        found = "\n".join(
            f"{p['what']} | {p['fix']}"
            for p in doctor.duplicate_servers(self.home, self.cwd, self.harnesses)
        )
        self.assertIn("Claude Code: p's MCP server docs is also defined by hand", found)
        self.assertIn("Codex: p's MCP server docs is also defined by hand", found)
        self.assertIn("Pi: p's MCP server my.web is also defined by hand | intended if", found)
        self.assertNotIn("Copilot", found)

    def test_unset_options_are_named_and_no_secret_is_read_out(self) -> None:
        found, unchecked = doctor.claude_options(self.home, MARKET, self.harnesses, "linux")
        self.assertEqual(
            sorted(p["what"].split(" option ")[1] for p in found),
            ["key has no value", "mode has no value"],
        )
        write(
            self.home,
            ".claude/.credentials.json",
            json.dumps({"pluginSecrets": {f"p@{MARKET}": {"key": "s3cret"}}}),
        )
        write(
            self.home,
            ".claude/settings.json",
            json.dumps({"pluginConfigs": {f"p@{MARKET}": {"options": {"mode": "x"}}}}),
        )
        found, unchecked = doctor.claude_options(self.home, MARKET, self.harnesses, "linux")
        self.assertEqual((found, unchecked), ([], []))
        found, unchecked = doctor.claude_options(self.home, MARKET, self.harnesses, "darwin")
        (self.home / ".claude/.credentials.json").unlink()
        found, unchecked = doctor.claude_options(self.home, MARKET, self.harnesses, "darwin")
        self.assertEqual(found, [])
        self.assertIn("macOS keeps it in the Keychain", unchecked[0])
        self.assertNotIn("s3cret", json.dumps([found, unchecked]))

    def test_codex_hooks_never_trusted_or_switched_off(self) -> None:
        found, unchecked = doctor.codex_hook_trust(self.home, MARKET, self.harnesses)
        self.assertIn("never been trusted", found[0]["what"])
        key = f"p@{MARKET}:hooks.json:session_start:0:0"
        write(
            self.home,
            ".codex/config.toml",
            f'[hooks.state."{key}"]\nenabled = false\ntrusted_hash = "sha256:x"\n',
        )
        found, unchecked = doctor.codex_hook_trust(self.home, MARKET, self.harnesses)
        self.assertEqual(
            [p["what"] for p in found], [f"Codex: hook {key} is switched off in /hooks"]
        )
        self.assertIn("modified", unchecked[0])


def write_bundle(root: Path, name: str, version: str) -> None:
    """A bundle's Claude manifest, the only place its name and version are written."""
    write(
        root,
        f"plugins/{name}/.claude-plugin/plugin.json",
        json.dumps({"name": name, "version": version}),
    )


class CodexRolesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write_bundle(self.root, "a", "1.0")
        write(self.root, "plugins/a/com.openai/agents/plan.toml", ROLE_TOML)
        write(self.root, "codex/agents/gone.toml", "stale")

    def test_roles_get_a_stable_marked_copy_and_stale_ones_go(self) -> None:
        stems = install_markers.write_codex_roles(self.root, ["a"], MARKET)
        self.assertEqual(stems, ["plan"])
        text = (self.root / "codex/agents/plan.toml").read_text(encoding="utf-8")
        match = doctor.ROLE_RE.match(text)
        self.assertEqual((match["plugin"], match["version"]), ("a", "1.0"))
        self.assertIn(f"~/.codex/.tmp/marketplaces/{MARKET}/codex/agents/plan.toml", text)
        self.assertFalse((self.root / "codex/agents/gone.toml").exists())

    def test_a_plugin_whose_name_has_dashes_takes_name_and_version_from_its_manifest(self) -> None:
        write_bundle(self.root, "llmctl-demo", "2026.12.1")
        write(self.root, "plugins/llmctl-demo/com.openai/agents/demo.toml", ROLE_TOML)
        install_markers.write_codex_roles(self.root, ["llmctl-demo"], MARKET)
        text = (self.root / "codex/agents/demo.toml").read_text(encoding="utf-8")
        match = doctor.ROLE_RE.match(text)
        self.assertEqual((match["plugin"], match["version"]), ("llmctl-demo", "2026.12.1"))

    def test_two_plugins_with_one_role_name_fail(self) -> None:
        write_bundle(self.root, "b", "1.0")
        write(self.root, "plugins/b/com.openai/agents/plan.toml", ROLE_TOML)
        with self.assertRaisesRegex(ValueError, "both a and b"):
            install_markers.write_codex_roles(self.root, ["a", "b"], MARKET)
