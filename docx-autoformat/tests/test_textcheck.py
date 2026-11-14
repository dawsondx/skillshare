#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文字校对：明确的错自动改，拿不准的进清单。

**改错一个字比漏改一个字麻烦得多** —— 排版错了重跑一遍就好，文字改错了用户不
一定发现。所以这里「不该改的」用例比「该改的」多。
"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from docx import Document                          # noqa: E402
from docx.shared import Pt                         # noqa: E402
import textcheck as tc                             # noqa: E402

results = []


def ok(name, got, want=True):
    good = got == want
    results.append(good)
    print(f'  {"ok  " if good else "FAIL"}  {name}')
    if not good:
        print(f'          期望 {want}\n          实际 {got}')


def run(lines):
    tmp = Path(tempfile.mkdtemp())
    d = Document()
    for x in lines:
        d.add_paragraph(x).runs[0].font.size = Pt(12)
    d.save(tmp / 'a.docx')
    doc = Document(tmp / 'a.docx')
    stats, log = tc.auto_fix(doc)
    doc.save(tmp / 'b.docx')
    out = Document(tmp / 'b.docx')
    return ([p.text for p in out.paragraphs],
            {k: v for k, v in stats.items() if v},
            tc.collect_issues(out))


# ---- 自动改 ----
txt, st, _ = run(['本次的的排查已完成。'])
ok('虚词叠用「的的」自动改', txt[0], '本次的排查已完成。')

txt, st, _ = run(['完成需求分析与设计需求分析与设计工作。'])
ok('长串重复自动去重', txt[0], '完成需求分析与设计工作。')

txt, st, _ = run(['帐号信息已核对。'])
ok('高置信错别字自动改', txt[0], '账号信息已核对。')

# 跨 run 也要能改 —— Word 常把一句话拆成好几段 run
tmp = Path(tempfile.mkdtemp())
d = Document()
p = d.add_paragraph()
for seg in ('本次的', '的排查已完成。'):
    p.add_run(seg).font.size = Pt(12)
d.save(tmp / 'r.docx')
doc = Document(tmp / 'r.docx')
tc.auto_fix(doc)
doc.save(tmp / 'r2.docx')
ok('「的的」被拆在两个 run 里也能改',
   Document(tmp / 'r2.docx').paragraphs[0].text, '本次的排查已完成。')

txt, st, _ = run(['本系统按照统一规划、分步实施的原则推进建设，覆盖市区两级全部业务场景并保障数据安全'])
ok('长句缺句末标点 → 自动补', txt[0].endswith('。'))

# ---- 不该改 ----
txt, st, _ = run(['系统描述'])
ok('短标签不补句号（一份真实文档里有 70 个，无差别补＝造 70 处新错）',
   txt[0], '系统描述')

txt, st, _ = run(['工作安排：'])
ok('冒号收尾是引导语，不补', txt[0], '工作安排：')

txt, st, _ = run(['（打开文档后按提示更新域，或右键此处更新域，即可生成完整的目录内容）'])
ok('整段是个括号补充说明，不补',
   txt[0], '（打开文档后按提示更新域，或右键此处更新域，即可生成完整的目录内容）')

txt, st, _ = run(['本次排查已完成。'])
ok('已经有句号的不叠', txt[0], '本次排查已完成。')

txt, st, _ = run(['每项工作工作安排如表 1 所示。'])
ok('两字实词重复不自动改（可能是合法动词重叠）', txt[0], '每项工作工作安排如表 1 所示。')

txt, st, _ = run(['这件事我们再研究研究。'])
ok('「研究研究」原样不动', txt[0], '这件事我们再研究研究。')

txt, st, _ = run(['其它方案也在评估中。'])
ok('「其它」不改（两种写法都在用，不少单位规范要求「其它」）',
   txt[0], '其它方案也在评估中。')


# ---- 进清单 ----
def kinds(lines):
    return sorted({k for _i, k, _w, _f in run(lines)[2]})


ok('两字实词重复进清单', '疑似重复词' in kinds(['每项工作工作安排如表 1 所示。']))
# 长句缺句号现在是**自动补**的，补完就不该再进清单 —— 清单只放没动过的东西。
ok('长句缺句号：补完不再进清单',
   kinds(['本系统按照统一规划、分步实施的原则推进建设，'
          '覆盖市区两级全部业务场景并保障数据安全']), [])
# 整段就是一个括号补充说明（从「（」开头、以「）」结尾）—— 加句号未必对，
# 不自动补，但要报出来让人确认。
ok('整段是括号补充说明：不补，进清单',
   '句末标点存疑' in kinds(
       ['（本节内容依据国家现行标准编写，若标准更新则以最新发布的版本为准，'
        '具体条款请参见附件所列文件清单）']))
ok('半角标点进清单', '半角标点' in kinds(['接口返回状态码,错误码等字段。']))
ok('括号不配对进清单', '符号不配对' in kinds(['（详见附件一 的说明。']))

ok('带制表符的两列行不算「缺句号」（那是清单不是句子）',
   '长句缺句末标点' not in kinds(
       ['信息展示（支持按地类、时间、影像分辨率等条件查询这一串要够长）\t2.00']))
ok('标题不算「缺句号」',
   '长句缺句末标点' not in kinds(['第 2 章 功能模块开发与优化阶段以及后续的若干实施安排']))


# ---- 页码定位 ----
from engine import pagemap                          # noqa: E402

# ---- 页码标签：认的是文档自己印的页码，不是 PDF 的物理序号 ----
from engine.pagemap import _page_label, describe        # noqa: E402

ok('认出阿拉伯页码', _page_label('正文若干\n\n   48   \n'), ('48', 'arabic'))
ok('认出罗马页码（全角）', _page_label('目录内容\n\n  Ⅱ  \n'), ('Ⅱ', 'roman'))
ok('认出罗马页码（半角 i/v/x）', _page_label('目录\n\n  iii  \n'), ('III', 'roman'))
ok('封面没有页码', _page_label('某某单位\n某某方案\n2026年7月\n')[1], 'none')
ok('正文行里的数字不当页码',
   _page_label('本期投入 3860 万元，覆盖两级业务场景。\n')[1], 'none')

ok('说明文字：正文页', describe('48', 'arabic'), '第 48 页')
ok('说明文字：目录页', describe('Ⅱ', 'roman'), '目录 Ⅱ')
ok('说明文字：封面', describe(None, 'none', True), '封面')

if pagemap.available():
    tmp = Path(tempfile.mkdtemp())
    d = Document()
    d.add_paragraph('第一页的独特标记文字甲乙丙丁')
    d.add_page_break()
    d.add_paragraph('第二页的独特标记文字戊己庚辛')
    d.save(tmp / 'p.docx')
    pages, labels = pagemap.locate(
        tmp / 'p.docx', [x.text for x in Document(tmp / 'p.docx').paragraphs])
    ok('页码定位：两段分别在第 1、2 张物理页', [x for x in pages if x], [1, 2])
    # 页数不写死 —— 分页符可能让渲染多出一张空白页，测的是「拿到了」不是「几张」
    ok('一次渲染同时拿到页码标签（不用再转一遍 PDF）', len(labels) >= 2)
else:
    print('  SKIP  页码定位需要 LibreOffice + pdftotext')

print(f'\n{sum(results)}/{len(results)} 通过')
sys.exit(0 if all(results) else 1)
