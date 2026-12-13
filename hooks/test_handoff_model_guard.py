#!/usr/bin/env python3
"""handoff_model_guard.py 시험. python3 -m unittest hooks/test_handoff_model_guard.py

herdr 를 부르지 않는다. HANDOFF_MODEL_GUARD_HERDR 로 가짜 herdr 를 끼운다. 가짜 herdr 는 대상 세션 이름의 파일을 화면으로
돌려주고(없으면 종료 코드 1), 받은 인자를 기록한다. 공유 위키는 HANDOFF_MODEL_GUARD_WIKI 로 임시 폴더를 쓴다.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import handoff_model_guard as h  # noqa: E402

SCRIPT = os.path.join(HERE, "handoff_model_guard.py")
NAME = "20990101T000000-claude-code-handoff-sample-task-0000aaaa.md"

FAKE_HERDR = r'''#!%(py)s
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_HERDR_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
i = args.index("read")
target = args[i + 1]
path = os.path.join(os.environ["FAKE_HERDR_PANES"], target.replace(":", "_") + ".txt")
if not os.path.exists(path):
    sys.stderr.write("pane not found\n")
    sys.exit(1)
sys.stdout.write(open(path, encoding="utf-8").read())
'''

CLAUDE_SCREEN = """  ⎿  작업을 마쳤습니다.
  ┌─ MODEL ──────────────────────────┬─ USAGE ─────────
  │ Opus 5.5 %s                    │ 입력 151k  출력 2
  │ 5HR -                            │ 캐시 1h 유지 59m
  └──────────────────────────────────┴─────────────────
  ⏵⏵ bypass permissions on (shift+tab to cycle)
"""
CODEX_SCREEN = """• 끝났습니다.

›

  GPT-6.3-Astra %s · Context 40%% used · weekly 91%%
"""


def handoff(model="opus", effort="high", extra=""):
    lines = ["---", 'title: "요청: 시험"', 'task_id: "sample-1"']
    if model is not None:
        lines.append('model: "%s"' % model)
    if effort is not None:
        lines.append('effort: "%s"' % effort)
    lines += ['status: "started"', "---", "## 목표", "시험한다.", extra]
    return "\n".join(lines) + "\n"


def prompt(target="w1:p1", name=NAME, prefix="", tail=" --wait --timeout 600000"):
    return '%sherdr agent prompt %s "공유 위키 raw/%s 을 읽고 진행해줘. 끝나면 같은 task_id로 raw/에 completed 기록을 남겨줘."%s' \
        % (prefix, target, name, tail)


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.wiki = os.path.join(self.tmp, "wiki")
        self.panes = os.path.join(self.tmp, "panes")
        os.makedirs(os.path.join(self.wiki, "raw"))
        os.makedirs(os.path.join(self.wiki, "personal", "raw"))
        os.makedirs(self.panes)
        self.log = os.path.join(self.tmp, "herdr.log")
        self.herdr = os.path.join(self.tmp, "herdr")
        with open(self.herdr, "w") as f:
            f.write(FAKE_HERDR % {"py": sys.executable})
        os.chmod(self.herdr, 0o755)
        self.env = dict(os.environ, HANDOFF_MODEL_GUARD_HERDR=self.herdr, HANDOFF_MODEL_GUARD_WIKI=self.wiki,
                        FAKE_HERDR_LOG=self.log, FAKE_HERDR_PANES=self.panes)
        self.patch = mock.patch.dict(os.environ, self.env)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.tmp)

    def write_handoff(self, text, name=NAME, folder="raw"):
        with open(os.path.join(self.wiki, folder, name), "w", encoding="utf-8") as f:
            f.write(text)

    def screen(self, target, text):
        with open(os.path.join(self.panes, target.replace(":", "_") + ".txt"), "w", encoding="utf-8") as f:
            f.write(text)

    def run_hook(self, command, tool="Bash"):
        data = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.tmp,
                "tool_input": {"command": command}}
        r = subprocess.run([sys.executable, SCRIPT], input=json.dumps(data), capture_output=True, text=True,
                           env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        reason = None
        if r.stdout.strip():
            out = json.loads(r.stdout)["hookSpecificOutput"]
            self.assertEqual(out["permissionDecision"], "deny")
            reason = out["permissionDecisionReason"]
        return reason, r.stderr

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]

    # ---------- 요청서와 상태 줄이 맞는가 ----------

    def test_match_passes(self):
        self.write_handoff(handoff("opus", "high"))
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        reason, _ = self.run_hook(prompt())
        self.assertIsNone(reason)
        self.assertEqual(self.calls(), [["pane", "read", "w1:p1", "--lines", "16"]])

    def test_model_differs(self):
        self.write_handoff(handoff("sonnet", "high"))
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        reason, _ = self.run_hook(prompt())
        self.assertIn("Opus 5.5 high", reason)
        self.assertIn("model: sonnet · effort: high", reason)
        self.assertIn("set_model.py w1:p1 sonnet high", reason)

    def test_effort_differs(self):
        self.write_handoff(handoff("opus", "xhigh"))
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        reason, _ = self.run_hook(prompt())
        self.assertIn("Opus 5.5 high", reason)
        self.assertIn("effort: xhigh", reason)
        self.assertIn("set_model.py w1:p1 opus xhigh", reason)

    def test_model_spellings(self):
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        for model in ("opus", "Opus", "claude-opus-5-5", "Opus 5.5"):
            with self.subTest(model=model):
                self.write_handoff(handoff(model, "high"))
                self.assertIsNone(self.run_hook(prompt())[0])

    def test_missing_fields(self):
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        for model, effort, shown in ((None, "high", "model:"), ("opus", None, "effort:"), (None, None, "model: · effort:"),
                                     ("", "high", "model:")):
            with self.subTest(shown=shown):
                self.write_handoff(handoff(model, effort))
                reason, _ = self.run_hook(prompt())
                self.assertIn("frontmatter 에 %s 칸이 없습니다" % shown, reason)
        self.assertEqual(self.calls(), [])      # 칸이 없으면 상태 줄을 읽지 않는다

    def test_no_front_matter(self):
        self.write_handoff("## 목표\n앞머리가 없다.\n")
        reason, _ = self.run_hook(prompt())
        self.assertIn("model: · effort:", reason)

    # ---------- 요청서 파일 ----------

    def test_variable_file_name(self):
        command = "F=$(date +%Y%m%dT%H%M%S)-claude-code-handoff-x.md\n" \
                  "cat > \"$W/raw/$F\" <<'EOF'\n---\nmodel: opus\neffort: high\n---\nEOF\n" \
                  "herdr agent prompt w1:p1 \"공유 위키 raw/$F 을 읽고 진행해줘.\" --wait"
        reason, _ = self.run_hook(command)
        self.assertIn("요청서 이름에 셸 변수가 있습니다: raw/$", reason)
        self.assertIn("요청서를 먼저 저장하고, herdr agent prompt 에는 실제 파일 이름을 쓰세요.", reason)
        for name in ("${F}", "$F.md", "$(basename $P)", "x-`date`.md"):
            with self.subTest(name=name):
                reason, _ = self.run_hook('herdr agent prompt w1:p1 "공유 위키 raw/%s 을 읽고 진행해줘."' % name)
                self.assertIn("요청서 이름에 셸 변수가 있습니다", reason)
                self.assertIn("실제 파일 이름을 쓰세요", reason)
        self.assertEqual(self.calls(), [])

    def test_whole_message_variable(self):
        reason, _ = self.run_hook('MSG="공유 위키 raw/$F 을 읽고"; herdr agent prompt w1:p1 "$MSG" --wait')
        self.assertIn("셸 변수가 있어 어느 요청서를 가리키는지 판정할 수 없습니다", reason)
        # 치환이 글을 잘라 뒤의 raw 참조가 보이지 않는 경우도 판정할 수 없다
        reason, _ = self.run_hook('herdr agent prompt w1:p1 "작업 $(date +%%F) 공유 위키 raw/%s 을 읽고"' % NAME)
        self.assertIn("판정할 수 없습니다", reason)

    def test_file_missing(self):
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        reason, _ = self.run_hook(prompt())
        self.assertIn("요청서 raw/%s 가 아직 없습니다" % NAME, reason)
        self.assertIn("실제 파일 이름을 쓰세요", reason)
        # 같은 명령 안에서 heredoc 으로 쓰는 요청서도 판정 시점에는 아직 없다
        command = "cat > raw/%s <<'EOF'\n---\nmodel: opus\neffort: high\n---\nEOF\n%s" % (NAME, prompt())
        self.assertIn("아직 없습니다", self.run_hook(command)[0])

    def test_no_raw_reference(self):
        for command in ('herdr agent prompt w1:p1 "덧붙임: 표 한 줄만 고쳐 주세요." --wait',
                        'herdr agent prompt w1:p1 /compact',
                        "herdr agent prompt w1:p1 '/model'"):
            with self.subTest(command=command):
                self.assertIsNone(self.run_hook(command)[0])
        self.assertEqual(self.calls(), [])

    def test_prefers_handoff_reference(self):
        other = "20990101T000001-codex-sample-completed-0000bbbb.md"
        self.write_handoff("완료 기록, 앞머리 없음\n", name=other)
        self.write_handoff(handoff("opus", "high"))
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        command = 'herdr agent prompt w1:p1 "raw/%s 결과를 보고 raw/%s 을 진행해줘."' % (other, NAME)
        self.assertIsNone(self.run_hook(command)[0])

    def test_personal_raw_and_absolute_path(self):
        self.write_handoff(handoff("opus", "high"), folder=os.path.join("personal", "raw"))
        self.screen("w1:p1", CLAUDE_SCREEN % "medium")
        reason, _ = self.run_hook('herdr agent prompt w1:p1 "personal/raw/%s 을 읽어줘"' % NAME)
        self.assertIn("Opus 5.5 medium", reason)
        self.write_handoff(handoff("opus", "medium"))
        self.assertIsNone(self.run_hook('herdr agent prompt w1:p1 "%s/raw/%s 을 읽어줘"' % (self.wiki, NAME))[0])

    # ---------- 대상 세션 ----------

    def test_remote_machine(self):
        self.write_handoff(handoff("opus", "xhigh"))
        self.screen("w2:p1", CLAUDE_SCREEN % "high")
        reason, _ = self.run_hook(prompt("w2:p1").replace("herdr agent", 'herdr --machine "사무실 맥" agent'))
        self.assertEqual(self.calls()[0], ["--machine", "사무실 맥", "pane", "read", "w2:p1", "--lines", "16"])
        self.assertIn("w2:p1(사무실 맥)", reason)
        self.assertIn("원격 세션은 그 맥에서", reason)
        os.remove(self.log)
        self.run_hook(prompt("w2:p1").replace("herdr agent", "herdr --machine=office agent"))
        self.assertEqual(self.calls()[0][:2], ["--machine", "office"])

    def test_codex_status(self):
        self.write_handoff(handoff("gpt-6.3-astra", "high"))
        self.screen("w5:p2", CODEX_SCREEN % "high")
        self.assertIsNone(self.run_hook(prompt("w5:p2"))[0])
        self.write_handoff(handoff("astra", "xhigh"))
        reason, _ = self.run_hook(prompt("w5:p2"))
        self.assertIn("GPT-6.3-Astra high", reason)
        self.assertIn("/model", reason)
        self.assertNotIn("set_model.py", reason)
        self.write_handoff(handoff("opus", "high"))
        self.assertIn("model: opus", self.run_hook(prompt("w5:p2"))[0])

    def test_status_unreadable(self):
        self.write_handoff(handoff("opus", "high"))
        reason, _ = self.run_hook(prompt("w9:p9"))           # herdr pane read 가 실패한다
        self.assertIn("상태 줄에서 모델 · effort 를 읽지 못했습니다", reason)
        self.assertIn("pane not found", reason)
        self.screen("w9:p9", "$ ls\nREADME.md\n$ \n")         # 셸 화면이라 상태 줄이 없다
        reason, _ = self.run_hook(prompt("w9:p9"))
        self.assertIn("모양의 줄이 없습니다", reason)
        self.assertIn("# model-check-skip:", reason)

    def test_skip_comment(self):
        self.write_handoff(handoff("opus", "high"))
        reason, err = self.run_hook("# model-check-skip: 셸 패널에 보내는 시험\n" + prompt("w9:p9"))
        self.assertIsNone(reason)
        self.assertIn("model-check-skip: 셸 패널에 보내는 시험", err)
        self.assertIsNotNone(self.run_hook(prompt("w9:p9") + "  # model-check-skip:")[0])    # 이유가 비면 막는다
        # 따옴표 안 글은 주석이 아니다
        self.assertIsNotNone(self.run_hook(prompt("w9:p9") + ' && echo "# model-check-skip: 아님"')[0])
        # 다름은 주석으로 넘기지 않는다
        self.screen("w1:p1", CLAUDE_SCREEN % "low")
        self.assertIsNotNone(self.run_hook("# model-check-skip: 급함\n" + prompt())[0])

    # ---------- 명령 읽기 ----------

    def test_not_a_command(self):
        for command in ('echo "%s"' % prompt().replace('"', "'"),
                        "git commit -m 'herdr agent prompt w1:p1 raw/%s'" % NAME,
                        "cat > note.md <<'EOF'\n%s\nEOF" % prompt(),
                        "# %s" % prompt(),
                        "herdr agent list && herdr pane read w1:p1 --lines 16"):
            with self.subTest(command=command[:40]):
                self.assertIsNone(self.run_hook(command)[0])
        self.assertEqual(self.calls(), [])

    def test_chained_and_wrapped(self):
        self.write_handoff(handoff("opus", "xhigh"))
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        for command in ("cd /tmp && " + prompt(),
                        "herdr agent list; " + prompt(),
                        "true\n" + prompt(),
                        "env A=1 timeout 700 " + prompt(),
                        "out=$(%s)" % prompt(),
                        "bash -lc %s" % json.dumps(prompt()),
                        "/opt/homebrew/bin/" + prompt()):
            with self.subTest(command=command[:40]):
                self.assertIn("effort: xhigh", self.run_hook(command)[0])

    def test_codex_input_shape(self):
        self.write_handoff(handoff("opus", "low"))
        self.screen("w1:p1", CLAUDE_SCREEN % "high")
        data = {"hook_event_name": "PreToolUse", "tool_name": "shell",
                "tool_input": {"command": ["bash", "-lc", prompt()], "workdir": self.tmp}}
        self.assertIn("effort: low", h.check(data))

    def test_other_tools_pass(self):
        data = {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"content": prompt()}}
        self.assertIsNone(h.check(data))
        data = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": prompt()}}
        self.assertIsNone(h.check(data))

    def test_hook_error_passes(self):
        data = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": prompt()}})
        with mock.patch.object(h, "check", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stdin", new=__import__("io").StringIO(data)), \
                mock.patch("sys.stdout", new_callable=__import__("io").StringIO) as out, \
                mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
            self.assertEqual(h.main(), 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("훅 오류로 통과시킵니다", err.getvalue())
        self.assertIn("boom", err.getvalue())
        r = subprocess.run([sys.executable, SCRIPT], input="not json", capture_output=True, text=True, env=self.env)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    # ---------- 함수 ----------

    def test_family(self):
        for model, want in (("opus", "opus"), ("claude-opus-5-5", "opus"), ("Opus 5.5", "opus"),
                            ("claude-sonnet-5-5", "sonnet"), ("haiku", "haiku"), ("Fable 5.2", "fable"),
                            ("gpt-6.3-astra", "astra"), ("GPT-6.3-Astra", "astra"), ("astra", "astra")):
            with self.subTest(model=model):
                self.assertEqual(h.family(model), want)

    def test_parse_status_takes_last(self):
        text = "이전 답: Sonnet 5.5 low 로 바꿨습니다\n" + CLAUDE_SCREEN % "xhigh"
        self.assertEqual(h.parse_status(text), ("claude", "Opus 5.5 xhigh", "opus", "xhigh"))
        self.assertEqual(h.parse_status(CODEX_SCREEN % "medium"), ("codex", "GPT-6.3-Astra medium", "astra", "medium"))
        self.assertIsNone(h.parse_status("$ ls\n"))


if __name__ == "__main__":
    unittest.main()
