#!/usr/bin/env python3
"""포매터가 바꾸지 않은 줄까지 다시 쓰지 못하게 막는 PreToolUse 훅 (Claude Code · Codex 공용, 2026-12-11).

2026-12-11 한 세션이 시험 파일 두 개에 `npx prettier --write` 를 돌렸다. 저장소에 .prettierrc 는 있었지만 그 파일들은 커밋된
판부터 서식을 따르지 않았고(같은 폴더 .ts 162개 중 141개가 그랬다) 파일 전체가 다시 쓰여 약 4,000줄이 바뀌었다. 되살리는 데
3-way merge 와 충돌 8곳 정리가 들었다. "설정이 있는가"만 봐서는 못 막는다. "고칠 파일이 원래 그 서식을 따르는가"를 본다
(rules/verification.md: 같은 지적은 기계로 판정할 수 있으면 훅으로).

무엇을 포매터 쓰기 명령으로 보나
- prettier --write · -w, eslint --fix, biome format · check · lint 의 --write · --fix · --apply · --apply-unsafe,
  black(--check · --diff 없이), ruff format(--check · --diff 없이), ruff check --fix · --fix-only, dprint fmt.
- 직접 부른 것, 경로로 부른 것(node_modules/.bin/prettier · node …/prettier.cjs), 실행기를 거친 것(npx · npm exec · pnpm exec ·
  pnpm dlx · pnpm <도구> · yarn · yarn dlx · bunx · bun x · uvx · uv run · poetry run · pipx run · pdm run · python -m),
  감싸는 명령(sudo · env · time · timeout · nice · xargs · find -exec) 뒤도 본다. 버전을 붙인 이름(prettier@3 · @biomejs/biome)도 같다.
- && · || · ; · | · 줄바꿈 · ( ) · $( ) · 백틱으로 이어진 명령을 모두 본다. bash -c · sh -c · npx -c 의 안쪽 글도 본다.
- 따옴표 안 글, 셸 주석, 파일에 쓰는 heredoc 본문은 명령으로 보지 않는다. 셸에 넘기는 heredoc(bash <<EOF) 본문은 본다.
- 보지 않는 것: gofmt · rustfmt · cargo fmt · go fmt 같은 언어 표준 포매터, package.json 스크립트(npm run format · pnpm format ·
  yarn lint), make · just · pre-commit 처럼 저장소가 정해 둔 명령, 파일을 고치는 도구(apply_patch · Write · Edit)와 MCP 도구.

어떻게 판정하나 (git 저장소 안만 본다)
1. 고칠 대상을 뽑는다. 폴더 · glob 을 주었거나 파일 인자가 없으면(xargs · find 로 넘기는 것 포함) 막는다. 바꾼 파일만
   이름으로 주라고 안내한다.
2. 파일마다 그 자리에서 저장소 뿌리(.git 이 있는 폴더)까지 올라가며 설정 파일을 찾는다. 설정이 아예 없으면 막는다.
   명령에 설정 파일을 직접 준 것(--config · --config-path · eslint -c)은 설정이 있는 것으로 보고 그 설정으로 3을 본다.
   prettier: .prettierrc* · prettier.config.* · package.json "prettier"
   eslint: eslint.config.* · .eslintrc* · package.json "eslintConfig"
   biome: biome.json · biome.jsonc
   black: pyproject.toml [tool.black]
   ruff: ruff.toml · .ruff.toml · pyproject.toml [tool.ruff] · [tool.ruff.*]
   dprint: dprint.json · .dprint.json · dprint.jsonc · .dprint.jsonc
3. 파일마다 커밋된 판(git show HEAD:<경로>)을 표준 입력으로 넣고 저장소 뿌리에서 저장소 안 경로로 검사한다. 저장소 설정과
   .prettierignore 가 그대로 적용된다. 하나라도 서식을 따르지 않으면 막는다.
   prettier --check --stdin-filepath <경로>
   eslint --fix-dry-run --format json --stdin --stdin-filename <경로> (고친 결과 output 이 나오면 따르지 않음)
   black --check --stdin-filename <경로> -
   ruff format --check --stdin-filename <경로> -
   ruff check --fix-only --stdin-filename <경로> - (stdout 의 고친 원문이 커밋된 판과 다르면 따르지 않음)
   biome · dprint 는 검사하지 않는다(1 · 2 만 본다).
   검사 도구는 설치된 것만 쓴다: 저장소 안 node_modules/.bin · .venv/bin · venv/bin, 그다음 PATH. npx · uvx 처럼 내려받을 수 있는
   실행기는 부르지 않는다.
4. 검사 도구가 설치돼 있지 않아 커밋된 판을 볼 수 없는데, 명령이 레지스트리에서 받아 실행하는 꼴이면 막는다.
   npx · npm exec · npm x · pnpm dlx · pnpx · yarn dlx · bunx · bun x · uvx · uv tool run · pipx run 이 그렇다(npm 은 표준 입력이
   TTY 가 아니면 묻지 않고 받는다). npx · npm exec · npm x 는 --no · --no-install · --yes=false 를 주어도 막는다. 받지는 않아도
   캐시(~/.npm/_npx)에 받아 둔 판으로 파일을 다시 쓰기 때문이다(2026-12-11 확인).
   설치본을 부르는 명령(prettier · node_modules/.bin/prettier · pnpm exec · yarn exec · uv run · poetry run)은 통과한다.
   biome · dprint 도 설치본이 없으면 같은 규칙을 따른다.
5. 통과: 새 파일(HEAD 에 없음), 커밋된 판이 이미 깨끗한 파일, 4가 아닌데 검사 도구를 못 찾았거나 검사가 실패 · 시간 초과한
   파일. 폴더를 모르거나(cd 인자에 변수 등) git 저장소 밖이거나 훅이 고장 나도 통과한다. 훅 때문에 일이 멈추지 않게 한다.
- 명령이 도는 폴더: 훅 입력의 cwd(Codex 는 tool_input.workdir)에서 시작해 cd · pushd 를 차례로 따른다. ( ) · $( ) 안의 cd 는
  밖으로 새지 않는다. cd 인자에 변수 · 치환이 있거나(HOME 은 푼다) cd - · popd 이거나 없는 폴더면 폴더를 모른다고 본다.
  pnpm -C · --dir, yarn --cwd, npm --prefix, uv --directory, env -C 도 따른다.
- 막을 때는 permissionDecision deny 와 이유를 낸다. 통과할 때는 아무것도 내지 않는다(평소 권한 판정을 따른다).

  echo '{"hook_event_name":"PreToolUse","tool_name":"Bash","cwd":"/tmp/x","tool_input":{"command":"npx prettier --write a.ts"}}' \\
    | python3 formatter_guard.py

명령 글을 읽는 부분(heredoc 빼기, 따옴표 가리기, Codex 입력 모양)은 pr_merge_linear_check.py 의 것을 그대로 쓴다.
환경 변수: FORMATTER_GUARD_BUDGET(검사에 쓸 초, 기본 20). Python 3.9 에서도 돈다(Codex 와 데스크톱 앱이 시스템 python3 로 부른다).
"""
import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
try:
    from pr_merge_linear_check import command_texts, mask_quotes, strip_heredocs
except Exception:  # noqa: BLE001  읽기 도구를 못 부르면 언제나 통과
    command_texts = None

MAX_DEPTH = 3
CHECK_TIMEOUT = 8
MAX_FILES = 40
INCIDENT = "2026-12-11 시험 파일 4,000줄 사고"
SEPARATORS = set(";&|\n()`")
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SHELL_WORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time"}
WRAPPERS = {"sudo", "command", "builtin", "nohup", "exec", "caffeinate", "corepack", "chronic"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
SKIP_TOOLS = {"apply_patch", "write", "edit", "multiedit", "notebookedit", "read"}
PYTHON = re.compile(r"python(?:\d+(?:\.\d+)*)?\Z")
REDIRECT = re.compile(r"\d*(?:>>?|<<?|&>>?|>&|<&|>\|)(.*)\Z", re.S)

CONFIG_NAMES = {
    "prettier": [".prettierrc", ".prettierrc.*", "prettier.config.*"],
    "eslint": ["eslint.config.*", ".eslintrc", ".eslintrc.*"],
    "biome": ["biome.json", "biome.jsonc"],
    "black": [],
    "ruff": ["ruff.toml", ".ruff.toml"],
    "dprint": ["dprint.json", ".dprint.json", "dprint.jsonc", ".dprint.jsonc"],
}
PACKAGE_KEY = {"prettier": "prettier", "eslint": "eslintConfig"}
PYPROJECT = {"black": re.compile(r"^\s*\[\s*tool\.black\s*\]", re.M),
             "ruff": re.compile(r"^\s*\[\s*tool\.ruff\s*(?:\.|\])", re.M)}
WHERE = {
    "prettier": ".prettierrc* · prettier.config.* · package.json \"prettier\"",
    "eslint": "eslint.config.* · .eslintrc* · package.json \"eslintConfig\"",
    "biome": "biome.json · biome.jsonc",
    "black": "pyproject.toml [tool.black]",
    "ruff": "ruff.toml · .ruff.toml · pyproject.toml [tool.ruff]",
    "dprint": "dprint.json · .dprint.json · dprint.jsonc · .dprint.jsonc",
}
NODE_TOOLS = {"prettier", "eslint", "biome", "dprint"}
# 명령에 설정 파일을 직접 주는 옵션
CONFIG_FLAGS = {"prettier": {"--config"}, "eslint": {"-c", "--config"}, "biome": {"--config-path"},
                "black": {"--config"}, "ruff": {"--config"}, "dprint": {"-c", "--config"}}
# 값을 하나 받는 포매터 옵션. 값을 고칠 파일로 잘못 보지 않게 건너뛴다
TOOL_VALUE_FLAGS = {"--config", "-c", "--config-path", "--ignore-path", "--log-level", "--loglevel", "--parser",
                    "--plugin", "--cache-location", "--cache-strategy", "--ext", "--rule", "--format", "-f",
                    "--output-file", "-o", "--max-warnings", "--resolve-plugins-relative-to", "--rulesdir", "--env",
                    "--global", "--parser-options", "-l", "--line-length", "-t", "--target-version", "--include",
                    "--exclude", "--extend-exclude", "--force-exclude", "--select", "--ignore", "--extend-select",
                    "--stdin-filepath", "--stdin-file-path", "--reporter", "--excludes", "--plugins",
                    "--required-version", "--python-cell-magics", "--workers", "-W", "--cache-dir", "--output-format"}
SUBCOMMAND_TOOLS = {"biome", "ruff", "dprint"}
WRITE_FLAGS = {"prettier": {"--write", "-w"}, "eslint": {"--fix"},
               "biome": {"--write", "--fix", "--apply", "--apply-unsafe"}}
# 설치본이 없으면 받아 둔 캐시 판으로도 실행하는 실행기. --no-install 등을 주어도 캐시 판을 쓴다
NPM_RUNNERS = {"npx", "npm exec", "npm x"}
# 읽을 때 받침으로 끝나는 도구 이름(조사를 이 · 으로 로 고른다)
FINAL_CONSONANT = {"black", "biome"}
GLOB_CHARS = "*?[{"

_deadline = [float("inf")]     # main 이 FORMATTER_GUARD_BUDGET 으로 정한다
_checked = {}


# ---------- 셸 글 나누기 ----------

def comment_free(text, masked):
    """셸 주석을 빈칸으로 바꾼 원문.

    mask_quotes 는 따옴표 안과 주석을 모두 x 로 가린다. 주석은 # 자리가 x 이고 바로 앞이 낱말 경계(빈칸 · ; & | ( 줄바꿈)다.
    따옴표 안의 # 는 앞 글자가 x(가려진 글자)나 따옴표라 주석으로 보지 않는다.
    """
    out, i, n = list(text), 0, len(text)
    while i < n:
        if text[i] == "#" and masked[i] == "x" and (i == 0 or masked[i - 1] in " \t\n;&|("):
            while i < n and text[i] != "\n":
                out[i] = " "
                i += 1
            continue
        i += 1
    return "".join(out)


def split_words(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()     # 짝이 맞지 않는 따옴표(치환의 앞뒤 조각)는 빈칸으로만 나눈다


def drop_redirects(words):
    out, skip = [], False
    for w in words:
        if skip:
            skip = False
            continue
        m = REDIRECT.match(w)
        if m:
            skip = m.group(1) == ""    # 대상이 다음 낱말이다(> out.log)
            continue
        out.append(w)
    return out


# ---------- 폴더 ----------

def has_unknown(word):
    word = word.replace("${HOME}", "").replace("$HOME", "")
    return "$" in word or "`" in word


def resolve(cwd, word):
    """낱말을 절대 경로로 바꾼다. 변수 · 치환이 남았거나 상대 경로인데 폴더를 모르면 None."""
    if has_unknown(word):
        return None
    word = os.path.expanduser(word.replace("${HOME}", "~").replace("$HOME", "~"))
    if not os.path.isabs(word):
        if not cwd:
            return None
        word = os.path.join(cwd, word)
    return os.path.normpath(word)


def change_dir(cwd, args):
    args = [a for a in args if a not in ("-L", "-P", "-e", "-@", "--")]
    if not args:
        return os.path.expanduser("~")
    if args[0] == "-":
        return None
    path = resolve(cwd, args[0])
    return path if path and os.path.isdir(path) else None


def git_root(path):
    while True:
        if os.path.exists(os.path.join(path, ".git")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def walk_up(start, root):
    """start 에서 root 까지(둘 다 포함) 올라가는 폴더들."""
    path = start
    while True:
        yield path
        parent = os.path.dirname(path)
        if path == root or parent == path:
            return
        path = parent


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def is_package_script(name, cwd):
    if not cwd:
        return False
    for folder in walk_up(cwd, git_root(cwd)):
        pkg = os.path.join(folder, "package.json")
        if os.path.isfile(pkg):
            scripts = read_json(pkg).get("scripts")
            return isinstance(scripts, dict) and name in scripts
    return False


def config_here(tool, folder):
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    for pattern in CONFIG_NAMES[tool]:
        if any(fnmatch.fnmatchcase(n, pattern) for n in names):
            return True
    if tool in PACKAGE_KEY and "package.json" in names:
        if PACKAGE_KEY[tool] in read_json(os.path.join(folder, "package.json")):
            return True
    if tool in PYPROJECT and "pyproject.toml" in names:
        try:
            with open(os.path.join(folder, "pyproject.toml"), encoding="utf-8") as f:
                if PYPROJECT[tool].search(f.read()):
                    return True
        except (OSError, UnicodeDecodeError):
            pass
    return False


def has_config(tool, start, root):
    return any(config_here(tool, folder) for folder in walk_up(start, root))


# ---------- 명령 풀기 ----------

def skip_options(words, i, value_flags=(), dir_flags=(), cwd=None):
    """i 부터 옵션을 건너뛴다. 폴더를 바꾸는 옵션은 따른다. (다음 위치, 폴더)."""
    while i < len(words):
        w = words[i]
        if w == "--":
            return i + 1, cwd
        if not w.startswith("-") or w == "-":
            break
        name, eq, value = w.partition("=")
        if name in dir_flags:
            if eq:
                cwd = change_dir(cwd, [value])
            elif i + 1 < len(words):
                cwd = change_dir(cwd, [words[i + 1]])
                i += 1
        elif name in value_flags and not eq:
            i += 1
        i += 1
    return i, cwd


def strip_wrappers(words, cwd):
    """명령 앞의 셸 낱말 · 환경 변수 지정 · 감싸는 명령을 벗긴다. (남은 낱말, 폴더, xargs 를 거쳤는가)."""
    i, piped = 0, False
    while i < len(words):
        w = words[i]
        base = os.path.basename(w)
        if ASSIGN.match(w) or w in SHELL_WORDS or base in WRAPPERS:
            i += 1
        elif base == "env":
            i, cwd = skip_options(words, i + 1, {"-u", "--unset", "-S", "--split-string"}, {"-C", "--chdir"}, cwd)
            while i < len(words) and ASSIGN.match(words[i]):
                i += 1
        elif base == "timeout":
            i, _ = skip_options(words, i + 1, {"-s", "--signal", "-k", "--kill-after"})
            i += 1      # 시간
        elif base == "nice":
            i, _ = skip_options(words, i + 1, {"-n", "--adjustment"})
        elif base == "xargs":
            piped = True
            i, _ = skip_options(words, i + 1, {"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a", "--max-args",
                                               "--max-procs", "--delimiter", "--arg-file"})
        else:
            break
    return words[i:], cwd, piped


def tool_name(word):
    if word.startswith("@") and "/" in word:
        word = word.split("/", 1)[1]        # @biomejs/biome@2 → biome@2
    word = os.path.basename(word).split("@", 1)[0]
    return re.sub(r"\.(?:c|m)?js\Z", "", word)


def unwrap(words, cwd, depth, problems):
    """실행기를 벗겨 (도구 이름, 인자, 폴더, 받아 실행하는 실행기 이름 또는 None) 을 돌려준다. 포매터 명령이 아니면 None.

    셸 -c · npx -c 처럼 안에 명령 글이 든 것은 여기서 따로 판정해 problems 에 더한다.
    """
    if not words:
        return None
    base = os.path.basename(words[0])
    rest = words[1:]
    if base in SHELLS:
        i, has_c = 0, False
        while i < len(rest) and rest[i].startswith("-") and rest[i] != "-":
            if not rest[i].startswith("--") and "c" in rest[i][1:]:
                has_c = True
            i += 1
        if has_c and i < len(rest) and depth < MAX_DEPTH:
            add(problems, check_text(rest[i], cwd, depth + 1))
        return None
    if base in ("npx", "bunx", "pnpx"):
        return run_package(rest, cwd, depth, problems, base)
    if base == "npm":
        i, cwd = skip_options(rest, 0, {"-w", "--workspace"}, {"--prefix", "-C"}, cwd)
        if i < len(rest) and rest[i] in ("exec", "x"):
            return run_package(rest[i + 1:], cwd, depth, problems, "npm " + rest[i])
        return None     # npm run 등은 저장소가 정한 스크립트다
    if base == "pnpm":
        i, cwd = skip_options(rest, 0, {"--filter", "-F", "--workspace", "--reporter", "--loglevel"},
                              {"-C", "--dir"}, cwd)
        if i >= len(rest):
            return None
        if rest[i] in ("exec", "dlx"):
            return run_package(rest[i + 1:], cwd, depth, problems, "pnpm dlx" if rest[i] == "dlx" else None)
        return script_or_bin(rest[i:], cwd)
    if base == "yarn":
        i, cwd = skip_options(rest, 0, set(), {"--cwd"}, cwd)
        if i >= len(rest):
            return None
        if rest[i] in ("dlx", "exec"):
            return run_package(rest[i + 1:], cwd, depth, problems, "yarn dlx" if rest[i] == "dlx" else None)
        return script_or_bin(rest[i + 1:] if rest[i] == "run" else rest[i:], cwd)
    if base == "bun":
        if rest and rest[0] == "x":
            return run_package(rest[1:], cwd, depth, problems, "bun x")
        if rest and rest[0] == "run":
            return script_or_bin(rest[1:], cwd)
        return None
    if base in ("uvx", "uv", "poetry", "pipx", "pdm", "rye", "hatch"):
        value = {"--with", "--python", "-p", "--extra", "--group", "--from", "--index", "--env-file", "--package",
                 "--spec", "--project", "-e", "--env"}
        i, cwd = skip_options(rest, 0, value, {"--directory", "-C"}, cwd)
        runner = "uvx" if base == "uvx" else None
        if base != "uvx":
            if base == "uv" and rest[i:i + 2] == ["tool", "run"]:
                i += 2
                runner = "uv tool run"
            elif i < len(rest) and rest[i] == "run":
                i += 1
                runner = "pipx run" if base == "pipx" else None
            else:
                return None
            i, cwd = skip_options(rest, i, value, {"--directory", "-C"}, cwd)
        return direct(rest[i:], cwd, runner)
    if PYTHON.match(base):
        i = 0
        while i < len(rest) and rest[i].startswith("-") and rest[i] != "-m":
            if rest[i] == "-c":
                return None
            i += 2 if rest[i] in ("-X", "-W") else 1
        if i + 1 < len(rest) and rest[i] == "-m":
            return direct(rest[i + 1:], cwd)
        return None
    if base == "node":
        i, _ = skip_options(rest, 0, {"-r", "--require", "--import", "--loader"})
        return direct(rest[i:], cwd)
    if base == "find":
        return run_find(rest, cwd, depth, problems)
    return direct(words, cwd)


def run_package(words, cwd, depth, problems, runner):
    """npx · npm exec · pnpm dlx · bunx 뒤. -c 로 준 명령 글은 따로 판정한다.

    runner 는 설치본이 없으면 레지스트리에서 받아 실행하는 실행기 이름(받지 않으면 None)이다. npx 의 --no-install 같은
    옵션은 보지 않는다(캐시 판으로 실행한다).
    """
    i = 0
    while i < len(words):
        w = words[i]
        if w == "--":
            i += 1
            break
        if not w.startswith("-"):
            break
        name, eq, value = w.partition("=")
        if name in ("-c", "--call"):
            script = value if eq else (words[i + 1] if i + 1 < len(words) else "")
            if script and depth < MAX_DEPTH:
                add(problems, check_text(script, cwd, depth + 1))
            return None
        if name in ("-p", "--package") and not eq:
            i += 1
        i += 1
    return direct(words[i:], cwd, runner)


def script_or_bin(words, cwd):
    """pnpm <이름> · yarn <이름> · bun run <이름>: package.json 스크립트면 저장소가 정한 것이라 통과, 아니면 도구로 본다."""
    if not words or is_package_script(words[0], cwd):
        return None
    return direct(words, cwd)


def run_find(words, cwd, depth, problems):
    """find … -exec <포매터> {} + : 파일은 find 가 넘기므로 찾기 시작하는 폴더를 인자로 본다."""
    roots = []
    for w in words:
        if w.startswith("-") or w in ("(", "!"):
            break
        roots.append(w)
    for i, w in enumerate(words):
        if w in ("-exec", "-execdir", "-ok", "-okdir"):
            end = i + 1
            while end < len(words) and words[end] not in (";", "+", "\\;", "\\"):
                end += 1
            inner = [x for x in words[i + 1:end] if x != "{}"]
            found = unwrap(strip_wrappers(inner, cwd)[0], cwd, depth, problems)
            if found:
                tool, args, run_cwd, runner = found
                return tool, args + (roots or ["."]), run_cwd, runner
    return None


def direct(words, cwd, runner=None):
    if not words:
        return None
    name = tool_name(words[0])
    if name not in CONFIG_NAMES:
        return None
    return name, words[1:], cwd, runner


# ---------- 포매터 판정 ----------

def positionals(args):
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            out.extend(args[i + 1:])
            break
        if a.startswith("-") and a != "-":
            if a.split("=", 1)[0] in TOOL_VALUE_FLAGS and "=" not in a:
                i += 1
        else:
            out.append(a)
        i += 1
    return out


def writing_label(tool, args):
    """파일을 고쳐 쓰는 호출이면 "prettier --write" 같은 이름표, 아니면 None."""
    flags = {a.split("=", 1)[0] for a in args if a.startswith("-")}
    pos = positionals(args)
    sub = pos[0] if pos and tool in SUBCOMMAND_TOOLS else None
    if tool in ("prettier", "eslint"):
        hit = sorted(flags & WRITE_FLAGS[tool])
        return "%s %s" % (tool, hit[0]) if hit else None
    if tool == "biome":
        hit = sorted(flags & WRITE_FLAGS["biome"])
        return "biome %s %s" % (sub, hit[0]) if sub in ("format", "check", "lint") and hit else None
    if tool == "black":
        return None if flags & {"--check", "--diff", "--version", "-h", "--help", "-c", "--code"} else "black"
    if tool == "ruff":
        if sub == "format":
            return None if flags & {"--check", "--diff"} else "ruff format"
        if "--diff" in flags or sub in ("rule", "config", "linter", "clean", "version", "server", "analyze", "help"):
            return None
        hit = sorted(flags & {"--fix", "--fix-only"})
        return "ruff check %s" % hit[0] if hit else None
    if tool == "dprint":
        return "dprint fmt" if sub == "fmt" else None
    return None


def config_args(tool, args, cwd):
    """명령에 직접 준 설정 옵션을 검사 명령에 넘길 꼴로. 값을 풀 수 없으면 None, 없으면 []."""
    out, i = [], 0
    while i < len(args):
        name, eq, value = args[i].partition("=")
        if name in CONFIG_FLAGS[tool]:
            if not eq:
                if i + 1 >= len(args):
                    return None
                value = args[i + 1]
                i += 1
            path = resolve(cwd, value)
            if tool == "ruff" and "=" in value:
                path = value        # ruff --config "line-length = 100" 같은 설정 값
            if not path:
                return None
            out += [name, path]
        i += 1
    return out


def targets(tool, args, cwd):
    """(고칠 파일 목록, 넓게 잡은 인자 [(인자, 폴더)]). 인자를 모르면(변수 · 모르는 폴더) 그 인자는 뺀다."""
    pos = positionals(args)
    if tool in SUBCOMMAND_TOOLS and pos:
        pos = pos[1:]
    if pos and all(p == "-" for p in pos):
        return [], []           # 표준 입력만 읽어 표준 출력으로 낸다
    files, wide = [], []
    for p in pos:
        if p == "-" or has_unknown(p):
            continue
        cut = min([p.index(c) for c in GLOB_CHARS if c in p] or [len(p)])
        if cut < len(p):
            path = resolve(cwd, os.path.dirname(p[:cut]) or ".")
            if path and os.path.isdir(path):
                wide.append((p, path))
            continue
        path = resolve(cwd, p)
        if not path:
            continue
        if os.path.isdir(path):
            wide.append((p, path))
        elif os.path.isfile(path) and path not in files:
            files.append(path)
    if not pos and cwd and os.path.isdir(cwd):
        wide.append(("(파일 인자 없음)", cwd))
    return files, wide


def find_bin(tool, start):
    """설치된 검사 도구. npx 처럼 파일 자리에서 파일 시스템 뿌리까지 올라가며 찾는다(작업 트리 밖의 node_modules 도 찾게)."""
    subdirs = [os.path.join("node_modules", ".bin")] if tool in NODE_TOOLS else \
        [os.path.join(".venv", "bin"), os.path.join("venv", "bin")]
    for folder in walk_up(start, None):
        for sub in subdirs:
            path = os.path.join(folder, sub, tool)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return shutil.which(tool)


def committed(root, path):
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    try:
        r = subprocess.run(["git", "-C", root, "show", "HEAD:" + rel], capture_output=True, timeout=CHECK_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def check_command(tool, label, binary, rel, extra):
    """(검사 명령, 판정 방식). 검사하지 않는 도구는 None."""
    if tool == "prettier":
        return [binary, "--check", "--stdin-filepath", rel] + extra, "exit"
    if tool == "black":
        return [binary, "--check", "--quiet", "--stdin-filename", rel] + extra + ["-"], "exit"
    if tool == "ruff" and label == "ruff format":
        return [binary, "format", "--check", "--quiet", "--stdin-filename", rel] + extra + ["-"], "exit"
    if tool == "ruff":
        return [binary, "check", "--fix-only", "--quiet", "--stdin-filename", rel] + extra + ["-"], "same"
    if tool == "eslint":
        return [binary, "--fix-dry-run", "--format", "json", "--stdin", "--stdin-filename", rel] + extra, "eslint"
    return None


def follows_style(tool, label, root, path, extra):
    """커밋된 판이 서식을 따르면 True, 따르지 않으면 False, 판정할 수 없으면(새 파일 · 도구 없음 · 오류) None."""
    key = (tool, label, root, path, tuple(extra))
    if key in _checked:
        return _checked[key]
    result = None
    rel = os.path.relpath(path, root)
    binary = find_bin(tool, os.path.dirname(path))
    if binary and time.monotonic() < _deadline[0] and check_command(tool, label, binary, rel, extra):
        source = committed(root, path)
        if source is not None:
            cmd, mode = check_command(tool, label, binary, rel, extra)
            timeout = max(1.0, min(CHECK_TIMEOUT, _deadline[0] - time.monotonic()))
            try:
                r = subprocess.run(cmd, cwd=root, input=source, capture_output=True, timeout=timeout)
            except (OSError, subprocess.SubprocessError):
                r = None
            if r is not None:
                if mode == "exit":
                    result = {0: True, 1: False}.get(r.returncode)
                elif mode == "same":
                    result = (r.stdout == source) if r.returncode == 0 and r.stdout else None
                elif mode == "eslint" and r.returncode in (0, 1):
                    try:
                        report = json.loads(r.stdout.decode("utf-8"))
                        fixed = report[0].get("output") if report else None
                        result = fixed is None or fixed.encode("utf-8") == source
                    except (ValueError, UnicodeDecodeError, AttributeError, IndexError, TypeError):
                        result = None
    _checked[key] = result
    return result


def judge(tool, args, cwd, piped, runner=None):
    """막을 일 목록. 항목은 (종류, 이름표, 도구, 저장소 뿌리, 대상, 받아 실행하는 실행기)."""
    label = writing_label(tool, args)
    if not label:
        return []
    extra = config_args(tool, args, cwd)
    if extra is None:
        return []
    files, wide = targets(tool, args, cwd)
    found = []
    for shown, path in wide:
        root = git_root(path)
        if root:
            shown = "(xargs 로 받는 파일)" if piped and shown == "(파일 인자 없음)" else shown
            found.append(("wide", label, tool, root, shown, None))
    for path in files[:MAX_FILES]:
        root = git_root(os.path.dirname(path))
        if not root:
            continue
        rel = os.path.relpath(path, root)
        if not extra and not has_config(tool, os.path.dirname(path), root):
            item = ("noconfig", label, tool, root, os.path.dirname(path), None)
        else:
            verdict = follows_style(tool, label, root, path, extra)
            if verdict is False:
                item = ("unclean", label, tool, root, rel, None)
            elif verdict is None and runner and not find_bin(tool, os.path.dirname(path)) \
                    and committed(root, path) is not None:
                item = ("fetch", label, tool, root, rel, runner)
            else:
                continue
        if item not in found:
            found.append(item)
    return found


# ---------- 명령 글 전체 ----------

def add(problems, items):
    problems.extend(p for p in items if p not in problems)


def check_text(text, base, depth=0):
    """명령 글 하나를 읽어 막을 일 목록을 돌려준다."""
    text = strip_heredocs((text or "").replace("\\\n", "  "))
    masked = mask_quotes(text)
    clean = comment_free(text, masked)
    cwd = os.path.normpath(base) if base and os.path.isdir(base) else None
    problems, stack, start = [], [], 0
    for i in range(len(masked) + 1):
        ch = masked[i] if i < len(masked) else "\n"
        if ch not in SEPARATORS:
            continue
        segment = clean[start:i]
        if segment.strip():
            cwd = run_segment(segment, cwd, depth, problems)
        if ch == "(":
            stack.append(cwd)
        elif ch == ")" and stack and i < len(masked):
            cwd = stack.pop()       # ( ) · $( ) 는 서브셸이라 안에서 옮긴 폴더가 밖으로 새지 않는다
        start = i + 1
    return problems


def run_segment(segment, cwd, depth, problems):
    """단순 명령 하나. 폴더를 바꾸는 명령이면 바뀐 폴더를, 아니면 그대로 돌려준다."""
    words, cwd2, piped = strip_wrappers(drop_redirects(split_words(segment)), cwd)
    if not words:
        return cwd
    head = words[0]
    if head in ("cd", "pushd"):
        return change_dir(cwd2, words[1:])
    if head == "popd":
        return None
    found = unwrap(words, cwd2, depth, problems)
    if found:
        tool, args, run_cwd, runner = found
        add(problems, judge(tool, args, run_cwd, piped, runner))
    return cwd


def reason(problems):
    lines = []
    unclean = [p for p in problems if p[0] == "unclean"]
    if unclean:
        tools = sorted({p[2] for p in unclean})
        lines.append("이 파일은 원래 %s 서식을 따르지 않아 정리하면 바꾸지 않은 줄까지 다시 쓰입니다(%s). 바꾼 줄만 손으로 맞추세요."
                     % (" · ".join(tools), INCIDENT))
        for _, label, tool, root, rel, _ in unclean:
            lines.append("- %s (저장소 %s, 커밋된 판을 %s 기준으로 검사)" % (rel, root, tool))
    fetch = [p for p in problems if p[0] == "fetch"]
    for tool, runner in sorted({(p[2], p[5]) for p in fetch}):
        cache = ""
        if runner in NPM_RUNNERS:
            cache = "설치본이 없으면 %s %s 캐시 판으로도 다시 씁니다(--no-install 을 주어도 같습니다). " \
                    % (runner, "는" if runner.endswith("x") else "은")
        lines.append("이 저장소에 %s%s 설치돼 있지 않아 원래 서식을 확인할 수 없고, %s %s 새로 받아 파일을 다시 씁니다. %s"
                     "바꾼 줄만 손으로 맞추세요. 저장소에 설치된 %s 돌리면 이 훅이 커밋된 판을 검사한 뒤 판정합니다."
                     % (tool, "이" if tool in FINAL_CONSONANT else "가", runner, "가" if runner.endswith("x") else "이",
                        cache, tool + (" 으로" if tool in FINAL_CONSONANT else " 로")))
        for p in fetch:
            if (p[2], p[5]) == (tool, runner):
                lines.append("- %s (저장소 %s)" % (p[4], p[3]))
    for _, label, tool, root, place, _ in [p for p in problems if p[0] == "noconfig"]:
        lines.append("이 저장소(%s)에는 %s 설정이 없어 `%s` 가 파일 전체를 다시 씁니다(%s). 저장소의 기존 모양대로 손으로 맞추세요. "
                     "찾은 설정 자리: %s 에서 저장소 뿌리까지의 %s. 포매터를 새로 들일 일이면 사용자에게 확인받고 설정 파일을 먼저 만드세요."
                     % (root, tool, label, INCIDENT, place, WHERE[tool]))
    wide = [p for p in problems if p[0] == "wide"]
    if wide:
        labels = sorted({p[1] for p in wide})
        shown = ", ".join("%s (저장소 %s)" % (p[4], p[3]) for p in wide)
        lines.append("`%s` 에 폴더 · glob 을 주거나 파일 이름을 주지 않으면 바꾸지 않은 파일까지 다시 쓰입니다(%s). "
                     "바꾼 파일만 이름으로 주세요(예: git diff --name-only 로 고른 파일). 그러면 이 훅이 파일마다 커밋된 판이 "
                     "서식을 따르는지 다시 봅니다. 걸린 인자: %s" % (" · ".join(labels), INCIDENT, shown))
    return "\n".join(lines)


def main():
    try:
        data = json.load(sys.stdin)
        if command_texts is None or data.get("hook_event_name", "PreToolUse") != "PreToolUse":
            return 0
        name = str(data.get("tool_name") or "")
        if name.lower() in SKIP_TOOLS or name.startswith("mcp__"):
            return 0
        try:
            budget = float(os.environ.get("FORMATTER_GUARD_BUDGET", "20"))
        except ValueError:
            budget = 20.0
        _deadline[0] = time.monotonic() + budget
        texts, base = command_texts(data)
        problems = []
        for t in texts:
            add(problems, check_text(t, base))
        if not problems:
            return 0
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": reason(problems)}}
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    except Exception:  # noqa: BLE001  훅 고장은 언제나 통과
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
