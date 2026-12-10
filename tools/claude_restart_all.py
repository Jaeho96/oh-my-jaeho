#!/usr/bin/env python3
"""herdr pane에 떠 있는 Claude Code 세션을 같은 대화로 한 번에 다시 띄운다.

`claude -c`는 폴더에서 가장 최근 대화를 이어 붙인다. 그래서 같은 폴더에 세션이 둘 이상이면
둘 다 같은 대화로 열린다. 이 스크립트는 pane마다 실제로 붙어 있던 sessionId를
~/.claude/sessions/<pid>.json 에서 읽어 `claude --resume <sessionId>`로 다시 띄운다.
처음 띄울 때 준 옵션(예: --dangerously-skip-permissions)은 그대로 넘긴다.

건너뛰는 pane:
  - 이 스크립트를 실행한 pane
  - idle · done이 아닌 세션(작업 중, 승인 대기)
  - 입력창에 보내지 않은 글이 남은 세션
  - sessionId를 찾지 못한 세션

사용법:
  python3 tools/claude_restart_all.py            # 계획만 출력한다
  python3 tools/claude_restart_all.py --yes      # 실제로 다시 띄운다
  python3 tools/claude_restart_all.py --yes --only-outdated   # 설치된 버전보다 낮은 세션만
  python3 tools/claude_restart_all.py --yes w4:p1 w4:p2       # 고른 pane만
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time

SESSIONS_DIR = os.path.expanduser("~/.claude/sessions")
DROP_FLAGS = {"-c", "--continue"}
DROP_WITH_VALUE = {"-r", "--resume", "--session-id"}
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DIM = re.compile(r"\x1b\[2m.*?(?=\x1b\[0m|\x1b\[22m|$)")


def herdr(*args: str) -> dict:
    out = subprocess.run(["herdr", *args], capture_output=True, text=True, check=True).stdout
    return json.loads(out)["result"]


def herdr_text(*args: str) -> str:
    return subprocess.run(["herdr", *args], capture_output=True, text=True).stdout


def current_pane() -> str | None:
    try:
        return herdr("pane", "current")["pane"]["pane_id"]
    except Exception:
        return None


def process_info(pane: str) -> dict:
    return herdr("pane", "process-info", "--pane", pane)["process_info"]


def claude_argv(info: dict) -> list[str] | None:
    for p in info.get("foreground_processes", []):
        if p.get("argv0") == "claude" and p.get("argv"):
            return p["argv"]
    return None


def session_file(pid: int) -> dict:
    path = os.path.join(SESSIONS_DIR, f"{pid}.json")
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if data.get("pid") == pid else {}


def unsent_input(pane: str) -> str:
    """입력창(마지막 ❯ 줄)에 남은 글을 돌려준다. 비어 있으면 빈 문자열.

    흐린 글씨(ESC[2m)는 Claude Code가 빈 입력창에 띄우는 추천 문구다. 사람이 친 글이
    아니므로 빼고 본다(2026-11-18, 추천 문구 3개를 보내지 않은 입력으로 보고 건너뛰었다).
    """
    text = herdr_text("agent", "read", pane, "--source", "recent-unwrapped", "--lines", "80",
                      "--format", "ansi")
    lines = [ln for ln in text.splitlines() if ANSI.sub("", ln).startswith("❯")]
    if not lines:
        return ""
    typed = ANSI.sub("", DIM.sub("", lines[-1])).replace("\r", "")
    return typed[1:].strip()


def resume_argv(argv: list[str], session_id: str) -> list[str]:
    out: list[str] = []
    skip_next = False
    for a in argv:
        if skip_next:
            skip_next = False
            continue
        if a in DROP_FLAGS:
            continue
        if a in DROP_WITH_VALUE:
            skip_next = True
            continue
        if any(a.startswith(f + "=") for f in DROP_WITH_VALUE):
            continue
        if out and a.startswith("--") and out[-1] == a:
            continue  # 별칭이 붙인 옵션이 겹친 경우(예: --dangerously-skip-permissions 두 번)
        out.append(a)
    return out + ["--resume", session_id]


def installed_version() -> str:
    out = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout
    return out.split()[0] if out else ""


def wait_for_shell(pane: str, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = process_info(pane)
        if info.get("foreground_process_group_id") == info.get("shell_pid"):
            return True
        time.sleep(0.5)
    return False


def wait_for_session(pane: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = process_info(pane)
        if claude_argv(info):
            s = session_file(info["foreground_process_group_id"])
            if s.get("sessionId"):
                return s
        time.sleep(0.5)
    return {}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("panes", nargs="*", help="다시 띄울 pane id(생략하면 전부)")
    ap.add_argument("--yes", action="store_true", help="계획을 출력한 뒤 실제로 다시 띄운다")
    ap.add_argument("--only-outdated", action="store_true", help="설치된 claude 버전보다 낮은 세션만")
    ap.add_argument("--timeout", type=float, default=30, help="pane마다 종료와 시작을 기다리는 초(기본 30)")
    args = ap.parse_args()

    me = current_pane()
    latest = installed_version()
    agents = [a for a in herdr("agent", "list")["agents"] if a.get("agent") == "claude"]
    if args.panes:
        agents = [a for a in agents if a["pane_id"] in args.panes]

    plan = []
    print(f"설치된 claude 버전: {latest or '미확인'}")
    for a in agents:
        pane = a["pane_id"]
        info = process_info(pane)
        argv = claude_argv(info)
        sess = session_file(info.get("foreground_process_group_id", -1))
        sid = sess.get("sessionId", "")
        ver = sess.get("version", "?")
        title = a.get("terminal_title_stripped", "")[:28]
        reason = ""
        if pane == me:
            reason = "이 스크립트를 실행한 pane"
        elif a.get("agent_status") not in ("idle", "done"):
            reason = f"상태 {a.get('agent_status')}"
        elif not argv or not sid:
            reason = "sessionId 없음"
        elif args.only_outdated and ver == latest:
            reason = "이미 최신 버전"
        else:
            left = unsent_input(pane)
            if left:
                reason = f"보내지 않은 입력: {left[:20]}"
        mark = "건너뜀" if reason else "재시작"
        print(f"  {pane:7} {mark:4}  {ver:9} {sid[:8] or '-':8}  {title:28}  {reason}")
        if not reason:
            plan.append((pane, sid, resume_argv(argv, sid)))

    if not plan:
        print("다시 띄울 세션이 없습니다.")
        return 0
    if not args.yes:
        print(f"\n{len(plan)}개를 다시 띄우려면 --yes 를 붙여 실행하세요.")
        return 0

    # 1. 모두에게 /exit 을 보내고 셸로 돌아올 때까지 기다린다.
    for pane, _, _ in plan:
        subprocess.run(["herdr", "pane", "run", pane, "/exit"], capture_output=True)
    ready = []
    for pane, sid, cmd in plan:
        if wait_for_shell(pane, args.timeout):
            ready.append((pane, sid, cmd))
        else:
            screen = [ln.strip() for ln in herdr_text(
                "agent", "read", pane, "--source", "recent-unwrapped", "--lines", "6").splitlines() if ln.strip()]
            last = screen[-1][:60] if screen else "화면 없음"
            print(f"  {pane}: {args.timeout:.0f}초 안에 종료되지 않아 다시 띄우지 않았습니다. 화면: {last}")

    # 2. 셸로 돌아온 pane에서만 같은 대화로 다시 띄운다.
    #    argv에는 별칭이 붙인 옵션까지 들어 있으므로 `command`로 별칭을 건너뛴다.
    for pane, _, cmd in ready:
        subprocess.run(["herdr", "pane", "run", pane, "command " + shlex.join(cmd)], capture_output=True)

    failed = 0
    for pane, sid, _ in ready:
        s = wait_for_session(pane, args.timeout)
        if s.get("sessionId") == sid:
            print(f"  {pane}: 다시 띄움 ({s.get('version')}, {sid[:8]})")
        else:
            failed += 1
            print(f"  {pane}: 확인 실패 (기대 {sid[:8]}, 실제 {s.get('sessionId', '없음')[:8]})")
    failed += len(plan) - len(ready)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
