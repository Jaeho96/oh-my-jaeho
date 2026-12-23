#!/usr/bin/env python3
"""남아 있는 git 워크트리를 모아 지워도 되는지 판단할 근거를 보여 준다. 아무것도 지우거나 고치지 않는다.

    python3 tools/worktree_check.py [찾을 폴더 ...]   # 폴더를 안 주면 tools/worktree_check.local.toml 의 roots
    python3 tools/worktree_check.py --json            # 기계가 읽는 출력
    python3 tools/worktree_check.py --no-gh           # GitHub에 묻지 않는다(squash 머지를 못 알아본다)

나누는 기준:
- 후보: 기본 브랜치에 들어갔고, 커밋 안 한 변경 · 쓰는 프로세스 · 최근 활동이 없고, 여기에만 있는 파일도 없다.
- 확인 필요: 위와 같은데 .env처럼 git이 무시하는 파일이 본체와 다르거나 여기에만 있다.
- 남겨 둠: 머지가 확인되지 않았거나, 변경이 있거나, 쓰는 중이거나, 최근에 움직였거나, 잠겼다.
- 폴더 없음: git 기록만 남았다.

확인하지 못한 것은 후보로 올리지 않는다. 파일은 본체와 같은지만 비교하고 내용은 출력하지 않는다.
fetch를 하지 않으므로 받아 두지 않은 머지는 "머지 확인 안 됨"으로 나온다.
작업 폴더를 옮기지 않고 절대 경로로만 파일을 고치는 세션은 "최근 활동"과 "커밋 안 한 변경"으로만 드러난다.
"""
from __future__ import annotations

import argparse
import filecmp
import json
import os
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LOCAL_CONFIG = Path(__file__).resolve().parent / "worktree_check.local.toml"
MAX_DEPTH = 3
WORKERS = 6
PR_LIMIT = 500
# 다시 만들 수 있는 폴더 · 파일. 여기 없는 무시 파일은 사람이 보게 남긴다.
REGENERABLE = {
    "node_modules", "dist", "build", "out", "coverage", ".next", ".turbo", ".cache", ".vite", ".gradle",
    ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".DS_Store",
    "next-env.d.ts", "playwright-report", "test-results",
}
REGENERABLE_SUFFIX = (".pyc", ".tsbuildinfo", ".egg-info")
LABEL = {"candidate": "후보", "look": "확인 필요", "keep": "남겨 둠", "missing": "폴더 없음"}


def run(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    # 읽기만 한다: git status 가 index 를 새로 쓰지 않게 잠금을 끈다
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, errors="replace")


def git(path: Path, *args: str) -> str | None:
    r = run(["git", "-C", str(path), *args])
    return r.stdout if r.returncode == 0 else None


def find_repos(roots: list[Path]) -> list[Path]:
    """roots 아래에서 저장소의 공용 git 폴더를 찾는다(같은 저장소는 한 번만)."""
    found: set[Path] = set()
    for root in roots:
        base = len(root.parts)
        for dp, dn, fn in os.walk(root):
            here = Path(dp)
            if ".git" in dn or ".git" in fn:
                out = git(here, "rev-parse", "--path-format=absolute", "--git-common-dir")
                if out:
                    found.add(Path(out.strip()).resolve())
            if len(here.parts) - base >= MAX_DEPTH:
                dn[:] = []
            else:
                dn[:] = [d for d in dn if d not in REGENERABLE and d != ".git"]
    return sorted(found)


def parse_worktrees(text: str) -> list[dict]:
    """`git worktree list --porcelain -z` 출력을 읽는다. 첫 항목이 본체다."""
    items = []
    for block in text.split("\0\0"):
        d = {}
        for line in block.split("\0"):
            if line:
                key, _, val = line.partition(" ")
                d[key] = val
        if "worktree" in d:
            items.append(d)
    return items


def default_branch(repo: Path) -> str | None:
    out = git(repo, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    for name in ([out.strip()] if out else []) + ["origin/main", "origin/master"]:
        if git(repo, "rev-parse", "--verify", "-q", name + "^{commit}"):
            return name
    return None


def is_ancestor(repo: Path, a: str, b: str) -> bool:
    return git(repo, "merge-base", "--is-ancestor", a, b) is not None


def merged_prs(repo: Path) -> list[dict] | None:
    try:
        r = run(["gh", "pr", "list", "--state", "merged", "--limit", str(PR_LIMIT),
                 "--json", "number,headRefName,headRefOid,baseRefName"], cwd=repo)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError):
        return None


def match_pr(repo: Path, head: str, branch: str, base: str, prs: list[dict]) -> int | None:
    """기본 브랜치로 머지된 PR 가운데 이 HEAD를 담은 것. 머지 뒤에 더한 커밋이 있으면 잡지 않는다."""
    for pr in prs:
        if pr["baseRefName"] != base.removeprefix("origin/"):
            continue
        if pr["headRefOid"] == head:
            return pr["number"]
        if branch and pr["headRefName"] == branch and is_ancestor(repo, head, pr["headRefOid"]):
            return pr["number"]
    return None


def split_status(text: str) -> tuple[list[str], list[str]]:
    """`git status --porcelain -z --ignored` 출력을 (변경, 무시 파일)로 나눈다."""
    changed, ignored, skip = [], [], False
    for e in text.split("\0"):
        if skip:            # 이름 바꾸기는 옛 이름이 다음 칸에 따로 온다
            skip = False
        elif e[:2] == "!!":
            ignored.append(e[3:])
        elif e:
            changed.append(e[3:])
            skip = e[0] in "RC"
    return changed, ignored


def regenerable(rel: str) -> bool:
    return any(p in REGENERABLE or p.endswith(REGENERABLE_SUFFIX) for p in Path(rel).parts)


def only_here(wt: Path, main: Path, ignored: list[str]) -> list[str]:
    """무시 파일 가운데 본체에 없거나 내용이 다른 것. 링크는 원본이 따로 있으므로 뺀다."""
    out = []
    for rel in ignored:
        if regenerable(rel):
            continue
        p = wt / rel
        if p.is_symlink():
            continue
        files = [p]
        if p.is_dir():
            files = [Path(dp) / f for dp, _, fn in os.walk(p) for f in fn]
        for f in files:
            r = f.relative_to(wt)
            if f.is_symlink() or regenerable(str(r)):
                continue
            twin = main / r
            try:
                if not twin.is_file():
                    out.append(f"{r}(본체에 없음)")
                elif not filecmp.cmp(f, twin, shallow=False):
                    out.append(f"{r}(본체와 다름)")
            except OSError:
                out.append(f"{r}(비교 못 함)")
    return out


def processes() -> list[tuple[int, int, str, str]] | None:
    """(pid, ppid, 작업 폴더, 명령). 이 스크립트와 그 부모는 뺀다. 못 읽으면 None."""
    try:
        ps = run(["ps", "-Ao", "pid=,ppid=,command="])
        ls = run(["lsof", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"])
    except OSError:
        return None
    if ps.returncode or not ls.stdout:
        return None
    cwd, pid = {}, 0
    for line in ls.stdout.splitlines():
        if line[0] == "p":
            pid = int(line[1:])
        elif line[0] == "n":
            cwd[pid] = line[1:]
    rows = {}
    for line in ps.stdout.splitlines():
        a, b, cmd = (line.split(None, 2) + [""])[:3]
        rows[int(a)] = (int(b), cmd)
    me, mine = os.getpid(), set()
    while me in rows and me not in mine:
        mine.add(me)
        me = rows[me][0]
    return [(p, pp, cwd.get(p, ""), cmd) for p, (pp, cmd) in rows.items() if p not in mine and pp != os.getpid()]


def users_of(wt: Path, procs: list[tuple[int, int, str, str]]) -> list[str]:
    path, out = str(wt), []
    for pid, ppid, cwd, cmd in procs:
        if cwd == path or cwd.startswith(path + "/") or path + "/" in cmd or cmd.endswith(path) or path + " " in cmd:
            name = os.path.basename(cmd.split(" ")[0]) or "?"
            out.append(f"{name} {pid}" + ("(부모 없이 남음)" if ppid == 1 else ""))
    return out


def last_active(wt: Path, changed: list[str]) -> float:
    """마지막 커밋 · 체크아웃 · 커밋 안 한 파일 수정 가운데 가장 늦은 시각."""
    times = []
    gitdir = git(wt, "rev-parse", "--absolute-git-dir")
    paths = [Path(gitdir.strip()) / n for n in ("HEAD", "logs/HEAD")] if gitdir else []
    for p in paths + [wt / c for c in changed]:
        try:
            times.append(p.lstat().st_mtime)
        except OSError:
            pass
    return max(times, default=time.time())


def judge(f: dict, recent_days: float) -> tuple[str, list[str]]:
    """모은 사실로 묶음과 이유를 정한다."""
    if f["missing"]:
        return "missing", ["git 기록만 남음"]
    why = []
    if f["merged"] is None:
        why.append("머지 확인 안 됨")
    if f["status_failed"]:
        why.append("git status 실패")
    if f["changed"]:
        why.append(f"커밋 안 한 변경 {f['changed']}개")
    if f["users"] is None:
        why.append("쓰는 프로세스 확인 못 함")
    elif f["users"]:
        why.append("쓰는 중: " + ", ".join(f["users"][:3]) + (f" 외 {len(f['users']) - 3}개" if len(f["users"]) > 3 else ""))
    if f["idle_days"] < recent_days:
        why.append("최근 활동")
    if f["locked"]:
        why.append("잠김")
    if why:
        return "keep", why
    if f["only_here"]:
        n = len(f["only_here"])
        return "look", ["무시 파일 " + ", ".join(f["only_here"][:3]) + (f" 외 {n - 3}개" if n > 3 else "")]
    return "candidate", []


def inspect(common: Path, use_gh: bool, procs, recent_days: float, notes: list[str]) -> list[dict]:
    items = parse_worktrees(git(common, "worktree", "list", "--porcelain", "-z") or "")
    if len(items) < 2:
        return []
    main = Path(items[0]["worktree"])
    base = default_branch(common)
    if not base:
        notes.append(f"{main.name}: origin 기본 브랜치를 찾지 못해 머지 여부를 확인하지 못함")
    prs, rows = None, []
    for w in items[1:]:
        wt, head = Path(w["worktree"]), w.get("HEAD", "")
        branch = w.get("branch", "").removeprefix("refs/heads/")
        f = {"repo": main.name, "path": str(wt), "branch": branch or f"(브랜치 없음 {head[:7]})",
             "missing": not wt.is_dir(), "locked": "locked" in w, "merged": None, "changed": 0,
             "status_failed": False, "users": [], "idle_days": 0.0, "only_here": []}
        if not f["missing"]:
            if base and is_ancestor(common, head, base):
                f["merged"] = base
            elif base and use_gh:
                if prs is None:
                    prs = merged_prs(main)
                    if prs is None:
                        notes.append(f"{main.name}: GitHub에서 PR을 읽지 못함(squash 머지는 \"머지 확인 안 됨\"으로 나옴)")
                        prs = []
                    elif len(prs) == PR_LIMIT:
                        notes.append(f"{main.name}: 머지된 PR을 최근 {PR_LIMIT}개까지만 봄")
                num = match_pr(common, head, branch, base, prs)
                f["merged"] = f"PR {num}" if num else None
            st = git(wt, "status", "--porcelain", "-z", "--ignored")
            f["status_failed"] = st is None
            changed, ignored = split_status(st or "")
            f["changed"] = len(changed)
            f["only_here"] = only_here(wt, main, ignored)
            f["users"] = None if procs is None else users_of(wt, procs)
            f["idle_days"] = round((time.time() - last_active(wt, changed)) / 86400, 1)
        f["group"], f["why"] = judge(f, recent_days)
        rows.append(f)
    return rows


def show(rows: list[dict], notes: list[str]) -> None:
    n = {g: sum(r["group"] == g for r in rows) for g in LABEL}
    print(f"워크트리 {len(rows)}개: " + " · ".join(f"{LABEL[g]} {n[g]}" for g in LABEL))
    for g in LABEL:
        if not n[g]:
            continue
        print(f"\n[{LABEL[g]}]")
        repo = None
        for r in sorted((r for r in rows if r["group"] == g), key=lambda r: (r["repo"], -r["idle_days"])):
            if r["repo"] != repo:
                repo = r["repo"]
                print(f"  {repo}")
            facts = ([f"머지됨({r['merged']})"] if r["merged"] else []) + r["why"]
            if g != "missing":
                facts.append(f"{r['idle_days']:.0f}일 전")
            path = r["path"].replace(str(Path.home()), "~", 1)
            print(f"    {path}\n      {r['branch']} | " + " | ".join(facts))
    if notes:
        print("\n[확인하지 못한 것]")
        for x in notes:
            print(f"  {x}")


def main() -> int:
    ap = argparse.ArgumentParser(description="남은 git 워크트리를 점검한다(읽기 전용)")
    ap.add_argument("roots", nargs="*", help="저장소를 찾을 폴더")
    ap.add_argument("--days", type=float, default=3, help="이 일수 안에 움직였으면 남겨 둔다(기본 3)")
    ap.add_argument("--no-gh", action="store_true", help="GitHub에 묻지 않는다")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    roots = a.roots
    if not roots and LOCAL_CONFIG.exists():
        roots = tomllib.loads(LOCAL_CONFIG.read_text(encoding="utf-8")).get("roots", [])
    paths = [Path(r).expanduser().resolve() for r in roots]
    bad = [str(p) for p in paths if not p.is_dir()]
    if not paths or bad:
        print("폴더가 없음: " + ", ".join(bad) if bad else f"찾을 폴더를 인자로 주거나 {LOCAL_CONFIG.name}에 roots를 적는다", file=sys.stderr)
        return 2
    procs, notes, rows = processes(), [], []
    if procs is None:
        notes.append("프로세스 목록을 읽지 못해 후보를 내지 않음")
    with ThreadPoolExecutor(WORKERS) as pool:
        for part in pool.map(lambda c: inspect(c, not a.no_gh, procs, a.days, notes), find_repos(paths)):
            rows += part
    if a.json:
        print(json.dumps({"worktrees": rows, "notes": notes}, ensure_ascii=False, indent=2))
    else:
        show(rows, notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
