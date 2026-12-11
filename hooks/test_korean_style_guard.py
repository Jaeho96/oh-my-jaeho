"""korean_style_guard.py 시험. 가짜 Claude Code 대화 기록과 Codex rollout 으로 잡을 것 · 넘길 것을 본다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "korean_style_guard.py"
sys.path.insert(0, str(HOOK.parent))
import korean_style_guard as guard  # noqa: E402  정규식을 바로 시험한다

DASH = "—"
# 화면 · 문서의 한 부분을 뜻하는 "절"(2026-12-04 재호님 지적). 잡을 것과 넘길 것
JEOL_CATCH = ["재무 절을 고쳤다", "3절에 적었다", "이 절은 짧다", "각 절의 첫 문장", "다음 절로 넘긴다", "절마다 표를 둔다",
              "절 이름을 바꾼다", "절 1 ~ 8 을 본다", "제3절", "3.2절 참고", "1 ~ 8절", "재무 절", "FlowScore 절에서는",
              "- 절마다 결론", "앞 절과 같다", "PR 한계 절 첫 줄", "명세 7절 3번", "절별로 나눈다", "절 제목",
              "D절은 항목이 늘었다", "(C절에 적음)"]
JEOL_SKIP = ["절반을 넘는다", "절차를 따른다", "절대 안 된다", "적절히 쓴다", "거절했다", "계절이 바뀐다", "비용 절약",
             "비용 절감", "그 시절", "친절한 안내", "속도 조절", "연결 단절", "절실하다", "예절", "명절 휴무", "절단면",
             "한 구절", "그 절반", "이 절차", "이 절대값", "3·1절 휴무", "3.1절 휴무", "3 · 1절", "4절지", "큰절", "광복절",
             "명사절", "간절히", "절벽", "절정"]
HANGUL_ESCAPE = "\\" + "u" + "ac00"
# 답 본문의 PR · 이슈 번호 · 세션 ID(2026-12-11 재호님 아홉 번째 지적). 앞 둘은 그날 대화의 실제 위반이다(프로젝트 이름만 바꿈).
ID_CATCH = [("프로젝트 1-0b(PR #98) 리뷰", "PR #98 앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다"),
            ("w3:p2가 고치고", "w3:p2 뒤에 괄호로 맡은 일이 없습니다"),
            ("PR #77은 닫고", "PR #77 앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다"),
            ("PR #8을 열었습니다", "PR #8 앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다"),
            ("PR 56 머지 여부", "PR #56 앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다"),
            ("PR#12(제목)", "PR #12 앞에 저장소 이름이 없습니다"),
            ("GitHub PR #3(제목)", "PR #3 앞에 저장소 이름이 없습니다"),
            ("Codex가 PR #3(제목)", "PR #3 앞에 저장소 이름이 없습니다"),
            ("scraper-server PR #7 을 닫는다", "PR #7 뒤에 괄호 제목이 없습니다"),
            ("AX-233 처럼 하지 말라고", "AX-233 뒤에 괄호 제목이 없습니다"),
            ("6. AX-274 곁가지 노출", "AX-274 뒤에 괄호 제목이 없습니다"),
            ("DEV-12와 함께", "DEV-12 뒤에 괄호 제목이 없습니다"),
            ("배포 스크립트(FLOW-3)", "FLOW-3 뒤에 괄호 제목이 없습니다"),
            ("[AX-230](https://linear.app/t/issue/AX-230/x)", "AX-230 뒤에 괄호 제목이 없습니다"),
            ("담당 w7:p2가", "w7:p2 뒤에 괄호로 맡은 일이 없습니다"),
            ("w1:p8에 맡길지", "w1:p8 뒤에 괄호로 맡은 일이 없습니다")]
ID_SKIP = ["credit-app PR #97(배포 스크립트 …) 리뷰", "`oh-my-jaeho` PR #8(포매터 가드 훅)", "external-api PR #16 (KOTRA 추가)",
           "owner/repo-name PR #5(제목)", "AX-230(구매 조달 데모 저장소 규칙 문서)", "FLOW-3 (제목)",
           "w4:p1(포매터 훅 담당)", "w12:p3 (위키 정리)", "사흘 동안 PR 62개", "PR 1,000줄 안팎", "PR 3번 열었다", "PR 2건",
           "`AX-232` 코드", "`PR #9`", "```\nPR #9 와 AX-1 과 w1:p1\n```", "> PR #9 인용 줄", '"PR #9 끝났다"고 했다',
           "「w1:p1 에게」", "https://linear.app/t/issue/AX-231/b 참고", "[제목](https://github.com/o/r/pull/9)",
           "브랜치 AX-276-deploy-1-0", "UTF-8 과 SHA-256", "ISO-8601", "xAX-12", "w4:p1x", "APR 12"]
       # 파일에 그대로 쓰면 깨지는 꼴. 시험 파일에는 조각으로 둔다


def prompt(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def answer(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def tool(name, tool_id=None, **inp):
    item = {"type": "tool_use", "name": name, "input": inp}
    if tool_id:
        item["id"] = tool_id
    return {"type": "assistant", "message": {"content": [item]}}


def result(tool_id, **res):
    """Claude Code 가 도구 결과 줄에 남기는 toolUseResult(Edit 은 originalFile · structuredPatch)."""
    return {"type": "user", "toolUseResult": res,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id, "content": "ok"}]}}


def failed(tool_id, error="Error: File has not been read yet."):
    """실패한 도구의 결과 줄. toolUseResult 는 오류 문자열이고 tool_result 에 is_error 가 붙는다."""
    return {"type": "user", "toolUseResult": error,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tool_id,
                                                     "content": error, "is_error": True}]}}


def js_string(text):
    return '"%s"' % text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def codex_meta(cwd="/repo"):
    return {"type": "session_meta", "payload": {"id": "s", "cwd": cwd}}


def codex_turn():
    return {"type": "event_msg", "payload": {"type": "task_started"}}


def codex_answer(text):
    return {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                 "content": [{"type": "output_text", "text": text}]}}


def codex_exec(js):
    return {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": js}}


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.state = self.dir / "state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, content):
        """도구가 쓴 결과처럼 파일을 만든다. 훅은 Stop 때의 파일을 읽는다."""
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return str(path)

    def run_guard(self, entries, session="s1", active=False):
        path = self.dir / ("%s.jsonl" % session)
        path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n", encoding="utf-8")
        data = {"session_id": session, "transcript_path": str(path), "stop_hook_active": active}
        env = dict(os.environ, STYLE_GUARD_STATE=str(self.state))
        p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), capture_output=True,
                           text=True, env=env, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def assertBlocked(self, out, *words):
        self.assertEqual(out.get("decision"), "block", out)
        for w in words:
            self.assertIn(w, out["reason"])

    def test_bold_attached_to_korean_in_answer(self):
        self.assertBlocked(self.run_guard([prompt("해 줘"), answer("결과는 **굵게**가 붙었습니다.")]), "답: 굵게")

    def test_code_backtick_and_quote_are_skipped(self):
        text = "`a %s b` 와 `**굵게**는` 은 코드다.\n```\nx %s y\n```\n> 인용 %s 원문\n끝났습니다." % (DASH, DASH, DASH)
        self.assertEqual(self.run_guard([prompt("해 줘"), answer(text)]), {})

    def test_double_quoted_text_is_skipped(self):
        text = ('저장소 제목은 "v2.37.0 %s 2026-11-10" 형식입니다. 둥근 따옴표 “가 %s 나”와 "**굵게**는"도 인용입니다.\n'
                '금지어 "고아"는 언급입니다.' % (DASH, DASH))
        self.assertEqual(self.run_guard([prompt("해 줘"), answer(text)]), {})

    def test_dash_outside_double_quotes_is_checked(self):
        text = '"앞 인용"과 제 글 %s 끝, "뒤 인용"입니다.' % DASH
        self.assertBlocked(self.run_guard([prompt("해 줘"), answer(text)]), "답: 줄표")
        unpaired = '따옴표 하나 " 뒤에 쓴 글 %s 끝입니다.' % DASH          # 짝이 없으면 지우지 않는다
        self.assertBlocked(self.run_guard([prompt("해 줘"), answer(unpaired)], session="s2"), "답: 줄표")
        long_quote = '"%s %s"' % ("가" * 201, DASH)                          # 200자를 넘으면 인용으로 보지 않는다
        self.assertBlocked(self.run_guard([prompt("해 줘"), answer(long_quote)], session="s3"), "답: 줄표")

    def test_wrong_quote_pairs_do_not_hide_text_outside_quotes(self):
        # 속성값 사이의 글: href="…"> 와 class="…" 의 따옴표를 짝으로 보면 그 사이 글이 지워진다
        html = '<a href="https://x.test">링크 %s 설명</a> <b class="y">굵게</b>' % DASH
        # 한 인용의 닫는 따옴표와 다음 인용의 여는 따옴표: "가" 와 "나" 사이 글
        between = '그는 "가 %s 나 라고 했다 그리고 "다"를 남겼다.' % DASH
        spaced = '시작 " 여기 %s 남은 글 " 끝입니다.' % DASH
        # 숫자 뒤 따옴표(인치)는 여는 따옴표가 아니다
        inch = '모니터는 27"형 %s 설명"을 본다.' % DASH
        # 닫지 않은 따옴표가 있는 줄: 어디까지가 인용인지 알 수 없어 그 줄은 지우지 않는다
        unclosed = '열린 "따옴표 %s 제 글("인용")' % DASH
        unclosed_curly = '“열린 %s 글 “인용”' % DASH
        extra_close = '“가 %s 나 ”다”' % DASH          # 여는 것 1, 닫는 것 2
        # 둥근 인용 안의 곧은 따옴표가 바깥 곧은 따옴표와 짝이 되면 안 된다(먼저 연 쪽이 짝을 차지한다)
        mixed = '“인용 "가” 제 글 %s 나" 끝' % DASH
        cases = [html, between, spaced, inch, unclosed, unclosed_curly, extra_close, mixed]
        for i, text in enumerate(cases):
            out = self.run_guard([prompt("해 줘"), answer(text)], session="w%d" % i)
            self.assertBlocked(out, "답: 줄표")

    def test_double_quotes_in_frontmatter_are_checked(self):
        content = '---\ntitle: "제목 %s 부제"\n---\n본문은 "원문 %s 인용"을 옮겼다.\n' % (DASH, DASH)
        path = self.put("log.md", content)
        out = self.run_guard([prompt("써 줘"), tool("Write", file_path=path, content=content), answer("썼습니다.")])
        self.assertBlocked(out, "파일 log.md: 줄표", 'title: "제목')
        self.assertEqual(out["reason"].count("- 파일 log.md: 줄표"), 1)     # 본문 인용 안 줄표는 세지 않는다

    def test_echoed_harness_reminder_is_named_not_dash(self):
        echo = "The user hasn't heard from you in a while %s say in a few words what you're doing, then continue." % DASH
        out = self.run_guard([prompt("해 줘"), answer(echo)])
        self.assertBlocked(out, "시스템 안내문")
        self.assertNotIn("답: 줄표", out["reason"])

    def test_dash_outside_echoed_reminder_is_still_checked(self):
        text = "The user hasn't heard from you in a while %s say in a few words.\n정리했습니다 %s 끝." % (DASH, DASH)
        out = self.run_guard([prompt("해 줘"), answer(text)])
        self.assertBlocked(out, "시스템 안내문", "답: 줄표 …정리했습니다")
        self.assertNotIn("say in a few", out["reason"])

    def test_quoted_harness_reminder_is_not_echo(self):
        head = "The user hasn't heard from you in a while %s say in a few words" % DASH
        quoted = ["안내문 `%s…`를 그대로 옮겼습니다." % head,
                  "Claude Code 안내문(\"%s…\")에 있습니다." % head,
                  "> %s what you're doing, then continue.\n위는 안내문입니다." % head,
                  "안내문 원문입니다.\n```\n%s what you're doing, then continue.\n```" % head]
        for text in quoted:
            out = self.run_guard([prompt("해 줘"), answer(text)], session="q%d" % quoted.index(text))
            self.assertNotIn("시스템 안내문", out.get("reason", ""), text)

    def test_other_violation_on_echo_line_is_still_checked(self):
        text = ("The user hasn't heard from you in a while %s say in a few words what you're doing, then continue."
                " 지금 **표**를 고칩니다 %s 끝." % (DASH, DASH))
        out = self.run_guard([prompt("해 줘"), answer(text)])
        self.assertBlocked(out, "시스템 안내문", "답: 굵게", "답: 줄표 …지금 **표**를 고칩니다")
        self.assertNotIn("say in a few", out["reason"])         # 안내문 안의 줄표는 따로 세지 않는다

    def test_violation_after_echo_without_period_is_checked(self):
        tails = ["say in a few words what you're doing, then continue 지금 **표**를 고칩니다.",
                 "say in a few words 지금 **표**를 고칩니다.",
                 "say in a few words what you're doing 지금 **표**를 고칩니다."]
        for i, tail in enumerate(tails):
            text = "The user hasn't heard from you in a while %s %s" % (DASH, tail)
            out = self.run_guard([prompt("해 줘"), answer(text)], session="t%d" % i)
            self.assertBlocked(out, "시스템 안내문", "답: 굵게")

    def test_only_current_turn(self):
        out = self.run_guard([prompt("하나"), answer("앞 턴 %s 줄표" % DASH), prompt("둘"), answer("깨끗한 답입니다.")])
        self.assertEqual(out, {})

    def test_markdown_file_dash(self):
        path = self.put("notes.md", "제목 %s 부제" % DASH)
        out = self.run_guard([prompt("써 줘"), tool("Write", file_path=path, content="제목 %s 부제" % DASH),
                              answer("썼습니다.")])
        self.assertBlocked(out, "파일 notes.md: 줄표")

    def test_memory_index_separator_dash_passes(self):
        line = "- [제목](note.md) %s 설명 한 줄\n" % DASH
        path = self.put("MEMORY.md", line)
        out = self.run_guard([prompt("기억해"), tool("Write", file_path=path, content=line), answer("남겼습니다.")])
        self.assertEqual(out, {})

    def test_memory_dash_outside_index_separator_is_checked(self):
        text = "- [제목](note.md) %s 설명 %s 덧붙임\n본문 %s 줄\n" % (DASH, DASH, DASH)
        path = self.put("MEMORY.md", text)
        out = self.run_guard([prompt("기억해"), tool("Write", file_path=path, content=text), answer("남겼습니다.")])
        self.assertBlocked(out, "파일 MEMORY.md: 줄표")

    def test_index_style_dash_in_other_md_is_checked(self):
        line = "- [제목](note.md) %s 설명\n" % DASH
        path = self.put("notes.md", line)
        out = self.run_guard([prompt("써 줘"), tool("Write", file_path=path, content=line), answer("썼습니다.")])
        self.assertBlocked(out, "파일 notes.md: 줄표")

    def test_edit_checks_only_new_text(self):
        out = self.run_guard([prompt("고쳐 줘"), tool("Edit", file_path="/x/a.md", old_string="옛 %s 글" % DASH,
                                                       new_string="새 글"), answer("고쳤습니다.")])
        self.assertEqual(out, {})

    def test_vocabulary_word_and_exceptions(self):
        path = self.put("a.md", "고아 노트를 정리")
        self.assertBlocked(self.run_guard([prompt("써"), tool("Write", file_path=path, content="고아 노트를 정리")]),
                           "쓰지 않는 단어")
        mention = "금지어 「고아」와 줄표(%s), 예문 「제목 %s 부제」는 언급이다." % (DASH, DASH)
        self.assertEqual(self.run_guard([prompt("써"), answer(mention)], session="s2"), {})
        self.assertEqual(self.run_guard([prompt("써"), answer("배우 고아성이 나온다.")], session="s3"), {})
        rules = tool("Write", file_path="/repo/rules/vocabulary.md", content="| 고아 | 미해결 링크 | **굵게**는 %s" % DASH)
        self.assertEqual(self.run_guard([prompt("써"), rules], session="s4"), {})

    def test_jeol_pattern_catches_section_word_only(self):
        self.assertEqual([s for s in JEOL_CATCH if not guard.JEOL.search(s)], [])
        self.assertEqual([(s, guard.JEOL.search(s).group(0)) for s in JEOL_SKIP if guard.JEOL.search(s)], [])

    def test_jeol_in_answer_file_and_commit(self):
        self.assertBlocked(self.run_guard([prompt("해 줘"), answer("거래처 화면 재무 절을 고쳤습니다.")]),
                           '답: "절"', "섹션", "…거래처 화면 재무 절을")
        self.assertBlocked(self.run_guard([prompt("해 줘"), answer("명세 3절과 각 절마다 결론을 적었습니다.")], session="s2"),
                           '답: "절"')
        path = self.put("plan.md", "## 결론\n\n다음 절에서 근거를 적는다.\n")
        out = self.run_guard([prompt("써"), tool("Write", file_path=path, content="## 결론\n\n다음 절에서 근거를 적는다.\n")],
                             session="s3")
        self.assertBlocked(out, 'plan.md: "절"')
        cmd = 'git commit -m "docs: 한계 절 첫 줄을 고친다"'
        self.assertBlocked(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)], session="s4"), '커밋 메시지: "절"')

    def test_jeol_other_words_code_and_quotes_pass(self):
        text = ("절반은 절차대로 적절히 고쳤고 계절 · 시절 · 거절 · 절약 · 절감 · 절대 · 절실 · 단절 · 조절도 그대로입니다.\n"
                "`재무 절` 과 \"재무 절\", 「3절」은 인용입니다.\n```\n각 절마다\n```\n> 남의 글: 이 절은 짧다\n"
                "3·1절 휴무입니다.")
        self.assertEqual(self.run_guard([prompt("해 줘"), answer(text)]), {})
        rules = tool("Write", file_path="/repo/rules/vocabulary.md", content="| 부분을 뜻하는 절(재무 절, 3절) | 섹션 |")
        self.assertEqual(self.run_guard([prompt("써"), rules], session="s2"), {})

    def test_hangul_escape_in_any_file(self):
        path = self.put("a.json", '{"t": "%s"}' % HANGUL_ESCAPE)
        out = self.run_guard([prompt("써"), tool("Write", file_path=path, content='{"t": "%s"}' % HANGUL_ESCAPE)])
        self.assertBlocked(out, "파일 a.json: 한글 이스케이프")
        other = "\\" + "u2014"                # 한글이 아닌 이스케이프는 넘긴다
        path = self.put("b.py", other)
        self.assertEqual(self.run_guard([prompt("써"), tool("Write", file_path=path, content=other)], session="s2"), {})

    def test_commit_credit_line(self):
        cmd = "git commit -F - <<'EOF'\nfix: 고친다\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nEOF"
        self.assertBlocked(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)]), "커밋 메시지: Claude 표기")

    def test_once_per_user_turn(self):
        entries = [prompt("해"), answer("결과 %s 이렇다" % DASH)]
        # 다른 Stop 훅이 되돌린 뒤(stop_hook_active)라도 이 훅이 아직 묻지 않았으면 본다
        self.assertBlocked(self.run_guard(entries, active=True), "줄표")
        # 한 번 되돌린 뒤에는 같은 지시 안에서 다시 묻지 않는다(설명에 또 줄표가 있어도)
        self.assertEqual(self.run_guard(entries + [answer("인용 %s 이라 그대로 둡니다." % DASH)], active=True), {})
        self.assertEqual(self.run_guard(entries + [answer("또 %s" % DASH)]), {})
        # 새 지시가 오면 다시 본다
        self.assertBlocked(self.run_guard(entries + [prompt("다음"), answer("새 %s 글" % DASH)]), "줄표")

    def test_scheduled_session_passes(self):
        self.assertEqual(self.run_guard([prompt("<scheduled-task name='x'>"), answer("a %s b" % DASH)]), {})

    def test_codex_stop_review_passes(self):
        meta = {"type": "session_meta", "payload": {"id": "s", "cwd": "/repo", "originator": "Claude Code"}}
        task = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "<task>\nRun a stop-gate review of the previous Claude turn.\n</task>"}]}}
        self.assertEqual(self.run_guard([meta, codex_turn(), task, codex_answer("끝 %s 났다" % DASH)]), {})
        # 검토 프롬프트가 없으면(같은 플러그인으로 맡긴 작업) 그대로 검사한다
        self.assertBlocked(self.run_guard([meta, codex_turn(), codex_answer("끝 %s 났다" % DASH)], session="r2"), "답: 줄표")
        # 맡긴 작업의 지시나 도구 출력에 검토 문구가 들어 있어도 검토 세션으로 보지 않는다
        work = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "훅을 고쳐줘. 판별 문구는 Run a stop-gate review of the previous Claude turn. 이다"}]}}
        out = {"type": "response_item", "payload": {"type": "function_call_output",
                                                    "output": "<task>\nRun a stop-gate review of the previous Claude turn.\n"}}
        self.assertBlocked(self.run_guard([meta, codex_turn(), work, out, codex_answer("끝 %s 났다" % DASH)], session="r3"),
                           "답: 줄표")

    def test_codex_answer_and_patch(self):
        self.assertBlocked(self.run_guard([codex_meta(), codex_turn(), codex_answer("끝 %s 났다" % DASH)]), "답: 줄표")
        notes = self.put("notes.md", "**굵게**를 썼다\n")
        js = 'text(await tools.apply_patch("*** Begin Patch\\n*** Add File: %s\\n+**굵게**를 썼다\\n*** End Patch"))' % notes
        self.assertBlocked(self.run_guard([codex_meta(), codex_turn(), codex_exec(js)], session="c2"),
                           "파일 notes.md: 굵게")

    def test_codex_previous_turn_is_ignored(self):
        out = self.run_guard([codex_meta(), codex_turn(), codex_answer("앞 %s 턴" % DASH), codex_turn(),
                              codex_answer("깨끗합니다.")])
        self.assertEqual(out, {})

    def test_edit_inside_existing_code_block_passes(self):
        doc = self.dir / "doc.md"
        doc.write_text('설명입니다.\n\n```python\nexample = "a %s b"\n```\n' % DASH, encoding="utf-8")
        out = self.run_guard([prompt("고쳐"), tool("Edit", file_path=str(doc), old_string="x",
                                                   new_string='example = "a %s b"' % DASH)])
        self.assertEqual(out, {})

    def test_edit_outside_code_block_is_checked_in_file(self):
        doc = self.dir / "doc.md"
        doc.write_text("```\ncode\n```\n제목 %s 부제\n" % DASH, encoding="utf-8")
        out = self.run_guard([prompt("고쳐"), tool("Edit", file_path=str(doc), old_string="x", new_string="제목 %s 부제" % DASH)])
        self.assertBlocked(out, "파일 doc.md: 줄표")

    def test_git_C_commit_message_is_checked(self):
        cmd = 'git -C /repo commit -m "feat: 기능 %s 고친다"' % DASH
        self.assertBlocked(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)]), "커밋 메시지: 줄표")

    def test_other_command_after_commit_is_not_message(self):
        cmd = "git commit -m \"fix: 정상\" && python3 -c 'print(\"고아 %s\")'" % DASH
        self.assertEqual(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)]), {})

    def test_cat_heredoc_message_is_checked(self):
        cmd = ("git commit -m \"$(cat <<'EOF'\nfix: 고친다\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF\n)\"\n"
               "git log -1")
        self.assertBlocked(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)]), "커밋 메시지: Claude 표기")

    def test_message_file_relative_to_C(self):
        (self.dir / "msg.txt").write_text("fix: 줄표 %s 있음\n" % DASH, encoding="utf-8")
        cmd = "git -C %s commit -F msg.txt" % self.dir
        self.assertBlocked(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)]), "커밋 메시지: 줄표")

    def test_codex_exec_commit(self):
        js = 'text(await tools.exec_command({cmd:"git -C /r commit -m \\"x %s y\\""}))' % DASH
        self.assertBlocked(self.run_guard([codex_meta(), codex_turn(), codex_exec(js)]), "커밋 메시지: 줄표")
        js2 = 'text(await tools.exec_command({cmd:"git status && echo 고아"}))'
        self.assertEqual(self.run_guard([codex_meta(), codex_turn(), codex_exec(js2)], session="c2"), {})

    def test_escape_range_in_code_passes(self):
        a, b = "\\" + "u" + "ac00", "\\" + "u" + "d7a3"
        path = self.put("k.py", "re.compile('[%s-%s]+')" % (a, b))
        out = self.run_guard([prompt("써"), tool("Write", file_path=path, content="re.compile('[%s-%s]+')" % (a, b))])
        self.assertEqual(out, {})

    def test_edit_location_from_original_file(self):
        doc = self.dir / "doc.md"
        line = "x %s y" % DASH
        orig = "```\n%s\n```\n옛 문장\n" % line            # 같은 글이 코드 예문에 먼저 있고, 고친 곳은 본문
        doc.write_text(orig.replace("옛 문장", line), encoding="utf-8")
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t1", file_path=str(doc), old_string="옛 문장", new_string=line),
                              result("t1", originalFile=orig, oldString="옛 문장", newString=line, structuredPatch=[])])
        self.assertBlocked(out, "파일 doc.md: 줄표")
        orig2 = "%s\n```\n옛 코드\n```\n" % line            # 같은 글이 본문에 먼저 있고, 고친 곳은 코드 안
        doc.write_text(orig2.replace("옛 코드", line), encoding="utf-8")
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t2", file_path=str(doc), old_string="옛 코드", new_string=line),
                              result("t2", originalFile=orig2, oldString="옛 코드", newString=line, structuredPatch=[])],
                             session="s2")
        self.assertEqual(out, {})

    def test_edit_location_from_structured_patch(self):
        doc = self.dir / "doc.md"
        line = "x %s y" % DASH
        doc.write_text("```\n%s\n```\n%s\n" % (line, line), encoding="utf-8")
        prose = [{"oldStart": 4, "oldLines": 1, "newStart": 4, "newLines": 1, "lines": ["-옛", "+" + line]}]
        code = [{"oldStart": 2, "oldLines": 1, "newStart": 2, "newLines": 1, "lines": ["-옛", "+" + line]}]
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t1", file_path=str(doc), old_string="옛", new_string=line),
                              result("t1", originalFile=None, structuredPatch=prose)])
        self.assertBlocked(out, "파일 doc.md: 줄표")
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t2", file_path=str(doc), old_string="옛", new_string=line),
                              result("t2", originalFile=None, structuredPatch=code)], session="s2")
        self.assertEqual(out, {})

    def test_codex_patch_hunk_location(self):
        doc = self.dir / "doc.md"
        line = "x %s y" % DASH
        doc.write_text("```\n%s\n```\n\n제목\n%s\n" % (line, line), encoding="utf-8")
        prose = "*** Begin Patch\n*** Update File: %s\n@@\n 제목\n+%s\n*** End Patch" % (doc, line)
        out = self.run_guard([codex_meta(), codex_turn(), codex_exec("text(await tools.apply_patch(%s))" % js_string(prose))])
        self.assertBlocked(out, "파일 doc.md: 줄표")
        doc.write_text("제목\n%s\n```\n%s\n```\n" % (line, line), encoding="utf-8")
        code = "*** Begin Patch\n*** Update File: %s\n@@\n ```\n+%s\n ```\n*** End Patch" % (doc, line)
        out = self.run_guard([codex_meta(), codex_turn(), codex_exec("text(await tools.apply_patch(%s))" % js_string(code))],
                             session="c2")
        self.assertEqual(out, {})

    def test_codex_workdir_and_claude_cd(self):
        other = self.dir / "other"
        other.mkdir()
        (other / "msg.txt").write_text("fix: 줄표 %s 있음\n" % DASH, encoding="utf-8")
        js = "text(await tools.exec_command({cmd: %s, workdir: %s}))" % (js_string("git commit -F msg.txt"), js_string(str(other)))
        self.assertBlocked(self.run_guard([codex_meta("/repo"), codex_turn(), codex_exec(js)]), "커밋 메시지: 줄표")
        cmd = "cd %s && git commit -F msg.txt" % other
        self.assertBlocked(self.run_guard([prompt("커밋"), tool("Bash", command=cmd)], session="s2"), "커밋 메시지: 줄표")

    def test_fixed_later_in_same_turn_passes(self):
        doc = self.dir / "doc.md"
        bad, good = "문장 %s 수정" % DASH, "문장 수정"
        doc.write_text(good + "\n", encoding="utf-8")
        out = self.run_guard([prompt("고쳐"),
                              tool("Edit", "t1", file_path=str(doc), old_string="문장 옛", new_string=bad),
                              result("t1", originalFile="문장 옛\n", oldString="문장 옛", newString=bad, structuredPatch=[]),
                              tool("Edit", "t2", file_path=str(doc), old_string=bad, new_string=good),
                              result("t2", originalFile=bad + "\n", oldString=bad, newString=good, structuredPatch=[])])
        self.assertEqual(out, {})
        out = self.run_guard([prompt("써"), tool("Write", file_path=str(doc), content=bad + "\n"),
                              tool("Edit", file_path=str(doc), old_string=bad, new_string=good)], session="s2")
        self.assertEqual(out, {})

    def test_untouched_part_of_changed_line_passes(self):
        doc = self.dir / "doc.md"
        line = "기존 %s 문장 새말" % DASH
        doc.write_text(line + "\n", encoding="utf-8")
        patch = [{"oldStart": 1, "oldLines": 1, "newStart": 1, "newLines": 1,
                  "lines": ["-기존 %s 문장 옛말" % DASH, "+" + line]}]
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t1", file_path=str(doc), old_string="옛말", new_string="새말"),
                              result("t1", originalFile=None, structuredPatch=patch)])
        self.assertEqual(out, {})
        old = "기존 %s 문장 옛말" % DASH                     # Edit 는 앞뒤 글까지 함께 넘기는 일이 많다
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t2", file_path=str(doc), old_string=old, new_string=line),
                              result("t2", originalFile=old + "\n", oldString=old, newString=line, structuredPatch=[])],
                             session="s2")
        self.assertEqual(out, {})
        doc.write_text("제목 %s 부제\n" % DASH, encoding="utf-8")   # 새로 넣은 줄표는 잡는다
        out = self.run_guard([prompt("고쳐"), tool("Edit", "t3", file_path=str(doc), old_string="제목 부제",
                                                    new_string="제목 %s 부제" % DASH),
                              result("t3", originalFile="제목 부제\n", oldString="제목 부제",
                                     newString="제목 %s 부제" % DASH, structuredPatch=[])], session="s3")
        self.assertBlocked(out, "파일 doc.md: 줄표")

    def test_codex_partial_line_change(self):
        doc = self.dir / "doc.md"
        doc.write_text("기존 %s 문장 새말\n" % DASH, encoding="utf-8")
        patch = "*** Begin Patch\n*** Update File: %s\n@@\n-기존 %s 문장 옛말\n+기존 %s 문장 새말\n*** End Patch" % (doc, DASH, DASH)
        out = self.run_guard([codex_meta(), codex_turn(), codex_exec("text(await tools.apply_patch(%s))" % js_string(patch))])
        self.assertEqual(out, {})
        doc.write_text("제목 %s 부제\n" % DASH, encoding="utf-8")
        patch = "*** Begin Patch\n*** Update File: %s\n@@\n-제목 부제\n+제목 %s 부제\n*** End Patch" % (doc, DASH)
        out = self.run_guard([codex_meta(), codex_turn(), codex_exec("text(await tools.apply_patch(%s))" % js_string(patch))],
                             session="c2")
        self.assertBlocked(out, "파일 doc.md: 줄표")

    def test_dash_kept_after_later_edit_on_same_line(self):
        doc = self.dir / "doc.md"
        doc.write_text("제목 %s 부제 새말\n" % DASH, encoding="utf-8")
        first = ("제목 부제 옛말", "제목 %s 부제 옛말" % DASH)
        second = ("옛말", "새말")
        with_orig = [prompt("고쳐"),
                     tool("Edit", "t1", file_path=str(doc), old_string=first[0], new_string=first[1]),
                     result("t1", originalFile=first[0] + "\n", oldString=first[0], newString=first[1], structuredPatch=[]),
                     tool("Edit", "t2", file_path=str(doc), old_string=second[0], new_string=second[1]),
                     result("t2", originalFile=first[1] + "\n", oldString=second[0], newString=second[1], structuredPatch=[])]
        self.assertBlocked(self.run_guard(with_orig), "파일 doc.md: 줄표")
        without = [prompt("고쳐"), tool("Edit", file_path=str(doc), old_string=first[0], new_string=first[1]),
                   tool("Edit", file_path=str(doc), old_string=second[0], new_string=second[1])]
        self.assertBlocked(self.run_guard(without, session="s2"), "파일 doc.md: 줄표")

    def test_write_update_checks_only_changed_lines(self):
        doc = self.dir / "doc.md"
        old_dash = "옛 줄 %s 그대로" % DASH
        doc.write_text(old_dash + "\n새 줄\n", encoding="utf-8")
        patch = [{"oldStart": 1, "oldLines": 1, "newStart": 1, "newLines": 2, "lines": [" " + old_dash, "+새 줄"]}]
        out = self.run_guard([prompt("써"), tool("Write", "t1", file_path=str(doc), content=old_dash + "\n새 줄\n"),
                              result("t1", type="update", content=old_dash + "\n새 줄\n", structuredPatch=patch, originalFile=None)])
        self.assertEqual(out, {})

    def test_codex_same_block_in_prose_and_code(self):
        doc = self.dir / "doc.md"
        line = "x %s y" % DASH
        doc.write_text("%s\n```\n%s\n```\n" % (line, line), encoding="utf-8")     # 본문의 줄은 원래 있던 글
        patch = "*** Begin Patch\n*** Update File: %s\n@@\n-옛 코드\n+%s\n*** End Patch" % (doc, line)
        out = self.run_guard([codex_meta(), codex_turn(), codex_exec("text(await tools.apply_patch(%s))" % js_string(patch))])
        self.assertEqual(out, {})

    def test_line_added_then_deleted_in_same_turn(self):
        doc = self.dir / "doc.md"
        doc.write_text("제목\n", encoding="utf-8")
        bad = "\n덧붙인 %s 줄" % DASH
        no_results = [prompt("고쳐"), tool("Edit", file_path=str(doc), old_string="제목", new_string="제목" + bad),
                      tool("Edit", file_path=str(doc), old_string=bad, new_string="")]
        self.assertEqual(self.run_guard(no_results), {})
        with_results = [prompt("고쳐"),
                        tool("Edit", "t1", file_path=str(doc), old_string="제목", new_string="제목" + bad),
                        result("t1", originalFile="제목\n", structuredPatch=[]),
                        tool("Edit", "t2", file_path=str(doc), old_string=bad, new_string=""),
                        result("t2", originalFile="제목" + bad + "\n", structuredPatch=[])]
        self.assertEqual(self.run_guard(with_results, session="s2"), {})

    def test_code_edit_with_unplaced_deletion(self):
        doc = self.dir / "doc.md"
        line = "x %s y" % DASH
        doc.write_text("```\n%s\n```\n" % line, encoding="utf-8")     # 제목 줄은 지웠다
        out = self.run_guard([prompt("코드를 고치고 제목을 지워 줘"),
                              tool("Edit", file_path=str(doc), old_string="x old y", new_string=line),
                              tool("Edit", file_path=str(doc), old_string="제목\n", new_string="")])
        self.assertEqual(out, {})

    def test_fallback_keeps_file_context(self):
        doc = self.dir / "doc.md"
        line = "x %s y" % DASH
        doc.write_text("```\n%s\n```\n" % line, encoding="utf-8")
        # 되돌릴 수 없는 기록(새 글이 지금 파일에 없는 수정이 뒤에 있다)이어도 코드 블록 안 글은 문장으로 보지 않는다
        out = self.run_guard([prompt("고쳐"), tool("Edit", file_path=str(doc), old_string="x old y", new_string=line),
                              tool("Edit", file_path=str(doc), old_string="없는 글", new_string="사라진 글")])
        self.assertEqual(out, {})
        doc.write_text("본문 %s 끝\n" % DASH, encoding="utf-8")
        out = self.run_guard([prompt("고쳐"), tool("Edit", file_path=str(doc), old_string="본문 끝", new_string="본문 %s 끝" % DASH),
                              tool("Edit", file_path=str(doc), old_string="없는 글", new_string="사라진 글")], session="s2")
        self.assertBlocked(out, "파일 doc.md: 줄표")

    def test_replace_all_without_result_keeps_existing_text(self):
        doc = self.dir / "doc.md"
        line = "A %s B" % DASH
        doc.write_text("%s\n```\n%s\n```\n" % (line, line), encoding="utf-8")   # 본문 줄은 원래 있던 글
        out = self.run_guard([prompt("고쳐"), tool("Edit", file_path=str(doc), old_string="X", new_string=line, replace_all=True)])
        self.assertEqual(out, {})

    def test_exact_original_file_wins_over_unplaced_later_edit(self):
        doc = self.dir / "doc.md"
        bad = "기존 %s 글" % DASH
        orig = bad + "\n옛\nX\n"
        after = bad + "\n" + bad + "\nX\n"
        doc.write_text(bad + "\n새 글\nY\n", encoding="utf-8")
        out = self.run_guard([prompt("고쳐"),
                              tool("Edit", "a", file_path=str(doc), old_string="옛", new_string=bad),
                              result("a", originalFile=orig),
                              tool("Edit", "b", file_path=str(doc), old_string=bad + "\nX", new_string="새 글\nX"),
                              result("b", originalFile=after),
                              tool("Edit", "c", file_path=str(doc), old_string="X", new_string="Y", replace_all=True)])
        self.assertEqual(out, {})

    def test_partial_base_when_early_edit_is_unplaced(self):
        doc = self.dir / "doc.md"
        doc.write_text("```\nx %s y\n```\n본문 %s 끝\n" % (DASH, DASH), encoding="utf-8")
        # 앞 수정(코드 안)은 결과가 없고 replace_all 이라 되돌리지 못한다. 뒤 수정(본문 줄표)은 originalFile 이 있다
        out = self.run_guard([prompt("고쳐"),
                              tool("Edit", file_path=str(doc), old_string="x old y", new_string="x %s y" % DASH, replace_all=True),
                              tool("Edit", "t2", file_path=str(doc), old_string="본문 끝", new_string="본문 %s 끝" % DASH),
                              result("t2", originalFile="```\nx %s y\n```\n본문 끝\n" % DASH)])
        self.assertBlocked(out, "파일 doc.md: 줄표")
        self.assertNotIn("x %s y" % DASH, out["reason"])

    def test_codex_unplaced_patch_checks_each_added_line(self):
        doc = self.dir / "doc.md"
        doc.write_text("머리\n새 %s 줄\n가운데\n기존 %s 문장 새말\n" % (DASH, DASH), encoding="utf-8")
        # 첫 줄 문맥이 지금 파일과 달라(뒤에 셸로 바꿈) 덩어리를 되돌릴 수 없다
        patch = ("*** Begin Patch\n*** Update File: %s\n@@\n 옛 머리\n+새 %s 줄\n 가운데\n-기존 %s 문장 옛말\n+기존 %s 문장 새말\n*** End Patch"
                 % (doc, DASH, DASH, DASH))
        out = self.run_guard([codex_meta(), codex_turn(), codex_exec("text(await tools.apply_patch(%s))" % js_string(patch))])
        self.assertBlocked(out, "파일 doc.md: 줄표")
        self.assertIn("새 %s 줄" % DASH, out["reason"])
        self.assertNotIn("문장 새말", out["reason"])

    def test_repeated_lines_do_not_misalign_diff(self):
        doc = self.dir / "doc.md"
        orig = "기존 %s 글\n\na\n기존 %s 글\n" % (DASH, DASH)
        mid = orig.replace("a", "C")
        final = mid.replace("\nC\n", "a\n")
        doc.write_text(final, encoding="utf-8")
        out = self.run_guard([prompt("본문 수정"),
                              tool("Edit", "e1", file_path=str(doc), old_string="a", new_string="C", replace_all=True),
                              tool("Edit", "e2", file_path=str(doc), old_string="\nC\n", new_string="a\n"),
                              result("e2", originalFile=mid)])
        self.assertEqual(out, {})

    def test_write_without_result_then_edit_keeps_written_dash(self):
        doc = self.dir / "doc.md"
        doc.write_text("제목 %s 부제\n새\n" % DASH, encoding="utf-8")
        out = self.run_guard([prompt("새 문서를 쓰고 끝줄을 고쳐"),
                              tool("Write", "w", file_path=str(doc), content="제목 %s 부제\n옛\n" % DASH),
                              tool("Edit", "e", file_path=str(doc), old_string="옛", new_string="새")])
        self.assertBlocked(out, "파일 doc.md: 줄표")

    def test_moved_line_is_not_new_text(self):
        doc = self.dir / "doc.md"
        line = "기존 %s 글" % DASH
        orig = "C\n\n%s\n%s\nC\n\nb" % (line, line)
        final = "C\n%s\n\n%s\nC\n\nb" % (line, line)      # 빈 줄의 자리만 옮겼다
        doc.write_text(final, encoding="utf-8")
        out = self.run_guard([prompt("줄 정리"), tool("Edit", "e", file_path=str(doc), old_string="x", new_string="y"),
                              result("e", originalFile=orig)])
        self.assertEqual(out, {})

    def test_failed_write_or_edit_changes_nothing(self):
        doc = self.dir / "doc.md"
        doc.write_text("기존 %s 글\n" % DASH, encoding="utf-8")       # 원래 있던 위반
        out = self.run_guard([prompt("써"), tool("Write", "w", file_path=str(doc), content="새 글\n"), failed("w")])
        self.assertEqual(out, {})
        out = self.run_guard([prompt("고쳐"), tool("Edit", "e", file_path=str(doc), old_string="없는 글", new_string="기존 %s 글" % DASH),
                              failed("e", "String to replace not found in file.")], session="s2")
        self.assertEqual(out, {})


    def ids(self, *texts):
        return guard.id_hits([(guard.mask(t), t) for t in texts])

    def test_id_patterns(self):
        for text, why in ID_CATCH:
            hits = self.ids(text)
            self.assertEqual(len(hits), 1, text)
            self.assertIn(why, hits[0], text)
        for text in ID_SKIP:
            self.assertEqual(self.ids(text), [], text)

    def test_id_in_answer_blocks_with_hapnida_reason(self):
        out = self.run_guard([prompt("해 줘"), answer("프로젝트 1-0b(PR #98) 리뷰가 끝나면 w3:p2가 고치고 AX-233 을 닫습니다.")])
        self.assertBlocked(out, "3곳 있습니다", "고치세요",
                           "답: PR #98 앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다", '"저장소 PR #98(제목)"처럼 쓰세요',
                           "답: w3:p2 뒤에 괄호로 맡은 일이 없습니다", "답: AX-233 뒤에 괄호 제목이 없습니다")
        ok = "credit-app PR #97(배포 스크립트 …) 리뷰가 끝나면 w3:p2(시험 고침 담당)가 고칩니다."
        self.assertEqual(self.run_guard([prompt("해 줘"), answer(ok)], session="s2"), {})

    def test_id_repeat_after_title_passes_for_pr_and_issue_only(self):
        self.assertEqual(self.ids("oh-my-jaeho PR #8(포매터 훅)을 열었고", "PR #8은 머지됐습니다. AX-9(제목) 다음 AX-9"), [])
        hits = self.ids("PR #5 먼저 맨 번호, 다시 PR #5", "oh-my-jaeho PR #5(제목)", "그 뒤 PR #5")
        self.assertEqual(len(hits), 1)
        self.assertIn("PR #5 앞에 저장소 이름이, 뒤에 괄호 제목이 없습니다(2곳)", hits[0])     # 제목보다 앞선 두 곳만
        hits = self.ids("w1:p1(위키 정리) 앞", "뒤에서 w1:p1 다시, 또 w1:p1")
        self.assertEqual(len(hits), 1)
        self.assertIn("w1:p1 뒤에 괄호로 맡은 일이 없습니다(2곳)", hits[0])                     # 세션 ID 는 언급마다

    def test_id_title_carries_across_answer_pieces(self):
        out = self.run_guard([prompt("해 줘"), answer("AX-230(구매 데모 규칙 문서)을 봅니다."),
                              tool("Bash", command="true"), answer("AX-230 은 끝났습니다.")])
        self.assertEqual(out, {})

    def test_id_only_in_answer_not_files_or_commits(self):
        log = self.put("raw/log.md", "PR #98 과 AX-233 과 w3:p2 를 적었다\n")
        out = self.run_guard([prompt("써"), tool("Write", file_path=log, content="PR #98 과 AX-233 과 w3:p2 를 적었다\n"),
                              tool("Bash", command="git commit -m 'fix: AX-233 과 PR #98 을 고친다'"),
                              answer("기록했습니다.")])
        self.assertEqual(out, {})

    def test_id_codex_answer(self):
        self.assertBlocked(self.run_guard([codex_meta(), codex_turn(), codex_answer("w2:p3가 맡았습니다.")]),
                           "답: w2:p3 뒤에 괄호로 맡은 일이 없습니다")


if __name__ == "__main__":
    unittest.main()
