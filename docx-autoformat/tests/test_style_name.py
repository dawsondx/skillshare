#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`_pstyle_name` 必须和 `p.style.name` 完全等价。

为什么单独立一个文件守这一个函数：它是为了提速换掉 python-docx 的慢路径而
自己写的（`paragraph.style` 每次都遍历整张样式表找默认样式，200 页文档要问
上万次）。换实现那次我漏了一件事 —— 内置样式在 XML 里存的是 `heading 1`
全小写，python-docx 会经 BabelFish 翻成 `Heading 1` 才返回。差这一个大小写：

    用 XML 原名   drop_blank_paragraphs 删掉   0 个空段落
    用界面名      drop_blank_paragraphs 删掉 240 个空段落

而且**全程无报错**：16 个测试文件全绿，规范符合性 158/159，LibreOffice 渲染
正常出 262 页 PDF。用户打开成品才发现满篇空行、表名和表格分了两页。

所以这里不测「它返回了什么」，测「它和被替换掉的那个东西返回的是不是同一个」。
再有人为了性能换实现，这条会立刻喊。
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from docx import Document                                     # noqa: E402
import reflow                                                 # noqa: E402

ok = fail = 0


def report(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def main():
    tmp = Path(tempfile.mkdtemp())
    f = tmp / 'x.docx'
    d = Document()
    # 内置样式（XML 原名和界面名不同的那批）
    for lv in range(1, 6):
        d.add_heading(f'{lv} 级标题', lv)
    d.add_paragraph('正文一段')
    d.add_paragraph('引用', style='Quote')
    d.add_paragraph('题注', style='Caption')
    d.add_paragraph('列表', style='List Bullet')
    d.add_paragraph('无样式')
    d.save(f)

    d = Document(f)

    # --- 1. 逐段比对 ---------------------------------------------------
    bad = [(p.text[:12], p.style.name, reflow._pstyle_name(d, p))
           for p in d.paragraphs
           if p.style.name != reflow._pstyle_name(d, p)]
    report('每一段都和 p.style.name 一致', not bad, bad[:4])

    # --- 2. 内置标题名必须是首字母大写的界面形式 ------------------------
    heads = [reflow._pstyle_name(d, p) for p in d.paragraphs
             if p.style.name.startswith('Heading')]
    report('标题名是 Heading N 而不是 heading n',
           heads == [f'Heading {i}' for i in range(1, 6)], heads)

    # --- 3. 真正会踩到的下游行为：空段落删得掉 --------------------------
    # 只测函数返回值不够 —— 上次坏的不是返回值本身，是拿它做的比较。
    f2 = tmp / 'blanks.docx'
    d2 = Document()
    d2.add_heading('第一章', 1)
    for _ in range(6):
        d2.add_paragraph('')
    d2.add_paragraph('正文')
    for _ in range(4):
        d2.add_paragraph('')
    d2.add_paragraph('又一段正文')
    d2.save(f2)
    d2 = Document(f2)
    n = reflow.drop_blank_paragraphs(d2, keep=0)
    report('第一个标题之后的空段落被删掉', n == 10, f'只删了 {n} 个，应为 10')

    # --- 4. 标题级别查表也要认得内置样式 --------------------------------
    d3 = Document(f)
    lv = [reflow._heading_level(d3, p._p) for p in d3.paragraphs]
    report('标题级别认得内置样式', lv[:5] == [1, 2, 3, 4, 5], lv[:6])

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
