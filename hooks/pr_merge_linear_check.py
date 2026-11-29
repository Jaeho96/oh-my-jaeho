#!/usr/bin/env python3
"""gh pr merge 뒤에 연결된 Linear 이슈 상태를 읽으라고 알리는 PostToolUse 훅 (Claude Code · Codex 공용, 2026-11-17).

Linear GitHub 연동은 이슈에 연결된 PR(제목 · 브랜치 · 본문의 이슈 번호)이 머지되면 이슈를 완료 상태로 옮긴다.
PR 이 이슈의 일부만 해도 같다. 같은 날 세 번 일어났고 "머지 뒤 상태를 읽는다"는 규칙 문장으로는 막지 못해
기계로 판정하는 훅으로 바꿨다(rules/verification.md: 같은 지적을 두 번 받으면 검사 훅으로).

무엇을 명령으로 보나
- 실제로 실행되는 명령 문자열만 본다. Claude Code 는 Bash 의 tool_input.command, Codex 는 tool_input 의 command(문자열,
  또는 argv 목록이면 `bash -lc <스크립트>` 의 스크립트) · cmd, exec 자바스크립트(code)의 `cmd: "…"` 글자.
  tool_input 을 JSON 으로 통째로 훑지 않는다(따옴표 안 글을 명령으로 잘못 잡는다).
- 따옴표 안은 가리고, 명령 자리(줄 첫머리, ; & | ( { 여는 백틱 뒤, 명령 치환을 닫지 않는 ) 뒤(case 갈래 `a)` · `(a)`),
  do · then · sudo · env · VAR=값(치환 포함) 뒤)에
  온 `gh pr merge` 만 잡는다. 치환 안의 머지도 따로 잡는다(`a=$(gh pr merge 1) gh pr merge 2` 는 둘 다). `git commit -m "gh pr merge …"`, `rg "gh pr merge"`, `echo gh pr merge`, `echo $(pwd) gh pr merge`
  , 프로세스 치환 뒤(`printf x <(…) gh pr merge`), 셸 주석은 넘긴다. 큰따옴표 안이어도 명령 치환 `"$(gh pr merge …)"` · 백틱은 명령으로 본다. `bash -c "…"` 의 안쪽은 따로 본다.
  줄 끝 \ 이음은 한 줄로 본다.
- heredoc 본문은 데이터라 뺀다(파일에 쓰는 마크다운 등). 다만 셸에 넘기는 heredoc(`bash <<EOF`, `ssh host <<EOF`)
  본문은 명령이라 본다. here-string(<<<)과 산술 $((a<<b)) 는 heredoc 으로 보지 않는다.
어느 저장소의 PR 인가
- -R/--repo, PR 주소, `GH_REPO=… gh pr merge` 가 있으면 그 저장소를 읽는다.
- 없으면 작업 폴더에서 `gh pr view` 한다. 작업 폴더는 Codex tool_input.workdir, 없으면 훅 입력의 cwd 다.
- 같은 명령 안에서 폴더를 옮기는 것은 한 가지만 따른다: 명령 전체의 첫 명령이 글자 그대로의 경로로 가는 `cd <경로>` 이고
  바로 뒤가 && · ; · 줄바꿈인 경우. 그 셸에서 맨 처음 조건 없이 돌므로 뒤의 명령은 모두 그 폴더에서 돈다.
  그 밖에 머지 앞에 cd · pushd · popd · eval · source · `.` 낱말이 하나라도 보이면(인자 자리여도) 폴더를 모른다고 보고
  조회하지 않는다. 셸 범위(서브셸 · 묶음 · 파이프 · 조건)를 정규식으로 따라가다 같은 날 검토에서 다섯 번 틀려서 좁혔다.
- 앞에서 `export GH_REPO` 하거나 인자에 셸 변수가 들어 있어도 조회하지 않는다.
- PR 을 읽으면 제목 · 브랜치 · 본문에서 이슈 번호로 보이는 것을 알림에 넣는다(6초 제한). 못 읽으면 일반 알림만 낸다.
알림은 hookSpecificOutput.additionalContext 로 모델에게 넣는다. 작업을 막지 않는다. 오류가 나면 언제나 조용히 통과한다.

  echo '{"hook_event_name":"PostToolUse","tool_name":"Bash","tool_input":{"command":"gh pr merge 12"}}' | python3 pr_merge_linear_check.py

환경 변수: PR_MERGE_HOOK_NO_GH=1 이면 gh pr view 를 부르지 않는다(시험용).
Python 3.9 에서도 돈다(Codex 와 데스크톱 앱이 시스템 python3 로 훅을 부른다).
"""
import json
import os
import re
import shlex
import subprocess
import sys

# 명령 앞에 올 수 있는 것: 셸 낱말(do · then · { …), 감싸는 명령(sudo · env …), 환경 변수 지정(GH_REPO=… 등).
PREFIX = (r"(?:(?:sudo|command|nohup|time|exec|env|do|then|else|elif|if|while|until|!|\{)[ \t]+"
          r"|[A-Za-z_][A-Za-z0-9_]*=(?:\$\([^()]*\)|[^\s;&|()`])*[ \t]+)*")
# 머지 자리는 모두 찾고(겹친 것 포함, 예: a=$(gh pr merge 1) gh pr merge 2), 앞이 명령 자리인지는 LEAD 로 따로 본다.
GH_MERGE = re.compile(r"(?<![\w./-])(?:[^\s;&|()`'\"<>]*/)?gh[ \t]+pr[ \t]+merge\b([^\n;&|)`]*)")
LEAD = re.compile(r"(?:^|(?P<sep>[;&|()\n`{]))[ \t]*(?P<prefix>" + PREFIX + r")\Z", re.M)
LEAD_WINDOW = 1024      # 명령 앞부분(셸 낱말 · 지정)이 이보다 길 일은 없다. 후보마다 앞 글 전체를 읽지 않게 자른다
PREFIX_WORDS = {"sudo", "command", "nohup", "time", "exec", "env", "do", "then", "else", "elif", "if", "while", "until",
                "!", "{"}
ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# 폴더를 바꿀 수 있는 낱말. 명령 자리인지 따지지 않고 보이기만 하면 센다(인자 자리면 조회를 건너뛸 뿐 틀리지 않는다).
DIR_CHANGE = re.compile(r"(?<![\w./-])(?:cd|pushd|popd|eval|source)(?![\w.-])|(?:^|[;&|(\n`{])[ \t]*\.[ \t]", re.M)
FIRST_CD = re.compile(r"[ \t\n]*cd(?:[ \t]+(?P<arg>[^\s;&|()`{}<>]+))?[ \t]*(?:&&|;|\n)")
GH_REPO = re.compile(r"\bGH_REPO=(\S+)")
HEREDOC_START = re.compile(r"(?<!<)<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
SHELL_FEED = re.compile(r"(?:(?:^|[;&|(\s])(?:sudo[ \t]+)?(?:ba|z|da)?sh(?:[ \t]+-[A-Za-z]+)*|\bssh\b[^;&|]*)[ \t]*$")
SHELL_C = re.compile(r"(?:^|[;&|(\s])(?:sudo[ \t]+)?(?:ba|z|da)?sh[ \t]+-[A-Za-z]*c[A-Za-z]*[ \t]+(\"(?:[^\"\\]|\\.)*\"|'[^']*')")
JS_CMD = re.compile(r"\bcmd\s*:\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`[^`]*`)")
SHELL_C_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
ISSUE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,10})-(\d{1,6})(?![0-9])")
NOT_ISSUE = {"UTF", "ISO", "SHA", "RFC", "CVE", "GPT", "TLS", "SSL", "HTTP", "NODE", "PY"}
FLAGS_WITH_VALUE = {"-R", "--repo", "-b", "--body", "-F", "--body-file", "-t", "--subject",
                    "-A", "--author-email", "--match-head-commit"}
GH_TIMEOUT = 6


def strip_heredocs(text):
    """heredoc 본문을 뺀다. 셸에 넘기는 heredoc 본문은 명령이라 남긴다(자식 셸이라 괄호로 감싼다)."""
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = HEREDOC_START.search(line)
        if not m or line[:m.start()].count("((") > line[:m.start()].count("))"):
            continue
        keep = SHELL_FEED.search(line[:m.start()].rstrip())
        if keep:
            out.append("(")
            if "ssh" in keep.group(0):
                out.append("cd $REMOTE_DIR")    # 원격 폴더는 모른다(조회하지 않게 한다)
        while i < len(lines) and lines[i].strip() != m.group(2):
            if keep:
                out.append(lines[i])
            i += 1
        if keep:
            out.append(")")
        if i < len(lines):
            out.append("")      # 끝 표시 줄
            i += 1
    return "\n".join(out)


def mask_quotes(text):
    """따옴표 안의 글자를 x 로 가린다. 길이와 줄바꿈은 그대로 둬서 위치로 원문을 다시 찾을 수 있게 한다.

    셸 주석(낱말 첫머리의 # 부터 줄 끝)도 가린다. 큰따옴표 안의 명령 치환($( … ) · 백틱)은 실행되는 명령이라
    가리지 않는다. 틀(frame)을 쌓아 따진다:
    N 은 셸 글(치환 안 포함, 닫는 글자와 그 안에서 연 괄호 수를 든다), D 는 큰따옴표, S 는 작은따옴표.
    """
    out, n, i = list(text), len(text), 0
    stack = [["N", None, 0]]
    while i < n:
        c, frame = text[i], stack[-1]
        if frame[0] == "S":
            if c == "'":
                stack.pop()
            elif c != "\n":
                out[i] = "x"
        elif frame[0] == "D":
            if c == "\\" and i + 1 < n:
                out[i] = "x"
                if text[i + 1] != "\n":
                    out[i + 1] = "x"
                i += 2
                continue
            if c == '"':
                stack.pop()
            elif c == "$" and text.startswith("$(", i):
                stack.append(["N", ")", 0])
                i += 2
                continue
            elif c == "`":
                stack.append(["N", "`", 0])
            elif c != "\n":
                out[i] = "x"
        else:
            if c == "\\":
                i += 2
                continue
            if c == "#" and (i == 0 or text[i - 1] in " \t\n;&|("):
                while i < n and text[i] != "\n":     # 셸 주석은 실행되지 않는다
                    out[i] = "x"
                    i += 1
                continue
            if c == "'":
                stack.append(["S", None, 0])
            elif c == '"':
                stack.append(["D", None, 0])
            elif c == "`":
                if frame[1] == "`":
                    stack.pop()
                else:
                    stack.append(["N", "`", 0])
            elif c == "(":
                frame[2] += 1
            elif c == ")":
                if frame[2]:
                    frame[2] -= 1
                elif frame[1] == ")":
                    stack.pop()
        i += 1
    return "".join(out)


def unquote(word):
    try:
        return shlex.split(word)[0]
    except (ValueError, IndexError):
        return word


def parse_args(rest):
    try:
        words = shlex.split(rest)
    except ValueError:
        words = rest.split()
    pr, repo, skip = None, None, None
    for w in words:
        if skip:
            if skip in ("-R", "--repo"):
                repo = w
            skip = None
        elif w in FLAGS_WITH_VALUE:
            skip = w
        elif w.startswith("--repo="):
            repo = w.split("=", 1)[1]
        elif not w.startswith("-") and pr is None:
            pr = w
    return pr, repo


def workdir_at(text, masked, q, base, dir_hits=None, first_cd=None):
    """위치 q 의 명령이 도는 작업 폴더. 모르면 None.

    dir_hits(폴더 이동 낱말 위치)와 first_cd(첫 명령 cd 일치)는 명령 하나에 한 번만 구해 넘길 수 있다.
    """
    if dir_hits is None:
        dir_hits = [h.start() for h in DIR_CHANGE.finditer(masked)]
        first_cd = FIRST_CD.match(masked)
    hits = [p for p in dir_hits if p < q]
    if not hits:
        return base
    m = first_cd
    if not m or m.end() > q or len(hits) != 1:
        return None
    lead = len(m.group(0)) - len(m.group(0).lstrip(" \t\n"))
    if hits[0] != m.start() + lead:
        return None
    if m.group("arg") is None:
        path = "~"
    else:
        raw = text[m.start("arg"):m.end("arg")]
        if "$" in raw or "`" in raw:
            return None
        path = unquote(raw)
        if path.startswith("-"):
            return None
    path = os.path.expanduser(path)
    return path if os.path.isabs(path) else (os.path.join(base, path) if base else None)


def closes_substitution(masked, i):
    """위치 i 의 ) 나 백틱이 명령 치환을 닫는지. 그 뒤는 앞 명령의 인자 자리다(`echo $(pwd) gh pr merge`).

    ) 는 짝이 되는 ( 를 찾아 그 앞이 $ < > 일 때($( … ) · $(( … )) · 프로세스 치환 <( … ) · >( … ))만 치환으로 본다.
    그 밖의 ) 는 case 갈래
    (`a)`, 앞 괄호를 쓴 `(a)`)로 보고 뒤를 명령 자리로 둔다. 감지는 놓치는 것보다 더 잡는 쪽이 낫다.
    """
    if masked[i] == "`":
        return masked[:i].count("`") % 2 == 1
    depth = 0
    for j in range(i - 1, -1, -1):
        ch = masked[j]
        if ch == ")":
            depth += 1
        elif ch == "(":
            if depth == 0:
                return j > 0 and masked[j - 1] in "$<>"
            depth -= 1
    return False


def maybe_command_position(masked, start):
    """후보 바로 앞 낱말만 보고 명령 자리일 수 있는지 빠르게 거른다. 확정은 LEAD 가 한다.

    `echo gh pr merge …` 를 수천 번 담은 명령에서도 후보마다 정규식을 돌리지 않게 한다.
    """
    j = start
    while j > 0 and masked[j - 1] in " \t":
        j -= 1
    if j == 0 or masked[j - 1] in ";&|()\n`{":
        return True
    k = j
    while k > 0 and masked[k - 1] not in " \t\n":
        k -= 1
    word = re.split(r"[;&|\n]", masked[k:j])[-1].lstrip("({`")
    return word in PREFIX_WORDS or bool(ASSIGN.match(word))


def find_merges(text, base=None, depth=0):
    """명령 자리의 gh pr merge 를 찾아 (PR 인자, 저장소, 작업 폴더) 목록으로 돌려준다.

    저장소를 알 수 없으면 저장소와 작업 폴더를 None 으로 둬서 조회하지 않게 한다.
    """
    text = strip_heredocs((text or "").replace("\\\n", "  "))
    masked = mask_quotes(text)
    found = []
    if depth < 3:
        for m in SHELL_C.finditer(text):
            if masked[m.start(1)] == text[m.start(1)]:      # bash -c 자체가 다른 따옴표 안이 아니다
                inner_base = workdir_at(text, masked, m.start(1), base)
                found += find_merges(unquote(m.group(1)), inner_base, depth + 1)
    dir_hits = [h.start() for h in DIR_CHANGE.finditer(masked)]
    first_cd = FIRST_CD.match(masked)
    pos = 0
    while True:
        # finditer 는 앞 후보의 인자 글을 건너뛰어 그 안의 머지(`echo gh pr merge $(gh pr merge 54)`)를 놓친다.
        # 한 글자씩 옮기며 겹친 후보도 모두 본다.
        m = GH_MERGE.search(masked, pos)
        if not m:
            break
        pos = m.start() + 1
        if not maybe_command_position(masked, m.start()):
            continue
        lead = LEAD.search(masked, max(0, masked.rfind("\n", 0, m.start()), m.start() - LEAD_WINDOW), m.start())
        if not lead:
            continue        # 명령 자리가 아니다(echo gh pr merge 등)
        sep = lead.group("sep")
        if sep in (")", "`") and closes_substitution(masked, lead.start("sep")):
            continue        # 치환을 닫는 ) · 백틱 뒤는 앞 명령의 인자 자리다
        q = lead.start("prefix")
        cwd = workdir_at(text, masked, q, base, dir_hits, first_cd)
        pr, repo = parse_args(text[m.start(1):m.end(1)])
        if repo is None:
            env = GH_REPO.search(text[q:m.start()])
            if env:
                repo = unquote(env.group(1))
            elif "GH_REPO" in masked[:q]:
                cwd = None      # 앞에서 바꾼 GH_REPO 는 범위를 따지지 않는다. 모르면 조회하지 않는다
        found.append((pr, repo, cwd))
    return found


def command_texts(data):
    """실행되는 명령 문자열 목록과 기본 작업 폴더."""
    ti, cwd = data.get("tool_input"), data.get("cwd")
    if isinstance(ti, str):
        return [ti], cwd
    if not isinstance(ti, dict):
        return [], cwd
    base = ti.get("workdir") or ti.get("cwd") or cwd
    texts = []
    for key in ("command", "cmd"):
        v = ti.get(key)
        if isinstance(v, str):
            texts.append(v)
        elif isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            if len(v) >= 3 and SHELL_C_FLAG.fullmatch(v[-2]):
                texts.append(v[-1])
            else:
                texts.append(shlex.join(v))
    code = ti.get("code")
    if isinstance(code, str):
        for m in JS_CMD.finditer(code):
            lit = m.group(1)
            if lit[0] == '"':
                try:
                    texts.append(json.loads(lit))
                    continue
                except ValueError:
                    pass
            texts.append(lit[1:-1])
    return texts, base


def issue_keys(*texts):
    keys = []
    for t in texts:
        for a, n in ISSUE.findall(t or ""):
            k = "%s-%s" % (a.upper(), n)
            if a.upper() not in NOT_ISSUE and k not in keys:
                keys.append(k)
    return keys


def pr_info(pr, repo, cwd):
    if os.environ.get("PR_MERGE_HOOK_NO_GH"):
        return None
    if any(ch in (pr or "") + (repo or "") for ch in "$`"):
        return None     # 셸 변수 · 치환이 든 인자는 실제 값을 모른다
    run_cwd = cwd if cwd and os.path.isdir(cwd) else None
    if run_cwd is None and not repo and not (pr or "").startswith("http"):
        return None     # 어느 저장소인지 모르면 엉뚱한 PR 을 읽지 않는다
    cmd = ["gh", "pr", "view"] + ([pr] if pr else []) + (["-R", repo] if repo else []) + \
        ["--json", "number,title,headRefName,body,state,url"]
    try:
        out = subprocess.run(cmd, cwd=run_cwd, capture_output=True, text=True, timeout=GH_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return json.loads(out.stdout)
    except ValueError:
        return None


def message(merges):
    lines = ["gh pr merge 를 실행했다. Linear GitHub 연동은 PR 이 머지되면 연결된 이슈(PR 제목 · 브랜치 · 본문의 이슈 번호)를 "
             "완료 상태로 옮긴다. PR 이 이슈의 일부만 해도 같다.",
             "다음 단계로 그 이슈의 Linear 상태를 읽는다. 남은 완료 조건이 있는데 완료로 바뀌었으면 진행 상태로 되돌리고 "
             "이유를 코멘트로 남긴다. 머지가 실패했거나 자동 머지 예약(--auto)이면 실제로 머지된 뒤에 읽는다."]
    for pr, repo, cwd in merges:
        info = pr_info(pr, repo, cwd)
        if not info:
            continue
        keys = issue_keys(info.get("title"), info.get("headRefName"), info.get("body"))
        head = "PR %s %s (%s, 상태 %s)" % (info.get("url") or "#%s" % info.get("number"),
                                       json.dumps(info.get("title", ""), ensure_ascii=False),
                                       info.get("headRefName", ""), info.get("state", ""))
        lines.append("%s: 이슈 번호로 보이는 것 %s" % (head, ", ".join(keys) if keys else "없음(Linear 에서 PR 링크로 찾는다)"))
    return "\n".join(lines)


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("hook_event_name", "PostToolUse") != "PostToolUse":
            return 0
        texts, base = command_texts(data)
        merges = []
        for t in texts:
            merges += find_merges(t, base)
        if not merges:
            return 0
        out = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": message(merges)}}
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
    except Exception:  # noqa: BLE001  훅 고장은 언제나 통과
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
