#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""样式全丢、只剩文字编号的文档，还能不能认出标题。

这是最常见的一类真实输入：文档在某个环节被「清除格式」，或者从 PDF、网页、
别的系统里粘出来 —— 所有段落都是 Normal，没有字号差异、没有加粗、没有
大纲级别。判标题只剩一条线索：文字里的编号。

**难点是单级编号 `1.` 和列表项长得一模一样。** 一份 4393 段的真实文档上，
原先的打分（短 +1、无句尾标点 +1、有数字前缀 +2）光这三项就到阈值 4，
结果 53% 的段落被判成标题：8 个真章变成 1368 个一级标题，其中大半是
「1.抓取点生成：需在开放环境下保持稳定」这种列表项，还有拍平的表格行
「1<tab>阶段1<tab>75%」。

现在的判据：

* `1.1` `2.3.4` 多级编号、`第 N 章` —— 强证据，+2
* 单级 `1.` `1）` —— 弱证据，+1（它和列表项无法区分）
* 含制表符 —— 硬否决，那是拍平的表格行
* `短标签：内容` —— 硬否决，冒号后面跟的是这一条自己的内容
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

import docx                                                   # noqa: E402
from engine.analyze import profile, classify                  # noqa: E402

ok = fail = 0


def check(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def flat_doc():
    """造一份「样式全丢」的文档：所有段落都是默认样式。"""
    d = docx.Document()
    for ch in (1, 2):
        d.add_paragraph(f'第 {ch} 章 行业概览')
        for s in (1, 2):
            d.add_paragraph(f'{ch}.{s} 研究范围与方法')
            d.add_paragraph(f'{ch}.{s}.1 风险提示')
            for k in range(1, 5):                  # 列表项：单级编号 + 冒号
                d.add_paragraph(
                    f'{k}.抓取点生成：需在开放环境下保持稳定，失败可自动回退')
            d.add_paragraph('序号\t阶段\t关键指标\t数值')   # 拍平的表格行
            for k in range(1, 4):
                d.add_paragraph(f'{k}\t阶段{k}\t力控柔顺装配\t{70 + k}%')
            d.add_paragraph('本节讨论该方向的建设内容，成本仍是首要约束。')
    return d



def test_recover_tables():
    """被拍平成制表符段落的表格，能不能还原成真表格。

    判据要严 —— 把不相干的段落并成一张表是很显眼的破坏。这里同时守正反两面：
    5 列的真表格要还原，2 列的「条目 <tab> 分数」清单**不许**动。
    """
    import tempfile
    from engine.ooxml import resolve_config
    from reflow import recover_flattened_tables

    d = docx.Document()
    d.add_paragraph('表 1-1 关键数据')
    d.add_paragraph('序号\t阶段\t关键指标\t数值\t样本量')
    for k in range(1, 4):
        d.add_paragraph(f'{k}\t阶段{k}\t力控柔顺装配\t{70 + k}%\t{300 + k}')
    d.add_paragraph('中间隔一段正文，块到此为止。')
    # 两列的能力打分清单：不该变成表格
    for name, score in (('目标检测与位姿估计', '4.0'), ('抓取点生成', '4.0'),
                        ('力控柔顺装配', '3.5'), ('多模态指令理解', '4.5')):
        d.add_paragraph(f'{name}\t{score}')
    d.add_paragraph('又一段正文。')
    # 只有两行的制表符块：太短，不敢并
    d.add_paragraph('甲\t乙\t丙')
    d.add_paragraph('丁\t戊\t己')

    cfg = resolve_config(ROOT / 'scripts' / 'styles', 'company', [], [])
    stats = {}
    made = recover_flattened_tables(d, cfg, stats)

    check('5 列的表格还原了 1 张', made == 1, f'还原了 {made} 张')
    if d.tables:
        tb = d.tables[0]
        check('行列数对', (len(tb.rows), len(tb.columns)) == (4, 5),
              f'{len(tb.rows)} 行 {len(tb.columns)} 列')
        check('表头文字对', [c.text for c in tb.rows[0].cells] ==
              ['序号', '阶段', '关键指标', '数值', '样本量'],
              [c.text for c in tb.rows[0].cells])
        check('数据行文字对', tb.rows[1].cells[2].text == '力控柔顺装配',
              tb.rows[1].cells[2].text)

    # 行首多一个制表符的清单行：切出来是三列、第一列全空。不削掉边上的空列，
    # 它就会被当成三列表格并起来 —— 实测把一段工作量清单并成了 6×3 的表。
    d3 = docx.Document()
    for name, days in (('影像样本自动批量读取', '1.50'),
                       ('举证照片样本上传', '1.00'),
                       ('元数据自动检查和校验', '2.00'),
                       ('样本条件批量删除', '0.50')):
        d3.add_paragraph(f'\t{name}\t{days}')
    check('行首带制表符的两列清单没被并成表',
          recover_flattened_tables(d3, cfg, {}) == 0,
          f'并出了 {len(d3.tables)} 张表')

    left = [p.text for p in d.paragraphs if '\t' in p.text]
    two_col = [x for x in left if x.count('\t') == 1]
    check('两列的清单行没被并成表', len(two_col) == 4, two_col)
    check('只有两行的制表符块没被并', any('甲' in x for x in left), left)

    # 关掉开关就完全不动
    d2 = docx.Document()
    d2.add_paragraph('序号\t阶段\t指标')
    for k in range(3):
        d2.add_paragraph(f'{k}\t阶段\t指标')
    cfg2 = resolve_config(ROOT / 'scripts' / 'styles', 'company', [],
                          ['table.recover_flattened=false'])
    check('--set table.recover_flattened=false 能关掉',
          recover_flattened_tables(d2, cfg2, {}) == 0)



def test_no_format_signal_extras():
    """格式被清空的文档还有三件事必须成立：

    1. 封面认得出来 —— 判据不能只有「有居中的大字」，那在无格式文档里永远为假
    2. `--list-captions` 给得出章节路径 —— 只认已套样式的标题，路径永远是空的，
       智能体只能拟出「关键数据关键数据」这种废话
    3. 正文里的手打分页符要清掉 —— 重排后分页归引擎管，留着凭空多出几十页白
    """
    from engine.ooxml import resolve_config
    from reflow import (detect_cover_region, drop_manual_page_breaks,
                        scan_captions, recover_flattened_tables)
    from engine.analyze import profile, classify
    from docx.enum.text import WD_BREAK

    cfg = resolve_config(ROOT / 'scripts' / 'styles', 'company', [], [])

    # --- 1. 无格式文档的封面 ---------------------------------------------
    d = docx.Document()
    for _ in range(6):
        d.add_paragraph('')
    d.add_paragraph('具身智能行业研究报告')
    d.add_paragraph('从技术路线到商业落地')
    for _ in range(12):
        d.add_paragraph('')
    d.add_paragraph('示例产业研究院')
    d.add_paragraph('2026.8')
    for _ in range(3):
        d.add_paragraph('')
    for i in range(1, 4):
        d.add_paragraph(f'第 {i} 章 行业概览')
        for k in range(8):
            d.add_paragraph(f'这是第 {i} 章的第 {k} 段正文，说明建设内容与取舍。')
    prof = profile(d)
    roles = classify(prof['feats'], prof['body_size_pt'], prof.get('numbering'))
    # **`d.paragraphs` 每次访问都新建一批 Paragraph 对象**，`id()` 对不上。
    # 取一次、全程用同一份 —— 之前分两次取，靠内存地址被复用偶然通过，
    # 换个环境就红。reflow 里本来就是取一次传给两个函数的。
    paras = d.paragraphs
    ids = detect_cover_region(d, paras, prof['feats'], roles,
                              prof['body_size_pt'])
    texts = {(x.text or '').strip() for x in paras if id(x) in ids}
    check('无格式文档也认得出封面区',
          '具身智能行业研究报告' in texts and '2026.8' in texts,
          sorted(x for x in texts if x)[:4])
    check('封面区不会一路吃到正文',
          not any('第 1 章' in x for x in texts), sorted(texts)[:4])

    # 反向：普通正文开头的文档不许被当成封面
    d2 = docx.Document()
    for i in range(30):
        d2.add_paragraph(f'这是第 {i} 段正文，讲的是建设内容与技术取舍，句子要够长。')
    p2 = profile(d2)
    r2 = classify(p2['feats'], p2['body_size_pt'], p2.get('numbering'))
    check('没有封面的无格式文档不会被误判',
          not detect_cover_region(d2, d2.paragraphs, p2['feats'], r2,
                                  p2['body_size_pt']))
    del paras

    # --- 2. 无样式标题也要给得出章节路径 ----------------------------------
    d3 = docx.Document()
    d3.add_paragraph('第 2 章 技术路线')
    d3.add_paragraph('2.3 感知子系统')
    d3.add_paragraph('2.3.4 关键数据')
    d3.add_paragraph('序号\t阶段\t指标\t数值')
    for k in range(1, 4):
        d3.add_paragraph(f'{k}\t阶段{k}\t抓取点生成\t{70 + k}%')
    recover_flattened_tables(d3, cfg, {})
    items = scan_captions(d3, cfg)
    sec = items[0]['context']['section'] if items else []
    check('无样式标题也能给出章节路径',
          any('技术路线' in s for s in sec) and any('感知子系统' in s for s in sec),
          sec)

    # --- 3. 正文里的手打分页符要清掉，封面/目录之前的不动 ------------------
    d4 = docx.Document()
    d4.add_paragraph('封面标题')
    d4.add_paragraph().add_run().add_break(WD_BREAK.PAGE)   # 封面之后，保留
    h = d4.add_paragraph('第 1 章 概述', style='Heading 1')
    body = d4.add_paragraph('正文一段。')
    body.add_run().add_break(WD_BREAK.PAGE)                 # 正文里，删掉
    d4.add_paragraph('正文二段。').add_run().add_break(WD_BREAK.PAGE)
    st = {}
    n = drop_manual_page_breaks(d4, cfg, st)
    check('正文里的手打分页符删掉了', n == 2, f'删了 {n} 个')
    from docx.oxml.ns import qn as _qn
    kids = list(d4.element.body)
    before_head = kids[:kids.index(h._p)]
    left = sum(1 for e in before_head for b in e.iter(_qn('w:br'))
               if b.get(_qn('w:type')) == 'page')
    check('封面之前的分页符没动', left == 1, f'剩 {left} 个')

    cfg_off = resolve_config(ROOT / 'scripts' / 'styles', 'company', [],
                             ['page.drop_manual_breaks=false'])
    d5 = docx.Document()
    d5.add_paragraph('第 1 章 概述', style='Heading 1')
    d5.add_paragraph('正文').add_run().add_break(WD_BREAK.PAGE)
    check('--set page.drop_manual_breaks=false 能关掉',
          drop_manual_page_breaks(d5, cfg_off, {}) == 0)



def main():
    d = flat_doc()
    prof = profile(d)
    feats = prof['feats']
    roles = classify(feats, prof['body_size_pt'], prof.get('numbering'))
    heads = [f['text'] for f, r in zip(feats, roles) if r['role'] == 'heading']
    got = set(heads)

    want = {'第 1 章 行业概览', '第 2 章 行业概览',
            '1.1 研究范围与方法', '1.1.1 风险提示',
            '2.2 研究范围与方法', '2.2.1 风险提示'}
    missing = want - got
    check('第 N 章 和多级编号都认出来了', not missing, f'漏了 {sorted(missing)}')

    bad_list = [t for t in got if '：' in t]
    check('「1.标签：内容」没被当成标题', not bad_list, bad_list[:3])

    bad_tab = [t for t in got if '\t' in t]
    check('拍平的表格行没被当成标题', not bad_tab, bad_tab[:3])

    body = [f for f in feats if f['text'].strip()]
    ratio = len(heads) / max(1, len(body))
    check('标题占比落在正常区间', ratio < 0.35,
          f'{ratio:.0%} 的段落被判成标题（正常 5%~15%）')

    # 反向：**有格式信息**时，单级编号仍然要能当标题。
    # 上面把单级编号降权了，别把正常文档一起降下去。
    d2 = docx.Document()
    from docx.shared import Pt
    for t, big in (('1. 概述', True), ('这一段是正文，说明背景与目标。', False),
                   ('2. 现状', True), ('这一段也是正文，继续展开。', False)):
        p = d2.add_paragraph()
        r = p.add_run(t)
        r.font.size = Pt(16 if big else 12)
        r.bold = big
    p2 = profile(d2)
    f2 = p2['feats']
    r2 = classify(f2, p2['body_size_pt'], p2.get('numbering'))
    got2 = {f['text'] for f, r in zip(f2, r2) if r['role'] == 'heading'}
    check('有字号加粗时，单级编号照样是标题',
          {'1. 概述', '2. 现状'} <= got2, sorted(got2))

    test_recover_tables()
    test_no_format_signal_extras()

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
