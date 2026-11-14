#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查器的**负向测试**：每一类缺陷，都要证明它真的会被报出来。

一个只会说「全部符合」的检查器毫无价值 —— 它和不检查是一回事，还多给了人一份
虚假的安心。所以每加一个检查项，就在这里注入一个对应的缺陷，断言它被抓到。

注入都走 OOXML 直接格式，不是改风格包 —— 因为**直接格式是检查最容易漏掉的一层**：
样式定义看着完全正确，段落上挂个直接格式就全变了。真实文档遍地是这种东西。
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from docx import Document                                   # noqa: E402
from docx.oxml import OxmlElement                           # noqa: E402
from docx.oxml.ns import qn                                 # noqa: E402

from engine.ooxml import resolve_config                     # noqa: E402
from engine.effective import body_paragraphs                # noqa: E402
from conformance import build_report, BAD                   # noqa: E402

STYLES = ROOT / 'scripts' / 'styles'
CFG = resolve_config(STYLES, 'company')


# --------------------------------------------------------------------------
# 注入工具
# --------------------------------------------------------------------------

def _ppr(el):
    ppr = el.find(qn('w:pPr'))
    if ppr is None:
        ppr = OxmlElement('w:pPr')
        el.insert(0, ppr)
    return ppr


def set_align(el, val):
    ppr = _ppr(el)
    for old in ppr.findall(qn('w:jc')):
        ppr.remove(old)
    jc = OxmlElement('w:jc')
    jc.set(qn('w:val'), val)
    ppr.append(jc)


def set_indent(el, chars):
    ppr = _ppr(el)
    for old in ppr.findall(qn('w:ind')):
        ppr.remove(old)
    ind = OxmlElement('w:ind')
    ind.set(qn('w:firstLineChars'), str(int(chars * 100)))
    ppr.append(ind)


def set_spacing(el, **kw):
    ppr = _ppr(el)
    for old in ppr.findall(qn('w:spacing')):
        ppr.remove(old)
    sp = OxmlElement('w:spacing')
    for k, v in kw.items():
        sp.set(qn('w:' + k), str(v))
    ppr.append(sp)


def set_runs(el, size_pt=None, cjk=None, latin=None, bold=None):
    for r in el.findall(qn('w:r')):
        rpr = r.find(qn('w:rPr'))
        if rpr is None:
            rpr = OxmlElement('w:rPr')
            r.insert(0, rpr)
        if cjk or latin:
            for old in rpr.findall(qn('w:rFonts')):
                rpr.remove(old)
            f = OxmlElement('w:rFonts')
            if cjk:
                f.set(qn('w:eastAsia'), cjk)
            if latin:
                f.set(qn('w:ascii'), latin)
            rpr.insert(0, f)
        if size_pt is not None:
            for old in rpr.findall(qn('w:sz')):
                rpr.remove(old)
            sz = OxmlElement('w:sz')
            sz.set(qn('w:val'), str(int(size_pt * 2)))
            rpr.append(sz)
        if bold is not None:
            for old in rpr.findall(qn('w:b')):
                rpr.remove(old)
            b = OxmlElement('w:b')
            if not bold:
                b.set(qn('w:val'), '0')
            rpr.append(b)


def find(doc, style=None, contains=None):
    """找符合条件的段落元素。"""
    out = []
    for el in body_paragraphs(doc):
        ppr = el.find(qn('w:pPr'))
        s = ppr.find(qn('w:pStyle')) if ppr is not None else None
        sid = s.get(qn('w:val')) if s is not None else None
        txt = ''.join(t.text or '' for t in el.iter(qn('w:t')))
        if style and sid != style:
            continue
        if contains and contains not in txt:
            continue
        out.append(el)
    return out


def bads(path):
    """跑一遍检查，返回所有不符合项的「组 · 项」。"""
    rep = build_report(str(path), CFG)
    return {f'{g} · {item}' for g, item, _w, _got, st, _n in rep.rows if st == BAD}


# --------------------------------------------------------------------------
# 用例
# --------------------------------------------------------------------------

CASES = []


def case(name, expect):
    def deco(fn):
        CASES.append((name, fn, expect))
        return fn
    return deco


@case('正文被打了直接格式', ['正文 · 字号', '正文 · 中文字体', '正文 · 西文字体',
                            '正文 · 对齐', '正文 · 首行缩进'])
def _body(doc):
    el = find(doc, style='AFBody')[0]
    set_align(el, 'center')
    set_indent(el, 0)
    set_runs(el, size_pt=20, cjk='楷体', latin='Arial')


@case('标题字号被改小', ['标题 · 1 级 · 字号'])
def _h1_size(doc):
    set_runs(find(doc, style='Heading1')[0], size_pt=10.5)


@case('三级标题的加粗被抹掉', ['标题 · 3 级 · 加粗'])
def _h3_bold(doc):
    set_runs(find(doc, style='Heading3')[0], bold=False)


@case('三级标题多了段前段后', ['标题 · 3 级 · 段前', '标题 · 3 级 · 段后'])
def _h3_spacing(doc):
    set_spacing(find(doc, style='Heading3')[0], beforeLines=100, afterLines=100)


@case('正文行距被改成单倍', ['正文 · 行距'])
def _body_line(doc):
    set_spacing(find(doc, style='AFBody')[0], line=240, lineRule='auto')


@case('一级标题不再分页', ['标题 · 1 级 · 另起一页'])
def _h1_break(doc):
    # 第一个一级标题本来就允许不分页，所以要动后面的
    for el in find(doc, style='Heading1')[1:]:
        ppr = _ppr(el)
        for old in ppr.findall(qn('w:pageBreakBefore')):
            ppr.remove(old)
        b = OxmlElement('w:pageBreakBefore')
        b.set(qn('w:val'), '0')
        ppr.append(b)


@case('标题末尾多了句号', ['标题编号 · 标题行末无标点'])
def _h_punct(doc):
    el = find(doc, style='Heading2')[0]
    el.findall(qn('w:r'))[-1].findall(qn('w:t'))[-1].text += '。'


@case('标题里手写了一遍编号', ['标题编号 · 没有手写编号'])
def _h_manual_num(doc):
    el = find(doc, style='Heading2')[0]
    t = el.findall(qn('w:r'))[0].findall(qn('w:t'))[0]
    t.text = '2.1 ' + (t.text or '')


@case('无序列表句尾丢了句号', ['无序列表 · 句尾标点'])
def _bullet_punct(doc):
    el = find(doc, style='AFBullet1')[0]
    t = el.findall(qn('w:r'))[-1].findall(qn('w:t'))[-1]
    t.text = (t.text or '').rstrip('。')


@case('无序列表缩进没了', ['无序列表 · 格式 · 首行缩进'])
def _bullet_indent(doc):
    set_indent(find(doc, style='AFBullet1')[0], 0)


@case('表名字号变大', ['表注 · 表名 · 字号'])
def _cap_size(doc):
    set_runs(find(doc, style='AFTableCaption')[0], size_pt=16)


@case('表名不居中', ['表注 · 表名 · 对齐'])
def _cap_align(doc):
    set_align(find(doc, style='AFTableCaption')[0], 'left')


@case('表名编号写成了「表1」', ['表注 · 表注编号'])
def _cap_num(doc):
    el = find(doc, style='AFTableCaption')[0]
    for r in el.findall(qn('w:r'))[1:]:
        el.remove(r)
    el.findall(qn('w:r'))[0].findall(qn('w:t'))[0].text = '表1 范围'


@case('封面日期写成了「2026.7」', ['封面 · 日期格式'])
def _cover_date(doc):
    for el in find(doc, style='AFCoverMeta'):
        txt = ''.join(t.text or '' for t in el.iter(qn('w:t')))
        if '年' in txt:
            for r in el.findall(qn('w:r'))[1:]:
                el.remove(r)
            el.findall(qn('w:r'))[0].findall(qn('w:t'))[0].text = '2026.7'
            return


@case('目录标题不居中', ['目录 · 「目录」标题 · 对齐'])
def _toc_align(doc):
    set_align(find(doc, style='AFTOCTitle')[0], 'left')


@case('页边距被改窄', ['页面 · 左边距'])
def _margin(doc):
    for s in doc.sections:
        s.left_margin = s.left_margin.__class__(int(2.0 * 360000))


@case('表格压出版心', ['版心 · 表格不超版心'])
def _wide_table(doc):
    # A3 上做的表原样粘到 A4 —— tblW 还写着 100%，列宽却是死的磅数
    grid = doc.tables[0]._tbl.find(qn('w:tblGrid'))
    for g in grid.findall(qn('w:gridCol')):
        g.set(qn('w:w'), '4000')


@case('图片压出版心', ['版心 · 图片不超版心'])
def _wide_image(doc):
    ns = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
    for ext in doc.element.body.iter(ns + 'extent'):
        ext.set('cx', str(30 * 360000))
        return


def main():
    src = Path(tempfile.mkdtemp()) / 'base.docx'
    subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build.py'),
                    str(HERE / 'fixture_standard.md'), str(src),
                    '--style', 'company', '--no-conformance'],
                   check=True, capture_output=True)

    base_bad = bads(src)
    if base_bad:
        print(f'★ 干净文档就有 {len(base_bad)} 条不符合，先修这个：')
        for b in sorted(base_bad):
            print('   ', b)
        return 1

    fails = 0
    for name, fn, expect in CASES:
        p = src.parent / f'{abs(hash(name))}.docx'
        shutil.copy(src, p)
        doc = Document(str(p))
        fn(doc)
        doc.save(str(p))
        got = bads(p)
        missed = [e for e in expect if e not in got]
        if missed:
            fails += 1
            print(f'  ★ {name}')
            print(f'     没报出来：{missed}')
            print(f'     实际报了：{sorted(got) or "什么都没报"}')
        else:
            print(f'  ✓ {name}  →  {len(got)} 条')
    print(f'\n{len(CASES) - fails}/{len(CASES)} 类缺陷能被抓到')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
