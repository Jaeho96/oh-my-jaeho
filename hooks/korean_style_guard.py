#!/usr/bin/env python3
"""기계로 판정할 수 있는 문체 위반을 찾아 한 번 되돌려 보내는 Stop 훅 (Claude Code · Codex 공용, 2026-10-27).

같은 지적을 규칙 문장으로 거듭 쓰는 대신 검사로 막는다(Matt Pocock retro: 기계로 판정할 수 있는 위반은 검사로).
- 한글에 붙은 굵게(별표 두 개): 답, .md 파일, 커밋 메시지
- 줄표(U+2014, U+2015): 답, .md 파일, 커밋 메시지
- 쓰지 않는 단어(rules/vocabulary.md 의 한국어 금지어): 답, .md 파일, 커밋 메시지. 영어 금지어는 언급에만 나와 오탐이 많아 뺀다
- 화면 · 문서의 한 부분을 뜻하는 "절"(재무 절, 3절, 절마다): 답, .md 파일, 커밋 메시지. 절반 · 절차 · 적절 같은 다른 낱말은 넘긴다(2026-12-04)
- 손으로 쓴 한글 유니코드 이스케이프(백슬래시 u 와 네 자리): 이번에 쓴 모든 파일, 커밋 메시지. 정규식 범위(… - …)는 코드라 뺀다
- 커밋 메시지의 Claude 표기(Co-Authored-By 의 Claude · Anthropic, Generated with Claude Code)
- PR · 이슈 번호 · 세션 ID 를 제목 없이 쓴 것: 답만. 아래 ID_CHECKS 설명(2026-12-11)
- 하네스 안내문을 답으로 옮긴 것(줄 첫머리, 인용 밖): 답. 그 문장만 문장 검사에서 빼고 "안내문을 옮겼다"고 따로 알린다. 줄표라고만 알리면
  모델이 남의 글 인용으로 보고 넘어간다(2026-11-05 flow-cohort 세션이 "The user hasn't heard from you…"를 그대로 출력했다)

보는 범위: 마지막 사용자 지시 뒤에 이 세션이 쓴 답, 파일에 새로 쓴 글, git commit 의 메시지.
- 파일: 이번 턴 첫 수정 직전 파일과 지금 파일을 비교해, 이번 턴에 바뀌어 지금 남아 있는 단어만 본다. 수정 직전 파일은 지금 파일에서
  이번 턴 수정을 뒤에서부터 되돌려 만든다(Claude 결과의 originalFile · structuredPatch, Codex 패치 덩어리). 코드 블록 판정은
  지금 파일 전체로 하므로 기존 코드 블록 안을 고친 글은 문장으로 보지 않는다. 고쳐 놓은 글, 줄 일부 수정의 손대지 않은 부분은 보지 않는다.
- 커밋: git 옵션(-C 경로, -c 키=값)을 건너 commit 을 찾고 메시지만 꺼낸다(-m, --message, -F 파일, -F - 의 heredoc,
  -m "$(cat <<'EOF' … EOF)"). 같은 명령줄의 다른 명령은 보지 않는다. Codex 는 exec 자바스크립트의 cmd 문자열에서 찾는다.
빼는 것: 코드 블록, 백틱 안, 「> 」 인용 줄, 「」 안, 큰따옴표 안(한 줄 안, 파일 첫머리 YAML 머리말은 빼지 않는다),
기호만 든 괄호, 기호와 금지어를 설명하는 rules/vocabulary.md · rules/korean-style.md,
MEMORY.md 색인 줄(- [제목](파일.md) — 설명)의 구분 줄표(메모리 지침이 정한 형식, 2026-11-04).
연결어미 뒤 쉼표는 오탐이 많아 검사하지 않는다(지침으로만 둔다).
- 같은 사용자 지시 안에서는 한 번만 되돌린다. 세션마다 마지막으로 되돌린 줄을 적어 두고, 그 줄이 지금 지시 뒤면 통과시킨다.
  stop_hook_active 만 보고 통과시키지 않는다. 그 값은 다른 Stop 훅(위키 기록 확인, Codex 검토)이 되돌려도 켜져서,
  그 뒤에 이어 쓴 글을 하나도 못 보게 된다. 예약 작업 세션은 통과.
- Claude Code 의 codex 플러그인이 턴 끝마다 띄우는 Codex 종료 검토 세션은 통과. 그 답은 Claude 가 읽는 판정이다(2026-10-29).
- 남의 글 인용처럼 고치면 안 되는 것이면 모델이 이유를 한 줄 말하고 끝낼 수 있다.
- 오류가 나면 언제나 통과시킨다. 훅 고장이 작업 종료를 막으면 안 된다.

  python3 korean_style_guard.py --dump <기록 파일>   # 검사 대상으로 뽑은 글을 보여 준다(점검용)

환경 변수: STYLE_GUARD_STATE(기본 ~/.omj/style-guard.json)
Python 3.9 에서도 돈다(Codex 와 데스크톱 앱이 시스템 python3 로 훅을 부른다).
"""
import difflib
import json
import os
import re
import shlex
import sys

STATE = os.path.expanduser(os.environ.get("STYLE_GUARD_STATE", "~/.omj/style-guard.json"))
MAX_HITS = 8
SKIP_FILES = {("rules", "vocabulary.md"), ("rules", "korean-style.md")}
REVIEW_MARK = "Run a stop-gate review of the previous Claude turn."   # codex 플러그인 prompts/stop-review-gate.md 첫 줄
REVIEW_PROMPT = re.compile(r"\s*<task>\s*" + re.escape(REVIEW_MARK))

BOLD = re.compile(r"\*\*(?=[^*\n]*[가-힣])[^*\n]+\*\*|\*\*[^*\n]+\*\*(?=[가-힣])")
DASH = re.compile("[—―]")
WORD = re.compile(r"고아(?!성)")
# 화면 · 문서의 한 부분을 뜻하는 "절"(재무 절, 3절, 이 절, 절마다, 절 이름, 절 1 ~ 8). 재호님이 여러 번 지적했다(2026-12-04).
# 절반 · 절차 · 적절 · 계절처럼 "절"이 다른 낱말의 한 글자인 것은 넘긴다. 그래서 "절"이 낱말 하나로 선 자리만 본다.
# - 숫자나 영문 대문자 한 글자 뒤(3절, 3.2절, 제3절, 1 ~ 8절, C절). 3·1절 · 3.1절(휴일)은 뺀다
# - 앞 낱말과 띄어 쓴 자리(재무 절, 이 절, 각 절의). 뒤에는 조사만 오거나 아무것도 오지 않아야 한다(이 절반 · 그 절차는 넘긴다)
# - 앞에 한글이 없는 "절마다" · "절별" · "절 이름" · "절 제목" · "절 번호" · "절 1"
# 남는 오탐: 띄어 쓴 절(사찰) · 절(인사) · 절로(저절로) · 절도(도둑질). 드물어서 받아들이고, 걸리면 그렇다고 한 줄 말하고 넘긴다.
JEOL_TAIL = r"(?:마다|별|까지|부터|에서|처럼|보다|이다|입니다|이고|이며|이나|이라|[은는이가을를에의로도만과와들])*(?![가-힣])"
JEOL = re.compile(r"(?<!3[·.])(?<!3 · )(?!3[ \t]*[·.][ \t]*1[ \t]*절)(?:\d+(?:\.\d+)*|(?<![A-Za-z])[A-Z])[ \t]*절" + JEOL_TAIL +
                  r"|(?<=\S)[ \t]+절" + JEOL_TAIL +
                  r"|(?<![가-힣])절(?:마다|별|[ \t]+(?:이름|제목|번호|\d))")
ESCAPE = re.compile(r"\\u(?:a[c-f]|b[0-9a-f]|c[0-9a-f]|d[0-7]|31[3-8])[0-9a-f]{2}", re.I)
CREDIT = re.compile(r"co-authored-by:[^\n]*(?:claude|anthropic)|generated with \[?claude code", re.I)
PROSE_CHECKS = (("굵게", BOLD), ("줄표", DASH), ("쓰지 않는 단어", WORD),
                ('"절"(화면 부분은 "섹션", 문서 부분은 제목 이름이나 "부분"으로 쓴다)', JEOL))
# Claude Code 가 오래 말이 없을 때 넣는 안내문. 인용을 지운 글에서 줄 첫머리에 온 것만 옮긴 것으로 본다.
# 백틱 · 「」 · 큰따옴표 · 인용 줄 안은 mask 가 이미 지웠고, 문장 뒤에 온 것은 인용이다. 지울 때는 안내문의 영어 낱말만 지운다.
# 끝을 "마침표까지"로 잡으면 마침표 없이 이어 쓴 한국어까지 지워 그 위반을 놓친다(2026-11-05 Codex 검토).
ECHO = re.compile(r"(?m)^[ \t]*The user hasn't heard from you in a while"
                  r"(?:[ \t]*[—―][ \t]*say in a few words(?: what you're doing(?:, then continue)?)?\.?)?")
ECHO_HIT = ("- 답: 시스템 안내문(The user hasn't heard from you…)을 답으로 그대로 옮겼습니다. 인용이 아닙니다. "
            "무엇을 하던 중이었는지 한국어로 한 줄 다시 알리세요")

# 답 본문의 PR · 이슈 번호 · 세션 ID(2026-12-11). 번호만 쓰면 하루에 다루는 PR · 이슈 · 세션이 많아 무슨 일인지 바로
# 떠오르지 않는다. 재호님이 같은 지적을 아홉 번 했고("PR 번호만 하지말고 PR 제목을 같이 명시하라고") 규칙 문장으로는 막지 못했다.
# - PR: "PR #98" · "PR#98" · "PR 98" 앞에 저장소 이름(영문으로 시작하는 낱말, 백틱으로 감싸도 됨)이, 바로 뒤에 괄호 제목이 있어야 한다.
#   "PR 62개" · "PR 1,000줄"처럼 개수를 세는 말은 번호로 보지 않는다.
# - 이슈: AX-233 · DEV-12 · FLOW-3 바로 뒤에 괄호 제목. 브랜치 이름 조각(AX-276-deploy)은 넘긴다.
# - 세션 ID: w4:p1 바로 뒤에 괄호로 맡은 일.
# - 괄호 앞 빈칸 한 칸은 받아 준다.
# - 같은 답 안의 반복: PR · 이슈는 같은 번호를 제목과 함께(PR 은 저장소 이름까지) 쓴 뒤의 반복은 넘긴다. 메모리 지침이
#   "같은 답 안에서도 헷갈릴 만하면 다시"라 판단이 들어가므로 첫 언급만 강제한다. 세션 ID 는 언급마다 본다
#   (2026-11-18 네 번째 지적: 앞에서 설명한 세션을 뒤에서 맨 ID 로 쓴 것도 걸렸다). "같은 답"은 마지막 사용자 지시 뒤에 쓴
#   답 전부다(도구 사이의 진행 메모 포함). 제목 없이 먼저 쓰고 나중에 제목을 붙였으면 앞 언급은 걸린다.
# - 빼는 것: mask 가 지우는 곳(코드 블록 · 백틱 · 인용 줄 · 「」 · 큰따옴표 인용)과 링크 주소(http…, [글](주소)의 주소).
#   파일 · 위키 기록 · 커밋 메시지는 보지 않는다(답만).
COUNTER = r"(?:개|건|번|줄|곳|회|차|명|%)"
PR_REF = re.compile(r"(?<![A-Za-z0-9_])PR(?:[ \t]*#[ \t]*|[ \t]+(?=\d+(?![\d,.]*[ \t]*%s)))(\d+)(?!\d)" % COUNTER)
ISSUE_REF = re.compile(r"(?<![A-Za-z0-9_])(?:AX|DEV|FLOW)-(\d+)(?![A-Za-z0-9_-])")
SESSION_REF = re.compile(r"(?<![A-Za-z0-9_])w\d+:p\d+(?![A-Za-z0-9_:])")
TITLE_AFTER = re.compile(r"[ \t]?\(")
REPO_BEFORE = re.compile(r"`?([A-Za-z][A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?)`?[ \t]+\Z")   # 영문 두 글자 이상, owner/repo 도
NOT_REPO = {"github", "draft", "the", "a", "an", "this", "that", "my", "open", "merged", "closed"}
LINK = re.compile(r"https?://[^\s<>\])]+|(?<=\])\([^)\s]*\)")
EDIT_TOOLS = {"Write", "Edit", "MultiEdit"}

GIT_COMMIT = re.compile(r"""\bgit((?:\s+(?:-[cC]\s+(?:"[^"]*"|'[^']*'|\S+)|--[\w-]+(?:=\S+)?))*)\s+commit\b""")
HEREDOC = re.compile(r"""<<-?\s*(['"]?)([A-Za-z_]\w*)\1""")
OPERATORS = {"&&", "||", ";", "|", "&", ";;"}
JS_STR = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`'
JS_CMD = re.compile(r"\bcmd\s*:\s*(%s)" % JS_STR, re.S)
JS_PATCH = re.compile(r"apply_patch\(\s*(%s)" % JS_STR, re.S)


def blank(m):
    """찾은 자리를 같은 길이의 공백으로 바꾼다(줄바꿈은 남긴다). 자리 번호를 지키려는 것이다."""
    return re.sub(r"[^\n]", " ", m.group(0))


# 큰따옴표 인용. 2026-11-02부터 인용 · 화면 글자 · 예문을 「」 대신 큰따옴표로 감싼다(korean-style.md).
# 짝을 잘못 맞춰 인용 밖 글까지 지우지 않게 좁게 본다(2026-11-10 Codex 검토).
# - 한 줄 안, 200자까지만 본다.
# - 여는 따옴표 앞이 = · 영문 · 숫자 · 역슬래시면 인용이 아니다. href="a">글</a> <b class="c"> 처럼
#   속성값 사이의 글(>글</a> <b class=)을 인용으로 보지 않는다.
# - 따옴표 안쪽 양 끝이 공백이면 짝이 아니다. "가" 다음 글 " 와 같이 한 따옴표의 닫는 쪽과 다른 따옴표의 여는 쪽이다.
# - 줄 안의 따옴표 개수가 맞지 않으면(곧은 따옴표가 홀수, 둥근 따옴표의 여닫이 수가 다름) 그 줄은 지우지 않는다.
#   닫지 않은 따옴표가 있으면 어디까지가 인용인지 알 수 없어서, 놓치기보다 지적하는 쪽을 고른다.
# - 곧은 따옴표와 둥근 따옴표는 한 번에 왼쪽부터 훑어 먼저 연 쪽이 짝을 차지한다. 따로 훑으면 “인용 "가” 밖 글 "
#   처럼 둥근 인용 안의 곧은 따옴표가 바깥 따옴표와 짝이 되어 밖 글을 지운다.
#   개수가 맞지 않는 종류는 짝을 차지하되 지우지 않는다.
QUOTE = re.compile(r'(?<![=A-Za-z0-9_\\])"(?=[^\s"])[^"\n]{1,200}(?<=\S)"|“[^“”\n]{1,200}”')


def mask_quotes(text):
    """큰따옴표 인용을 지운다. 따옴표 개수가 맞는 종류만 지운다(위 규칙)."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        ok = {'"': line.count('"') % 2 == 0, "“": line.count("“") == line.count("”")}
        lines[i] = QUOTE.sub(lambda m: blank(m) if ok[m.group(0)[0]] else m.group(0), line)
    return "\n".join(lines)


# 파일 첫머리 YAML 머리말(--- … ---). title: "…" 같은 값은 내가 쓴 글이라 큰따옴표여도 지우지 않는다.
FRONTMATTER = re.compile(r"\A---[ \t]*\n.*?\n---[ \t]*(?:\n|\Z)", re.S)


def mask(text):
    """코드 블록 · 백틱 안 · 인용 줄 · 「」 안 · 큰따옴표 안 · 기호만 든 괄호를 공백으로 지운 글. 길이와 자리는 그대로다.
    「」 와 큰따옴표는 인용 · 화면 글자 · 예문을 감싸는 데 쓰므로(korean-style.md) 남의 글을 옮기거나 금지어 · 기호를
    언급할 때 걸리지 않는다. 파일 첫머리 YAML 머리말의 큰따옴표는 지우지 않는다(2026-11-10)."""
    text = re.sub(r"```.*?```", blank, text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", blank, text)
    text = re.sub(r"「[^」\n]*」", blank, text)
    head = FRONTMATTER.match(text)
    at = head.end() if head else 0
    text = text[:at] + mask_quotes(text[at:])
    text = re.sub(r"\(\s*[—―]\s*\)", blank, text)
    return re.sub(r"(?m)^[ \t]*>.*$", blank, text)


def skip_file(path):
    return (os.path.basename(os.path.dirname(path)), os.path.basename(path)) in SKIP_FILES


MEMORY_INDEX = re.compile(r"(?m)^([ \t]*[-*][ \t]+\[[^\]\n]*\]\([^)\n]*\)[ \t]*)[—―]")


def mask_file(path, text):
    """파일 글의 mask. MEMORY.md 는 색인 줄(- [제목](파일.md) — 설명)의 구분 줄표만 지운다.
    Claude Code 메모리 지침이 정한 색인 형식이라 고칠 수 없다(2026-11-04, 같은 지적 두 번). 설명 안의 줄표는 그대로 본다."""
    text = mask(text)
    if os.path.basename(path) == "MEMORY.md":
        text = MEMORY_INDEX.sub(lambda m: m.group(1) + " ", text)
    return text


def js_unescape(text):
    """Codex 의 exec 도구는 자바스크립트로 부른다(tools.apply_patch("…")). 문자열 안의 이스케이프를 푼다."""
    table = {"n": "\n", "t": "\t", "r": "\r"}

    def one(m):
        s = m.group(1)
        return chr(int(s[1:], 16)) if s[0] == "u" else table.get(s, s)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)", one, text)


def heredoc_body(text):
    m = HEREDOC.search(text)
    if not m:
        return None
    nl = text.find("\n", m.end())
    if nl < 0:
        return None
    end = re.compile(r"(?m)^[ \t]*%s[ \t]*$" % re.escape(m.group(2))).search(text, nl + 1)
    return text[nl + 1:end.start() if end else len(text)]


def first_line(seg):
    """따옴표 밖의 첫 줄바꿈까지. 따옴표 안 줄바꿈(-m 의 여러 줄 메시지)은 넘긴다."""
    quote = None
    i = 0
    while i < len(seg):
        c = seg[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "\\":
            i += 1
        elif c == "\n":
            return seg[:i]
        i += 1
    return seg


CD = re.compile(r"""(?:^|&&|;|\|\||\n)\s*cd\s+("[^"]*"|'[^']*'|[^\s;&|]+)""")


def resolve(path, base):
    path = os.path.expanduser(path.strip("'\""))
    return path if os.path.isabs(path) or not base else os.path.join(base, path)


def commit_messages(cmd, cwd=None):
    """셸 명령에서 git commit 메시지만 꺼낸다. -F 파일은 앞선 cd, git -C 를 따라간 폴더 기준으로 읽는다."""
    out = []
    for m in GIT_COMMIT.finditer(cmd):
        base = cwd
        for c in CD.finditer(cmd[:m.start()]):
            base = resolve(c.group(1), base)
        opts = re.search(r"""-C\s+("[^"]*"|'[^']*'|\S+)""", m.group(1) or "")
        if opts:
            base = resolve(opts.group(1), base)
        rest = cmd[m.end():]
        head = first_line(rest)
        try:
            lex = shlex.shlex(head, posix=True, punctuation_chars=True)
            lex.whitespace_split = True
            tokens = list(lex)
        except ValueError:
            continue
        values, files = [], []
        i = 0
        while i < len(tokens):
            t = tokens[i]
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            if t in OPERATORS:
                break
            if t in ("-m", "--message") and nxt is not None:
                values.append(nxt)
                i += 1
            elif t.startswith("--message="):
                values.append(t[len("--message="):])
            elif t.startswith("-m") and len(t) > 2:
                values.append(t[2:])
            elif re.match(r"^-[a-zA-Z]*m$", t) and nxt is not None:      # -am "…"
                values.append(nxt)
                i += 1
            elif t in ("-F", "--file") and nxt is not None:
                files.append(nxt)
                i += 1
            elif t.startswith("--file="):
                files.append(t[len("--file="):])
            elif t.startswith("-F") and len(t) > 2:
                files.append(t[2:])
            i += 1
        for v in values:
            out.append(heredoc_body(v) if "<<" in v and heredoc_body(v) is not None else v)
        for f in files:
            if f == "-":
                body = heredoc_body(rest)
                if body is not None:
                    out.append(body)
                continue
            text = read_file(resolve(f, base))
            if text is not None:
                out.append(text)
    return out


def claude_results(lines):
    """도구 결과를 tool_use_id 로 묶는다. Edit 결과에는 수정 직전 파일(originalFile)과 바뀐 줄(structuredPatch)이 있다.
    실패한 도구(is_error)는 {"error": True} 로 적는다. 그때 toolUseResult 는 오류 문자열이다."""
    out = {}
    for line in lines:
        if '"tool_use_id"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        res = d.get("toolUseResult")
        content = (d.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict) or not c.get("tool_use_id"):
                continue
            if c.get("is_error"):
                out[c["tool_use_id"]] = {"error": True}
            elif isinstance(res, dict):
                out[c["tool_use_id"]] = res
    return out


def claude_pieces(lines):
    """(줄 번호, 종류, 경로, 글, 작업 폴더, 덧붙임). 종류는 prompt · scheduled · answer · write · edit · shell."""
    results = claude_results(lines)
    first = True
    for n, line in enumerate(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        kind = d.get("type")
        cwd = d.get("cwd")
        content = (d.get("message") or {}).get("content")
        if kind == "user" and not d.get("isMeta"):
            if isinstance(content, str):
                text = content
            else:
                text = " ".join(x.get("text", "") for x in content or [] if isinstance(x, dict) and x.get("type") == "text")
            if text.strip():
                if first and text.lstrip().startswith("<scheduled-task"):
                    yield n, "scheduled", "", "", cwd, {}
                first = False
                yield n, "prompt", "", "", cwd, {}
        if kind != "assistant" or not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                yield n, "answer", "", item.get("text", ""), cwd, {}
            elif item.get("type") == "tool_use":
                name, inp = item.get("name", ""), item.get("input") or {}
                path = inp.get("file_path", "")
                res = results.get(item.get("id")) or {}
                if res.get("error") and name in EDIT_TOOLS:
                    continue                # 실패한 Write · Edit 는 파일을 바꾸지 않았다
                if name == "Write":
                    yield n, "write", path, inp.get("content") or "", cwd, {"tool": "Write", "result": res}
                elif name == "Edit" and inp.get("old_string"):           # 새 글이 비어도(지우기) 되돌리기에 쓴다
                    new = inp.get("new_string") or ""
                    edits = [(inp["old_string"], new, bool(inp.get("replace_all")))]
                    yield n, "edit", path, new, cwd, {"tool": "Edit", "result": res, "edits": edits}
                elif name == "MultiEdit":
                    edits = [(e.get("old_string") or "", e.get("new_string") or "", bool(e.get("replace_all")))
                             for e in inp.get("edits") or [] if isinstance(e, dict)]
                    if edits:
                        yield n, "edit", path, "\n".join(e[1] for e in edits), cwd, {
                            "tool": "MultiEdit", "result": res, "edits": edits}
                elif name == "Bash":
                    yield n, "shell", "", inp.get("command", ""), cwd, {}


def patch_files(text):
    """apply_patch 글에서 (종류, 파일, 더한 글, 덩어리 목록). Add File 은 write, Update File 은 edit.
    덩어리(hunk)는 문맥 · 뺀 · 더한 줄을 표시(' ', '-', '+')를 붙인 채 차례대로 담는다."""
    files, cur = [], None
    for line in text.split("\n"):
        m = re.match(r"\*\*\* (Add|Update) File: (.+)", line)
        if m:
            cur = {"kind": "write" if m.group(1) == "Add" else "edit", "path": m.group(2).strip(),
                   "added": [], "hunks": [[]]}
            files.append(cur)
        elif line.startswith("*** "):
            cur = cur if line.startswith("*** Move to:") else None
        elif cur is None:
            continue
        elif line.startswith("@@"):
            cur["hunks"].append([])
        elif line.startswith("+"):
            cur["added"].append(line[1:])
            cur["hunks"][-1].append(line)
        elif line.startswith("-"):
            cur["hunks"][-1].append(line)
        else:
            cur["hunks"][-1].append(" " + line[1:] if line.startswith(" ") else " " + line)
    return [(f["kind"], f["path"], "\n".join(f["added"]), [h for h in f["hunks"] if h]) for f in files]


def shell_from_args(args):
    if isinstance(args, dict):
        for key in ("cmd", "command"):
            v = args.get(key)
            if isinstance(v, str):
                return v
            if isinstance(v, list) and v:
                if len(v) >= 3 and str(v[1]) in ("-c", "-lc"):
                    return str(v[2])
                return " ".join(str(x) for x in v)
    return ""


def js_objects(code, call):
    """code 에서 call({ … }) 의 객체 글을 차례로 꺼낸다. 문자열 안의 중괄호는 세지 않는다."""
    for m in re.finditer(re.escape(call) + r"\(\s*\{", code):
        start = m.end() - 1
        depth, quote, j = 0, None, start
        while j < len(code):
            ch = code[j]
            if quote:
                if ch == "\\":
                    j += 1
                elif ch == quote:
                    quote = None
            elif ch in "\"'`":
                quote = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    yield code[start:j + 1]
                    break
            j += 1


def js_prop(obj, name):
    m = re.search(r"\b%s\s*:\s*(%s)" % (name, JS_STR), obj, re.S)
    return js_unescape(m.group(1)[1:-1]) if m else None


def codex_pieces(lines):
    cwd = None
    for n, line in enumerate(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        p = d.get("payload") or {}
        if d.get("type") in ("session_meta", "turn_context") and p.get("cwd"):
            cwd = p.get("cwd")
        if d.get("type") == "event_msg" and p.get("type") in ("task_started", "user_message"):
            yield n, "prompt", "", "", cwd, {}   # 턴 시작
            continue
        if d.get("type") != "response_item":
            continue
        if p.get("type") == "message" and p.get("role") == "assistant":
            for item in p.get("content") or []:
                if isinstance(item, dict) and item.get("type") == "output_text":
                    yield n, "answer", "", item.get("text", ""), cwd, {}
            continue
        if p.get("type") not in ("custom_tool_call", "function_call"):
            continue
        raw = p.get("input") or p.get("arguments") or ""
        raw = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        shells, patches = [], []                      # shells: (명령, 명령 폴더)
        if p.get("type") == "function_call":
            try:
                args = json.loads(raw)
            except ValueError:
                args = {}
            if isinstance(args, dict):
                shells.append((shell_from_args(args), args.get("workdir") or args.get("cwd")))
                if isinstance(args.get("input"), str):
                    patches.append(args["input"])
        elif p.get("name") == "apply_patch":
            patches.append(raw)
        else:                                         # exec: 자바스크립트
            objs = list(js_objects(raw, "exec_command"))
            if objs:
                shells += [(js_prop(o, "cmd"), js_prop(o, "workdir")) for o in objs]
            else:
                shells += [(js_unescape(s[1:-1]), None) for s in JS_CMD.findall(raw)]
            patches += [js_unescape(s[1:-1]) for s in JS_PATCH.findall(raw)]
        for patch in patches:
            if "*** Begin Patch" in patch:
                for kind, path, added, hunks in patch_files(patch):
                    if path and not os.path.isabs(path) and cwd:
                        path = os.path.join(cwd, path)
                    yield n, kind, path, added, cwd, {"tool": "patch", "hunks": hunks}
        for sh, wd in shells:
            if sh:
                yield n, "shell", "", sh, resolve(wd, cwd) if wd else cwd, {}


def read_file(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def changed_spans(old, new):
    """new 에서 old 와 달라진 범위. 공백까지 넓혀 단어 단위로 돌려준다. 손대지 않은 글의 위반은 이번 수정 탓이 아니다."""
    spans = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=len(new) > 5000)
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        a, b = j1, j2
        while a > 0 and not new[a - 1].isspace():
            a -= 1
        while b < len(new) and not new[b].isspace():
            b += 1
        spans.append((a, b))
    return spans


def keep(text, spans):
    """spans 밖 글자를 공백으로 지운다(줄바꿈은 남긴다). spans 가 None 이면 그대로."""
    if spans is None:
        return text
    out = [c if c == "\n" else " " for c in text]
    for a, b in spans:
        out[a:b] = text[a:b]
    return "".join(out)


def net_spans(base, final):
    """base 에서 final 로 달라진 범위(final 의 글자 자리). 줄 단위로 맞춘 뒤 바뀐 줄은 단어 단위까지 좁힌다."""
    a, b = base.split("\n"), final.split("\n")
    starts, pos = [], 0
    for line in b:
        starts.append(pos)
        pos += len(line) + 1
    # 앞뒤의 같은 줄을 먼저 떼어 낸다. 같은 줄이 여러 번 나오면 difflib 가 짝을 엇갈리게 맞춰 원래 있던 줄을 새 줄로 볼 수 있다
    head = 0
    while head < len(a) and head < len(b) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < len(a) - head and tail < len(b) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    mid_a, mid_b = a[head:len(a) - tail], b[head:len(b) - tail]
    ops = difflib.SequenceMatcher(None, mid_a, mid_b, autojunk=False).get_opcodes()
    # 지운 줄과 똑같은 줄이 다른 자리에 들어간 것으로 나오면 옮겨진(또는 짝이 엇갈린) 줄이다. 새 글로 치지 않는다
    removed = {}
    for tag, i1, i2, _, _ in ops:
        if tag != "equal":
            for line in mid_a[i1:i2]:
                removed[line] = removed.get(line, 0) + 1
    spans = []
    for tag, i1, i2, j1, j2 in ops:
        if tag == "equal":
            continue
        for k in range(j2 - j1):
            j = head + j1 + k
            if removed.get(b[j], 0) > 0:
                removed[b[j]] -= 1
                continue
            if tag == "replace" and k < i2 - i1:
                spans += [(starts[j] + x, starts[j] + y) for x, y in changed_spans(mid_a[i1 + k], b[j])]
            else:
                spans.append((starts[j], starts[j] + len(b[j])))
    return spans


def ink(s):
    """지워지지 않고 남은 글자 수. 자리를 못 정할 때 가장 많이 지워진(코드 안) 자리를 골라 오탐을 피하는 데 쓴다."""
    return len(re.sub(r"\s", "", s))


def reverse_hunks(content, hunks, hints=None):
    """덩어리(문맥 · 뺀 · 더한 줄)를 거꾸로 적용해 수정 전 글을 만든다. 덩어리를 못 찾으면 None.
    같은 덩어리가 여러 자리에 있으면 줄 번호 힌트에 가장 가까운 자리, 힌트가 없으면 더한 줄이 가장 많이 지워진 자리."""
    lines = content.split("\n")
    for k in range(len(hunks) - 1, -1, -1):
        hunk = [l for l in hunks[k] if l[:1] in (" ", "-", "+")]
        new = [l[1:] for l in hunk if l[:1] in (" ", "+")]
        old = [l[1:] for l in hunk if l[:1] in (" ", "-")]
        if new == old or not new:      # 바뀐 게 없거나, 문맥 없이 지우기만 해서 자리를 모른다(지운 줄은 검사와 상관없다)
            continue
        starts = [s for s in range(len(lines) - len(new) + 1)
                  if lines[s] == new[0] and lines[s:s + len(new)] == new]
        if not starts:
            return None
        hint = hints[k] if hints and k < len(hints) else None
        if hint is not None:
            s = min(starts, key=lambda x: abs(x - hint))
        elif len(starts) == 1:
            s = starts[0]
        else:
            masked = mask("\n".join(lines)).split("\n")
            added = [i for i, l in enumerate(l for l in hunk if l[:1] in (" ", "+")) if l.startswith("+")]
            s = min(starts, key=lambda x: ink("".join(masked[x + i] for i in added)))
        lines[s:s + len(new)] = old
    return "\n".join(lines)


def reverse_patch(content, patch):
    """Claude 결과의 structuredPatch 를 거꾸로 적용한다. newStart 는 그 수정 직후 파일의 줄 번호다."""
    return reverse_hunks(content, [h.get("lines") or [] for h in patch], [h.get("newStart", 1) - 1 for h in patch])


def pre_state(op):
    """이 수정 직전 파일을 정확히 알면 그 글, 모르면 None. 새로 만든 파일은 빈 글이다."""
    kind, _, extra = op
    res = extra.get("result") or {}
    tool = extra.get("tool")
    if (tool == "patch" and kind == "write") or (tool == "Write" and res.get("type") != "update"):
        return ""                       # 새로 만든 파일, 또는 결과가 없는 Write: 쓴 글 전체가 이번 턴 글이다
    if tool in ("Edit", "MultiEdit") and isinstance(res.get("originalFile"), str):
        return res["originalFile"]
    return None


def undo(op, content):
    """수정 직후 글(content)에서 그 수정을 되돌린 글. 자리를 모르면 None.
    Claude Edit 는 originalFile > structuredPatch > 문자열 되바꾸기, Write 는 덮어쓴 경우 structuredPatch,
    Codex Update File 은 패치 덩어리를 거꾸로 적용한다."""
    kind, _, extra = op
    res = extra.get("result") or {}
    tool = extra.get("tool")
    pre = pre_state(op)
    if pre is not None:
        return pre
    if tool == "patch":
        return reverse_hunks(content, extra.get("hunks") or [])
    if tool == "Write":                 # 덮어쓴 Write: 바뀐 덩어리를 거꾸로(바뀐 게 없으면 그대로)
        return reverse_patch(content, res.get("structuredPatch") or [])
    if res.get("structuredPatch"):
        return reverse_patch(content, res["structuredPatch"])
    for old, new, every in reversed(extra.get("edits") or []):
        if not new:
            continue                    # 지우기만 한 수정은 자리를 모른다. 지운 글은 지금 파일에 없으니 건너뛴다
        if every or new not in content:
            return None                 # replace_all 은 원래 있던 같은 글까지 되돌리게 되니 자리를 모르는 것으로 본다
        spots, i = [], content.find(new)
        while i >= 0:
            spots.append(i)
            i = content.find(new, i + 1)
        masked = mask(content) if len(spots) > 1 else None
        at = min(spots, key=lambda x: ink(masked[x:x + len(new)])) if masked else spots[0]
        content = content[:at] + old + content[at + len(new):]
    return content


def turn_base(ops, final):
    """(비교 기준 파일, 그 기준에 넣지 못한 앞쪽 수정들).
    수정 직전 파일을 정확히 아는 가장 앞 수정이 있으면 그 파일에서 시작해 그보다 앞선 수정만 되돌린다(그 뒤 수정은 되돌릴 필요가 없다).
    없으면 지금 파일에서 모든 수정을 뒤에서부터 되돌린다. 중간에 자리를 모르는 수정을 만나면 거기서 멈추고,
    그때까지의 글을 기준으로 쓰고 남은 앞쪽 수정은 따로 본다."""
    start, content = len(ops), final
    for k, op in enumerate(ops):
        pre = pre_state(op)
        if pre is not None:
            if pre == "" and op[2].get("tool") in ("Write", "patch"):
                return "", []           # 이번 턴에 새로 만든 파일이다. 지금 글 전체가 이번 턴 글이다
            start, content = k, pre
            break
    for j in range(start - 1, -1, -1):
        before = undo(ops[j], content)
        if before is None:
            return content, ops[:j + 1]
        content = before
    return content, []


def file_targets(path, ops):
    """이번 턴에 이 파일에서 바뀌어 지금 남아 있는 글. (문장 검사할 글, 원문) 목록."""
    final = read_file(path)
    if final is None:
        return []                       # 지웠거나 옮겼다
    base, rest = turn_base(ops, final)
    out = []
    spans = net_spans(base, final)
    if spans:
        out.append((keep(mask_file(path, final), spans) if path.endswith(".md") else None, keep(final, spans)))
    masked = mask_file(path, final)     # 기준에 넣지 못한 수정: 새 글이 지금 파일에 있는 자리를 찾아 파일 전체 기준으로 본다
    for kind, text, extra in rest:
        pairs = extra.get("edits") or [(None, text, False)]
        if extra.get("tool") == "patch":    # 패치는 더한 줄마다, 바로 앞에서 뺀 줄과 짝지어 본다(문맥 줄이 끼어 한 덩어리로는 못 찾는다)
            pairs = []
            for hunk in extra.get("hunks") or []:
                removed = []
                for l in hunk:
                    if l.startswith("-"):
                        removed.append(l[1:])
                    elif l.startswith("+"):
                        pairs.append((removed.pop(0) if removed else None, l[1:], False))
                    else:
                        removed = []
        for old, new, _ in pairs:
            spots, i = [], final.find(new) if new else -1
            while i >= 0:
                spots.append(i)
                i = final.find(new, i + 1)
            if not spots:
                continue                # 지금 파일에 없다(뒤에 고쳤거나 지웠다)
            spans = changed_spans(old, new) if old else None
            at = min(spots, key=lambda x: ink(keep(masked[x:x + len(new)], spans)))   # 여러 자리면 코드 안 쪽(오탐 피하기)
            out.append((keep(masked[at:at + len(new)], spans) if path.endswith(".md") else None,
                        keep(final[at:at + len(new)], spans)))
    return out


def escapes(text):
    """정규식 범위(앞뒤에 -)가 아닌 한글 이스케이프."""
    for m in ESCAPE.finditer(text):
        if text[m.end():m.end() + 1] == "-" or text[max(0, m.start() - 1):m.start()] == "-":
            continue
        yield m


def snippet(text, m):
    s = text[max(0, m.start() - 15):m.end() + 15].replace("\n", " ")
    return "…%s…" % re.sub(r"\s+", " ", s).strip()


def id_mentions(body, raw):
    """답 한 조각에서 (자리, 종류, 키, 보이는 번호, 빠진 것 목록). 빠진 것이 없으면 제목을 갖춘 언급이다."""
    out = []
    for m in PR_REF.finditer(body):
        missing = []
        before = REPO_BEFORE.search(raw[max(0, m.start() - 120):m.start()])
        if not before or before.group(1).lower() in NOT_REPO:
            missing.append("repo")
        if not TITLE_AFTER.match(body, m.end()):
            missing.append("title")
        out.append((m.start(), "pr", "PR #" + m.group(1), "PR #" + m.group(1), missing, m))
    for rx, kind in ((ISSUE_REF, "issue"), (SESSION_REF, "session")):
        for m in rx.finditer(body):
            missing = [] if TITLE_AFTER.match(body, m.end()) else ["title"]
            out.append((m.start(), kind, m.group(0), m.group(0), missing, m))
    return sorted(out, key=lambda x: x[0])


def id_hits(answers):
    """답 조각들(차례대로, (가린 글, 원문))에서 번호 · ID 지적. PR · 이슈는 제목을 갖춘 언급 뒤의 반복은 넘긴다."""
    titled, found = set(), {}             # found: 키 → [종류, 보이는 번호, 빠진 것, 첫 자리 조각, 곳 수]
    for body, raw in answers:
        body = LINK.sub(blank, body)
        for _, kind, key, shown, missing, m in id_mentions(body, raw):
            if not missing:
                titled.add(key)
                continue
            if kind != "session" and key in titled:
                continue
            if key in found:
                found[key][4] += 1
            else:
                found[key] = [kind, shown, missing, snippet(body, m), 1]
    hits = []
    for kind, shown, missing, where, count in found.values():
        many = "(%d곳)" % count if count > 1 else ""
        if kind == "session":
            what = '%s 뒤에 괄호로 맡은 일이 없습니다%s. 세션 ID는 말할 때마다 "%s(맡은 일)"처럼 쓰세요' % (shown, many, shown)
        elif kind == "issue":
            what = '%s 뒤에 괄호 제목이 없습니다%s. 처음 말할 때 "%s(제목)"처럼 쓰세요' % (shown, many, shown)
        else:
            lack = {("repo",): "앞에 저장소 이름이 없습니다", ("title",): "뒤에 괄호 제목이 없습니다",
                    ("repo", "title"): "앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다"}[tuple(missing)]
            what = '%s %s%s. 처음 말할 때 "저장소 %s(제목)"처럼 쓰세요' % (shown, lack, many, shown)
        hits.append("- 답: %s %s" % (what, where))
    return hits


def find(pieces):
    hits, files = [], {}
    targets = []                       # (어디, 문장 검사할 글, 원문)
    answers = []                       # 번호 · ID 검사용 (가린 글, 원문)
    for _, kind, path, text, cwd, extra in pieces:
        if kind == "answer" and text:
            body = mask(text)
            if ECHO.search(body):
                hits.append(ECHO_HIT)
                body = ECHO.sub(blank, body)
            targets.append(("답", body, None))
            answers.append((body, text))
        elif kind in ("write", "edit") and path and not skip_file(path):
            files.setdefault(path, []).append((kind, text, extra))
        elif kind == "shell" and text:
            for msg in commit_messages(text, cwd):
                targets.append(("커밋 메시지", mask(msg), msg))
    for path, ops in files.items():
        for body, raw in file_targets(path, ops):
            targets.append(("파일 %s" % os.path.basename(path), body, raw))
    for where, body, raw in targets:
        if body:
            for label, rx in PROSE_CHECKS:
                for m in rx.finditer(body):
                    hits.append("- %s: %s %s" % (where, label, snippet(body, m)))
        if raw:
            for m in escapes(raw):
                hits.append("- %s: 한글 이스케이프 %s" % (where, snippet(raw, m)))
        if raw and where == "커밋 메시지":
            for m in CREDIT.finditer(raw):
                hits.append("- %s: Claude 표기 %s" % (where, snippet(raw, m)))
    hits += id_hits(answers)
    return list(dict.fromkeys(hits))           # 같은 지적은 한 번만


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    keep = dict(list(state.items())[-200:])
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(keep, f)
    os.replace(tmp, STATE)


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.readlines()


def pieces_of(lines):
    codex = any('"type":"session_meta"' in l.replace(" ", "") for l in lines[:3])
    return list((codex_pieces if codex else claude_pieces)(lines))


def claude_stop_review(lines):
    """Claude Code 의 codex 플러그인이 띄운 Codex 종료 검토 세션인가.

    rollout 첫 줄 session_meta 의 originator 가 「Claude Code」이고, 사용자 메시지 하나가 검토 프롬프트
    (「<task>」 다음 줄이 REVIEW_MARK)로 시작하면 그렇다. 같은 플러그인으로 맡긴 작업이 이 문구가 든 파일을
    읽거나 고쳐도(도구 출력 · 패치 · 지시문 중간) 검토 세션으로 보지 않는다.
    """
    try:
        if json.loads(lines[0]).get("payload", {}).get("originator") != "Claude Code":
            return False
    except (IndexError, ValueError, AttributeError):
        return False
    for line in lines[1:]:
        if REVIEW_MARK not in line:
            continue
        try:
            p = json.loads(line).get("payload") or {}
        except (ValueError, AttributeError):
            continue
        if p.get("type") == "message" and p.get("role") == "user":
            for c in p.get("content") or []:
                if isinstance(c, dict) and REVIEW_PROMPT.match(c.get("text") or ""):
                    return True
    return False


def main():
    data = json.loads(sys.stdin.read() or "{}")
    path = data.get("transcript_path")
    if not path or not os.path.isfile(path):
        return {}
    lines = read_lines(path)
    if claude_stop_review(lines):
        return {}
    pieces = pieces_of(lines)
    if any(p[1] == "scheduled" for p in pieces):
        return {}
    key = data.get("session_id") or path
    state = load_state()
    turn = max([p[0] for p in pieces if p[1] == "prompt"] or [-1])
    if state.get(key, -1) > turn:                 # 이 지시 안에서 이미 한 번 되돌렸다
        return {}
    hits = find(p for p in pieces if p[0] > turn)
    if not hits:
        return {}
    state[key] = len(lines) - 1
    save_state(state)
    shown = hits[:MAX_HITS] + (["- 그 밖에 %d곳" % (len(hits) - MAX_HITS)] if len(hits) > MAX_HITS else [])
    return {"decision": "block", "reason": (
        "문체 검사에 걸린 곳이 %d곳 있습니다. 고칠 수 있으면 고치세요(답이면 고친 문장을 다시 쓰고, 파일 · 커밋이면 고칩니다). "
        "남의 글 인용처럼 고치면 안 되는 것이면 이유를 한 줄 말하고 끝내세요. 이 확인은 같은 작업 묶음에 한 번만 합니다.\n%s"
        % (len(hits), "\n".join(shown)))}


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--dump":
        for n, kind, name, text, cwd, _ in pieces_of(read_lines(sys.argv[2])):
            print("%5d %-9s %s %s" % (n, kind, name, text[:120].replace("\n", " ")))
            if kind == "shell":
                for msg in commit_messages(text, cwd):
                    print("      커밋 메시지: %s" % msg[:120].replace("\n", " "))
        sys.exit(0)
    try:
        out = main()
    except Exception:            # 훅 고장으로 종료를 막지 않는다
        out = {}
    print(json.dumps(out, ensure_ascii=False))
