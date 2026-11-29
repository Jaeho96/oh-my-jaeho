"""pr_merge_hooks.py 시험. 임시 HOME 의 Claude settings.json · Codex hooks.json 에 등록 · 재등록 · 제거하며 다른 훅이 남는지 본다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "pr_merge_hooks.py"
OTHER = {"type": "command", "command": "/usr/bin/python3 \"$HOME/.claude/hooks/other.py\"", "timeout": 5}
MARK = "/.claude/hooks/pr_merge_linear_check.py"


class PrMergeHooksTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / ".codex").mkdir()
        (self.home / ".claude" / "hooks").mkdir(parents=True)
        (self.home / ".claude" / "hooks" / "pr_merge_linear_check.py").write_text("", encoding="utf-8")
        self.codex = self.home / ".codex" / "hooks.json"
        self.claude = self.home / ".claude" / "settings.json"
        self.claude.write_text(json.dumps({"hooks": {"PostToolUse": [{"matcher": "Bash", "hooks": [OTHER]}]}}),
                               encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, *args):
        env = dict(os.environ, HOME=str(self.home))
        return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env=env, timeout=10)

    @staticmethod
    def groups(path):
        return json.loads(path.read_text(encoding="utf-8")).get("hooks", {}).get("PostToolUse", [])

    def test_apply_is_idempotent_and_keeps_others(self):
        self.assertEqual(self.run_tool("--apply").returncode, 0)
        self.assertEqual(self.run_tool("--apply").returncode, 0)
        claude = self.groups(self.claude)
        cmds = [h["command"] for g in claude for h in g["hooks"]]
        self.assertEqual(sum(MARK in c for c in cmds), 1)
        self.assertIn(OTHER["command"], cmds)
        self.assertEqual([g.get("matcher") for g in claude if MARK in g["hooks"][0]["command"]], ["Bash"])
        codex = self.groups(self.codex)
        self.assertEqual(len(codex), 1)
        self.assertNotIn("matcher", codex[0])

    def test_remove(self):
        self.run_tool("--apply")
        self.assertEqual(self.run_tool("--remove", "--apply").returncode, 0)
        cmds = [h["command"] for g in self.groups(self.claude) for h in g["hooks"]]
        self.assertEqual(cmds, [OTHER["command"]])
        self.assertEqual(self.groups(self.codex), [])

    def test_preview_changes_nothing(self):
        before = self.claude.read_text(encoding="utf-8")
        out = self.run_tool()
        self.assertIn("미리보기", out.stdout)
        self.assertEqual(self.claude.read_text(encoding="utf-8"), before)
        self.assertFalse(self.codex.exists())


if __name__ == "__main__":
    unittest.main()
