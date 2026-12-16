"""first_screen_check.py 시험. first_screen_examples/ 의 통과 · 실패 예시와 옵션 · 입력 형식을 본다."""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import first_screen_check as fsc  # noqa: E402

TOOL = HERE / "first_screen_check.py"
EX = HERE / "first_screen_examples"


def run(*args, stdin=None):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], input=stdin,
                          capture_output=True, text=True, timeout=10)


def check_file(name, **limits):
    return fsc.check((EX / name).read_text(encoding="utf-8"), {**fsc.DEFAULTS, **limits})


class ExamplesTests(unittest.TestCase):
    def test_pass_onepager_exits_zero(self):
        r = run(EX / "pass_onepager.md")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("판정: 통과", r.stdout)

    def test_detail_after_link_is_not_counted(self):
        m = check_file("pass_onepager.md")["measured"]
        self.assertEqual(m["cut"]["reason"], "상세 링크")
        self.assertLess(m["chars"], 600)
        self.assertEqual(m["tables"], 1)
        self.assertEqual(m["table_rows"], 4)
        self.assertEqual(m["lead_sentences"], 3)

    def test_long_body_fails_on_every_size_rule(self):
        r = run(EX / "fail_long_body.md")
        self.assertEqual(r.returncode, 1)
        for words in ("기준 1,200자를 넘습니다", "5문장으로", "표가 2개로", "표가 7줄로", "가장 긴 칸이"):
            self.assertIn(words, r.stdout)

    def test_limits_can_be_raised(self):
        r = run(EX / "fail_long_body.md", "--max-chars", "5000", "--max-lead-sentences", "9",
                "--max-tables", "3", "--max-table-rows", "9", "--max-cell-chars", "200")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_nested_toggle_fails(self):
        result = check_file("fail_nested_toggle.md")
        self.assertFalse(result["pass"])
        self.assertEqual(result["measured"]["toggle_depth"], 2)
        self.assertEqual(result["measured"]["cut"]["reason"], "접기")

    def test_toggle_heading_counts_as_a_fold(self):
        result = check_file("fail_toggle_heading.md")
        self.assertEqual(result["measured"]["toggle_depth"], 2)
        self.assertEqual(result["measured"]["cut"]["reason"], "접기 제목")
        self.assertTrue(check_file("fail_toggle_heading.md", max_toggle_depth=2)["pass"])

    def test_figure_repeating_table_fails(self):
        result = check_file("fail_figure_table_overlap.md")
        self.assertFalse(result["pass"])
        self.assertGreaterEqual(result["measured"]["overlap"], 0.5)
        self.assertIn("수동", result["measured"]["shared_words"])
        self.assertEqual(result["measured"]["lead_source"], "인용 상자")

    def test_figure_text_file_adds_words(self):
        md = (EX / "pass_onepager.md").read_text(encoding="utf-8")
        md = "\n".join(x for x in md.split("\n") if not x.startswith("그림:"))  # 캡션 없이 그림만 둔 경우
        self.assertTrue(fsc.check(md, dict(fsc.DEFAULTS))["pass"])
        extra = "가 팀 수동 단계 없음 나 팀 수동 단계 없음 라 팀 수동 단계 둘 남음 시험 환경 분리"
        self.assertFalse(fsc.check(md, dict(fsc.DEFAULTS), extra)["pass"])


class InputTests(unittest.TestCase):
    def test_notion_fetch_json_from_stdin(self):
        r = run("-", stdin=(EX / "notion_fetch_pass.json").read_text(encoding="utf-8"))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("하위 페이지 앞까지", r.stdout)

    def test_html_table_rows_exclude_header(self):
        m = check_file("notion_fetch_pass.json")["measured"]
        self.assertEqual(m["table_rows"], 2)
        self.assertEqual(m["lead_sentences"], 2)

    def test_json_output(self):
        r = run(EX / "pass_onepager.md", "--json")
        self.assertIn('"pass": true', r.stdout)

    def test_empty_input_exits_two(self):
        self.assertEqual(run("-", stdin="  \n").returncode, 2)

    def test_missing_file_exits_two(self):
        self.assertEqual(run(EX / "nope.md").returncode, 2)

    def test_decimal_point_is_not_a_sentence_end(self):
        self.assertEqual(len(fsc.sentences(["값이 12.3% 올랐습니다. 다음 달에 다시 봅니다."])), 2)

    def test_leading_comment_and_front_matter_are_skipped(self):
        # 2026-12-16 사례: 맨 앞 주석 줄을 맨 위 상자로 읽어 "0문장"으로 냈다
        md = (EX / "pass_onepager.md").read_text(encoding="utf-8")
        plain = fsc.check(md, dict(fsc.DEFAULTS))["measured"]
        for head in ("<!-- 원고: 사본 -->\n\n", "<!--\n여러 줄 주석\n-->\n", "---\ntitle: 사본\n---\n\n"):
            with self.subTest(head=head):
                result = fsc.check(head + md, dict(fsc.DEFAULTS))
                m = result["measured"]
                self.assertTrue(result["pass"], result["fails"])
                self.assertEqual(m["lead_source"], "callout")
                self.assertEqual(m["lead_sentences"], plain["lead_sentences"])
                self.assertEqual(m["chars"], plain["chars"])
                self.assertEqual(m["cut"]["line"], plain["cut"]["line"] + head.count("\n"))

    def test_cut_line_matches_input_line_number(self):
        lines = (EX / "pass_onepager.md").read_text(encoding="utf-8").split("\n")
        m = check_file("pass_onepager.md")["measured"]
        self.assertTrue(lines[m["cut"]["line"] - 1].startswith("상세:"))

    def test_comment_inside_body_is_not_counted(self):
        base = "<callout>\n결과: 됐습니다.\n</callout>\n\n본문입니다.\n"
        with_comment = base.replace("본문입니다.", "본문입니다.<!-- 숨은 메모가 아주 길게 들어 있습니다 -->")
        self.assertEqual(fsc.check(base, dict(fsc.DEFAULTS))["measured"]["chars"],
                         fsc.check(with_comment, dict(fsc.DEFAULTS))["measured"]["chars"])

    def test_empty_tag_line_is_not_the_lead(self):
        m = fsc.check("<empty-block/>\n\n첫 문단입니다. 둘째 문장입니다.\n", dict(fsc.DEFAULTS))["measured"]
        self.assertEqual(m["lead_source"], "첫 문단")
        self.assertEqual(m["lead_sentences"], 2)

    def test_no_cut_measures_whole_document(self):
        m = fsc.check("짧은 문단입니다.\n", dict(fsc.DEFAULTS))["measured"]
        self.assertIsNone(m["cut"]["line"])
        self.assertEqual(m["lead_source"], "첫 문단")


if __name__ == "__main__":
    unittest.main()
