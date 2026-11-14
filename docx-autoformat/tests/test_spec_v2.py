#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二版规范：封面、分节页码、字号加粗、无序列表句尾、题注补全。

每一条都是用户逐条提出来的硬性要求，全部落到可断言的结构上 —— 不是"看着差不多"。
"""

import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'scripts' / 'build.py'
REFLOW = ROOT / 'scripts' / 'reflow.py'
sys.path.insert(0, str(ROOT / 'scripts'))
from engine.punctuation import normalize_cover_date, unify_list_ending  # noqa: E402

FULL_MD = """---
title: 自然资源政务智能助手建设方案
org: 某某自然资源信息中心
date: 2026-07-01
---

# 产品概述

## 背景与问题

自然资源系统日常沉淀了大量政策法规与规范性文件。

### 现状分析

跨部门调取平均耗时三个工作日。

#### 数据分散

各部门自建系统四十一个。

# 功能设计

- 上传常见格式文件后可在 10 秒内开始返回内容
- 摘要准确覆盖文件核心章节，无关键信息遗漏。
- 对扫描件给出明确提示；
- 支持 PDF、Word、Excel;
- 这样对吗？

1. 有序列表不受影响
2. 结尾没标点也不动

| 接口名称 | 说明 |
| --- | --- |
| 文件上传 | 支持常见格式 |

Table: 有名字的表

| 甲 | 乙 |
| --- | --- |
| 一 | 二 |
"""


class Checker:
    def __init__(self):
        self.bad = 0

    def __call__(self, note, cond, detail=''):
        if cond:
            print(f'  ok    {note}')
        else:
            self.bad += 1
            print(f'  FAIL  {note}' + (f'\n        {detail}' if detail else ''))


def style_rpr(docx_path, style_id):
    st = zipfile.ZipFile(docx_path).read('word/styles.xml').decode('utf-8')
    m = re.search(rf'<w:style [^>]*w:styleId="{style_id}".*?</w:style>', st, re.S)
    if not m:
        return None
    s = m.group(0)
    sz = re.search(r'<w:sz w:val="(\d+)"/>', s)
    return {
        'size_pt': int(sz.group(1)) / 2 if sz else None,
        'bold': bool(re.search(r'<w:b/>', s)),
        'bold_off': bool(re.search(r'<w:b w:val="0"/>', s)),
        'cjk': (re.search(r'w:eastAsia="([^"]+)"', s) or [None, None])[1],
    }


def main():
    chk = Checker()

    # ---- 日期规范化（纯函数，先扫一遍）--------------------------------
    for src, want in [('2026-07-01', '2026年7月1日'), ('2026/7/1', '2026年7月1日'),
                      ('2026年07月01日', '2026年7月1日'), ('二〇二六年七月一日', '2026年7月1日'),
                      ('2026年7月', '2026年7月'), ('2026', '2026年'),
                      ('某某设计院', '某某设计院')]:
        chk(f'日期 {src} → {want}', normalize_cover_date(src) == want,
            f'实际 {normalize_cover_date(src)!r}')

    # ---- 无序列表句尾 ------------------------------------------------
    for src, want in [('没有标点', '没有标点。'), ('分号结尾；', '分号结尾。'),
                      ('半角分号;', '半角分号。'), ('句号结尾。', '句号结尾。'),
                      ('问号呢？', '问号呢？'), ('省略号……', '省略号……')]:
        got = unify_list_ending(src)[0]
        chk(f'列表句尾 {src!r} → {want!r}', got == want, f'实际 {got!r}')

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        md, dx = tmp / 'a.md', tmp / 'a.docx'
        md.write_text(FULL_MD, encoding='utf-8')
        r = subprocess.run([sys.executable, str(BUILD), str(md), str(dx),
                            '--style', 'company'], capture_output=True, text=True)
        if r.returncode != 0:
            print(f'  FAIL  build 失败：{r.stderr.strip()[:400]}')
            sys.exit(1)
        doc = Document(dx)

        # ---- 分节页码 ------------------------------------------------
        chk('三节：封面 / 目录 / 正文', len(doc.sections) == 3,
            f'实际 {len(doc.sections)} 节')

        def pgnum(sec):
            n = sec._sectPr.find(qn('w:pgNumType'))
            return (None, None) if n is None else (n.get(qn('w:start')), n.get(qn('w:fmt')))

        def footer_has_page(sec):
            return any('PAGE' in (t.text or '')
                       for p in sec.footer.paragraphs
                       for t in p._p.iter(qn('w:instrText')))

        chk('封面没有页码', not footer_has_page(doc.sections[0]))
        chk('目录页码从 Ⅰ 起', pgnum(doc.sections[1]) == ('1', 'upperRoman')
            and footer_has_page(doc.sections[1]), f'实际 {pgnum(doc.sections[1])}')
        chk('正文页码从 1 起（阿拉伯）', pgnum(doc.sections[2]) == ('1', 'decimal')
            and footer_has_page(doc.sections[2]), f'实际 {pgnum(doc.sections[2])}')

        # ---- 封面 ----------------------------------------------------
        texts = [p.text.strip() for p in doc.paragraphs]
        chk('封面日期已规范', '2026年7月1日' in texts, f'实际封面文字 {texts[:12]}')
        i_org = texts.index('某某自然资源信息中心')
        i_date = texts.index('2026年7月1日')
        chk('单位在日期正上方一行', i_date == i_org + 1, f'org={i_org} date={i_date}')

        framed = [p for p in doc.paragraphs
                  if (p._p.find(qn('w:pPr')) is not None
                      and p._p.find(qn('w:pPr')).find(qn('w:framePr')) is not None)]
        chk('单位/日期钉在版心底部（framePr）', len(framed) >= 2,
            f'带 framePr 的段落 {len(framed)} 个')
        if framed:
            fr = framed[0]._p.find(qn('w:pPr')).find(qn('w:framePr'))
            chk('framePr 锚到版心底部',
                fr.get(qn('w:vAnchor')) == 'margin' and fr.get(qn('w:yAlign')) == 'bottom')
        title_i = texts.index('自然资源政务智能助手建设方案')
        chk('标题上方空三行', title_i == 3, f'标题在第 {title_i} 段')

        # 没有标题就不出封面
        md2, dx2 = tmp / 'b.md', tmp / 'b.docx'
        md2.write_text('---\norg: 某某院\ndate: 2026-07-01\n---\n\n# 章\n\n正文。\n',
                       encoding='utf-8')
        subprocess.run([sys.executable, str(BUILD), str(md2), str(dx2),
                        '--style', 'company'], capture_output=True, text=True)
        t2 = [p.text.strip() for p in Document(dx2).paragraphs]
        chk('没有标题就不出封面', '某某院' not in t2, f'实际 {t2[:8]}')

        # ---- 字号与加粗 ----------------------------------------------
        want = [('Heading1', '一级标题', 16.0, False, '黑体'),
                ('Heading2', '二级标题', 16.0, False, '黑体'),
                ('Heading3', '三级标题', 14.0, True, '宋体'),
                ('Heading4', '四级标题', 14.0, True, '宋体'),
                ('AFTableHeader', '表头', 12.0, True, '宋体'),
                ('AFTableText', '表格内容', 12.0, False, '宋体'),
                ('AFTableCaption', '表名', 12.0, False, '宋体'),
                ('AFFigureCaption', '图名', 12.0, False, '宋体')]
        for sid, label, size, bold, cjk in want:
            s = style_rpr(dx, sid)
            chk(f'{label}：{size:g}pt / {"加粗" if bold else "不加粗"} / {cjk}',
                s is not None and s['size_pt'] == size and s['bold'] == bold
                and s['cjk'] == cjk, f'实际 {s}')

        # ---- 无序列表句尾（端到端）------------------------------------
        bullets = [p.text for p in doc.paragraphs if p.style.name == 'AF Bullet 1']
        chk('无序列表全部句号或问号收尾',
            all(b.rstrip()[-1] in '。？！…' for b in bullets if b.strip()),
            f'实际 {bullets}')
        ordered = [p.text for p in doc.paragraphs if p.style.name == 'AF List 1']
        chk('有序列表不动', all(not o.rstrip().endswith('。') for o in ordered if o.strip()),
            f'实际 {ordered}')

        # ---- 题注补全（生成路径）--------------------------------------
        caps = [p.text.strip() for p in doc.paragraphs
                if p.style.name == 'AF Table Caption' and p.text.strip()]
        chk('无名表格也排出了编号', any(c == '表 2-1' for c in caps), f'实际 {caps}')
        chk('有名表格名字保留', any(c.endswith('有名字的表') for c in caps), f'实际 {caps}')
        chk('build 提示了有几个没名字',
            '没写名字' in (r.stderr or ''), f'stderr={r.stderr[:200]!r}')

        # ---- 题注补全（重排路径）--------------------------------------
        src = tmp / 'c.docx'
        d = Document()
        p = d.add_paragraph('功能设计', style=d.styles['Heading 1'])
        p.runs[0].font.size = Pt(16)
        d.add_paragraph('系统对外提供的接口如下。').runs[0].font.size = Pt(12)
        t = d.add_table(rows=2, cols=2)
        t.style = 'Table Grid'
        for j, v in enumerate(['接口名称', '说明']):
            t.cell(0, j).paragraphs[0].add_run(v).font.size = Pt(10.5)
        for j, v in enumerate(['文件上传', '支持常见格式']):
            t.cell(1, j).paragraphs[0].add_run(v).font.size = Pt(10.5)
        d.add_paragraph('正文内容。' * 10).runs[0].font.size = Pt(12)
        d.save(src)

        lst = subprocess.run([sys.executable, str(REFLOW), str(src), '--style', 'company',
                              '--list-captions'], capture_output=True, text=True)
        try:
            items = json.loads(lst.stdout)
        except ValueError:
            items = []
        chk('--list-captions 报出缺名字的表',
            len(items) == 1 and items[0]['kind'] == 'table',
            f'实际 {lst.stdout[:200]}')
        chk('--list-captions 带上了表头做上下文',
            bool(items) and items[0]['context'].get('header') == ['接口名称', '说明'],
            f'实际 {items[0]["context"] if items else None}')

        names = tmp / 'n.json'
        names.write_text(json.dumps(['接口一览'], ensure_ascii=False), encoding='utf-8')
        out = tmp / 'c_out.docx'
        subprocess.run([sys.executable, str(REFLOW), str(src), str(out), '--style', 'company',
                        '--no-toc', '--captions', str(names)], capture_output=True, text=True)
        rcaps = [p.text.strip() for p in Document(out).paragraphs
                 if p.style.name == 'AF Table Caption']
        chk('重排时把名字填了进去', rcaps == ['表 1-1 接口一览'], f'实际 {rcaps}')

    print(f'\n{"全部通过" if not chk.bad else f"{chk.bad} 项失败"}')
    sys.exit(1 if chk.bad else 0)


if __name__ == '__main__':
    main()
