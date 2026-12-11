#!/usr/bin/env python3
"""formatter_guard.py 시험. python3 -m unittest hooks/test_formatter_guard.py

임시 git 저장소에 가짜 포매터(node_modules/.bin · .venv/bin)를 둔다. 가짜 포매터는 표준 입력에 UGLY 가 있으면
"서식을 따르지 않음"으로 답한다. 실제 prettier 가 있으면(FORMATTER_GUARD_PRETTIER 또는 PATH) 사고 원형을 실제로도 돌린다.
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
import formatter_guard as h  # noqa: E402

SCRIPT = os.path.join(HERE, "formatter_guard.py")
CLEAN_TS = 'const a = { b: 1 };\n'
UGLY_TS = 'const a = {b:1}  // UGLY\n'
CLEAN_PY = 'a = {"b": 1}\n'
UGLY_PY = "a = {'b':1}  # UGLY\n"

FAKE = r'''#!%(py)s
import json, os, sys
args = sys.argv[1:]
data = sys.stdin.buffer.read()
log = os.environ.get("FAKE_FORMATTER_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({"tool": %(tool)r, "args": args, "cwd": os.getcwd()}) + "\n")
ugly = b"UGLY" in data
if %(tool)r == "eslint":
    out = {"filePath": args[args.index("--stdin-filename") + 1]}
    if ugly:
        out["output"] = data.replace(b"UGLY", b"NICE").decode()
    print(json.dumps([out]))
    sys.exit(1 if ugly else 0)
if %(tool)r == "ruff" and args[0] == "check":
    sys.stdout.buffer.write(data.replace(b"UGLY", b"NICE"))
    sys.exit(0)
sys.exit(1 if ugly else 0)
'''


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def git(root, *args):
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false"] + list(args), check=True, capture_output=True)


def make_repo(root, files, fakes=()):
    """files 를 커밋한 저장소. fakes 는 저장소 안에 둘 가짜 포매터 이름."""
    os.makedirs(root)
    git(root, "init", "-q")
    for rel, text in files.items():
        write(os.path.join(root, rel), text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    for tool in fakes:
        sub = os.path.join("node_modules", ".bin") if tool in h.NODE_TOOLS else os.path.join(".venv", "bin")
        path = os.path.join(root, sub, tool)
        write(path, FAKE % {"py": sys.executable, "tool": tool})
        os.chmod(path, 0o755)
    return root


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        t = os.path.realpath(cls.tmp)
        cls.log = os.path.join(t, "fake.log")
        # 설정 없는 저장소
        cls.bare = make_repo(os.path.join(t, "bare"), {
            "a.ts": UGLY_TS, "clean.ts": CLEAN_TS, "b.py": UGLY_PY, "src/c.ts": CLEAN_TS}, fakes=("prettier",))
        # 설정이 있고 커밋된 파일 일부가 그 서식을 따르지 않는 저장소(2026-12-11 사고 원형)
        cls.styled = make_repo(os.path.join(t, "styled"), {
            ".prettierrc": '{ "printWidth": 80 }\n',
            "package.json": json.dumps({"name": "x", "scripts": {"format": "prettier --write ."}}),
            "eslint.config.js": "export default [];\n",
            "biome.json": "{}\n", "dprint.json": "{}\n",
            "pyproject.toml": "[tool.black]\nline-length = 88\n\n[tool.ruff.lint]\nselect = ['E']\n",
            "server/api/cicd.test.ts": UGLY_TS, "server/api/referenceKeysDeploy.test.ts": UGLY_TS,
            "server/api/clean.test.ts": CLEAN_TS, "clean.ts": CLEAN_TS, "ugly.ts": UGLY_TS,
            "clean.py": CLEAN_PY, "ugly.py": UGLY_PY,
        }, fakes=("prettier", "eslint", "black", "ruff"))
        # 작업 트리에서만 바꾼 파일, 새 파일
        write(os.path.join(cls.styled, "clean.ts"), UGLY_TS)
        write(os.path.join(cls.styled, "new.ts"), UGLY_TS)
        # 하위 패키지에만 설정이 있는 저장소
        cls.mono = make_repo(os.path.join(t, "mono"), {
            "packages/web/.prettierrc.json": "{}\n", "packages/web/x.ts": CLEAN_TS, "packages/api/x.ts": CLEAN_TS,
        }, fakes=("prettier",))
        # prettier 라는 package.json 스크립트가 있는 저장소
        cls.scripted = make_repo(os.path.join(t, "scripted"), {
            "package.json": json.dumps({"scripts": {"prettier": "prettier", "format": "prettier --write ."}}),
            "a.ts": UGLY_TS})
        # 설정은 있고 검사 도구가 설치돼 있지 않은 저장소
        cls.notool = make_repo(os.path.join(t, "notool"), {
            ".prettierrc": "{}\n", "eslint.config.js": "export default [];\n", "biome.json": "{}\n", "dprint.json": "{}\n",
            "pyproject.toml": "[tool.black]\n\n[tool.ruff]\n", "a.ts": UGLY_TS, "clean.ts": CLEAN_TS, "b.py": UGLY_PY})
        write(os.path.join(cls.notool, "new.ts"), UGLY_TS)
        cls.plain = os.path.join(t, "plain")       # git 저장소가 아닌 폴더
        write(os.path.join(cls.plain, "a.ts"), UGLY_TS)
        cls.env = mock.patch.dict(os.environ, {"FAKE_FORMATTER_LOG": cls.log, "PATH": "/usr/bin:/bin"})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        h._checked.clear()
        h._deadline[0] = float("inf")

    def kinds(self, cmd, cwd=None):
        return [p[0] for p in h.check_text(cmd, cwd)]

    def found(self, cmd, cwd=None):
        return [(p[0], p[4]) for p in h.check_text(cmd, cwd)]


class Incident(Base):
    """2026-12-11 사고 원형: .prettierrc 는 있지만 커밋된 시험 파일이 그 서식을 따르지 않는다."""

    CMD = ('npx prettier --write server/api/cicd.test.ts server/api/referenceKeysDeploy.test.ts >/dev/null && '
           'git diff --stat -- server/api | tail -3 && (timeout 590 npx vitest run server/api/cicd.test.ts '
           'server/api/referenceKeysDeploy.test.ts 2>&1 | grep -E "×|FAIL|Test Files|Tests " | head)')

    def test_incident_command_is_denied(self):
        self.assertEqual(self.found(self.CMD, self.styled),
                         [("unclean", "server/api/cicd.test.ts"), ("unclean", "server/api/referenceKeysDeploy.test.ts")])

    def test_check_runs_in_repo_with_repo_path(self):
        open(self.log, "w").close()
        h.check_text("npx prettier --write server/api/cicd.test.ts", self.styled)
        with open(self.log) as f:
            calls = [json.loads(line) for line in f]
        self.assertEqual(calls, [{"tool": "prettier", "cwd": self.styled,
                                  "args": ["--check", "--stdin-filepath", "server/api/cicd.test.ts"]}])

    def test_hook_does_not_touch_the_repo(self):
        before = subprocess.run(["git", "-C", self.styled, "status", "--porcelain"], capture_output=True).stdout
        h.check_text(self.CMD, self.styled)
        after = subprocess.run(["git", "-C", self.styled, "status", "--porcelain"], capture_output=True).stdout
        self.assertEqual(before, after)
        with open(os.path.join(self.styled, "server/api/cicd.test.ts")) as f:
            self.assertEqual(f.read(), UGLY_TS)

    def test_absolute_paths_from_outside(self):
        cmd = "npx prettier --write %s/server/api/cicd.test.ts" % self.styled
        self.assertEqual(self.kinds(cmd, self.plain), ["unclean"])
        self.assertEqual(self.kinds("cd %s && npx prettier --write ugly.ts" % self.styled, self.plain), ["unclean"])

    def test_only_unclean_files_are_named(self):
        cmd = "npx prettier --write server/api/clean.test.ts server/api/cicd.test.ts new.ts"
        self.assertEqual(self.found(cmd, self.styled), [("unclean", "server/api/cicd.test.ts")])

    def test_clean_new_and_worktree_only_changes_pass(self):
        self.assertEqual(self.kinds("npx prettier --write server/api/clean.test.ts", self.styled), [])
        self.assertEqual(self.kinds("npx prettier --write new.ts", self.styled), [])      # HEAD 에 없음
        self.assertEqual(self.kinds("npx prettier --write clean.ts", self.styled), [])    # 커밋된 판은 깨끗함


class Wide(Base):
    """폴더 · glob · 파일 없는 호출은 커밋된 판과 상관없이 막는다."""

    def test_folders_globs_and_no_files(self):
        for cmd in ["npx prettier --write .", "npx prettier --write server", 'npx prettier --write "server/**/*.ts"',
                    "prettier --write server/api/*.ts", "npx eslint --fix server", "black .", "ruff format",
                    "ruff check --fix .", "dprint fmt", "npx @biomejs/biome check --write .", "biome format --write ./",
                    "npx prettier --write clean.ts server"]:
            self.assertIn("wide", self.kinds(cmd, self.styled), cmd)

    def test_files_from_pipes(self):
        self.assertEqual(self.found("git diff --name-only | xargs npx prettier --write", self.styled),
                         [("wide", "(xargs 로 받는 파일)")])
        self.assertEqual(self.kinds("find . -name '*.ts' -exec npx prettier --write {} +", self.styled), ["wide"])
        self.assertEqual(self.kinds("find server -name '*.ts' -exec prettier --write {} \\;", self.styled), ["wide"])

    def test_outside_git_passes(self):
        self.assertEqual(self.kinds("npx prettier --write .", self.plain), [])
        self.assertEqual(self.kinds("npx prettier --write a.ts", self.plain), [])


class NoConfig(Base):
    """설정 파일이 아예 없는 저장소는 커밋된 판을 보지 않고 막는다."""

    def test_no_config(self):
        self.assertEqual(self.found("npx prettier --write clean.ts", self.bare), [("noconfig", self.bare)])
        self.assertEqual(self.kinds("black b.py", self.bare), ["noconfig"])
        self.assertEqual(self.kinds("ruff format b.py", self.bare), ["noconfig"])
        self.assertEqual(self.kinds("npx eslint --fix a.ts", self.bare), ["noconfig"])
        self.assertEqual(self.kinds("biome check --write a.ts", self.bare), ["noconfig"])
        self.assertEqual(self.kinds("dprint fmt a.ts", self.bare), ["noconfig"])

    def test_subpackage_config(self):
        self.assertEqual(self.kinds("npx prettier --write packages/web/x.ts", self.mono), [])
        self.assertEqual(self.kinds("npx prettier --write packages/api/x.ts", self.mono), ["noconfig"])

    def test_explicit_config_counts_as_config(self):
        cfg = os.path.join(self.mono, "packages/web/.prettierrc.json")
        self.assertEqual(self.kinds("npx prettier --config %s --write clean.ts" % cfg, self.bare), [])
        self.assertEqual(self.kinds("npx prettier --config=%s --write a.ts" % cfg, self.bare), ["unclean"])
        open(self.log, "w").close()
        h._checked.clear()      # 같은 설정 · 파일의 검사 결과는 한 번만 구한다
        h.check_text("npx prettier --config %s --write a.ts" % cfg, self.bare)
        with open(self.log) as f:
            self.assertIn(cfg, json.loads(f.readline())["args"])

    def test_config_files(self):
        d = tempfile.mkdtemp(dir=self.tmp)
        cases = [("prettier", "package.json", '{"prettier": {}}'), ("prettier", "prettier.config.mjs", ""),
                 ("prettier", ".prettierrc", ""), ("prettier", ".prettierrc.yaml", ""),
                 ("eslint", "package.json", '{"eslintConfig": {}}'), ("eslint", ".eslintrc.cjs", ""),
                 ("eslint", "eslint.config.ts", ""), ("biome", "biome.jsonc", ""), ("dprint", ".dprint.json", ""),
                 ("black", "pyproject.toml", "[tool.black]\n"), ("ruff", "pyproject.toml", "[tool.ruff]\n"),
                 ("ruff", "pyproject.toml", "[tool.ruff.format]\nquote-style = 'single'\n"),
                 ("ruff", "ruff.toml", ""), ("ruff", ".ruff.toml", "")]
        for i, (tool, name, text) in enumerate(cases):
            folder = os.path.join(d, str(i))
            write(os.path.join(folder, name), text)
            self.assertTrue(h.config_here(tool, folder), (tool, name))
        no = [("black", "pyproject.toml", "[tool.ruff]\n"), ("ruff", "pyproject.toml", "[tool.black]\n[tool.ruffian]\n"),
              ("prettier", "package.json", '{"name": "prettier"}'), ("biome", ".biomerc", "")]
        for i, (tool, name, text) in enumerate(no):
            folder = os.path.join(d, "no%d" % i)
            write(os.path.join(folder, name), text)
            self.assertFalse(h.config_here(tool, folder), (tool, name, text))


class Detect(Base):
    """무엇을 포매터 쓰기 명령으로 보나. styled 의 ugly.ts · ugly.py 는 커밋된 판부터 서식을 따르지 않는다."""

    def test_runners_and_wrappers(self):
        for cmd in ["prettier --write ugly.ts", "prettier -w ugly.ts", "npx prettier --write ugly.ts",
                    "npx -y prettier@latest --write ugly.ts", "pnpm dlx prettier@3 --write ugly.ts", "npx --yes --package prettier prettier --write ugly.ts",
                    "npm exec -- prettier --write ugly.ts", "npm x prettier -- --write ugly.ts",
                    "pnpm exec prettier --write ugly.ts", "pnpm dlx prettier -w ugly.ts", "pnpm prettier --write ugly.ts",
                    "yarn prettier --write ugly.ts", "yarn dlx prettier --write ugly.ts", "yarn run prettier --write ugly.ts",
                    "bunx prettier --write ugly.ts", "bun x prettier --write ugly.ts",
                    "./node_modules/.bin/prettier --write ugly.ts", "node node_modules/prettier/bin/prettier.cjs --write ugly.ts",
                    "sudo prettier --write ugly.ts", "FOO=1 npx prettier --write ugly.ts", "env FOO=1 npx prettier --write ugly.ts",
                    "time npx prettier --write ugly.ts", "timeout 60 npx prettier --write ugly.ts",
                    "npx prettier --write ugly.ts > /dev/null 2>&1", "npx eslint --fix ugly.ts", "eslint --fix ugly.ts",
                    "black ugly.py", "python3 -m black ugly.py", "python -m black -q ugly.py", "uv run black ugly.py",
                    "uvx black ugly.py", "poetry run black ugly.py", "ruff format ugly.py", "uvx ruff format ugly.py",
                    "ruff check --fix ugly.py", "ruff check --fix-only ugly.py", "uv tool run ruff check --fix ugly.py"]:
            self.assertEqual(self.kinds(cmd, self.styled), ["unclean"], cmd)

    def test_chains_and_nested(self):
        for cmd in ["npm test && npx prettier --write ugly.ts", "true; npx prettier --write ugly.ts",
                    "false || npx eslint --fix ugly.ts", "echo $(npx prettier --write ugly.ts)",
                    'echo "$(npx prettier --write ugly.ts)"', "echo `npx prettier --write ugly.ts`",
                    "if true; then npx prettier --write ugly.ts; fi", "{ npx prettier --write ugly.ts; }",
                    "npx tsc --noEmit\nnpx prettier --write ugly.ts", 'bash -c "npx prettier --write ugly.ts"',
                    "bash -lc 'npx prettier --write ugly.ts'", "sh -c 'cd . && prettier --write ugly.ts'",
                    "npx -c 'prettier --write ugly.ts'", "bash <<'EOF'\nnpx prettier --write ugly.ts\nEOF",
                    "npx prettier --write \\\n  ugly.ts"]:
            self.assertEqual(self.kinds(cmd, self.styled), ["unclean"], cmd)

    def test_not_writing_calls_pass(self):
        for cmd in ["npx prettier --check ugly.ts", "npx prettier --list-different .", "npx prettier ugly.ts",
                    "npx eslint ugly.ts", "npx eslint --fix-dry-run ugly.ts", "black --check ugly.py", "black --diff .",
                    "black --version", "black - < ugly.py", "ruff format --check .", "ruff format --diff ugly.py",
                    "ruff check .", "ruff check --fix --diff ugly.py", "biome check .", "biome format .",
                    "dprint check", "npx prettier --version"]:
            self.assertEqual(self.kinds(cmd, self.styled), [], cmd)

    def test_mentions_pass(self):
        for cmd in ['echo "npx prettier --write ugly.ts"', 'git commit -m "npx prettier --write ugly.ts"',
                    "rg 'prettier --write' .", "echo npx prettier --write ugly.ts", "# npx prettier --write ugly.ts",
                    "ls  # npx prettier --write ugly.ts", "cat > n.md <<'EOF'\nnpx prettier --write ugly.ts\nEOF",
                    "grep -n 'black .' x", "printf '%s' 'a; npx prettier --write .'"]:
            self.assertEqual(self.kinds(cmd, self.styled), [], cmd)

    def test_repo_scripts_and_language_formatters_pass(self):
        for cmd in ["npm run format", "pnpm format", "yarn format", "bun run format", "npm run lint -- --fix",
                    "gofmt -w .", "go fmt ./...", "rustfmt src/main.rs", "cargo fmt", "make format", "pre-commit run -a"]:
            self.assertEqual(self.kinds(cmd, self.styled), [], cmd)
        self.assertEqual(self.kinds("pnpm prettier --write a.ts", self.scripted), [])     # 스크립트 이름이다
        self.assertEqual(self.kinds("npx prettier --write a.ts", self.scripted), ["noconfig"])

    def test_tool_not_installed_passes(self):
        self.assertEqual(self.kinds("prettier --write a.ts", self.notool), [])
        self.assertEqual(self.kinds("npx prettier --write .", self.notool), ["wide"])     # 1 은 도구 없이도 본다
        self.assertEqual(self.kinds("biome check --write clean.ts", self.styled), [])     # biome 은 검사하지 않음

    def test_budget_spent_passes(self):
        h._deadline[0] = 0.0
        self.assertEqual(self.kinds("npx prettier --write ugly.ts", self.styled), [])


class Fetch(Base):
    """검사 도구가 설치돼 있지 않아 커밋된 판을 볼 수 없을 때, 레지스트리에서 받아 실행하는 꼴은 막는다."""

    def runs(self, cmd, cwd=None):
        return [(p[0], p[4], p[5]) for p in h.check_text(cmd, cwd or self.notool)]

    def test_registry_runners_are_denied(self):
        for cmd, runner in [
                ("npx prettier --write a.ts", "npx"), ("npx -y prettier@3 --write a.ts", "npx"),
                ("npx --yes --package prettier prettier --write a.ts", "npx"),
                ("npm exec -- prettier --write a.ts", "npm exec"), ("npm x prettier -- --write a.ts", "npm x"),
                ("pnpm dlx prettier --write a.ts", "pnpm dlx"), ("pnpx prettier --write a.ts", "pnpx"),
                ("yarn dlx prettier --write a.ts", "yarn dlx"), ("bunx prettier --write a.ts", "bunx"),
                ("bun x prettier -w a.ts", "bun x"), ("npx eslint --fix a.ts", "npx"),
                ("npx @biomejs/biome check --write a.ts", "npx"), ("npx dprint fmt a.ts", "npx"),
                ("uvx black b.py", "uvx"), ("uvx ruff format b.py", "uvx"), ("uv tool run ruff check --fix b.py", "uv tool run"),
                ("pipx run black b.py", "pipx run"), ("FOO=1 timeout 60 npx prettier --write a.ts", "npx"),
                ("npm test && npx prettier --write a.ts", "npx"), ("bash -lc 'npx prettier --write a.ts'", "npx"),
                ("cd / && cd %s && npx prettier --write a.ts" % self.notool, "npx"),
                # 받지 않게 하는 옵션을 주어도 캐시(~/.npm/_npx)에 받아 둔 판으로 다시 쓴다(2026-12-11 확인)
                ("npx --no-install prettier --write a.ts", "npx"), ("npx --no prettier --write a.ts", "npx"),
                ("npx --yes=false prettier --write a.ts", "npx"), ("npx --no-yes prettier --write a.ts", "npx"),
                ("npm exec --no-install -- prettier --write a.ts", "npm exec"),
                ("npm exec --no -- prettier --write a.ts", "npm exec"), ("npm x --yes=false -- prettier --write a.ts", "npm x")]:
            target = "b.py" if cmd.endswith(".py") else "a.ts"
            self.assertEqual(self.runs(cmd), [("fetch", target, runner)], cmd)
        # 커밋된 판이 깨끗해도 볼 수 없었으니 막는다
        self.assertEqual(self.runs("npx prettier --write clean.ts"), [("fetch", "clean.ts", "npx")])
        # 설치본이 있는 저장소의 biome 은 검사하지 않지만, 설치본이 없으면 같은 규칙을 따른다
        self.assertEqual(self.runs("npx @biomejs/biome check --write clean.ts", self.styled), [("fetch", "clean.ts", "npx")])

    def test_installed_tools_pass(self):
        for cmd in ["prettier --write a.ts", "./node_modules/.bin/prettier --write a.ts",
                    "pnpm exec prettier --write a.ts", "yarn exec prettier --write a.ts", "yarn prettier --write a.ts",
                    "eslint --fix a.ts", "black b.py", "python3 -m black b.py", "uv run black b.py",
                    "poetry run black b.py", "ruff format b.py",
                    "npx prettier --write new.ts",          # HEAD 에 없는 새 파일
                    "npx prettier --write $FILE",           # 모르는 인자
                    "npx prettier --check a.ts"]:           # 쓰지 않는 호출
            self.assertEqual(self.runs(cmd), [], cmd)
        # 설치본이 있으면 지금처럼 커밋된 판을 검사한다
        self.assertEqual(self.runs("npx prettier --write clean.ts", self.styled), [])
        self.assertEqual(self.runs("pnpm dlx prettier --write ugly.ts", self.styled), [("unclean", "ugly.ts", None)])
        # 설정이 없으면 설정 없음으로만 막는다
        self.assertEqual(self.kinds("npx eslint --fix a.ts", self.bare), ["noconfig"])


class Directory(Base):
    """명령이 도는 폴더."""

    def test_cd_follows(self):
        self.assertEqual(self.kinds("cd %s && npx prettier --write a.ts" % self.bare, self.styled), ["noconfig"])
        self.assertEqual(self.kinds("cd %s && npx prettier --write clean.ts" % self.styled, self.bare), [])
        self.assertEqual(self.kinds("cd server/api; npx prettier --write cicd.test.ts", self.styled), ["unclean"])
        self.assertEqual(self.kinds("pushd server/api && npx prettier --write cicd.test.ts", self.styled), ["unclean"])
        self.assertEqual(self.kinds("pnpm -C server/api exec prettier --write cicd.test.ts", self.styled), ["unclean"])

    def test_subshell_does_not_leak(self):
        cmd = "(cd %s && true) && npx prettier --write ugly.ts" % self.bare
        self.assertEqual(self.kinds(cmd, self.styled), ["unclean"])
        cmd = "(cd %s && npx prettier --write a.ts) && npx prettier --write clean.ts" % self.bare
        self.assertEqual(self.kinds(cmd, self.styled), ["noconfig"])

    def test_unknown_directory_passes(self):
        self.assertEqual(self.kinds("cd $DIR && npx prettier --write ugly.ts", self.plain), [])
        self.assertEqual(self.kinds("cd - && npx prettier --write ugly.ts", self.styled), [])
        self.assertEqual(self.kinds("cd nowhere && npx prettier --write ugly.ts", self.styled), [])
        self.assertEqual(self.kinds("npx prettier --write $FILES", self.styled), [])
        self.assertEqual(self.kinds("npx prettier --write ugly.ts", None), [])


class Hook(Base):
    """훅 입출력(Claude Code · Codex)."""

    def run_hook(self, payload, env=None):
        e = dict(os.environ, **(env or {}))
        out = subprocess.run([sys.executable, SCRIPT], input=json.dumps(payload) if isinstance(payload, dict)
                             else payload, capture_output=True, text=True, env=e, timeout=30)
        self.assertEqual(out.returncode, 0)
        return json.loads(out.stdout) if out.stdout else None

    def payload(self, cmd, cwd=None, tool="Bash", **extra):
        return dict({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd or self.styled,
                     "tool_input": {"command": cmd}}, **extra)

    def test_deny_output(self):
        out = self.run_hook(self.payload(Incident.CMD))
        spec = out["hookSpecificOutput"]
        self.assertEqual(set(spec), {"hookEventName", "permissionDecision", "permissionDecisionReason"})
        self.assertEqual((spec["hookEventName"], spec["permissionDecision"]), ("PreToolUse", "deny"))
        reason = spec["permissionDecisionReason"]
        for part in ["이 파일은 원래 prettier 서식을 따르지 않아", "4,000줄", "바꾼 줄만 손으로 맞추세요",
                     "server/api/cicd.test.ts", "server/api/referenceKeysDeploy.test.ts"]:
            self.assertIn(part, reason)

    def test_other_reasons(self):
        reason = self.run_hook(self.payload("npx prettier --write a.ts", self.bare))["hookSpecificOutput"][
            "permissionDecisionReason"]
        self.assertIn("prettier 설정이 없어", reason)
        reason = self.run_hook(self.payload("npx prettier --write ."))["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("바꾼 파일만 이름으로 주세요", reason)

    def test_fetch_reason(self):
        reason = self.run_hook(self.payload("npx prettier --write a.ts", self.notool))["hookSpecificOutput"][
            "permissionDecisionReason"]
        self.assertIn("이 저장소에 prettier가 설치돼 있지 않아 원래 서식을 확인할 수 없고, npx 가 새로 받아 파일을 다시 씁니다",
                      reason)
        self.assertIn("- a.ts (저장소 %s)" % self.notool, reason)
        reason = self.run_hook(self.payload("uvx black b.py", self.notool))["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("black이 설치돼 있지 않아", reason)
        self.assertIn("uvx 가 새로 받아", reason)
        self.assertIn("설치된 black 으로 돌리면", reason)
        reason = self.run_hook(self.payload("npx --no-install prettier --write a.ts", self.notool))[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("설치본이 없으면 npx 는 캐시 판으로도 다시 씁니다", reason)
        reason = self.run_hook(self.payload("npm exec --no -- prettier --write a.ts", self.notool))[
            "hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("설치본이 없으면 npm exec 은 캐시 판으로도 다시 씁니다", reason)
        self.assertNotIn("캐시 판", self.run_hook(self.payload("pnpm dlx prettier --write a.ts", self.notool))[
            "hookSpecificOutput"]["permissionDecisionReason"])

    def test_pass_outputs_nothing(self):
        self.assertIsNone(self.run_hook(self.payload("npx prettier --write server/api/clean.test.ts")))
        self.assertIsNone(self.run_hook(self.payload("npx prettier --write ugly.ts", tool="apply_patch")))
        self.assertIsNone(self.run_hook(self.payload("npx prettier --write ugly.ts", tool="Write")))
        self.assertIsNone(self.run_hook(self.payload("npx prettier --write ugly.ts", tool="mcp__x__run")))
        self.assertIsNone(self.run_hook(dict(self.payload("npx prettier --write ugly.ts"),
                                             hook_event_name="PostToolUse")))
        self.assertIsNone(self.run_hook("not json"))
        self.assertIsNone(self.run_hook(self.payload("npx prettier --write ugly.ts"),
                                        env={"FORMATTER_GUARD_BUDGET": "0"}))

    def test_codex_payloads(self):
        base = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.plain}
        argv = dict(base, tool_input={"command": ["bash", "-lc", "npx prettier --write ugly.ts"], "workdir": self.styled})
        self.assertEqual(self.run_hook(argv)["hookSpecificOutput"]["permissionDecision"], "deny")
        code = dict(base, tool_name="exec", tool_input={"code": 'await tools.exec({cmd: "npx prettier --write ugly.ts"})',
                                                        "workdir": self.styled})
        self.assertEqual(self.run_hook(code)["hookSpecificOutput"]["permissionDecision"], "deny")


@unittest.skipUnless(os.environ.get("FORMATTER_GUARD_PRETTIER") or shutil.which("prettier"),
                     "실제 prettier 가 없다(FORMATTER_GUARD_PRETTIER 에 prettier 경로를 주면 돈다)")
class RealPrettier(unittest.TestCase):
    """실제 prettier 로 사고 원형을 돌린다. .prettierrc 는 있고 커밋된 파일은 그 서식이 아니다."""

    def test_incident_with_real_prettier(self):
        real = os.environ.get("FORMATTER_GUARD_PRETTIER") or shutil.which("prettier")
        tmp = os.path.realpath(tempfile.mkdtemp())
        try:
            repo = make_repo(os.path.join(tmp, "r"), {".prettierrc": '{ "printWidth": 80 }\n',
                                                      "server/api/cicd.test.ts": "const a = {b:1}\n",
                                                      "server/api/ok.test.ts": "const a = { b: 1 };\n"})
            shim = os.path.join(repo, "node_modules", ".bin", "prettier")
            write(shim, '#!/bin/sh\nexec "%s" "$@"\n' % real)     # npm 심은 자기 자리로 패키지를 찾아서 링크 대신 감싼다
            os.chmod(shim, 0o755)
            h._checked.clear()
            h._deadline[0] = float("inf")
            self.assertEqual([p[0] for p in h.check_text(Incident.CMD.replace(
                "server/api/referenceKeysDeploy.test.ts", "server/api/ok.test.ts"), repo)], ["unclean"])
            self.assertEqual(h.check_text("npx prettier --write server/api/ok.test.ts", repo), [])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
