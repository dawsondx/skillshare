#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""环境自检 —— 拿到这个 skill 之后第一件该跑的事。

    python3 scripts/doctor.py

分三档报告：

  必需   缺了就完全跑不起来
  推荐   缺了核心功能仍然可用，只是某些环节降级
  可选   锦上添花

设计上"必需"这一档**只有一个 pip 包**。图片尺寸探测、Mermaid 渲染、PDF 预览
全部做了降级，就是为了让别人拿到之后近乎零安装就能跑通主流程。
"""

import importlib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

GREEN, YELLOW, RED, DIM, RESET = '\033[32m', '\033[33m', '\033[31m', '\033[2m', '\033[0m'
if not sys.stdout.isatty():
    GREEN = YELLOW = RED = DIM = RESET = ''


def mark(ok, level):
    if ok:
        return f'{GREEN}✓{RESET}'
    return f'{RED}✗{RESET}' if level == '必需' else f'{YELLOW}!{RESET}'


def check_module(name, import_as=None):
    try:
        m = importlib.import_module(import_as or name)
        v = getattr(m, '__version__', '')
        return True, str(v)
    except ImportError:
        return False, ''


def check_binary(name):
    p = shutil.which(name)
    return bool(p), (p or '')


def check_cjk_font():
    """有没有中文字体 —— 只影响 PDF 预览和 Mermaid 内置渲染，不影响 .docx 本身。"""
    candidates = [
        '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
        '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
        '/System/Library/Fonts/PingFang.ttc',
        'C:/Windows/Fonts/msyh.ttc',
        'C:/Windows/Fonts/simsun.ttc',
    ]
    for c in candidates:
        if Path(c).exists():
            return True, c
    if shutil.which('fc-list'):
        r = subprocess.run(['fc-list', ':lang=zh', 'file'],
                           capture_output=True, text=True)
        if r.stdout.strip():
            return True, r.stdout.split(':')[0]
    return False, ''


ROWS = [
    ('必需', 'python-docx', lambda: check_module('docx'),
     'pip install python-docx', '生成和读取 .docx，没有它什么都做不了'),
    ('推荐', 'Pillow', lambda: check_module('PIL', 'PIL'),
     'pip install Pillow',
     'Mermaid 内置绘图要用。图片尺寸探测已有纯 Python 实现，不装也不影响排版'),

    ('推荐', 'LibreOffice (soffice)', lambda: check_binary('soffice'),
     'apt install libreoffice / brew install --cask libreoffice',
     '转 PDF 抽查版面；域预更新。不装则无法自动核对排版效果'),
    ('推荐', 'pdftoppm (poppler)', lambda: check_binary('pdftoppm'),
     'apt install poppler-utils / brew install poppler',
     '把 PDF 转成图片供逐页核对'),

    ('可选', 'Graphviz (dot)', lambda: check_binary('dot'),
     'apt install graphviz / brew install graphviz',
     'Mermaid 流程图效果更好；不装会用内置渲染器'),
    ('可选', 'mermaid-cli (mmdc)', lambda: check_binary('mmdc'),
     'npm i -g @mermaid-js/mermaid-cli',
     'Mermaid 全语法（时序图/甘特图等）；体积 300MB+'),
    ('可选', 'pdftotext', lambda: check_binary('pdftotext'),
     'apt install poppler-utils', '分页孤行测试要用'),
    ('可选', 'pdfimages', lambda: check_binary('pdfimages'),
     'apt install poppler-utils', '分页孤行测试要用'),
    ('可选', '中文字体', check_cjk_font, '安装 Noto Sans CJK 或系统自带中文字体',
     '只影响 PDF 预览和 Mermaid 出图；.docx 里的字体名照写不误'),
]


def main():
    print('docx-autoformat 环境自检\n')
    missing_required = []
    width = max(len(r[1]) for r in ROWS)

    for level, name, probe, install, why in ROWS:
        ok, detail = probe()
        if not ok and level == '必需':
            missing_required.append((name, install))
        line = f'  {mark(ok, level)} [{level}] {name:<{width}}'
        if ok and detail:
            line += f'  {DIM}{detail[:44]}{RESET}'
        elif not ok:
            line += f'  {DIM}{why}{RESET}'
        print(line)
        if not ok:
            print(f'      {DIM}装：{install}{RESET}')

    # Mermaid 后端实际会用哪个
    print()
    if shutil.which('mmdc'):
        backend = 'mmdc（全语法）'
    elif shutil.which('dot'):
        backend = 'graphviz（流程图效果好）'
    else:
        ok, _ = check_module('PIL', 'PIL')
        backend = '内置渲染器（flowchart/graph）' if ok else '不可用'
    print(f'  Mermaid 将使用：{backend}')

    # 风格包
    styles = sorted(p.stem for p in (HERE / 'styles').glob('*.json')
                    if p.stem != 'base')
    print(f'  可用风格包：{", ".join(styles)}')

    print()
    if missing_required:
        print(f'{RED}缺少必需依赖，先装上：{RESET}')
        for name, install in missing_required:
            print(f'  {install}')
        print('\n（Linux 上如果提示 externally-managed-environment，'
              '加 --break-system-packages）')
        return 1

    print(f'{GREEN}必需依赖齐全，可以开始用了。{RESET}')
    print(f'{DIM}  python3 scripts/build.py 输入.md 输出.docx{RESET}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
