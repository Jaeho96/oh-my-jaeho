#!/usr/bin/env python3
"""요청서의 model · effort 와 대상 세션 상태 줄이 다르면 herdr agent prompt 를 막는 PreToolUse 훅 (2026-12-13).

다른 세션에 일을 맡길 때 받는 세션의 모델 · effort 를 일에 맞추지 않은 일이 세 번 지적됐다(12/2 · 12/12 · 12/13).
"맡기기 전에 세션 모델을 맞춘다"는 규칙 문장으로는 막지 못해 훅으로 판정한다(rules/verification.md: 같은 지적은
기계로 판정할 수 있으면 훅으로).

무엇을 보나
- Bash 명령 안의 `herdr agent prompt <대상> <글>` 을 찾는다. 앞에 `herdr --machine <이름>`(--session · --remote 도)이
  붙은 것, && · || · ; · | · 줄바꿈 · ( ) · $( ) 로 이어진 것, env · sudo · timeout 같은 감싸는 명령 뒤, bash -c 안쪽도 본다.
- 따옴표 안 글, 셸 주석, 파일에 쓰는 heredoc 본문은 명령으로 보지 않는다(echo "herdr agent prompt …" 는 넘긴다).
- 글 안에서 공유 위키 `raw/<파일>.md`(personal/raw/ 포함)를 찾는다. 없으면 통과한다(짧은 덧붙임 등).
  여러 개면 이름에 `-handoff-` 가 든 것을 모두 요청서로 보고, 하나도 없으면 첫 번째를 요청서로 본다.

어떻게 판정하나 (하나라도 걸리면 막는다)
1. 요청서 이름에 셸 변수($)가 있거나, 글에 셸 변수가 있는데 raw 참조가 보이지 않거나, 요청서 파일이 아직 없으면 막는다.
   이 훅은 명령이 돌기 전에 요청서를 읽는다. 같은 명령 안에서 heredoc 으로 요청서를 쓰고 바로 $F 로 보내면 판정할 수 없다.
2. 요청서 frontmatter 에 `model:` · `effort:` 가 없거나 비어 있으면 막는다.
3. 대상 세션 상태 줄을 `herdr [--machine <이름>] pane read <대상> --lines 16` 으로 읽는다.
   Claude 는 "Opus 5.5 xhigh", Codex 는 "GPT-6.3-Astra high · Context" 모양이다. 마지막에 나온 것을 쓴다.
   모델은 계열(opus · sonnet · haiku · fable · astra 등)로, effort 는 글자 그대로 비교한다. 요청서 model 은 "opus" ·
   "claude-opus-5-5" · "Opus 5.5" · "gpt-6.3-astra" 를 모두 받는다. 다르면 막고 지금 값과 요청서 값을 함께 보여 준다.
4. 상태 줄을 읽지 못하면 막는다. 명령 안에 셸 주석 `# model-check-skip: <이유>` 가 있으면 이 경우만 통과시키고 이유를
   stderr 에 남긴다. 이유가 비면 막는다. 1 · 2 · 3 의 다름은 이 주석으로 넘기지 않는다.
- 막을 때는 permissionDecision deny 와 이유를 내고 0 으로 끝난다. 통과할 때는 아무것도 내지 않는다.
- 훅 자체 오류(예외)는 막지 않고 통과시키되 stderr 에 남긴다. 훅 버그로 모든 위임이 멈추지 않게 한다.

  echo '{"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"herdr agent prompt w1:p1 \\"공유 위키 raw/x.md 을 읽고 진행해줘\\""}}' \\
    | python3 handoff_model_guard.py

명령 글을 읽는 부분(heredoc 빼기, 따옴표 가리기, Codex 입력 모양)은 pr_merge_linear_check.py 의 것을 그대로 쓴다.
환경 변수: HANDOFF_MODEL_GUARD_HERDR(herdr 실행 파일, 기본 herdr. 시험이 가짜로 바꿔 낀다),
HANDOFF_MODEL_GUARD_WIKI(공유 위키 폴더, 기본 ~/Documents/Obsidian Vault/LLM Wiki).
Python 3.9 에서도 돈다(데스크톱 앱이 시스템 python3 로 부른다).
"""
import json
import os
import re
import shlex
import subprocess
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
try:
    from pr_merge_linear_check import command_texts, mask_quotes, strip_heredocs
except Exception:  # noqa: BLE001  읽기 도구를 못 부르면 남기고 통과
    command_texts = None

DEFAULT_WIKI = "~/Documents/Obsidian Vault/LLM Wiki"
READ_TIMEOUT = 10
MAX_DEPTH = 3
SEPARATORS = set(";&|\n()`")
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SHELL_WORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time"}
WRAPPERS = {"sudo", "command", "builtin", "nohup", "exec", "caffeinate", "chronic"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# herdr 전역 옵션(값 하나). 상태 줄을 읽을 때도 그대로 넘긴다
GLOBAL_OPTIONS = {"--machine", "--session", "--remote"}
# agent prompt 의 값 받는 옵션
PROMPT_VALUE_OPTIONS = {"--until", "--timeout"}

# raw 참조: 공유 위키 raw/ 또는 personal/raw/ 아래 .md. 앞 경로(절대 경로 · LLM Wiki/)는 버린다
RAW_REF = re.compile(r"(?<![\w.-])((?:personal/)?raw/[^\s\"'`<>|;&()]+?\.md)(?![\w.-])")
RAW_VARIABLE = re.compile(r"(?<![\w.-])(?:personal/)?raw/[^\s\"'<>|;&]*[$`]")
SHELL_VARIABLE = re.compile(r"\$(?:[A-Za-z_{(]|\d)|`")
SKIP = re.compile(r"#[ \t]*model-check-skip[ \t]*:?[ \t]*([^\n]*)")

CLAUDE_STATUS = re.compile(r"\b(Opus|Sonnet|Haiku|Fable)[ \t]+\d+(?:\.\d+)*[ \t]+(low|medium|high|xhigh|max)\b")
CODEX_STATUS = re.compile(r"\b(GPT-[A-Za-z0-9.\-]+)[ \t]+(minimal|low|medium|high|xhigh|max)[ \t]+·[ \t]+Context\b")
CLAUDE_FAMILIES = ("opus", "sonnet", "haiku", "fable")
SET_MODEL = "python3 ~/.claude/orchestrator-tools/set_model.py"


def log(msg):
    sys.stderr.write("handoff_model_guard: %s\n" % msg)


# ---------- 셸 글 나누기 ----------

def comment_free(text, masked):
    """셸 주석을 빈칸으로 바꾼 원문. 따옴표 안의 # 는 앞 글자가 가려진 x 라 주석으로 보지 않는다."""
    out, i, n = list(text), 0, len(text)
    while i < n:
        if text[i] == "#" and masked[i] == "x" and (i == 0 or masked[i - 1] in " \t\n;&|("):
            while i < n and text[i] != "\n":
                out[i] = " "
                i += 1
            continue
        i += 1
    return "".join(out)


def comments(text, masked):
    """셸 주석 글 목록(# 부터 줄 끝)."""
    found, i, n = [], 0, len(text)
    while i < n:
        if text[i] == "#" and masked[i] == "x" and (i == 0 or masked[i - 1] in " \t\n;&|("):
            j = text.find("\n", i)
            j = n if j < 0 else j
            found.append(text[i:j])
            i = j
            continue
        i += 1
    return found


def split_words(segment):
    """낱말로 나눈다. "raw/$(basename $P)" · "raw/`date`" 처럼 치환에서 잘려 큰따옴표가 열린 채 끝나면 닫아서 읽는다.

    닫을 때 백틱을 하나 남겨 두어, 잘린 자리에 치환이 있었다는 것을 판정이 셸 변수로 보게 한다.
    """
    for tail in ("", '`"', "'"):
        try:
            return shlex.split(segment + tail)
        except ValueError:
            continue
    return segment.split()


def strip_wrappers(words):
    i = 0
    while i < len(words):
        w = words[i]
        base = os.path.basename(w)
        if ASSIGN.match(w) or w in SHELL_WORDS or base in WRAPPERS:
            i += 1
        elif base == "env":
            i += 1
            while i < len(words) and (ASSIGN.match(words[i]) or words[i].startswith("-")):
                i += 2 if words[i] in ("-u", "--unset", "-C", "--chdir") else 1
        elif base == "timeout":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-s", "--signal", "-k", "--kill-after") else 1
            i += 1      # 시간
        elif base == "nice":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-n", "--adjustment") else 1
        else:
            break
    return words[i:]


def find_prompts(text, depth=0):
    """명령 글에서 herdr agent prompt 호출을 찾는다. [(전역 옵션 목록, 대상, 글)]."""
    text = strip_heredocs((text or "").replace("\\\n", "  "))
    masked = mask_quotes(text)
    clean = comment_free(text, masked)
    found, start = [], 0
    for i in range(len(masked) + 1):
        ch = masked[i] if i < len(masked) else "\n"
        if ch not in SEPARATORS:
            continue
        segment = clean[start:i]
        start = i + 1
        if segment.strip():
            found.extend(read_segment(segment, depth))
    return found


def read_segment(segment, depth):
    words = strip_wrappers(split_words(segment))
    if not words:
        return []
    base = os.path.basename(words[0])
    rest = words[1:]
    if base in SHELLS:
        i, has_c = 0, False
        while i < len(rest) and rest[i].startswith("-") and rest[i] != "-":
            if not rest[i].startswith("--") and "c" in rest[i][1:]:
                has_c = True
            i += 1
        if has_c and i < len(rest) and depth < MAX_DEPTH:
            return find_prompts(rest[i], depth + 1)
        return []
    if base != "herdr":
        return []
    options, i = [], 0
    while i < len(rest) and rest[i].startswith("-"):
        word = rest[i]
        name = word.split("=", 1)[0]
        if name in GLOBAL_OPTIONS:
            if "=" in word:
                options += [name, word.split("=", 1)[1]]
                i += 1
            elif i + 1 < len(rest):
                options += [name, rest[i + 1]]
                i += 2
            else:
                i += 1
        else:
            i += 1
    if rest[i:i + 2] != ["agent", "prompt"]:
        return []
    positional, j, args = [], 0, rest[i + 2:]
    while j < len(args):
        word = args[j]
        if word.startswith("--"):
            j += 2 if word in PROMPT_VALUE_OPTIONS else 1
            continue
        positional.append(word)
        j += 1
    if len(positional) < 2:
        return []
    return [(options, positional[0], positional[1])]


# ---------- 요청서 ----------

def wiki_root():
    return os.path.expanduser(os.environ.get("HANDOFF_MODEL_GUARD_WIKI") or DEFAULT_WIKI)


def handoff_refs(message):
    refs = RAW_REF.findall(message)
    picked = [r for r in refs if "-handoff-" in os.path.basename(r)]
    return picked or refs[:1]


def front_matter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    fields = {}
    for line in text[3:end].splitlines():
        m = re.match(r"\s*([A-Za-z_][\w-]*)\s*:\s*(.*?)\s*\Z", line)
        if m:
            value = m.group(2)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            fields[m.group(1).lower()] = value.strip()
    return fields


def family(model):
    """모델 이름을 계열로 줄인다. opus · claude-opus-5-5 · Opus 5.5 → opus, gpt-6.3-astra · GPT-6.3-Astra → astra."""
    lower = (model or "").strip().lower()
    m = re.search(r"(?<![a-z])(%s)(?![a-z])" % "|".join(CLAUDE_FAMILIES), lower)
    if m:
        return m.group(1)
    words = [w for w in re.split(r"[\s_\-]+", lower) if w]
    if words and words[0].startswith("gpt"):
        rest = [w for w in words[1:] if not re.fullmatch(r"[\d.]+", w)]
        return "-".join(rest) or "gpt"
    rest = [w for w in words if not re.fullmatch(r"[\d.]+", w) and w != "claude"]
    return "-".join(rest)


# ---------- 상태 줄 ----------

def read_pane(options, target):
    """대상 세션 화면 끝 16줄. 읽지 못하면 (None, 이유)."""
    herdr = os.environ.get("HANDOFF_MODEL_GUARD_HERDR") or "herdr"
    try:
        r = subprocess.run([herdr] + list(options) + ["pane", "read", target, "--lines", "16"],
                           capture_output=True, text=True, timeout=READ_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "herdr pane read 실행 실패: %s" % e.__class__.__name__
    if r.returncode != 0:
        first = (r.stderr or r.stdout or "").strip().splitlines()
        return None, "herdr pane read 종료 코드 %d%s" % (r.returncode, (": " + first[0][:120]) if first else "")
    return r.stdout, None


def parse_status(text):
    """(종류, 보이는 모델 이름, 계열, effort) 또는 None. 화면 맨 아래에 가까운 것을 쓴다."""
    best = None
    for kind, pattern in (("claude", CLAUDE_STATUS), ("codex", CODEX_STATUS)):
        for m in pattern.finditer(text or ""):
            if best is None or m.start() > best[0]:
                shown = m.group(0).split(" · ")[0]
                best = (m.start(), kind, shown, family(m.group(1)), m.group(2).lower())
    return best[1:] if best else None


# ---------- 판정 ----------

def where(options, target):
    machine = [options[k + 1] for k in range(0, len(options) - 1, 2) if options[k] == "--machine"]
    return "%s(%s)" % (target, machine[0]) if machine else target


def judge(options, target, message, skip_reason):
    """막을 이유 목록(문장)을 돌려준다."""
    problems = []
    variable = RAW_VARIABLE.search(message)
    if variable:
        problems.append(("file", "%s 에 보내는 글의 요청서 이름에 셸 변수가 있습니다: %s"
                         % (where(options, target), variable.group(0))))
        return problems
    refs = handoff_refs(message)
    if not refs:
        if SHELL_VARIABLE.search(message):
            problems.append(("file", "%s 에 보내는 글에 셸 변수가 있어 어느 요청서를 가리키는지 판정할 수 없습니다. 글: %s"
                             % (where(options, target), message[:160])))
        return problems
    root = wiki_root()
    wanted = []
    for ref in refs:
        path = os.path.join(root, ref)
        if not os.path.isfile(path):
            problems.append(("file", "요청서 %s 가 아직 없습니다(찾은 자리: %s)." % (ref, path)))
            continue
        fields = front_matter(path)
        missing = [k for k in ("model", "effort") if not fields.get(k)]
        if missing:
            problems.append(("fields", "요청서 %s frontmatter 에 %s 칸이 없습니다."
                             % (ref, " · ".join(k + ":" for k in missing))))
            continue
        wanted.append((ref, fields["model"], fields["effort"]))
    if problems or not wanted:
        return problems
    text, why = read_pane(options, target)
    status = parse_status(text) if text is not None else None
    if status is None:
        why = why or "화면 끝 16줄에 \"Opus 5.5 high\" · \"GPT-6.3-Astra high · Context\" 모양의 줄이 없습니다"
        if skip_reason:
            log("model-check-skip: %s (대상 %s, 상태 줄을 읽지 못함: %s)" % (skip_reason, where(options, target), why))
            return []
        problems.append(("status", "대상 세션 %s 의 상태 줄에서 모델 · effort 를 읽지 못했습니다(%s)."
                         % (where(options, target), why)))
        return problems
    kind, shown, now_family, now_effort = status
    for ref, model, effort in wanted:
        if family(model) == now_family and effort.strip().lower() == now_effort:
            continue
        problems.append(("mismatch", "대상 세션 %s 은 지금 %s 인데 요청서 %s 는 model: %s · effort: %s 입니다."
                         % (where(options, target), shown, ref, model, effort), kind, target, options, model, effort))
    return problems


def reason(problems):
    lines = [p[1] for p in problems]
    kinds = {p[0] for p in problems}
    if "file" in kinds:
        lines.append("요청서를 먼저 저장하고, herdr agent prompt 에는 실제 파일 이름을 쓰세요. 이 훅은 명령이 돌기 전에 요청서를 "
                     "읽으므로, 같은 명령 안에서 heredoc 으로 쓰고 $변수로 보내는 요청서는 판정할 수 없습니다.")
    if "fields" in kinds:
        lines.append("요청서 frontmatter 에 일에 맞는 model: · effort: 를 적고(예: model: \"opus\", effort: \"high\"), "
                     "대상 세션 상태 줄을 그 값에 맞춘 뒤 보내세요.")
    for p in problems:
        if p[0] != "mismatch":
            continue
        _, _, kind, target, options, model, effort = p
        if kind == "claude":
            hint = "Claude 세션은 `%s %s %s %s` 로 맞추세요." % (SET_MODEL, target, family(model) or model, effort)
            if "--machine" in options or "--remote" in options:
                hint += " set_model.py 는 이 맥의 herdr 만 부르므로 원격 세션은 그 맥에서 돌리세요."
        else:
            hint = "Codex 세션은 그 세션에서 /model 로 모델 · effort 를 고르고 s(이 세션만)를 누르세요."
        lines.append(hint + " 일에 맞지 않는 값이 요청서에 적혔으면 요청서를 고치세요.")
    if "status" in kinds:
        lines.append("대상 세션 화면을 확인하세요. 상태 줄이 없는 세션에 꼭 보내야 하면 명령에 "
                     "`# model-check-skip: <이유>` 주석을 넣으세요(이유를 비우면 막습니다).")
    return "\n".join(lines)


def skip_reason(texts):
    for t in texts:
        body = strip_heredocs((t or "").replace("\\\n", "  "))
        for c in comments(body, mask_quotes(body)):
            m = SKIP.match(c)
            if m:
                return m.group(1).strip() or None
    return None


def check(data):
    """막을 이유(문장) 또는 None."""
    if data.get("hook_event_name", "PreToolUse") != "PreToolUse":
        return None
    name = str(data.get("tool_name") or "")
    if name.startswith("mcp__") or name.lower() in {"write", "edit", "multiedit", "read", "notebookedit", "apply_patch"}:
        return None
    texts, _ = command_texts(data)
    calls = []
    for t in texts:
        calls.extend(c for c in find_prompts(t) if c not in calls)
    if not calls:
        return None
    skip = skip_reason(texts)
    problems = []
    for options, target, message in calls:
        problems.extend(judge(options, target, message, skip))
    return reason(problems) if problems else None


def main():
    try:
        data = json.load(sys.stdin)
        if command_texts is None:
            log("pr_merge_linear_check 를 불러오지 못해 통과시킵니다")
            return 0
        text = check(data)
    except Exception:  # noqa: BLE001  훅 고장은 막지 않고 남긴다
        log("훅 오류로 통과시킵니다\n" + traceback.format_exc())
        return 0
    if text:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": text}}
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
