"""Subscription-only, one-turn Codex CLI adapter for Phase 1."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


class CodexError(RuntimeError):
    """Contains only allowlisted diagnostic labels, never raw CLI output."""


class CodexAdapter:
    def __init__(self, executable="codex", timeout=90):
        self.executable = executable
        self.timeout = timeout

    def _run(self, args, cwd, prompt=None, timeout=15):
        keys = ("PATH", "HOME", "CODEX_HOME", "TMPDIR", "TEMP", "TMP", "USERPROFILE",
                "APPDATA", "LOCALAPPDATA", "SYSTEMROOT", "LANG", "LC_ALL")
        env = {key: os.environ[key] for key in keys if key in os.environ}
        try:
            return subprocess.run(
                [self.executable, *args], cwd=cwd, env=env, input=prompt,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace", timeout=timeout, check=False,
            )
        except FileNotFoundError:
            raise CodexError("codex_cli_missing") from None
        except subprocess.TimeoutExpired:
            raise CodexError("codex_cli_timeout") from None

    def inspect(self, cwd):
        version = self._run(["--version"], cwd)
        auth = self._run(["login", "status"], cwd)
        # login status writes to stderr in some CLI builds.
        lines = (auth.stdout + "\n" + auth.stderr).splitlines()
        if auth.returncode or "Logged in using ChatGPT" not in lines:
            raise CodexError("chatgpt_subscription_login_required")
        return {"cli": version.stdout.strip(), "auth": "Logged in using ChatGPT"}

    def generate(self, prompt, schema):
        """Return a JSON object, usage counters and provenance for a fixed schema."""
        with tempfile.TemporaryDirectory(prefix="arl-codex-") as tmp:
            cwd = Path(tmp)
            info = self.inspect(cwd)
            schema_path = cwd / "schema.json"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")
            args = [
                "-a", "never", "exec", "--ignore-user-config", "--ignore-rules",
                "--ephemeral", "--skip-git-repo-check", "-s", "read-only",
                "-c", 'model_provider="openai"', "-c", 'forced_login_method="chatgpt"',
                "-c", 'web_search="disabled"', "-c", 'model_reasoning_effort="low"',
                "--disable", "apps", "--disable", "plugins", "--disable", "hooks",
                "--disable", "shell_tool", "--disable", "multi_agent", "--json",
                "--output-schema", str(schema_path), "-",
            ]
            result = self._run(args, cwd, prompt, self.timeout)
            if result.returncode:
                errors = (result.stderr + result.stdout).lower()
                patterns = [("quota", "quota"), ("usage limit", "quota"),
                            ("stream disconnected", "transport"), ("dns", "transport"),
                            ("failed to connect", "transport"),
                            ("operation not permitted", "access_denied"),
                            ("unknown feature", "unsupported_cli"),
                            ("unexpected argument", "unsupported_cli")]
                reason = next((label for token, label in patterns if token in errors), "cli_error")
                raise CodexError(f"{reason} (exit {result.returncode})")

            message = None
            counts = None
            try:
                for line in result.stdout.splitlines():
                    event = json.loads(line)
                    if event.get("type") == "turn.completed":
                        usage = event.get("usage") or {}
                        counts = {key: usage[key] for key in
                                  ("input_tokens", "cached_input_tokens", "output_tokens")
                                  if type(usage.get(key)) is int}
                    item = event.get("item", {})
                    if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                        message = item.get("text")
                if counts is None or not message:
                    raise CodexError("incomplete_cli_response")
                output = json.loads(message)
            except (TypeError, ValueError, AttributeError):
                raise CodexError("invalid_cli_response") from None
            if not isinstance(output, dict):
                raise CodexError("expected_json_object")
            return {**info, "usage": counts, "output": output}
