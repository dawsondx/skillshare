#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""参考文档只定义到 N 级时，更深的标题按规律**外推**，不是压回第 N 级。

从参考文档反推格式（`inspect_docx.py`）时，`max_level` 取的是参考里出现过的
最深级别。参考只到三级、待排版文档有六级 —— 原先 `min(raw_level, max_level)`
把 4/5/6 级一律压成 3 级：三个不同层级拿到同一个编号 `2.1.1`，目录塌成一层，
交叉引用全废。实测三级参考排六级文档，输出是 `H1 H2 H3 H3 H3`。

**参考只到三级，是它自己内容没那么深，不是规范禁止四级。** 规范给的是「每级
怎么递进」这条规律，把规律续下去才叫照着规范排。

外推规则：

* 字号 —— 按已知级差继续递减，下限是正文字号（标题不该比正文小）
* 编号 —— 递进式形态每级追加一段；`（一）` 这种非递进形态沿用最后一级
* 加粗 / 字体 / 对齐 / 段前段后 —— 沿用最后一级
* 另起一页 —— 只有一级有
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import docx                                                    # noqa: E402
from docx.shared import Pt                                     # noqa: E402
from engine.ooxml import extend_heading_levels, resolve_config  # noqa: E402
import reflow                                                  # noqa: E402

ok = fail = 0


def check(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def make_ref(path, sizes=(16, 14, 12)):
    """一份只有 len(sizes) 级标题的参考文档。"""
    d = docx.Document()
    for i in (1, 2, 3):
        for lv, size in enumerate(sizes, 1):
            num = '.'.join([str(i)] + ['1'] * (lv - 1))
            p = d.add_paragraph(f'{num} 标题{lv}', style=f'Heading {lv}')
            for r in p.runs:
                r.font.size = Pt(size)
                r.bold = True
            d.add_paragraph('正文内容若干，说明本节的建设思路与技术取舍。' * 3)
    d.save(path)


def main():
    tmp = Path(tempfile.mkdtemp())

    # --- 1. 纯函数：字号、编号怎么续 --------------------------------------
    cfg = {'body': {'size_pt': 11},
           'heading': {'max_level': 3,
                       'levels': [{'size_pt': 16, 'bold': True,
                                   'page_break_before': True},
                                  {'size_pt': 14, 'bold': True},
                                  {'size_pt': 12, 'bold': True}],
                       'numbering': {'enabled': True, 'levels': [
                           {'fmt': 'decimal', 'text': '%1', 'suff': 'space'},
                           {'fmt': 'decimal', 'text': '%1.%2', 'suff': 'nothing'},
                           {'fmt': 'decimal', 'text': '%1.%2.%3',
                            'suff': 'nothing'}]}}}
    extend_heading_levels(cfg, want=6)
    lv = cfg['heading']['levels']
    check('续到 6 级', len(lv) == 6, len(lv))
    check('max_level 跟着变', cfg['heading']['max_level'] == 6,
          cfg['heading']['max_level'])
    check('字号按级差递减且不低于正文',
          [x['size_pt'] for x in lv] == [16, 14, 12, 11, 11, 11],
          [x['size_pt'] for x in lv])
    check('加粗沿用最后一级', all(x['bold'] for x in lv))
    check('另起页只给一级',
          [x.get('page_break_before', False) for x in lv]
          == [True, False, False, False, False, False],
          [x.get('page_break_before', False) for x in lv])
    check('外推的级别有标记',
          [bool(x.get('_extrapolated')) for x in lv]
          == [False, False, False, True, True, True])
    nlv = [x['text'] for x in cfg['heading']['numbering']['levels']]
    check('编号每级追加一段',
          nlv == ['%1', '%1.%2', '%1.%2.%3', '%1.%2.%3.%4',
                  '%1.%2.%3.%4.%5', '%1.%2.%3.%4.%5.%6'], nlv)
    check('记下了外推了几级',
          cfg['heading']['_extrapolated_from'] == {'given': 3, 'added': 3},
          cfg['heading'].get('_extrapolated_from'))

    # --- 2. 非递进编号形态不许硬续 ----------------------------------------
    cfg2 = {'body': {'size_pt': 12},
            'heading': {'levels': [{'size_pt': 16}, {'size_pt': 14}],
                        'numbering': {'enabled': True, 'levels': [
                            {'fmt': 'chineseCounting', 'text': '第%1章',
                             'suff': 'space'},
                            {'fmt': 'chineseCounting', 'text': '（%2）',
                             'suff': 'nothing'}]}}}
    extend_heading_levels(cfg2, want=4)
    t2 = [x['text'] for x in cfg2['heading']['numbering']['levels']]
    check('非递进形态沿用最后一级，不硬续',
          t2 == ['第%1章', '（%2）', '（%2）', '（%2）'], t2)

    # --- 3. 已定义够深的不动 -----------------------------------------------
    cfg3 = resolve_config(ROOT / 'scripts' / 'styles', 'company', [], [])
    before = len(cfg3['heading']['levels'])
    check('风格包本来就够深时不加标记',
          not cfg3['heading'].get('_extrapolated_from')
          or before >= 6, before)

    # --- 3b. 明确设的上限不许被外推顶掉 -------------------------------------
    # `max_level` 比 levels 短，说明那是有人故意设的上限。反推出来的配置里
    # max_level 恒等于 levels 长度，只有手动 --set 才会出现「上限比定义还浅」。
    # 第一版无条件把 max_level 抬到 levels 长度，把 --set heading.max_level=2
    # 悄悄改成了 9 —— 用户的明确意图被工具吞掉，而且不报错。
    capped = resolve_config(ROOT / 'scripts' / 'styles', 'company', [],
                            ['heading.max_level=2'])
    check('--set heading.max_level=2 说了算',
          capped['heading']['max_level'] == 2,
          capped['heading']['max_level'])
    check('设了上限就不做外推标记',
          not capped['heading'].get('_extrapolated_from'),
          capped['heading'].get('_extrapolated_from'))

    # --- 4. 端到端：三级参考排六级文档 -------------------------------------
    ref, spec = tmp / 'ref.docx', tmp / 'spec.json'
    make_ref(ref)
    subprocess.run([sys.executable, str(ROOT / 'scripts' / 'inspect_docx.py'),
                    str(ref), '-o', str(spec)], capture_output=True, timeout=300)
    tgt = tmp / 'tgt.docx'
    d = docx.Document()
    for ch in (1, 2):                     # 两章：避免单个 H1 被当成文档标题
        for lvl in range(1, 7):
            d.add_paragraph(f'第{ch}章第{lvl}级标题', style=f'Heading {lvl}')
            d.add_paragraph('这是正文，讲述本节内容与技术取舍。' * 4)
    d.save(tgt)
    out = tmp / 'out.docx'
    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(tgt), str(out), '--config', str(spec),
                        '--no-conformance'],
                       capture_output=True, text=True, timeout=300)
    check('重排没报错', r.returncode == 0, r.stderr[-200:])
    check('没有 clamp',
          'heading_levels_clamped' not in r.stdout,
          re.findall(r'heading_levels_clamped=\d+', r.stdout))
    o = docx.Document(out)
    got = [reflow._pstyle_name(o, p) for p in o.paragraphs
           if reflow._pstyle_name(o, p).startswith('Heading')]
    check('六级一个不少',
          got == [f'Heading {i}' for i in range(1, 7)] * 2, got)
    check('提示里说了哪几级是外推的',
          '4~6 级是按规律外推的' in r.stderr,
          [x for x in r.stderr.splitlines() if '外推' in x][:2])

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
