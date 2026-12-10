#!/usr/bin/env python3
"""pr_merge_linear_check.py 시험. python3 -m unittest hooks/test_pr_merge_linear_check.py"""
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pr_merge_linear_check as h  # noqa: E402

SCRIPT = os.path.join(HERE, "pr_merge_linear_check.py")
HOME = os.path.expanduser("~")


def run(payload):
    env = dict(os.environ, PR_MERGE_HOOK_NO_GH="1")
    out = subprocess.run([sys.executable, SCRIPT], input=json.dumps(payload), capture_output=True,
                         text=True, env=env, timeout=10)
    return out.returncode, out.stdout


def prs(text, base=None):
    return [(pr, repo) for pr, repo, _ in h.find_merges(text, base)]


def dirs(text, base="/r"):
    return [cwd for _, _, cwd in h.find_merges(text, base)]


class Detect(unittest.TestCase):
    """무엇을 머지 명령으로 보나."""

    def test_plain_and_flags(self):
        self.assertEqual(prs("gh pr merge 54 --merge"), [("54", None)])
        self.assertEqual(prs("gh pr merge 54 -R org/repo --squash --delete-branch"), [("54", "org/repo")])
        self.assertEqual(prs("gh pr merge --repo=org/repo 7"), [("7", "org/repo")])
        self.assertEqual(prs('gh pr merge -t "제목; 뒤" -b "본문" 9'), [("9", None)])

    def test_command_positions(self):
        self.assertEqual(prs("gh pr checks 54 && gh pr merge 54 --merge"), [("54", None)])
        self.assertEqual(prs("cd x; gh pr merge"), [(None, None)])
        self.assertEqual(prs("echo `gh pr merge 5`"), [("5", None)])
        self.assertEqual(prs("for p in 1 2; do gh pr merge $p; done"), [("$p", None)])
        self.assertEqual(prs("if true; then gh pr merge 9; fi"), [("9", None)])
        self.assertEqual(prs("sudo gh pr merge 8"), [("8", None)])
        self.assertEqual(prs("/opt/homebrew/bin/gh pr merge 6"), [("6", None)])
        self.assertEqual(prs("gh pr merge 7 \\\n  --squash"), [("7", None)])
        self.assertEqual(prs("{ gh pr merge 10; }"), [("10", None)])
        self.assertEqual(prs("case $x in a) gh pr merge 11;; esac"), [("11", None)])
        # 2026-11-17 여섯 번째 Codex 검토 재현: 앞 괄호를 쓴 case 갈래
        self.assertEqual(prs("case x in (x) gh pr merge 54;; esac"), [("54", None)])
        self.assertEqual(prs("case x in (a|b) gh pr merge 5;; (c) gh pr merge 6;; esac"), [("5", None), ("6", None)])
        self.assertEqual(prs("a=$(b) gh pr merge 1"), [("1", None)])
        # 2026-11-17 일곱 번째 Codex 검토 재현: 치환 안의 머지도 잡는다, 프로세스 치환 뒤는 인자 자리다
        self.assertEqual(prs("a=$(gh pr merge 11) gh pr merge 22"), [("11", None), ("22", None)])
        self.assertEqual(prs("cat <(gh pr merge 3)"), [("3", None)])
        self.assertEqual(prs("printf '%s\\n' <(printf x) gh pr merge 54"), [])
        self.assertEqual(prs("diff >(cat) gh pr merge 54"), [])
        # 2026-11-17 여덟 번째 Codex 검토 재현: 앞 후보의 인자 안에 든 머지
        self.assertEqual(prs("echo gh pr merge $(gh pr merge 54)"), [("54", None)])
        self.assertEqual(prs("echo gh pr merge `gh pr merge 55`"), [("55", None)])
        self.assertEqual(prs("/opt/homebrew/bin/gh pr merge 6 && echo /x/gh pr merge 7"), [("6", None)])

    def test_mentions_are_ignored(self):
        # 2026-11-17 첫 번째 Codex 검토 재현: 따옴표 안 글
        self.assertEqual(prs('git commit -m "gh pr merge 54 triggers a reminder"'), [])
        self.assertEqual(prs('rg -n "gh pr merge" .'), [])
        self.assertEqual(prs("echo 'a; gh pr merge 5'"), [])
        self.assertEqual(prs('echo "a && gh pr merge 5"'), [])
        self.assertEqual(prs("echo gh pr merge 54"), [])
        self.assertEqual(prs("gh pr view 54"), [])
        self.assertEqual(prs("echo 'bash -c \"gh pr merge 5\"'"), [])
        self.assertEqual(prs('echo "gh pr merge 3"'), [])
        self.assertEqual(prs("echo \"$(echo 'gh pr merge 4')\""), [])
        self.assertEqual(prs('msg="$(printf "%s" "gh pr merge 5")"'), [])

    def test_closing_paren_or_backtick_is_not_command_position(self):
        # 2026-11-17 다섯 번째 Codex 검토 계열: 닫는 ) · 백틱 뒤는 인자 자리다
        self.assertEqual(prs("echo $(pwd) gh pr merge 54"), [])
        self.assertEqual(prs("echo `pwd` gh pr merge 54"), [])
        self.assertEqual(prs("echo $((1+2)) gh pr merge 1"), [])
        self.assertEqual(prs("echo $(echo $(pwd)) gh pr merge 1"), [])

    def test_comments_are_ignored(self):
        self.assertEqual(prs("echo hi # ; gh pr merge 1"), [])
        self.assertEqual(prs("# gh pr merge 1\ngh pr merge 2"), [("2", None)])
        self.assertEqual(prs("echo $# ; gh pr merge 1"), [("1", None)])
        self.assertEqual(prs("echo a#b; gh pr merge 1"), [("1", None)])

    def test_command_substitution_inside_double_quotes(self):
        # 2026-11-17 두 번째 Codex 검토 재현
        self.assertEqual(prs('result="$(gh pr merge 54 --squash)"'), [("54", None)])
        self.assertEqual(prs('echo "x `gh pr merge 3`"'), [("3", None)])

    def test_shell_c_inner(self):
        self.assertEqual(prs('bash -lc "gh pr merge 5 --squash"'), [("5", None)])
        self.assertEqual(prs("sh -c 'cd r && gh pr merge 6'"), [("6", None)])

    def test_heredoc(self):
        cmd = "python3 - <<'PY'\nb_old = \"→ `gh pr merge` 훅 제안.\"\ngh pr merge 1\nPY\necho done"
        self.assertEqual(prs(cmd), [])
        self.assertEqual(prs("cat > f.md <<EOF\ngh pr merge 2\nEOF"), [])
        self.assertEqual(prs("bash <<'EOF'\ngh pr merge 7\nEOF"), [("7", None)])
        self.assertEqual(prs("ssh host <<EOF\ngh pr merge 8\nEOF"), [("8", None)])
        self.assertEqual(prs("cat > f.md <<EOF\n본문\nEOF\ngh pr merge 5 --squash"), [("5", None)])
        self.assertEqual(prs("cat <<EOF > f && gh pr merge 6\nx\nEOF"), [("6", None)])
        self.assertEqual(prs('grep x <<< "abc"\ngh pr merge 8'), [("8", None)])
        self.assertEqual(prs("x=$((1<<n))\ngh pr merge 9"), [("9", None)])


class Workdir(unittest.TestCase):
    """어느 폴더에서 PR 을 읽나. 첫 명령 cd 하나만 따르고, 나머지 폴더 이동 낱말은 모두 '모른다'(None)."""

    def test_no_dir_change_uses_base(self):
        self.assertEqual(dirs("gh pr merge 4"), ["/r"])
        self.assertEqual(dirs('echo "a && cd /o"; gh pr merge 4'), ["/r"])
        self.assertEqual(dirs("gh pr merge 4", None), [None])

    def test_first_cd_is_followed(self):
        self.assertEqual(dirs("cd sub && gh pr merge 4"), ["/r/sub"])
        self.assertEqual(dirs("cd /abs; gh pr merge 4"), ["/abs"])
        self.assertEqual(dirs("  cd /abs\ngh pr merge 4"), ["/abs"])
        self.assertEqual(dirs('cd "/a b" && gh pr merge 4'), ["/a b"])
        self.assertEqual(dirs("cd && gh pr merge 1"), [HOME])
        self.assertEqual(dirs("cd /x && gh pr checks 1 | tail -1 && gh pr merge 1"), ["/x"])
        self.assertEqual(dirs("cd /x; { gh pr merge 1; } | cat"), ["/x"])
        self.assertEqual(dirs("cd /x && echo ${HOME} {a,b} && gh pr merge 1"), ["/x"])
        self.assertEqual(dirs("cd sub && gh pr merge 4", None), [None])

    def test_codex_repros_are_unknown(self):
        # 2026-11-17 Codex 종료 검토 2~5차 재현. 모두 다른 저장소를 읽으면 안 된다
        self.assertEqual(dirs("(cd /other && true); gh pr merge 54"), [None])
        self.assertEqual(dirs("{ cd /other; } | cat; gh pr merge 54"), [None])
        self.assertEqual(dirs("cd $(printf %s /o) && gh pr merge 54"), [None])
        self.assertEqual(dirs("echo $(pwd) cd /o; gh pr merge 54"), [None])

    def test_other_dir_changes_are_unknown(self):
        cases = [
            "(cd /other && gh pr merge 54)",
            "cd /other | cat; gh pr merge 1",
            "cd /other & gh pr merge 1",
            "cat f | cd /other && gh pr merge 1",
            "cd /other || exit 1; gh pr merge 1",
            "cd /x 2>&1 && gh pr merge 1",
            "sleep 1 & cd /x && gh pr merge 1",
            "true; cd /o && gh pr merge 1",
            "false && cd /o; gh pr merge 1",
            "if c; then cd /o; fi; gh pr merge 1",
            "for d in a; do cd /o; done; gh pr merge 1",
            "case x in a) cd /o;; esac; gh pr merge 1",
            "cd /a && cd /b && gh pr merge 1",
            "pushd /x && gh pr merge 1",
            "cd $D && gh pr merge 1",
            "cd `pwd`/x && gh pr merge 1",
            'cd "$(git rev-parse --show-toplevel)" && gh pr merge 1',
            "cd -P /x && gh pr merge 1",
            'eval "cd /o"; gh pr merge 1',
            "source env.sh; gh pr merge 1",
            ". ./env.sh; gh pr merge 1",
            "bash <<EOF\ncd /x\nEOF\ngh pr merge 1",
            "ssh host <<EOF\ngh pr merge 1\nEOF",
        ]
        for c in cases:
            with self.subTest(c=c):
                self.assertEqual(dirs(c), [None])

    def test_shell_fed_child_after_first_cd(self):
        self.assertEqual(dirs("cd /y && bash <<EOF\ngh pr merge 1\nEOF"), ["/y"])
        self.assertEqual(dirs('cd /a && bash -c "gh pr merge 2"'), ["/a"])
        self.assertEqual(dirs("sh -c 'cd /in && gh pr merge 6'"), ["/in"])

    def test_gh_repo_env(self):
        self.assertEqual(h.find_merges("GH_REPO=o/r gh pr merge 5", "/r"), [("5", "o/r", "/r")])
        self.assertEqual(h.find_merges("env GH_REPO=o/r gh pr merge 5", "/r"), [("5", "o/r", "/r")])
        self.assertEqual(h.find_merges("export GH_REPO=o/r; gh pr merge 5", "/r"), [("5", None, None)])


class CommandTexts(unittest.TestCase):
    def test_claude_bash(self):
        self.assertEqual(h.command_texts({"cwd": "/c", "tool_input": {"command": "gh pr merge 1"}}),
                         (["gh pr merge 1"], "/c"))

    def test_codex_argv_and_workdir(self):
        # 2026-11-17 첫 번째 Codex 검토 재현: workdir 를 써야 한다
        texts, base = h.command_texts({"cwd": "/c", "tool_input": {"command": ["bash", "-lc", "gh pr merge 3"],
                                                                   "workdir": "/other"}})
        self.assertEqual((texts, base), (["gh pr merge 3"], "/other"))
        self.assertEqual(h.command_texts({"tool_input": {"command": ["gh", "pr", "merge", "3"]}})[0],
                         ["gh pr merge 3"])

    def test_codex_cmd_and_code(self):
        self.assertEqual(h.command_texts({"tool_input": {"cmd": "gh pr merge 2", "workdir": "/w"}}),
                         (["gh pr merge 2"], "/w"))
        texts, _ = h.command_texts({"tool_input": {"code": 'await exec({cmd: "gh pr merge 3 --merge"})'}})
        self.assertEqual(texts, ["gh pr merge 3 --merge"])

    def test_no_json_scan(self):
        self.assertEqual(h.command_texts({"tool_input": {"file_path": "a.md", "content": "gh pr merge 1"}})[0], [])


class PrInfo(unittest.TestCase):
    def test_unknown_repo_is_not_looked_up(self):
        old = os.environ.pop("PR_MERGE_HOOK_NO_GH", None)
        try:
            self.assertIsNone(h.pr_info("54", None, None))
            self.assertIsNone(h.pr_info("54", None, "/no/such/dir"))
            self.assertIsNone(h.pr_info("$p", None, HERE))
            self.assertIsNone(h.pr_info("5", "$REPO", None))
        finally:
            if old is not None:
                os.environ["PR_MERGE_HOOK_NO_GH"] = old


class IssueKeys(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(h.issue_keys("chore: Node 22 로 올린다(AX-236)", "jaeho/ax-236-node22", "관련 FLOW-12"),
                         ["AX-236", "FLOW-12"])

    def test_noise(self):
        self.assertEqual(h.issue_keys("UTF-8 · sha-256 · node22 · v-1"), [])


class Hook(unittest.TestCase):
    def test_emits_context(self):
        code, out = run({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                         "tool_input": {"command": "gh pr merge 54 --merge"}})
        self.assertEqual(code, 0)
        o = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(o["hookEventName"], "PostToolUse")
        self.assertIn("Linear 상태를 읽는다", o["additionalContext"])

    def test_silent_otherwise(self):
        self.assertEqual(run({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                              "tool_input": {"command": "git commit -m \"gh pr merge 54\""}}), (0, ""))
        self.assertEqual(run({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                              "tool_input": {"command": "git status"}}), (0, ""))
        self.assertEqual(run({"hook_event_name": "Stop"}), (0, ""))

    def test_bad_input_passes(self):
        out = subprocess.run([sys.executable, SCRIPT], input="not json", capture_output=True, text=True, timeout=10)
        self.assertEqual((out.returncode, out.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
