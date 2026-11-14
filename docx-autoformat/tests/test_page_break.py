#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一级标题分页。

规则只有一条：**当前页已经是空的就不分页，否则分。**

原来写死成「第 1 章不分页」，理由是正文节本来就新起一页。这个理由只在第一个
一级标题恰好是正文节第一段时成立 —— 文档开头放了对标参照表、版本记录、摘要
的时候，第一章就卡在那堆东西后面了。反过来，无脑分页会在文档最前面留一张白页。
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'scripts' / 'build.py'


def breaks(path):
    """[(级别, 是否分页, 文字)]"""
    out = []
    for p in Document(path).paragraphs:
        m = re.match(r'^Heading (\d)$', p.style.name or '')
        if not m:
            continue
        pPr = p._p.find(qn('w:pPr'))
        brk = pPr is not None and pPr.find(qn('w:pageBreakBefore')) is not None
        out.append((int(m.group(1)), brk))
    return out


BODY = '正文内容若干。\n'

CASES = [
    ('直接以 # 开头：首章不分页（否则开头一张白页）',
     f'# 一\n\n{BODY}\n## 一点一\n\n{BODY}\n# 二\n\n{BODY}',
     [(1, False), (2, False), (1, True)]),

    ('一级标题前有一段文字：必须分页',
     f'版本说明：V1.0\n\n# 一\n\n{BODY}\n# 二\n\n{BODY}',
     [(1, True), (1, True)]),

    ('一级标题前有表格（对标参照那种）：必须分页',
     '对标参照\n\n| 项 | 值 |\n| --- | --- |\n| 版本 | V1.0 |\n\n'
     f'# 一\n\n{BODY}\n# 二\n\n{BODY}',
     [(1, True), (1, True)]),

    ('标题从 ## 起、前面有内容：提升为一级后照样分页',
     f'版本说明：V1.0\n\n## 一\n\n{BODY}\n### 一点一\n\n{BODY}\n## 二\n\n{BODY}',
     [(1, True), (2, False), (1, True)]),

    ('标题从 ## 起、前面没内容：首章仍不分页',
     f'## 一\n\n{BODY}\n### 一点一\n\n{BODY}\n## 二\n\n{BODY}',
     [(1, False), (2, False), (1, True)]),

    ('二级及以下永远不分页',
     f'# 一\n\n{BODY}\n## 甲\n\n{BODY}\n### 乙\n\n{BODY}\n#### 丙\n\n{BODY}',
     [(1, False), (2, False), (3, False), (4, False)]),
]


def main():
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for i, (note, src, want) in enumerate(CASES):
            md, dx = tmp / f'{i}.md', tmp / f'{i}.docx'
            md.write_text(src, encoding='utf-8')
            res = subprocess.run(
                [sys.executable, str(BUILD), str(md), str(dx), '--style', 'company'],
                capture_output=True, text=True)
            if res.returncode != 0:
                bad += 1
                print(f'  FAIL  {note}\n        build 失败：{res.stderr.strip()[:200]}')
                continue
            got = breaks(dx)
            if got == want:
                print(f'  ok    {note}')
            else:
                bad += 1
                print(f'  FAIL  {note}')
                print(f'        期望 {want}')
                print(f'        实际 {got}')

    print(f'\n{len(CASES) - bad}/{len(CASES)} 通过')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
