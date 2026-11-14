#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把校对意见写进文档 —— 默认作为批注，而不是直接改字。

    python3 proofread.py 文档.docx 意见.json -o 带批注.docx
    python3 proofread.py 文档.docx 意见.json -o 已修改.docx --apply
    python3 proofread.py 文档.docx --extract > 全文.txt

为什么默认是批注而不是直接替换：

改格式和改文字是两件不同性质的事。格式错了肉眼能看见，自动改没有风险；
**文字改错了看不出来**，尤其在标书、公文这类文档里 —— 「甲供材」「标包」
「费率」「回标」这些词，任何通用校对规则都会判成错别字，改完当事人还不
知道。等到对方指出来，已经晚了。

所以流程是：Claude 通读全文 → 列出可疑处和建议 → **写成批注** → 用户在
Word 里逐条看，接受的就改、不接受的就删掉批注。这也正好是所有人审稿时
本来的工作方式。

确实有把握的（比如同一个错别字全文出现三十次）再用 `--apply` 批量改。

意见 JSON 的格式：

    [
      {"find": "帐号", "suggest": "账号",
       "reason": "规范用字为「账」", "kind": "typo"},
      {"find": "本方案将被我们所实施", "suggest": "我们将实施本方案",
       "reason": "被动句冗余，改为主动更简洁", "kind": "style",
       "occurrence": 1}
    ]

  find        要定位的原文，必须逐字一致
  suggest     建议改成什么；--apply 时用它替换
  reason      写进批注的说明
  kind        typo / style / term / number，只用于分类统计
  occurrence  只处理第 N 次出现（从 1 开始）；不写则处理全部
"""

import argparse
import json
import sys
import zipfile
from collections import Counter
from pathlib import Path

# 依赖预检：缺 python-docx 时给出可直接执行的命令，而不是一句 ImportError。
# 设 AF_AUTO_INSTALL=1 可让它自己装上。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.require import preflight       # noqa: E402
preflight()

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NS = f'xmlns:w="{W}"'
COMMENTS_CT = ('application/vnd.openxmlformats-officedocument.'
               'wordprocessingml.comments+xml')
COMMENTS_REL = ('http://schemas.openxmlformats.org/officeDocument/2006/'
                'relationships/comments')


# --------------------------------------------------------------------------
# 在段落里定位文本
# --------------------------------------------------------------------------

def paragraph_runs(p):
    """段落里的 run 及其可见文本。跳过 w:del —— 那是已删除的内容。"""
    out = []
    for r in p._p.iter(qn('w:r')):
        parent = r.getparent()
        if parent is not None and parent.tag == qn('w:del'):
            continue
        text = ''.join(t.text or '' for t in r.iter(qn('w:t')))
        out.append((r, text))
    return out


def locate(p, needle):
    """找出 needle 在段落里的每一处，返回涉及的 run 下标区间 [(i, j), …]。

    区间按 run 取整而不是按字符 —— 精确到字符就得拆 run，而拆 run 会丢掉
    行内格式。批注范围大一格无所谓，用户照样看得见；格式丢了就麻烦了。"""
    runs = paragraph_runs(p)
    if not runs:
        return []
    joined = ''.join(t for _, t in runs)
    # run i 覆盖 joined 的 [starts[i], starts[i]+len)
    starts, pos = [], 0
    for _, t in runs:
        starts.append(pos)
        pos += len(t)

    spans, at = [], 0
    while True:
        k = joined.find(needle, at)
        if k < 0:
            break
        end = k + len(needle)
        i = max(x for x in range(len(runs)) if starts[x] <= k)
        j = i
        while j < len(runs) - 1 and starts[j] + len(runs[j][1]) < end:
            j += 1
        spans.append((i, j))
        at = end
    return spans


# --------------------------------------------------------------------------
# 批注
# --------------------------------------------------------------------------

def anchor_comment(p, span, cid):
    runs = paragraph_runs(p)
    i, j = span
    start = OxmlElement('w:commentRangeStart')
    start.set(qn('w:id'), str(cid))
    end = OxmlElement('w:commentRangeEnd')
    end.set(qn('w:id'), str(cid))
    ref = parse_xml(f'<w:r {NS}><w:rPr><w:rStyle w:val="CommentReference"/>'
                    f'</w:rPr><w:commentReference w:id="{cid}"/></w:r>')
    first, last = runs[i][0], runs[j][0]
    first.addprevious(start)
    last.addnext(ref)
    last.addnext(end)


def build_comments_xml(items):
    body = []
    for cid, author, initials, text in items:
        safe = (text.replace('&', '&amp;').replace('<', '&lt;')
                    .replace('>', '&gt;'))
        body.append(
            f'<w:comment w:id="{cid}" w:author="{author}" w:initials="{initials}" '
            f'w:date="2026-01-01T00:00:00Z">'
            f'<w:p><w:r><w:t xml:space="preserve">{safe}</w:t></w:r></w:p>'
            f'</w:comment>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:comments xmlns:w="{W}">{"".join(body)}</w:comments>')


def write_comments_part(path, xml):
    """comments.xml 需要同时登记关系和内容类型，python-docx 不建模这些部件。"""
    zin = zipfile.ZipFile(path)
    items = {n: zin.read(n) for n in zin.namelist()}
    zin.close()

    items['word/comments.xml'] = xml.encode('utf-8')

    rels = items['word/_rels/document.xml.rels'].decode('utf-8')
    if 'comments.xml' not in rels:
        items['word/_rels/document.xml.rels'] = rels.replace(
            '</Relationships>',
            f'<Relationship Id="rIdAFComments" Type="{COMMENTS_REL}" '
            f'Target="comments.xml"/></Relationships>').encode('utf-8')

    ct = items['[Content_Types].xml'].decode('utf-8')
    if 'comments+xml' not in ct:
        items['[Content_Types].xml'] = ct.replace(
            '</Types>',
            f'<Override PartName="/word/comments.xml" '
            f'ContentType="{COMMENTS_CT}"/></Types>').encode('utf-8')

    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in items.items():
            z.writestr(n, b)


# --------------------------------------------------------------------------
# 直接替换
# --------------------------------------------------------------------------

def apply_span(p, span, needle, replacement):
    """把 needle 换成 replacement。

    新文字整个放进区间的第一个 run，其余涉及的 run 里把对应片段删掉。
    第一个 run 的格式因此成为整段替换文字的格式 —— 如果原文里 needle 横跨
    两种格式（比如半个词是粗体），这一点会被拉平。这是有意的取舍：保留
    半个词的格式没有意义，而拆 run 会带来更难查的问题。"""
    runs = paragraph_runs(p)
    i, j = span
    joined = ''.join(t for _, t in runs[i:j + 1])
    k = joined.find(needle)
    if k < 0:
        return False
    new_joined = joined[:k] + replacement + joined[k + len(needle):]

    for idx in range(i, j + 1):
        r = runs[idx][0]
        ts = list(r.iter(qn('w:t')))
        if not ts:
            continue
        if idx == i:
            ts[0].text = new_joined
            ts[0].set(qn('xml:space'), 'preserve')
            for extra in ts[1:]:
                extra.text = ''
        else:
            for t in ts:
                t.text = ''
    return True


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

def all_paragraphs(doc):
    out = list(doc.paragraphs)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                out.extend(cell.paragraphs)
    return out


def run(doc_path, notes, out_path, apply=False, author='AI 校对', initials='AI'):
    doc = Document(doc_path)
    paras = all_paragraphs(doc)
    comments, cid = [], 1000
    stats = Counter()
    misses = []

    # 长的先匹配。否则短条目会抢在长条目前面命中并把它拆掉 —— 比如 "急待"
    # 会先把 "迫不急待" 变成 "迫不亟待"，成语那条就再也匹配不上了。
    notes = sorted(notes, key=lambda n: -len(n.get('find') or ''))

    for note in notes:
        needle = note.get('find')
        if not needle:
            continue
        want = note.get('occurrence')
        seen = 0
        hit = False
        for p in paras:
            for span in locate(p, needle):
                seen += 1
                if want and seen != want:
                    continue
                hit = True
                if apply:
                    if note.get('suggest') is None:
                        continue
                    if apply_span(p, span, needle, note['suggest']):
                        stats[note.get('kind', 'other')] += 1
                        stats['applied'] += 1
                else:
                    cid += 1
                    text = note.get('reason', '')
                    if note.get('suggest'):
                        text = f'建议改为：{note["suggest"]}\n{text}'.strip()
                    anchor_comment(p, span, cid)
                    comments.append((cid, author, initials, text))
                    stats[note.get('kind', 'other')] += 1
                    stats['comments'] += 1
                if want:
                    break
            if want and hit and seen >= want:
                break
        if not hit:
            misses.append(needle)

    # python-docx 模板自带的 <w:zoom/> 缺 w:percent，本身就不合 schema
    zoom = doc.settings.element.find(qn('w:zoom'))
    if zoom is not None and zoom.get(qn('w:percent')) is None:
        zoom.set(qn('w:percent'), '100')

    doc.save(out_path)
    if comments:
        write_comments_part(out_path, build_comments_xml(comments))
    return stats, misses


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('docx')
    ap.add_argument('notes', nargs='?', help='校对意见 JSON')
    ap.add_argument('-o', '--out')
    ap.add_argument('--apply', action='store_true',
                    help='直接替换文字，而不是写批注。确有把握时才用')
    ap.add_argument('--author', default='AI 校对')
    ap.add_argument('--extract', action='store_true',
                    help='导出全文纯文本，供通读校对')
    ap.add_argument('--auto-typo', action='store_true',
                    help='直接套用内置高置信度错别字表（typo_rules.json）。'
                         '表里只收「错的写法根本不成词」的条目，所以可以自动改；'
                         '其余一律走批注')
    args = ap.parse_args()

    if args.extract:
        doc = Document(args.docx)
        for p in all_paragraphs(doc):
            t = ''.join(x.text or '' for x in p._p.iter(qn('w:t')))
            if t.strip():
                print(t)
        return

    if args.auto_typo:
        if not args.out:
            ap.error('--auto-typo 需要 -o')
        rules = json.loads((Path(__file__).resolve().parent / 'typo_rules.json')
                           .read_text(encoding='utf-8'))['rules']
        if args.notes:
            rules += json.loads(Path(args.notes).read_text(encoding='utf-8'))
        stats, _misses = run(args.docx, rules, args.out, apply=True,
                             author=args.author)
        n = stats.get('applied', 0)
        print(f'已自动修正 {n} 处错别字 -> {args.out}')
        if n:
            print('  ' + ', '.join(f'{k}={v}' for k, v in sorted(stats.items())
                                   if k != 'applied'))
        else:
            print('  内置词表未命中任何内容')
        return

    if not args.notes or not args.out:
        ap.error('需要 notes 与 -o；或用 --extract 先导出全文；或用 --auto-typo')

    notes = json.loads(Path(args.notes).read_text(encoding='utf-8'))
    stats, misses = run(args.docx, notes, args.out, apply=args.apply,
                        author=args.author)

    mode = '已直接修改' if args.apply else '已写入批注'
    print(f'{mode} -> {args.out}')
    print('  ' + ', '.join(f'{k}={v}' for k, v in sorted(stats.items())))
    if misses:
        print(f'\n以下 {len(misses)} 条在文档里没找到原文，已跳过：', file=sys.stderr)
        for m in misses[:10]:
            print(f'  - {m[:50]}', file=sys.stderr)
        print('  （find 必须与文档里的文字逐字一致，包括标点和空格）',
              file=sys.stderr)


if __name__ == '__main__':
    main()
