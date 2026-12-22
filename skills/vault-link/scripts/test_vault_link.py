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


def test_weak_evidence_is_dropped():
    # 2026-12-21 포프TV 시험에서 실제로 나온 근거 줄
    assert vl.weak_evidence("x")
    assert vl.weak_evidence("이 노트는 재귀가 포인터보다 어려운 이유를 작업 기억의 부담으로 설명하지만, 인지 부하 이론을 직접 다루지는 않는다.")
    assert vl.weak_evidence("노트에 해당 문장은 없어 관련성이 약하므로 빈 목록으로 둔다.")
    assert not vl.weak_evidence("constexpr 변수에 넣었을 때 컴파일 중에 값이 결정되지 않으면 컴파일 에러가 난다고 설명한다.")


def test_candidate_names_fold_to_existing():
    existing = ["분산 락", "Pipeline State Object", "프롬프트 캐싱"]
    assert vl.canonical_term("분산 락(SET NX EX)", existing) == "분산 락"
    assert vl.canonical_term("분산락", existing) == "분산 락"
    assert vl.canonical_term("프롬프트캐싱 (Prompt Caching)", existing) == "프롬프트 캐싱"
    assert vl.canonical_term("락 워치독", existing) == "락 워치독"
    assert vl.term_key("RAID") == vl.term_key("raid")


def test_old_candidate_keys_merge():
    old = {
        "분산락": {"term": "분산 락", "sources": ["a.md"], "layers": ["SNS"], "first": "2026-12-10"},
        "분산락(setnxex)": {"term": "분산 락(SET NX EX)", "sources": ["b.md", "a.md"], "layers": ["유튜브", "SNS"], "first": "2026-12-01"},
        "raid": {"term": "RAID", "sources": ["c.md"], "layers": ["유튜브"], "first": "2026-12-05"},
    }
    m = vl.merge_candidates(old)
    assert set(m) == {"분산락", "raid"}
    assert m["분산락"]["term"] == "분산 락(SET NX EX)"
    assert sorted(m["분산락"]["sources"]) == ["a.md", "b.md"]
    assert m["분산락"]["first"] == "2026-12-01"


def test_more_self_negating_evidence_is_dropped():
    for ev in ["이 노트는 AI 생성물과 무관하다.",
               "흔한 모양으로 채워진다는 점을 다루는 노트가 아니므로 해당 없음.",
               "결과물 품질을 다루나 정의와 맞닿는 주장은 본문에 없다.",
               "타임아웃 항목만 있고 재시도나 백오프에 대한 내용은 없다.",
               "UI 이름 사전이 있다고 적힌다. 다만 본문에 토큰 개념 설명은 없다."]:
        assert vl.weak_evidence(ev), ev
    assert not vl.weak_evidence("4xx는 재시도해도 같은 결과라 즉시 실패시키고 5xx만 재시도한다.")


def test_candidates_that_became_nodes_are_pruned():
    st = {"candidates": {
        "분산락": {"term": "분산 락", "sources": ["a.md"], "layers": ["SNS"], "first": "2026-12-10"},
        "rrf": {"term": "RRF", "sources": ["b.md"], "layers": ["유튜브"], "first": "2026-12-10"},
        "raid": {"term": "RAID", "sources": ["c.md"], "layers": ["유튜브"], "first": "2026-12-10"},
    }}
    nodes = {"분산 락": {"title": "분산 락", "aliases": []},
             "하이브리드 검색": {"title": "하이브리드 검색", "aliases": ["RRF"]}}
    assert vl.prune_known(st, nodes) == 2
    assert list(st["candidates"]) == ["raid"]


# 2026-12-21: 글 제목만 모은 목록 · 요약이 빈 유튜브 노트는 모델에 넘기지 않는다
YT_EMPTY = ("---\ntitle: \"t\"\n---\n# t\n\n## 정리본\n\n_(직접 작성하거나 LLM으로 채우는 영역)_\n\n---\n\n"
            "## 요약\n\n_(직접 작성하거나 LLM으로 채우는 영역)_\n\n---\n\n## 자막 원문\n\n" + "말 " * 500 + "\n")


def test_skip_reading_list_kind():
    assert vl.skip_reason("---\nkind: reading-list\n---\n# 목록\n\n글\n") == "글 목록"


def test_skip_youtube_with_empty_summary_and_cleanup():
    assert vl.skip_reason(YT_EMPTY) == "요약 없음"


def test_youtube_with_summary_is_linked():
    t = YT_EMPTY.replace("## 요약\n\n_(직접 작성하거나 LLM으로 채우는 영역)_",
                         "## 요약\n\n- 대기열에 Sorted Set을 쓴 이유는 순번 조회와 중복 방지다.")
    assert vl.skip_reason(t) is None


def test_skip_link_only_list():
    items = "\n".join(f"- 11-{i:02d} [글 제목 {i}](https://a.example/p/{i}) · [원문](https://b.example/{i})" for i in range(30))
    assert vl.skip_reason("---\ntitle: x\n---\n# 목록\n\n설명 한 줄.\n\n" + items + "\n") == "링크 목록"


def test_note_with_links_and_prose_is_linked():
    items = "\n".join(f"- [[노트{i}]]: 이 노트는 캐시를 언제 비우는지와 그 까닭을 길게 설명한다" for i in range(30))
    assert vl.skip_reason("---\ntitle: x\n---\n# 정리\n\n" + items + "\n") is None


def test_weak_evidence_catches_self_denial_phrasings():
    # 1차 검토에서 삭제된 근거 두 줄(4번, 142번)
    assert vl.weak_evidence("작은 spinner가 Grid로 바뀌는 순간이 Layout Shift라는 언급은 없다.")
    assert vl.weak_evidence("지정된 노드와 직접 연관되는 내용 없음")


def test_estudy_is_readonly_source():
    # 2026-12-22: estudy 원본은 고치지 않고 개념 노드에만 줄을 더한다
    assert vl.is_readonly("기술지식/외부자료/estudy/Front-End/JS/closure.md")
    assert not vl.is_readonly("기술지식/프론트엔드/HTTP-캐시.md")


def test_weak_evidence_catches_estudy_trial_denials():
    # 2026-12-22 estudy Front-End 시험에서 나온 스스로 부정하는 근거
    for ev in ["fetch 취소와 AbortController 는 이 노트에 다뤄지지 않는다.",
               "as 캐스팅이나 타입 단언은 런타임 검사 없이 타입을 지정하는 개념을 다루는 자리가 아니다.",
               "JSON.parse 결과를 다루는 경우와 같은 타입 검사 맥락은 노트에 없어 근거가 부족하다.",
               "Object.create()는 새 객체를 만든다. 프로토타입은 다음 글에서 다룬다고 예고만 한다."]:
        assert vl.weak_evidence(ev), ev
    assert not vl.weak_evidence("never 는 모든 타입의 서브타입이라 아무 타입에나 할당되지만 never 에는 어떤 것도 할당할 수 없다고 적는다.")
