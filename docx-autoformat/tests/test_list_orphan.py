#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列表的父项和它的子项不许被分页拆开。

真实反馈：第 7 页最后一行是

    ● 软包装：成功率 89%，主要失败模式是滑脱。

翻到第 8 页开头，是两个孤零零的

    ○ 真空软包。
    ○ 袋装粉体。

读者不知道这两条属于谁。这和「表名留在上一页最后一行、表格甩到下一页」
是同一类问题，只是主角换成了列表 —— 而当时 `keepNext` 只给了标题、表题和
图段落，**列表的父子关系一点保护都没有**。

做法：一个列表项，如果紧跟着它的是**更深一级**的列表项，就给它加 keepNext。

**同级兄弟项之间不加。** 那会把一长串平级条目整体绑死，几十条的列表就得
整块翻页，反而空出大半页 —— 比孤行更难看。
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import docx                                                    # noqa: E402
from docx.shared import Cm                                     # noqa: E402
from docx.oxml.ns import qn                                    # noqa: E402

ok = fail = 0


def check(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def keepnext_map(path):
    """-> [(样式名, 有没有 keepNext, 文字)]，只看列表段落。"""
    d = docx.Document(path)
    out = []
    for p in d.paragraphs:
        if not p.style.name.startswith(('AF Bullet', 'AF List')):
            continue
        pPr = p._p.find(qn('w:pPr'))
        kn = pPr is not None and pPr.find(qn('w:keepNext')) is not None
        out.append((p.style.name, kn, (p.text or '').strip()))
    return out


def main():
    tmp = Path(tempfile.mkdtemp())

    # --- 1. 生成路径（Markdown → docx）-------------------------------------
    md = tmp / 'lst.md'
    md.write_text('# 仓储物流\n\n面向电商订单的混合拣选是当前出货量最大的场景。\n\n'
                  '- 刚性规则包装：成功率已稳定在 98% 以上。\n'
                  '- 软包装：成功率 89%，主要失败模式是滑脱。\n'
                  '  - 真空软包。\n'
                  '  - 袋装粉体。\n'
                  '- 透明与高反光包装：成功率 76%，感知环节是瓶颈。\n',
                  encoding='utf-8')
    out = tmp / 'lst.docx'
    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build.py'),
                        str(md), str(out), '--style', 'company',
                        '--no-conformance'],
                       capture_output=True, text=True, timeout=300)
    check('生成跑通', r.returncode == 0, r.stderr[-200:])
    rows = keepnext_map(out)
    check('列表都排出来了', len(rows) == 5, rows)
    if len(rows) == 5:
        kept = [x for x in rows if x[1]]
        check('只有「软包装」（下面挂着子项）加了 keepNext',
              len(kept) == 1 and '软包装' in kept[0][2], [x[2] for x in kept])
        check('平级的三条都没加 —— 不许把一长串列表整块绑死',
              not rows[0][1] and not rows[4][1],
              [(x[2][:10], x[1]) for x in rows])
        check('子项自己不用加（它们是最后一层）',
              not rows[2][1] and not rows[3][1],
              [(x[2][:10], x[1]) for x in rows[2:4]])

    # --- 2. 重排路径（乱格式 docx → docx）----------------------------------
    src = tmp / 's.docx'
    d = docx.Document()
    d.add_paragraph('3 仓储物流', style='Heading 1')
    d.add_paragraph('面向电商订单的混合拣选是当前出货量最大的场景。' * 3)
    for txt, ind in (('● 刚性规则包装：成功率已稳定在 98% 以上。', 0),
                     ('● 软包装：成功率 89%，主要失败模式是滑脱。', 0),
                     ('○ 真空软包。', 0.74),
                     ('○ 袋装粉体。', 0.74),
                     ('● 透明与高反光包装：成功率 76%，感知环节是瓶颈。', 0)):
        p = d.add_paragraph(txt)
        if ind:
            p.paragraph_format.left_indent = Cm(ind)
    d.save(src)
    out2 = tmp / 'o.docx'
    r2 = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                         str(src), str(out2), '--style', 'company',
                         '--no-toc', '--no-conformance'],
                        capture_output=True, text=True, timeout=300)
    check('重排跑通', r2.returncode == 0, r2.stderr[-200:])
    check('重排也报了统计',
          bool(re.search(r'list_parent_kept=\d+', r2.stdout)),
          [x for x in r2.stdout.split(', ') if 'list_parent' in x])
    rows2 = keepnext_map(out2)
    kept2 = [x for x in rows2 if x[1]]
    check('重排路径：也只有父项加了 keepNext',
          len(kept2) == 1 and '软包装' in kept2[0][2],
          [(x[0], x[1], x[2][:12]) for x in rows2])

    # --- 3. 开关能关掉 -----------------------------------------------------
    out3 = tmp / 'off.docx'
    r3 = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build.py'),
                         str(md), str(out3), '--style', 'company',
                         '--no-conformance',
                         '--set', 'list.keep_with_children=false'],
                        capture_output=True, text=True, timeout=300)
    check('--set list.keep_with_children=false 能关掉',
          r3.returncode == 0 and not any(x[1] for x in keepnext_map(out3)),
          [(x[2][:10], x[1]) for x in keepnext_map(out3)])

    # --- 4. 三层嵌套：每一层的父项都要加 -----------------------------------
    md4 = tmp / 'deep.md'
    md4.write_text('# 标题\n\n正文。\n\n'
                   '- 一级甲\n'
                   '  - 二级甲\n'
                   '    - 三级甲\n'
                   '- 一级乙\n', encoding='utf-8')
    out4 = tmp / 'deep.docx'
    subprocess.run([sys.executable, str(ROOT / 'scripts' / 'build.py'),
                    str(md4), str(out4), '--style', 'company',
                    '--no-conformance'], capture_output=True, timeout=300)
    rows4 = keepnext_map(out4)
    kept4 = [x[2] for x in rows4 if x[1]]
    check('三层嵌套：一级甲和二级甲都加了',
          len(kept4) == 2 and '一级甲' in kept4[0] and '二级甲' in kept4[1],
          [(x[2][:8], x[1]) for x in rows4])

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
