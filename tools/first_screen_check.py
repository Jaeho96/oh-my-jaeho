#!/usr/bin/env python3
"""공유 전 첫 화면 검사: 상급자에게 올릴 문서가 lens "상급자 한 장" 분량을 넘는지 잰다.

입력은 Notion 에 올릴 마크다운 파일이나, notion-fetch 결과(JSON 또는 그 안의 text)를 표준 입력으로 받는다.
첫 화면은 문서 처음부터 아래 가운데 먼저 나오는 줄 바로 앞까지다.

- "상세"가 들어간 링크 줄(마크다운 링크 · Notion 멘션 · 주소)
- "상세" · "부록"으로 시작하는 제목
- 첫 하위 페이지(<page>) · 인라인 데이터베이스(<database>)
- 첫 접기(<toggle> · <details> · {toggle="true"} 제목)

잰 값이 기준을 하나라도 넘으면 무엇이 넘었는지 적고 종료 코드 1 을 돌려준다. 통과하면 0, 입력을 못 읽으면 2.

    python3 tools/first_screen_check.py page.md
    pbpaste | python3 tools/first_screen_check.py -          # notion-fetch 결과
    python3 tools/first_screen_check.py page.md --max-chars 1500 --json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field

DEFAULTS = {
    "max_chars": 1200,
    "max_lead_sentences": 3,
    "max_tables": 1,
    "max_table_rows": 5,
    "max_cell_chars": 80,
    "max_toggle_depth": 1,
    "max_overlap": 0.5,
}

CUT_RULES = [
    ("하위 페이지", re.compile(r"^\s*<page\b")),
    ("인라인 데이터베이스", re.compile(r"^\s*<database\b")),
    ("접기", re.compile(r"^\s*<(toggle|details)\b")),
    ("접기 제목", re.compile(r"^\s*#{1,6}\s.*\{toggle=\"true\"\}")),
    ("상세 · 부록 제목", re.compile(r"^\s*#{1,6}\s*(상세|부록)")),
]
LINK = re.compile(r"\]\(|<mention|<page|https?://")
TOGGLE_OPEN = re.compile(r"<(toggle|details)\b")
TOGGLE_CLOSE = re.compile(r"</(toggle|details)>")
TOGGLE_HEADING = re.compile(r"^#{1,6}\s.*\{toggle=\"true\"\}")
SENTENCE_END = re.compile(r"(?<=[.?!])\s+")
WORD = re.compile(r"[0-9A-Za-z가-힣]+")
PARTICLES = sorted(["으로", "에서", "에게", "까지", "부터", "입니다", "이다", "은", "는", "이", "가", "을", "를",
                    "의", "에", "로", "와", "과", "도", "만"], key=len, reverse=True)
STOPWORDS = {"그림", "입니다", "합니다", "있습니다", "없습니다", "하는", "있는", "없는", "위해", "대한", "그리고"}


def extract(raw: str) -> str:
    """notion-fetch JSON · 그 text · 그냥 마크다운을 모두 마크다운 본문으로 바꾼다."""
    s = raw.lstrip()
    if s.startswith("{") or s.startswith("["):
        try:
            data = json.loads(s)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            raw = str(data.get("text", ""))
        elif isinstance(data, list):
            raw = "\n".join(str(x.get("text", "")) for x in data if isinstance(x, dict))
    m = re.search(r"<content>\n?(.*?)</content>", raw, re.S)
    return m.group(1) if m else raw


def blank_meta(text: str) -> str:
    """화면에 안 보이는 HTML 주석과 맨 앞 YAML 머리말을 빈 줄로 바꾼다(줄 번호는 그대로 둔다)."""
    def blank(m: re.Match) -> str:
        return "\n" * m.group(0).count("\n")
    text = re.sub(r"\A---\n.*?\n---[ \t]*(\n|\Z)", blank, text, flags=re.S)
    return re.sub(r"<!--.*?-->", blank, text, flags=re.S)


def visible(line: str) -> str:
    """사람이 화면에서 읽는 글자만 남긴다(태그 · 주소 · 마크다운 기호를 뺀다)."""
    s = re.sub(r"<image\b[^>]*?/>", "", line)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("\\", "")
    s = re.sub(r"^\s*(#{1,6}\s+|[-*+]\s+|\d+\.\s+|>\s?)", "", s)
    s = s.replace("**", "").replace("`", "")
    return re.sub(r"\s+", " ", s).strip()


def is_separator(line: str) -> bool:
    return bool(re.match(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", line))


def pipe_cells(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return [visible(c) for c in re.split(r"(?<!\\)\|", body)]


@dataclass
class Table:
    rows: list[list[str]]
    header: bool

    @property
    def data_rows(self) -> int:
        return len(self.rows) - (1 if self.header and self.rows else 0)

    @property
    def longest_cell(self) -> str:
        cells = [c for r in self.rows for c in r]
        return max(cells, key=len) if cells else ""

    def words(self) -> set[str]:
        return words(" ".join(c for r in self.rows for c in r))


@dataclass
class Screen:
    cut_reason: str
    cut_line: int | None
    chars: int = 0
    lead_source: str = ""
    lead_sentences: list[str] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    figure_text: list[str] = field(default_factory=list)


def find_cut(lines: list[str]) -> tuple[int | None, str]:
    for i, line in enumerate(lines):
        for name, rule in CUT_RULES:
            if rule.search(line):
                return i, name
        if "상세" in line and LINK.search(line):
            return i, "상세 링크"
    return None, "끊는 곳 없음(문서 전체를 쟀다)"


def strip_title(lines: list[str]) -> list[str]:
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        return lines[:i] + [""] + lines[i + 1:] if re.match(r"^#\s", line) else lines  # 줄 번호를 지키려고 비운다
    return lines


def html_table(block: str) -> Table:
    rows = []
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", block, re.S):
        rows.append([visible(" ".join(c.split("\n"))) for c in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", tr, re.S)])
    header = 'header-row="true"' in block or "<th" in block
    return Table(rows, header)


def read_screen(lines: list[str]) -> Screen:
    cut, reason = find_cut(lines)
    part = lines if cut is None else lines[:cut]
    screen = Screen(reason, None if cut is None else cut + 1)
    i = 0
    lead_done = False
    while i < len(part):
        line = part[i]
        s = line.strip()
        if not s:
            i += 1
            continue
        if s.startswith("<table"):
            j = i
            while j < len(part) and "</table>" not in part[j]:
                j += 1
            block = "\n".join(part[i:j + 1])
            table = html_table(block)
            screen.tables.append(table)
            screen.chars += sum(len(c) for r in table.rows for c in r)
            lead_done = True
            i = j + 1
            continue
        if s.startswith("|"):
            rows = []
            while i < len(part) and part[i].strip().startswith("|"):
                if not is_separator(part[i]):
                    rows.append(pipe_cells(part[i]))
                i += 1
            table = Table(rows, header=True)
            screen.tables.append(table)
            screen.chars += sum(len(c) for r in rows for c in r)
            lead_done = True
            continue
        if s.startswith("<image") or s.startswith("!["):
            alt = re.findall(r"!\[([^\]]*)\]", s) + re.findall(r'(?:alt|caption)="([^"]*)"', s)
            inner = re.sub(r"<[^>]+>", "", s) if s.startswith("<image") and not s.endswith("/>") else ""
            screen.figure_text += [t for t in alt + [inner] if t.strip()]
            j = i + 1
            while j < len(part) and not part[j].strip():
                j += 1
            if j < len(part) and re.match(r"^\s*(그림|Figure|Fig\.)", part[j]):
                screen.figure_text.append(visible(part[j]))
            lead_done = True
            i += 1
            continue
        if s.startswith("<callout") or s.startswith(">"):
            if s.startswith("<callout"):
                j = i
                while j < len(part) and "</callout>" not in part[j]:
                    j += 1
                block = part[i:j + 1]
                source = "callout"
            else:
                j = i
                while j + 1 < len(part) and part[j + 1].strip().startswith(">"):
                    j += 1
                block = part[i:j + 1]
                source = "인용 상자"
            texts = [visible(x) for b in block for x in re.split(r"<br\s*/?>", b)]
            screen.chars += sum(len(t) for t in texts)
            if not lead_done and any(texts):
                screen.lead_source = source
                screen.lead_sentences = sentences(texts)
                lead_done = True
            i = j + 1
            continue
        if re.match(r"^#{1,6}\s", s):
            screen.chars += len(visible(s))
            i += 1
            continue
        # 일반 문단: 빈 줄이나 다른 블록 전까지
        j = i
        para = []
        while j < len(part) and part[j].strip() and not re.match(r"^\s*(<table|\||<image|!\[|<callout|>|#{1,6}\s)", part[j]):
            para += [visible(x) for x in re.split(r"<br\s*/?>", part[j])]
            j += 1
        if j == i:  # 위 조건에 걸리지 않은 태그 줄
            screen.chars += len(visible(s))
            i += 1
            continue
        screen.chars += sum(len(t) for t in para)
        if not lead_done and any(para):  # 보이는 글자가 없는 줄(빈 태그 등)은 상자로 치지 않는다
            screen.lead_source = "첫 문단"
            screen.lead_sentences = sentences(para)
            lead_done = True
        i = j
    return screen


def sentences(texts: list[str]) -> list[str]:
    out = []
    for t in texts:
        out += [p for p in SENTENCE_END.split(t) if p.strip()]
    return out


def toggle_depth(lines: list[str]) -> int:
    depth, deepest = 0, 0
    heading_scopes: list[int] = []
    for line in lines:
        expanded = line.expandtabs(4)
        stripped = expanded.strip()
        indent = len(expanded) - len(expanded.lstrip())
        if stripped:
            while heading_scopes and indent <= heading_scopes[-1]:
                heading_scopes.pop()
        for _ in TOGGLE_OPEN.finditer(line):
            depth += 1
            deepest = max(deepest, depth + len(heading_scopes))
        depth = max(0, depth - len(TOGGLE_CLOSE.findall(line)))
        if TOGGLE_HEADING.match(stripped):
            heading_scopes.append(indent)
            deepest = max(deepest, depth + len(heading_scopes))
    return deepest


def words(text: str) -> set[str]:
    out = set()
    for w in WORD.findall(text):
        if re.match(r"^[가-힣]+$", w):
            for p in PARTICLES:
                if w.endswith(p) and len(w) - len(p) >= 2:
                    w = w[: -len(p)]
                    break
        if len(w) >= 2 and w not in STOPWORDS and not w.isdigit():
            out.add(w)
    return out


def check(text: str, limits: dict, figure_extra: str = "") -> dict:
    lines = strip_title(blank_meta(extract(text)).split("\n"))
    screen = read_screen(lines)
    depth = toggle_depth(lines)
    fig_words = words(" ".join(screen.figure_text + [figure_extra]))
    table_words = set().union(*(t.words() for t in screen.tables)) if screen.tables else set()
    shared = sorted(fig_words & table_words)
    overlap = len(shared) / len(fig_words) if fig_words else 0.0

    longest = max((t.longest_cell for t in screen.tables), key=len, default="")
    most_rows = max((t.data_rows for t in screen.tables), default=0)
    measured = {
        "cut": {"reason": screen.cut_reason, "line": screen.cut_line},
        "chars": screen.chars,
        "lead_source": screen.lead_source or "없음",
        "lead_sentences": len(screen.lead_sentences),
        "tables": len(screen.tables),
        "table_rows": most_rows,
        "cell_chars": len(longest),
        "longest_cell": longest,
        "toggle_depth": depth,
        "figure_words": len(fig_words),
        "overlap": round(overlap, 2),
        "shared_words": shared,
    }
    fails = []
    if screen.chars > limits["max_chars"]:
        fails.append(f"본문 {screen.chars:,}자가 기준 {limits['max_chars']:,}자를 넘습니다")
    if not screen.lead_source:
        fails.append("맨 위 상자(callout · 인용 · 첫 문단)를 찾지 못했습니다")
    elif len(screen.lead_sentences) > limits["max_lead_sentences"]:
        fails.append(f"맨 위 상자가 {len(screen.lead_sentences)}문장으로 기준 {limits['max_lead_sentences']}문장을 넘습니다")
    if len(screen.tables) > limits["max_tables"]:
        fails.append(f"첫 화면 표가 {len(screen.tables)}개로 기준 {limits['max_tables']}개를 넘습니다")
    if most_rows > limits["max_table_rows"]:
        fails.append(f"표가 {most_rows}줄로 기준 {limits['max_table_rows']}줄을 넘습니다(머리 줄 제외)")
    if len(longest) > limits["max_cell_chars"]:
        fails.append(f"가장 긴 칸이 {len(longest)}자로 기준 {limits['max_cell_chars']}자를 넘습니다: \"{longest[:40]}…\"")
    if depth > limits["max_toggle_depth"]:
        fails.append(f"접기가 {depth}겹으로 기준 {limits['max_toggle_depth']}겹을 넘습니다")
    if len(fig_words) >= 3 and table_words and overlap >= limits["max_overlap"]:
        fails.append(f"그림 글과 표가 낱말 {overlap:.0%}를 같이 씁니다(기준 {limits['max_overlap']:.0%} 미만): "
                     + ", ".join(shared[:10]))
    return {"pass": not fails, "fails": fails, "measured": measured, "limits": limits}


def report(result: dict) -> str:
    m, lim = result["measured"], result["limits"]
    cut = m["cut"]
    where = f"{cut['line']}번째 줄 {cut['reason']} 앞까지" if cut["line"] else cut["reason"]
    lines = [
        f"첫 화면: {where}",
        f"본문 글자 수: {m['chars']:,}자 (기준 {lim['max_chars']:,}자, 공백 포함 · 태그와 주소 제외)",
        f"맨 위 상자: {m['lead_source']}, {m['lead_sentences']}문장 (기준 {lim['max_lead_sentences']}문장)",
        f"표: {m['tables']}개, 가장 긴 표 {m['table_rows']}줄, 가장 긴 칸 {m['cell_chars']}자"
        f" (기준 {lim['max_tables']}개 · {lim['max_table_rows']}줄 · {lim['max_cell_chars']}자)",
        f"접기 깊이: {m['toggle_depth']}겹 (기준 {lim['max_toggle_depth']}겹, 문서 전체)",
        f"그림 · 표 낱말 겹침: 그림 낱말 {m['figure_words']}개 중 {m['overlap']:.0%}"
        f" (기준 {lim['max_overlap']:.0%} 미만, 그림 낱말 3개 이상일 때만 판정)",
    ]
    lines.append("판정: 통과" if result["pass"] else "판정: 넘음")
    lines += [f"- {f}" for f in result["fails"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="공유 전 첫 화면 분량 검사(lens 상급자 한 장)")
    ap.add_argument("path", nargs="?", default="-", help="마크다운 파일, notion-fetch JSON, 또는 - (표준 입력)")
    ap.add_argument("--max-chars", type=int, default=DEFAULTS["max_chars"])
    ap.add_argument("--max-lead-sentences", type=int, default=DEFAULTS["max_lead_sentences"])
    ap.add_argument("--max-tables", type=int, default=DEFAULTS["max_tables"])
    ap.add_argument("--max-table-rows", type=int, default=DEFAULTS["max_table_rows"])
    ap.add_argument("--max-cell-chars", type=int, default=DEFAULTS["max_cell_chars"])
    ap.add_argument("--max-toggle-depth", type=int, default=DEFAULTS["max_toggle_depth"])
    ap.add_argument("--max-overlap", type=float, default=DEFAULTS["max_overlap"],
                    help="그림 글 낱말 가운데 표에도 나오는 비율의 상한(0~1)")
    ap.add_argument("--figure-text", help="그림 안 글자를 적은 파일(이미지 속 글은 마크다운에 없어서 따로 준다)")
    ap.add_argument("--json", action="store_true", help="결과를 JSON 으로 낸다")
    args = ap.parse_args(argv)

    try:
        raw = sys.stdin.read() if args.path == "-" else open(args.path, encoding="utf-8").read()
        extra = open(args.figure_text, encoding="utf-8").read() if args.figure_text else ""
    except OSError as e:
        print(f"입력을 읽지 못했습니다: {e}", file=sys.stderr)
        return 2
    if not raw.strip():
        print("입력이 비어 있습니다", file=sys.stderr)
        return 2

    limits = {k: getattr(args, k) for k in DEFAULTS}
    result = check(raw, limits, extra)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else report(result))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
