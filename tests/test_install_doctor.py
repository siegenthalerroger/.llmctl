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
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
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


class DoctorTest(unittest.TestCase):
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
            bundle(clone / f"plugins/{name}-1")
            write(clone, f"plugins/{name}-1/.claude-plugin/plugin.json", json.dumps({"name": name}))
            write(clone, f"plugins/{name}-1/skills/s/SKILL.md", "x")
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
        travel = "plugins/llmctl-travel-*/**"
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
        travel = "plugins/llmctl-travel-*/**"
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
        pi_bundle = bundle(self.home / "clone/plugins/llmctl-baseline-1")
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


class CodexRolesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        write(self.root, "plugins/a-1.0/com.openai/agents/plan.toml", ROLE_TOML)
        write(self.root, "codex/agents/gone.toml", "stale")

    def test_roles_get_a_stable_marked_copy_and_stale_ones_go(self) -> None:
        stems = install_markers.write_codex_roles(self.root, ["a-1.0"], MARKET)
        self.assertEqual(stems, ["plan"])
        text = (self.root / "codex/agents/plan.toml").read_text(encoding="utf-8")
        match = doctor.ROLE_RE.match(text)
        self.assertEqual((match["plugin"], match["version"]), ("a", "1.0"))
        self.assertIn(f"~/.codex/.tmp/marketplaces/{MARKET}/codex/agents/plan.toml", text)
        self.assertFalse((self.root / "codex/agents/gone.toml").exists())

    def test_two_plugins_with_one_role_name_fail(self) -> None:
        write(self.root, "plugins/b-1.0/com.openai/agents/plan.toml", ROLE_TOML)
        with self.assertRaisesRegex(ValueError, "both a and b"):
            install_markers.write_codex_roles(self.root, ["a-1.0", "b-1.0"], MARKET)


if __name__ == "__main__":
    unittest.main()


HOOK = ROOT / "packages/baseline/.apm/hooks/scripts/skill-usage-log.py"


def run_hook(payload: dict, log: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "LLMCTL_SKILL_LOG": str(log)}
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


class SkillUsageTest(unittest.TestCase):
    """The opt-in hook writes what `doctor.py --usage` reads, and nothing else."""

    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.tmp / "usage.jsonl"

    def test_nothing_is_written_until_the_log_file_exists(self) -> None:
        run_hook({"hook_event_name": "PostToolUse", "tool_name": "Skill"}, self.log)
        self.assertFalse(self.log.exists())

    def test_a_skill_call_and_a_slash_command_are_logged_without_arguments(self) -> None:
        self.log.touch()
        tool = {
            "hook_event_name": "PostToolUse",
            "tool_name": "Skill",
            "tool_input": {"skill": "llmctl-baseline:troubleshooting", "args": "secret"},
            "session_id": "s1",
        }
        slash = {
            "hook_event_name": "UserPromptExpansion",
            "expansion_type": "slash_command",
            "command_name": "grill-me",
            "prompt": "/grill-me secret",
            "session_id": "s1",
        }
        for payload in (tool, slash, {"hook_event_name": "PostToolUse", "tool_name": "Bash"}):
            result = run_hook(payload, self.log)
            self.assertEqual((result.returncode, result.stdout), (0, ""))
        lines = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(
            [(r["plugin"], r["skill"], r["via"]) for r in lines],
            [("llmctl-baseline", "troubleshooting", "model"), (None, "grill-me", "user")],
        )
        self.assertNotIn("secret", self.log.read_text(encoding="utf-8"))

    def test_bad_input_never_fails_the_hook(self) -> None:
        self.log.touch()
        result = subprocess.run(
            [sys.executable, str(HOOK)],
            input="not json",
            capture_output=True,
            text=True,
            env={**os.environ, "LLMCTL_SKILL_LOG": str(self.log)},
            check=False,
        )
        self.assertEqual((result.returncode, result.stdout), (0, ""))

    def test_the_report_flags_unused_and_rare_skills(self) -> None:
        recent = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = [
            {"ts": recent, "skill": "a", "plugin": "p"},
            {"ts": recent, "skill": "a", "plugin": "p"},
            {"ts": recent, "skill": "b", "plugin": "p"},
            {"ts": "2000-01-01T00:00:00Z", "skill": "c", "plugin": "p"},
        ]
        self.log.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        report = doctor.usage_report(self.log, {"p": ["a", "b", "c"]}, days=30, rare=2)
        flags = {r["skill"]: (r["uses"], r["flag"]) for r in report["rows"]}
        self.assertEqual(flags, {"a": (2, ""), "b": (1, "rare"), "c": (0, "never")})
        self.assertEqual(report["logging_since"], "2000-01-01")

    def test_the_hook_and_the_report_agree_on_the_default_log(self) -> None:
        spec = importlib.util.spec_from_file_location("skill_usage_log", HOOK)
        if spec is None or spec.loader is None:
            raise ImportError(HOOK)
        hook = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hook)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.tmp)}, clear=False):
            os.environ.pop("LLMCTL_SKILL_LOG", None)
            self.assertEqual(hook.log_path(), doctor.usage_log_path())
            self.assertEqual(hook.log_path(), self.tmp / "llmctl" / "skill-usage.jsonl")

    def test_installed_skills_come_from_claude_install_paths(self) -> None:
        bundle = self.tmp / "cache"
        write(bundle, "skills/s/SKILL.md", "x")
        record = {"plugins": {f"p@{MARKET}": [{"version": "1", "installPath": str(bundle)}]}}
        write(self.tmp, "home/.claude/plugins/installed_plugins.json", json.dumps(record))
        self.assertEqual(doctor.installed_skills(self.tmp / "home", MARKET), {"p": ["s"]})
