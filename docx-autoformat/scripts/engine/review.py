#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""**判不了的交给智能体判。**

这个 skill 是给智能体调用的，不是给人敲命令行的。那就意味着：凡是规则做不可靠的
判断，都不该硬猜 —— 应该把**判断题连同上下文**交出去，让读得懂中文的那一方来定，
再把裁决喂回来执行。

## 为什么必须这样

有一类判断，**在 OOXML 层面根本没有可区分的特征**。实测同一份文档里这两组：

    [heading 4] 工作底图上传                        ← 用户说：这是真标题
    [heading 5] 工作底图数据模板制定及下载  2.00
    [heading 5] 工作底图导入校验          2.00
    [heading 5] 导入日志记录              1.50

    [heading 4] 影像、照片样本的更新与维护            ← 用户说：这是工作量清单
    [heading 5] TIFF、IMG等多类型影像样本自动、批量读取  1.50
    [heading 5] PNG等类型的举证照片样本上传        1.00
    [heading 5] 影像样本格式及元数据的自动检查和校验  2.00

同样的样式、同样带制表符、同样带工时数、同样的缩进、同样成串出现。**没有任何
结构特征能把它们分开** —— 区别只在语义：前者是功能模块的层级划分，后者是把一个
模块拆成的工作条目。加再多规则也判不出来，只会在两边来回翻车（这个坑来回踩过
两次：先是 535 个假标题，改完又把真标题削掉了）。

## 协议

    python3 scripts/reflow.py 原文.docx --review-plan plan.json   # 出判断题
    …智能体读 plan.json，逐条填 decision，写成 decisions.json…
    python3 scripts/reflow.py 原文.docx 输出.docx --decisions decisions.json

`plan.json` 每条给：**问题类型、可选答案、默认值、足够判断的上下文**。
智能体只需要把 `decision` 填上。没填的按 `default` 走 —— 所以这一步**可以跳过**，
跳过就是现在的行为，不会更糟。

## 定位靠内容指纹，不靠段号

段号会因为「删了几个空段落」「插了目录」整体平移，跨运行对不上。所以每条用
**首项文字的哈希**做 id：文字没变，id 就没变，plan 可以复用、可以手工编辑。
"""

import hashlib
import json
import re


def _fid(text, kind):
    """内容指纹。同一段文字在同一类问题下永远是同一个 id。"""
    h = hashlib.sha1(f'{kind}|{re.sub(chr(92) + "s+", "", text)[:60]}'.encode('utf-8'))
    return f'{kind}-{h.hexdigest()[:8]}'


def build_plan(roles, feats, section_of):
    """扫出所有「规则判不可靠」的地方，做成判断题。

    `section_of(i)` 给出第 i 段的章节路径，用来让智能体知道这段在文档的哪个位置。
    """
    items = []
    n = len(roles)

    # ---- 1. 成串的带制表符标题：是章节标题，还是工作量清单？ ----------
    i = 0
    while i < n:
        if not (roles[i].get('why') == 'heading-with-tab'
                or (roles[i]['role'] == 'heading' and roles[i].get('tabbed'))):
            i += 1
            continue
        j = i
        while j < n and (roles[j].get('why') == 'heading-with-tab'
                         or (roles[j]['role'] == 'heading' and roles[j].get('tabbed'))
                         or roles[j]['role'] == 'empty'):
            j += 1
        run = [k for k in range(i, j) if roles[k]['role'] != 'empty']
        if len(run) >= 2:
            head = feats[run[0]]['text'].strip()
            items.append({
                'id': _fid(head, 'tabbed'),
                'question': '这一串是章节标题，还是工作量清单的条目？',
                'options': ['heading', 'list'],
                'default': 'list',
                'why': '两者在 OOXML 里没有任何可区分的特征 —— 同样的样式、'
                       '同样带制表符和工时数、同样成串出现。只能看内容。',
                'hint': '判据参考：条目之间是并列的工作项（→ list），'
                        '还是功能模块的层级划分、下面各自还有说明（→ heading）。',
                'section': section_of(run[0]),
                'count': len(run),
                'samples': [feats[k]['text'].strip()[:44] for k in run[:6]],
                'decision': None,
            })
        i = max(j, i + 1)

    # ---- 2. 孤立短标签：漏标的标题，还是该删的残留？ ------------------
    for k in range(n):
        if not roles[k].get('orphan_label'):
            continue
        items.append({
            'id': _fid(feats[k]['text'], 'orphan'),
            'question': '夹在两个标题之间的这个短标签，是什么？',
            'options': ['heading', 'body', 'delete'],
            'default': 'body',
            'why': '它不是句子（没有谓语），后面也不跟属于它的内容。'
                   '可能本该是个标题，也可能是写了一半忘了删。',
            'section': section_of(k),
            'count': 1,
            'samples': [feats[k]['text'].strip()[:44]],
            'decision': None,
        })

    # ---- 3. 疑似重复词：手误，还是合法的动词重叠？ --------------------
    for k in range(n):
        for w in roles[k].get('repeat_maybe') or []:
            items.append({
                'id': _fid(feats[k]['text'] + w, 'repeat'),
                'question': f'「{w}」连着出现两遍，是手误吗？',
                'options': ['typo', 'ok'],
                'default': 'ok',
                'why': '中文的动词重叠是能产的（研究研究＝稍微研究一下），'
                       '判断要看这个词在句子里是名词还是动词 —— 那是语义。',
                'section': section_of(k),
                'count': 1,
                'samples': [feats[k]['text'].strip()[:60]],
                'decision': None,
            })
    return items


def load_decisions(path):
    """读裁决。接受两种写法：完整的 plan（带 decision 字段）或 {id: 答案}。"""
    if not path:
        return {}
    data = json.loads(open(path, encoding='utf-8').read())
    if isinstance(data, dict):
        return {k: v for k, v in data.items() if v}
    return {it['id']: it['decision'] for it in data
            if isinstance(it, dict) and it.get('decision')}


def apply_decisions(roles, feats, decisions):
    """把裁决盖回分类结果。返回改了几条。

    盖回去而不是重算 —— 智能体只回答了「这一串是什么」，段落层面的其余判断
    （层级、编号、标点）仍然由引擎按规则做。
    """
    if not decisions:
        return 0
    changed = 0
    n = len(roles)

    # 制表符串
    i = 0
    while i < n:
        if not (roles[i].get('why') == 'heading-with-tab'
                or (roles[i]['role'] == 'heading' and roles[i].get('tabbed'))):
            i += 1
            continue
        j = i
        while j < n and (roles[j].get('why') == 'heading-with-tab'
                         or (roles[j]['role'] == 'heading' and roles[j].get('tabbed'))
                         or roles[j]['role'] == 'empty'):
            j += 1
        run = [k for k in range(i, j) if roles[k]['role'] != 'empty']
        if run:
            d = decisions.get(_fid(feats[run[0]]['text'].strip(), 'tabbed'))
            if d == 'heading':
                for k in run:
                    if roles[k]['role'] != 'heading':
                        lv = roles[k].get('was_heading') or 1
                        roles[k] = {'role': 'heading', 'level': lv,
                                    'why': 'agent-review'}
                        changed += 1
            elif d == 'list':
                for k in run:
                    if roles[k]['role'] == 'heading':
                        roles[k] = {'role': 'body', 'why': 'heading-with-tab',
                                    'was_heading': roles[k].get('level')}
                        changed += 1
        i = max(j, i + 1)

    # 孤立短标签
    for k in range(n):
        if not roles[k].get('orphan_label'):
            continue
        d = decisions.get(_fid(feats[k]['text'], 'orphan'))
        if d == 'heading':
            roles[k] = {'role': 'heading', 'level': None, 'why': 'agent-review'}
            changed += 1
        elif d == 'delete':
            roles[k] = {'role': 'empty', 'why': 'agent-review'}
            changed += 1
    return changed
