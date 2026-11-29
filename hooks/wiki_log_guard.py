#!/usr/bin/env python3
"""작업을 끝낼 때 공유 LLM Wiki 에 기록했는지 확인하는 Stop 훅 (Claude Code · Codex 공용).

마지막 위키 기록 이후 파일을 고쳤거나 도구를 여러 번 썼는데 raw/ 기록이 없으면, 끝내지 말고 기록하라고 되돌려 보낸다.
- 같은 작업 묶음에는 한 번만 묻는다 — 세션마다 어디까지 물었는지 적어 둔다.
- 예약 작업 세션(첫 지시가 <scheduled-task)과 이미 한 번 되돌린 턴(stop_hook_active)은 통과시킨다.
- 파일을 고치지 않았으면 도구를 MIN_CALLS 번 이상 썼을 때만 묻는다. 2026-10-20~29 Claude Code 세션에서 이 훅이 막은
  50건 중 26건이 파일을 고치지 않은 턴이었고, 그중 22건이 도구 호출 20회 미만이었다(2026-10-29 사용자 결정으로 8 → 20).
- Claude Code 의 codex 플러그인이 턴 끝마다 띄우는 Codex 종료 검토 세션은 통과시킨다. 검토만 하는 세션이라 남길 기록이 없다.
- 기록할 만한 일이 아니었으면 모델이 이유를 한 줄 말하고 끝낼 수 있다.
- 이 세션이 쓴 기록의 파일명 시각이 저장한 시각보다 늦으면 되돌려 보낸다 — 시각을 짐작해 쓴 것이다.
  2026-10-23 점검에서 Claude Code 기록 108건 중 33건이 실제보다 최대 34분 늦은 이름이었다.
  지난번 확인 뒤에 쓴 기록 중 MAX_AGE 안에 저장된 것만 본다. 이미 올라가 링크가 걸린 옛 기록의 이름을 바꾸게 하면 안 된다.
- 오류가 나면 언제나 통과시킨다. 훅 고장이 작업 종료를 막으면 안 된다.
- 개인 작업 폴더(WIKI_GUARD_PERSONAL_DIRS) 안에서 연 세션은 통과시킨다(2026-11-19 사용자 지시).
- 개인 일(이직 준비 · 개인 공부 · 사이드 프로젝트 · 생활)은 위키 personal/raw/ 에 기록한다(2026-11-29 사용자 지시,
  그 전에는 기록하지 않았다). 되돌릴 때 그렇게 안내하고, personal/raw/ 에 쓴 기록도 기록으로 센다.
- Claude Code 자동 메모리(~/.claude/projects/*/memory/)를 고친 것은 파일 수정으로 세지 않는다(도구 호출로만 센다).
  메모리만 고친 턴을 막아 사용자가 「Stop hook error」를 봤다(2026-11-06).
- 데스크톱 앱의 작업 목록 도구(mcp__ccd_turn__*)는 파일 수정으로 세지 않는다. update_plan 의 「update」가 MCP 쓰기
  이름에 걸려, 파일을 하나도 고치지 않은 턴까지 되돌렸다(2026-11-24).
- 고친 파일이 개인 노트(WIKI_GUARD_PERSONAL_NOTES)나 개인 작업 폴더뿐인 묶음은 통과시킨다(2026-11-24 사용자 지시).
  회사 일 노트(WIKI_GUARD_WORK_NOTES)는 개인 노트로 보지 않는다. 셸로 고친 것은 무엇을 고쳤는지 모르므로 개인
  수정으로 세지 않고, 같은 묶음에 커밋 · 푸시 · PR 이 있으면 통과시키지 않는다. Claude Code 만 본다.
- 기록을 셀 때 Write · Edit 와 MCP 는 경로 글자로, 셸은 시간으로 본다. 셸 호출이 시작해서 결과가 돌아오기까지
  raw/ 기록 파일이 바뀌었고 명령에 raw 라는 낱말이 있으면 그 호출이 쓴 기록이다. 경로를 변수로 조립해도 센다.
  예전에는 셸 명령에 "LLM Wiki/raw/" 가 글자 그대로 있어야만 세서, 같은 일로 다섯 번 잘못 막았다
  (2026-10-22 · 10-29 · 11-02). 시간으로 이 세션에 묶이므로 다른 세션 · 다른 맥이 쓴 기록은 세지 않는다.

환경 변수: WIKI_RAW_DIR(기본 ~/Documents/Obsidian Vault/LLM Wiki/raw) · WIKI_GUARD_MIN_CALLS(기본 20)
          · WIKI_GUARD_STATE(기본 ~/.omj/wiki-guard.json) · WIKI_GUARD_AHEAD_SEC(기본 120) · WIKI_GUARD_MAX_AGE_SEC(기본 1800)
          · WIKI_GUARD_WINDOW_SLACK_SEC(기본 2, 셸 호출 시간 앞뒤 여유)
          · WIKI_GUARD_PERSONAL_DIRS(기본 ~/Documents/workspace:~/JaehoDocuments, 콜론으로 구분)
          · WIKI_GUARD_PERSONAL_NOTES(기본 ~/Documents/Obsidian Vault/나의 지식그래프, 콜론으로 구분)
          · WIKI_GUARD_WORK_NOTES(기본 회사일, 개인 노트 폴더 바로 아래에서 이 낱말로 시작하는 폴더는 회사 일)
Python 3.9 에서도 돈다(데스크톱 앱이 시스템 python3 로 훅을 부를 수 있다).
"""
import datetime
import json
import os
import re
import sys
import unicodedata

RAW_DIR = os.path.expanduser(os.environ.get("WIKI_RAW_DIR", "~/Documents/Obsidian Vault/LLM Wiki/raw"))
RAW_MARK = os.path.basename(os.path.dirname(RAW_DIR.rstrip("/"))) + "/" + os.path.basename(RAW_DIR.rstrip("/")) + "/"
MIN_CALLS = int(os.environ.get("WIKI_GUARD_MIN_CALLS", "20"))
STATE = os.path.expanduser(os.environ.get("WIKI_GUARD_STATE", "~/.omj/wiki-guard.json"))
AHEAD_SEC = int(os.environ.get("WIKI_GUARD_AHEAD_SEC", "120"))
MAX_AGE = int(os.environ.get("WIKI_GUARD_MAX_AGE_SEC", "1800"))
RAW_NAME = re.compile(re.escape(RAW_MARK) + r"(\d{8}T\d{6}-[^/\"'\s\\]+?\.md)")
# 개인 일 기록 자리(2026-11-29). 위키 안 personal/raw/ 에 쓴 기록도 기록으로 센다.
PERSONAL_RAW_DIR = os.path.join(os.path.dirname(RAW_DIR.rstrip("/")), "personal", "raw")
PERSONAL_RAW_MARK = "personal/raw/"


def is_record(text):
    return RAW_MARK in text or PERSONAL_RAW_MARK in text
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
MCP_WRITE = re.compile(r"(create|update|save|delete|send|publish|execute|move|upload|archive|trash|share|write|patch)", re.I)
SHELL_WRITE = re.compile(r"(>|\btee\b|\*\*\* (Add|Update) File|writeFile|write_text|\bcp\b|\bmv\b)")
CODEX_EDIT = re.compile(r"apply_patch|\*\*\* (Add|Update|Delete) File")
REVIEW_MARK = "Run a stop-gate review of the previous Claude turn."   # codex 플러그인 prompts/stop-review-gate.md 첫 줄
REVIEW_PROMPT = re.compile(r"\s*<task>\s*" + re.escape(REVIEW_MARK))

# 셸로 쓴 기록은 명령 글자가 아니라 시간으로 센다. 명령에 "LLM Wiki/raw/" 가 그대로 있어야만
# 세던 탓에, 경로를 변수로 조립한 기록을 다섯 번 못 셌다(2026-10-22 · 10-29 · 11-02).
# 글자 맞추기를 넓혀도 다른 적는 법에서 또 깨진다. 그래서 셸 호출이 시작해서 결과가 돌아오기까지
# 사이에 raw/ 의 기록 파일이 바뀌었으면 그 호출이 쓴 것으로 본다. 시간으로 이 세션에 묶이므로
# 다른 세션 · 다른 맥(wiki_sync 가 받아 온 것)이 쓴 기록은 세지 않는다.
# 명령에 raw 라는 낱말이 있어야 후보로 본다. 오래 도는 명령(예: codex exec) 동안 다른 쪽이
# 쓴 기록을 내 것으로 세지 않기 위해서다.
RAW_FILE = re.compile(r"^\d{8}T\d{6}-.+\.md$")
# Claude Code 자동 메모리(~/.claude/projects/<프로젝트>/memory/) 쓰기는 작업 파일 수정으로 세지 않는다.
# 사용자 지적을 메모리에 적기만 한 턴을 막아 「Stop hook error」가 떴다(2026-11-06). 도구 호출로는 센다.
MEMORY_PATH = re.compile(r"/\.claude/projects/[^/]+/memory/")
RAW_WORD = re.compile(r"\braw\b")
WINDOW_SLACK = float(os.environ.get("WIKI_GUARD_WINDOW_SLACK_SEC", "2"))
TASK_TOOL = re.compile(r"^mcp__ccd_turn__")          # 앱 화면의 작업 목록 · 마무리 상자. 파일을 고치지 않는다
PUBLISH = re.compile(r"\bgit\b[^\n;&|]*\b(commit|push)\b|\bgh\s+pr\s+(create|merge)\b")


def real(path):
    """견줄 수 있는 절대 경로. 한글 파일 이름은 자모가 풀린 꼴(NFD)로 올 때가 있어 합친 꼴로 맞춘다."""
    return unicodedata.normalize("NFC", os.path.realpath(os.path.expanduser(path)))


def dirs(name, default):
    return [real(p) for p in os.environ.get(name, default).split(":") if p.strip()]


PERSONAL_DIRS = dirs("WIKI_GUARD_PERSONAL_DIRS", "~/Documents/workspace:~/JaehoDocuments")
PERSONAL_NOTES = dirs("WIKI_GUARD_PERSONAL_NOTES", "~/Documents/Obsidian Vault/나의 지식그래프")
WORK_NOTES = unicodedata.normalize("NFC", os.environ.get("WIKI_GUARD_WORK_NOTES", "회사일"))


def inside(path, folders):
    return any(path == d or path.startswith(d + os.sep) for d in folders)


def personal_session(cwd):
    """개인 작업 폴더 안에서 연 세션인가."""
    return bool(cwd) and inside(real(cwd), PERSONAL_DIRS)


def personal_file(path):
    """개인 노트나 개인 작업 폴더의 파일인가. 상대 경로는 어디를 가리키는지 모르므로 아니라고 본다."""
    if not os.path.isabs(os.path.expanduser(path or "")):
        return False
    here = real(path)
    for d in PERSONAL_NOTES:
        if here.startswith(d + os.sep):
            return not (WORK_NOTES and here[len(d) + 1:].startswith(WORK_NOTES))
    return inside(here, PERSONAL_DIRS)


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


def epoch(d):
    """대화 기록 한 줄의 시각(epoch 초). 없거나 못 읽으면 None."""
    ts = d.get("timestamp")
    if not isinstance(ts, str):
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def recent_raw(since):
    """since(epoch 초) 뒤에 바뀐 raw · personal/raw 기록의 (파일명, 저장 시각)."""
    found = []
    for folder in (RAW_DIR, PERSONAL_RAW_DIR):
        try:
            with os.scandir(folder) as it:
                for e in it:
                    if RAW_FILE.match(e.name):
                        m = e.stat().st_mtime
                        if m >= since:
                            found.append((e.name, m))
        except OSError:
            pass
    return found


def by_time(events, shells, ended):
    """셸 후보 호출이 도는 동안 raw/ 기록이 바뀌었으면 그 호출을 기록 쓰기로 바꾼다.

    shells 는 {events 의 자리: (호출 id, 시작 시각)}, ended 는 {호출 id: 결과가 돌아온 시각}.
    결과가 아직 없는 호출(시각을 모르는 호출)은 보지 않는다.
    """
    spans = {}
    for i, (cid, start) in shells.items():
        end = ended.get(cid)
        if start is not None and end is not None:
            spans[i] = (start - WINDOW_SLACK, end + WINDOW_SLACK)
    if not spans:
        return events
    files = recent_raw(min(a for a, _ in spans.values()))
    for i, (a, b) in spans.items():
        names = tuple(name for name, m in files if a <= m <= b)
        if names:
            events[i] = (events[i][0], "raw", False, names)
    return events


def claude_events(lines):
    """(줄 번호, 종류, 수정 여부, 시간으로 찾은 기록 이름) — 종류는 call · raw · scheduled · personal · publish.

    personal 은 개인 파일 수정, publish 는 커밋 · 푸시 · PR 이 든 셸 호출이다. 둘 다 도구 호출로 센다.
    """
    events, shells, ended = [], {}, {}
    first_prompt = True
    for n, line in enumerate(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "user":
            c = d.get("message", {}).get("content")
            for x in c if isinstance(c, list) else []:
                if isinstance(x, dict) and x.get("type") == "tool_result" and x.get("tool_use_id"):
                    ended[x["tool_use_id"]] = epoch(d)
        if d.get("type") == "user" and first_prompt and not d.get("isMeta"):
            c = d.get("message", {}).get("content")
            text = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
            if text.strip():
                first_prompt = False
                if text.lstrip().startswith("<scheduled-task"):
                    events.append((n, "scheduled", False, ()))
        if d.get("type") != "assistant":
            continue
        for item in d.get("message", {}).get("content") or []:
            if not isinstance(item, dict) or item.get("type") != "tool_use":
                continue
            name, inp = item.get("name", ""), item.get("input") or {}
            blob = json.dumps(inp, ensure_ascii=False)
            if name in EDIT_TOOLS:
                path = inp.get("file_path") or inp.get("notebook_path") or ""
                if is_record(path):
                    events.append((n, "raw", True, ()))
                elif personal_file(path):
                    events.append((n, "personal", False, ()))
                else:
                    events.append((n, "call", not MEMORY_PATH.search(path), ()))
            elif name == "Bash":
                cmd = inp.get("command", "")
                if is_record(cmd) and SHELL_WRITE.search(cmd):
                    events.append((n, "raw", False, ()))
                else:
                    events.append((n, "publish" if PUBLISH.search(cmd) else "call", False, ()))
                    if RAW_WORD.search(cmd) and item.get("id"):
                        shells[len(events) - 1] = (item["id"], epoch(d))
            elif name.startswith("mcp__"):
                write = bool(MCP_WRITE.search(name.split("__")[-1])) and not TASK_TOOL.match(name)
                events.append((n, ("raw" if write and is_record(blob) else "call"), write, ()))
            else:
                events.append((n, "call", False, ()))
    return by_time(events, shells, ended)


def codex_events(lines):
    events, shells, ended = [], {}, {}
    for n, line in enumerate(lines):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        p = d.get("payload") or {}
        if d.get("type") != "response_item":
            continue
        if p.get("type") in ("custom_tool_call_output", "function_call_output"):
            if p.get("call_id"):
                ended[p["call_id"]] = epoch(d)
            continue
        if p.get("type") not in ("custom_tool_call", "function_call"):
            continue
        text = str(p.get("input") or p.get("arguments") or "")
        if is_record(text) and SHELL_WRITE.search(text):
            events.append((n, "raw", False, ()))
        else:
            events.append((n, "call", bool(CODEX_EDIT.search(text)) or p.get("name") == "apply_patch", ()))
            if RAW_WORD.search(text) and p.get("call_id"):
                shells[len(events) - 1] = (p["call_id"], epoch(d))
    return by_time(events, shells, ended)


def decide(events, start):
    """(막을지, 호출 수, 수정 수, 개인 파일만 고쳤는지). start 는 지난번에 묶음을 끊은 줄 — 그 뒤 일만 센다."""
    events = list(events)
    if any(k == "scheduled" for _, k, _, _ in events):
        return False, 0, 0, False
    last_raw = max([n for n, k, _, _ in events if k == "raw"] or [-1])
    begin = max(last_raw, start)
    batch = [(k, m) for n, k, m, _ in events if k in ("call", "personal", "publish") and n > begin]
    kinds = {k for k, _ in batch}
    edits = sum(1 for _, m in batch if m)
    if "personal" in kinds and "publish" not in kinds and not edits:    # 고친 것이 개인 파일뿐이다
        return False, len(batch), 0, True
    return (edits >= 1 or len(batch) >= MIN_CALLS), len(batch), edits, False


def ahead_names(events, lines, after):
    """after 줄 뒤에 이 세션이 쓴 raw 기록 중 파일명 시각이 저장 시각(mtime)보다 늦은 것."""
    names = set()
    for n, kind, _, found in events:
        if kind == "raw" and n > after:
            names.update(RAW_NAME.findall(lines[n]))
            names.update(found)                   # 경로를 변수로 적어 줄에 이름이 없어도 시간으로 찾은 것
    now = datetime.datetime.now()
    bad = []
    for name in sorted(names):
        path = os.path.join(RAW_DIR, name)
        if not os.path.isfile(path):          # 이미 이름을 고쳤다
            continue
        stamp = datetime.datetime.strptime(name[:15], "%Y%m%dT%H%M%S")
        written = datetime.datetime.fromtimestamp(os.path.getmtime(path))
        if (now - written).total_seconds() > MAX_AGE:   # 옛 기록 — 이미 올라가 링크가 걸렸다
            continue
        if (stamp - written).total_seconds() > AHEAD_SEC:
            bad.append(name)
    return bad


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


def reason(calls, edits):
    return (
        "공유 LLM Wiki 기록이 아직 없다 (마지막 기록 뒤 도구 호출 %d회 · 파일 수정 %d회). "
        "끝내기 전에 %s 에 PROTOCOL.md 형식으로 새 기록 파일 하나를 남겨라 — 파일명 YYYYMMDDTHHMMSS-<작성 도구>-<주제>-<고유값>.md, "
        "task_id · project · status(completed/progress/blocked) · 한 일 · 바꾼 파일 · 검증(실행하지 않은 것은 미실행) · 다음 단계 · 출처. "
        "저장한 뒤 다시 읽어 확인하고, 최종 답에 파일 이름을 한 줄로 적어라. "
        "기록할 만한 작업이 아니었으면(단순 조회·질문 답) 기록하지 말고 그 이유를 한 줄로 말한 뒤 끝내라. "
        "개인 일(이직 준비 · 개인 공부 · 사이드 프로젝트 · 생활)이었으면 raw/ 대신 %s 에 같은 형식으로 남겨라. "
        "이 확인은 같은 작업 묶음에 한 번만 한다." % (calls, edits, RAW_DIR, PERSONAL_RAW_DIR)
    )


def ahead_reason(names):
    return (
        "공유 LLM Wiki 기록의 파일명 시각이 실제로 저장한 시각보다 늦다: %s. "
        "시각을 짐작하지 말고 `date +%%Y%%m%%dT%%H%%M%%S` 로 받아, 이 세션이 방금 쓴 그 기록의 파일명과 created_at 을 "
        "실제 시각으로 고쳐라(mv 로 이름만 바꾼다. 다른 도구·세션의 기록은 건드리지 않는다)." % ", ".join(names)
    )


def main():
    data = json.loads(sys.stdin.read() or "{}")
    if data.get("stop_hook_active"):
        return {}
    if personal_session(data.get("cwd")):
        return {}
    path = data.get("transcript_path")
    if not path or not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    codex = any('"type":"session_meta"' in l.replace(" ", "") for l in lines[:3])
    if codex and claude_stop_review(lines):
        return {}
    key = data.get("session_id") or path
    state = load_state()
    events = list((codex_events if codex else claude_events)(lines))
    block, calls, edits, personal = decide(events, state.get(key, -1))
    after = state.get(key + "#ahead", -1)
    if not isinstance(after, int):                    # 첫 판이 남긴 목록 — 지금부터 본다
        after = len(lines) - 1
    ahead = ahead_names(events, lines, after)
    state[key + "#ahead"] = len(lines) - 1            # 다음에는 이 뒤에 쓴 기록만 본다
    reasons = []
    if personal:                                      # 묶음을 끊는다 — 다음 턴의 회사 일까지 개인 일로 넘기지 않게
        state[key] = len(lines) - 1
    if block:
        state[key] = len(lines) - 1
        reasons.append(reason(calls, edits))
    if ahead:
        reasons.append(ahead_reason(ahead))
    save_state(state)
    if not reasons:
        return {}
    return {"decision": "block", "reason": " / ".join(reasons)}


if __name__ == "__main__":
    try:
        out = main()
    except Exception:            # 훅 고장으로 종료를 막지 않는다
        out = {}
    print(json.dumps(out, ensure_ascii=False))
