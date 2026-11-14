#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Post-build inspection of a .docx.

Formatting bugs are quiet. A document with a dead TOC, a hand-typed "1.1" in
front of an auto-numbered heading, or Chinese text on a latin-only font opens
without complaint and looks plausible in a thumbnail -- the user finds out in
front of whoever they sent it to.

Findings are graded, because a checker that cries wolf gets ignored:

  ERROR    provably wrong; will look broken to the reader
  WARNING  probably wrong, but a human could have meant it
  NOTE     informational, no action implied

Exit code is 1 if any ERROR was found, else 0.

    python3 check.py out.docx [--strict] [--quiet]

--strict also fails on warnings.
"""

import argparse
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# 依赖预检：缺 python-docx 时给出可直接执行的命令，而不是一句 ImportError。
# 设 AF_AUTO_INSTALL=1 可让它自己装上。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.require import preflight       # noqa: E402
preflight()

from docx import Document                        # noqa: E402
from docx.shared import Emu                      # noqa: E402
from docx.oxml.ns import qn                      # noqa: E402

from engine.analyze import StyleResolver         # noqa: E402
from engine.punctuation import count_issues as count_punct_issues   # noqa: E402

CJK = re.compile(r'[㐀-鿿豈-﫿぀-ヿ]')
# A heading that already carries its own number, e.g. "1.2 建设目标" / "第3章 实施"
MANUAL_HEADING_NUM = re.compile(r'^\s*(?:\d+(?:[.、]\d+)*[.、]?\s+|第[0-9一二三四五六七八九十]+[章节]\s*)')
MANUAL_LIST_MARK = re.compile(r'^\s*(?:[（(]\s*\d+\s*[）)]|\d+\s*[）)]|[①-⑳]|[-*•·]\s)')


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, code, msg, where=None):
        self.items.append((level, code, msg, where))

    def error(self, *a, **k):
        self.add('ERROR', *a, **k)

    def warn(self, *a, **k):
        self.add('WARNING', *a, **k)

    def note(self, *a, **k):
        self.add('NOTE', *a, **k)

    def counts(self):
        return Counter(i[0] for i in self.items)

    def render(self, quiet=False):
        order = {'ERROR': 0, 'WARNING': 1, 'NOTE': 2}
        out = []
        for level, code, msg, where in sorted(self.items, key=lambda i: order[i[0]]):
            if quiet and level == 'NOTE':
                continue
            loc = f'  [{where}]' if where else ''
            out.append(f'{level:<8} {code:<22} {msg}{loc}')
        c = self.counts()
        out.append('')
        out.append(f'{c["ERROR"]} error(s), {c["WARNING"]} warning(s), {c["NOTE"]} note(s)')
        return '\n'.join(out)


def _text_of(p):
    return ''.join(n.text or '' for n in p._p.iter(qn('w:t')))


def _short(s, n=40):
    s = (s or '').strip().replace('\n', ' ')
    return s[:n] + ('…' if len(s) > n else '')


def check(path, rep):
    doc = Document(path)
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        raw = {n: z.read(n).decode('utf-8', 'replace')
               for n in names if n.endswith('.xml')}
    body_xml = raw.get('word/document.xml', '')

    # ---------------------------------------------------------------- fonts
    # Resolve fonts through the full cascade (direct -> style chain ->
    # docDefaults). Reading only run-level w:rFonts would flag every correctly
    # style-driven document, which is exactly the shape this engine produces.
    resolver = StyleResolver(doc)
    fonts_seen = Counter()
    missing_eastasia = 0
    first_bad = None
    for p in doc.paragraphs:
        text = _text_of(p)
        if not CJK.search(text):
            eff = resolver.effective(p)
            if eff['latin_font']:
                fonts_seen[eff['latin_font']] += max(1, eff['len'])
            continue
        eff = resolver.effective(p)
        if eff['latin_font']:
            fonts_seen[eff['latin_font']] += max(1, eff['len'])
        if eff['cjk_font']:
            fonts_seen[eff['cjk_font']] += max(1, eff['len'])
        else:
            # Nothing anywhere in the cascade names an east-asian font, so Word
            # falls back to the theme font -- almost never the intended one.
            missing_eastasia += 1
            first_bad = first_bad or _short(text)
    if missing_eastasia:
        rep.error('cjk-font-missing',
                  f'{missing_eastasia} paragraph(s) contain Chinese text but no '
                  f'w:eastAsia font is set anywhere in their style cascade; Word '
                  f'will substitute the theme font',
                  first_bad)
    if fonts_seen:
        rep.note('fonts-used', ', '.join(f'{k}({v})' for k, v in fonts_seen.most_common(6)))

    # ------------------------------------------------------------- headings
    levels_seen = []
    for p in doc.paragraphs:
        name = (p.style.name or '')
        m = re.match(r'^Heading (\d)$', name)
        if not m:
            continue
        lvl = int(m.group(1))
        levels_seen.append(lvl)
        txt = _text_of(p)
        has_numpr = p._p.find(qn('w:pPr')) is not None and \
            p._p.find(qn('w:pPr')).find(qn('w:numPr')) is not None
        style_numpr = p.style.element.find(qn('w:pPr')) is not None and \
            p.style.element.find(qn('w:pPr')).find(qn('w:numPr')) is not None
        if (has_numpr or style_numpr) and MANUAL_HEADING_NUM.match(txt):
            rep.error('double-numbered-heading',
                      'heading is auto-numbered but its text also starts with a '
                      'manual number -- it will render as "1 1 标题"',
                      _short(txt))
        if not txt.strip():
            rep.warn('empty-heading', f'empty Heading {lvl} paragraph')
    for a, b in zip(levels_seen, levels_seen[1:]):
        if b > a + 1:
            rep.warn('heading-level-skip',
                     f'heading level jumps {a} -> {b}; the TOC will show a gap')
            break
    if not levels_seen:
        rep.warn('no-headings', 'no Heading N paragraphs; a TOC field would come out empty')

    # ---------------------------------------------------------------- lists
    for p in doc.paragraphs:
        pPr = p._p.find(qn('w:pPr'))
        if pPr is None or pPr.find(qn('w:numPr')) is None:
            continue
        if MANUAL_LIST_MARK.match(_text_of(p)):
            rep.error('double-numbered-list',
                      'list item is auto-numbered but its text also starts with a '
                      'literal marker',
                      _short(_text_of(p)))

    # -------------------------------------------------------------- numbering
    if 'word/numbering.xml' not in names and re.search(r'<w:numPr>', body_xml):
        rep.error('numbering-part-missing',
                  'paragraphs reference numbering but word/numbering.xml is absent')

    # -------------------------------------------------------------- captions
    caption_paras = [p for p in doc.paragraphs
                     if re.match(r'^\s*(表|图|Table|Figure)\s', _text_of(p))]
    for p in caption_paras:
        has_field = any(t.text and ('SEQ' in t.text or 'STYLEREF' in t.text)
                        for t in p._p.iter(qn('w:instrText')))
        if not has_field:
            rep.warn('hardcoded-caption-number',
                     'caption number looks hand-written (no SEQ field); it will not '
                     'renumber when content moves',
                     _short(_text_of(p)))
    if caption_paras:
        rep.note('captions', f'{len(caption_paras)} caption paragraph(s)')

    # ------------------------------------------------------------------- TOC
    toc_fields = re.findall(r'TOC\s+\\o', body_xml)
    toc_entries = len(re.findall(r'<w:pStyle w:val="TOC\d"', body_xml))
    if toc_fields and toc_entries == 0:
        rep.note('toc-not-built',
                 'TOC field present but not yet expanded -- correct for a freshly '
                 'generated file; the reader presses Ctrl+A then F9 (or run '
                 'update_fields.py for a read-only deliverable)')
    if not toc_fields and toc_entries:
        rep.warn('toc-static',
                 f'{toc_entries} TOC paragraphs but no TOC field -- the table of '
                 f'contents is dead text and will go stale')

    # --------------------------------------------------------------- fields
    broken = re.findall(r'Error!\s*Reference source not found', body_xml)
    if broken:
        rep.error('broken-reference',
                  f'{len(broken)} cross-reference(s) point at a bookmark that does '
                  f'not exist')

    # --------------------------------------------------------------- tables
    # Each table must be measured against ITS OWN section: a 25cm table is an
    # overflow on a portrait page and perfectly fine on a rotated one, so
    # checking everything against section 0 reports the landscape tables this
    # engine deliberately creates. Walk the body in order to map tables to
    # sections -- a section ends at the paragraph whose pPr carries a sectPr,
    # and the final section is described by the body-level sectPr.
    section_widths = [Emu(s.page_width - s.left_margin - s.right_margin).cm
                      for s in doc.sections]
    tbl_section = {}
    si = 0
    ti = 0
    for child in doc.element.body:
        if child.tag == qn('w:tbl'):
            tbl_section[ti] = min(si, len(section_widths) - 1)
            ti += 1
        elif child.tag == qn('w:p'):
            pPr = child.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
                si += 1

    for ti, table in enumerate(doc.tables):
        grid = table._tbl.find(qn('w:tblGrid'))
        if grid is None:
            continue
        total = sum(int(col.get(qn('w:w')))
                    for col in grid.findall(qn('w:gridCol'))
                    if col.get(qn('w:w')))
        if not total:
            continue
        avail_cm = section_widths[tbl_section.get(ti, 0)]
        width_cm = total / 566.929
        if width_cm > avail_cm * 1.02:
            rep.error('table-overflows',
                      f'table {ti + 1} is wider than the text area of its section '
                      f'({width_cm:.1f}cm vs {avail_cm:.1f}cm) -- it will spill '
                      f'into the margin')

    for ti, table in enumerate(doc.tables):
        if not table.rows:
            continue
        trPr = table.rows[0]._tr.find(qn('w:trPr'))
        if trPr is None or trPr.find(qn('w:tblHeader')) is None:
            if len(table.rows) > 12:
                rep.warn('header-not-repeated',
                         f'table {ti + 1} has {len(table.rows)} rows but its header '
                         f'row is not set to repeat across pages')

    # --------------------------------------------------------------- images
    # 用最宽的一节做上限：横向页上的宽图不该被误报。
    widest_cm = max(section_widths) if section_widths else 17.0
    max_emu = int(widest_cm * 360000)
    oversize = 0
    off_center = 0
    for p in doc.paragraphs:
        if next(p._p.iter(qn('w:drawing')), None) is None:
            continue
        for ext in p._p.iter(qn('wp:extent')):
            try:
                if int(ext.get('cx')) > max_emu * 1.02:
                    oversize += 1
            except (TypeError, ValueError):
                pass
        # 只含图片的段落才判居中；图文混排段落左对齐是正常的
        if not _text_of(p).strip():
            eff = resolver.effective(p)
            if (eff['align'] or 'left') != 'center':
                off_center += 1
    if oversize:
        rep.error('image-too-wide',
                  f'{oversize} 张图片宽于版心（{widest_cm:.1f}cm），会压到页边距外')
    if off_center:
        rep.warn('image-not-centered',
                 f'{off_center} 个只含图片的段落没有居中；若它还继承着正文的首行缩进，'
                 f'图片会整体偏右')

    # ----------------------------------------------------------- 中文标点
    punct = Counter()
    sample = None
    for p in doc.paragraphs:
        t = _text_of(p)
        if not t.strip() or (p.style.name or '') == 'AF Code':
            continue
        issues = count_punct_issues(t)
        if any(issues.values()):
            sample = sample or _short(t, 34)
        punct.update(issues)
    if punct['straight_quotes']:
        rep.warn('straight-quotes',
                 f'{punct["straight_quotes"]} 处中文语境里用了英文直引号 " "，'
                 f'应为 “ ”', sample)
    if punct['ascii_ellipsis']:
        rep.warn('ascii-ellipsis',
                 f'{punct["ascii_ellipsis"]} 处用了三个点而不是中文省略号 ……')
    if punct['ascii_dash']:
        rep.warn('ascii-dash',
                 f'{punct["ascii_dash"]} 处用了减号而不是中文破折号 ——')
    if punct['halfwidth_punct']:
        rep.note('halfwidth-punct',
                 f'{punct["halfwidth_punct"]} 处汉字后面跟着半角标点；如需全角化，'
                 f'用 --set punctuation.fullwidth=true')

    # ------------------------------------------------------- direct override
    # Body paragraphs that re-declare what their style already says are exactly
    # what makes a document impossible to restyle later.
    overridden = 0
    for p in doc.paragraphs:
        if (p.style.name or '').startswith('Heading'):
            continue
        pPr = p._p.find(qn('w:pPr'))
        if pPr is None:
            continue
        if pPr.find(qn('w:spacing')) is not None and pPr.find(qn('w:jc')) is not None:
            overridden += 1
    if overridden > max(10, len(doc.paragraphs) // 3):
        rep.warn('heavy-direct-formatting',
                 f'{overridden} paragraphs carry direct spacing+alignment on top of '
                 f'their style; restyling from the Styles pane will not fully work')

    # ------------------------------------------------------------ whitespace
    # Only count blank runs in the body. Cover pages legitimately use stacks of
    # empty paragraphs for vertical placement, and flagging those every single
    # time is how a checker teaches people to ignore it.
    run_blank = 0
    worst = 0
    seen_heading = False
    for p in doc.paragraphs:
        if re.match(r'^Heading \d$', p.style.name or ''):
            seen_heading = True
        if not seen_heading:
            continue
        if _text_of(p).strip():
            run_blank = 0
        else:
            run_blank += 1
            worst = max(worst, run_blank)
    if worst >= 4:
        rep.warn('blank-paragraph-run',
                 f'{worst} consecutive empty paragraphs -- usually leftover manual '
                 f'spacing; use space_before/after or a page break instead')

    # --------------------------------------------------------------- summary
    rep.note('structure',
             f'{len(doc.paragraphs)} paragraphs, {len(doc.tables)} tables, '
             f'{len(doc.sections)} sections, '
             f'{len(doc.inline_shapes)} inline images')
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('docx')
    ap.add_argument('--strict', action='store_true', help='fail on warnings too')
    ap.add_argument('--quiet', action='store_true', help='hide NOTE items')
    args = ap.parse_args()

    rep = Report()
    check(args.docx, rep)
    print(rep.render(quiet=args.quiet))
    c = rep.counts()
    if c['ERROR'] or (args.strict and c['WARNING']):
        sys.exit(1)


if __name__ == '__main__':
    main()
