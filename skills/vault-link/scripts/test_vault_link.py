"""vault_link 의 파일 편집 함수 시험. 모델은 부르지 않는다.

python3 -m pytest skills/vault-link/scripts/test_vault_link.py
"""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("vl", Path(__file__).with_name("vault_link.py"))
vl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vl)


def test_row_goes_inside_table_even_with_blank_line_after():
    # 2026-12-04: 행 정규식의 \s* 가 줄바꿈을 삼켜 표 뒤 빈 줄 다음에 붙던 버그
    t = "# A\n\n## 어디서 다뤘나\n\n| 층 | 위치 | 무엇 |\n|---|---|---|\n| a | [[x]] | y |\n\n> 메모\n\n## 관계\n- z\n"
    r = vl.add_node_row(t, "note", "h", "ev")
    assert "| y |\n| 🤖 미검토 | [[note#h]] | ev |\n\n> 메모" in r


def test_row_not_added_twice():
    t = "## 어디서 다뤘나\n\n| 층 | 위치 | 무엇 |\n|---|---|---|\n| a | [[note#h]] | y |\n"
    assert vl.add_node_row(t, "note", "", "ev") is None


def test_node_without_table_gets_section_before_related():
    t = "# B\n\n## 원 연구\n\n글\n\n---\n# Related Notes\n- q\n"
    r = vl.add_node_row(t, "n2", "", "e")
    assert r.index("## 어디서 다뤘나") < r.index("# Related Notes")
    assert "| 🤖 미검토 | [[n2]] | e |" in r


def test_note_section_appends_at_end_and_dedupes():
    # 유튜브 노트는 끝이 "# Related Notes" 다. 자막 원문 정규식이 깨지지 않게 그 뒤에 붙인다.
    n = "## 자막 원문\n\n글\n\n---\n\n# Related Notes\n- [[c]]\n"
    a = vl.add_note_section(n, [{"node": "X", "evidence": "e1"}])
    b = vl.add_note_section(a, [{"node": "X", "evidence": "e1"}, {"node": "Y", "evidence": "e2"}])
    assert b.startswith(n.rstrip("\n"))
    assert b.count("[[X]]") == 1 and "- [[Y]]: e2" in b


def test_clean_line_strips_table_breakers():
    assert vl.clean_line("빌드·배포 | [[링크]] **굵게** — 끝") == "빌드 · 배포 / 링크 굵게 , 끝"


def test_parse_answer_ignores_trailing_text():
    # 모델이 JSON 뒤에 설명이나 두 번째 객체를 붙이면 "Extra data"로 실패했다(2026-12-07, Qwen 영상 노트).
    res = '여기 답입니다.\n{"links": [], "new_terms": ["MoE"]}\n\n{"note": "추가"}\n설명 {끝}'
    assert vl.parse_answer(res) == {"links": [], "new_terms": ["MoE"]}


def test_planning_folders_registered():
    # 2026-12-16: 기획 개념 노드(기획/개념)를 만들며 노드 폴더와 --since 범위에 더했다.
    # 환경 변수로 바꾸지 않았을 때의 기본값을 본다.
    import os
    if "VAULT_LINK_NODE_DIRS" not in os.environ:
        assert "기획/개념" in vl.NODE_DIRS
    if "VAULT_LINK_SCAN" not in os.environ:
        assert "기획/" in vl.SCAN_PREFIXES
    assert vl.layer_of("기획/고객 발견.md") == "기획"
    assert vl.layer_of("기술지식/데이터수집/x.md") == "기술지식"
    assert vl.layer_of("도메인지식/구매·조달/구매 도구 벤치마크.md") == "도메인지식"
    assert vl.layer_of("생활/x.md") == "기타"


def test_docs_report_folders_registered():
    # 2026-12-16: 문서 · 보고 개념 노드(문서·보고/개념)를 만들며 노드 폴더 · --since 범위 · 층에 더했다.
    import os
    if "VAULT_LINK_NODE_DIRS" not in os.environ:
        assert "문서·보고/개념" in vl.NODE_DIRS
    if "VAULT_LINK_SCAN" not in os.environ:
        assert "문서·보고/" in vl.SCAN_PREFIXES
    assert vl.layer_of("문서·보고/보고서·공유/x.md") == "문서·보고"
    assert vl.layer_of("문서·보고/Notion/x.md") == "문서·보고"


def test_candidate_layers_come_from_sources():
    # 층을 더하기 전에 쌓인 후보는 저장된 층이 "기타"다. 목록을 그릴 때 출처 경로로 다시 센다.
    st = {"candidates": {"k": {"term": "T", "sources": ["문서·보고/a.md", "기획/b.md"],
                               "layers": ["기타", "기획"], "first": "2026-12-16"}}}
    md = vl.render_candidates(st, {})
    assert "| T ✅ | 2 | 2 | 기획 · 문서·보고 |" in md
