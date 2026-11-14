#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""段落 → 页码。

**页码在 .docx 里不存在。** 它是 Word 打开文档时按字体、行距、页边距、图片尺寸
现算出来的，文件里一个字节都没存。想知道「这句话在第几页」，只有一条路：
真的排一遍版。这里用 LibreOffice 转成 PDF，再把每页的文字读回来，拿段落去对。

**为什么必须给页码。** 检查报告里写「第 137 段疑似有问题」等于没写 —— 用户手里
是一份 Word，他没法数到第 137 段。写「第 35 页，2.3.1 那一节，『……』这句」他
三秒就能翻到。定位信息不精确，报告就没人看。

对不上的时候退回章节路径（「第 2 章 / 2.3 / 2.3.1」），那个不依赖渲染，永远有。
"""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

# 拿多少个字去页面里找。太短会撞车（「工作安排」满篇都是），
# 太长会因为换行、连字、软回车对不上。
PROBE_CHARS = 14
MIN_PROBE = 6


def available():
    """转 PDF 的两个外部工具在不在。"""
    return bool(shutil.which('soffice') and shutil.which('pdftotext'))


ROMAN = 'ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ'
ROMAN_ASCII = set('ivxlcdmIVXLCDM')


def _page_label(raw_page):
    """从一页的文字里认出**文档自己印的页码**。

    报告里写「第 137 页」得跟用户手里那本对得上 —— 而 PDF 的物理页序号
    和文档印出来的页码**不是一回事**：封面不编号、目录用 Ⅰ Ⅱ Ⅲ、正文才从 1 起。
    按物理序号写，用户翻到的是另一页。

    页码是 Word 现算的 PAGE 域，文件里没存。但它**印在页脚上** —— 渲染成 PDF
    之后就是实实在在的文字，直接读回来就行，比自己按分节推算可靠得多。

    返回 (标签, 类型)。认不出页码的（封面那种）返回 (None, 'none')。
    """
    lines = [x.strip() for x in raw_page.splitlines() if x.strip()]
    if not lines:
        return None, 'none'
    # 页脚在最后，但后面可能还跟着孤零零的批注编号之类，往回找两行
    for s in reversed(lines[-3:]):
        if s.isdigit() and len(s) <= 4:
            return s, 'arabic'
        if all(c in ROMAN for c in s):
            return s, 'roman'
        if len(s) <= 6 and all(c in ROMAN_ASCII for c in s):
            return s.upper(), 'roman'
    return None, 'none'


def page_labels(docx_path, timeout=600):
    """每一物理页对应的**文档自己的页码标签**。

    返回 [(标签, 类型)]，下标 0 = 第 1 张物理页。
    """
    raw = _raw_pages(docx_path, timeout)
    return [_page_label(x) for x in raw]


def _raw_pages(docx_path, timeout=600):
    """转 PDF 后每页的原始文字（保留换行，页脚才认得出来）。"""
    if not available():
        return []
    tmp = Path(tempfile.mkdtemp())
    try:
        subprocess.run(['soffice', '--headless', '--convert-to', 'pdf',
                        '--outdir', str(tmp), str(docx_path)],
                       capture_output=True, timeout=timeout)
        pdfs = list(tmp.glob('*.pdf'))
        if not pdfs:
            return []
        txt = subprocess.run(['pdftotext', '-layout', str(pdfs[0]), '-'],
                             capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.TimeoutExpired, OSError):
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return txt.split('\f')


def page_texts(docx_path, timeout=600):
    """把文档转成 PDF，返回每页的文字（下标 0 = 第 1 页）。"""
    if not available():
        return []
    tmp = Path(tempfile.mkdtemp())
    try:
        subprocess.run(['soffice', '--headless', '--convert-to', 'pdf',
                        '--outdir', str(tmp), str(docx_path)],
                       capture_output=True, timeout=timeout)
        pdfs = list(tmp.glob('*.pdf'))
        if not pdfs:
            return []
        txt = subprocess.run(['pdftotext', '-layout', str(pdfs[0]), '-'],
                             capture_output=True, text=True, timeout=timeout).stdout
    except (subprocess.TimeoutExpired, OSError):
        return []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # pdftotext 用 \f 分页
    return [re.sub(r'\s+', '', p) for p in txt.split('\f')]


def describe(label, kind, is_first_physical=False):
    """把页码标签变成人看的定位说明。

    封面没有页码，目录是罗马数字 —— 直接写数字用户对不上，得说清是哪一部分。
    """
    if kind == 'roman':
        return f'目录 {label}'
    if kind == 'arabic':
        return f'第 {label} 页'
    return '封面' if is_first_physical else '（该页无页码）'


def locate(docx_path, paragraph_texts, timeout=600):
    """一次渲染，同时给出「每段在第几张物理页」和「每张物理页印的是几」。

    分开调用会转两遍 PDF —— 一份 150 页的文档一遍就要半分钟。
    """
    raw = _raw_pages(docx_path, timeout)
    if not raw:
        return [None] * len(paragraph_texts), []
    labels = [_page_label(x) for x in raw]
    flat = [re.sub(r'\s+', '', x) for x in raw]
    return _match(flat, paragraph_texts), labels


def _match(pages, paragraph_texts):
    out, cursor = [], 0
    for rawt in paragraph_texts:
        s = re.sub(r'\s+', '', rawt or '')
        if len(s) < MIN_PROBE:
            out.append(None)
            continue
        probe = s[:PROBE_CHARS]
        hit = None
        for start in (cursor, 0):
            for i in range(start, len(pages)):
                if probe in pages[i]:
                    hit = i
                    break
            if hit is not None:
                break
        if hit is not None:
            cursor = hit
            out.append(hit + 1)
        else:
            out.append(None)
    return out


def build(docx_path, paragraph_texts, timeout=600):
    """返回一个列表：第 i 个段落在第几页（1 起）。对不上的是 None。

    **按文档顺序单向扫描。** 「工作安排」这种词一份文档里出现几十次，
    每次都从第 1 页开始找必然全部撞到同一处。段落是顺序排下来的，页码只会
    往后走，所以用一个游标：从上一段所在的页开始找，找不到再往后翻几页。
    """
    pages = page_texts(docx_path, timeout)
    if not pages:
        return [None] * len(paragraph_texts)

    out = []
    cursor = 0
    for raw in paragraph_texts:
        s = re.sub(r'\s+', '', raw or '')
        if len(s) < MIN_PROBE:
            out.append(None)
            continue
        probe = s[:PROBE_CHARS]
        hit = None
        # 先从游标往后找；找不到再从头扫一遍（图表错位会让顺序小幅乱掉）
        for start in (cursor, 0):
            for i in range(start, len(pages)):
                if probe in pages[i]:
                    hit = i
                    break
            if hit is not None:
                break
        if hit is not None:
            cursor = hit
            out.append(hit + 1)
        else:
            out.append(None)
    return out


def section_path(styles_and_texts, index, depth=3):
    """第 index 段所处的章节路径，例如「第 2 章 / 2.3 / 2.3.1」。

    渲染不可用时用它兜底 —— 这个不依赖任何外部工具。
    """
    stack = {}
    for i, (style, text) in enumerate(styles_and_texts):
        if i > index:
            break
        m = re.match(r'^heading (\d)$', (style or '').lower())
        if m:
            lv = int(m.group(1))
            stack[lv] = text.strip()[:24]
            for k in list(stack):
                if k > lv:
                    stack.pop(k)
    return ' / '.join(stack[k] for k in sorted(stack) if k <= depth)
