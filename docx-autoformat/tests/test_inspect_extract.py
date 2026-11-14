#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从参考文档反推格式：该抽的抽到没有，不该抄的没抄。

这些项以前要么**抽错**、要么**根本没抽**：

* 表格框线只读 `tblPr/tblBorders`。真实文档的表几乎都套样式（`Table Grid`），
  框线定义在 styles.xml 里 —— 一张标准全框线表被反推成「无框线」，照着排出来
  就是没有线的表。和「只读 `w:eastAsia` 不读 `eastAsiaTheme`」是同一类错：
  只看直接格式，不看样式链。
* 列表的编号形态和无序符号**完全没抽**，参考文档写「（1）」还是「1）」，
  一律套风格包默认 —— 而这恰恰是各家规范差别最大的地方之一。
* 页眉、页码格式、目录层级只有两个布尔值。参考文档页码在右下角用罗马数字，
  反推出来照样是「底部居中阿拉伯数字」。
* 样本不足或写法不统一时，只写一行 note 就照抄多数派。「从两个样本推出来的
  规范」比没有规范更危险：它长得像规范，没人会去质疑。
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import docx                                                    # noqa: E402
from docx.shared import Pt                                     # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH                  # noqa: E402
from docx.enum.section import WD_SECTION                       # noqa: E402
from docx.oxml import OxmlElement                              # noqa: E402
from docx.oxml.ns import qn                                    # noqa: E402

INSPECT = ROOT / 'scripts' / 'inspect_docx.py'
ok = fail = 0


def check(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def derive(path, tmp):
    out = tmp / (path.stem + '.json')
    r = subprocess.run([sys.executable, str(INSPECT), str(path), '-o', str(out)],
                       capture_output=True, text=True, timeout=300)
    spec = json.loads(out.read_text(encoding='utf-8')) if out.exists() else {}
    return spec, r.stdout + r.stderr


def body(d, n=4):
    d.add_paragraph('正文内容若干，说明本节的建设思路与技术取舍。' * n)


def main():
    tmp = Path(tempfile.mkdtemp())

    # --- 1. 表格框线：套样式的也要认 ---------------------------------------
    for style, want, label in (('Table Grid', 'grid', '套 Table Grid'),
                               (None, 'none', '无框线')):
        d = docx.Document()
        for i in range(3):
            d.add_paragraph(f'{i + 1} 标题', style='Heading 1')
            body(d)
            t = d.add_table(rows=2, cols=3)
            if style:
                t.style = style
            for j, h in enumerate('abc'):
                t.rows[0].cells[j].text = h
        f = tmp / f'tbl_{want}.docx'
        d.save(f)
        spec, _ = derive(f, tmp)
        check(f'表格框线：{label} → {want}',
              (spec.get('table') or {}).get('border') == want,
              (spec.get('table') or {}).get('border'))

    # --- 2. 列表：编号形态与无序符号 ---------------------------------------
    d = docx.Document()
    for i in (1, 2, 3):
        d.add_paragraph(f'{i} 概述', style='Heading 1')
        body(d)
        for k in (1, 2, 3):
            d.add_paragraph(f'（{k}）这一条说明具体要求，需在开放环境下保持稳定。')
        body(d)
        for x in ('触觉反馈闭环', '视觉伺服跟踪', '动态避障'):
            d.add_paragraph(f'■ {x}，并保证连续作业八小时。')
    f = tmp / 'lists.docx'
    d.save(f)
    spec, _ = derive(f, tmp)
    lst = spec.get('list') or {}
    check('抽到了有序列表形态',
          [x['text'] for x in lst.get('levels') or []][:1] == ['（%1）'],
          [x.get('text') for x in lst.get('levels') or []])
    check('抽到了无序符号',
          [x['text'] for x in lst.get('bullet_levels') or []][:1] == ['■'],
          [x.get('text') for x in lst.get('bullet_levels') or []])
    check('编号模板用 %N 不是 %L',
          all('%L' not in (x.get('text') or '')
              for x in (lst.get('levels') or []) + (lst.get('bullet_levels') or [])),
          '写 %L 出来就是字面的「%L」四个字，Word 只认 %1~%9')

    # --- 3. 页眉 / 页码 / 目录 ---------------------------------------------
    d = docx.Document()

    def pgnum(sec, fmt):
        el = OxmlElement('w:pgNumType')
        el.set(qn('w:fmt'), fmt)
        el.set(qn('w:start'), '1')
        sec._sectPr.append(el)

    s0 = d.sections[0]
    pgnum(s0, 'upperRoman')
    d.add_paragraph('目  录')
    q = d.add_paragraph()
    r = q.add_run()
    fld = OxmlElement('w:instrText')
    fld.text = ' TOC \\o "1-3" \\h \\z \\u '
    r._element.append(fld)

    s1 = d.add_section(WD_SECTION.NEW_PAGE)
    s1.footer.is_linked_to_previous = False
    fp = s1.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = fp.add_run()
    fr.font.size = Pt(10.5)
    ff = OxmlElement('w:instrText')
    ff.text = ' PAGE '
    fr._element.append(ff)
    pgnum(s1, 'decimal')

    s1.header.is_linked_to_previous = False
    hp = s1.header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hr = hp.add_run()
    hr.font.size = Pt(9)
    hf = OxmlElement('w:instrText')
    hf.text = ' STYLEREF 1 '            # 域，段落文字是空的
    hr._element.append(hf)
    pPr = hp._p.get_or_add_pPr()
    bdr = OxmlElement('w:pBdr')
    bot = OxmlElement('w:bottom')
    for k, v in (('w:val', 'single'), ('w:sz', '6'),
                 ('w:space', '1'), ('w:color', 'auto')):
        bot.set(qn(k), v)
    bdr.append(bot)
    pPr.append(bdr)

    for i in (1, 2, 3):
        d.add_paragraph(f'{i} 概述', style='Heading 1')
        body(d)
    f = tmp / 'hdr.docx'
    d.save(f)
    spec, _ = derive(f, tmp)

    toc = spec.get('toc') or {}
    check('目录层级范围来自 TOC 域', toc.get('levels') == 3, toc)
    pn = spec.get('page_number') or {}
    check('页码字号取正文节的', pn.get('size_pt') == 10.5, pn)
    check('认出了前置部分用罗马数字',
          pn.get('front_matter_format') == 'upperRoman', pn)
    hd = spec.get('header') or {}
    check('STYLEREF 页眉认得出来（段落文字是空的）', hd.get('enabled'), hd)
    check('抽到了页眉下框线', hd.get('bottom_border') is True, hd)
    check('抽到了页眉字号', hd.get('size_pt') == 9.0, hd)
    check('**不抄**页眉的固定文字', hd.get('text') in (None, ''), hd.get('text'))

    # --- 4. 采样门槛：样本不够就不抄 ---------------------------------------
    d = docx.Document()
    for i in (1, 2, 3):                    # 一级：3 个，一致
        p = d.add_paragraph(f'{i} 概述', style='Heading 1')
        for r in p.runs:
            r.font.size = Pt(16)
            r.bold = True
        body(d)
    p = d.add_paragraph('1.1 只有一个二级', style='Heading 2')   # 样本不足
    for r in p.runs:
        r.font.size = Pt(14)
    body(d)
    for k, (sz, bold) in enumerate([(13, True), (11, False),
                                    (15, True), (12, False)], 1):
        p = d.add_paragraph(f'1.1.{k} 三级', style='Heading 3')  # 写法各异
        for r in p.runs:
            r.font.size = Pt(sz)
            r.bold = bold
        body(d)
    f = tmp / 'shaky.docx'
    d.save(f)
    spec, log = derive(f, tmp)
    check('样本不足 / 不一致的级别被点名', '没有抄' in log,
          [x for x in log.splitlines() if '样本' in x][:1])
    lv = spec['heading']['levels']
    check('一级（样本足且一致）照常抄',
          lv[0].get('size_pt') == 16.0 and not lv[0].get('_unreliable'), lv[0])
    check('不可信的级别有标记',
          all(x.get('_unreliable') for x in lv[1:]) if len(lv) > 1 else True,
          [x.get('_unreliable') for x in lv])


    # --- 5. page_break_before 必须实测，不能写死 ---------------------------
    # 以前这里是无条件 True。参考文档若是连续排版（技术方案、说明书很多都是），
    # 反推出来的规范会凭空多出「每章另起一页」，页数直接涨一截，而且是静默的。
    from docx.enum.text import WD_BREAK
    for brk, want, label in ((False, False, '连续排版'), (True, True, '每章另起页')):
        d = docx.Document()
        for i in (1, 2, 3):
            if brk and i > 1:
                d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
            q = d.add_paragraph(f'{i} 概述', style='Heading 1')
            for r in q.runs:
                r.font.size = Pt(16)
                r.bold = True
            body(d, 10)
        f = tmp / f'brk_{want}.docx'
        d.save(f)
        spec, _ = derive(f, tmp)
        check(f'一级另起页：{label} → {want}',
              spec['heading']['levels'][0].get('page_break_before') is want,
              spec['heading']['levels'][0].get('page_break_before'))

    # --- 6. 封面：只抄版式，不抄文字 ---------------------------------------
    d = docx.Document()
    for _ in range(4):
        d.add_paragraph('')
    for txt, sz in (('智慧城市建设项目', 22), ('技术方案', 18)):
        q = d.add_paragraph()
        r = q.add_run(txt)
        r.font.size = Pt(sz)
        r.bold = True
        q.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for _ in range(10):
        d.add_paragraph('')
    for txt in ('示例科技有限公司', '2026年8月'):
        q = d.add_paragraph()
        q.add_run(txt).font.size = Pt(14)
        q.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for _ in range(2):
        d.add_paragraph('')
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    for i in (1, 2, 3):
        q = d.add_paragraph(f'{i} 概述', style='Heading 1')
        for r in q.runs:
            r.font.size = Pt(16)
        body(d, 10)
    f = tmp / 'cover.docx'
    d.save(f)
    spec, _ = derive(f, tmp)
    cv = spec.get('cover') or {}
    check('封面上下留白都数对（带分页符的空段落不算）',
          (cv.get('top_blank_lines'), cv.get('mid_blank_lines'),
           cv.get('bottom_blank_lines')) == (4, 10, 2),
          (cv.get('top_blank_lines'), cv.get('mid_blank_lines'),
           cv.get('bottom_blank_lines')))
    check('封面标题字号', (cv.get('title') or {}).get('size_pt') == 22.0, cv.get('title'))
    check('封面副标题字号', (cv.get('subtitle') or {}).get('size_pt') == 18.0,
          cv.get('subtitle'))
    check('封面落款字号', (cv.get('meta') or {}).get('size_pt') == 14.0, cv.get('meta'))
    check('**不抄**封面上的文字',
          not any(isinstance(v, str) and ('科技' in v or '智慧' in v)
                  for v in json.dumps(cv, ensure_ascii=False).split('"')),
          cv)

    # --- 7. 表格：居中 / 表头加粗 / 表宽 / 重复表头 -------------------------
    from docx.enum.table import WD_TABLE_ALIGNMENT
    d = docx.Document()
    for i in (1, 2, 3):
        d.add_paragraph(f'{i} 概述', style='Heading 1')
        body(d)
        tb = d.add_table(rows=3, cols=3)
        tb.style = 'Table Grid'
        tb.alignment = WD_TABLE_ALIGNMENT.CENTER
        w = tb._tbl.tblPr.find(qn('w:tblW'))     # 改已有的，别追加（maxOccurs=1）
        w.set(qn('w:type'), 'pct')
        w.set(qn('w:w'), '5000')
        tb.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
        for ri, row in enumerate(tb.rows):
            for c in row.cells:
                c.text = ''
                r = c.paragraphs[0].add_run('表头' if ri == 0 else '数据')
                r.font.size = Pt(10.5)
                r.bold = (ri == 0)
                c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                va = OxmlElement('w:vAlign')
                va.set(qn('w:val'), 'center')
                c._tc.get_or_add_tcPr().append(va)
            row._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit'))
    f = tmp / 'tblfull.docx'
    d.save(f)
    spec, _ = derive(f, tmp)
    tc = spec.get('table') or {}
    for key, want in (('align', 'center'), ('width_pct', 100),
                      ('repeat_header', True), ('cant_split', True),
                      ('valign', 'center')):
        check(f'表格 {key}', tc.get(key) == want, f'{key}={tc.get(key)}')
    check('表头加粗', (tc.get('header') or {}).get('bold') is True, tc.get('header'))
    check('单元格内容居中', (tc.get('text') or {}).get('align') == 'center',
          tc.get('text'))

    # --- 8. 目录标题、句尾标点习惯、全角半角 -------------------------------
    d = docx.Document()
    q = d.add_paragraph()
    r = q.add_run('目  录')
    r.font.size = Pt(16)
    r.bold = True
    q.alignment = WD_ALIGN_PARAGRAPH.CENTER
    z = d.add_paragraph()
    zr = z.add_run()
    zf = OxmlElement('w:instrText')
    zf.text = ' TOC \\o "1-3" \\h '
    zr._element.append(zf)
    for i in (1, 2, 3):
        h = d.add_paragraph(f'{i} 概述', style='Heading 1')   # 标题不带句号
        for x in h.runs:
            x.font.size = Pt(16)
        d.add_paragraph('本节说明建设内容（含三个环节），并给出取舍；结论见下。' * 3)
        for k in (1, 2, 3):
            d.add_paragraph(f'（{k}）这一条说明具体要求，需在开放环境下保持稳定。')
    f = tmp / 'punct.docx'
    d.save(f)
    spec, _ = derive(f, tmp)
    check('目录标题抽到了', (spec.get('toc') or {}).get('title') == '目  录',
          (spec.get('toc') or {}).get('title'))
    check('目录标题样式抽到了',
          ((spec.get('toc') or {}).get('title_style') or {}).get('size_pt') == 16.0,
          (spec.get('toc') or {}).get('title_style'))
    check('标题不带句尾标点',
          spec['heading'].get('no_trailing_punctuation') is True,
          spec['heading'].get('no_trailing_punctuation'))
    check('列表项句尾是句号',
          (spec.get('list') or {}).get('bullet_end_punct') == '。',
          (spec.get('list') or {}).get('bullet_end_punct'))
    check('认出用的是全角标点',
          (spec.get('punctuation') or {}).get('fullwidth') is True,
          spec.get('punctuation'))

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
