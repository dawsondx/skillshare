#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""有序列表的**逻辑层级**、**分组**、**句尾标点**。

规范要求输出统一成 `（1）` / `1）` / `①` 三级。难的不是写出这三个符号 —— 那是
`numbering.xml` 的事 —— 而是先搞清楚每一项**在文档逻辑里是第几级**。

原文给不出这个答案：

* **`w:ilvl` 不可靠。** 它是「这一项在它自己那套编号定义里的第几级」，不是文档
  逻辑层级。实测一份文档里 `1）空间单元表` 是 `ilvl=0`，但它明明嵌在 `（1）` 下面。
* **缩进不可靠，甚至是反的。** 同一份文档里父项 `（1）` 首行缩进 2 字符，子项
  `1）` 缩进 0 —— 子项比父项还靠左。
* **写死形态表不可靠。** 「`（1）`＝一级」在这份文档成立，但国标写法是
  `一、→（一）→1.→（1）→①`，`1.` 在外、`（1）` 在内，正好相反。写死表迟早判反。

所以这里用**夹住关系**定级：

    （1）假设当前底图…        ┐
        1）空间单元表          │  1）和 2）出现在（1）和（2）之间
        2）版本表              │  → 能夹住别人的是父，被夹住的是子
    （2）当底图变更…          ┘

这是纯结构判断，不依赖任何书写约定，对上面两种相反的约定都成立。
"""

import re

# 每种记号形态：名字 + 匹配式 + 取号码的组号。
# `num_dot` 收得最紧：两位以内、后面不能再跟数字 —— 否则「1.5 倍行距」
# 「2026.10 月完成」会被当成列表项。
MARKER_FORMS = (
    ('paren_num', re.compile(r'^\s*[（(]\s*(\d{1,3})\s*[）)]\s*'), 1),      # （1）
    ('num_paren', re.compile(r'^\s*(\d{1,3})\s*[）)]\s*'), 1),             # 1）
    ('circled', re.compile(r'^\s*([①-⑳])\s*'), 1),               # ①
    ('paren_cjk', re.compile(r'^\s*[（(]\s*([一二三四五六七八九十]+)\s*[）)]\s*'), 1),  # （一）
    ('cjk_dun', re.compile(r'^\s*([一二三四五六七八九十]+)\s*[、]\s*'), 1),   # 一、
    ('num_dot', re.compile(r'^\s*(\d{1,2})\s*[.．]\s*(?=[^\d\s])'), 1),     # 1.
)

# lvlText 长什么样 → 算哪种形态。自动编号的项正文里没有记号，只能从定义里读。
LVLTEXT_FORMS = (
    (re.compile(r'^[（(]\s*%\d\s*[）)]$'), 'paren_num'),
    (re.compile(r'^%\d\s*[）)]$'), 'num_paren'),
    (re.compile(r'^%\d\s*[.．]$'), 'num_dot'),
    (re.compile(r'^%\d$'), None),        # 光一个 %1，得看 numFmt 才知道
)

CJK_NUM = {'一': 1, '二': 2, '三': 3, '四': 4, '五': 5,
           '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}

# **行末是冒号（或破折号）→ 这一项是引导语**，在引出下面的内容，本身没讲完。
# 注意是「冒号在最末尾」，不是「句子里有冒号」——
#     工作安排：            ← 引导语，下面跟着表格；它不加句号
#     时间安排：2026年10月   ← 冒号后面有内容，这一项自己讲完了；它要加句号
LEAD_IN_ENDINGS = ('：', ':', '——', '—', '－')
# 行末已经是句末标点了，不能再叠一个句号
TERMINAL_ENDINGS = ('。', '？', '?', '！', '!', '…', '.')

MAX_LEVELS = 3


def parse_marker(text):
    """认出手打的记号 -> (形态名, 号码, 记号长度)。认不出返回 (None, None, 0)。"""
    for name, rx, gi in MARKER_FORMS:
        m = rx.match(text)
        if not m:
            continue
        raw = m.group(gi)
        if name == 'circled':
            num = ord(raw) - 0x245F
        elif raw.isdigit():
            num = int(raw)
        else:
            num = CJK_NUM.get(raw, 0)
        # 记号后面必须还有内容，否则「（1）」孤零零一行不是列表项
        if not text[m.end():].strip():
            return None, None, 0
        return name, num, m.end()
    return None, None, 0


def form_from_lvltext(lvl_text, num_fmt=None):
    """自动编号项的形态，从它那一级的 lvlText 反推。"""
    if not lvl_text:
        return None
    s = lvl_text.strip()
    for rx, name in LVLTEXT_FORMS:
        if rx.match(s):
            if name is not None:
                return name
            return 'circled' if (num_fmt or '').startswith('decimalEnclosedCircle') \
                else 'num_dot'
    return None


def order_forms(seq):
    """按夹住关系给形态排序，返回 [外层形态, 次外层, …]。

    `seq` 是这个列表区里按文档顺序排下来的形态名。

    判据：**A 的两个项之间夹着 B 的项 → B 比 A 深。** 反过来 A 从没被 B 夹过。
    真实文档里这个关系很干净，不会出现互相夹套的矛盾；万一出现（作者自己写乱了），
    退回到「谁先出现谁在外」。
    """
    forms = []
    for f in seq:
        if f not in forms:
            forms.append(f)
    if len(forms) <= 1:
        return forms

    def contains(a, b):
        """a 的两项之间夹着 b 吗。"""
        seen_a = False
        pending_b = False
        for f in seq:
            if f == a:
                if pending_b:
                    return True
                seen_a = True
                pending_b = False
            elif f == b and seen_a:
                pending_b = True
        return False

    # 深度 = 被多少种形态夹住
    depth = {f: sum(1 for g in forms if g != f and contains(g, f)) for f in forms}
    first = {f: seq.index(f) for f in forms}
    return sorted(forms, key=lambda f: (depth[f], first[f]))


def assign(items):
    """给一个列表区里的有序项定级、分组、定标点。

    `items` 是 dict 的列表，每个至少要有：
        form      记号形态名（认不出就是 None）
        num       记号里的号码（认不出就是 None）
        num_id    原文自动编号的 numId（没有就是 None）
        text      去掉记号后的正文
        gap_before 这一项和上一项之间是不是夹了别的内容（正文/图/表）

    原地写回三个键：level（0 起）、group（同组共用一个编号实例）、no_punct。
    """
    if not items:
        return

    order = order_forms([it['form'] for it in items if it['form']])
    rank = {f: i for i, f in enumerate(order)}

    for it in items:
        lv = rank.get(it['form'], 0)
        it['level'] = min(lv, MAX_LEVELS - 1)

    # ---- 分组 --------------------------------------------------------
    # 同一个列表区里也可能有好几组。三个信号任一命中就算新一组：
    #   1. 号码严格变小（作者写了 (3) 之后又写 (1) —— 他在重启）
    #   2. 原文自动编号换了实例（作者点过「重新开始编号」）
    #   3. 形态第一次出现
    # 用「严格变小」而不是「小于等于」：原文写成 (1)(2)(2)(3) 是作者手误重号，
    # 不重启反而顺手修正成 (1)(2)(3)(4)；用 ≤ 会把笔误固化成一串 (1)。
    gid = 0
    last_num = {}
    last_numid = {}
    for it in items:
        lv = it['level']
        new_group = False
        if it['num'] is not None and lv in last_num and it['num'] < last_num[lv]:
            new_group = True
        if it['num_id'] is not None and lv in last_numid \
                and it['num_id'] != last_numid[lv]:
            new_group = True
        if new_group:
            gid += 1
            # 上级重启，下级跟着清账，否则下一组的子项会接着上一组数
            for k in list(last_num):
                if k >= lv:
                    last_num.pop(k, None)
                    last_numid.pop(k, None)
        it['group'] = gid
        if it['num'] is not None:
            last_num[lv] = it['num']
        if it['num_id'] is not None:
            last_numid[lv] = it['num_id']

    # ---- 每一项该不该有句号 --------------------------------------------
    # **判据在每一项自己身上：它讲完了没有。**
    #
    #   工作安排                  ← 后面跟着一张表，那张表是它的内容 → 没讲完
    #   工作内容：                ← 冒号收尾，同理 → 没讲完
    #   时间安排：2025年9月        ← 后面直接是下一个同级项 → 讲完了，加句号
    #
    # 「后面跟着属于它的内容」比「冒号收尾」更根本 —— 冒号只是它的一种写法，
    # 作者常常不写。早先只认冒号，「工作安排」这种就漏了；再早先按整组一票否决，
    # 把「时间安排：2025年9月」这种讲完了的也一起按住了。
    #
    # 这条同时取代了原来的「标题式 vs 枚举式」：所谓标题式，本来就是
    # 「每一项后面都跟着自己的内容」。两套判据合成一套，少一个会打架的地方。
    # 落在**组边界**上的那段正文是分组引导语（「第二阶段：核心功能开发」），
    # 不是上一项的内容。不排掉的话，每组最后一项都会被误判成引导语 ——
    # 实测 13 条六十多字的完整句子因此丢了句号。
    #
    # 判据：下一个同级项跟它**不是同一组**，中间那段就是分隔用的。
    # 组里最后一项后面没有同级项可比，无从判断，保持原样。
    by_level = {}
    for it in items:
        by_level.setdefault(it['level'], []).append(it)
    for bucket in by_level.values():
        for cur, nxt in zip(bucket, bucket[1:]):
            if cur.get('gap_after') and nxt['group'] != cur['group']:
                cur['gap_after'] = False

    for it in items:
        s = it['text'].rstrip()
        lead = s.endswith(LEAD_IN_ENDINGS) or bool(it.get('gap_after'))
        it['lead_in'] = lead
        it['heading_like'] = lead
        # no_punct 只回答「该不该有」，**不回答「有没有」**。两件事混在一个
        # 标志里闯过大祸：调用方看到它就去剥行末标点，原文写对的 69 条句号
        # 被一条条抹掉，而分类日志里一切正常。
        # 「已经有句号 / 问号」交给 unify_list_ending，它本来就会保留。
        it['no_punct'] = lead
