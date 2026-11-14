#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""错别字词表的安全性测试。

自动替换的词表有一个特有的坑：**条目会作为子串命中别的词**。

    "急待"  →  紧【急待】命    变成「紧亟待命」
    "以经"  →  所【以经】过    变成「所已经过」
    "既使"  →  【既使】用新法  变成「即使用了新方法」

这三条都是我最初写进表里、被这个测试挡下来的。所以规则是：

  **两字条目必须确认它不可能作为任何常用词的子串出现。**
  拿不准就别放进自动表，交给批注流程。

下面的 TRAPS 是「含有词表条目作为子串、但本身完全正确」的句子，一条都不
允许被改动。
"""

import json
import sys
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent.parent / 'scripts' / 'typo_rules.json'

# 这些句子里藏着词表条目的子串，但每一句本身都是对的
TRAPS = [
    '接到通知后全体人员紧急待命。',
    '所以经过反复论证，最终选定该方案。',
    '本系统既使用了关系型数据库，也使用了图数据库。',
    '把这件事当做为期一年的长期任务来抓。',
    '该指标在急待解决的问题清单中排第一。',
    '会议决定加急待办事项的处理流程。',
    '资金已经拨付到位。',
    '工程按计划推进，装配工作同步开展。',
    '公司发布了新的财务制度。',
    '数据重新整理后重新导入。',
]

# 这些是真该被改的
SHOULD_FIX = [
    ('请填写您的帐号信息', '账号'),
    ('本次工作一如继往地顺利', '一如既往'),
    ('大家迫不急待地想看到结果', '迫不及待'),
    ('系统按装完成后即可使用', '安装'),
    ('工作布署已经完成', '部署'),
]


def apply_rules(text, rules):
    # 和 proofread.py 一致：长的先匹配
    for r in sorted(rules, key=lambda x: -len(x['find'])):
        text = text.replace(r['find'], r['suggest'])
    return text


def main():
    data = json.loads(RULES_PATH.read_text(encoding='utf-8'))
    rules = data['rules']
    bad = 0

    print(f'词表共 {len(rules)} 条')

    print('\n-- 不该被改的（子串陷阱）--')
    for s in TRAPS:
        got = apply_rules(s, rules)
        if got != s:
            bad += 1
            culprits = [r['find'] for r in rules if r['find'] in s]
            print(f'  FAIL  {s}')
            print(f'        变成 {got}')
            print(f'        肇事条目：{culprits}')
        else:
            print(f'  ok    {s}')

    print('\n-- 该被改的 --')
    for s, want in SHOULD_FIX:
        got = apply_rules(s, rules)
        if want in got:
            print(f'  ok    {s}  →  {got}')
        else:
            bad += 1
            print(f'  FAIL  {s}  →  {got}（期望包含 {want}）')

    print('\n-- 两字条目的子串风险复核 --')
    short = [r['find'] for r in rules if len(r['find']) <= 2]
    print(f'  两字条目 {len(short)} 条：{" ".join(short)}')
    print('  （每加一条两字条目，都要先在 TRAPS 里补一句反例）')

    print(f'\n{"全部通过" if not bad else str(bad) + " 项失败"}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
