#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""确定的直接修，不确定的写进**检查报告**。

分工本来就有：能确定的排版问题 reflow 直接改，判不了的留给人。问题出在
**留给人的那部分只打在 stderr 上** —— 终端一关就没了，而「哪些没修、为什么
没修」恰恰是最需要留档的。

现在 reflow 会写一份结构化清单（`<输出名>.issues.json`），每条带 `todo` 标记：

* `todo=False` —— 已经改好了，列出来只是让人知道动过什么
* `todo=True`  —— 没动，机器判不了或者动了就是改内容

textcheck 读这份清单，把两类分别写进检查报告的第三、四节。

守的三件事：清单写得出来、两类分得清、报告里两节都在。
还有一条**措辞**的：已处理的项里不许出现「没有自动改」这种说法 —— 那一条
以前写着「仍然没有自动改」，而实际上紧接着的 textcheck 一处不落地改了 163 处，
读起来完全相反。
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import docx                                                    # noqa: E402
from docx.shared import Pt                                     # noqa: E402

REFLOW = ROOT / 'scripts' / 'reflow.py'
TEXTCHECK = ROOT / 'scripts' / 'textcheck.py'
ok = fail = 0


def check(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def messy(path):
    """一份既有「能确定」也有「判不了」的问题的文档。"""
    d = docx.Document()
    for ch in (1, 2, 3):
        h = d.add_paragraph(f'{ch} 概述', style='Heading 1')
        for r in h.runs:
            r.font.size = Pt(16)
            r.bold = True
        # 虚词叠用：能确定，textcheck 会改
        d.add_paragraph('本章说明建设内容。上一版的的方案已经作废，请以本版为准。')
        # 实词重复：判不了，要人裁决
        d.add_paragraph('每项工作工作安排如下表所示，需求分析阶段并行推进。')
        # 死引用：改不了
        d.add_paragraph(f'接口的详细定义详见 9.9.{ch} 节，此处不再展开。')
        d.add_paragraph('正文内容若干，说明本节的建设思路与技术取舍。' * 3)
    d.save(path)


def main():
    tmp = Path(tempfile.mkdtemp())
    src = tmp / 'messy.docx'
    messy(src)
    out = tmp / 'out.docx'

    r = subprocess.run([sys.executable, str(REFLOW), str(src), str(out),
                        '--style', 'company', '--no-toc', '--no-conformance'],
                       capture_output=True, text=True, timeout=300)
    check('重排跑通', r.returncode == 0, r.stderr[-200:])

    # --- 1. 清单文件写出来了 -----------------------------------------------
    js = out.with_suffix('.issues.json')
    check('默认写到输出文件旁边的 .issues.json', js.exists(), str(js))
    if not js.exists():
        print(f'{ok}/{ok + fail} 通过')
        return 1
    data = json.loads(js.read_text(encoding='utf-8'))
    items = data.get('items') or []
    check('清单不是空的', bool(items), items)

    done = [x for x in items if not x.get('todo')]
    todo = [x for x in items if x.get('todo')]
    check('两类都有', bool(done) and bool(todo),
          f'已处理 {len(done)} 项、待判断 {len(todo)} 项')

    # --- 2. 分类对不对 -----------------------------------------------------
    check('死引用归到「待判断」',
          any('章节号不存在' in x['head'] for x in todo),
          [x['head'] for x in todo])
    check('待判断项带样例',
          any(x.get('samples') for x in todo),
          [(x['head'], x.get('samples')) for x in todo])

    # --- 3. 措辞：已处理的项不许说「没有自动改」-----------------------------
    # 「163 处重复词」那条以前写着「仍然没有自动改」，而 textcheck 紧接着
    # 一处不落地改了。技术上对，读起来完全相反。
    bad = [x['head'] for x in done
           if any('没有自动改' in b for b in (x.get('body') or []))]
    check('已处理的项里没有「没有自动改」这种说法', not bad, bad)

    # --- 4. 报告里两节都在 -------------------------------------------------
    rep = tmp / 'report.docx'
    r2 = subprocess.run([sys.executable, str(TEXTCHECK), str(out),
                         '--report', str(rep), '--no-pages'],
                        capture_output=True, text=True, timeout=300)
    check('检查报告跑通', r2.returncode == 0, r2.stderr[-200:])
    check('自动读到了同名的 issues.json', '排版' in r2.stdout, r2.stdout.strip())

    rd = docx.Document(rep)
    heads = [p.text.strip() for p in rd.paragraphs]
    check('报告里有「排版环节已自动处理」',
          any('排版环节已自动处理' in x for x in heads),
          [x for x in heads if x.startswith(('一', '二', '三', '四'))])
    check('报告里有「排版环节需要你判断」',
          any('排版环节需要你判断' in x for x in heads),
          [x for x in heads if x.startswith(('一', '二', '三', '四'))])

    txt = '\n'.join(c.text for t in rd.tables for row in t.rows
                    for c in row.cells)
    check('待判断项的样例进了报告', '9.9.' in txt, txt[:200])
    check('样例不在说明列里重复出现',
          '样例：' not in txt, [x for x in txt.split('\\n') if '样例：' in x][:2])

    # --- 5. 显式 --issues 也认 ---------------------------------------------
    other = tmp / 'moved.json'
    other.write_text(js.read_text(encoding='utf-8'), encoding='utf-8')
    js.unlink()
    rep2 = tmp / 'report2.docx'
    r3 = subprocess.run([sys.executable, str(TEXTCHECK), str(out),
                         '--report', str(rep2), '--no-pages',
                         '--issues', str(other)],
                        capture_output=True, text=True, timeout=300)
    check('--issues 指定路径也认', r3.returncode == 0 and '排版' in r3.stdout,
          r3.stdout.strip())

    # 清单不在时不许崩
    rep3 = tmp / 'report3.docx'
    r4 = subprocess.run([sys.executable, str(TEXTCHECK), str(out),
                         '--report', str(rep3), '--no-pages'],
                        capture_output=True, text=True, timeout=300)
    check('没有清单时照常出报告', r4.returncode == 0 and rep3.exists(),
          r4.stderr[-200:])

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
