"""The secret-write guard: env files and published token formats, never placeholders.

Every credential-shaped value here is assembled at run time, so this file holds
none that a scanner (or the guard itself) would match.
"""

from __future__ import annotations

import json
import unittest

from tests.hook_support import load, run

guard = load("baseline", "secret-write-guard.py")
SCRIPT = "secret-write-guard.py"

ALNUM = "aB3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zC"  # 32 varied characters


def body(length: int, alphabet: str = ALNUM) -> str:
    return (alphabet * (length // len(alphabet) + 1))[:length]


PRIVATE_KEY = (
    "-----BEGIN " + "RSA PRIVATE KEY-----\n" + body(64) + "\n-----END RSA PRIVATE KEY-----"
)
REAL = {
    "private key": PRIVATE_KEY,
    "openssh key": "-----BEGIN " + "OPENSSH PRIVATE KEY-----\n" + body(70),
    "encrypted pem": "-----BEGIN " + "RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\n"
    "DEK-Info: AES-128-CBC,00FF\n\n" + body(64),
    "github": "token = gh" + "p_" + body(36),
    "github fine-grained": "gith" + "ub_pat_" + body(22) + "_" + body(59),
    "aws": "AKI" + "A" + body(16, "QWERTYUIOP2345"),
    "slack": "xox" + "b-1234567890-1234567890-" + body(24),
    "anthropic": "sk-" + "ant-api03-" + body(90),
    "openai": "sk-" + "proj-" + body(48),
    "stripe": "sk_" + "live_" + body(24),
    "gitlab": "glp" + "at-" + body(20),
    "npm": "np" + "m_" + body(36),
}
SAFE = {
    "aws documented example": "AKI" + "AIOSFODNN7EXAMPLE",
    "placeholder": "gh" + "p_" + "x" * 36,
    "header only, in documentation": "A key starts with `-----BEGIN " + "PRIVATE KEY-----`.",
    "too short": "gh" + "p_" + body(20),
    "variable reference": "GITHUB_TOKEN=${GITHUB_TOKEN}",
    "prose": "Set sk-proj keys through the environment.",
}


def write(path: str, content: str) -> dict:
    return {"file_path": path, "content": content}


class RulesTest(unittest.TestCase):
    def test_blocks_env_files(self) -> None:
        for path in (".env", "/srv/app/.env", "app/.env.local", ".env.production", "C:\\x\\.env"):
            with self.subTest(path=path):
                self.assertIsNotNone(guard.check(write(path, "A=1")))

    def test_passes_env_templates_and_lookalikes(self) -> None:
        for path in (
            ".env.example",
            ".env.sample",
            ".env.Template",
            "env.py",
            ".envrc",
            "my.env.md",
        ):
            with self.subTest(path=path):
                self.assertIsNone(guard.check(write(path, "A=1")))

    def test_blocks_each_credential_format(self) -> None:
        for label, value in REAL.items():
            with self.subTest(label=label):
                self.assertIsNotNone(guard.check(write("config.py", f"x = '{value}'")))

    def test_passes_placeholders_and_prose(self) -> None:
        for label, value in SAFE.items():
            with self.subTest(label=label):
                self.assertIsNone(guard.check(write("README.md", value)))

    def test_reads_edit_shapes(self) -> None:
        secret = REAL["github"]
        self.assertIsNotNone(
            guard.check({"file_path": "a.py", "old_string": "x", "new_string": secret})
        )
        self.assertIsNotNone(guard.check({"file_path": "a.py", "edits": [{"new_string": secret}]}))
        self.assertIsNotNone(guard.check({"path": "a.py", "file_text": secret}))  # Copilot create

    def test_removing_a_secret_passes(self) -> None:
        secret = REAL["github"]
        self.assertIsNone(
            guard.check({"file_path": "a.py", "old_string": secret, "new_string": ""})
        )
        patch = (
            f"*** Begin Patch\n*** Update File: a.py\n@@\n-{secret}\n"
            "+token = os.environ['T']\n*** End Patch"
        )
        self.assertIsNone(guard.check({"command": ["apply_patch", patch]}))

    def test_reads_codex_patches(self) -> None:
        added = f"*** Begin Patch\n*** Add File: a.py\n+{REAL['aws']}\n*** End Patch"
        self.assertIsNotNone(guard.check({"command": ["apply_patch", added]}))
        env = "*** Begin Patch\n*** Add File: .env\n+A=1\n*** End Patch"
        self.assertIsNotNone(guard.check({"input": env}))


class EnvRemovalTest(unittest.TestCase):
    """Taking a line out of `.env` is the remediation, so only additions are refused."""

    ENV = "API_KEY=abc\nDEBUG=1\n"

    def test_removal_only_edits_pass(self) -> None:
        for args in (
            {"file_path": ".env", "old_string": "API_KEY=abc\n", "new_string": ""},
            {"file_path": ".env", "old_string": self.ENV, "new_string": "DEBUG=1\n"},
            {"file_path": ".env", "edits": [{"old_string": "API_KEY=abc", "new_string": ""}]},
            {"path": ".env", "old_str": "API_KEY=abc", "new_str": ""},  # Copilot edit
            {"file_path": ".env", "content": ""},
        ):
            with self.subTest(args=args):
                self.assertIsNone(guard.check(args))

    def test_removal_only_patches_pass(self) -> None:
        for patch in (
            "*** Begin Patch\n*** Update File: .env\n@@\n-API_KEY=abc\n DEBUG=1\n*** End Patch",
            "*** Begin Patch\n*** Delete File: .env\n*** End Patch",
        ):
            with self.subTest(patch=patch):
                self.assertIsNone(guard.check({"command": ["apply_patch", patch]}))

    def test_additions_are_refused(self) -> None:
        for args in (
            {"file_path": ".env", "old_string": "API_KEY=abc", "new_string": "API_KEY=xyz"},
            {"file_path": ".env", "old_string": "", "new_string": "TOKEN=1"},
            {"file_path": ".env", "content": "A=1"},
            {
                "command": [
                    "apply_patch",
                    "*** Begin Patch\n*** Update File: .env\n@@\n+A=1\n*** End Patch",
                ]
            },
        ):
            with self.subTest(args=args):
                self.assertIsNotNone(guard.check(args))

    def test_a_patch_adding_elsewhere_does_not_count_against_env(self) -> None:
        patch = (
            "*** Begin Patch\n*** Update File: .env\n@@\n-A=1\n"
            "*** Update File: app.py\n@@\n+x = 1\n*** End Patch"
        )
        self.assertIsNone(guard.check({"command": ["apply_patch", patch]}))


class RemediationTest(unittest.TestCase):
    """Each denial names a way forward, and that way forward passes."""

    def test_each_denial_and_its_remediation(self) -> None:
        secret = REAL["github"]
        pairs = [
            (write(".env", "A=1"), ".env.example", write(".env.example", "A=changeme")),
            (
                write("config.py", f"TOKEN = '{secret}'"),
                "environment variable",
                write("config.py", "TOKEN = os.environ['GITHUB_TOKEN']"),
            ),
        ]
        for blocked, named, remedy in pairs:
            with self.subTest(named=named):
                reason = guard.check(blocked)
                self.assertIsNotNone(reason)
                self.assertIn(named, reason or "")
                self.assertIsNone(guard.check(remedy))

    def test_editing_beside_an_existing_secret_passes(self) -> None:
        secret = REAL["github"]
        args = {
            "file_path": "config.py",
            "old_string": f"TOKEN = '{secret}'\nDEBUG = False",
            "new_string": f"TOKEN = '{secret}'\nDEBUG = True",
        }
        self.assertIsNone(guard.check(args))


class ContractTest(unittest.TestCase):
    def test_claude_payload_is_denied_without_echoing_the_value(self) -> None:
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": write("a.py", REAL["npm"]),
        }
        done = run("baseline", SCRIPT, payload)
        self.assertEqual(done.returncode, 2)
        self.assertIn("npm token", done.stderr)
        self.assertNotIn(REAL["npm"], done.stdout + done.stderr)
        self.assertEqual(
            json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "deny"
        )

    def test_copilot_payload_is_denied_in_its_dialect(self) -> None:
        payload = {
            "toolName": "create",
            "toolArgs": json.dumps({"path": ".env", "file_text": "A=1"}),
        }
        done = run("baseline", SCRIPT, payload)
        self.assertEqual(done.returncode, 2)
        self.assertEqual(json.loads(done.stdout)["permissionDecision"], "deny")

    def test_passes_silently(self) -> None:
        for payload in (
            {"tool_name": "Write", "tool_input": write("a.py", "print(1)")},
            {"tool_name": "Bash", "tool_input": {"command": f"echo {REAL['npm']}"}},
            "",
        ):
            with self.subTest(payload=payload):
                done = run("baseline", SCRIPT, payload)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_switch_off(self) -> None:
        payload = {"tool_name": "Write", "tool_input": write(".env", "A=1")}
        done = run("baseline", SCRIPT, payload, env={"LLMCTL_HOOKS_OFF": "secret-write-guard"})
        self.assertEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
