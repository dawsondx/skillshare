#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对着一堆真实 .docx 跑重排，逐条断言不变量。

    python3 tests/test_corpus.py                 # 只跑内置的合成语料
    python3 tests/test_corpus.py ~/Desktop       # 再加上这个目录下的所有 .docx

**为什么需要这个。** 前面每一轮修的 bug（假标题、五级压平、页眉被清、重复目录、
STYLEREF 报错、图片 a:ext 写坏），无一例外是「合成测试全绿、真实文档一开就崩」。
合成用例只覆盖我想得到的情况，真实文档覆盖我想不到的。

**关键设计：错误按增量算，不按绝对值算。** 真实文档本身就常常不合 schema ——
这次这份 1132 段的工作计划，原文就带着 tblBorders / tcBorders / updateFields 三类
违规。要求输出「完全合法」会永远红着，没人会再看。能守住而且必须守住的不变量是
**我们不能让它更烂**：输出里不许出现输入里没有的错误类型。

逐份文档检查：
  1. 退出码为 0，且完整性对照表里没有 LOST
  2. 批注、图片、书签、表格数量不减
  3. 属性容器（pPr/rPr/tblPr/tcPr/trPr/sectPr）的顺序与重复情况不比输入更差；
     另外若有 DOCX_SKILL，XSD 错误条数也不许变多
  4. check.py 不报 ERROR
  5. 标题占比落在合理区间（超过 35% 说明分类失控）
  6. 每个图形段落后面都跟着图注（drawing / pict / object 三种都算图）
  7. `conformance.py` 逐条比对规范，一条都不许不符合
"""

import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from lxml import etree

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Pt, Cm

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
from engine import ooxml                                    # noqa: E402
REFLOW = ROOT / 'scripts' / 'reflow.py'
CHECK = ROOT / 'scripts' / 'check.py'
CONFORM = ROOT / 'scripts' / 'conformance.py'
VALIDATE = None
_ds = os.environ.get('DOCX_SKILL')
if _ds and (Path(_ds) / 'scripts/office/validate.py').exists():
    VALIDATE = Path(_ds) / 'scripts/office/validate.py'


# --------------------------------------------------------------------------
# 合成语料：每一份都对应一个真实踩过的坑
# --------------------------------------------------------------------------

def _run(p, text, size=12, cjk='宋体', bold=None, center=False, tab_after=None):
    r = p.add_run(text)
    r.font.size = Pt(size)
    if bold is not None:
        r.bold = bold
    r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), cjk)
    if center:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if tab_after is not None:
        r._element.append(OxmlElement('w:tab'))
        p.add_run(tab_after).font.size = Pt(size)
    return p


def corpus_worklist(path):
    """工作量清单：标题样式被拿来排两列表格。"""
    d = Document()
    _run(d.add_paragraph('第 1 章 概述', style=d.styles['Heading 1']), '', 16)
    d.paragraphs[-1].add_run('第 1 章 概述').font.size = Pt(16)
    for i in range(30):
        _run(d.add_paragraph(style=d.styles['Heading 4']), f'功能点 {i}', 14,
             tab_after=f'{i % 4 + 1}.00')
    _run(d.add_paragraph(), '正文内容若干。' * 10)
    d.save(path)


def corpus_cover_and_toc(path):
    """有封面、有自带目录、有页眉的文档。"""
    d = Document()
    _run(d.sections[0].header.add_paragraph(), '某某单位内部资料', 10)
    for t in ['某某委员会', '某某系统建设方案']:
        _run(d.add_paragraph(), t, 22, cjk='黑体', center=True)
    for _ in range(10):
        d.add_paragraph()
    for t in ['某某委员会', '二〇二六年四月']:
        _run(d.add_paragraph(), t, 15, center=True)
    _run(d.add_paragraph(), '目  录', 16, cjk='黑体', center=True)
    tp = d.add_paragraph()
    fld = OxmlElement('w:fldSimple')
    fld.set(qn('w:instr'), 'TOC \\o "1-3" \\h')
    tp._p.append(fld)
    for i in range(1, 4):
        _run(d.add_paragraph(style=d.styles['Heading 1']), f'第 {i} 章 内容', 16)
        _run(d.add_paragraph(), '正文内容若干。' * 12)
    d.save(path)


def corpus_five_levels(path):
    """五级标题 + 表格 + 无题注的图。"""
    d = Document()
    for lvl in range(1, 6):
        _run(d.add_paragraph(style=d.styles[f'Heading {lvl}']), f'{lvl} 级标题', 16 - lvl)
        _run(d.add_paragraph(), '正文内容若干。' * 8)
    t = d.add_table(rows=2, cols=3)
    t.style = 'Table Grid'
    for j, v in enumerate(['甲', '乙', '丙']):
        r = t.cell(0, j).paragraphs[0].add_run(v)
        r.font.size = Pt(10.5)
        r.bold = False
    for j, v in enumerate(['1', '2', '3']):
        t.cell(1, j).paragraphs[0].add_run(v).font.size = Pt(10.5)
    _run(d.add_paragraph(), '正文内容若干。' * 8)
    d.save(path)


def corpus_mixed_lists(path):
    """有序无序混排、句尾标点三种写法、手打编号。"""
    d = Document()
    _run(d.add_paragraph(style=d.styles['Heading 1']), '一、验收标准', 16)
    for t in ['● 第一条没有标点', '● 第二条用分号；', '● 第三条用句号。', '● 第四条用问号？']:
        _run(d.add_paragraph(), t)
    for t in ['（1）有序第一条', '（2）有序第二条']:
        _run(d.add_paragraph(), t)
    _run(d.add_paragraph(), '正文内容若干。' * 10)
    d.save(path)


def corpus_no_headings(path):
    """纯正文，一个标题都没有 —— 不能被封面检测或标题提升误伤。"""
    d = Document()
    for _ in range(6):
        _run(d.add_paragraph(), '这是一段没有任何标题的正文内容。' * 3)
    d.save(path)


def corpus_wide_image(path):
    """超宽图片：缩放路径必须只碰 a:xfrm/a:ext。"""
    img = Path(tempfile.gettempdir()) / '_corpus_wide.png'
    try:
        from PIL import Image
        Image.new('RGB', (2400, 900), (220, 228, 238)).save(img)
    except ImportError:
        # Pillow 是可选依赖，缺了不能让整套测试红掉。
        # 手写一张 1x1 PNG，靠 width= 拉伸 —— 测的是缩放逻辑，不是画面。
        import struct
        import zlib

        def _chunk(tag, data):
            return (struct.pack('>I', len(data)) + tag + data
                    + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

        img.write_bytes(
            b'\x89PNG\r\n\x1a\n'
            + _chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + _chunk(b'IDAT', zlib.compress(b'\x00' + bytes((220, 228, 238))))
            + _chunk(b'IEND', b''))
    d = Document()
    _run(d.add_paragraph(style=d.styles['Heading 1']), '第 1 章 图示', 16)
    for _ in range(3):
        d.add_paragraph().add_run().add_picture(str(img), width=Cm(30))
        _run(d.add_paragraph(), '正文内容若干。' * 8)
    d.save(path)



def corpus_ole_object(path):
    """OLE 嵌入对象（Visio 图、公式、粘贴的图表）。

    这类图在 Word 里看着和普通图片没区别，但 XML 里是 `w:object`（外面裹 VML，
    里面是 OLEObject），既不是 `w:drawing` 也不是 `w:pict`。题注扫描只查前两种
    的话，这些图永远补不上图注 —— 真实文档里踩到过。"""
    d = Document()
    _run(d.add_paragraph(style=d.styles['Heading 1']), '第 1 章 模型说明', 16)
    for i in range(2):
        _run(d.add_paragraph(), f'（{i + 1}）示意图如下：')
        p = d.add_paragraph()
        r = p.add_run()
        # v: 和 o: 两个命名空间 python-docx 的 OxmlElement 不认，直接写 XML
        r._element.append(parse_xml(
            '<w:object xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            ' xmlns:v="urn:schemas-microsoft-com:vml"'
            ' xmlns:o="urn:schemas-microsoft-com:office:office">'
            f'<v:shape id="_x0000_i10{i}" style="width:120pt;height:60pt"/>'
            '<o:OLEObject Type="Embed" ProgID="Visio.Drawing.15"/>'
            '</w:object>'))
        _run(d.add_paragraph(), '正文内容若干。' * 8)
    d.save(path)


BUILTIN = [
    ('工作量清单（假标题）', corpus_worklist),
    ('封面+自带目录+页眉', corpus_cover_and_toc),
    ('五级标题+表格', corpus_five_levels),
    ('有序无序混排', corpus_mixed_lists),
    ('纯正文无标题', corpus_no_headings),
    ('超宽图片', corpus_wide_image),
    ('OLE 嵌入对象', corpus_ole_object),
]


# --------------------------------------------------------------------------
# 不变量
# --------------------------------------------------------------------------

def counts(path):
    d = Document(path)
    body = d.element.body
    return {
        'drawings': len(list(body.iter(qn('w:drawing')))),
        'tables': len(d.tables),
        'bookmarks': len(list(body.iter(qn('w:bookmarkStart')))),
        'comments': len(list(body.iter(qn('w:commentReference')))),
    }


def xsd_error_count(path):
    """校验器报的错误条数。拿不到校验器就返回 None。

    只比条数不比元素名：校验器每个 part 只打印前 3 条，按名字做差集会因为
    截断而误报「新增违规」。"""
    if VALIDATE is None:
        return None
    out = subprocess.run([sys.executable, str(VALIDATE), str(path)],
                         capture_output=True, text=True).stdout
    return sum(int(n) for n in re.findall(r'(\d+) new error\(s\)', out))


# 我们自己扫结构，不依赖外部校验器，也不会被截断。
# 这些容器在 schema 里都是 xsd:sequence，且列出的子元素都是 maxOccurs=1。
CONTAINERS = {
    'pPr': ooxml.PPR_ORDER, 'rPr': ooxml.RPR_ORDER,
    'tblPr': ooxml.TBLPR_ORDER, 'tcPr': ooxml.TCPR_ORDER,
    'trPr': ooxml.TRPR_ORDER, 'sectPr': ooxml.SECTPR_ORDER,
}


def structural_violations(path):
    """(容器, 问题类型, 子元素) 三元组的计数。

    OOXML 的属性容器是有序序列，顺序错了 Word **静默忽略** —— 这是这个项目
    最怕的失败模式：文档能打开，格式就是没生效，没有任何报错。所以直接扫：
    子元素是不是按 schema 顺序排的、有没有重复。"""
    from collections import Counter
    W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
    out = Counter()
    with zipfile.ZipFile(path) as z:
        parts = [n for n in z.namelist()
                 if n.startswith('word/') and n.endswith('.xml')]
        for name in parts:
            try:
                root = etree.fromstring(z.read(name))
            except etree.XMLSyntaxError:
                out[(name, 'xml-broken', '')] += 1
                continue
            for cname, order in CONTAINERS.items():
                idx = {W + tg: i for i, tg in enumerate(order)}
                for el in root.iter(W + cname):
                    kids = [k.tag for k in el if k.tag in idx]
                    seen = set()
                    prev = -1
                    for k in kids:
                        if k in seen:
                            out[(cname, 'duplicate', k.split('}')[1])] += 1
                        seen.add(k)
                        if idx[k] < prev:
                            out[(cname, 'out-of-order', k.split('}')[1])] += 1
                        prev = max(prev, idx[k])
    return out



def uncaptioned_figures(path):
    """有几个图形段落后面没跟图注。

    三种图形标签都要认：`w:drawing`（现代）、`w:pict`（VML）、`w:object`
    （OLE 嵌入，如 Visio 图、公式编辑器对象）。只查前两种会漏掉一整类图。"""
    d = Document(path)
    top = list(d.element.body)

    def has_img(e):
        return any(next(e.iter(qn(tg)), None) is not None
                   for tg in ('w:drawing', 'w:pict', 'w:object'))

    def text(e):
        return ''.join(x.text or '' for x in e.iter(qn('w:t'))).strip()

    def style_id(e):
        pPr = e.find(qn('w:pPr'))
        s = pPr.find(qn('w:pStyle')) if pPr is not None else None
        return s.get(qn('w:val')) if s is not None else None

    miss = 0
    for i, el in enumerate(top):
        if el.tag != qn('w:p') or not has_img(el):
            continue
        nxt = next((k for k in top[i + 1:]
                    if k.tag == qn('w:tbl') or text(k) or has_img(k)), None)
        if nxt is None or style_id(nxt) != 'AFFigureCaption':
            miss += 1
    return miss


def heading_ratio(path):
    d = Document(path)
    ne = [p for p in d.paragraphs if p.text.strip()]
    if not ne:
        return 0.0
    h = [p for p in ne if re.match(r'^Heading \d$', p.style.name or '')]
    return len(h) / len(ne)


def check_one(name, src, tmp, verbose=False):
    """返回失败原因列表，空列表表示通过。"""
    fails = []
    out = tmp / (Path(src).stem[:40] + '_out.docx')
    r = subprocess.run([sys.executable, str(REFLOW), str(src), str(out),
                        '--style', 'company', '--no-toc'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return [f'重排失败（退出码 {r.returncode}）：{r.stdout[-200:]} {r.stderr[-300:]}']
    if 'LOST' in r.stdout:
        fails.append('完整性对照表出现 LOST')

    before, after = counts(src), counts(out)
    for k in before:
        if after[k] < before[k]:
            fails.append(f'{k} 变少了：{before[k]} → {after[k]}')

    sa, sb = structural_violations(src), structural_violations(out)
    worse = {k: (sa.get(k, 0), v) for k, v in sb.items() if v > sa.get(k, 0)}
    if worse:
        detail = '，'.join(f'{c}/{kind}/{tag} {a}→{b}'
                          for (c, kind, tag), (a, b) in list(worse.items())[:4])
        fails.append(f'属性容器结构变差（顺序或重复）：{detail}')

    ea, eb = xsd_error_count(src), xsd_error_count(out)
    if ea is not None and eb > ea:
        fails.append(f'XSD 错误条数变多：{ea} → {eb}')

    c = subprocess.run([sys.executable, str(CHECK), str(out), '--quiet'],
                       capture_output=True, text=True)
    if c.returncode != 0:
        fails.append(f'check.py 报错：{(c.stdout + c.stderr).strip()[:200]}')

    n_uncaptioned = uncaptioned_figures(out)
    if n_uncaptioned:
        fails.append(f'{n_uncaptioned} 个图形段落没有图注（w:drawing / w:pict / w:object 三种都算图）')

    cf = subprocess.run([sys.executable, str(CONFORM), str(out), '--style', 'company',
                         '--only-bad'], capture_output=True, text=True)
    if cf.returncode != 0:
        bad_lines = [l.strip() for l in cf.stdout.splitlines() if '不符合' in l][:3]
        fails.append('规范符合性不通过：' + ' / '.join(bad_lines))

    ratio = heading_ratio(out)
    if ratio > 0.35:
        fails.append(f'标题占比 {ratio:.0%}，分类失控')
    return fails


def main():
    extra_dir = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else None
    total = bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cases = []
        for name, maker in BUILTIN:
            p = tmp / f'{name}.docx'
            try:
                maker(p)
            except Exception as e:                      # Pillow 可选
                print(f'  skip  {name}（造样本失败：{e}）')
                continue
            cases.append((name, p))
        if extra_dir and extra_dir.is_dir():
            for p in sorted(extra_dir.glob('*.docx')):
                if p.name.startswith('~$') or '_out' in p.name:
                    continue
                cases.append((f'真实：{p.name[:34]}', p))

        for name, p in cases:
            total += 1
            fails = check_one(name, p, tmp)
            if fails:
                bad += 1
                print(f'  FAIL  {name}')
                for f in fails:
                    print(f'          {f}')
            else:
                print(f'  ok    {name}')

    if VALIDATE is None:
        print('  （没设 DOCX_SKILL，跳过了 XSD 增量检查）')
    print(f'\n{total - bad}/{total} 份通过')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
