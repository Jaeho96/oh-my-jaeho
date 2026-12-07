"""korean_style_context.py 시험. 링크로 불러도 레포 지침을 찾고, 길면 자르고, 원본이 없어도 조용히 끝나는지 본다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE / "korean_style_context.py"


def run(path, stdin="", **env):
    full = dict(os.environ, **env)
    p = subprocess.run([sys.executable, str(path)], input=stdin, capture_output=True, text=True, env=full, timeout=10)
    return p.returncode, p.stdout


def rollout(directory, name, originator):
    """세션 시작 때의 rollout. 실제로 이때는 첫 줄(session_meta)만 있다(2026-10-29 확인)."""
    path = Path(directory) / name
    path.write_text(json.dumps({"type": "session_meta", "payload": {"originator": originator}}) + "\n", encoding="utf-8")
    return json.dumps({"hook_event_name": "SessionStart", "source": "startup", "transcript_path": str(path)})


def rule_items():
    """config.toml [rules] items. 시험은 3.11 이상에서 돌아 tomllib 를 쓴다(훅 자체는 3.9 에서도 돈다)."""
    import tomllib
    with open(HERE.parent / "config.toml", "rb") as f:
        return tomllib.load(f)["rules"]["items"]


class KoreanStyleHookTests(unittest.TestCase):
    def test_skips_session_started_by_claude_code(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = run(HOOK, stdin=rollout(d, "review.jsonl", "Claude Code"))
            self.assertEqual((code, out), (0, ""))
            code, out = run(HOOK, stdin=rollout(d, "mine.jsonl", "codex_cli_rs"))
            self.assertIn("# 한국어로 쓰기", out)                       # 사용자가 연 세션에는 넣는다
            code, out = run(HOOK, stdin=json.dumps({"transcript_path": str(Path(d) / "none.jsonl")}))
            self.assertIn("# 한국어로 쓰기", out)                       # rollout 이 없으면 넣는다

    def test_prints_all_rule_files(self):
        code, out = run(HOOK)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("아래는 사용자가 정한 공통 작업 규칙과 한국어 문체 지침이다."))
        for name in rule_items():
            self.assertIn("[rules/%s.md]" % name, out)
        self.assertIn("# 한국어로 쓰기", out)
        self.assertIn("# 토스 테크니컬 라이팅 가이드", out)
        self.assertNotIn("지침이 길어서 여기서 잘랐다", out)        # 기본 한도 안에 다 들어간다

    def test_files_match_config_rules(self):
        sys.path.insert(0, str(HERE))
        import korean_style_context as hook
        self.assertEqual(sorted(n[:-3] for n in hook.FILES), sorted(rule_items()))

    def test_follows_symlink_to_repo(self):
        with tempfile.TemporaryDirectory() as d:
            link = Path(d) / "korean_style_context.py"
            link.symlink_to(HOOK)
            code, out = run(link)
        self.assertEqual(code, 0)
        self.assertIn("# 한국어로 쓰기", out)

    def test_truncates_long_output(self):
        code, out = run(HOOK, KOREAN_STYLE_MAX_BYTES="300")
        self.assertEqual(code, 0)
        self.assertIn("지침이 길어서 여기서 잘랐다", out)
        self.assertLess(len(out.encode("utf-8")), 600)

    def test_missing_rules_prints_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "hooks").mkdir()
            copy = Path(d) / "hooks" / "korean_style_context.py"
            copy.write_text(HOOK.read_text(encoding="utf-8"), encoding="utf-8")
            code, out = run(copy)
        self.assertEqual(code, 0)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
