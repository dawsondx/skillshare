#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标题层级自动提升。

很多 Markdown 不从 `#` 开始 —— 大模型常把 `#` 留给文档标题、正文从 `##` 起；
从别处复制的片段可能整段是 `###`。照字面映射的话新文档就没有一级标题：目录
塌陷、章节编号从 1.1 开始、一级标题的分页和字号规则全部落空。

规则：把最浅的一级提到 1，其余同步平移，**相对层级不变**。
中间的空档保留 —— `##` `####` 提升后是 1 / 3，因为那可能是作者有意的层级。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
from engine.parse import parse_markdown, promote_headings   # noqa: E402

CASES = [
    ('从 # 开始（不该动）',
     '# 一\n\n正文\n\n## 一点一\n\n### 一点一点一\n',
     [1, 2, 3], 0),

    ('从 ## 开始',
     '## 一\n\n正文\n\n### 一点一\n\n#### 一点一点一\n',
     [1, 2, 3], 1),

    ('从 ### 开始',
     '### 一\n\n正文\n\n#### 一点一\n\n##### 一点一点一\n',
     [1, 2, 3], 2),

    ('从 #### 开始，只有两级',
     '#### 甲\n\n正文\n\n##### 乙\n',
     [1, 2], 3),

    ('混用但含 #（不该动）',
     '# 一\n\n### 跳到三级\n\n## 二级\n',
     [1, 3, 2], 0),

    ('从 ## 开始且中间跳级（平移但保留空档）',
     '## 一\n\n#### 跳过三级\n\n## 二\n',
     [1, 3, 1], 1),

    ('只有一个标题',
     '### 唯一的标题\n\n正文\n',
     [1], 2),

    ('没有标题',
     '就是一段正文，没有任何标题。\n',
     [], 0),

    ('同级并列',
     '## 甲\n\n## 乙\n\n## 丙\n',
     [1, 1, 1], 1),
]


def main():
    bad = 0
    for note, src, want_levels, want_shift in CASES:
        _meta, blocks = parse_markdown(src)
        shift, _top = promote_headings(blocks)
        got = [b['level'] for b in blocks if b['type'] == 'heading']
        ok = got == want_levels and shift == want_shift
        if ok:
            print(f'  ok    {note:28} 层级 {got}  提升 {shift}')
        else:
            bad += 1
            print(f'  FAIL  {note}')
            print(f'        期望 层级 {want_levels} 提升 {want_shift}')
            print(f'        实际 层级 {got} 提升 {shift}')

    print(f'\n{len(CASES) - bad}/{len(CASES)} 通过')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()

