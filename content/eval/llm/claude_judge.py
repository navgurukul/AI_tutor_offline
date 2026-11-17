"""DeepEval's judge, answered by Claude Code rather than an API key.

Each judge prompt runs `claude -p` once: signed in with the claude.ai subscription, so the calls
count against the plan's usage limits and nothing is billed. The CLI's `total_cost_usd` is what
the same tokens would cost on the API, not a charge.

Claude Code runs as a plain model here: no tools, no MCP servers, no saved session, its own
neutral system prompt instead of Claude Code's, in an empty folder, and with every Anthropic
key removed from its environment (an API key there would bill the API instead).
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from deepeval.models import DeepEvalBaseLLM

SYSTEM_PROMPT = (
    "You are an impartial evaluator of a school tutor's answers. Follow the evaluation "
    "instructions in the message exactly, judge only what they ask, and reply in the format "
    "they ask for."
)
TIMEOUT_S = 300


def claude_binary() -> str:
    """EVAL_CLAUDE, else `claude` on the PATH, else the newest one the VS Code extension carries."""
    named = os.environ.get("EVAL_CLAUDE") or shutil.which("claude")
    if named:
        return named
    def version(path: Path) -> tuple[int, ...]:
        found = re.search(r"claude-code-(\d+)\.(\d+)\.(\d+)", str(path))
        return tuple(int(part) for part in found.groups()) if found else (0,)

    bundled = sorted(
        Path.home().glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"),
        key=version,
    )
    if bundled:
        return str(bundled[-1])
    raise SystemExit("Claude Code not found: install it, or set EVAL_CLAUDE to its path")


class ClaudeCodeJudge(DeepEvalBaseLLM):
    def __init__(self, model: str = "sonnet") -> None:
        self.binary = claude_binary()
        self.folder = tempfile.mkdtemp(prefix="eval-judge-")
        self.environment = {k: v for k, v in os.environ.items()
                            if not k.startswith("ANTHROPIC_")}
        self.calls = 0
        super().__init__(model)

    def load_model(self) -> "ClaudeCodeJudge":
        return self

    def get_model_name(self) -> str:
        return f"claude-code:{self.name}"

    def generate(self, prompt: str, schema=None):
        """The judge's reply: an instance of `schema` when DeepEval passes one, else the text."""
        command = [self.binary, "-p", "--model", self.name, "--tools", "", "--strict-mcp-config",
                   "--no-session-persistence", "--output-format", "json",
                   "--system-prompt", SYSTEM_PROMPT]
        if schema is not None:
            command += ["--json-schema", json.dumps(schema.model_json_schema())]
        for attempt in (1, 2):
            done = subprocess.run(command, input=prompt, capture_output=True, text=True,
                                  cwd=self.folder, env=self.environment, timeout=TIMEOUT_S)
            self.calls += 1
            try:
                reply = json.loads(done.stdout)
            except json.JSONDecodeError:
                reply = {"is_error": True, "result": (done.stderr or done.stdout)[-500:]}
            if not reply.get("is_error"):
                break
            if attempt == 2:
                raise RuntimeError(f"claude -p failed: {reply.get('result') or reply}")
        if schema is not None:
            if reply.get("structured_output") is not None:
                return schema.model_validate(reply["structured_output"])
            return schema.model_validate_json(reply["result"])
        return reply["result"]

    async def a_generate(self, prompt: str, schema=None):
        return self.generate(prompt, schema=schema)
