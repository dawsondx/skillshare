#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Derive a style pack from a reference document.

    python3 inspect.py 参考文件.docx -o mystyle.json

The formats that matter most to a given user are the ones nobody can ship
presets for -- their employer's document standard, their university's thesis
template, the layout their client signed off on last year. Those exist only as
a .docx sitting on their disk. This reads one and writes the config that
reproduces it.

What comes out is a STARTING POINT, not an answer. The report prints how
consistent the source document actually was, because a value derived from a
level whose own headings disagree 40% of the time is a guess. Show the user the
report and confirm before shipping anything with it.
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# 依赖预检：缺 python-docx 时给出可直接执行的命令，而不是一句 ImportError。
# 设 AF_AUTO_INSTALL=1 可让它自己装上。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.require import preflight       # noqa: E402
preflight()

from docx import Document                                  # noqa: E402
from docx.shared import Emu                                # noqa: E402
from docx.oxml.ns import qn                                # noqa: E402

from engine.analyze import (BULLET_CHARS, StyleResolver, profile, classify,  # noqa: E402
                            consistency, summarize, strip_number_prefix,
                            CAPTION_RE, NumberingIndex,
                            heading_numbering_from_styles)
from engine.styles import validate_numbering                                 # noqa: E402

EMU_PER_CM = 360000

# 反推的可信门槛。低于任一条就**不抄**，回退风格包默认值并明确报出来。
# 「从两个样本推出来的规范」比没有规范更危险：它长得像规范，没人会去质疑。
MIN_SAMPLES = 3
MIN_AGREEMENT = 0.75


def _round(x, n=2):
    return None if x is None else round(float(x), n)


def page_setup(doc):
    s = doc.sections[0]
    return {
        'width_cm': _round(s.page_width / EMU_PER_CM),
        'height_cm': _round(s.page_height / EMU_PER_CM),
        'margin_top_cm': _round(s.top_margin / EMU_PER_CM),
        'margin_bottom_cm': _round(s.bottom_margin / EMU_PER_CM),
        'margin_left_cm': _round(s.left_margin / EMU_PER_CM),
        'margin_right_cm': _round(s.right_margin / EMU_PER_CM),
    }


def _spacing_to_cfg(spacing):
    """(line, lineRule, before, after, beforeLines, afterLines) -> config keys"""
    out = {}
    if not spacing:
        return out
    line, rule, before, after, blines, alines = spacing
    if line:
        if rule == 'auto' or rule is None:
            out['line_spacing'] = _round(int(line) / 240.0)
            out['line_spacing_rule'] = 'multiple'
        else:
            out['line_spacing'] = _round(int(line) / 20.0, 1)
            out['line_spacing_rule'] = 'exact' if rule == 'exact' else 'atLeast'
    if blines:
        out['space_before_lines'] = _round(int(blines) / 100.0)
    elif before:
        out['space_before_pt'] = _round(int(before) / 20.0, 1)
    if alines:
        out['space_after_lines'] = _round(int(alines) / 100.0)
    elif after:
        out['space_after_pt'] = _round(int(after) / 20.0, 1)
    return out


def _indent_to_cfg(indent, size_pt):
    out = {}
    if not indent:
        return out
    flc, fl, lc, left = indent
    if flc is not None:
        out['first_line_indent_chars'] = _round(int(flc) / 100.0, 1)
    elif fl is not None and size_pt:
        out['first_line_indent_chars'] = _round(int(fl) / (size_pt * 20.0), 1)
    if lc is not None:
        out['left_indent_chars'] = _round(int(lc) / 100.0, 1)
    return out


def majority(items):
    c = Counter(x for x in items if x is not None)
    if not c:
        return None, 0.0
    val, n = c.most_common(1)[0]
    return val, n / sum(c.values())


def detect_heading_numbering(feats, roles):
    """Recover the heading numbering scheme from the visible prefixes."""
    per_level = {}
    for f, r in zip(feats, roles):
        if r['role'] != 'heading' or not r.get('level'):
            continue
        _, prefix, kind = strip_number_prefix(f['text'].strip())
        per_level.setdefault(r['level'], []).append((prefix, kind))
    if not per_level:
        return {'enabled': False, 'levels': []}, 0.0

    levels, agreements = [], []
    for lvl in sorted(per_level):
        kinds = [k for _, k in per_level[lvl]]
        kind, agree = majority(kinds)
        agreements.append(agree)
        if kind == 'chapter_cn':
            levels.append({'fmt': 'decimal', 'text': '第%1章', 'suff': 'space'})
        elif kind == 'cn_counting':
            levels.append({'fmt': 'chineseCounting', 'text': '%{}、'.format(lvl),
                           'suff': 'nothing'})
        elif kind == 'decimal_dotted':
            tmpl = '.'.join(f'%{i + 1}' for i in range(lvl))
            trailing_space = any((p or '').endswith((' ', '　'))
                                 for p, _ in per_level[lvl])
            levels.append({'fmt': 'decimal', 'text': tmpl,
                           'suff': 'space' if trailing_space else 'nothing'})
        elif kind == 'decimal_paren':
            levels.append({'fmt': 'decimal', 'text': f'（%{lvl}）', 'suff': 'nothing'})
        else:
            levels.append(None)

    if all(l is None for l in levels):
        return {'enabled': False, 'levels': []}, 0.0
    # fill gaps with the dotted default so the list stays contiguous
    for i, l in enumerate(levels):
        if l is None:
            tmpl = '.'.join(f'%{j + 1}' for j in range(i + 1))
            levels[i] = {'fmt': 'decimal', 'text': tmpl, 'suff': 'nothing'}
    return ({'enabled': True, 'levels': levels},
            sum(agreements) / len(agreements) if agreements else 0.0)



def _style_chain(doc, style_id, limit=8):
    """从 styleId 顺着 basedOn 一路往上，返回样式元素列表（自己在前）。"""
    by_id = {s.get(qn('w:styleId')): s
             for s in doc.styles.element.findall(qn('w:style'))}
    out, seen, cur = [], set(), style_id
    while cur and cur in by_id and cur not in seen and len(out) < limit:
        seen.add(cur)
        el = by_id[cur]
        out.append(el)
        bo = el.find(qn('w:basedOn'))
        cur = bo.get(qn('w:val')) if bo is not None else None
    return out


def table_borders_el(doc, tbl):
    """一张表**最终生效**的 tblBorders。

    **不能只读 `tblPr/tblBorders`。** 真实文档里绝大多数表格是套样式的
    （`Table Grid`、`浅色网格` 之类），框线定义在 styles.xml 的样式里，表自己
    的 tblPr 只有一个 `<w:tblStyle w:val="TableGrid"/>`。只看直接格式的话，
    一张标准的全框线表会被反推成「无框线」—— 照着排出来就是一张没有线的表。

    这和「只读 `w:eastAsia` 不读 `eastAsiaTheme`」是同一类错：只看直接格式，
    不看样式链。

    优先级：表自己的直接格式 > 样式链（自己 → basedOn 祖先）。
    """
    tblPr = tbl.tblPr
    if tblPr is not None:
        b = tblPr.find(qn('w:tblBorders'))
        if b is not None:
            return b
        st = tblPr.find(qn('w:tblStyle'))
        sid = st.get(qn('w:val')) if st is not None else None
        for el in _style_chain(doc, sid):
            spr = el.find(qn('w:tblPr'))
            if spr is not None:
                bb = spr.find(qn('w:tblBorders'))
                if bb is not None:
                    return bb
    return None


def border_mode(b):
    """tblBorders → 'grid' / 'three_line' / 'none'。"""
    if b is None:
        return 'none'

    def val(tag):
        n = b.find(qn(f'w:{tag}'))
        return (n.get(qn('w:val')) if n is not None else 'none') or 'none'

    inside = val('insideH') != 'none' or val('insideV') != 'none'
    edges = val('top') != 'none' and val('bottom') != 'none'
    return 'grid' if inside else ('three_line' if edges else 'none')


def detect_tables(doc):
    out = {}
    if not doc.tables:
        return out, []
    notes = []
    modes = []
    for t in doc.tables:
        modes.append(border_mode(table_borders_el(doc, t._tbl)))
    mode, agree = majority(modes)
    out['border'] = mode or 'grid'
    if agree < 0.8:
        notes.append(f'table border style is inconsistent ({Counter(modes)}), '
                     f'assumed {mode!r}')
    # ---- 表格整体：居中、宽度 -------------------------------------------
    sec = doc.sections[0]
    content_twips = (sec.page_width - sec.left_margin - sec.right_margin) / 635.0
    jcs, widths, repeats, splits = [], [], [], []
    for t in doc.tables:
        tblPr = t._tbl.tblPr
        jc = tblPr.find(qn('w:jc')) if tblPr is not None else None
        jcs.append(jc.get(qn('w:val')) if jc is not None else None)
        w = tblPr.find(qn('w:tblW')) if tblPr is not None else None
        if w is not None:
            kind = w.get(qn('w:type'))
            raw = (w.get(qn('w:w')) or '').strip()
            try:
                if kind == 'pct':
                    # 五十分之一百分点；有的文档直接写 "100%"
                    widths.append(int(raw) / 50.0 if raw.isdigit()
                                  else float(raw.rstrip('%')))
                elif kind == 'dxa' and raw.isdigit() and int(raw) > 0:
                    # 绝对宽度（二十分之一磅）。规范说的是「占版心多少」，
                    # 抄绝对值换个页边距就出血了 —— 折算成百分比再抄。
                    widths.append(int(raw) / max(1.0, content_twips) * 100.0)
            except ValueError:
                pass
        if t.rows:
            trPr = t.rows[0]._tr.find(qn('w:trPr'))
            repeats.append(trPr is not None
                           and trPr.find(qn('w:tblHeader')) is not None)
            splits.append(any(
                (r._tr.find(qn('w:trPr')) is not None
                 and r._tr.find(qn('w:trPr')).find(qn('w:cantSplit')) is not None)
                for r in t.rows))
    jc, jc_agree = majority(jcs)
    if jc:
        out['align'] = jc
    if widths:
        wv, _ = majority([round(x) for x in widths])
        if wv:
            out['width_pct'] = wv
    if repeats:
        out['repeat_header'] = sum(repeats) / len(repeats) >= 0.6
    if splits:
        out['cant_split'] = sum(splits) / len(splits) >= 0.6

    # ---- 单元格：表头加粗、内容对齐、垂直居中 -----------------------------
    head_bold, body_align, head_align, valigns, cell_sizes = [], [], [], [], []
    for t in doc.tables:
        for ri, row in enumerate(t.rows):
            for c in row.cells:
                tcPr = c._tc.find(qn('w:tcPr'))
                va = tcPr.find(qn('w:vAlign')) if tcPr is not None else None
                valigns.append(va.get(qn('w:val')) if va is not None else None)
                for q in c.paragraphs:
                    if not (q.text or '').strip():
                        continue
                    al = {0: 'left', 1: 'center', 2: 'right', 3: 'both'}.get(
                        int(q.alignment)) if q.alignment is not None else None
                    for r in q.runs:
                        if r.font.size:
                            cell_sizes.append(r.font.size.pt)
                    if ri == 0:
                        head_align.append(al)
                        head_bold += [bool(r.bold) for r in q.runs if r.text.strip()]
                    else:
                        body_align.append(al)

    sz, _ = majority(cell_sizes)
    text_cfg = {}
    if sz:
        text_cfg['size_pt'] = _round(sz, 1)
    ba, _ = majority(body_align)
    if ba:
        text_cfg['align'] = ba
    if text_cfg:
        out['text'] = text_cfg

    if head_bold:
        hb = sum(head_bold) / len(head_bold) >= 0.6
        ha, _ = majority(head_align)
        out['header'] = {'bold': hb}
        if ha:
            out['header']['align'] = ha
    va, _ = majority(valigns)
    if va:
        out['valign'] = va

    if jcs and jc_agree < 0.8:
        notes.append(f'表格对齐方式不统一（{Counter(jcs)}），取了多数派 {jc!r}')
    return out, notes



# 手打的列表符号 → 风格包里的编号定义。参考文档里作者用什么，就抄什么。
_ORDERED_TEXT = [
    (re.compile(r'^\s*[（(]\s*\d+\s*[）)]'), 'decimal', '（%L）'),
    (re.compile(r'^\s*\d+\s*[）)]'),           'decimal', '%L）'),
    (re.compile(r'^\s*\d+\s*[、]'),            'decimal', '%L、'),
    (re.compile(r'^\s*\d+\s*[.．]'),           'decimal', '%L.'),
    (re.compile(r'^\s*[①-⑳]'),                 'decimalEnclosedCircle', '%L'),
    (re.compile(r'^\s*[（(]\s*[一二三四五六七八九十]+\s*[）)]'),
     'chineseCounting', '（%L）'),
    (re.compile(r'^\s*[一二三四五六七八九十]+\s*[、]'),
     'chineseCounting', '%L、'),
]

# 项目符号字符 → (字符, 该用什么西文字体)。Word 里 `` 只有配 Symbol 才是圆点。
_BULLET_FONT = {
    '\uf0b7': 'Symbol', '\uf0a7': 'Wingdings', '\uf076': 'Wingdings',
    '': 'Symbol', 'o': 'Courier New', '': 'Wingdings',
}



def _breaks_page(doc, feats, roles, lvl):
    """参考文档里第 lvl 级标题**实际上**是不是每次都另起一页。

    三种写法都算「另起页」，缺一种就会漏判：

    * `w:pageBreakBefore` —— 段落属性，最规范的写法
    * 前一段以 `<w:br w:type="page"/>` 结尾 —— 手打分页符，最常见
    * 前面紧挨着一个分节符（nextPage）—— 一章一节的文档这么做

    **以前这里是无条件写 True 的。** 参考文档若是连续排版（技术方案、说明书
    很多都是），反推出来的规范会凭空多出「每章另起一页」，页数直接涨一截 ——
    而且是静默的，用户拿到成品才发现每章前面都空半页。
    """
    kids = list(doc.element.body)
    idx = {}
    n = 0
    for el in kids:
        if el.tag == qn('w:p'):
            idx[n] = el
            n += 1

    def prev_breaks(el):
        pos = kids.index(el)
        for j in range(pos - 1, -1, -1):
            prev = kids[j]
            if prev.tag == qn('w:tbl'):
                return False
            if prev.tag != qn('w:p'):
                continue
            if any(b.get(qn('w:type')) == 'page' for b in prev.iter(qn('w:br'))):
                return True
            pPr = prev.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
                return True
            if ''.join(x.text or '' for x in prev.iter(qn('w:t'))).strip():
                return False
        return True                      # 文档第一段，天然在页首

    hits = total = 0
    pi = 0
    for f, r in zip(feats, roles):
        el = idx.get(pi)
        pi += 1
        if r.get('role') != 'heading' or r.get('level') != lvl or el is None:
            continue
        total += 1
        pPr = el.find(qn('w:pPr'))
        if pPr is not None and pPr.find(qn('w:pageBreakBefore')) is not None:
            hits += 1
        elif prev_breaks(el):
            hits += 1
    if total < 2:
        return None                      # 只有一个样本，说明不了「每次都」
    return hits / total >= 0.8



def detect_cover(doc, feats, roles, body_size):
    """封面：标题 / 副标题 / 落款各自的样子，以及上下留几行空。

    **这一整块以前零覆盖** —— 参考文档的封面长什么样，反推时完全忽略，一律套
    风格包默认。用户拿参考文档来，多半正是因为封面要照着做。

    切法和 reflow 的 `restyle_cover` 一致：封面区里**最长的一串空段落**是
    标题块和落款块的分界。作者摆封面就是靠这串空行把落款顶下去的，这个信号
    最稳。

    只抽版式，**不抄文字** —— 参考文档封面上写的是它自己的项目名和单位。
    """
    out, notes = {}, []
    # 封面区：第一个标题 / 目录之前
    end = len(feats)
    for i, (f, r) in enumerate(zip(feats, roles)):
        if r.get('role') == 'heading' and r.get('why') in ('style', 'outlineLvl'):
            end = i
            break
        if re.match(r'^\s*目\s*录\s*$', f['text'].strip()):
            end = i
            break
    region = feats[:end]
    filled = [f for f in region if f['text'].strip()]
    if not (1 <= len(filled) <= 8) or end == 0 or end > 60:
        return out, notes                # 没有封面，或者长得不像

    # 最长的空段落串 = 标题块 / 落款块的分界
    best_i = best_n = cur_i = cur_n = -1
    best_n = cur_n = 0
    for i, f in enumerate(region):
        if f['text'].strip():
            cur_i, cur_n = -1, 0
            continue
        if cur_i < 0:
            cur_i = i
        cur_n += 1
        if cur_n > best_n:
            best_i, best_n = cur_i, cur_n
    if best_n >= 2:
        head = [f for f in region[:best_i] if f['text'].strip()]
        tail = [f for f in region[best_i + best_n:] if f['text'].strip()]
    else:
        head, tail = filled, []
    if not head:
        return out, notes

    out['enabled'] = True
    # 标题上方空几行
    top = 0
    for f in region:
        if f['text'].strip():
            break
        top += 1
    out['top_blank_lines'] = top
    if best_n >= 2:
        out['mid_blank_lines'] = best_n
    # 日期下方空几行。**带分页符的那个空段落不算** —— 它是结构（把封面翻过去），
    # 不是留白。算进去的话每次都会多一行，重排时封面底下就凭空多一行空。
    if tail:
        paras = doc.paragraphs
        brk = {i for i, q in enumerate(paras)
               if any(b.get(qn('w:type')) == 'page' for b in q._p.iter(qn('w:br')))}
        after = 0
        seen_last = False
        for i, f in enumerate(region):
            if f is tail[-1]:
                seen_last = True
                continue
            if seen_last:
                if f['text'].strip() or i in brk:
                    break
                after += 1
        out['bottom_blank_lines'] = after

    def spec_of(f):
        s = {}
        if f.get('size_pt'):
            s['size_pt'] = _round(f['size_pt'], 1)
        s['bold'] = bool(f.get('bold'))
        s['align'] = f.get('align') or 'center'
        s['first_line_indent_chars'] = 0
        sp = _spacing_to_cfg(f.get('spacing'))
        s.update({k: v for k, v in sp.items() if k.startswith('line_spacing')})
        return s

    out['title'] = spec_of(head[0])
    if len(head) > 1:
        out['subtitle'] = spec_of(head[1])
    if tail:
        out['meta'] = spec_of(tail[-1])
        # 日期写法：2026年8月 / 2026.8 / 二〇二六年八月 —— 统一成中文
        last = tail[-1]['text'].strip()
        if re.search(r'\d{4}\s*[年./-]|[〇零一二三四五六七八九]{4}\s*年', last):
            out['date_format'] = 'cn'
    notes.append(f'封面：标题上方 {out["top_blank_lines"]} 行空、'
                 f'日期下方 {out.get("bottom_blank_lines", 0)} 行空'
                 f'（**只抄版式，没抄封面上的文字**）')
    return out, notes


def detect_lists(doc, feats, roles, index):
    """从参考文档抽列表：有序编号形态、无序符号、每级缩进。

    **这一项以前完全没抽**，不管参考文档用的是「（1）」还是「1）」，一律套风格包
    默认值 —— 而列表编号形态恰恰是各家规范差别最大的地方之一。

    两种来源都要认：

    * **真编号**（`w:numPr` + numbering.xml）—— 排得规范的文档是这样，
      正文里一个数字都没有，只扒文字的话会得出「没有列表」的结论
    * **手打符号**（正文里就写着「（1）」「● 」）—— 更常见

    项目符号必须连**字体**一起抄：`` 在 Symbol 里是实心圆点，换个字体就是
    别的东西。

    返回 (cfg 片段, notes)。
    """
    ordered = defaultdict(list)      # ilvl -> [(fmt, text, suff, font)]
    bullets = defaultdict(list)
    sizes, spacings, indents, aligns = [], [], [], []

    for f, r in zip(feats, roles):
        if r.get('role') != 'list':
            continue
        if f.get('size_pt'):
            sizes.append(f['size_pt'])
        if f.get('spacing'):
            spacings.append(f['spacing'])
        if f.get('indent'):
            indents.append(f['indent'])
        if f.get('align'):
            aligns.append(f['align'])

        lvl = r.get('level')
        nid = f.get('num_id')
        if nid is not None:
            spec = (index.levels_for(nid) or {}).get(int(lvl or 0)) if lvl is not None \
                else None
            if spec is None:
                spec = (index.levels_for(nid) or {}).get(0)
            if spec:
                bucket = bullets if spec['fmt'] == 'bullet' else ordered
                bucket[int(lvl or 0)].append(
                    (spec['fmt'], spec['text'], spec['suff'],
                     spec.get('latin_font')))
                continue

        # 手打的：从可见文字扒
        txt = f['text']
        hit = None
        for rx, fmt, tmpl in _ORDERED_TEXT:
            if rx.match(txt):
                hit = (fmt, tmpl, 'nothing', None)
                break
        if hit:
            ordered[int(lvl or 0)].append(hit)
            continue
        ch = txt.strip()[:1]
        if ch and ch in BULLET_CHARS:
            bullets[int(lvl or 0)].append(
                ('bullet', ch, 'space', _BULLET_FONT.get(ch)))

    out, notes = {}, []
    if not ordered and not bullets:
        return out, notes

    def pick(bucket, kind):
        lv, low = [], []
        for i in range(max(bucket) + 1 if bucket else 0):
            got = bucket.get(i) or []
            if not got:
                lv.append(None)
                continue
            best, agree = majority(got)
            if agree < 0.6:
                low.append(i + 1)
            fmt, text, suff, font = best
            # `%L` 是上面模板里的占位符，真正写进 `w:lvlText` 的必须是 `%1`~`%9`
            # —— Word 只认这个。写 `%L` 出来就是字面的「%L」四个字。
            spec = {'fmt': fmt, 'text': text.replace('%L', f'%{i + 1}'),
                    'suff': suff}
            if font:
                spec['latin_font'] = font
                spec['font_hint'] = 'default'
            lv.append(spec)
        # 中间空档用后面一级顶上，保证层级连续
        for i, x in enumerate(lv):
            if x is None:
                lv[i] = next((y for y in lv[i:] if y), None) or \
                    next((y for y in reversed(lv[:i]) if y), None)
        if low:
            notes.append(f'{kind}列表第 {low} 级在参考文档里写法不统一，取了多数派')
        return [x for x in lv if x]

    lv = pick(ordered, '有序')
    if lv:
        out['levels'] = lv
    bl = pick(bullets, '无序')
    if bl:
        out['bullet_levels'] = bl

    if sizes:
        sz, _ = majority(sizes)
        if sz:
            out['size_pt'] = _round(sz, 1)
    if spacings:
        sp, _ = majority(spacings)
        out.update(_spacing_to_cfg(sp))
    if aligns:
        al, _ = majority(aligns)
        if al:
            out['align'] = al
    return out, notes



def _first_run_props(paras):
    """一批段落里第一处能读到的 (字号, 对齐)。"""
    size = align = None
    for q in paras:
        if align is None and q.alignment is not None:
            align = {0: 'left', 1: 'center', 2: 'right', 3: 'both'}.get(
                int(q.alignment), None)
        for r in q.runs:
            if size is None and r.font.size:
                size = _round(r.font.size.pt, 1)
    return size, align


def detect_header_footer(doc):
    """页眉、页脚、页码的细节。

    以前这里只输出两个布尔值（有没有目录、有没有页码），**其余全用风格包默认**
    —— 参考文档页码在右下角、用罗马数字，反推出来照样是「底部居中阿拉伯数字」。
    规范里页码格式和位置是硬指标，不能靠默认。
    """
    out_pn, out_hd, notes = {}, {}, []
    secs = list(doc.sections)
    if not secs:
        return out_pn, out_hd, notes

    def has_page_field(part):
        return any('PAGE' in (x.text or '')
                   for q in part.paragraphs
                   for x in q._p.iter(qn('w:instrText'))) or \
            any('PAGE' in (x.text or '')
                for q in part.paragraphs
                for x in q._p.iter(qn('w:fldSimple')))

    numbered = [s for s in secs if has_page_field(s.footer)]
    out_pn['enabled'] = bool(numbered)
    if numbered:
        # 取**正文那一节**的页脚，不是第一节。第一节多半是封面或目录，
        # 它的页码格式（罗马数字、或者干脆没有）不代表正文的规范。
        def is_body(s):
            pg = s._sectPr.find(qn('w:pgNumType'))
            f = pg.get(qn('w:fmt')) if pg is not None else None
            return f in (None, 'decimal')
        ref = next((s for s in numbered if is_body(s)), numbered[-1])
        sz, al = _first_run_props(ref.footer.paragraphs)
        if sz:
            out_pn['size_pt'] = sz
        if al:
            out_pn['align'] = al
        # 页码格式：罗马 / 阿拉伯，以及有没有「前言用罗马、正文用阿拉伯」两套
        fmts = []
        for s in secs:
            pg = s._sectPr.find(qn('w:pgNumType'))
            f = pg.get(qn('w:fmt')) if pg is not None else None
            if f:
                fmts.append(f)
        roman = [f for f in fmts if 'oman' in f]
        if roman and any(f == 'decimal' for f in fmts):
            out_pn['front_matter_format'] = roman[0]
            notes.append(f'参考文档用了两套页码：前置部分 {roman[0]}、正文 decimal')
        elif roman:
            out_pn['front_matter_format'] = roman[0]
        # 封面编不编号
        if secs[0].different_first_page_header_footer:
            out_pn['cover_numbered'] = False

    # ---- 页眉 ----
    def header_used(s):
        """页眉算不算「有内容」。

        **不能只看有没有文字。** 规范文档的页眉多半是一个 STYLEREF 域自动带出
        章节名，域的结果是 Word 现算的，文件里那一段的 text 是空的 —— 只看文字
        会得出「没有页眉」，反推出来的规范就把页眉整个丢了。带下框线的空页眉
        同理，那也是有意设计。
        """
        for q in s.header.paragraphs:
            if (q.text or '').strip():
                return True
            if next(q._p.iter(qn('w:instrText')), None) is not None:
                return True
            if next(q._p.iter(qn('w:fldSimple')), None) is not None:
                return True
            pPr = q._p.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:pBdr')) is not None:
                return True
        return False

    hdr = next((s for s in secs if header_used(s)), None)
    out_hd['enabled'] = hdr is not None
    if hdr is not None:
        sz, al = _first_run_props(hdr.header.paragraphs)
        if sz:
            out_hd['size_pt'] = sz
        if al:
            out_hd['align'] = al
        # 下框线：页眉段落的 pBdr/bottom
        has_border = any(
            q._p.find(qn('w:pPr')) is not None
            and q._p.find(qn('w:pPr')).find(qn('w:pBdr')) is not None
            and q._p.find(qn('w:pPr')).find(qn('w:pBdr')).find(qn('w:bottom')) is not None
            for q in hdr.header.paragraphs)
        out_hd['bottom_border'] = bool(has_border)
        # 页眉里是不是用 STYLEREF 自动带章节名
        if any('STYLEREF' in (x.text or '')
               for q in hdr.header.paragraphs
               for x in q._p.iter(qn('w:instrText'))):
            out_hd['styleref_level'] = 1
        else:
            # 固定文字：**不抄内容**，只记「有固定文字」。参考文档里写的是
            # 它自己的项目名，抄过来就是张冠李戴。
            out_hd['text'] = None
            notes.append('参考文档页眉是固定文字（不是 STYLEREF 域），'
                         '只抄了字号/对齐/框线，没抄文字内容')
    return out_pn, out_hd, notes


def detect_toc(doc):
    """目录：有没有、收几级、点线引导。"""
    out, notes = {}, []
    body_xml = doc.element.body.xml
    m = re.search(r'TOC\s+[^"]*\\o\s+"(\d)\s*-\s*(\d)"', body_xml)
    has_field = bool(re.search(r'TOC\s+\\o', body_xml)) or bool(m)
    has_style = bool(re.search(r'w:val="TOC\d"', body_xml))
    out['enabled'] = bool(has_field or has_style)
    if m:
        out['levels'] = int(m.group(2))
    elif has_style:
        used = {int(x) for x in re.findall(r'w:val="TOC(\d)"', body_xml)}
        if used:
            out['levels'] = max(used)
    if has_field:
        # 点线引导：TOC 域自带，除非用了 \n 或显式关掉
        out['leader'] = 'dot' if '\\p' not in body_xml else 'none'

    # 目录标题那一行：「目 录」「目　录」「CONTENTS」都算
    paras = doc.paragraphs
    for q in paras[:40]:
        s = (q.text or '').strip()
        if not s or not re.match(r'^(目\s*录|CONTENTS?)$', s, re.I):
            continue
        out['title'] = s
        ts = {}
        for r in q.runs:
            if r.font.size:
                ts['size_pt'] = _round(r.font.size.pt, 1)
            ts['bold'] = bool(r.bold)
            break
        if q.alignment is not None:
            ts['align'] = {0: 'left', 1: 'center', 2: 'right',
                           3: 'both'}.get(int(q.alignment))
        if ts:
            out['title_style'] = ts
        break

    # 目录条目：套 TOC1/TOC2… 样式的段落
    ent = [q for q in paras
           if re.match(r'^toc ?\d$', (q.style.name or '').lower())]
    for q in ent:
        es = {}
        for r in q.runs:
            if r.font.size:
                es['size_pt'] = _round(r.font.size.pt, 1)
            es['bold'] = bool(r.bold)
            break
        if es:
            out['entry_style'] = es
            break
    return out, notes


def detect_punct_habits(feats, roles):
    """标点习惯：标题带不带句尾标点、列表项带不带、正文用全角还是半角。

    这三条都是**可观测**的规范项，以前一律用风格包默认。参考文档里标题从不带
    句号，反推出来却可能给标题补上句号 —— 那就不是照着规范排了。
    """
    out, notes = {}, []
    TAIL = ('。', '！', '？', '；', '.', ';')

    heads = [f['text'].strip() for f, r in zip(feats, roles)
             if r.get('role') == 'heading' and f['text'].strip()]
    if len(heads) >= MIN_SAMPLES:
        with_dot = sum(1 for x in heads if x.endswith(TAIL))
        out['no_trailing_punctuation'] = with_dot / len(heads) < 0.2

    items = [f['text'].strip() for f, r in zip(feats, roles)
             if r.get('role') == 'list' and len(f['text'].strip()) > 6]
    if len(items) >= MIN_SAMPLES:
        with_dot = sum(1 for x in items if x.endswith(TAIL))
        if with_dot / len(items) >= 0.8:
            out['bullet_end_punct'] = '。'
        elif with_dot / len(items) <= 0.2:
            out['bullet_end_punct'] = ''
        else:
            notes.append(f'列表项句尾标点不统一（{with_dot}/{len(items)} 带句号），'
                         '没有抄，留给风格包默认值')

    # 全角 / 半角：正文里的逗号、分号、括号
    bodies = ''.join(f['text'] for f, r in zip(feats, roles)
                     if r.get('role') == 'body')
    half = sum(bodies.count(c) for c in ',;:()')
    full = sum(bodies.count(c) for c in '，；：（）')
    if half + full >= 10:
        out['fullwidth'] = full >= half
    return out, notes


def detect_captions(feats, roles):
    """Caption prefix, position and whether numbering is chapter-scoped."""
    tbl, fig = {}, {}
    notes = []
    for i, (f, r) in enumerate(zip(feats, roles)):
        if r['role'] != 'caption':
            continue
        t = f['text'].strip()
        m = CAPTION_RE.match(t)
        if not m:
            continue
        prefix = m.group(1)
        target = tbl if prefix in ('表', 'Table', 'Tab.') else fig
        target.setdefault('prefix', prefix)
        target.setdefault('sizes', []).append(f['size_pt'])
        target.setdefault('bolds', []).append(bool(f['bold']))
        # "表 2-1" / "表 2.1" is chapter-scoped; "表 3" is document-scoped
        num = t[m.end() - 1:]
        target.setdefault('scoped', []).append(bool(re.match(r'^\d+\s*[-.．]\s*\d+', num)))
        if '-' in num[:6]:
            target['sep'] = '-'
        elif '.' in num[:6]:
            target['sep'] = '.'

    def build(d, default_prefix, default_pos):
        if not d:
            return None
        size, _ = majority(d.get('sizes', []))
        bold, _ = majority(d.get('bolds', []))
        scoped, agree = majority(d.get('scoped', []))
        if agree < 0.8:
            notes.append(f'{d.get("prefix")} caption numbering is mixed '
                         f'(chapter-scoped vs continuous); assumed '
                         f'{"chapter" if scoped else "document"}')
        cfg = {'enabled': True, 'prefix': d.get('prefix', default_prefix),
               'seq_name': d.get('prefix', default_prefix),
               'position': default_pos,
               'scope': 'chapter' if scoped else 'document',
               'sep': d.get('sep', '-')}
        if size:
            cfg['size_pt'] = _round(size, 1)
        if bold is not None:
            cfg['bold'] = bool(bold)
        return cfg

    return build(tbl, '表', 'above'), build(fig, '图', 'below'), notes


def derive(path):
    doc = Document(path)
    resolver = StyleResolver(doc)
    prof = profile(doc, resolver)
    feats, body_size = prof['feats'], prof['body_size_pt']
    roles = classify(feats, body_size, prof.get('numbering'))
    notes = []

    cfg = {'_meta': {'name': Path(path).stem,
                     'derived_from': Path(path).name,
                     'note': 'Derived by inspect.py. Values are the majority '
                             'formatting found in the source document -- review '
                             'the agreement figures before trusting them.'}}
    cfg['page'] = page_setup(doc)
    cfg['fonts'] = {'cjk': prof['cjk_font'] or '宋体',
                    'latin': prof['latin_font'] or 'Times New Roman'}
    if len(prof['cjk_font_hist']) > 2:
        notes.append(f'{len(prof["cjk_font_hist"])} different CJK fonts in use '
                     f'{dict(prof["cjk_font_hist"].most_common(4))}; took the most common')

    # ---- body ----
    body_feats = [f for f, r in zip(feats, roles) if r['role'] == 'body' and f['len'] > 15]
    body = {'size_pt': _round(body_size, 1)}
    if body_feats:
        sp, _ = majority([f['spacing'] for f in body_feats])
        body.update(_spacing_to_cfg(sp))
        ind, _ = majority([f['indent'] for f in body_feats])
        body.update(_indent_to_cfg(ind, body_size))
        al, _ = majority([f['align'] for f in body_feats])
        body['align'] = al or 'both'
    body.setdefault('first_line_indent_chars', 2)
    cfg['body'] = body

    # ---- headings ----
    cons = consistency(feats, roles)
    levels = []
    unreliable = []
    for lvl in sorted(cons):
        maj = cons[lvl]['majority']
        lvl_feats = [f for f, r in zip(feats, roles)
                     if r['role'] == 'heading' and r.get('level') == lvl]

        # **样本不够、或者自己都不一致，就不要抄。**
        # 「从两个样本里推出来的规范」比没有规范更危险 —— 它长得像规范，
        # 用户不会去质疑它。以前这里只写一行 note 就照抄多数派。
        n = len(lvl_feats)
        agree = cons[lvl]['agreement']
        if n < MIN_SAMPLES or agree < MIN_AGREEMENT:
            unreliable.append(
                f'{lvl} 级（{n} 个样本、一致性 {agree:.0%}）')
            levels.append(None)          # 占位，后面用外推/默认值补
            continue

        spec = {'size_pt': _round(maj['size_pt'] or body_size, 1),
                'bold': bool(maj['bold']),
                'align': maj['align'] or 'left'}
        if maj['cjk_font'] and maj['cjk_font'] != cfg['fonts']['cjk']:
            spec['cjk_font'] = maj['cjk_font']
        sp, _ = majority([f['spacing'] for f in lvl_feats])
        spec.update(_spacing_to_cfg(sp))
        spec['first_line_indent_chars'] = 0
        spec['keep_with_next'] = True
        levels.append(spec)

    if unreliable:
        notes.append(
            '这些级别的样本不足或写法不统一，**没有抄**，留给风格包默认值：'
            + '、'.join(unreliable)
            + f'（门槛：至少 {MIN_SAMPLES} 个样本且一致性 ≥ {MIN_AGREEMENT:.0%}）')

    # 末尾连续的 None 直接砍掉；中间的 None 用前一级顶上，保持层级连续
    while levels and levels[-1] is None:
        levels.pop()
    for i, x in enumerate(levels):
        if x is None:
            prev = next((y for y in reversed(levels[:i]) if y), None)
            levels[i] = dict(prev) if prev else {'first_line_indent_chars': 0,
                                                 'keep_with_next': True}
            levels[i].pop('page_break_before', None)
            levels[i]['_unreliable'] = True
    if levels:
        # 一级标题另起页：**实测**，不是想当然。
        brk = _breaks_page(doc, feats, roles, 1)
        if brk is None:
            notes.append('一级标题只有一个样本，判不出「是否每章另起一页」，'
                         '按不另起处理；如需另起用 '
                         '--set heading.levels.0.page_break_before=true')
        levels[0]['page_break_before'] = bool(brk)
        # Real numbering definitions beat scraped text prefixes: a properly
        # numbered document has no numbers in its paragraph text at all.
        native = heading_numbering_from_styles(doc, NumberingIndex(doc))
        if native:
            numbering = {'enabled': True,
                         'levels': [native.get(i + 1, {'fmt': 'decimal',
                                                       'text': '.'.join(f'%{j+1}' for j in range(i+1)),
                                                       'suff': 'nothing'})
                                    for i in range(len(levels))]}
            num_agree = 1.0
        else:
            numbering, num_agree = detect_heading_numbering(feats, roles)
        cfg['heading'] = {'max_level': len(levels), 'default': {},
                          'levels': levels, 'numbering': numbering}
        if numbering['enabled'] and num_agree < 0.8:
            notes.append(f'heading numbering scheme was only {num_agree:.0%} '
                         f'consistent; verify heading.numbering.levels')
    else:
        notes.append('no headings identified -- heading config left at defaults')

    # ---- cover ----
    ccfg, cnotes2 = detect_cover(doc, feats, roles, body_size)
    notes += cnotes2
    if ccfg:
        cfg['cover'] = ccfg

    # ---- lists ----
    lcfg, lnotes = detect_lists(doc, feats, roles, NumberingIndex(doc))
    notes += lnotes
    if lcfg:
        cfg['list'] = lcfg

    # ---- tables / captions ----
    tcfg, tnotes = detect_tables(doc)
    notes += tnotes
    tcap, fcap, cnotes = detect_captions(feats, roles)
    notes += cnotes
    if tcap:
        tcfg['caption'] = tcap
    if tcfg:
        cfg['table'] = tcfg
    if fcap:
        cfg['figure'] = {'caption': fcap}

    # ---- toc / 页眉 / 页码 ----
    tcfg2, tnotes2 = detect_toc(doc)
    notes += tnotes2
    cfg['toc'] = tcfg2
    pcfg, pnotes = detect_punct_habits(feats, roles)
    notes += pnotes
    if 'no_trailing_punctuation' in pcfg:
        cfg.setdefault('heading', {})['no_trailing_punctuation'] = \
            pcfg.pop('no_trailing_punctuation')
    if 'bullet_end_punct' in pcfg:
        cfg.setdefault('list', {})['bullet_end_punct'] = \
            pcfg.pop('bullet_end_punct')
    if 'fullwidth' in pcfg:
        cfg['punctuation'] = {'fullwidth': pcfg.pop('fullwidth')}

    pn, hd, hnotes = detect_header_footer(doc)
    notes += hnotes
    cfg['page_number'] = pn
    cfg['header'] = hd

    notes += validate_numbering(cfg)

    report = {
        'structure': summarize(feats, roles),
        'heading_consistency': cons,
        'body_size_pt': body_size,
        'size_histogram': dict(prof['size_hist'].most_common(6)),
        'notes': notes,
    }
    return cfg, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('docx')
    ap.add_argument('-o', '--out', help='write the style pack here')
    ap.add_argument('--report-only', action='store_true')
    args = ap.parse_args()

    cfg, report = derive(args.docx)

    print('--- what was found ---')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['notes']:
        print('\n--- review these before using the result ---')
        for n in report['notes']:
            print(f'  ! {n}')

    if args.report_only:
        return
    text = json.dumps(cfg, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + '\n', encoding='utf-8')
        print(f'\nwrote {args.out}')
        print(f'use it with:  build.py in.md out.docx --config {args.out}')
    else:
        print('\n--- derived style pack ---')
        print(text)


if __name__ == '__main__':
    main()
