#!/usr/bin/env python3
"""마크다운 초안을 Slack에 붙여 넣기 좋은 클립보드로 만든다(macOS).

Slack 입력창은 클립보드의 일반 텍스트를 글자 그대로 넣는다. 「- 」는 하이픈으로 남고 글머리표가 되지 않는다.
클립보드에 HTML이 함께 있으면 입력창이 그것을 읽어 글머리표·번호 목록·코드·링크로 바꾼다.
그래서 같은 내용을 HTML(public.html)과 일반 텍스트(public.utf8-plain-text) 두 가지로 함께 넣는다.
일반 텍스트 쪽은 HTML을 못 읽는 곳에 붙일 때를 위해 「- 」를 「• 」로 바꿔 둔다.

받는 문법(초안에서 쓰는 것만):
  - 항목 / * 항목        글머리표. 앞 공백이 늘면 한 단계 안쪽 목록
  1. 항목 / 1) 항목      번호 목록
  `코드`                  인라인 코드
  [글자](https://…)       링크. 맨 URL도 링크가 된다
  **글자**                굵게(쓰지 않는 것이 기본)
  > 글                    인용
  ```                     코드 블록
  빈 줄                   문단 사이 빈 줄(여러 줄이어도 한 줄)

사용:
  slack_clip.py 초안.md            # 변환해 클립보드에 넣고, 넣은 형식을 다시 읽어 확인
  slack_clip.py - < 초안.md        # 표준 입력
  slack_clip.py 초안.md --no-copy --html-out 미리보기.html   # 클립보드는 그대로 두고 HTML만 저장
  slack_clip.py 초안.md --discord  # Discord용: 기호 없이도 읽히는 일반 텍스트(제목 → 📌 머리 줄, - → •)
추가 설치 없음(Python 3 표준 라이브러리 + macOS osascript).
"""
import argparse
import html
import os
import re
import subprocess
import sys
import tempfile

ITEM = re.compile(r'^(\s*)([-*•]|(\d+)[.)])\s+(.*)$')
HEADING = re.compile(r'^#{1,6}\s+(.*)$')
INLINE = re.compile(r'`([^`]+)`|\[([^\]]+)\]\((https?://[^)\s]+)\)|(https?://[^\s<>()]+)|\*\*(.+?)\*\*')


def inline_html(s):
    out, pos = [], 0
    for m in INLINE.finditer(s):
        out.append(html.escape(s[pos:m.start()], quote=False))
        code, text, url, bare, bold = m.groups()
        if code is not None:
            out.append(f'<code>{html.escape(code, quote=False)}</code>')
        elif text is not None:
            out.append(f'<a href="{html.escape(url)}">{html.escape(text, quote=False)}</a>')
        elif bare is not None:
            out.append(f'<a href="{html.escape(bare)}">{html.escape(bare, quote=False)}</a>')
        else:
            out.append(f'<b>{html.escape(bold, quote=False)}</b>')
        pos = m.end()
    out.append(html.escape(s[pos:], quote=False))
    return ''.join(out)


def inline_text(s):
    # 일반 텍스트에는 링크를 「글자 (주소)」로, 굵게 표시는 뺀다. 코드의 백틱은 그대로 둔다
    s = re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', r'\1 (\2)', s)
    return re.sub(r'\*\*(.+?)\*\*', r'\1', s)


def blocks(src):
    """줄을 블록으로 나눈다: ('item', 들여쓰기, 번호 또는 None, 글) · ('line', 글) · ('quote', 글) · ('code', 글) · ('blank',)"""
    lines = src.replace('\r\n', '\n').split('\n')
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.strip().startswith('```'):
            body = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith('```'):
                body.append(lines[i])
                i += 1
            yield ('code', '\n'.join(body))
        elif not ln.strip():
            yield ('blank',)
        elif m := ITEM.match(ln):
            yield ('item', len(m.group(1).expandtabs(4)), m.group(3), m.group(4))
        elif ln.lstrip().startswith('>'):
            yield ('quote', ln.lstrip()[1:].lstrip())
        else:
            yield ('line', ln.strip())
        i += 1


def render(src):
    h, t = [], []
    stack = []        # 열린 목록: [들여쓰기, 'ul'|'ol']
    para = []         # 모으는 중인 문단 줄
    gap = False       # 앞 블록 뒤에 빈 줄이 있었는지
    started = False

    def close_lists(to_indent=-1):
        while stack and stack[-1][0] > to_indent:
            h.append(f'</li></{stack.pop()[1]}>')

    def flush_para():
        if para:
            h.append('<p>' + '<br>'.join(inline_html(x) for x in para) + '</p>')
            para.clear()

    def open_block():
        # 문단 사이 빈 줄은 빈 문단 하나로 둔다. Slack 입력창은 <p> 사이를 띄우지 않고 붙인다
        nonlocal gap, started
        if gap and started:
            h.append('<p><br></p>')
            t.append('')
        gap = False
        started = True

    for b in blocks(src):
        kind = b[0]
        if kind == 'blank':
            flush_para()
            close_lists()
            gap = True
            continue
        if kind == 'item':
            _, ind, num, text = b
            flush_para()
            tag = 'ol' if num else 'ul'
            if not stack:
                open_block()
            close_lists(ind)
            if stack and stack[-1][0] == ind and stack[-1][1] != tag:
                # 번호 목록 바로 뒤 글머리표(또는 그 반대)는 Slack이 앞 항목 끝에 붙여 버린다(11/5 확인).
                # 빈 문단 하나를 끼워 두 목록을 떼어 놓는다
                h.append(f'</li></{stack.pop()[1]}>')
                if not stack:
                    h.append('<p><br></p>')
                    t.append('')
            if stack and stack[-1][0] == ind:
                h.append('</li><li>')
            else:
                start = f' start="{num}"' if num and num != '1' else ''
                h.append(f'<{tag}{start}><li>')
                stack.append([ind, tag])
            h.append(inline_html(text))
            depth = len(stack) - 1
            t.append('    ' * depth + (f'{num}. ' if num else '• ') + inline_text(text))
            continue
        close_lists()
        if kind == 'line':
            if not para:
                open_block()
            para.append(b[1])
            t.append(inline_text(b[1]))
        elif kind == 'quote':
            flush_para()
            open_block()
            h.append(f'<blockquote>{inline_html(b[1])}</blockquote>')
            t.append('> ' + inline_text(b[1]))
        elif kind == 'code':
            flush_para()
            open_block()
            h.append(f'<pre>{html.escape(b[1], quote=False)}</pre>')
            t.append('```\n' + b[1] + '\n```')
    flush_para()
    close_lists()
    body = ''.join(h)
    return f'<html><head><meta charset="utf-8"></head><body>{body}</body></html>', '\n'.join(t).strip('\n') + '\n'


def discord_text(src):
    # Discord 입력창은 붙여 넣은 마크다운을 기호째 보여 준다(10-23 사용자 확인: 「### 05.」가 제목이 되지 않음).
    # 그래서 기호 없이도 읽히게 바꾼다. 제목은 맨 첫 줄이면 글자만, 그 뒤는 📌 머리 줄로 두고 목록 등은 Slack 일반 텍스트와 같게 만든다
    out, fence = [], False
    for ln in src.replace('\r\n', '\n').split('\n'):
        if ln.strip().startswith('```'):
            fence = not fence
        elif not fence and (m := HEADING.match(ln)):
            ln = ('📌 ' if any(x.strip() for x in out) else '') + m.group(1)
        out.append(ln)
    return render('\n'.join(out))[1]


JXA_SET = r'''
ObjC.import("AppKit");
function run(argv) {
  const html = $.NSString.stringWithContentsOfFileEncodingError(argv[0], 4, null);
  const text = $.NSString.stringWithContentsOfFileEncodingError(argv[1], 4, null);
  const pb = $.NSPasteboard.generalPasteboard;
  pb.clearContents;
  const a = pb.setStringForType(html, $.NSPasteboardTypeHTML);
  const b = pb.setStringForType(text, $.NSPasteboardTypeString);
  return (a && b) ? "ok" : "fail";
}
'''
JXA_READ = r'''
ObjC.import("AppKit");
function run() {
  const pb = $.NSPasteboard.generalPasteboard;
  const types = pb.types.js.map(t => t.js);
  const h = pb.stringForType($.NSPasteboardTypeHTML);
  const s = pb.stringForType($.NSPasteboardTypeString);
  return JSON.stringify({types: types, html: h.isNil() ? 0 : h.length, text: s.isNil() ? 0 : s.length});
}
'''


def copy(html_doc, text):
    with tempfile.TemporaryDirectory() as d:
        hp, tp = os.path.join(d, 'c.html'), os.path.join(d, 'c.txt')
        open(hp, 'w', encoding='utf-8').write(html_doc)
        open(tp, 'w', encoding='utf-8').write(text)
        r = subprocess.run(['osascript', '-l', 'JavaScript', '-e', JXA_SET, hp, tp], capture_output=True, text=True)
    if r.stdout.strip() != 'ok':
        sys.exit(f'클립보드에 넣지 못함: {r.stdout.strip()} {r.stderr.strip()}')
    # 넣은 뒤 다시 읽어 두 형식이 다 있는지 본다(길이는 NSString 기준 UTF-16 단위)
    r = subprocess.run(['osascript', '-l', 'JavaScript', '-e', JXA_READ], capture_output=True, text=True)
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser(description='마크다운 초안 → Slack 붙여 넣기용 클립보드(HTML + 일반 텍스트)')
    ap.add_argument('file', help='초안 파일, - 이면 표준 입력')
    ap.add_argument('--no-copy', action='store_true', help='클립보드를 바꾸지 않는다')
    ap.add_argument('--html-out', help='만든 HTML을 이 파일에도 저장')
    ap.add_argument('--discord', action='store_true', help='Discord용: 기호 없이도 읽히는 일반 텍스트로만 넣는다(제목 → 📌 머리 줄, - → •)')
    ap.add_argument('--markdown', action='store_true', help='마크다운 원문을 그대로 일반 텍스트로만 넣는다(HTML 없음)')
    a = ap.parse_args()
    src = sys.stdin.read() if a.file == '-' else open(a.file, encoding='utf-8').read()
    if a.discord or a.markdown:
        # Discord 메시지 한 개는 기본 2,000자, Nitro 4,000자까지다(Discord 도움말). 넘으면 빈 줄 기준으로 나눠 여러 번 보낸다
        text = discord_text(src) if a.discord else src.strip('\n') + '\n'
        if a.discord:
            print(text, end='')
            print('---')
        print(f'글자 수: {len(text)}' + (' — 2,000자를 넘는다. 빈 줄 기준으로 나눠 여러 메시지로 보낸다' if len(text) > 2000 else ''))
        # Discord는 보낸 뒤 「05. 제목」 줄을 번호 목록(5.)으로 바꾸고, 바로 아래 「- 」 항목까지 6, 7…로 이어 붙였다(10-23 화면 확인)
        nums = [ln for ln in text.split('\n') if re.match(r'^\s*\d+[.)]\s', ln)]
        if nums:
            print(f'주의: 숫자와 점으로 시작하는 줄 {len(nums)}개 — Discord에서 번호 목록이 되고 아래 「- 」 항목까지 번호로 이어진다. 번호 목록이 아니면 「사례 05.」처럼 앞에 글자를 둔다')
        if not a.no_copy:
            subprocess.run(['pbcopy'], input=text.encode('utf-8'), env={**os.environ, 'LC_ALL': 'en_US.UTF-8'}, check=True)
            r = subprocess.run(['osascript', '-l', 'JavaScript', '-e', JXA_READ], capture_output=True, text=True)
            print('클립보드:', r.stdout.strip())
        return
    html_doc, text = render(src)
    if a.html_out:
        open(a.html_out, 'w', encoding='utf-8').write(html_doc)
    print(text, end='')
    print('---')
    # @이름은 붙여 넣으면 멘션으로 바뀐다. @here·@channel은 나와의 DM에서 사라졌다(10-23 확인, 채널은 미확인)
    group = sorted(set(re.findall(r'(?<![\w.])@(?:here|channel|everyone)\b', src)))
    if group:
        print('주의:', ' '.join(group), '— 붙여 넣으면 사라질 수 있다. 초안에서 빼고 Slack에서 직접 친다')
    if '**' in src:
        print('주의: 굵게(**)가 있다. 한국어 글에서는 쓰지 않는 것이 기본이다')
    if a.no_copy:
        print('클립보드: 바꾸지 않음(--no-copy)')
    else:
        print('클립보드:', copy(html_doc, text))


if __name__ == '__main__':
    main()
