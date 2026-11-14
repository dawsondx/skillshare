#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Restyle an EXISTING .docx to a style pack, in place.

    python3 reflow.py messy.docx clean.docx --style company
    python3 reflow.py messy.docx clean.docx --config derived.json --dry-run

Why not parse the document into an intermediate form and regenerate it? Because
that is how you lose things. Comments, tracked changes, hyperlinks, equations,
embedded objects, footnotes and content controls all have no representation in
a markdown-shaped model, so a round trip through one quietly deletes them --
and the user does not find out until the reviewer asks where their comments
went.

So this never rebuilds the body. word/document.xml keeps its own elements; what
changes is:

  * styles.xml and numbering.xml are replaced with the target style pack
  * every paragraph is REBOUND to the appropriate style
  * direct formatting that fights the style is stripped, and only that
  * hand-typed heading numbers and list markers are removed, since the style
    now supplies them automatically
  * sectPr, headers and footers are rebuilt

Anything not understood is left exactly where it was. That is the whole design:
untouched beats regenerated.
"""

import argparse
import copy
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 依赖预检：缺 python-docx 时给出可直接执行的命令，而不是一句 ImportError。
# 设 AF_AUTO_INSTALL=1 可让它自己装上。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.require import preflight       # noqa: E402
preflight()

from docx import Document                                    # noqa: E402
from docx.oxml.ns import qn
from docx.styles import BabelFish                                  # noqa: E402
from docx.oxml import OxmlElement                            # noqa: E402
from docx.enum.text import WD_BREAK                          # noqa: E402

from engine.analyze import (StyleResolver, profile, classify,          # noqa: E402
                            strip_number_prefix, LIST_MARKER_RE)
from engine.ooxml import (insert_ordered, SECTPR_ORDER,  # noqa: E402
                          resolve_config, add_field, apply_page_setup, has_field,
                          blank_footer, set_page_number_footer, set_chapter_header,
                          set_page_numbering, set_table_borders, set_table_width_pct,
                          repeat_header_row, set_row_cant_split, cell_valign,
                          set_row_bottom_border, set_updatefields, set_first_line_indent,
                          fit_images_to_width, content_width_cm, set_tab_stops,
                          fit_table_to_width, normalize_order, PPR_ORDER, RPR_ORDER,
                          ALIGN_MAP, anchor_to_bottom, set_run_fonts,
                          set_even_odd_headers)
from engine.styles import (setup_styles, heading_spec, validate_numbering,  # noqa: E402
                           S_BODY, S_LIST, S_TABLE_CAPTION, S_FIGURE_CAPTION,
                           S_TABLE_TEXT, S_TABLE_HEADER, S_TOC_TITLE, S_DOC_TITLE,
                           S_FIGURE, S_BULLET, S_COVER_TITLE, S_COVER_META)
from engine.numbering import apply_numpr                      # noqa: E402
from engine.punctuation import (normalize_paragraph, unify_list_ending,  # noqa: E402
                                normalize_cover_date)
from docx.shared import Pt                                    # noqa: E402

STYLES_DIR = HERE / 'styles'

# Paragraph properties the style now owns. Anything left here would override it.
PPR_STRIP = ('w:jc', 'w:ind', 'w:spacing', 'w:keepNext', 'w:keepLines',
             'w:pageBreakBefore', 'w:outlineLvl', 'w:snapToGrid',
             'w:widowControl', 'w:contextualSpacing', 'w:textAlignment')
# Never touch: w:sectPr (section geometry), w:rPr (paragraph mark formatting,
# which carries w:del for tracked paragraph deletions), w:pPrChange (revision
# history), w:numPr (handled separately), w:pStyle (rewritten separately).

# Run properties the style now owns.
RPR_STRIP = ('w:rFonts', 'w:sz', 'w:szCs', 'w:color', 'w:spacing', 'w:kern',
             'w:position', 'w:lang')
# Deliberately kept: w:u w:strike w:highlight w:vertAlign w:bdr w:shd w:em
# w:vanish -- those carry MEANING (a superscript, a struck-out clause, a
# highlighted term), not layout. Bold and italic are handled case by case.


class Stats(Counter):
    def show(self):
        return ', '.join(f'{k}={v}' for k, v in sorted(self.items()))


def iter_all_runs(p):
    """Every w:r under the paragraph, including those nested inside w:ins,
    w:del, w:hyperlink and w:smartTag. p.runs only sees direct children, which
    silently skips every run in a tracked change."""
    return list(p._p.iter(qn('w:r')))


def run_text(r):
    return ''.join((t.text or '') for t in r.iter(qn('w:t')))


def para_text(p):
    return ''.join((t.text or '') for t in p._p.iter(qn('w:t')))


def is_deleted_run(r):
    parent = r.getparent()
    return parent is not None and parent.tag == qn('w:del')


def strip_pPr(p, keep_numpr=False):
    pPr = p._p.find(qn('w:pPr'))
    if pPr is None:
        return
    # 先把容器本身整理干净：真实文档里 pPr 常常乱序甚至有重复项，
    # 我们只保证自己插对位置是不够的，Word 遇到乱序是静默忽略。
    normalize_order(pPr, PPR_ORDER)
    for r in p._p.iter(qn('w:r')):
        rPr = r.find(qn('w:rPr'))
        if rPr is not None:
            normalize_order(rPr, RPR_ORDER)
    for tag in PPR_STRIP:
        for el in pPr.findall(qn(tag)):
            pPr.remove(el)
    if not keep_numpr:
        for el in pPr.findall(qn('w:numPr')):
            pPr.remove(el)
    _clean_mark_rpr(pPr)


# 段落标记上这些属性是排版格式，样式说了算，原文的要剥掉。
# w:del / w:ins / w:rPrChange 是修订痕迹，一律不动。
MARK_RPR_STRIP = ('w:b', 'w:bCs', 'w:i', 'w:iCs', 'w:sz', 'w:szCs',
                  'w:rFonts', 'w:color', 'w:highlight', 'w:shd', 'w:spacing')


def _clean_mark_rpr(pPr):
    """清掉段落标记（那个回车符）自带的格式。

    **这不是可有可无的清理。** Word 在编号定义没显式说粗细字号时，**用段落标记的
    格式来渲染列表号**。原文段落标记上挂着 `<w:b/>`，输出就成了「**（1）**假设当前
    现状底图…」—— 正文不粗，号码是粗的。段落标记的格式还会撑高空段落的行高。

    修订痕迹（w:del / w:ins / w:rPrChange）不能碰，那是别人的编辑记录。"""
    rPr = pPr.find(qn('w:rPr'))
    if rPr is None:
        return
    for tag in MARK_RPR_STRIP:
        for el in rPr.findall(qn(tag)):
            rPr.remove(el)
    if len(rPr) == 0:
        pPr.remove(rPr)


def strip_runs(p, drop_bold=True, drop_italic=True, stats=None, clear_bold=False):
    """Remove layout-level run properties, keep semantic ones.

    Whole-paragraph bold is formatting and goes; bold on a fragment is emphasis
    and stays. Same for italic.

    `clear_bold` is the stronger form: drop every w:b, **including explicit
    `w:val="0"`**. Needed for table headers — a hand-typed header often carries
    bold-off, and direct formatting outranks the style, so the style's <w:b/>
    would never show. Only use where the style is the intended authority."""
    runs = iter_all_runs(p)
    if not runs:
        return
    texted = [r for r in runs if run_text(r).strip()]
    if not texted:
        return

    def has(r, tag):
        rPr = r.find(qn('w:rPr'))
        if rPr is None:
            return False
        n = rPr.find(qn(tag))
        return n is not None and n.get(qn('w:val')) not in ('0', 'false', 'off')

    all_bold = all(has(r, 'w:b') for r in texted)
    all_italic = all(has(r, 'w:i') for r in texted)

    for r in runs:
        rPr = r.find(qn('w:rPr'))
        if rPr is None:
            continue
        for tag in RPR_STRIP:
            for el in rPr.findall(qn(tag)):
                rPr.remove(el)
                if stats is not None:
                    stats['run_props_removed'] += 1
        if clear_bold or (drop_bold and all_bold):
            for el in rPr.findall(qn('w:b')) + rPr.findall(qn('w:bCs')):
                rPr.remove(el)
        if drop_italic and all_italic:
            for el in rPr.findall(qn('w:i')) + rPr.findall(qn('w:iCs')):
                rPr.remove(el)
        if len(rPr) == 0:
            r.remove(rPr)



def _strip_trailing_text(p, n_chars, stats=None):
    """从段尾删掉 n_chars 个可见字符，逐 run 往前退。

    跳过 w:del 里的文字 —— 那是已删除内容，改了它就等于篡改「拒绝修订」后
    的原文。"""
    remaining = n_chars
    for r in reversed(iter_all_runs(p)):
        if remaining <= 0:
            break
        if is_deleted_run(r):
            continue
        for tnode in reversed(list(r.iter(qn('w:t')))):
            if remaining <= 0:
                break
            txt = tnode.text or ''
            if not txt:
                continue
            cut = min(len(txt), remaining)
            tnode.text = txt[:len(txt) - cut]
            tnode.set(qn('xml:space'), 'preserve')
            remaining -= cut
            if stats is not None:
                stats['chars_removed'] += cut
    return n_chars - remaining



def _strip_list_tail_punct(p):
    """去掉标题式列表项行末的标点（规范：标题行后不留标点）。

    **冒号、问号、叹号、省略号不动。** 它们不是可有可无的收尾符号，而是内容的
    一部分 ——「假设当前现状底图如下所示：」抹掉冒号就变成了半句话，
    「工作安排：」抹掉后读者不知道下面那张表是干什么的。规范说的「行末不留标点」
    指的是句号逗号顿号分号这类纯粹的句子收尾。"""
    runs = [r for r in iter_all_runs(p) if not is_deleted_run(r)]
    if not runs:
        return False
    text = ''.join(run_text(r) for r in runs)
    body = text.rstrip()
    stripped = body.rstrip('，。；、,.;')
    if stripped == body or not stripped:
        return False
    _strip_trailing_text(p, len(text) - len(stripped))
    return True


def _retail_paragraph(p, punct):
    """统一一条无序列表项的句尾标点。改动只落在末尾几个字符上。"""
    runs = [r for r in iter_all_runs(p) if not is_deleted_run(r)]
    if not runs:
        return False
    text = ''.join(run_text(r) for r in runs)
    new, changed = unify_list_ending(text, punct)
    if not changed:
        return False
    drop = len(text) - (len(new) - len(punct))
    if drop > 0:
        _strip_trailing_text(p, drop)
    last = None
    for r in runs:
        for tnode in r.iter(qn('w:t')):
            last = tnode
    if last is None:
        return False
    last.text = (last.text or '') + punct
    last.set(qn('xml:space'), 'preserve')
    return True


def set_style(p, doc, name):
    try:
        p.style = doc.styles[name]
    except KeyError:
        pass


def strip_leading_text(p, n_chars, stats=None):
    """Delete the first n_chars of visible text, run by run.

    Only touches insertions and plain runs -- text inside w:del is already
    deleted content and must keep its exact original characters, otherwise the
    'reject changes' view of the document silently changes meaning."""
    remaining = n_chars
    for r in iter_all_runs(p):
        if remaining <= 0:
            break
        if is_deleted_run(r):
            continue
        for t in r.iter(qn('w:t')):
            if remaining <= 0:
                break
            txt = t.text or ''
            if not txt:
                continue
            cut = min(len(txt), remaining)
            t.text = txt[cut:]
            t.set(qn('xml:space'), 'preserve')
            remaining -= cut
            if stats is not None:
                stats['chars_stripped'] += cut


CAPTION_NUM_RE = __import__('re').compile(
    r'^\s*(表|图|Table|Figure|Tab\.|Fig\.)\s*(\d+)\s*[-.．]\s*(\d+)|'
    r'^\s*(表|图|Table|Figure|Tab\.|Fig\.)\s*(\d+)')



def _remove_numbering_fields(p):
    """删掉段落里原有的 SEQ / STYLEREF 域构造。

    题注的编号本来就是这两个域产出的。我们要用自己的域替换它，光把它的缓存
    文字抹掉不够 —— 域结构（fldChar/instrText）还在，用户按 F9 时它会重新
    吐出一遍编号，于是「图 2-1」变成「图 2-12-1」，或者直接印一行红色报错。

    只删 SEQ 和 STYLEREF，别的域（REF、PAGE、超链接）一概不动。"""
    body = p._p
    removed = 0
    kids = list(body)

    i = 0
    while i < len(kids):
        el = kids[i]
        if el.tag == qn('w:fldSimple'):
            instr = el.get(qn('w:instr')) or ''
            if 'SEQ' in instr or 'STYLEREF' in instr:
                body.remove(el)
                removed += 1
            i += 1
            continue
        fc = el.find(qn('w:fldChar')) if el.tag == qn('w:r') else None
        if fc is None or fc.get(qn('w:fldCharType')) != 'begin':
            i += 1
            continue
        # 收集到配对的 end 为止，先看看这个域是不是编号域
        span, depth, j = [el], 1, i + 1
        instr = ''
        while j < len(kids) and depth:
            k = kids[j]
            span.append(k)
            if k.tag == qn('w:r'):
                for it in k.findall(qn('w:instrText')):
                    instr += it.text or ''
                c = k.find(qn('w:fldChar'))
                if c is not None:
                    ct = c.get(qn('w:fldCharType'))
                    if ct == 'begin':
                        depth += 1
                    elif ct == 'end':
                        depth -= 1
            j += 1
        if 'SEQ' in instr or 'STYLEREF' in instr:
            for k in span:
                if k.getparent() is not None:
                    body.remove(k)
            removed += len(span)
        i = j
    return removed


def _fieldize_caption(p, doc, cfg, kind, chapter, counters, stats=None):
    """Replace a hand-typed caption number with real STYLEREF + SEQ fields.

    A caption reading "表 2-1" is a dead string: insert a chapter and it lies.
    Converting it to the same field pair Word's own Insert Caption produces
    makes it self-maintaining -- which is the single most useful thing reflow
    can do to an inherited document."""
    cap = (cfg[kind].get('caption') or {})
    if not cap.get('enabled', True):
        return False
    text = para_text(p)
    m = CAPTION_NUM_RE.match(text)
    if not m:
        return False
    counters[kind] += 1
    before_chars = len(para_text(p))
    strip_leading_text(p, m.end())
    _remove_numbering_fields(p)
    if stats is not None:
        # 删掉的是原来的题注编号（文字 + 域缓存）。记进 chars_stripped，
        # 否则完整性检查会把它当成内容丢失，直接判 LOST 拒绝交付。
        stats['chars_stripped'] += max(0, before_chars - len(para_text(p)))

    prefix = cap.get('prefix', '表' if kind == 'table' else '图')
    seq_name = cap.get('seq_name', prefix)
    size = cap.get('size_pt', cfg['body']['size_pt'])
    bold = bool(cap.get('bold'))
    cjk = cap.get('cjk_font') or cfg['fonts']['cjk']
    latin = cap.get('latin_font') or cfg['fonts']['latin']
    fk = {'size_pt': size, 'bold': bold, 'cjk_font': cjk, 'latin_font': latin}

    # Build the replacement in a detached paragraph, then splice it in front of
    # the existing runs so any comment anchors or tracked changes on the
    # caption text stay attached to the text they were anchored to.
    holder = doc.add_paragraph()
    doc.element.body.remove(holder._p)

    def txt(s):
        r = holder.add_run(s)
        from docx.shared import Pt as _Pt
        r.font.size = _Pt(size)
        r.bold = bold
        from engine.ooxml import set_run_fonts as _srf
        _srf(r, cjk, latin)

    txt(prefix + cap.get('prefix_sep', ' '))
    # 还没进第一章（前言、说明这类）的题注按全文序号编，否则会和第 1 章的题注撞成两个「表 1-1」
    if cap.get('scope', 'chapter') == 'chapter' and (chapter or 0) > 0:
        if cap.get('chapter_field', 'styleref') == 'literal':
            txt(str(chapter or 1))
        else:
            add_field(holder, f'STYLEREF "Heading {cap.get("chapter_level", 1)}" \\n',
                      cached_text=str(chapter or 1), **fk)
        txt(cap.get('sep', '-'))
        add_field(holder, f'SEQ {seq_name} \\* ARABIC \\s {cap.get("chapter_level", 1)}',
                  cached_text=str(counters[kind]), **fk)
    else:
        add_field(holder, f'SEQ {seq_name} \\* ARABIC',
                  cached_text=str(counters[kind]), **fk)

    pPr = p._p.find(qn('w:pPr'))
    anchor = pPr if pPr is not None else None
    for el in list(holder._p):
        if el.tag == qn('w:pPr'):
            continue
        if anchor is not None:
            anchor.addnext(el)
            anchor = el
        else:
            p._p.insert(0, el)
            anchor = el
    return True



# --- 缺失的表名 / 图名 -----------------------------------------------------

CAP_STYLES = {'AF Table Caption': 'table', 'AF Figure Caption': 'figure'}

# 「目录」「目 录」「目　录」「Contents」—— 中间可能夹空格做字间距
TOC_TITLE_RE = re.compile(r'^(目\s*录|content[s]?|table of contents)$', re.I)


def _para_has_image(el):
    """这一段里有没有图形对象。

    三种都要认，缺一种就会漏掉一批图：
      * `w:drawing` —— 现代 DrawingML，普通插入的图片
      * `w:pict`    —— 老式 VML 图形
      * `w:object`  —— OLE 嵌入对象（Visio 图、公式编辑器、粘贴的图表），
                       外面裹的是 VML，里面是 OLEObject

    第三种最容易忘：它在 Word 里看着就是一张图，分类器也认（analyze 里三种
    都查了），但题注扫描只查前两种的话，这些图永远补不上图注。"""
    for tag in ('w:drawing', 'w:pict', 'w:object'):
        if next(el.iter(qn(tag)), None) is not None:
            return True
    return False


def _el_text(el):
    return ''.join(t.text or '' for t in el.iter(qn('w:t'))).strip()


def _style_of(el):
    pPr = el.find(qn('w:pPr'))
    if pPr is None:
        return None
    s = pPr.find(qn('w:pStyle'))
    return s.get(qn('w:val')) if s is not None else None


def _is_caption(el, kind):
    """这段是不是 kind（table/figure）的题注。

    重排之前样式还没绑好，手打的「表 1-1 接口一览」只是个普通段落，所以
    样式和文字两条路都要认 —— 否则 --list-captions 报出来的编号和真正
    重排时的编号会对不上，名字就贴错了表。"""
    if el.tag != qn('w:p'):
        return False
    st = _style_of(el)
    if st == ('AFTableCaption' if kind == 'table' else 'AFFigureCaption'):
        return True
    if st in ('AFTableCaption', 'AFFigureCaption'):
        return False
    text = _el_text(el)
    if not CAPTION_NUM_RE.match(text):
        return False
    return text.lstrip()[:1] in (('表', 'T') if kind == 'table' else ('图', 'F'))


def _build_caption(doc, cfg, kind, chapter, seq, name):
    """造一条题注段落（游离状态，调用方负责插入位置）。

    编号用的是 STYLEREF + SEQ 域，和 Word「插入题注」产出的一模一样 ——
    写死的数字在插入新章节后就开始骗人。"""
    cap = cfg[kind].get('caption') or {}
    style = S_TABLE_CAPTION if kind == 'table' else S_FIGURE_CAPTION
    p = doc.add_paragraph()
    doc.element.body.remove(p._p)
    set_style(p, doc, style)
    size = cap.get('size_pt', cfg['body']['size_pt'])
    bold = bool(cap.get('bold'))
    cjk = cap.get('cjk_font') or cfg['fonts']['cjk']
    latin = cap.get('latin_font') or cfg['fonts']['latin']
    fk = {'size_pt': size, 'bold': bold, 'cjk_font': cjk, 'latin_font': latin}
    prefix = cap.get('prefix', '表' if kind == 'table' else '图')
    seq_name = cap.get('seq_name', prefix)

    def txt(s):
        from docx.shared import Pt as _Pt
        from engine.ooxml import set_run_fonts as _srf
        r = p.add_run(s)
        r.font.size = _Pt(size)
        r.bold = bold
        _srf(r, cjk, latin)

    txt(prefix + cap.get('prefix_sep', ' '))
    lvl = cap.get('chapter_level', 1)
    # 还没进第一章（前言、说明这类）的题注按全文序号编，否则会和第 1 章的题注撞成两个「表 1-1」
    if cap.get('scope', 'chapter') == 'chapter' and (chapter or 0) > 0:
        if cap.get('chapter_field', 'styleref') == 'literal':
            txt(str(chapter or 1))
        else:
            add_field(p, f'STYLEREF "Heading {lvl}" \\n',
                      cached_text=str(chapter or 1), **fk)
        txt(cap.get('sep', '-'))
        add_field(p, f'SEQ {seq_name} \\* ARABIC \\s {lvl}',
                  cached_text=str(seq), **fk)
    else:
        add_field(p, f'SEQ {seq_name} \\* ARABIC', cached_text=str(seq), **fk)
    if name:
        txt(cap.get('text_sep', ' ') + name)
    return p



_HEADING_LEVEL_CACHE = {}


def _style_level_map(doc):
    """styleId → 标题级别。**建一次表，别每段都 xpath。**

    原来每问一次都跑 `//w:style[@w:styleId=…]` 全表扫描，一份 200 页的文档
    要问上万次 —— 光这一处就占了总耗时的四成。样式表在一次运行里不会变，
    按文档缓存即可。
    """
    key = id(doc.styles.element)
    cached = _HEADING_LEVEL_CACHE.get(key)
    if cached is not None:
        return cached
    out = {}
    for st in doc.styles.element.findall(qn('w:style')):
        nm = st.find(qn('w:name'))
        if nm is None:
            continue
        m = re.match(r'^heading (\d)$', (nm.get(qn('w:val')) or '').lower())
        if m:
            out[st.get(qn('w:styleId'))] = int(m.group(1))
    _HEADING_LEVEL_CACHE.clear()        # 只留当前文档，别把内存吃掉
    _HEADING_LEVEL_CACHE[key] = out
    return out


def _style_name_map(doc):
    """styleId → 样式名。

    `python-docx` 的 `paragraph.style` 每次都要遍历整张样式表找默认样式
    （`default_for`），一份 200 页的文档问上千次就是好几秒。样式表在一次运行
    里不变，查表就够了。

    **返回的必须是界面名，不是 XML 里的原名。** 内置样式在文件里存的是
    `heading 1`（全小写），python-docx 的 `p.style.name` 会经 BabelFish 翻成
    `Heading 1` 再给出来。差这一个大小写，所有 `^Heading \\d$` 的比较就全部
    失配 —— 而且是静默失配：删空段落的闸门再也打不开，364 个空行一个不删，
    题注和表格之间的空段落也留着，表被挤到下一页。测过一次才知道：
    同一份文档，用原名会删 0 个，用界面名删 240 个。
    """
    key = ('names', id(doc.styles.element))
    cached = _HEADING_LEVEL_CACHE.get(key)
    if cached is not None:
        return cached
    out, default = {}, ''
    for st in doc.styles.element.findall(qn('w:style')):
        nm = st.find(qn('w:name'))
        raw = (nm.get(qn('w:val')) or '') if nm is not None else ''
        name = BabelFish.internal2ui(raw)
        out[st.get(qn('w:styleId'))] = name
        if st.get(qn('w:type')) == 'paragraph' and \
                st.get(qn('w:default')) in ('1', 'true'):
            default = name
    out[None] = default
    _HEADING_LEVEL_CACHE[key] = out
    return out


def _pstyle_name(doc, p):
    """段落的样式名。等价于 `p.style.name`，但不走 python-docx 的慢路径。"""
    el = p._p if hasattr(p, '_p') else p
    pPr = el.find(qn('w:pPr'))
    st = pPr.find(qn('w:pStyle')) if pPr is not None else None
    return _style_name_map(doc).get(st.get(qn('w:val')) if st is not None else None,
                                    '')


def _heading_level(doc, el):
    """这一段是几级标题（按样式的 w:name 判，不是 styleId）。

    styleId 完全是文档自己的事：中文 Word 存出来的一级标题常常是
    `w:styleId="1"`，写死认 `Heading1` 会一个都认不到 —— 章节号一路是 0，
    图注全变成「图 1、图 2」而不是「图 2-1、图 2-2」。"""
    if el.tag != qn('w:p'):
        return None
    pPr = el.find(qn('w:pPr'))
    st = pPr.find(qn('w:pStyle')) if pPr is not None else None
    if st is None:
        return None
    return _style_level_map(doc).get(st.get(qn('w:val')) or '')


def scan_captions(doc, cfg):
    """按文档顺序找出没有题注的表和图，连同上下文一起返回。

    上下文是给智能体拟名用的 —— 引擎读不懂表格在讲什么，但表头那行字和
    表格前面那句话通常已经把答案写在脸上了。"""
    body = doc.element.body
    items, chapter = [], 0
    counters = {'table': 0, 'figure': 0}
    kids = [el for el in body if el.tag in (qn('w:p'), qn('w:tbl'))]

    # 文档里到底有没有套了样式的标题。一个都没有（样式被清空、从 PDF 粘出来）
    # 时，下面的章节路径永远是空的 —— 智能体拿到的 context 只有一句
    # 「1.1.4 关键数据」，拟出来的名字就是「关键数据关键数据」这种废话。
    _has_styled_heading = any(
        el.tag == qn('w:p') and _heading_level(doc, el) for el in kids)

    def _text_heading_level(txt):
        """没有样式时，从文字编号反推层级：第 N 章 → 1，`1.2.3` → 3。"""
        s = txt.strip()
        if re.match(r'^第\s*([0-9]+|[一二三四五六七八九十百]+)\s*[章篇]', s):
            return 1
        m = re.match(r'^(\d+(?:\.\d+)*)\s+\S', s)
        if m and len(s) <= 40:
            return m.group(1).count('.') + 1
        return None

    def heading_trail(upto):
        """这张图/表所在的章节路径，例如 2.1.3 调查人员在线考试模块。

        「功能界面如下：」这种前一句话对拟名毫无帮助，真正说明这张图是什么的
        是它所在的小节标题。不给标题链，智能体只能瞎猜。"""
        trail = {}
        for el in kids[:upto]:
            if el.tag != qn('w:p'):
                continue
            txt = _el_text(el)
            if not txt:
                continue
            if _has_styled_heading:
                pPr = el.find(qn('w:pPr'))
                st = pPr.find(qn('w:pStyle')) if pPr is not None else None
                lvl = _heading_level(doc, el) if st is not None else None
            else:
                lvl = _text_heading_level(txt)
            if lvl is None:
                continue
            trail[lvl] = txt
            for deeper in [k for k in trail if k > lvl]:
                del trail[deeper]
        return [trail[k] for k in sorted(trail)]
    for i, el in enumerate(kids):
        if el.tag == qn('w:p'):
            if _heading_level(doc, el) == 1:
                chapter += 1
                counters = {'table': 0, 'figure': 0}
            if _is_caption(el, 'table'):
                counters['table'] += 1
                continue
            if _is_caption(el, 'figure'):
                counters['figure'] += 1
                continue
            if _para_has_image(el):
                nxt = next((k for k in kids[i + 1:]
                            if k.tag == qn('w:tbl') or _el_text(k) or _para_has_image(k)),
                           None)
                if nxt is not None and _is_caption(nxt, 'figure'):
                    continue
                prev = next((k for k in reversed(kids[:i])
                             if k.tag == qn('w:p') and _el_text(k)), None)
                items.append({'kind': 'figure', 'index': len(items), 'el': el,
                              'chapter': chapter, 'seq': counters['figure'] + 1,
                              'context': {
                                  'section': heading_trail(i),
                                  'before': _el_text(prev)[:80] if prev is not None else ''}})
                counters['figure'] += 1
            continue
        # 表格
        prev = next((k for k in reversed(kids[:i])
                     if k.tag == qn('w:tbl') or _el_text(k) or _para_has_image(k)), None)
        if prev is not None and _is_caption(prev, 'table'):
            continue
        header = []
        first_row = next(el.iterfind(qn('w:tr')), None)
        if first_row is not None:
            header = [_el_text(tc)[:24] for tc in first_row.iterfind(qn('w:tc'))]
        prev_text = next((k for k in reversed(kids[:i])
                          if k.tag == qn('w:p') and _el_text(k)), None)
        items.append({'kind': 'table', 'index': len(items), 'el': el,
                      'chapter': chapter, 'seq': counters['table'] + 1,
                      'context': {'section': heading_trail(i), 'header': header,
                                  'before': _el_text(prev_text)[:80] if prev_text is not None else ''}})
        counters['table'] += 1
    return items


def add_missing_captions(doc, cfg, names=None):
    """给 scan_captions 找到的表/图补题注。names 按 scan 的顺序一一对应。

    返回 (补了几条, 其中几条没有名字)。没名字的那些只有编号「图 2-5」——
    引擎补得出编号，补不出「图斑多版本模型示意图」，它不知道图里画的是什么。
    这个数要报出来，否则用户翻到那一页才发现。"""
    names = names or []
    added = unnamed = 0
    for it in scan_captions(doc, cfg):
        cap = cfg[it['kind']].get('caption') or {}
        if not cap.get('enabled', True) or not cap.get('auto_generate', True):
            continue
        nm = names[it['index']] if it['index'] < len(names) else ''
        p = _build_caption(doc, cfg, it['kind'], it['chapter'], it['seq'], nm)
        if it['kind'] == 'table':
            it['el'].addprevious(p._p)      # 表名在表格上方
        else:
            it['el'].addnext(p._p)          # 图名在图片下方
        added += 1
        if not nm:
            unnamed += 1
    return added, unnamed


def _is_droppable_blank(p):
    """A paragraph that exists only to push the next one down.

    Being conservative matters more than being thorough here: deleting a
    paragraph that carried a section break, a bookmark, a comment anchor or a
    tracked change would corrupt the document in ways the user cannot see."""
    el = p._p
    if ''.join(t.text or '' for t in el.iter(qn('w:t'))).strip():
        return False
    if ''.join(t.text or '' for t in el.iter(qn('w:delText'))).strip():
        return False
    for tag in ('w:drawing', 'w:pict', 'w:object', 'w:fldChar', 'w:instrText',
                'w:bookmarkStart', 'w:commentRangeStart', 'w:commentRangeEnd',
                'w:commentReference', 'w:footnoteReference', 'w:endnoteReference',
                'w:ins', 'w:del', 'w:hyperlink', 'w:br'):
        if el.find(qn(tag)) is not None or next(el.iter(qn(tag)), None) is not None:
            return False
    if next(el.iter('{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath'),
            None) is not None:
        return False
    pPr = el.find(qn('w:pPr'))
    if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
        return False   # section break lives here
    return True







def _clear_page_restart(section):
    """去掉这一节的页码重启，让页码从上一节连着数下来。"""
    pg = section._sectPr.find(qn('w:pgNumType'))
    if pg is not None and pg.get(qn('w:start')) is not None:
        del pg.attrib[qn('w:start')]





# 还原被拍平的表格
#
# 文档被「清除格式」或者从 PDF / 网页粘出来之后，表格会退化成一串用制表符
# 分隔的普通段落。它看着还像表，但已经不是表了：框线、居中、跨页重复表头
# 一概无从谈起，符合性检查也只会报「表名后面不是表格」。
#
# **判据必须严**，因为把不相干的段落并成一张表是很显眼的破坏：
#   1. 连续 ≥3 段，每段都含制表符
#   2. 所有行的字段数**完全一致**
#   3. 字段数 ≥3 —— 两列的太像「条目 <tab> 数值」那种清单行和用制表位对齐
#      的正文，那些本来就该按清单排，不该变成表格
#
# 实测：一份 4393 段的文档里 156 个连续制表符块，列数无一例外地一致；
# 其中 136 块是 5 列 7 行的真表格，20 块是 2 列的能力打分清单 —— 上面第 3 条
# 正好把这两类分开。
RECOVER_MIN_ROWS = 3
RECOVER_MIN_COLS = 3



def drop_manual_page_breaks(doc, cfg, stats):
    """删掉正文里手打的分页符。

    **重排之后分页归引擎管。** 一级标题另起一页、题注贴着表格、表格行不跨页、
    段落不留孤行 —— 这些现在都由样式和 keepNext 保证。原文里那些手打分页符是
    作者当年为了绕开这些问题自己敲的，问题修好之后它们只剩副作用：上一页剩下
    大半页空白，整篇文档凭空胖出几十页。

    **封面和目录之前的不动** —— 那一段的分页是结构性的（分节符会接管，见
    `split_section_before_toc`），而且封面区本来就靠空行和分页定位。

    不想要：`--set page.drop_manual_breaks=false`。
    """
    if not (cfg.get('page') or {}).get('drop_manual_breaks', True):
        return 0
    body = doc.element.body
    started = False
    dropped = 0
    for el in list(body):
        if el.tag != qn('w:p'):
            continue
        if not started:
            # 第一个真标题之前算前置部分（封面、目录），不碰
            if _heading_level(doc, el):
                started = True
            else:
                continue
        for r in list(el.findall(qn('w:r'))):
            brs = [b for b in r.iter(qn('w:br'))
                   if b.get(qn('w:type')) == 'page']
            if not brs:
                continue
            for b in brs:
                b.getparent().remove(b)
                dropped += 1
            # run 里除了这个分页符什么都没有，就把空 run 也收掉
            if not list(r) or all(x.tag == qn('w:rPr') for x in r):
                el.remove(r)
    if dropped:
        stats['manual_page_breaks_removed'] = dropped
    return dropped

def recover_flattened_tables(doc, cfg, stats):
    """把「一串带制表符的段落」还原成真正的表格。返回还原了几张。"""
    tcfg = cfg.get('table') or {}
    if not tcfg.get('recover_flattened', True):
        return 0

    body = doc.element.body

    def fields(el):
        """按制表符切开这一段。用 run 的顺序走，w:tab 是元素不是字符。"""
        cells, cur = [], []
        for node in el.iter(qn('w:t'), qn('w:tab'), qn('w:br')):
            if node.tag == qn('w:tab'):
                cells.append(''.join(cur))
                cur = []
            elif node.tag == qn('w:t'):
                cur.append(node.text or '')
        cells.append(''.join(cur))
        return [c.strip() for c in cells]

    def is_row(el):
        return (el.tag == qn('w:p')
                and next(el.iter(qn('w:tab')), None) is not None
                and next(el.iter(qn('w:drawing')), None) is None
                and ''.join(x.text or '' for x in el.iter(qn('w:t'))).strip())

    # 先把候选块找出来，再统一改 —— 边遍历边改会把游标搞乱
    blocks, cur = [], []
    for el in list(body):
        if is_row(el):
            cur.append(el)
        else:
            if len(cur) >= RECOVER_MIN_ROWS:
                blocks.append(cur)
            cur = []
    if len(cur) >= RECOVER_MIN_ROWS:
        blocks.append(cur)

    made = 0
    for block in blocks:
        rows = [fields(el) for el in block]
        widths = {len(r) for r in rows}
        if len(widths) != 1:
            continue                       # 列数对不齐，不敢并
        ncol = widths.pop()

        # **先削掉整列都是空的边列。** 「条目 <tab> 工时」这种清单行，有些
        # 文档在行首还多一个制表符（缩进用的），切出来就成了三列，第一列全空。
        # 不削的话它会被当成三列表格并起来 —— 实测就这么把一段工作量清单
        # 并成了一张 6×3 的表。
        while ncol > 1 and all(not r[0] for r in rows):
            rows = [r[1:] for r in rows]
            ncol -= 1
        while ncol > 1 and all(not r[-1] for r in rows):
            rows = [r[:-1] for r in rows]
            ncol -= 1

        if ncol < RECOVER_MIN_COLS:
            continue                       # 两列的是清单行，不是表
        if sum(1 for r in rows for c in r if c) < ncol * len(rows) * 0.6:
            continue                       # 空格子超过四成，多半切错了
        tbl = doc.add_table(rows=len(rows), cols=ncol)
        for i, r in enumerate(rows):
            for j, v in enumerate(r):
                cell = tbl.rows[i].cells[j]
                cell.text = ''
                cell.paragraphs[0].add_run(v)
        block[0].addprevious(tbl._tbl)     # 放回原位，别追加到文末
        for el in block:
            body.remove(el)
        made += 1

    if made:
        stats['tables_recovered'] = made
    return made


def keep_list_parent_with_children(doc, cfg, stats):
    """列表项和它的下级子项之间不许分页。

    真实反馈：第 7 页最后一行是「● 软包装：成功率 89%，主要失败模式是滑脱。」，
    翻到第 8 页开头是两个孤零零的

        ○ 真空软包。
        ○ 袋装粉体。

    读者不知道这两条属于谁 —— **父项和子项被拆到了两页**。这和「表名留在上一页
    最后一行、表格甩到下一页」是同一类问题，只是主角换成了列表。

    做法：一个列表项，**如果紧跟着它的是更深一级的列表项**，就给它加 keepNext。
    连着好几层的话逐层都加，整串子项会跟着父项一起翻页。

    只管「父 → 子」这一种关系。同级兄弟项之间不加 —— 那会把一长串平级条目
    整体绑死，几十条列表就得整块翻页，反而空出大半页。
    """
    if not (cfg.get('list') or {}).get('keep_with_children', True):
        return 0

    depth = {}
    for i, name in enumerate(S_LIST):
        depth[name.replace(' ', '')] = i + 1
    for i, name in enumerate(S_BULLET):
        depth[name.replace(' ', '')] = i + 1

    body = doc.element.body
    kids = [el for el in body if el.tag == qn('w:p')]

    def lvl(el):
        pPr = el.find(qn('w:pPr'))
        st = pPr.find(qn('w:pStyle')) if pPr is not None else None
        return depth.get(st.get(qn('w:val'))) if st is not None else None

    n = 0
    for i, el in enumerate(kids[:-1]):
        cur = lvl(el)
        nxt = lvl(kids[i + 1])
        if cur is None or nxt is None or nxt <= cur:
            continue
        pPr = el.find(qn('w:pPr'))
        if pPr is None:
            pPr = OxmlElement('w:pPr')
            el.insert(0, pPr)
        if pPr.find(qn('w:keepNext')) is None:
            insert_ordered(pPr, OxmlElement('w:keepNext'), PPR_ORDER)
            n += 1
    if n:
        stats['list_parent_kept'] = n
    return n

def keep_caption_with_table(doc, stats):
    """表名和它的表、图和它的图注，中间不许夹东西；夹了分页符就把分页符挪到前面。

    真实文档里最常见的一种难看法：表名孤零零留在上一页的最后一行，表格从下一页
    开头起。作者当年是在表名后面敲了个回车/分页符把表推下去的 —— 于是
    `keepNext` 拴住的是那个空段落，不是表格，一点用都没有。

    **分页符直接删掉，不要挪到题注前面。** 先前的做法是挪 —— 想着「作者当年
    敲分页符是要让表格独占一页」。代价太大：`keepNext` 本来就保证题注贴着
    表格走，再加一个强制分页，上一页剩下的大半页就整片空着。实测一份文档 27
    处题注全带上了强制分页，凭空多出几十页白。删掉之后表格会流回上一页的剩余
    空间，题注照样贴着它。

    图注在图的下面，方向相反 —— 图段落自己带 keepNext，同样够用。
    """
    body = doc.element.body

    def is_filler(el):
        if el.tag != qn('w:p'):
            return False
        if ''.join(x.text or '' for x in el.iter(qn('w:t'))).strip():
            return False
        if next(el.iter(qn('w:drawing')), None) is not None:
            return False
        pPr = el.find(qn('w:pPr'))
        if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
            return False
        return True

    def style_of(el):
        if el.tag != qn('w:p'):
            return None
        pPr = el.find(qn('w:pPr'))
        s = pPr.find(qn('w:pStyle')) if pPr is not None else None
        return s.get(qn('w:val')) if s is not None else None

    def has_page_break(el):
        return any(b.get(qn('w:type')) == 'page' for b in el.iter(qn('w:br')))

    cap_id = S_TABLE_CAPTION.replace(' ', '')
    fig_id = S_FIGURE.replace(' ', '')
    figcap_id = S_FIGURE_CAPTION.replace(' ', '')
    moved = joined = 0

    while True:
        kids = list(body)
        changed = False
        for i, el in enumerate(kids):
            sid = style_of(el)
            if sid == cap_id:
                want_next, anchor = 'tbl', el          # 分页符挪到题注前
            elif sid == fig_id:
                want_next, anchor = figcap_id, el      # 分页符挪到图前
            else:
                continue
            j, brk = i + 1, False
            while j < len(kids) and is_filler(kids[j]):
                brk = brk or has_page_break(kids[j])
                j += 1
            if j == i + 1 or j >= len(kids):
                continue
            nxt = kids[j]
            hit = (nxt.tag == qn('w:tbl')) if want_next == 'tbl' \
                else (style_of(nxt) == want_next)
            if not hit:
                continue
            for k in range(i + 1, j):
                body.remove(kids[k])
                joined += 1
            if brk:
                moved += 1
            changed = True
            break
        if not changed:
            break

    if joined:
        stats['caption_table_rejoined'] = joined
    if moved:
        stats['caption_page_break_dropped'] = moved
    return joined

def split_section_before_toc(doc, keep_blank=0):
    """封面和目录之间补一个分节符，让目录的罗马数字从 Ⅰ 开始。

    **不补的后果不是「少一个节」，是页码从封面开始数。** 页码格式和起始值都是
    节的属性；封面和目录挤在同一节里，`start=1 fmt=upperRoman` 从封面那页就
    生效了 —— 封面是 Ⅰ（靠「首页不同」把页脚藏了，但序号照数）、中间若还有
    一张空白页是 Ⅱ，翻到目录已经是 Ⅲ。用户看到的就是「目录页码不从 Ⅰ 开始」。

    **顺手要删掉分页符。** 分节符 nextPage 自己就翻页，前面再留一个手打分页符
    就是翻两次 —— 中间多出一张只有页码的白页。这两件事必须一起做，只做前一件
    反而多一张白页。

    返回 (是否补了分节符, 删掉几个空段落)。
    """
    body = doc.element.body
    els = list(body)
    toc_i = None
    for i, el in enumerate(els):
        if el.tag == qn('w:p') and has_field(el, 'TOC'):
            toc_i = i
            break
    if toc_i is None:
        return False, 0

    # 目录块的起点：域自己，或者紧挨在它前面的「目录」标题
    start = toc_i
    if start > 0:
        prev = els[start - 1]
        if prev.tag == qn('w:p'):
            pPr = prev.find(qn('w:pPr'))
            st = pPr.find(qn('w:pStyle')) if pPr is not None else None
            if st is not None and st.get(qn('w:val')) == S_TOC_TITLE.replace(' ', ''):
                start -= 1

    # 往前收集纯粹用来占位/翻页的空段落。**留 keep_blank 个**：封面规范要求
    # 日期下面固定空几行，那几行是有意的，不能跟手打分页符一起清掉。
    blanks = []
    j = start - 1
    while j >= 0:
        el = els[j]
        if el.tag != qn('w:p'):
            break
        if ''.join(t.text or '' for t in el.iter(qn('w:t'))).strip():
            break
        if next(el.iter(qn('w:drawing')), None) is not None:
            break
        pPr = el.find(qn('w:pPr'))
        if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
            return False, 0            # 已经分过节了，别重复插
        blanks.append(el)
        j -= 1
    if j < 0:
        return False, 0                # 前面没有封面，目录就是开头

    blanks.reverse()                   # 恢复文档顺序
    keep = blanks[:int(keep_blank)]
    dropped = 0
    for el in blanks[int(keep_blank):]:
        body.remove(el)
        dropped += 1
    # 分节符挂在封面区的最后一个元素上 —— 留下来的空行也属于封面
    last_cover = keep[-1] if keep else els[j]
    if last_cover.tag != qn('w:p'):
        return False, dropped
    # 留下来的空行里可能还带着手打分页符，分节符自己会翻页，去掉
    for el in keep:
        for r in list(el.findall(qn('w:r'))):
            if any(b.get(qn('w:type')) == 'page' for b in r.iter(qn('w:br'))):
                el.remove(r)

    # 用后面那个节的 sectPr 做模板，去掉页码设定（后面按角色重新分配）
    sect = None
    for el in list(body)[j + 1:]:
        if el.tag == qn('w:p'):
            pPr = el.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
                sect = pPr.find(qn('w:sectPr'))
                break
    if sect is None:
        sect = body.find(qn('w:sectPr'))
    if sect is None:
        return False, dropped

    clone = copy.deepcopy(sect)
    for tag in ('w:pgNumType', 'w:headerReference', 'w:footerReference',
                'w:titlePg'):
        for stale in clone.findall(qn(tag)):
            clone.remove(stale)
    typ = clone.find(qn('w:type'))
    if typ is None:
        typ = OxmlElement('w:type')
        insert_ordered(clone, typ, SECTPR_ORDER)
    typ.set(qn('w:val'), 'nextPage')

    pPr = last_cover.find(qn('w:pPr'))
    if pPr is None:
        pPr = OxmlElement('w:pPr')
        last_cover.insert(0, pPr)
    for old in pPr.findall(qn('w:sectPr')):
        pPr.remove(old)
    pPr.append(clone)
    return True, dropped


def split_section_after_toc(doc):
    """目录之后没有分节符时补一个，让目录和正文能各编各的页码。

    页码格式（Ⅰ Ⅱ Ⅲ 还是 1 2 3）是**节**的属性。目录和正文挤在同一节里，
    就没有任何办法让目录用罗马数字而正文从 1 起 —— 这不是配置问题，是 OOXML
    的结构限制。所以缺就补一个。

    补的方式是标准做法：在目录后面插一段，把当前节的 sectPr 复制进它的 pPr。
    这一段成为前一节的结尾，后面的内容自然进入新的一节。返回是否补了。"""
    body = doc.element.body
    els = list(body)
    toc_i = None
    for i, el in enumerate(els):
        if el.tag == qn('w:p') and has_field(el, 'TOC'):
            toc_i = i
            break
    if toc_i is None:
        return False
    # 目录后面到本节结束之间还有正文吗
    for j in range(toc_i + 1, len(els)):
        el = els[j]
        if el.tag == qn('w:p'):
            pPr = el.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
                return False          # 已经有分节符了，不用补
            if not ''.join(x.text or '' for x in el.iter(qn('w:t'))).strip():
                continue
        # 有实质内容 → 需要补
        break
    else:
        return False

    # 本节的 sectPr：优先找后面第一个，找不到就用 body 末尾那个
    sect = None
    for j in range(toc_i + 1, len(els)):
        el = els[j]
        if el.tag != qn('w:p'):
            continue
        pPr = el.find(qn('w:pPr'))
        if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
            sect = pPr.find(qn('w:sectPr'))
            break
    if sect is None:
        sect = body.find(qn('w:sectPr'))
    if sect is None:
        return False

    # 目录和正文之间残留的空段落要删掉。它们会落到新一节的开头，自己占满
    # 一整页 —— 用户看到的就是"目录后面莫名一张只有页码的白页"。
    for j in range(toc_i + 1, len(els)):
        el = els[j]
        if el.tag != qn('w:p'):
            break
        if ''.join(x.text or '' for x in el.iter(qn('w:t'))).strip():
            break
        pPr_j = el.find(qn('w:pPr'))
        if pPr_j is not None and pPr_j.find(qn('w:sectPr')) is not None:
            break
        if next(el.iter(qn('w:drawing')), None) is not None:
            break
        el.getparent().remove(el)

    # 把 sectPr 挂到目录那一段自己身上，**不要**新插一个空段落 ——
    # 新段落属于前一节，分节符又把页翻过去，结果目录后面凭空多一张只有
    # 页码的白页。挂在已有段落上没有这个副作用。
    clone = copy.deepcopy(sect)
    stale = clone.find(qn('w:pgNumType'))
    if stale is not None:
        clone.remove(stale)          # 页码由后面按角色统一分配
    pPr = els[toc_i].find(qn('w:pPr'))
    if pPr is None:
        pPr = OxmlElement('w:pPr')
        els[toc_i].insert(0, pPr)
    for old_sect in pPr.findall(qn('w:sectPr')):
        pPr.remove(old_sect)
    pPr.append(clone)                # sectPr 是 pPr 的最后一个子元素
    return True





def mark_heading_style_lists(roles, feats):
    """标出哪些有序列表项是「当小标题用」的。

    同一个符号有两种用法：

        （1）需求调研          ← 标题式：后面跟着正文段落展开
             调研对象是……
        （2）业务梳理
             梳理范围是……

        （1）支持批量导入。     ← 枚举式：一条接一条，本身就是完整句子
        （2）支持条件筛选。

    规范对两者的要求相反：标题式行末**不留标点**，枚举式**统一句号**。

    判据是结构而不是文字：**同一组里，列表项之间夹着正文段落 → 标题式。**
    连续排列的就是枚举。按字数或有没有标点去猜都不可靠 —— 短句子也是句子。

    返回标成标题式的条数。"""
    n = len(roles)
    marked = 0
    i = 0
    while i < n:
        if roles[i]['role'] != 'list' or not roles[i].get('ordered', True):
            i += 1
            continue
        # 收一组：同为有序列表，中间允许夹正文和空段
        group, j, interrupted = [i], i + 1, False
        pending_body = False       # 见到正文先挂起，等真的又出现列表项才算「夹在中间」
        while j < n:
            r = roles[j]
            if r['role'] == 'list' and r.get('ordered', True):
                group.append(j)
                if pending_body:
                    interrupted = True     # 这下才确认：正文夹在两个列表项之间
                    pending_body = False
                j += 1
                continue
            if r['role'] in ('body', 'empty', 'image', 'caption'):
                if r['role'] == 'body' and feats[j]['text'].strip():
                    pending_body = True
                j += 1
                # 后面还有同组列表项才继续，否则收工（组末尾的正文不算夹在中间）
                if not any(roles[k]['role'] == 'list' and roles[k].get('ordered', True)
                           for k in range(j, min(j + 6, n))):
                    break
                continue
            break
        if interrupted and len(group) > 1:
            for k in group:
                roles[k]['heading_like'] = True
            marked += len(group)
        i = max(j, i + 1)
    return marked


def normalize_list_levels(roles, feats, ordered_too=True):
    """把每一段连续列表里用到的层级压到从 0 开始、中间不留空档。

    原文档里的 `w:ilvl` 常常是**编辑痕迹**而不是真实层级：作者随手选了一个
    三级列表定义，写出来的条目全是 ilvl=2，但它们前面根本没有一级、二级条目。
    照搬的话这些条目会被排成三级 —— 用户看到的就是「说好的圆点，怎么是方块」。

    列表和标题不一样：标题跳级可能是作者有意的（第 1 章下面直接放 1.1.1），
    列表不可能有"没有父项的三级项"。所以这里**压平空档**，标题那边只平移。

    返回改动了几条。"""
    changed = 0
    i, n = 0, len(roles)
    while i < n:
        if roles[i]['role'] != 'list':
            i += 1
            continue
        j = i
        while j < n and (roles[j]['role'] == 'list'
                         or (roles[j]['role'] == 'empty'
                             and j + 1 < n and roles[j + 1]['role'] == 'list')):
            j += 1
        run = [r for r in roles[i:j] if r['role'] == 'list'
               and (ordered_too or not r.get('ordered', True))]
        used = sorted({r.get('level') or 0 for r in run})
        remap = {lv: k for k, lv in enumerate(used)}
        if any(k != lv for lv, k in remap.items()):
            for r in run:
                old = r.get('level') or 0
                if remap[old] != old:
                    r['level'] = remap[old]
                    changed += 1
        i = j
    return changed


def _section_geometry(sectPr):
    """页面几何：纸张尺寸、方向、四边页边距。只比这些 —— 页眉页脚、页码格式
    我们本来就要按规范重建，不构成"这个分节符有存在价值"的理由。"""
    if sectPr is None:
        return None
    g = {}
    sz = sectPr.find(qn('w:pgSz'))
    if sz is not None:
        g['w'] = sz.get(qn('w:w'))
        g['h'] = sz.get(qn('w:h'))
        g['orient'] = sz.get(qn('w:orient')) or 'portrait'
    mar = sectPr.find(qn('w:pgMar'))
    if mar is not None:
        for k in ('top', 'right', 'bottom', 'left'):
            g[k] = mar.get(qn('w:' + k))
    return g


def drop_redundant_section_breaks(doc):
    """删掉两侧页面设置完全一样的分节符。

    这种分节符不携带任何信息，唯一效果就是**强制换页** —— 于是一个二级标题
    加一行正文就独占一页，后面大片空白。它们多半是编辑过程中留下的：作者当初
    为了横排某张大表插了分节符，后来表挪走了，分节符留在原地。

    两个边界要留着：封面→目录、目录→正文。页码格式是节的属性，删了这两个
    就没法做到"封面不编号、目录罗马、正文从 1 起"。

    返回删掉几个。"""
    body = doc.element.body
    els = list(body)
    toc_i = next((i for i, el in enumerate(els)
                  if el.tag == qn('w:p') and has_field(el, 'TOC')), None)
    breaks = [i for i, el in enumerate(els)
              if el.tag == qn('w:p')
              and el.find(qn('w:pPr')) is not None
              and el.find(qn('w:pPr')).find(qn('w:sectPr')) is not None]
    protect = set()
    if toc_i is not None:
        before = [i for i in breaks if i < toc_i]
        after = [i for i in breaks if i > toc_i]
        if before:
            protect.add(before[-1])      # 封面 → 目录
        if after:
            protect.add(after[0])        # 目录 → 正文

    tail = body.find(qn('w:sectPr'))     # 文档级 sectPr，永远保留
    removed = 0
    for n, i in enumerate(breaks):
        if i in protect:
            continue
        cur = els[i].find(qn('w:pPr')).find(qn('w:sectPr'))
        nxt_i = next((j for j in breaks if j > i), None)
        nxt = (els[nxt_i].find(qn('w:pPr')).find(qn('w:sectPr'))
               if nxt_i is not None else tail)
        if _section_geometry(cur) != _section_geometry(nxt):
            continue                     # 换了纸张方向或页边距，有存在价值
        pPr = els[i].find(qn('w:pPr'))
        pPr.remove(cur)
        # 空段落是专门为放分节符建的，一起删掉，免得留下一个空行
        if not ''.join(x.text or '' for x in els[i].iter(qn('w:t'))).strip() \
                and next(els[i].iter(qn('w:drawing')), None) is None \
                and els[i].find(qn('w:bookmarkStart')) is None:
            els[i].getparent().remove(els[i])
        removed += 1
    return removed


def front_matter_sections(doc):
    """按内容判断每个节的角色：封面 / 目录 / 正文。

    返回 (目录所在节序号, 正文起始节序号)，找不到就是 None。

    页码不能按节的序号分配，要按节里装的是什么。真实文档的分节是作者为了
    横排大表之类的原因插的，跟"封面/目录/正文"这三段完全对不上；而且作者
    还常在中间某个节上写死 `start=1`，页码从中间重新数一遍。"""
    body = doc.element.body
    sec = 0
    toc_sec = body_sec = None
    for el in body:
        if el.tag == qn('w:p'):
            if toc_sec is None and has_field(el, 'TOC'):
                toc_sec = sec
            if body_sec is None:
                pPr = el.find(qn('w:pPr'))
                st = pPr.find(qn('w:pStyle')) if pPr is not None else None
                if st is not None:
                    sid = st.get(qn('w:val')) or ''
                    style = doc.styles.element.xpath(f'//w:style[@w:styleId="{sid}"]')
                    if style:
                        nm = style[0].find(qn('w:name'))
                        if nm is not None and (nm.get(qn('w:val')) or '').lower() == 'heading 1':
                            body_sec = sec
            pPr = el.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
                sec += 1
        elif el.tag == qn('w:tbl'):
            continue
    # 正文从**目录之后的第一节**开始，不是从第一个一级标题所在的节开始。
    # 引言、前言这些排在第一章之前的内容也是正文，按第一个一级标题算的话
    # 它们会跟着目录一起编罗马数字。
    if toc_sec is not None:
        after_toc = toc_sec + 1
        # 分节没成功时，第一个一级标题会和目录落在同一节里，取 min 就把
        # 正文起点算成了目录那一节，`toc_sec <= i < body_sec` 成了空区间 ——
        # 罗马数字一条都不生效，而且不报错。正文起点不可能早于目录。
        body_sec = max(after_toc, body_sec if body_sec is not None else 0)
        if body_sec > sec:
            # 目录后面根本没有第二个节：分不出前言和正文，谁都别改页码格式，
            # 否则整篇文档（含正文）都会编成 Ⅰ Ⅱ Ⅲ。
            return None, None
    return toc_sec, body_sec


def restyle_cover(doc, paragraphs, cover_ids, cfg, stats):
    """把封面区排成规范样式：标题上方空三行、居中，单位与日期贴版心底部。

    切分规则：封面区里**最长的一串空段落**就是标题块和落款块的分界。作者摆
    封面就是靠这串空行把落款顶到页底的，所以这个信号既简单又稳。找不到分界
    就整块当标题。

    只改格式和空行，一个字都不删 —— 落款里的单位名、日期原样留着（日期会
    规范成 2026年4月）。"""
    cover = cfg.get('cover') or {}
    if not cover_ids:
        return
    region = [p for p in paragraphs if id(p) in cover_ids]
    if not region:
        return

    # 找最长的空段落串
    best_i = best_n = cur_i = cur_n = -1, 0, -1, 0
    best_i, best_n, cur_i, cur_n = -1, 0, -1, 0
    for i, p in enumerate(region):
        if para_text(p).strip():
            cur_i, cur_n = -1, 0
            continue
        if cur_i < 0:
            cur_i = i
        cur_n += 1
        if cur_n > best_n:
            best_i, best_n = cur_i, cur_n
    if best_n >= 2:
        head = [p for p in region[:best_i] if para_text(p).strip()]
        tail = [p for p in region[best_i + best_n:] if para_text(p).strip()]
    else:
        head, tail = [p for p in region if para_text(p).strip()], []

    title_spec = cover.get('title') or {}
    meta_spec = cover.get('meta') or {}
    fonts = cfg['fonts']

    def restyle(p, spec, style_name):
        strip_pPr(p)
        set_style(p, doc, style_name)
        strip_runs(p, drop_bold=False, drop_italic=False)
        p.alignment = ALIGN_MAP.get(spec.get('align', 'center'))
        set_first_line_indent(p, 0)
        for r in p.runs:
            if spec.get('size_pt'):
                r.font.size = Pt(spec['size_pt'])
            if spec.get('bold') is not None:
                r.bold = bool(spec['bold'])
            set_run_fonts(r, spec.get('cjk_font') or fonts['cjk'],
                          spec.get('latin_font') or fonts['latin'])

    for p in head:
        restyle(p, title_spec, S_COVER_TITLE)
    for p in tail:
        restyle(p, meta_spec, S_COVER_META)

    # 日期规范化：落款最后一行像日期就改写
    if tail and (cover.get('date_format') == 'cn'):
        last = tail[-1]
        old = para_text(last).strip()
        new = normalize_cover_date(old)
        if new != old:
            runs = [r for r in iter_all_runs(last) if not is_deleted_run(r)]
            for r in runs:
                for tn in r.iter(qn('w:t')):
                    tn.text = ''
            if runs:
                tn = next(iter(runs[0].iter(qn('w:t'))), None)
                if tn is not None:
                    tn.text = new
                    tn.set(qn('xml:space'), 'preserve')
            stats['cover_date_normalized'] = 1

    # 标题上方的空行数：先删干净再补足
    want_top = int(cover.get('top_blank_lines', 3))
    if head:
        first = head[0]
        body = doc.element.body
        for p in region:
            if p is first:
                break
            if not para_text(p).strip() and p._p.getparent() is not None:
                p._p.getparent().remove(p._p)
        for _ in range(want_top):
            blank = doc.add_paragraph(style=doc.styles[S_COVER_META])
            body.remove(blank._p)
            first._p.addprevious(blank._p)

    # 落款块的垂直位置**不动**。原作者已经用一串空行把它顶到页底了，那串空行
    # 是最可靠的定位信息。生成路径没有原始版面才需要用 w:framePr 去算，重排
    # 路径用它反而有风险：框架的渲染在不同排版引擎里并不一致，实测会把单位和
    # 日期的上下顺序弄反。
    #
    # 但**日期下面留几行是定死的**。原文档里日期后面常常拖着七八个空段落
    # （作者当年一路回车顶出来的），封面底下就空出一大片；也有一个都不留的，
    # 日期贴着页脚。统一成 `bottom_blank_lines` 行。
    want_bottom = cover.get('bottom_blank_lines')
    if tail and want_bottom is not None:
        last = tail[-1]
        body = doc.element.body
        kids = list(body)
        after = kids[kids.index(last._p) + 1:]
        # 只吃掉日期到封面结束之间的空段落，遇到有内容的就停
        n_removed = 0
        for el in after:
            if el.tag != qn('w:p'):
                break
            if ''.join(x.text or '' for x in el.iter(qn('w:t'))).strip():
                break
            if next(el.iter(qn('w:drawing')), None) is not None:
                break
            pPr_e = el.find(qn('w:pPr'))
            if pPr_e is not None and pPr_e.find(qn('w:sectPr')) is not None:
                break
            body.remove(el)
            n_removed += 1
        anchor = last._p
        for _ in range(int(want_bottom)):
            blank = doc.add_paragraph(style=doc.styles[S_COVER_META])
            body.remove(blank._p)
            anchor.addnext(blank._p)
            anchor = blank._p
        stats['cover_bottom_blanks'] = int(want_bottom)
        if n_removed:
            stats['blank_paragraphs_removed'] = \
                stats.get('blank_paragraphs_removed', 0) + n_removed

    stats['cover_restyled'] = len(head) + len(tail)


def _starts_new_page_already(els, i):
    """els[i] 之前是不是已经有东西把页翻过去了。

    分节符（next-page）和显式分页符本身就换页。再给紧随其后的一级标题加一个
    pageBreakBefore，就会**多空一整页**。原文档里为了横排大表插的分节符最容易
    触发这个 —— 用户看到的就是「莫名其妙空了一页」。"""
    for j in range(i - 1, -1, -1):
        prev = els[j]
        if prev.tag == qn('w:tbl'):
            return False
        if prev.tag != qn('w:p'):
            continue
        pPr = prev.find(qn('w:pPr'))
        if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
            return True
        if any(b.get(qn('w:type')) == 'page' for b in prev.iter(qn('w:br'))):
            return True
        if pPr is not None and pPr.find(qn('w:pageBreakBefore')) is not None:
            return True
        if ''.join(x.text or '' for x in prev.iter(qn('w:t'))).strip():
            return False
    return True          # 前面什么都没有＝已经是第一页

def detect_cover_region(doc, paragraphs, feats, roles, body_size_pt):
    """封面区的范围：第一个标题或第一个目录之前的那一段，且长得像封面。

    封面是人手摆出来的 —— 居中的大字、靠空段落顶出来的垂直位置。按正文样式
    重排它，等于把一张排好的封面拍平成左对齐的小字。原样留着永远比重排对。

    「长得像封面」的判据：区域里至少有一个居中且明显大于正文的段落。没有这个
    判据的话，任何以正文开头的文档都会被误判成有封面，开头几段就不会被排版了。

    返回需要跳过的段落 id 集合。"""
    # 格式被清空的文档里一个「套了样式的标题」都没有，下面那条边界条件永远
    # 不成立，封面区会一路吃到文末（然后因为「长得离谱」被整个丢掉）。这种
    # 文档改用文字编号定边界 —— 封面标题不会写成「第 1 章」或「1.2」，
    # 拿它当边界是安全的。
    flat = _no_format_signal(feats)
    CHAPTER_TEXT = re.compile(r'^\s*(第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*[章篇]'
                              r'|\d+(?:\.\d+)*\s+\S)')

    end = len(paragraphs)
    for i, (pp, r) in enumerate(zip(paragraphs, roles)):
        # 只认「明确套了标题样式」的标题。靠长相猜出来的不算 —— 封面标题就是
        # 又大又居中又短，跟标题长得一模一样，拿它当边界的话封面区永远是空的。
        if r['role'] == 'heading' and r.get('why') in ('style', 'outlineLvl'):
            end = i
            break
        if flat and CHAPTER_TEXT.match(para_text(pp).strip()):
            end = i
            break
        if has_field(pp._p, 'TOC'):
            end = i
            break
        # 「目　录」这一行是目录的标题，不属于封面。它在 TOC 域的前一段，
        # 只按域定边界会把它划进封面，然后被当成落款钉到页底去。
        if TOC_TITLE_RE.match(para_text(pp).strip()):
            end = i
            break
    if end == 0 or end > 60:            # 没有封面区，或者长得离谱，不是封面
        return set()
    region = list(zip(paragraphs[:end], feats[:end]))
    looks_like_cover = any(
        f['text'].strip() and f.get('align') == 'center'
        and (f.get('size_pt') or 0) >= body_size_pt * 1.4
        for _pp, f in region)
    if not looks_like_cover and _no_format_signal(feats):
        # **格式被清空的文档**：全篇一个字号、一种对齐、没有加粗，封面上那行
        # 大字也变成了普通正文。「有居中的大字」这个判据永远为假，封面就永远
        # 识别不出来 —— 结果是标题不居中、日期不规范、上面六个空行原样留着。
        #
        # 这种文档只能靠版面结构判：正文开始之前、几行短句、被一大堆空段落
        # 撑开。这几个条件在正文里凑不齐（正文没有这么多空行，也不会只有几行
        # 就撞上第一个标题）。
        looks_like_cover = _cover_by_shape(region)
    if not looks_like_cover:
        return set()
    return {id(pp) for pp, _f in region}


def _no_format_signal(feats):
    """整篇文档有没有任何字号 / 对齐 / 加粗的差异。

    一个都没有，说明格式被清空过（或者是从 PDF、网页粘出来的）。这时所有
    「靠长相判断」的规则都失效，只能退回文字和版面结构。
    """
    seen = [f for f in feats if f['text'].strip()]
    if len(seen) < 20:
        return False                    # 太短，说明不了什么
    sizes = {f.get('size_pt') for f in seen}
    aligns = {f.get('align') for f in seen}
    bolds = {bool(f.get('bold')) for f in seen}
    return len(sizes) <= 1 and len(aligns) <= 1 and len(bolds) <= 1


def _cover_by_shape(region):
    """纯靠版面结构判封面：几行短句，被一大堆空段落撑开。"""
    filled = [f for _pp, f in region if f['text'].strip()]
    blanks = len(region) - len(filled)
    if not (1 <= len(filled) <= 8):
        return False
    if blanks < 3:                      # 封面靠空行定位，一个都没有就不是
        return False
    if blanks < len(filled):            # 空行要比实体行多
        return False
    return all(f['len'] <= 40
               and not f['text'].rstrip().endswith(('。', '.', '；', ';'))
               for f in filled)


def drop_blank_paragraphs(doc, keep=0, after_first_heading=True):
    """Delete filler empty paragraphs. Spacing is the style's job now.

    Skips everything before the first heading by default, because cover pages
    legitimately stack empty paragraphs to position the title vertically."""
    body = doc.element.body
    removed = 0
    run = 0
    started = not after_first_heading
    for p in list(doc.paragraphs):
        if re.match(r'^Heading \d$', _pstyle_name(doc, p)):
            started = True
            run = 0
            continue
        if not started:
            continue
        if _is_droppable_blank(p):
            run += 1
            if run > keep:
                body.remove(p._p)
                removed += 1
        else:
            run = 0
    return removed


def _heading_numbers(doc, cfg):
    """重排后每个标题的编号字符串，如 {'1', '1.1', '2.3.1'}。

    编号是 Word 按 numbering.xml 现算的，文档里没有这几个字符 —— 所以只能
    照着同一套规则自己数一遍。数错了顶多是误报，比不查强。"""
    lv_fmt = ((cfg['heading'].get('numbering') or {}).get('levels')) or []
    max_level = int(cfg['heading'].get('max_level', 5))
    counters = [0] * (max_level + 1)
    out = set()
    for p in doc.paragraphs:
        m = re.match(r'^heading (\d)$', _pstyle_name(doc, p).lower())
        if not m:
            continue
        lv = int(m.group(1))
        if lv > max_level:
            continue
        counters[lv - 1] += 1
        for k in range(lv, max_level):
            counters[k] = 0
        if lv - 1 < len(lv_fmt):
            out.add('.'.join(str(counters[i]) for i in range(lv)))
    return out


def _caption_numbers(doc):
    """重排后所有题注的编号，如 {'表2-6', '图3-1'}。"""
    out = set()
    for p in doc.paragraphs:
        nm = _pstyle_name(doc, p)
        if nm not in ('AF Table Caption', 'AF Figure Caption'):
            continue
        m = re.match(r'^\s*([表图])\s*(\d+(?:-\d+)?)', p.text.strip())
        if m:
            out.add(f'{m.group(1)}{m.group(2)}')
    return out


def _scan_crossrefs(doc, cfg, stats):
    from engine.crossref import (scan_section_refs, scan_caption_refs,
                                 scan_repeats, SECTION_REF)
    texts = [(i, p.text) for i, p in enumerate(doc.paragraphs) if p.text.strip()]
    bad_sec = scan_section_refs(_heading_numbers(doc, cfg), texts)
    bad_cap = scan_caption_refs(_caption_numbers(doc), texts)
    reps = scan_repeats(texts)
    if bad_sec:
        stats['dead_section_refs'] = len(bad_sec)
        stats['_dead_section_samples'] = [x[2].strip() for x in bad_sec[:3]]
    # 编号存在、但重排动过标题层级的，指向未必还对 —— 只提示，不下结论
    all_sec = [x for _i, tx in texts for x in SECTION_REF.findall(tx)]
    live = [x for x in all_sec if x not in {b[1] for b in bad_sec}]
    if live and (stats.get('tabbed_rows') or stats.get('heading_levels_clamped')
                 or stats.get('heading_levels_promoted')):
        stats['section_refs_to_verify'] = len(live)
        stats['_live_ref_samples'] = live[:5]
    if bad_cap:
        stats['dead_caption_refs'] = len(bad_cap)
        stats['_dead_caption_samples'] = [x[2].strip() for x in bad_cap[:3]]
    if reps:
        high = [x for x in reps if x[3] == 'high']
        maybe = [x for x in reps if x[3] != 'high']
        if high:
            stats['repeated_words_sure'] = len(high)
            stats['_repeat_sure'] = [f'{w}（{c.strip()}）' for _i, w, c, _k in high[:3]]
        if maybe:
            stats['repeated_words_maybe'] = len(maybe)
            stats['_repeat_maybe'] = [f'{w}（{c.strip()}）' for _i, w, c, _k in maybe[:3]]


def integrity(path_or_doc):
    """Count the things a naive rebuild would destroy."""
    doc = path_or_doc if hasattr(path_or_doc, 'element') else Document(path_or_doc)
    body = doc.element.body
    counts = {
        'comments': len(list(body.iter(qn('w:commentReference')))),
        'tracked_insertions': len(list(body.iter(qn('w:ins')))),
        'tracked_deletions': len(list(body.iter(qn('w:del')))),
        'hyperlinks': len(list(body.iter(qn('w:hyperlink')))),
        'equations': len(list(body.iter(
            '{http://schemas.openxmlformats.org/officeDocument/2006/math}oMath'))),
        'drawings': len(list(body.iter(qn('w:drawing')))),
        'footnote_refs': len(list(body.iter(qn('w:footnoteReference')))),
        'bookmarks': len(list(body.iter(qn('w:bookmarkStart')))),
        'text_chars': sum(len(t.text or '') for t in body.iter(qn('w:t'))),
        'paragraphs': len(list(body.iter(qn('w:p')))),
        'tables': len(list(body.iter(qn('w:tbl')))),
    }
    return counts


def reflow(in_path, out_path, cfg, dry_run=False, insert_toc=None, keep_blank=0,
           caption_names=None, clean_annotations=None, decisions=None,
           review_plan_out=None):
    doc = Document(in_path)
    before = integrity(doc)

    # 清理审阅痕迹要在**分类之前**：接受修订会改变段落的文字内容，
    # 分类判据（有没有制表符、行末是什么标点）看的必须是最终文字。
    _ann = {}
    if clean_annotations:
        from engine.annotations import clean as _clean_ann
        _ann = _clean_ann(doc.element.body, **clean_annotations)

    # 最先做：清掉纯粹用来换页的冗余分节符。放在分类之前，后面所有按节
    # 计算的东西（页码角色、封面区）看到的才是干净的结构。
    _dropped_breaks = drop_redundant_section_breaks(doc)

    resolver = StyleResolver(doc)
    prof = profile(doc, resolver)
    feats, roles = prof['feats'], classify(prof['feats'], prof['body_size_pt'], prof.get('numbering'))

    # ---- 智能体裁决 ------------------------------------------------------
    # 有一类判断在 OOXML 层面没有任何可区分的特征（见 engine/review.py），
    # 硬猜只会在两边来回翻车。把判断题连同上下文交出去，裁决再喂回来。
    from engine.review import build_plan, apply_decisions
    from engine.pagemap import section_path
    _st = [((f.get('style_name') or ''), f['text']) for f in feats]

    if review_plan_out:
        plan = build_plan(roles, feats, lambda k: section_path(_st, k))
        Path(review_plan_out).write_text(
            json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
        return None, None, None, {'review_items': len(plan)}, None
    _n_decisions = apply_decisions(roles, feats, decisions) if decisions else 0
    paragraphs = doc.paragraphs
    stats = Stats()
    if _n_decisions:
        stats['agent_decisions_applied'] = _n_decisions
    plan = []
    if _dropped_breaks:
        stats['redundant_section_breaks_removed'] = _dropped_breaks

    # 只压无序列表。有序列表的层级由 analyze.assign_list_structure 按夹住关系
    # 定好了，再压一遍会把「1）嵌在（1）下面」这层信息抹掉 —— 那正是原来
    # 四个红框全变（1）的原因之一。
    _list_relevel = normalize_list_levels(roles, feats, ordered_too=False)
    _headingish = mark_heading_style_lists(roles, feats)
    if _headingish:
        stats['ordered_lists_as_heading'] = _headingish
    if _list_relevel:
        stats['list_levels_normalized'] = _list_relevel

    # 标题占比离谱 = 这份文档在拿标题样式当别的东西用。照着排会产出几百个
    # 编号标题和几百条目录项，不如停下来说清楚。
    nonempty = [f for f in feats if f['text'].strip()]
    heads = [r for r, f in zip(roles, feats)
             if r['role'] == 'heading' and f['text'].strip()]
    if nonempty and len(heads) / len(nonempty) > 0.35:
        stats['heading_ratio_pct'] = round(len(heads) / len(nonempty) * 100)

    # 原文档最浅的标题可能是二级或三级（比如整份文稿是从别处摘出来的章节）。
    # 照搬的话新文档就没有一级标题，目录会塌陷、章节编号从 1.1 起。整体平移。
    promoted = 0
    if (cfg['heading'] or {}).get('auto_promote', True):
        hl = [r['level'] for r in roles if r['role'] == 'heading' and r.get('level')]
        if hl and min(hl) > 1:
            promoted = min(hl) - 1
            for r in roles:
                if r['role'] == 'heading' and r.get('level'):
                    r['level'] -= promoted
            stats['heading_levels_promoted'] = promoted

    if dry_run:
        for p, f, r in zip(paragraphs, feats, roles):
            plan.append({'role': r['role'], 'level': r.get('level'),
                         'why': r.get('why'), 'text': f['text'][:48]})
        return None, before, before, stats, plan

    if promoted:
        print(f'提示：原文最浅的标题是 {promoted + 1} 级，已整体提升 {promoted} 级，'
              f'作为一级标题处理', file=sys.stderr)

    # ---- 1. install the target styles + numbering -------------------------
    ids = setup_styles(doc, cfg)
    ex = (cfg.get('heading') or {}).get('_extrapolated_from')
    if ex:
        # 参考规范只到 N 级、更深的几级是按规律续出来的 —— 必须报给用户。
        # 不说的话他会以为参考文档里本来就定义了那么多级。
        stats['heading_levels_given'] = ex['given']
        stats['heading_levels_extrapolated'] = ex['added']
    max_level = int(cfg['heading'].get('max_level', 5))
    list_levels = cfg['list'].get('levels') or []

    # ---- 2. rebind every paragraph ---------------------------------------
    prev_role = None
    list_num_id = None
    list_group = None
    list_kind = None
    bullet_levels = (cfg['list'].get('bullet_levels') or [])
    bullet_end = (cfg['list'].get('bullet_end_punct') or '')
    list_end = (cfg['list'].get('list_end_punct') or '')
    chapter = 0
    counters = Counter()
    # 一级标题正好是全文第一段内容时不能分页 —— 那会在文档开头留一张白页。
    # 只要前面有任何东西（封面、版本表、摘要），就必须分。
    first_content = next((id(p) for p, f in zip(paragraphs, feats) if f['text'].strip()), None)

    # 哪些段落前面已经有分节符/分页符把页翻过去了 —— 这些不能再加分页
    _body_els = list(doc.element.body)
    _idx_of = {id(e): i for i, e in enumerate(_body_els)}
    _page_fresh_ids = {id(pp) for pp in paragraphs
                       if id(pp._p) in _idx_of
                       and _starts_new_page_already(_body_els, _idx_of[id(pp._p)])}

    # 封面区无论如何都要先认出来：正文那套样式对它一定是错的。认出来之后
    # 要么原样保留（cover.reflow=false），要么按封面规范单独重排（默认）。
    cover_ids = detect_cover_region(doc, paragraphs, feats, roles, prof['body_size_pt'])
    if cover_ids and not (cfg.get('cover') or {}).get('reflow', True):
        stats['cover_paragraphs_untouched'] = len(cover_ids)

    for p, f, r in zip(paragraphs, feats, roles):
        if id(p) in cover_ids:
            continue                 # 封面原样保留，一个属性都不碰
        role = r['role']
        text = f['text']

        if role == 'title':
            # 文档大标题：不编号、不分页，套独立样式
            strip_pPr(p)
            set_style(p, doc, S_DOC_TITLE)
            strip_runs(p, stats=stats)
            stats['doc_title'] += 1

        elif role == 'heading':
            raw_level = max(r.get('level') or 1, 1)
            level = min(raw_level, max_level)
            if raw_level > max_level:
                stats['heading_levels_clamped'] += 1
            if level == 1:
                chapter += 1
                for k in ('table', 'figure'):
                    if (cfg[k].get('caption') or {}).get('scope', 'chapter') == 'chapter':
                        counters[k] = 0
            strip_pPr(p)
            set_style(p, doc, f'Heading {level}')
            # clear_bold：标题的粗细由样式说了算。原文里的 `<w:b w:val="0"/>`
            # 是「明确不加粗」，直接格式压过样式，留着的话三级标题永远粗不起来
            # —— 和表头那个坑一模一样。
            strip_runs(p, stats=stats, clear_bold=True)
            if (cfg['heading'].get('numbering') or {}).get('enabled'):
                # The style supplies the number now; a typed one would double up.
                clean, prefix, _kind = strip_number_prefix(text.strip())
                if prefix:
                    lead = len(text) - len(text.lstrip())
                    strip_leading_text(p, lead + len(prefix), stats)
                    stats['heading_numbers_removed'] += 1
            spec = heading_spec(cfg, level)
            already = id(p) in _page_fresh_ids
            if spec.get('page_break_before') and id(p) != first_content and not already:
                pPr = p._p.get_or_add_pPr()
                pPr.get_or_add_pageBreakBefore()
            stats[f'heading_l{level}'] += 1

        elif role == 'list' and list_levels:
            ordered = r.get('ordered', True)
            specs = list_levels if ordered else (bullet_levels or list_levels)
            styles = S_LIST if ordered else S_BULLET
            level = min(r.get('level') or 0, len(specs) - 1)
            strip_pPr(p)
            set_style(p, doc, styles[min(level, len(styles) - 1)])
            strip_runs(p, stats=stats)
            m = LIST_MARKER_RE.match(text)
            if m:
                strip_leading_text(p, m.end(), stats)
                stats['list_markers_removed'] += 1
            # 有序列表的标点由 analyze 按**整组**判好了（组内有冒号收尾就全组不加，
            # 否则按标题式/枚举式）。逐条判会出现同一组一半带句号一半不带。
            if ordered:
                end_punct = '' if r.get('no_punct') else list_end
            else:
                end_punct = bullet_end
            if end_punct:
                if _retail_paragraph(p, end_punct):
                    stats['list_endings_unified'] += 1
            elif ordered:
                # 不加句号的，原文行末残留的标点要清掉
                if _strip_list_tail_punct(p):
                    stats['list_heading_punct_removed'] += 1

            # 换不换编号实例 = 是不是新的一组。
            # 以前的判据是「上一段不是列表项就换」—— 于是（1）后面夹一张图，
            # 到（2）时就换了新实例，Word 当成全新列表，从 1 重数。一个标题下
            # 四组内容全变成（1）就是这么来的。现在只在真的换组时才换：
            # 跨标题、原文号码回退、原文换了编号实例（都在 analyze 里判好）。
            grp = (ordered, r.get('num_group'), level == 0)
            if (list_num_id is None or list_kind != ordered
                    or (ordered and r.get('num_group') != list_group)):
                list_num_id = ids['numfac'].instance(
                    ids['list_abstract_id'] if ordered else ids['bullet_abstract_id'],
                    restart_levels=list(range(len(specs))))
                list_kind = ordered
                list_group = r.get('num_group')
            elif not ordered and prev_role != 'list':
                # 无序列表没有编号，换不换实例都无所谓，保持原来的行为
                list_num_id = ids['numfac'].instance(
                    ids['bullet_abstract_id'],
                    restart_levels=list(range(len(specs))))
            del grp
            apply_numpr(p, list_num_id, level)
            stats['list_items'] += 1

        elif TOC_TITLE_RE.match(text.strip()):
            # 「目　录」这一行：居中、三号，不是正文
            strip_pPr(p)
            set_style(p, doc, S_TOC_TITLE)
            # clear_bold：「目录」二字的粗细由样式说了算。原文常留着
            # <w:b w:val="0"/>，直接格式压过样式，标题就永远粗不起来 ——
            # 和三级标题、表头那两个坑同一类。
            strip_runs(p, drop_bold=False, stats=stats, clear_bold=True)
            stats['toc_title'] += 1

        elif role == 'caption':
            kind = 'table' if text.strip()[:1] in ('表', 'T') else 'figure'
            strip_pPr(p)
            set_style(p, doc, S_TABLE_CAPTION if kind == 'table' else S_FIGURE_CAPTION)
            strip_runs(p, drop_bold=True, stats=stats)
            if _fieldize_caption(p, doc, cfg, kind, chapter, counters, stats):
                stats[f'{kind}_captions_fieldized'] += 1
            stats['captions'] += 1

        elif role == 'image':
            strip_pPr(p)
            set_style(p, doc, S_FIGURE)   # 居中、无缩进、段前后留白
            n = fit_images_to_width(
                p, content_width_cm(cfg) * (cfg['figure'].get('max_width_pct', 100) / 100.0))
            if n:
                stats['images_resized'] += n
            stats['images'] += 1

        elif role == 'empty':
            strip_pPr(p)
            set_style(p, doc, S_BODY)
            stats['empty'] += 1

        else:
            strip_pPr(p)
            set_style(p, doc, S_BODY)
            strip_runs(p, drop_bold=False, drop_italic=False, stats=stats)
            if r.get('why') == 'heading-with-tab':
                # 「功能点 <tab> 人天」这种两列行：右对齐制表位钉在版心右边，
                # 数字列就对齐了；首行缩进归零，否则第一列会比后面几行右移。
                set_tab_stops(p, [(int(content_width_cm(cfg) / 2.54 * 1440), 'right', None)])
                set_first_line_indent(p, 0)
                stats['tabbed_rows'] += 1
            if r.get('unmarked_list'):
                stats['unmarked_list_paras'] += 1
            if r.get('orphan_label'):
                stats['orphan_labels'] += 1
                stats.setdefault('_orphan_samples', [])
                if len(stats['_orphan_samples']) < 4:
                    stats['_orphan_samples'].append(text.strip()[:16])
            # 组内多数带句号、这一条没有 —— 补上。判据是组内一致性，
            # 不是「这句话该不该有句号」，见 analyze._mark_odd_endings。
            if r.get('needs_period') and cfg['list'].get('unify_group_period', True):
                if _retail_paragraph(p, '。'):
                    stats['group_period_added'] += 1
            stats['body'] += 1

        if role != 'list':
            # 只清无序列表的实例。有序列表的分组由 analyze 判好（跨标题 /
            # 号码回退 / 原文换实例），夹一段正文不是换组的理由 —— 在这里清掉
            # 就等于告诉 Word「新列表」，编号从 1 重数，一个标题下几组内容
            # 全变成（1）。
            if not list_kind:
                list_num_id = None
        prev_role = role

    # ---- 2a. 标点规范化 ---------------------------------------------------
    # 放在重新绑定样式之后：此时段落角色已定，代码段可以整体跳过。
    # w:ins / w:del 里的文字一律不碰 —— 那是别人在修订里写下的原话。
    pcfg = cfg.get('punctuation') or {}
    wcfg = cfg.get('whitespace') or {}
    if pcfg.get('enabled', True) or wcfg.get('enabled', True):
        skip = (qn('w:ins'), qn('w:del'))
        punct_total = Counter()
        targets = list(paragraphs)
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    targets.extend(cell.paragraphs)
        before_clean = 0
        after_clean = 0
        for p in targets:
            if id(p) in cover_ids:
                continue
            if _pstyle_name(doc, p) in ('AF Code', 'HTML Preformatted'):
                continue
            before_clean += len(para_text(p))
            punct_total.update(normalize_paragraph(p, pcfg, qn, skip_tags=skip,
                                                   whitespace=wcfg))
            after_clean += len(para_text(p))
        # 空格/标点规范化删掉的字符要单独记账，否则完整性检查会把「压掉的
        # 多余空格」当成内容丢失，直接判 LOST 拒绝交付。
        if before_clean > after_clean:
            stats['chars_whitespace'] = before_clean - after_clean
        if sum(punct_total.values()):
            stats['text_cleanup'] = sum(punct_total.values())
            for k, v in punct_total.items():
                if v:
                    stats[f'fix_{k}'] = v

    # ---- 2b. drop filler blank paragraphs --------------------------------
    if keep_blank is not None and keep_blank >= 0:
        n = drop_blank_paragraphs(doc, keep=keep_blank)
        if n:
            stats['blank_paragraphs_removed'] = n

    # 被拍平成制表符段落的表格先还原回来，再进下面的表格排版
    recover_flattened_tables(doc, cfg, stats)

    # ---- 3. tables --------------------------------------------------------
    tcfg = cfg['table']
    for table in doc.tables:
        set_table_borders(table, mode=tcfg.get('border', 'grid'),
                          outer_sz=tcfg.get('border_sz', 4),
                          inner_sz=tcfg.get('inner_border_sz', tcfg.get('border_sz', 4)))
        set_table_width_pct(table, tcfg.get('width_pct', 100))
        if fit_table_to_width(table, content_width_cm(cfg)):
            stats['tables_narrowed'] += 1
        if not table.rows:
            continue
        if tcfg.get('repeat_header', True):
            repeat_header_row(table.rows[0])
        # 表头那行也要剥掉直接格式：原文里常带着显式的 <w:b w:val="0"/>，
        # 它会压住样式表里的加粗，重排完表头还是不粗。
        header_bold = bool((tcfg.get('header') or {}).get('bold', True))
        for ri, row in enumerate(table.rows):
            if tcfg.get('cant_split', True) and ri:
                set_row_cant_split(row)
            for cell in row.cells:
                cell_valign(cell, tcfg.get('valign', 'center'))
                for cp in cell.paragraphs:
                    strip_pPr(cp)
                    set_style(cp, doc, S_TABLE_HEADER if ri == 0 else S_TABLE_TEXT)
                    strip_runs(cp, drop_bold=(ri != 0 or header_bold), stats=stats,
                               clear_bold=(ri == 0 and header_bold))
                    set_first_line_indent(cp, 0)
        if tcfg.get('border') == 'three_line':
            set_row_bottom_border(table.rows[0], sz=tcfg.get('border_sz', 4) * 2)
        stats['tables'] += 1

    # ---- 3b. 封面按规范重排 ------------------------------------------------
    if cover_ids and (cfg.get('cover') or {}).get('reflow', True):
        restyle_cover(doc, paragraphs, cover_ids, cfg, stats)

    # ---- 3b2. 浮动图片转嵌入 ---------------------------------------------
    # 必须在补图注**之前**：浮动图不占段落高度，图注会插在一个视觉上根本
    # 不在那儿的位置。
    from engine.ooxml import anchors_to_inline
    _n_anchor = anchors_to_inline(doc)
    if _n_anchor:
        stats['floating_images_inlined'] = _n_anchor

    # ---- 3c. 补上缺失的表名 / 图名 ----------------------------------------
    n, unnamed = add_missing_captions(doc, cfg, caption_names)
    if n:
        stats['captions_added'] = n
    if unnamed:
        stats['captions_unnamed'] = unnamed

    # 手打分页符先清掉：重排之后分页由样式和 keepNext 管，留着只会多出白页。
    drop_manual_page_breaks(doc, cfg, stats)

    # 列表父项和它的子项之间不许分页 —— 子项被甩到下一页开头，读者不知道
    # 那几条属于谁。
    keep_list_parent_with_children(doc, cfg, stats)

    # 表名和表格之间夹着的空段落必须清掉 —— 不受 --keep-blank 影响。
    # keepNext 拴的是「下一段」，中间夹一个空段落，拴住的就是那个空段落，
    # 表照样被挤到下一页，而题注孤零零留在上一页最后一行。
    keep_caption_with_table(doc, stats)

    # ---- 4. 目录 ----------------------------------------------------------
    # **必须排在页面设置前面。** 目录用罗马数字、正文从 1 重新起，靠的是
    # 目录和正文分属两个节（w:pgNumType 是节的属性，没有别的办法）。而
    # split_section_after_toc 是靠「找到 TOC 域」来定分节位置的 —— 先设页面
    # 再插目录，那一步扫过去时文档里根本没有 TOC 域，分节永远不会发生，
    # 罗马数字页码也就永远不生效，而且一路无声无息。
    toc = cfg.get('toc') or {}
    if insert_toc if insert_toc is not None else toc.get('enabled', False):
        if has_toc_field(doc):
            # 原文档自己就有目录。再插一个，读者会看到两份目录，而且新的那份
            # 还跑到了封面前面。
            stats['toc_already_present'] = 1
        else:
            # 手打的静态目录先拆掉再插自动目录 —— 留着就是两份，而且旧的那份
            # 页码永远是错的。
            title_el, entries = find_static_toc(doc)
            if title_el is not None:
                # 删掉的字符要记账 —— 否则完整性检查把「换掉静态目录」当成
                # 内容丢失，直接判 LOST 拒绝交付。一份 25 页的演示文档里
                # 光目录就是 800 多个字符。
                gone = sum(len(x.text or '')
                           for e in [title_el] + entries
                           for x in e.iter(qn('w:t')))
                for e in [title_el] + entries:
                    e.getparent().remove(e)
                stats['static_toc_replaced'] = 1
                stats['chars_static_toc'] = gone
                stats['paras_static_toc'] = 1 + len(entries)
            _prepend_toc(doc, cfg)
            stats['toc_inserted'] += 1

    # ---- 5. page setup, headers, footers ---------------------------------
    pn = cfg.get('page_number') or {}
    if pn.get('enabled', True) and pn.get('front_matter_format'):
        # 先分「封面 / 目录」，再分「目录 / 正文」。顺序不能反：后者是按
        # TOC 域定位的，前者会顺手删掉域前面的空段落，先跑后者会把它算进
        # 上一节里。
        split, dropped = split_section_before_toc(
            doc, keep_blank=int((cfg.get('cover') or {}).get(
                'bottom_blank_lines', 0) or 0))
        if split:
            stats['section_split_before_toc'] = 1
        if dropped:
            stats['blank_paragraphs_removed'] = \
                stats.get('blank_paragraphs_removed', 0) + dropped
        if split_section_after_toc(doc):
            stats['section_split_after_toc'] = 1
    # 奇偶页不同的页脚会让偶数页丢页码（几乎没人定义过偶数页页脚）
    if set_even_odd_headers(doc, False):
        stats['even_odd_headers_off'] = 1
    toc_sec, body_sec = front_matter_sections(doc)
    front_fmt = pn.get('front_matter_format')
    sections = list(doc.sections)
    for i, section in enumerate(sections):
        landscape = section.page_width > section.page_height
        apply_page_setup(section, cfg, landscape=landscape)
        if not pn.get('enabled', True):
            blank_footer(section)
            set_chapter_header(section, cfg)
            continue

        is_cover = toc_sec is not None and i < toc_sec
        is_toc = (toc_sec is not None and body_sec is not None
                  and toc_sec <= i < body_sec)

        if is_cover and not pn.get('cover_numbered', True):
            blank_footer(section)                     # 封面整节不编号
            stats['cover_page_unnumbered'] = 1
        elif is_toc and front_fmt:
            set_page_number_footer(section, cfg, numfmt=None)
            if i == toc_sec:
                set_page_numbering(section,
                                   start=int(pn.get('front_matter_start', 1)),
                                   fmt=front_fmt)     # 目录用 Ⅰ Ⅱ Ⅲ，从第一页起
            else:
                _clear_page_restart(section)
        else:
            set_page_number_footer(section, cfg)
            if body_sec is not None and i == body_sec:
                set_page_numbering(section, start=int(pn.get('start', 1)),
                                   fmt='decimal')     # 正文从 1 重新起
            elif i == 0 and body_sec is None:
                set_page_numbering(section, start=int(pn.get('start', 1)),
                                   fmt='decimal')
            else:
                # 作者常在中间某节写死 start=1，页码从半路重数一遍。清掉。
                _clear_page_restart(section)
        set_chapter_header(section, cfg)

    # 封面和目录在同一节时，退而求其次：用「首页不同」只让封面那一页没页码
    if (toc_sec == 0 or toc_sec is None) and cover_ids \
            and not pn.get('cover_numbered', True) and pn.get('enabled', True):
        sec0 = sections[0]
        sec0.different_first_page_header_footer = True
        for para in list(sec0.first_page_footer.paragraphs):
            para._p.getparent().remove(para._p)
        sec0.first_page_footer.add_paragraph()
        stats['cover_page_unnumbered'] = 1

    for k, v in _ann.items():
        stats[k] = v

    # ---- 交叉引用与重复词：只查不改 --------------------------------------
    # 必须放在**编号定完之后**：重排会重新给标题编号，正文里手打的
    # 「详见 2.4.4.1.3」是死字符串，不会跟着变。改之前指向 A，改之后指向别处
    # 或者指向一个不存在的节 —— 而文档打开一切正常，读者翻过去才发现。
    _scan_crossrefs(doc, cfg, stats)

    set_updatefields(doc)

    # 收尾修复：把结构性违规掰回来。多半是原文带来的，但我们是最后碰这个
    # 文件的人 —— 交出去 Word 打不开，用户不关心是谁弄坏的。
    from engine.ooxml import repair_document
    for k, v in repair_document(doc).items():
        stats[k] = v

    doc.save(out_path)
    if _ann.get('comments_dropped'):
        # 只删正文引用会留下悬空批注，Word 打开时报文档损坏
        from engine.annotations import purge_comment_parts
        purge_comment_parts(out_path)

    # 出厂自检：Word 打不打得开。排版查全绿的文件照样可能一双击就报「文档已
    # 损坏」—— 那是另一套校验（部件声明、关系、批注 id），跟排版无关，而且
    # LibreOffice 一律照开不误，不主动验就只能等用户来报错。
    from engine.ooxml import verify_openable
    broken = verify_openable(out_path)
    if broken:
        stats['_openable_problems'] = broken

    after = integrity(Document(out_path))
    return doc, before, after, stats, plan



def _load_caption_names(path):
    """读 --captions 文件。**两种写法都收。**

    `--list-captions` 吐出来的是一串带 index/kind/context 的对象，「需要你过目」
    那段提示也是让人「把 name 逐条填上」—— 于是人自然会把带 name 的对象数组
    交回来。但加载器原先只认纯字符串数组，回填时崩在
    `can only concatenate str (not "dict")`，报错还指向拼接那一行，跟用户做的
    事对不上号。说明怎么写，实现就得怎么收。

    支持：
      ["名字A", "名字B", ...]                       —— 按顺序对齐
      [{"index": 0, "name": "名字A"}, ...]          —— 按 index 对齐，可以不全
    """
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise SystemExit('--captions 需要一个 JSON 数组')
    if all(isinstance(x, str) or x is None for x in data):
        return data
    out = {}
    for i, it in enumerate(data):
        if isinstance(it, str):
            out[i] = it
        elif isinstance(it, dict):
            nm = it.get('name')
            if nm:
                out[int(it.get('index', i))] = str(nm)
        elif it is not None:
            raise SystemExit(f'--captions 第 {i} 项看不懂：{it!r}')
    if not out:
        return []
    return [out.get(i) for i in range(max(out) + 1)]


def has_toc_field(doc):
    """文档里已经有 TOC 域了吗。"""
    return has_field(doc.element.body, 'TOC')


def find_static_toc(doc):
    """找出手打的静态目录：一行「目录」，后面跟着一串「标题……页码」。

    **只认 TOC 域是不够的。** 很多人的目录是手敲的或者从别处粘的，一串文字加
    手写页码，没有任何域。这种目录的页码从粘进来那天起就不会再变，而 `--toc`
    看不见它，于是又插一份自动目录 —— 读者拿到手是两份目录，前一份还是错的。

    判据保守：标题行必须是「目录」两个字（可能中间有空格），条目必须在第一个
    真标题之前，且长得像目录条目（行末是页码，或者有点线引导符 / 制表符）。
    认不准就宁可不动 —— 误删用户正文比多一份目录严重得多。"""
    body = doc.element.body
    els = [e for e in body if e.tag == qn('w:p')]

    def text(e):
        return ''.join(x.text or '' for x in e.iter(qn('w:t'))).strip()

    def is_heading(e):
        pPr = e.find(qn('w:pPr'))
        st = pPr.find(qn('w:pStyle')) if pPr is not None else None
        if st is None:
            return False
        sid = st.get(qn('w:val')) or ''
        node = doc.styles.element.xpath(f'//w:style[@w:styleId="{sid}"]')
        if not node:
            return False
        nm = node[0].find(qn('w:name'))
        return nm is not None and (nm.get(qn('w:val')) or '').lower().startswith('heading ')

    title_i = None
    for i, e in enumerate(els):
        if is_heading(e):
            break
        if TOC_TITLE_RE.match(text(e)):
            title_i = i
            break
    if title_i is None:
        return None, []

    entry = re.compile(r'(\.{3,}|·{3,}|…{2,})\s*\d+\s*$|\s\d{1,4}\s*$')
    entries = []
    for e in els[title_i + 1:]:
        if is_heading(e):
            break
        s = text(e)
        if not s:
            # 目录中间的空行跟着一起走，但空行本身不足以证明这里还是目录
            if entries:
                entries.append(e)
            continue
        if entry.search(s) or next(e.iter(qn('w:tab')), None) is not None:
            entries.append(e)
        else:
            break
    while entries and not text(entries[-1]):
        entries.pop()
    return (els[title_i], entries) if entries else (None, [])


def _toc_anchor(doc):
    """目录该插在哪儿：第一个标题之前。

    插在 body 最开头是错的 —— 那会跑到封面前面去，第一页变成半张目录。
    第一个标题之前正好是「封面之后、正文之前」，不需要认出封面长什么样。"""
    body = doc.element.body
    for el in body:
        if el.tag != qn('w:p'):
            continue
        pPr = el.find(qn('w:pPr'))
        st = pPr.find(qn('w:pStyle')) if pPr is not None else None
        if st is None:
            continue
        sid = st.get(qn('w:val')) or ''
        try:
            style = doc.styles.element.xpath(f'//w:style[@w:styleId="{sid}"]')
        except Exception:
            style = []
        if style:
            nm = style[0].find(qn('w:name'))
            if nm is not None and (nm.get(qn('w:val')) or '').lower().startswith('heading '):
                return el
    return body.find(qn('w:p'))


def _prepend_toc(doc, cfg):
    """在正文之前插一段目录（分页符 + 标题 + TOC 域）。"""
    toc = cfg.get('toc') or {}
    body = doc.element.body
    first = _toc_anchor(doc)
    if first is None:
        return

    def new_para(style_name):
        p = doc.add_paragraph(style=doc.styles[style_name])
        body.remove(p._p)
        return p

    brk = new_para(S_BODY)
    brk.add_run().add_break(WD_BREAK.PAGE)

    title = None
    if toc.get('title'):
        title = new_para(S_TOC_TITLE)
        title.add_run(toc['title'])

    field = new_para(S_BODY)
    set_first_line_indent(field, 0)
    add_field(field, f'TOC \\o "1-{int(toc.get("levels", 3))}" \\h \\z \\u',
              cached_text=toc.get('placeholder',
                                  '目录将在 Word 中生成：全选后按 F9 更新域 / '
                                  'Select all and press F9 in Word.'),
              size_pt=(toc.get('entry_style') or {}).get('size_pt',
                                                         cfg['body']['size_pt']),
              cjk_font=cfg['fonts']['cjk'], latin_font=cfg['fonts']['latin'])

    # **顺序必须是 分页符 → 标题 → 域。**
    # addprevious 每次都插在 `first` 正前方，所以列表里排在前面的先落位、
    # 也就排在最前面。写反了的后果是「域在前、标题在后」：目录页顶上没有
    # 「目录」二字，而那个标题跑到正文前面单占一页 —— 而且分节符是挂在域那
    # 一段上的，标题就落进了正文节，页码显示成 1。三个毛病一个根因。
    for p in ([brk, title, field] if title is not None else [brk, field]):
        first.addprevious(p._p)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input_docx')
    ap.add_argument('output_docx', nargs='?')
    ap.add_argument('--style', default='company')
    ap.add_argument('--config', action='append', default=[])
    ap.add_argument('--dry-run', action='store_true',
                    help='print the classification and change nothing')
    ap.add_argument('--toc', dest='toc', action='store_true', default=None,
                    help='insert a table of contents at the top')
    ap.add_argument('--no-toc', dest='toc', action='store_false')
    ap.add_argument('--accept-revisions', action='store_true',
                    help='接受所有修订，清掉修订痕迹（插入的留下、删除的消失）')
    ap.add_argument('--drop-comments', action='store_true', help='删除所有批注')
    ap.add_argument('--drop-highlight', action='store_true',
                    help='清除荧光笔高亮和字符底纹（表格单元格底纹不动）')
    ap.add_argument('--clean-annotations', action='store_true',
                    help='上面三项一起做：交一份没有任何审阅痕迹的干净稿')
    ap.add_argument('--review-plan', metavar='FILE',
                    help='把「规则判不可靠」的地方导成判断题 JSON 后退出，'
                         '交给智能体逐条裁决')
    ap.add_argument('--decisions', metavar='FILE',
                    help='智能体填好的裁决，按它执行；没填的按 default 走')
    ap.add_argument('--issues', metavar='FILE',
                    help='排版问题清单 JSON（默认写到输出文件旁边的 '
                         '<输出名>.issues.json）；textcheck --issues 读它，'
                         '把「没修、要你判断」的项并进检查报告')
    ap.add_argument('--no-conformance', action='store_true',
                    help='跳过收尾的规范符合性检查')
    ap.add_argument('--set', action='append', default=[], dest='sets',
                    metavar='PATH=JSON',
                    help='零星改一项配置，例如 --set page.margin_left_cm=3.5')
    ap.add_argument('--list-captions', action='store_true',
                    help='列出原文里没有表名/图名的表和图（JSON，含上下文），'
                         '供智能体拟名后用 --captions 回填')
    ap.add_argument('--captions', metavar='FILE',
                    help='表名/图名 JSON：一个字符串数组，顺序与 --list-captions 一致')
    ap.add_argument('--keep-blank', type=int, default=0, metavar='N',
                    help='keep at most N consecutive empty paragraphs in the body '
                         '(default 0: spacing comes from the styles). '
                         'Use -1 to leave every empty paragraph alone.')
    args = ap.parse_args()

    if args.list_captions:
        cfg = resolve_config(STYLES_DIR, args.style, args.config, args.sets)
        doc = Document(args.input_docx)
        # **先把拍平的表格还原出来再扫。** 不还原的话，这一步看到的是「一串
        # 带制表符的段落」，一张表都数不到，返回空清单；而正式重排时它们会变
        # 成真表格并补上题注 —— 于是成品里几十条题注只有编号没有名字，
        # 用户按提示跑 --list-captions 却拿到一个空数组，完全对不上。
        # 这一步和正式重排必须看见同一份文档。
        recover_flattened_tables(doc, cfg, {})
        out = [{'index': it['index'], 'kind': it['kind'],
                'number': f"{it['chapter']}-{it['seq']}", 'context': it['context']}
               for it in scan_captions(doc, cfg)]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    cfg = resolve_config(STYLES_DIR, args.style, args.config, args.sets)
    # 差异要在这里算：引擎跑起来会往配置里补派生字段，之后再比全是噪音
    from conformance import diff_from_default, summarize
    _overrides = (diff_from_default(STYLES_DIR, args.style, cfg)
                  if args.style and not args.no_conformance else [])
    for w in validate_numbering(cfg):
        print(f'warning: {w}', file=sys.stderr)

    if args.dry_run:
        _, before, _, _, plan = reflow(args.input_docx, None, cfg, dry_run=True)
        print(f'{"ROLE":<9} {"LVL":<4} {"WHY":<11} TEXT')
        for row in plan:
            print(f'{row["role"]:<9} {str(row["level"] or ""):<4} '
                  f'{str(row["why"] or ""):<11} {row["text"]}')
        print('\nsource document contains:')
        for k, v in before.items():
            if v:
                print(f'  {k}: {v}')
        return

    if args.review_plan:
        _, _, _, st, _ = reflow(args.input_docx, None, cfg,
                                review_plan_out=args.review_plan)
        print(f"判断题 {st['review_items']} 条 -> {args.review_plan}")
        print('  逐条填 decision 后：'
              'reflow.py 原文.docx 输出.docx --decisions <该文件>')
        return

    if not args.output_docx:
        ap.error('output_docx is required unless --dry-run / --review-plan')

    names = _load_caption_names(args.captions)

    from engine.review import load_decisions
    _decisions = load_decisions(args.decisions)
    _, before, after, stats, _ = reflow(args.input_docx, args.output_docx, cfg,
                                        insert_toc=args.toc,
                                        keep_blank=(None if args.keep_blank < 0
                                                    else args.keep_blank),
                                        caption_names=names,
                                        decisions=_decisions,
                                        clean_annotations={
                                            'revisions': args.accept_revisions
                                            or args.clean_annotations,
                                            'comments': args.drop_comments
                                            or args.clean_annotations,
                                            'highlight': args.drop_highlight
                                            or args.clean_annotations})
    print(f'reflowed -> {args.output_docx}')
    print(f'changes: {stats.show()}')

    if not args.no_conformance:
        summarize(args.output_docx, cfg, overrides=_overrides, style_name=args.style)

    # ---- 需要人过目的事项 -------------------------------------------
    # 重排**不做事前确认** —— 原件不动、输出是新文件，拦一道只是浪费时间。
    # 代价是这里成了唯一的反馈通道：凡是机器自己也拿不准、或者动了内容
    # （不只是格式）的地方，都必须在这里说清楚，而且要说具体做了什么，
    # 不能只说「已处理」。
    notes = []

    def note(head, *body, todo=False, samples=()):
        """记一条要让人知道的事。

        `todo=True` 表示**没修、需要人判断**；默认是「已经改了，只是告诉你一声」。
        这个区分要落到检查报告里 —— 用户要的是「确定的直接修，不确定的写进
        报告」，那报告就必须把两者分开，而不是混成一串提示。
        """
        notes.append({'head': head,
                      'body': [b for b in body if b],
                      'todo': bool(todo),
                      'samples': [s for s in samples if s]})

    if stats.get('heading_ratio_pct'):
        note(f"非空段落里有 {stats['heading_ratio_pct']}% 被判成了标题",
             "正常文档在 5%~15%。这么高说明原文在拿标题样式当别的东西用"
             "（清单、加粗强调、导航折叠）。",
             "逐段看分类：--dry-run", todo=True)
    if stats.get('tabbed_rows'):
        note(f"{stats['tabbed_rows']} 段带制表符的标题成串出现，已按清单行排",
             "「条目 <tab> 数值」连着排一长串，是工作量清单不是章节标题，"
             "当标题排会产生几百个编号和几百条目录项。",
             "孤立出现的带制表符标题（小节标题后挂个工时数）不受影响，仍是标题。")
    if stats.get('heading_levels_clamped'):
        note(f"{stats['heading_levels_clamped']} 个标题超过风格包的最深级别，已压平",
             "压平会让两个不同层级变得无法区分，编号也跟着错。",
             "改法：给 heading.levels 和 heading.numbering.levels 各补一级", todo=True)
    if stats.get('dead_section_refs'):
        note(f"{stats['dead_section_refs']} 处「见 X.Y.Z」指向的章节号不存在",
             "重排会重新给标题编号，正文里手打的章节号是死字符串，不会跟着变。",
             "样例：" + " ／ ".join(stats.get('_dead_section_samples') or []),
             "改不了 —— 手打的引用没有任何线索能对上新编号，只能人工核对。"
             "以后写引用请用 Word 的「交叉引用」功能（REF 域），那种会自动更新。", todo=True, samples=stats.get('_dead_section_samples') or [])
    if stats.get('section_refs_to_verify'):
        note(f"{stats['section_refs_to_verify']} 处手打的章节引用需要你核对",
             "编号在成品里都能找到，但这次重排动过标题层级"
             "（假标题降级 / 层级提升），它们指向的未必还是原来那一节。",
             "涉及：" + "、".join(stats.get('_live_ref_samples') or []),
             "判不准就不替你判 —— 「原文当初显示的是几号」是 Word 现算的，"
             "文档里没存，数标题数出来的和真实显示对不上。")
    if stats.get('dead_caption_refs'):
        note(f"{stats['dead_caption_refs']} 处「如表 N」「见图 N」找不到对应的题注",
             "样例：" + " ／ ".join(stats.get('_dead_caption_samples') or []))
    if stats.get('repeated_words_sure'):
        note(f"{stats['repeated_words_sure']} 处重复词（基本可以断定是手误）",
             "虚词叠用（的的、了了）或四字以上长串重复 —— 中文里没有这种合法用法。",
             "样例：" + " ／ ".join(stats.get('_repeat_sure') or []),
             # 这条以前写「仍然没有自动改」。**技术上对，读起来是错的** ——
             # 排版环节确实不动文字，但紧接着的 textcheck 会全部改掉，
             # 用户看到的是整条流水线。写「没改」会让他以为还得自己动手，
             # 实测那 163 处 textcheck 一处不落地改了。
             "排版环节不动文字；紧接着跑 textcheck.py 会自动改掉这些。"
             "只跑了排版就交付的话，这些还留在文档里。")
    if stats.get('repeated_words_maybe'):
        note(f"{stats['repeated_words_maybe']} 处重复词需要你判断",
             "两三字的实词重复。可能是手误（工作工作），也可能是合法的动词重叠"
             "（研究研究、核对核对）—— 后者是能产的，列多长的白名单都兜不住，"
             "要判得知道这个词在句子里是名词还是动词。",
             "样例：" + " ／ ".join(stats.get('_repeat_maybe') or []), todo=True, samples=stats.get('_repeat_maybe') or [])
    if stats.get('pPr_moved_to_front') or stats.get('orphan_comment_marks_removed') \
            or stats.get('updatefields_reordered'):
        bits = []
        if stats.get('pPr_moved_to_front'):
            bits.append(f"{stats['pPr_moved_to_front']} 段的段落属性不在段首")
        if stats.get('orphan_comment_marks_removed'):
            bits.append(f"{stats['orphan_comment_marks_removed']} 个悬空批注标记")
        if stats.get('updatefields_reordered'):
            bits.append('updateFields 位置不合 schema')
        note('修好了原文档里几处会让 Word 拒绝打开的结构问题',
             '、'.join(bits),
             'LibreOffice 打得开、XSD 只报 warning 的东西，Word 常常直接拒绝。')
    if stats.get('floating_images_inlined'):
        note(f"{stats['floating_images_inlined']} 张浮动图片转成了嵌入型",
             "浮动图不占段落高度，会在上下文之间空出一大块，图注也会和图错位；"
             "「图片居中、超宽缩回版心」这些规则对它统统无效。")
    if stats.get('captions_unnamed'):
        note(f"{stats['captions_unnamed']} 条题注只有编号，还没有名字",
             "引擎补得出「图 2-5」，补不出「图斑多版本模型示意图」—— 它不知道图里画的是什么。",
             "拟名字要看上下文，这一步交给人（或 AI）做：",
             "  1. python3 scripts/reflow.py 原文.docx --list-captions > 图名清单.json",
             "  2. 按 context 里的章节路径和前一句话，把 name 逐条填上",
             "  3. 重排时加 --captions 图名清单.json", todo=True)
    if stats.get('group_period_added'):
        note(f"{stats['group_period_added']} 段补了句号（同组其余段落都有，只有它没有）",
             "判据是组内一致性，不是「这句话该不该有句号」—— 同一组同一种结构，"
             "五条带句号一条不带，不可能是故意的。",
             "不想要：--set list.unify_group_period=false")
    if stats.get('orphan_labels'):
        note(f"{stats['orphan_labels']} 段疑似漏标的标题",
             "夹在两个标题之间、孤零零一个短标签，后面不跟属于它的内容。",
             "样例：" + "、".join(stats.get('_orphan_samples') or []),
             "**没有动它** —— 它要么本该是个标题，要么是写了一半忘了删，"
             "两种可能机器判不了。补句号是错的（「系统描述。」更别扭）。", todo=True, samples=stats.get('_orphan_samples') or [])
    if stats.get('unmarked_list_paras'):
        note(f"{stats['unmarked_list_paras']} 段看着像列表但原文没有编号，按正文排了",
             "连续三段以上的「短标签：内容」，别的章节同样的东西写成「1.时间安排：…」。",
             "**没有自动补编号** —— 给原文没有的段落加编号是加内容，不是排格式，"
             "而且这类连续段里常常混着「第二阶段：核心功能开发」这种小标题，"
             "自动编号会把小标题也编进去。要补请手工加上编号再跑一遍。", todo=True)
    if stats.get('heading_levels_extrapolated'):
        n = stats['heading_levels_extrapolated']
        base = stats.get('heading_levels_given', 0)
        note(f"参考规范只定义到 {base} 级标题，{base + 1}~{base + n} 级是按规律外推的",
             "参考文档只到这么深，是它自己内容没那么深，不是规范禁止更深的层级。"
             "压回第 %d 级会让几个不同层级拿到同一个编号、目录塌成一层。" % base,
             "外推规则：字号按已知级差继续递减（不低于正文）、编号每级追加一段、"
             "加粗字体对齐段前段后沿用最后一级、另起页只给一级。",
             "**这几级不是参考里明写的**，如果规范另有规定请用 --set 覆盖。")
    if stats.get('manual_page_breaks_removed'):
        note(f"删掉了正文里 {stats['manual_page_breaks_removed']} 个手打分页符",
             "重排之后分页归引擎管：一级标题另起一页、题注贴着表格、表格行不"
             "跨页、段落不留孤行。原文那些分页符是作者当年绕开这些问题自己敲的，"
             "问题修好之后只剩副作用 —— 上一页剩大半页空白，整篇凭空胖几十页。",
             "封面和目录之前的不动。不想要：--set page.drop_manual_breaks=false")
    if stats.get('tables_recovered'):
        note(f"还原了 {stats['tables_recovered']} 张被拍平成制表符段落的表格",
             "文档被「清除格式」或从 PDF / 网页粘出来之后，表格会退化成一串用"
             "制表符分隔的普通段落 —— 看着还像表，但框线、居中、跨页重复表头"
             "全都无从谈起。",
             "判据很严：连续 ≥3 段、每段都含制表符、所有行字段数完全一致、"
             "字段数 ≥3。两列的不动，那种多半是「条目 <tab> 数值」的清单行。",
             "**这一步动的是结构**，请抽查几张对不对；不想要："
             "--set table.recover_flattened=false")
    if stats.get('static_toc_replaced'):
        note("删掉了一份手打的静态目录，换成可 F9 更新的自动目录",
             "手打目录的页码从粘进来那天起就不会再变。这一步动的是内容，"
             "不只是格式 —— 如果那段其实不是目录，请从原件重来。")
    if stats.get('cover_restyled'):
        note(f"识别出封面区并按规范重排了 {stats['cover_restyled']} 行",
             "标题上方空三行、居中；单位与日期钉在版心底部。",
             "要原样保留原封面：--set cover.reflow=false")
    if stats.get('comments_dropped'):
        note(f"按要求删除了 {stats['comments_dropped']} 条批注",
             "这一项不可逆，原件里还在。")
    if stats.get('revisions_accepted_ins') or stats.get('revisions_accepted_del'):
        note(f"按要求接受了所有修订"
             f"（插入 {stats.get('revisions_accepted_ins', 0)} 处、"
             f"删除 {stats.get('revisions_accepted_del', 0)} 处）",
             f"被删除的 {stats.get('chars_revision_deleted', 0)} 个字符已消失。"
             f"这一项不可逆，原件里还在。")
    if stats.get('redundant_section_breaks_removed'):
        note(f"删掉了 {stats['redundant_section_breaks_removed']} 个冗余分节符",
             "两侧纸张方向和页边距完全一样，只起强制换页作用，多半是编辑遗留 ——"
             "当初为横排大表插的，表挪走了符号还在，结果一个小节独占一页。",
             "横排页、改了页边距的分节符，以及封面→目录、目录→正文两个边界，都保留。")
    if stats.get('toc_already_present'):
        note("原文档已经有目录了，没有再插一个",
             "要换成本工具生成的目录，先把原来那段删掉再跑。")
    if stats.get('cover_page_unnumbered'):
        note("封面所在的节已设为「首页不同」，封面页不显示页码")

    if notes:
        n_todo = sum(1 for x in notes if x['todo'])
        print(f'\n━━━ 需要你过目（{len(notes)} 项，其中 {n_todo} 项待你判断）'
              + '━' * 12, file=sys.stderr)
        for i, it in enumerate(notes, 1):
            mark = '待确认 ' if it['todo'] else '已处理 '
            print(f'  {i}. [{mark}] {it["head"]}', file=sys.stderr)
            for line in it['body']:
                print(f'     {line}', file=sys.stderr)

    # 写一份结构化的问题清单，交给 textcheck 并进检查报告。
    # **只打 stderr 不够** —— 那是一闪而过的东西，用户关掉终端就没了，
    # 而「哪些没修、为什么没修」恰恰是他最需要留档的部分。
    if args.output_docx:
        issues_path = (Path(args.issues) if args.issues
                       else Path(args.output_docx).with_suffix('.issues.json'))
        try:
            issues_path.write_text(json.dumps(
                {'source': str(args.input_docx), 'items': notes},
                ensure_ascii=False, indent=1), encoding='utf-8')
            print(f'排版问题清单 -> {issues_path}'
                  f'（textcheck --issues 会并进检查报告）', file=sys.stderr)
        except OSError as e:
            print(f'（问题清单没写成：{e}）', file=sys.stderr)

    # 结构概览：一眼看出有没有排歪。判错角色是这套流程唯一机器兜不住的风险，
    # 而它在这一行里最容易露馅 —— 比如一份 30 页的方案只有 2 个一级标题。
    parts = []
    for lvl in range(1, 10):
        n = stats.get(f'heading_l{lvl}')
        if n:
            parts.append(f'{lvl} 级 {n}')
    overview = ' / '.join(parts) if parts else '没有标题'
    print(f'\n结构概览：标题 {overview}'
          f' · 正文 {stats.get("body", 0)}'
          f' · 列表 {stats.get("list_items", 0)}'
          f' · 表 {stats.get("tables", 0)}'
          f' · 题注 {stats.get("captions_added", 0) + stats.get("captions", 0)}',
          file=sys.stderr)

    print('\npreservation check (before -> after):')
    lost = []
    stripped = (stats.get('chars_stripped', 0) + stats.get('chars_whitespace', 0)
                + stats.get('chars_revision_deleted', 0)
                + stats.get('chars_static_toc', 0))
    # 用户明说要清的东西，少了是**执行结果**，不是内容丢失。这里必须逐项放行，
    # 否则清完批注一定报 LOST，交付被自己的防线拦下。
    intentional = {}
    if stats.get('comments_dropped'):
        intentional['comments'] = f'-{stats["comments_dropped"]} (按要求删除批注)'
    if stats.get('revisions_accepted_ins') or stats.get('revisions_accepted_del'):
        for k2 in ('tracked_insertions', 'tracked_deletions'):
            intentional[k2] = '已接受修订，痕迹清除'
    for k in before:
        b, a = before[k], after[k]
        if k in intentional and a <= b:
            mark = intentional[k]
        elif b == a:
            mark = 'ok'
        elif a > b and k in ('paragraphs', 'bookmarks', 'text_chars'):
            # reflow legitimately adds a TOC, its heading and a page break
            mark = 'ok (added by reflow)'
        elif k == 'tables' and a > b and stats.get('tables_recovered'):
            # 把拍平成制表符段落的表格还原回来了 —— 表变多是**做对了事**，
            # 不是内容丢失。完整性检查只认「变少 = 丢了」，不认这一种增加，
            # 于是拦下了一份本来正确的输出。
            mark = f'+{a - b}（还原被拍平的表格 {stats["tables_recovered"]} 张）'
        elif k == 'paragraphs' and a < b and (
                stats.get('blank_paragraphs_removed')
                or stats.get('paras_static_toc')):
            bits = []
            if stats.get('blank_paragraphs_removed'):
                bits.append('填充空行')
            if stats.get('paras_static_toc'):
                bits.append(f"静态目录 {stats['paras_static_toc']} 段")
            mark = f'-{b - a}（{"、".join(bits)}）'
        elif k == 'text_chars' and b - a <= stripped:
            mark = (f'-{b - a} (编号/符号 {stats.get("chars_stripped", 0)} + '
                    f'空格清理 {stats.get("chars_whitespace", 0)}'
                    + (f' + 接受删除 {stats["chars_revision_deleted"]}'
                       if stats.get('chars_revision_deleted') else '')
                    + (f' + 静态目录 {stats["chars_static_toc"]}'
                       if stats.get('chars_static_toc') else '') + ')')
        else:
            mark = 'LOST'
            lost.append(k)
        if b or a:
            print(f'  {k:<20} {b:>6} -> {a:>6}   {mark}')
    broken = stats.get('_openable_problems')
    if broken:
        # 这一条比 LOST 还硬：内容丢了至少文件还能打开，这个是根本打不开。
        print('\n严重：这个文件 Word 可能拒绝打开 —— 不要交付', file=sys.stderr)
        for x in broken:
            print(f'  - {x}', file=sys.stderr)

    if lost:
        print('\nWARNING: content was lost in ' + ', '.join(lost) +
              ' -- do not ship this file', file=sys.stderr)
    if lost or broken:
        sys.exit(1)


if __name__ == '__main__':
    main()
