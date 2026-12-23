"""임시 저장소를 만들어 묶음이 맞게 갈리는지 본다. GitHub에는 묻지 않는다."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import worktree_check as wc

ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "you@example.com",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "you@example.com"}


def g(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def commit(cwd, name):
    (cwd / name).write_text(name)
    g(cwd, "add", name)
    g(cwd, "commit", "-qm", name)


def age(wt, days=30):
    d = Path(g(wt, "rev-parse", "--absolute-git-dir"))
    t = time.time() - days * 86400
    for n in ("HEAD", "logs/HEAD"):
        os.utime(d / n, (t, t))


@pytest.fixture
def repo(tmp_path):
    tmp_path = tmp_path.resolve()
    g(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    r = tmp_path / "work" / "app"
    r.mkdir(parents=True)
    g(r, "init", "-q", "-b", "main")
    g(r, "remote", "add", "origin", str(tmp_path / "origin.git"))
    (r / ".gitignore").write_text(".env\nnode_modules/\nlocal/\n")
    g(r, "add", ".gitignore")
    commit(r, "a")
    g(r, "push", "-q", "-u", "origin", "main")
    (r / ".env").write_text("SECRET=same")
    return r


def add(repo, name):
    wt = repo.parent / name
    g(repo, "worktree", "add", "-q", "-b", name, str(wt))
    return wt


def check(repo, procs=(), prs=None, monkeypatch=None):
    if prs is not None:
        monkeypatch.setattr(wc, "merged_prs", lambda _: prs)
    notes = []
    rows = []
    for c in wc.find_repos([repo.parent]):
        rows += wc.inspect(c, prs is not None, None if procs is None else list(procs), 3, notes)
    return {Path(r["path"]).name: r for r in rows}


def test_merged_clean_old_is_candidate_and_nothing_changes(repo):
    wt = add(repo, "done")
    (wt / "node_modules").mkdir()
    (wt / "node_modules" / "x").write_text("x")
    (wt / ".env").write_text("SECRET=same")
    age(wt)
    index = Path(g(wt, "rev-parse", "--absolute-git-dir")) / "index"
    before = index.stat().st_mtime_ns
    assert check(repo)["done"]["group"] == "candidate"
    assert wt.is_dir() and index.stat().st_mtime_ns == before


@pytest.mark.parametrize("content,word", [("SECRET=other", "본체와 다름"), (None, "본체에 없음")])
def test_local_only_ignored_file_needs_a_look_without_leaking(repo, content, word, capsys):
    wt = add(repo, "env")
    if content:
        (wt / ".env").write_text(content)
    else:
        (wt / "local").mkdir()
        (wt / "local" / "note").write_text("SECRET=note")
    age(wt)
    row = check(repo)["env"]
    assert row["group"] == "look" and word in row["why"][0]
    wc.show([row], [])
    assert "SECRET" not in capsys.readouterr().out


def test_kept_when_unmerged_dirty_recent_locked_or_in_use(repo):
    a = add(repo, "unmerged"); commit(a, "b"); age(a)
    b = add(repo, "dirty"); (b / "new").write_text("n"); age(b)
    add(repo, "recent")
    d = add(repo, "locked"); g(repo, "worktree", "lock", str(d)); age(d)
    e = add(repo, "used"); age(e)
    f = add(repo, "used-not"); age(f)
    rows = check(repo, procs=[(77, 1, str(e / "src"), "/usr/bin/node vitest")])
    assert "머지 확인 안 됨" in rows["unmerged"]["why"]
    assert "커밋 안 한 변경 1개" in rows["dirty"]["why"]
    assert rows["recent"]["why"] == ["최근 활동"]
    assert rows["locked"]["why"] == ["잠김"]
    assert rows["used"]["why"] == ["쓰는 중: node 77(부모 없이 남음)"]
    assert rows["used-not"]["group"] == "candidate"     # 이름 앞부분만 같은 폴더를 쓰는 중으로 보지 않는다


def test_unknown_processes_never_become_candidates(repo):
    age(add(repo, "x"))
    assert check(repo, procs=None)["x"]["group"] == "keep"


def test_squash_merge_found_by_pr_but_not_with_later_commits(repo, monkeypatch):
    wt = add(repo, "squash"); commit(wt, "b"); age(wt)
    pr = {"number": 5, "headRefName": "squash", "headRefOid": g(wt, "rev-parse", "HEAD"), "baseRefName": "main"}
    assert check(repo, prs=[pr], monkeypatch=monkeypatch)["squash"]["merged"] == "PR 5"
    assert check(repo, prs=[{**pr, "baseRefName": "other"}], monkeypatch=monkeypatch)["squash"]["merged"] is None
    commit(wt, "c"); age(wt)
    assert check(repo, prs=[pr], monkeypatch=monkeypatch)["squash"]["merged"] is None


def test_missing_folder(repo):
    wt = add(repo, "gone")
    subprocess.run(["rm", "-rf", str(wt)], check=True)
    assert check(repo)["gone"]["group"] == "missing"


def test_status_rename_takes_two_fields():
    assert wc.split_status("R  new\0old\0?? x\0!! .env\0") == (["new", "x"], [".env"])
