"""The generated Pi extension: what the pack writes, what it refuses, and how it behaves.

The goldens pin the generated text. The behaviour tests load a generated
extension under Node against a stand-in for Pi's ExtensionAPI
(pi_extension_harness.mjs) and fire Pi's events at it, so the hook contract is
checked by running real hook commands rather than by reading the template.
They skip where no Node able to strip TypeScript types (22.18+) is installed.
Regenerate the goldens with LLMCTL_UPDATE_GOLDEN=1.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from llmctl.bundle import always_on
from llmctl.core.errors import LayoutError
from llmctl.harness import pi as harness_pi
from llmctl.pack import marketplace as pack_marketplace_tree

from .support import ROOT, write

GOLDEN = Path(__file__).parent / "golden"
ALWAYS_ON_SCRIPT = ROOT / "packages/baseline/.apm/hooks/scripts/always-on-instructions.py"
BUNDLE = "llmctl-demo"
PY = sys.executable

# Prints its stdin payload to a file beside it, then answers as `HOOK_ANSWER` says.
HOOK_SCRIPT = """\
import json, os, sys
payload = json.load(sys.stdin)
with open(os.path.join(os.path.dirname(__file__), "payload-" + sys.argv[1] + ".json"), "w") as f:
    json.dump(payload, f)
answer = json.loads(sys.argv[2])
sys.stderr.write(answer.get("stderr", ""))
sys.stdout.write(answer.get("stdout", ""))
sys.exit(answer.get("exit", 0))
"""


def hook(name: str, answer: dict[str, Any], **extra: Any) -> dict[str, Any]:
    """A command hook running HOOK_SCRIPT from the bundle, answering with `answer`."""
    quoted = json.dumps(json.dumps(answer))
    command = f'"{PY}" "${{CLAUDE_PLUGIN_ROOT}}/hooks/answer.py" {name} {quoted}'
    return {"type": "command", "command": command, "timeout": 10, **extra}


def make_bundle(
    plugins: Path,
    *,
    name: str = "llmctl-demo",
    servers: dict | None = None,
    hooks: dict | None = None,
    instructions: dict[str, str] | None = None,
) -> Path:
    """A bundle as the packer leaves it, holding only what the extension reads."""
    out = plugins / name
    manifest: dict[str, Any] = {"name": name, "version": "2026.12.1"}
    if hooks is not None:
        manifest["hooks"] = "./hooks.json"
        write(out, "hooks.json", json.dumps({"hooks": hooks}))
        write(out, "hooks/answer.py", HOOK_SCRIPT)
    write(out, ".claude-plugin/plugin.json", json.dumps(manifest))
    if servers is not None:
        write(out, ".mcp.json", json.dumps({"mcpServers": servers}))
    for filename, text in (instructions or {}).items():
        write(out, f"instructions/{filename}", text)
    return out


DEMO_SERVERS = {
    "context7": {"type": "http", "url": "https://mcp.context7.com/mcp"},
    "github": {"type": "stdio", "command": "gh", "args": ["mcp"]},
    "microsoft.docs.mcp": {"type": "http", "url": "https://learn.microsoft.com/api/mcp"},
    "legacy": {"type": "sse", "url": "https://example.com/sse"},
}
DEMO_HOOKS = {
    "SessionStart": [{"hooks": [{"type": "command", "command": "echo hi", "timeout": 5}]}],
    "PreToolUse": [
        {
            "matcher": "Bash",
            "hooks": [{"type": "command", "command": "guard", "onFailure": "block"}],
        }
    ],
    "PostToolUse": [
        {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "fmt", "timeout": 15}]}
    ],
    "UserPromptExpansion": [
        {"hooks": [{"type": "command", "command": "usage", "x-llmctl-skip": {"pi": "Claude only"}}]}
    ],
}
DEMO_INSTRUCTIONS = {
    "style.instructions.md": "---\ndescription: x\n---\n\nBe brief.\n",
    "python.instructions.md": "---\napplyTo: '**/*.py'\n---\n\nType everything.\n",
}


class GoldenTest(unittest.TestCase):
    """The extension and package.json as generated, byte for byte."""

    def setUp(self) -> None:
        self.marketplace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        make_bundle(
            self.marketplace / "plugins",
            servers=DEMO_SERVERS,
            hooks=DEMO_HOOKS,
            instructions=DEMO_INSTRUCTIONS,
        )
        make_bundle(self.marketplace / "plugins", name="llmctl-empty")
        self.logged: list[str] = []
        bundles = [BUNDLE, "llmctl-empty"]
        self.paths = harness_pi.write_pi_extensions(
            self.marketplace,
            bundles,
            instructions={
                b: always_on.always_on_text(self.marketplace / "plugins" / b) for b in bundles
            },
            log=self.logged.append,
        )
        harness_pi.write_pi_package(
            self.marketplace,
            {"description": "Demo.", "license": "MIT"},
            name="demo-marketplace",
            versions={"llmctl-demo": "2026.12.1", "llmctl-empty": "2026.12.1"},
            extensions=self.paths,
        )

    def assert_golden(self, generated: Path, golden: Path) -> None:
        text = generated.read_text(encoding="utf-8")
        if os.environ.get("LLMCTL_UPDATE_GOLDEN"):
            golden.parent.mkdir(parents=True, exist_ok=True)
            golden.write_text(text, encoding="utf-8")
        self.assertEqual(text, golden.read_text(encoding="utf-8"))

    def test_the_extension_is_the_template_with_the_bundle_written_in(self) -> None:
        self.assert_golden(
            self.marketplace / "pi/extensions/llmctl-demo.ts", GOLDEN / "pi-extension.ts"
        )

    def test_package_json_lists_each_extension(self) -> None:
        self.assert_golden(self.marketplace / "package.json", GOLDEN / "pi-package.json")

    def test_a_bundle_with_nothing_for_pi_gets_no_extension(self) -> None:
        self.assertEqual(self.paths, ["pi/extensions/llmctl-demo.ts"])

    def test_each_registered_server_names_its_source(self) -> None:
        text = (self.marketplace / "pi/extensions/llmctl-demo.ts").read_text(encoding="utf-8")
        self.assertIn('"microsoft_docs_mcp": "microsoft.docs.mcp"', text)
        self.assertIn('"context7": "context7"', text)

    def test_renames_and_skips_are_logged(self) -> None:
        joined = "\n".join(self.logged)
        self.assertIn("microsoft.docs.mcp registered as microsoft_docs_mcp", joined)
        self.assertIn("legacy uses SSE", joined)
        self.assertIn("UserPromptExpansion hook `usage` left out: Claude only", joined)

    def test_a_repack_with_nothing_for_pi_removes_the_directory(self) -> None:
        paths = harness_pi.write_pi_extensions(
            self.marketplace, ["llmctl-empty"], instructions={}, log=self.logged.append
        )
        self.assertEqual(paths, [])
        self.assertFalse((self.marketplace / harness_pi.EXTENSIONS_DIR).exists())

    def test_sync_keeps_the_extensions(self) -> None:
        removed = pack_marketplace_tree.sync(self.marketplace, {BUNDLE, "llmctl-empty"})
        self.assertEqual(removed, [])


class HookTranslationTest(unittest.TestCase):
    """Which hooks reach Pi, and which stop the pack."""

    def translate(self, event: str, group: dict) -> dict:
        hooks, _ = harness_pi.pi_hooks({"hooks": {event: [group]}}, bundle="b", log=lambda _: None)
        return hooks

    def refused(self, event: str, group: dict, message: str) -> None:
        with self.assertRaisesRegex(LayoutError, message):
            self.translate(event, group)

    def test_a_command_hook_keeps_its_contract(self) -> None:
        group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "g", "args": ["x"]}]}
        hooks = self.translate("PreToolUse", group)
        self.assertEqual(
            hooks["PreToolUse"],
            [
                {
                    "matcher": "Bash",
                    "command": "g",
                    "args": ["x"],
                    "timeout": 600,
                    "onFailure": "continue",
                }
            ],
        )

    def test_an_event_pi_cannot_run_stops_the_pack(self) -> None:
        self.refused("Stop", {"hooks": [{"type": "command", "command": "x"}]}, "no Pi event")

    def test_a_hook_that_is_not_a_command_stops_the_pack(self) -> None:
        self.refused("PreToolUse", {"hooks": [{"type": "prompt", "prompt": "?"}]}, "no Pi equiv")

    def test_a_condition_pi_cannot_evaluate_stops_the_pack(self) -> None:
        group = {"hooks": [{"type": "command", "command": "x", "if": "Bash(git push:*)"}]}
        self.refused("PreToolUse", group, "sets if")

    def test_an_async_hook_stops_the_pack(self) -> None:
        group = {"hooks": [{"type": "command", "command": "x", "async": True}]}
        self.refused("PostToolUse", group, "sets async")

    def test_a_session_source_pi_cannot_tell_apart_stops_the_pack(self) -> None:
        group = {"matcher": "startup|later", "hooks": [{"type": "command", "command": "x"}]}
        self.refused("SessionStart", group, "names no source")

    def test_a_bad_regex_stops_the_pack(self) -> None:
        group = {"matcher": "Edit(", "hooks": [{"type": "command", "command": "x"}]}
        self.refused("PostToolUse", group, "not a regex")

    def test_an_unknown_failure_mode_stops_the_pack(self) -> None:
        group = {"hooks": [{"type": "command", "command": "x", "onFailure": "retry"}]}
        self.refused("PreToolUse", group, "onFailure")

    def test_a_hook_declared_not_for_pi_is_left_out_with_its_reason(self) -> None:
        skip = {harness_pi.SKIP_KEY: {"pi": "Pi has no Skill tool", "copilot": "later"}}
        claude_only = {"type": "command", "command": "usage", "async": True, **skip}
        runs = {"type": "command", "command": "fmt"}
        logged: list[str] = []
        hooks, skipped = harness_pi.pi_hooks(
            {
                "hooks": {
                    "PostToolUse": [{"matcher": "Skill", "hooks": [claude_only, runs]}],
                    "UserPromptExpansion": [{"hooks": [{**claude_only, "async": False}]}],
                }
            },
            bundle="b",
            log=logged.append,
        )
        self.assertEqual([hook["command"] for hook in hooks["PostToolUse"]], ["fmt"])
        self.assertEqual(
            skipped,
            [
                {"event": "PostToolUse", "command": "usage", "reason": "Pi has no Skill tool"},
                {
                    "event": "UserPromptExpansion",
                    "command": "usage",
                    "reason": "Pi has no Skill tool",
                },
            ],
        )
        self.assertIn(
            "       pi: b: PostToolUse hook `usage` left out: Pi has no Skill tool", logged
        )

    def test_an_untranslatable_hook_without_the_declaration_names_it(self) -> None:
        group = {"hooks": [{"type": "command", "command": "x"}]}
        self.refused("UserPromptExpansion", group, "x-llmctl-skip")

    def test_a_declaration_for_another_harness_does_not_skip_pi(self) -> None:
        group = {
            "hooks": [{"type": "command", "command": "x", harness_pi.SKIP_KEY: {"codex": "no"}}]
        }
        self.refused("Stop", group, "no Pi event")

    def test_a_skip_without_a_reason_stops_the_pack(self) -> None:
        for declared in ({"pi": ""}, {"pi": True}, ["pi"]):
            group = {"hooks": [{"type": "command", "command": "x", harness_pi.SKIP_KEY: declared}]}
            self.refused("PreToolUse", group, "map a harness to a reason")


class McpTranslationTest(unittest.TestCase):
    def test_a_command_value_pi_would_run_stops_the_pack(self) -> None:
        servers = {"s": {"type": "http", "url": "https://x", "headers": {"A": "!cat key"}}}
        with self.assertRaisesRegex(LayoutError, "run as a command"):
            harness_pi.pi_mcp_servers(servers, bundle="b", log=lambda _: None)

    def test_secret_references_pass_through_for_pi_to_expand(self) -> None:
        servers = {"s": {"type": "http", "url": "https://x", "headers": {"A": "Bearer ${TOKEN}"}}}
        registered, _, _ = harness_pi.pi_mcp_servers(servers, bundle="b", log=lambda _: None)
        self.assertEqual(registered["s"]["headers"], {"A": "Bearer ${TOKEN}"})

    def test_one_server_in_two_bundles_stops_the_pack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marketplace = Path(tmp)
            make_bundle(marketplace / "plugins", name="llmctl-a", servers={"my-docs": {"url": "u"}})
            make_bundle(marketplace / "plugins", name="llmctl-b", servers={"my_docs": {"url": "u"}})
            with self.assertRaisesRegex(LayoutError, "same server"):
                harness_pi.write_pi_extensions(
                    marketplace,
                    ["llmctl-a", "llmctl-b"],
                    instructions={},
                    log=lambda _: None,
                )
            self.assertFalse((marketplace / harness_pi.EXTENSIONS_DIR).exists())


# Empty where no Node can run the generated TypeScript; those tests skip.
NODE: list[str] = harness_pi.node_command() or []


@unittest.skipUnless(NODE, "needs Node 22.6 or later")
class BehaviourTest(unittest.TestCase):
    """The generated extension, loaded and driven through Pi's events."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marketplace = self.root / "marketplace"
        self.cwd = self.root / "project"
        self.cwd.mkdir()

    def drive(
        self,
        steps: list[dict],
        *,
        hooks: dict | None = None,
        instructions: dict[str, str] | None = None,
        confirm: bool = False,
        aborted: bool = False,
    ) -> dict:
        bundle = make_bundle(
            self.marketplace / "plugins", hooks=hooks or {}, instructions=instructions
        )
        self.bundle = bundle
        harness_pi.write_pi_extensions(
            self.marketplace,
            [bundle.name],
            instructions={bundle.name: always_on.always_on_text(bundle)},
            log=lambda _: None,
        )
        return harness_pi.drive_extension(
            NODE,
            self.marketplace / "pi/extensions/llmctl-demo.ts",
            {"cwd": str(self.cwd), "confirm": confirm, "aborted": aborted, "steps": steps},
            self.root,
        )

    def payload(self, name: str) -> dict:
        return json.loads((self.bundle / "hooks" / f"payload-{name}.json").read_text())

    @staticmethod
    def call(tool: str, payload: dict, call_id: str = "c1") -> dict:
        return {
            "event": "tool_call",
            "payload": {"toolName": tool, "toolCallId": call_id, "input": payload},
        }

    @staticmethod
    def result(tool: str, payload: dict, *, error: bool = False, call_id: str = "c1") -> dict:
        return {
            "event": "tool_result",
            "payload": {
                "toolName": tool,
                "toolCallId": call_id,
                "input": payload,
                "content": [{"type": "text", "text": "done"}],
                "isError": error,
            },
        }

    def pre(self, answer: dict, matcher: str = "Bash", **extra: Any) -> dict:
        return {"PreToolUse": [{"matcher": matcher, "hooks": [hook("pre", answer, **extra)]}]}

    def test_exit_2_blocks_the_call_with_stderr_as_the_reason(self) -> None:
        out = self.drive(
            [self.call("bash", {"command": "rm -rf /"})],
            hooks=self.pre({"exit": 2, "stderr": "destructive"}),
        )
        self.assertEqual(out["results"], [{"block": True, "reason": "destructive"}])
        sent = self.payload("pre")
        self.assertEqual(sent["hook_event_name"], "PreToolUse")
        self.assertEqual(sent["tool_name"], "Bash")
        self.assertEqual(sent["tool_input"], {"command": "rm -rf /"})
        self.assertEqual(sent["cwd"], str(self.cwd))

    def test_a_json_deny_blocks_the_call(self) -> None:
        deny = {
            "hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "no"}
        }
        out = self.drive(
            [self.call("bash", {"command": "x"})], hooks=self.pre({"stdout": json.dumps(deny)})
        )
        self.assertEqual(out["results"], [{"block": True, "reason": "no"}])

    def test_a_tool_the_matcher_does_not_name_runs_no_hook(self) -> None:
        out = self.drive([self.call("read", {"path": "a"})], hooks=self.pre({"exit": 2}))
        self.assertEqual(out["results"], [None])

    def test_a_failing_hook_fails_open_unless_it_says_block(self) -> None:
        failing = {"exit": 1, "stderr": "crashed"}
        out = self.drive([self.call("bash", {"command": "x"})], hooks=self.pre(failing))
        self.assertEqual(out["results"], [None])
        self.assertIn("crashed", out["notifications"][0]["message"])
        out = self.drive(
            [self.call("bash", {"command": "x"})], hooks=self.pre(failing, onFailure="block")
        )
        self.assertTrue(out["results"][0]["block"])

    def test_ask_blocks_unless_the_user_allows_it(self) -> None:
        ask = json.dumps({"hookSpecificOutput": {"permissionDecision": "ask"}})
        steps = [self.call("bash", {"command": "x"})]
        self.assertTrue(self.drive(steps, hooks=self.pre({"stdout": ask}))["results"][0]["block"])
        out = self.drive(steps, hooks=self.pre({"stdout": ask}), confirm=True)
        self.assertEqual(out["results"], [None])

    def test_a_rewritten_input_is_refused_rather_than_guessed(self) -> None:
        rewrite = {"hookSpecificOutput": {"permissionDecision": "allow", "updatedInput": {}}}
        out = self.drive(
            [self.call("bash", {"command": "x"})], hooks=self.pre({"stdout": json.dumps(rewrite)})
        )
        self.assertIn("rewrites the tool input", out["results"][0]["reason"])

    def test_edits_reach_the_hook_as_claude_code_names_them(self) -> None:
        edit = {"path": "a.md", "edits": [{"oldText": "a", "newText": "b"}]}
        out = self.drive(
            [self.call("edit", edit)], hooks=self.pre({"exit": 0}, matcher="Edit|Write")
        )
        self.assertEqual(out["results"], [None])
        sent = self.payload("pre")
        self.assertEqual(sent["tool_name"], "Edit")
        self.assertEqual(
            sent["tool_input"],
            {
                "file_path": str(self.cwd / "a.md"),
                "old_string": "a",
                "new_string": "b",
                "replace_all": False,
            },
        )

    def test_an_exact_matcher_does_not_match_a_longer_name(self) -> None:
        two = {"path": "a", "edits": [{"oldText": "a", "newText": "b"}] * 2}
        out = self.drive([self.call("edit", two)], hooks=self.pre({"exit": 2}, matcher="Edit"))
        self.assertEqual(out["results"], [None])
        out = self.drive([self.call("edit", two)], hooks=self.pre({"exit": 2}, matcher="Multi.*"))
        self.assertTrue(out["results"][0]["block"])

    def test_pre_tool_context_reaches_the_tool_result(self) -> None:
        context = {"hookSpecificOutput": {"additionalContext": "note this"}}
        out = self.drive(
            [self.call("bash", {"command": "x"}), self.result("bash", {"command": "x"})],
            hooks=self.pre({"stdout": json.dumps(context)}),
        )
        self.assertEqual(out["results"][1]["content"][-1], {"type": "text", "text": "note this"})

    def post(self, answer: dict) -> dict:
        return {"PostToolUse": [{"matcher": "Edit|Write", "hooks": [hook("post", answer)]}]}

    def test_a_post_tool_block_is_feedback_added_to_the_result(self) -> None:
        block = json.dumps({"decision": "block", "reason": "bad frontmatter"})
        write_call = {"path": "a.md", "content": "x"}
        out = self.drive([self.result("write", write_call)], hooks=self.post({"stdout": block}))
        self.assertEqual(
            out["results"][0]["content"],
            [{"type": "text", "text": "done"}, {"type": "text", "text": "bad frontmatter"}],
        )
        sent = self.payload("post")
        self.assertEqual(sent["tool_input"]["file_path"], str(self.cwd / "a.md"))
        self.assertEqual(sent["tool_response"]["content"], [{"type": "text", "text": "done"}])

    def test_post_tool_exit_2_is_feedback_too(self) -> None:
        out = self.drive(
            [self.result("write", {"path": "a", "content": ""})],
            hooks=self.post({"exit": 2, "stderr": "reformatted"}),
        )
        self.assertEqual(out["results"][0]["content"][-1]["text"], "reformatted")

    def test_a_failed_call_runs_no_post_tool_hook(self) -> None:
        out = self.drive(
            [self.result("write", {"path": "a", "content": ""}, error=True)],
            hooks=self.post({"exit": 2, "stderr": "x"}),
        )
        self.assertEqual(out["results"], [None])
        self.assertFalse((self.bundle / "hooks/payload-post.json").exists())

    def test_continue_false_ends_the_run_after_the_tool(self) -> None:
        stop = json.dumps({"continue": False, "stopReason": "enough"})
        out = self.drive(
            [self.result("write", {"path": "a", "content": ""})], hooks=self.post({"stdout": stop})
        )
        self.assertTrue(out["aborted"])

    def test_instructions_and_session_context_land_in_the_system_prompt(self) -> None:
        hooks = {"SessionStart": [{"matcher": "startup", "hooks": [hook("s", {"stdout": "ctx"})]}]}
        out = self.drive(
            [
                {"event": "session_start", "payload": {"reason": "startup"}},
                {"event": "before_agent_start", "payload": {}},
                {"event": "before_agent_start", "payload": {}},
            ],
            hooks=hooks,
            instructions=DEMO_INSTRUCTIONS,
        )
        expected = {"llmctl-demo-instructions": "Be brief.", "llmctl-demo-session-context": "ctx"}
        # Set again on every run, never appended: a resumed session sees it once.
        self.assertEqual(out["results"][1:], [expected, expected])
        self.assertEqual(self.payload("s")["source"], "startup")

    def test_a_resumed_session_does_not_run_a_startup_hook(self) -> None:
        hooks = {"SessionStart": [{"matcher": "startup", "hooks": [hook("s", {"stdout": "ctx"})]}]}
        out = self.drive(
            [
                {"event": "session_start", "payload": {"reason": "resume"}},
                {"event": "before_agent_start", "payload": {}},
            ],
            hooks=hooks,
        )
        self.assertEqual(out["results"][1], {})

    def test_the_always_on_hook_adds_no_second_copy_of_the_bodies(self) -> None:
        command = (
            f'"{PY}" "${{CLAUDE_PLUGIN_ROOT}}/hooks/scripts/always-on.py" '
            '"${CLAUDE_PLUGIN_ROOT}/instructions/style.instructions.md"'
        )
        hooks = {"SessionStart": [{"hooks": [{"type": "command", "command": command}]}]}
        bundle = self.marketplace / "plugins" / BUNDLE
        write(bundle, "hooks/scripts/always-on.py", ALWAYS_ON_SCRIPT.read_text(encoding="utf-8"))
        out = self.drive(
            [
                {"event": "session_start", "payload": {"reason": "startup"}},
                {"event": "before_agent_start", "payload": {}},
            ],
            hooks=hooks,
            instructions=DEMO_INSTRUCTIONS,
        )
        self.assertEqual(out["results"][1], {"llmctl-demo-instructions": "Be brief."})
        self.assertEqual(out["notifications"], [])

    def test_compact_context_does_not_reach_the_next_session(self) -> None:
        hooks = {"SessionStart": [{"matcher": "compact", "hooks": [hook("c", {"stdout": "old"})]}]}
        out = self.drive(
            [
                {"event": "session_start", "payload": {"reason": "startup"}},
                {"event": "session_compact", "payload": {}},
                {"event": "before_agent_start", "payload": {}},
                {"event": "session_start", "payload": {"reason": "new"}},
                {"event": "before_agent_start", "payload": {}},
            ],
            hooks=hooks,
        )
        self.assertEqual(out["results"][2], {"llmctl-demo-session-context": "old"})
        self.assertEqual(out["results"][4], {})

    def test_a_timeout_returns_at_once_and_stops_the_hooks_children(self) -> None:
        marker = self.root / "survived"
        # The shell's background child holds the pipes open after the shell is killed.
        command = f'(sleep 2; touch "{marker}") & sleep 5'
        hooks = {
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": command,
                            "timeout": 0.2,
                            "onFailure": "block",
                        }
                    ],
                }
            ]
        }
        started = time.monotonic()
        out = self.drive([self.call("bash", {"command": "x"})], hooks=hooks)
        elapsed = time.monotonic() - started
        self.assertTrue(out["results"][0]["block"])
        self.assertLess(elapsed, 1.5)
        time.sleep(2.5)
        self.assertFalse(marker.exists())

    def test_an_already_aborted_call_runs_no_hook(self) -> None:
        marker = self.root / "ran"
        hooks = {
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f'sleep 1; touch "{marker}"',
                            "timeout": 10,
                            "onFailure": "block",
                        }
                    ],
                }
            ]
        }
        started = time.monotonic()
        out = self.drive([self.call("bash", {"command": "x"})], hooks=hooks, aborted=True)
        self.assertLess(time.monotonic() - started, 0.9)
        self.assertTrue(out["results"][0]["block"])
        time.sleep(1.2)
        self.assertFalse(marker.exists())

    def test_servers_register_and_skipped_ones_are_shown(self) -> None:
        make_bundle(self.marketplace / "plugins", servers=DEMO_SERVERS)
        out = self.drive([{"event": "session_start", "payload": {"reason": "startup"}}])
        self.assertEqual(sorted(out["registered"]), ["context7", "github", "microsoft_docs_mcp"])
        self.assertIn("legacy uses SSE", out["notifications"][0]["message"])


BASELINE = ROOT / "packages/baseline/.apm"
SCOPED_WITH_MALFORMED_PATHS = (
    '---\nname: Docs\ndescription: Check links.\napplyTo: "**/*.md"\n'
    "paths: [**/*.md]\n---\nCheck embedded links.\n"
)


def pack_baseline_like_apm(plugins: Path) -> Path:
    """The baseline bundle's instructions and always-on hook, laid out as `apm pack` writes them.

    APM copies `.apm/instructions/` and the hook scripts into the bundle and
    rewrites `${CLAUDE_PLUGIN_ROOT}/.apm/` paths in hooks.json to the bundle
    root. The pack gate runs the same check on a real pack.
    """
    out = plugins / "llmctl-baseline"
    shutil.copytree(BASELINE / "instructions", out / "instructions")
    shutil.copytree(BASELINE / "hooks/scripts", out / "hooks/scripts")
    source = (BASELINE / "hooks/always-on-instructions.hook.json").read_text(encoding="utf-8")
    write(
        out, "hooks.json", source.replace("${CLAUDE_PLUGIN_ROOT}/.apm/", "${CLAUDE_PLUGIN_ROOT}/")
    )
    manifest = {"name": "llmctl-baseline", "version": "2026.12.1", "hooks": "./hooks.json"}
    write(out, ".claude-plugin/plugin.json", json.dumps(manifest))
    return out


@unittest.skipUnless(NODE, "needs Node 22.6 or later")
class BaselineDeliveryTest(unittest.TestCase):
    """Baseline's always-on text in a Pi session: the extension plus the real always-on hook."""

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.marketplace = self.root / "marketplace"
        self.bundle = pack_baseline_like_apm(self.marketplace / "plugins")

    def check(self) -> list[str]:
        harness_pi.write_pi_extensions(
            self.marketplace,
            [self.bundle.name],
            instructions={self.bundle.name: always_on.always_on_text(self.bundle)},
            log=lambda _: None,
        )
        return harness_pi.check_delivery(
            self.marketplace,
            "llmctl-baseline",
            expected=self.expected,
            node=NODE,
            scratch=self.root,
        )

    @property
    def expected(self) -> list[str]:
        return always_on.pi_delivery_expected(self.bundle)

    def test_each_always_on_body_and_index_line_arrives_exactly_once(self) -> None:
        bodies = [t for t in self.expected if not t.startswith("- ")]
        index = [t for t in self.expected if t.startswith("- ")]
        # Code, writing and working style; documentation, meta and troubleshooting.
        self.assertEqual((len(bodies), len(index)), (3, 3))
        self.assertEqual(self.check(), [])

    def set_description(self, value: str) -> None:
        path = self.bundle / "instructions/documentation.instructions.md"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[2] = f"description: {value}"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_a_doubled_apostrophe_in_a_description_arrives_as_the_hook_writes_it(self) -> None:
        self.set_description("'Don''t skip links.'")
        self.assertEqual(self.check(), [])

    def test_escaped_double_quotes_in_a_description_arrive_as_the_hook_writes_them(self) -> None:
        self.set_description(r'"Say \"hi\" to links."')
        self.assertEqual(self.check(), [])

    def test_a_malformed_sibling_field_keeps_a_scoped_body_out_of_both_outputs(self) -> None:
        write(
            self.bundle, "instructions/documentation.instructions.md", SCOPED_WITH_MALFORMED_PATHS
        )
        self.assertEqual(self.check(), [])
        self.assertNotIn("Check embedded links.", always_on.always_on_text(self.bundle))
        extensions = "".join(p.read_text(encoding="utf-8") for p in self.marketplace.rglob("*.ts"))
        self.assertNotIn("Check embedded links.", extensions)

    def test_a_fence_the_rule_refuses_stops_the_pack_before_either_output(self) -> None:
        unread = (
            '---\nname: Docs\ndescription: Check links.\napplyTo: "**/*.md"\n--- \nOnly for docs.\n'
        )
        write(self.bundle, "instructions/documentation.instructions.md", unread)
        named = "documentation.instructions.md: .*whitespace follows the closing"
        with self.assertRaisesRegex(LayoutError, named):
            self.check()
        with self.assertRaisesRegex(LayoutError, named):
            always_on.write_always_on_instructions(self.marketplace, [self.bundle.name])
        self.assertFalse((self.marketplace / always_on.ALWAYS_ON_INSTRUCTIONS).exists())
        self.assertEqual(list(self.marketplace.rglob("*.ts")), [])

    def test_a_hook_that_repeats_a_body_is_caught(self) -> None:
        hooks = json.loads((self.bundle / "hooks.json").read_text(encoding="utf-8"))
        body = self.expected[0]
        echo = {"type": "command", "command": f"{shlex.quote(PY)} -c 'print({body!r})'"}
        hooks["hooks"]["SessionStart"].append({"hooks": [echo]})
        write(self.bundle, "hooks.json", json.dumps(hooks))
        self.assertEqual(len(self.check()), 1)
