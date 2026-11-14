#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目符号字号 + 表头加粗。

**符号**：`●` U+25CF 是 CJK 区的字，Word 会拿 eastAsia 字体（宋体）去画，
出来的圆点比「项目符号」按钮插的大一圈。Word 自己用的是私用区字符配符号字体：

    ilvl 0  U+F0B7  Symbol
    ilvl 1  U+006F  Courier New
    ilvl 2  U+F0A7  Wingdings

关键是 `w:hint="default"` —— 私用区码位同样会被判成东亚字符，没有这个提示
Word 照旧套宋体，白改。所以这里连 eastAsia 都不能写。

**表头**：样式表里写了 `<w:b/>` 不够。手打的表格常在 run 上带着显式的
`<w:b w:val="0"/>`，直接格式压过样式，重排完还是不粗，必须连它一起清掉。
"""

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

WORD_NATIVE = [
    (0xF0B7, 'Symbol'),
    (0x006F, 'Courier New'),
    (0xF0A7, 'Wingdings'),
]

MD = """# 功能设计

Table: 接口一览

| 接口名称 | 说明 |
| --- | --- |
| 文件上传 | 支持常见格式 |
| 智能问答 | 基于知识库检索 |

## 验收标准

- 第一层
- 第一层乙
    - 第二层
        - 第三层
"""


def bullet_levels(docx_path):
    """返回无序列表 abstractNum 的 [(码位, rFonts 属性串)]"""
    x = zipfile.ZipFile(docx_path).read('word/numbering.xml').decode('utf-8')
    d = Document(docx_path)
    num_id = None
    for p in d.paragraphs:
        if p.style.name == 'AF Bullet 1':
            pPr = p._p.find(qn('w:pPr'))
            num_id = pPr.find(qn('w:numPr')).find(qn('w:numId')).get(qn('w:val'))
            break
    if num_id is None:
        return []
    aid = re.search(rf'<w:num w:numId="{num_id}">.*?w:abstractNumId w:val="(\d+)".*?</w:num>',
                    x, re.S).group(1)
    a = re.search(rf'<w:abstractNum w:abstractNumId="{aid}".*?</w:abstractNum>', x, re.S).group(0)
    out = []
    for m in re.finditer(r'<w:lvl w:ilvl="(\d+)">(.*?)</w:lvl>', a, re.S):
        body = m.group(2)
        t = re.search(r'<w:lvlText w:val="(.*?)"/>', body).group(1)
        f = re.search(r'<w:rFonts([^/]*)/>', body)
        out.append((ord(t) if len(t) == 1 else None, (f.group(1).strip() if f else '')))
    return out


def header_bold(docx_path):
    """表头首行是不是会粗（直接格式没有 bold-off，且样式里有 <w:b/>）"""
    d = Document(docx_path)
    t = d.tables[0]
    explicit_off = any(r.bold is False
                       for c in t.rows[0].cells for p in c.paragraphs for r in p.runs)
    st = zipfile.ZipFile(docx_path).read('word/styles.xml').decode('utf-8')
    m = re.search(r'<w:style [^>]*w:styleId="AFTableHeader".*?</w:style>', st, re.S)
    style_bold = bool(m) and re.search(r'<w:b/>', m.group(0)) is not None
    body_off = all(r.bold is not True
                   for row in t.rows[1:] for c in row.cells
                   for p in c.paragraphs for r in p.runs)
    return style_bold and not explicit_off, body_off


def make_dirty_table(path):
    """表头显式 bold=False 的手打表格 —— 重排的真实输入长这样"""
    d = Document()
    p = d.add_paragraph()
    p.add_run('版本说明：V1.0').font.size = Pt(12)
    d.add_paragraph('功能设计', style=d.styles['Heading 1'])
    t = d.add_table(rows=3, cols=2)
    t.style = 'Table Grid'
    for i, row in enumerate([['接口名称', '说明'], ['文件上传', '支持常见格式'],
                             ['智能问答', '基于知识库检索']]):
        for j, v in enumerate(row):
            r = t.cell(i, j).paragraphs[0].add_run(v)
            r.font.size = Pt(10.5)
            r.bold = False
            r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '宋体')
    d.add_paragraph('正文内容若干。' * 8).runs[0].font.size = Pt(12)
    d.save(path)


def main():
    bad = 0

    def chk(note, cond, detail=''):
        nonlocal bad
        if cond:
            print(f'  ok    {note}')
        else:
            bad += 1
            print(f'  FAIL  {note}' + (f'\n        {detail}' if detail else ''))

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        md, built = tmp / 'a.md', tmp / 'a.docx'
        md.write_text(MD, encoding='utf-8')
        r = subprocess.run([sys.executable, str(BUILD), str(md), str(built),
                            '--style', 'company'], capture_output=True, text=True)
        if r.returncode != 0:
            print(f'  FAIL  build 失败：{r.stderr.strip()[:300]}')
            sys.exit(1)

        levels = bullet_levels(built)
        chk('无序列表有三级', len(levels) == 3, f'实际 {len(levels)} 级')
        for i, (want_cp, want_font) in enumerate(WORD_NATIVE):
            if i >= len(levels):
                break
            cp, fonts = levels[i]
            exp = f'w:ascii="{want_font}" w:hAnsi="{want_font}" w:hint="default"'
            chk(f'ilvl={i} 用 Word 原生符号（U+{want_cp:04X} {want_font}）',
                cp == want_cp and fonts == exp,
                f'实际 U+{cp:04X} / {fonts}\n        期望 U+{want_cp:04X} / {exp}')
            chk(f'ilvl={i} 不带 eastAsia（带了就退回宋体大圆点）',
                'eastAsia' not in fonts, f'实际 {fonts}')

        ok, body_off = header_bold(built)
        chk('生成路径：表头加粗', ok)
        chk('生成路径：表身不加粗', body_off)

        dirty, out = tmp / 'd.docx', tmp / 'd_out.docx'
        make_dirty_table(dirty)
        r = subprocess.run([sys.executable, str(REFLOW), str(dirty), str(out),
                            '--style', 'company', '--no-toc'],
                           capture_output=True, text=True)
        if r.returncode != 0:
            chk('重排路径：跑通', False, r.stderr.strip()[:300])
        else:
            ok, body_off = header_bold(out)
            chk('重排路径：表头加粗（原文带显式 bold=False 也要清掉）', ok)
            chk('重排路径：表身不加粗', body_off)

    print(f'\n{"全部通过" if not bad else f"{bad} 项失败"}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
