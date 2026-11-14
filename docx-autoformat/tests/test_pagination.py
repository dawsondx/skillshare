#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分页孤行测试：表题会不会被单独留在上一页的最后一行？

表题在表格上方、图注在图片下方。如果分页正好落在它们中间，就会出现
「表 3-1 里程碑安排」孤零零挂在一页底部、表格在下一页开头 —— 这是中文
文档排版里最常见也最难看的毛病之一。

防线是 w:keepNext（与下段同页）：
  * 表题段落设 keepNext → 表题和表格绑在一起
  * 图片段落设 keepNext → 图和图注绑在一起（OOXML 没有 keepPrev，
    所以只能从图片那一侧往下绑）

但"设了属性"和"真的有效"是两件事，尤其 keepNext 后面跟的是表格而不是
段落。所以这个测试用递增的填充文本，把表题推到页面的每一个位置，逐个
转 PDF 检查表题和表格首行是否落在同一页。

    python3 test_pagination.py           # 精简集（7 种分页位置）
    SLOW=1 python3 test_pagination.py    # 全量（21 种）
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / 'scripts' / 'build.py'

FILLER = ('本段为填充文字，用于把后面的表格逐步推向页面下沿，从而覆盖'
          '分页点落在表题前后的各种情况。')

DOC = """---
title: 分页孤行测试
---

# 测试章节

{filler}

Table: 里程碑安排

| 阶段 | 起止时间 | 交付物 |
| --- | --- | --- |
| 需求调研 | 2026.09-2026.10 | 需求规格说明书 |
| 概要设计 | 2026.11-2026.12 | 概要设计文档 |

表格之后的正文。

Figure: 系统架构示意

![](ARCH)

图片之后的正文。
"""

# 表题 / 表格首行 / 图注 各自的识别特征
CAP_TABLE = '里程碑安排'
FIRST_ROW = '需求调研'
CAP_FIGURE = '系统架构示意'


def page_texts(pdf):
    """-> [第1页文字, 第2页文字, ...]"""
    out = subprocess.run(['pdftotext', '-layout', str(pdf), '-'],
                         capture_output=True, text=True)
    return out.stdout.split('\f')


def page_of(pages, needle):
    for i, t in enumerate(pages):
        if needle in t:
            return i
    return -1


def image_pages(pdf):
    """图片实际落在哪些页 —— 用 pdfimages 而不是 pdftotext。

    第一版这里用的是「图注是不是某页的第一行」，结果 9/21 全部误报：
    图片在 PDF 里没有文字，pdftotext 提取时那一行是空的，于是图注天然
    就成了该页的"第一行"。测试自己有 bug 和被测代码有 bug 一样致命。"""
    out = subprocess.run(['pdfimages', '-list', str(pdf)],
                         capture_output=True, text=True)
    pages = set()
    for line in out.stdout.splitlines()[2:]:
        parts = line.split()
        if parts and parts[0].isdigit():
            pages.add(int(parts[0]) - 1)      # pdfimages 从 1 开始
    return pages


def _fallback_png(path, w, h):
    """没有 Pillow 时用的最小 PNG。

    Pillow 是**可选**依赖 —— 测试不能因为它缺席就崩掉，那会让「跑一遍全套」
    在干净环境里直接红掉，用户以为 skill 装坏了。这里手写一张 1x1 的 PNG，
    再靠 Word 端的 width= 参数拉伸到需要的尺寸；测的是排版逻辑，
    图里画的是什么无所谓。
    """
    import struct
    import zlib

    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    raw = b'\x00' + bytes((200, 216, 232))
    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw))
           + chunk(b'IEND', b''))
    Path(path).write_bytes(png)
    return w, h


def make_arch(path):
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return _fallback_png(path, 900, 380)
    im = Image.new('RGB', (900, 380), (247, 250, 253))
    d = ImageDraw.Draw(im)
    for i in range(3):
        y = 40 + i * 110
        d.rounded_rectangle([40, y, 860, y + 80], radius=10,
                            fill=(210, 228, 248), outline=(60, 95, 150), width=3)
    im.save(path, dpi=(150, 150))


def main():
    if not all(shutil.which(x) for x in ('soffice', 'pdftotext', 'pdfimages')):
        print('SKIP：需要 LibreOffice + pdftotext + pdfimages')
        return 0

    bad = 0
    checked = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        arch = tmp / 'arch.png'
        make_arch(arch)

        # 填充段数扫过分页点前后。全量 21 种较慢（每种都要跑一次
        # LibreOffice），日常回归取精简集，SLOW=1 时跑全量。
        import os
        cases = range(6, 27) if os.environ.get('SLOW') else (6, 9, 12, 15, 18, 21, 24)
        for n in cases:
            md = tmp / f'case{n}.md'
            md.write_text(
                DOC.format(filler='\n\n'.join([FILLER] * n)).replace('ARCH', arch.name),
                encoding='utf-8')
            docx = tmp / f'case{n}.docx'
            r = subprocess.run([sys.executable, str(BUILD), str(md), str(docx),
                                '--style', 'cn-standard'],
                               capture_output=True, text=True)
            if r.returncode != 0:
                print(f'  FAIL  n={n} 生成失败：{r.stderr[:160]}')
                bad += 1
                continue
            subprocess.run(['soffice', '--headless', '--convert-to', 'pdf',
                            str(docx), '--outdir', str(tmp)],
                           capture_output=True, timeout=120)
            pdf = tmp / f'case{n}.pdf'
            if not pdf.exists():
                print(f'  FAIL  n={n} 转 PDF 失败')
                bad += 1
                continue

            pages = page_texts(pdf)
            checked += 1
            cap_p = page_of(pages, CAP_TABLE)
            row_p = page_of(pages, FIRST_ROW)
            fig_p = page_of(pages, CAP_FIGURE)

            if cap_p < 0 or row_p < 0:
                print(f'  FAIL  n={n} 找不到表题或表格内容')
                bad += 1
            elif cap_p != row_p:
                print(f'  FAIL  n={n} 表题在第 {cap_p + 1} 页，表格首行在第 '
                      f'{row_p + 1} 页 —— 表题成了孤行')
                bad += 1

            # 图注：图在上、注在下，两者必须同页
            if fig_p >= 0:
                imgs = image_pages(pdf)
                if imgs and fig_p not in imgs:
                    print(f'  FAIL  n={n} 图注在第 {fig_p + 1} 页，图片在第 '
                          f'{sorted(p + 1 for p in imgs)} 页 —— 图和图注被拆开')
                    bad += 1

    print(f'\n扫描 {checked} 种分页位置，{"未发现孤行" if not bad else str(bad) + " 处孤行"}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
