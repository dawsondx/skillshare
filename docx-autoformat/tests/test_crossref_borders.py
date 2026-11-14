#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""四件不同来源、同一类性质的事：**输出看着对，其实不对。**

  1. 中文引号用了西文字体 —— “京办” 的引号变成 Times New Roman 里那对又小又扁的
     弯引号。字符本身没错，字体错了，只有肉眼能看出来。
  2. 表格外框线缺一块 —— 表级写着「全框线」，单元格上写死的 `nil` 压过了它。
  3. 手打的「见 2.4.4.1.3」在重排后指向别处 —— 文档打开一切正常。
  4. 「每项工作工作安排」这种重复词 —— 读过去才发现。

前两个能修，后两个只能报。四个都必须有断言守着，因为它们都不会让程序崩。
"""

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from docx import Document                                   # noqa: E402
from docx.oxml import OxmlElement                           # noqa: E402
from docx.oxml.ns import qn                                 # noqa: E402
from docx.shared import Pt                                  # noqa: E402

from engine.crossref import scan_repeats, scan_section_refs  # noqa: E402

results = []


def ok(name, got, want=True):
    good = got == want
    results.append(good)
    print(f'  {"ok  " if good else "FAIL"}  {name}')
    if not good:
        print(f'          期望 {want}\n          实际 {got}')


# --------------------------------------------------------------------------
# 纯逻辑：重复词 / 交叉引用
# --------------------------------------------------------------------------
def rep(s):
    # 返回 [(词, 置信度)]
    return [(w, k) for _i, w, _c, k in scan_repeats([(0, s)])]


# ---- 该报的 ----
ok('「工作工作」', rep('每项工作工作安排如表 1 所示。'), [('工作', 'maybe')])
ok('「报告报告」', rep('支持导入统计报告报告，以及在线编辑。'), [('报告', 'maybe')])
ok('中间隔了空格也要抓（光标插错位置最常见的形态）',
   rep('每项工作 工作安排如表 1 所示。'), [('工作', 'maybe')])
ok('四字以上长串重复 = 复制粘贴事故，高置信',
   rep('完成需求分析与设计需求分析与设计工作。'), [('需求分析与设计', 'high')])
ok('虚词叠用「的的」，高置信', rep('本次的的排查已完成。'), [('的', 'high')])
ok('「各部门各部门」要抓（三字，不是量词重叠）',
   rep('各部门各部门自行申报。'), [('各部门', 'maybe')])

# ---- 不该报的 ----
ok('「研究研究」是合法动词重叠', rep('这件事我们再研究研究。'), [])
ok('「核对核对」也是（白名单补过了）', rep('这批图斑再核对核对。'), [])
ok('「一个一个」是量词重叠', rep('把图斑一个一个核对过来。'), [])
ok('「一步一步」同理', rep('工作一步一步推进。'), [])
ok('单字动词 / 副词重叠（调调看、刚刚、常常）',
   rep('把参数调调看，他刚刚来过，常常这样。'), [])
ok('「上海海关」是词边界错觉', rep('上海海关的数据。'), [])
ok('「区区」是单字词', rep('区区小事不必挂怀。'), [])


heads = {'1', '1.1', '2', '2.1', '2.4.4.1.3'}
ok('引用存在的章节号 → 不报',
   scan_section_refs(heads, [(0, '详见 2.4.4.1.3 的说明。')]), [])
ok('引用不存在的章节号 → 报',
   [n for _i, n, _c in scan_section_refs(heads, [(0, '详见 9.8.7 的说明。')])],
   ['9.8.7'])
ok('「2026.10」是年月不是章节号，不报',
   scan_section_refs(heads, [(0, '计划见 2026.10 完成。')]), [])


# --------------------------------------------------------------------------
# 端到端：字体 hint、表格边框、过目清单
# --------------------------------------------------------------------------

def e2e():
    tmp = Path(tempfile.mkdtemp())
    src, out = tmp / 'in.docx', tmp / 'out.docx'
    d = Document()

    h = d.add_paragraph(style=d.styles['Heading 1'])
    h.add_run('第 1 章 概述').font.size = Pt(16)
    p = d.add_paragraph()
    p.add_run('与“京办”平台对接，每项工作工作安排见 9.9.9 所述。').font.size = Pt(12)

    tb = d.add_table(rows=2, cols=2)
    tb.cell(0, 0).text = '甲'
    tb.cell(0, 1).text = '乙'
    tb.cell(1, 0).text = '丙'
    tb.cell(1, 1).text = '丁'
    # 作者手工去掉了几条边 —— 表级写「全框线」也显不出来
    for cell, sides in ((tb.cell(0, 0), ('top', 'left')), (tb.cell(1, 1), ('right',))):
        tcPr = cell._tc.get_or_add_tcPr()
        b = OxmlElement('w:tcBorders')
        for s in sides:
            e = OxmlElement('w:' + s)
            e.set(qn('w:val'), 'nil')
            b.append(e)
        tcPr.append(b)
    d.save(src)

    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(src), str(out), '--style', 'company',
                        '--no-toc', '--no-conformance'],
                       capture_output=True, text=True)
    ok('端到端：重排跑通', r.returncode, 0)
    if r.returncode:
        print(r.stderr[-400:])
        return

    styles = zipfile.ZipFile(out).read('word/styles.xml').decode('utf-8')
    ok('正文样式带 hint="eastAsia"（中文引号才不会用西文字体渲染）',
       'w:hint="eastAsia"' in styles)

    doc = Document(out)
    nil = 0
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                tcPr = cell._tc.find(qn('w:tcPr'))
                tcb = tcPr.find(qn('w:tcBorders')) if tcPr is not None else None
                if tcb is None:
                    continue
                nil += sum(1 for e in tcb if e.get(qn('w:val')) in ('nil', 'none'))
    ok('单元格上写死的「无边框」被清掉了（否则外框缺一块）', nil, 0)

    tblb = doc.tables[0]._tbl.find(qn('w:tblPr')).find(qn('w:tblBorders'))
    sides = {e.tag.split('}')[1]: e.get(qn('w:val')) for e in tblb}
    ok('表级六条边都是实线',
       all(sides.get(k) == 'single'
           for k in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV')))

    err = r.stderr
    ok('过目清单报了重复词', '重复词' in err)
    ok('过目清单报了失效的章节引用', '9.9.9' in err or '章节号不存在' in err)



# --------------------------------------------------------------------------
# 组内标点一致性 / 孤立短标签
# --------------------------------------------------------------------------

def _classify(lines):
    """把几行文字跑一遍分类，返回 roles。"""
    from engine.analyze import flag_unmarked_lists, flag_orphan_labels
    roles = [{'role': 'heading', 'level': 1} if x.startswith('#')
             else {'role': 'body'} for x in lines]
    feats = [{'text': x.lstrip('#').strip()} for x in lines]
    flag_unmarked_lists(roles, feats)
    flag_orphan_labels(roles, feats)
    return roles


def periods(lines):
    return [bool(r.get('needs_period')) for r in _classify(lines)]


def orphans(lines):
    return [bool(r.get('orphan_label')) for r in _classify(lines)]


ok('五条带句号、一条不带 → 补那一条',
   periods(['时间安排：2026年6月',
            '人员安排：共投入 2 名技术人员，工作 1 个月。',
            '工作内容：为精准掌握业务痛点与建设诉求。',
            '调研对象：市级、区级管理部门及技术支撑单位。',
            '调研内容：全面覆盖国土调查、变更监测等工作需要。',
            '调研方式：通过座谈访谈、资料查阅等方式开展。']),
   [True, False, False, False, False, False])

ok('全组都不带句号 → 不动（那是作者的风格，不是漏了）',
   any(periods(['时间安排：2026年6月',
                '人员安排：共投入 2 名技术人员',
                '工作内容：为精准掌握业务痛点'])), False)

ok('组里有冒号收尾 → 整组都不动',
   any(periods(['时间安排：2026年6月。',
                '工作安排：',
                '人员安排：共投入 2 名技术人员。'])), False)

ok('只有一条带句号 → 谈不上「多数」，不动',
   any(periods(['时间安排：2026年6月。',
                '人员安排：共投入 2 名技术人员',
                '工作内容：为精准掌握业务痛点'])), False)

ok('不成组（只有两段）→ 不动',
   any(periods(['时间安排：2026年6月',
                '人员安排：共投入 2 名技术人员。'])), False)

ok('夹在两个标题之间的孤立短标签 → 报',
   orphans(['#第 2 章 功能模块开发', '系统描述', '#2.1 知识仓储子系统开发']),
   [False, True, False])

ok('标题后面跟的是正常正文 → 不报',
   any(orphans(['#第 2 章 功能模块开发',
                '本章说明各功能模块的建设内容与实施安排。',
                '#2.1 知识仓储子系统开发'])), False)

ok('短标签但后面不是标题 → 不报（它可能是引导语）',
   any(orphans(['#第 2 章 功能模块开发', '系统描述',
                '本系统由四个子系统构成。'])), False)

ok('带句号的短句不算孤立标签',
   any(orphans(['#第 2 章 功能模块开发', '系统如下。', '#2.1 子系统开发'])), False)


def e2e_anchor():
    """浮动图转嵌入时，**图形数据一个都不能少**。

    `a:graphic` 在 DrawingML 命名空间（`a:`），不在 wordprocessingDrawing（`wp:`）。
    按 `wp:` 去找会找不到，转出来的 inline 只剩个壳子 —— 而 XSD 未必报错
    （缺的是序列尾部的元素），**Word 直接拒绝打开整个文档**。踩过一次。
    """
    from docx.shared import Inches
    import copy

    A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    WPD = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
    tmp = Path(tempfile.mkdtemp())
    src, out = tmp / 'a_in.docx', tmp / 'a_out.docx'

    # 造一张嵌入图，再手工改成浮动（wp:inline -> wp:anchor）
    png = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00'
           b'\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc'
           b'\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82')
    (tmp / 'x.png').write_bytes(png)
    d = Document()
    d.add_paragraph('图前正文。')
    d.add_picture(str(tmp / 'x.png'), width=Inches(1))
    d.add_paragraph('图后正文。')
    inline = next(d.element.body.iter(WPD + 'inline'))
    anchor = inline.makeelement(WPD + 'anchor', {
        'distT': '0', 'distB': '0', 'distL': '0', 'distR': '0',
        'simplePos': '0', 'relativeHeight': '1', 'behindDoc': '0',
        'locked': '0', 'layoutInCell': '1', 'allowOverlap': '1'})
    for child in list(inline):
        anchor.append(child)
    inline.getparent().replace(inline, anchor)
    d.save(src)
    ok('构造出了浮动图',
       len(list(Document(src).element.body.iter(WPD + 'anchor'))), 1)

    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(src), str(out), '--style', 'company',
                        '--no-toc', '--no-conformance'], capture_output=True, text=True)
    ok('浮动图用例：重排跑通', r.returncode, 0)
    if r.returncode:
        print(r.stderr[-300:])
        return
    body = Document(out).element.body
    ok('浮动图转成了嵌入型', len(list(body.iter(WPD + 'anchor'))), 0)
    inls = list(body.iter(WPD + 'inline'))
    ok('转出来的 inline 数量对', len(inls), 1)
    ok('**图形数据还在**（a:graphic 不在 wp: 命名空间，按 wp: 找会丢图）',
       all(i.find(A + 'graphic') is not None for i in inls))
    ok('extent 也在（否则 Word 不知道画多大）',
       all(i.find(WPD + 'extent') is not None for i in inls))
    ok('图片关系没断', len(list(body.iter(A + 'blip'))), 1)


def e2e_static_toc_not_lost():
    """换掉手打的静态目录，不能被完整性检查判成「内容丢失」。

    reflow 删静态目录是**有意的**（它的页码永远是错的），但删掉的字符如果
    不记账，`preservation check` 就会报 LOST 而拒绝交付 —— 一份 25 页的文档
    光目录就是几百个字符。
    """
    tmp = Path(tempfile.mkdtemp())
    src, out = tmp / 't_in.docx', tmp / 't_out.docx'
    d = Document()
    p = d.add_paragraph()
    p.add_run('目  录').font.size = Pt(16)
    for i in range(1, 9):
        d.add_paragraph(f'第 {i} 章 某某内容' + '.' * 30 + str(i * 7))
    for i in range(1, 4):
        h = d.add_paragraph(style=d.styles['Heading 1'])
        h.add_run(f'第 {i} 章 某某内容').font.size = Pt(16)
        d.add_paragraph('本章说明相关建设内容与实施安排，覆盖全部业务场景。')
    d.save(src)

    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(src), str(out), '--style', 'company', '--toc',
                        '--no-conformance'], capture_output=True, text=True)
    ok('静态目录用例：重排跑通（没被 LOST 拦下）', r.returncode, 0)
    ok('确实换掉了静态目录', '静态目录' in r.stderr or 'static_toc' in r.stdout)
    ok('完整性检查没报 LOST', 'LOST' not in r.stdout)


e2e()
e2e_anchor()
e2e_static_toc_not_lost()

print(f'\n{sum(results)}/{len(results)} 通过')
sys.exit(0 if all(results) else 1)
