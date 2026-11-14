#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""逐条比对：成品 .docx 到底符不符合风格包声明的规范。

    python3 scripts/conformance.py 输出.docx --style company
    python3 scripts/conformance.py 输出.docx --style company --only-bad

**为什么需要它。** `check.py` 查的是「这份文档有没有坏」（字体缺失、表格出血、
编号重复）—— 那是通用体检，跟规范无关。规范是另一回事：说好一二级标题黑体三号、
无序列表用圆点、表头加粗、页码底部居中，**做出来到底是不是**？

之前这一环靠人眼看。人眼看不出「三级无序列表用的是 Wingdings 方块」，因为
一份文档里可能只有几十段，翻到才知道。所以要把规范逐条落成可断言的检查。

**查的是段落的有效格式，不是样式定义。** 这两者经常不一样：Word 的直接格式盖在
样式之上，样式里写着四号宋体，段落上挂个直接格式就显示成二号楷体。真实文档遍地
是直接格式，重排剥格式又是启发式的 —— 只读 styles.xml 的话，会出现「检查说符合、
打开一看不符合」，那比不检查更糟。合并逻辑见 `engine/effective.py`。

检查项直接从合并后的配置里读，不是写死的 —— 换风格包，检查项跟着换。这样
「规范」只有一个来源（风格包 JSON），不会出现代码和文档各说各话。
"""

import argparse
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.require import preflight       # noqa: E402
preflight()

from docx import Document                                  # noqa: E402
from docx.oxml.ns import qn                                # noqa: E402

from engine.ooxml import resolve_config, has_field                    # noqa: E402
from engine.styles import heading_spec                     # noqa: E402
from engine.effective import Resolver, body_paragraphs     # noqa: E402

STYLES_DIR = HERE / 'styles'

OK, BAD, NA, TODO = 'ok', 'bad', 'n/a', 'todo'
# BAD  = 排版本身不符合规范，必须改
# TODO = 排版没问题，但还有人要做的事（比如题注还没拟名）—— 不算失败
# NA   = 文档里没有这一项（没有封面就无所谓封面页码）

EPS = 0.02


class Report:
    def __init__(self):
        self.rows = []

    def add(self, group, item, want, got, status, note=''):
        self.rows.append((group, item, want, got, status, note))

    def ok(self, group, item, want, got='', note=''):
        self.add(group, item, want, got or want, OK, note)

    def bad(self, group, item, want, got, note=''):
        self.add(group, item, want, got, BAD, note)

    def na(self, group, item, note=''):
        self.add(group, item, '—', '文档里没有这一项', NA, note)

    def todo(self, group, item, want, got, note=''):
        self.add(group, item, want, got, TODO, note)

    def show(self, only_bad=False):
        width = max((len(r[1]) for r in self.rows), default=10)
        group = None
        n_bad = 0
        for g, item, want, got, status, note in self.rows:
            if status == BAD:
                n_bad += 1
            if only_bad and status not in (BAD, TODO):
                continue
            if g != group:
                print(f'\n【{g}】')
                group = g
            mark = {OK: ' 符合 ', BAD: '不符合', NA: ' 无此项', TODO: ' 待办 '}[status]
            line = f'  {mark}  {item:<{width}}  期望 {want}'
            if status == BAD:
                line += f'   实际 {got}'
            if note:
                line += f'   （{note}）'
            print(line)
        return n_bad


# --------------------------------------------------------------------------
# 比较原语
# --------------------------------------------------------------------------

def same(want, got):
    if want is None:
        return True
    if isinstance(want, bool) or isinstance(got, bool):
        return bool(want) == bool(got)
    if isinstance(want, (int, float)) and isinstance(got, (int, float)):
        return abs(want - got) < EPS       # 14 和 14.0 是同一个字号
    return str(want) == str(got)


def fmt_pt(v):
    return f'{v:g}pt'


def fmt_bool(v):
    return '是' if v else '否'


def fmt_chars(v):
    return f'{v:g} 字符'


def fmt_lines(v):
    return f'{v:g} 行'


def judge(rep, group, item, want, items, get, fmt=str, note='', eq=same):
    """把一组段落的实际取值和期望值比一遍，报「几段不符合、实际是什么」。

    只报计数和取值样本，不报段号 —— 段号对用户没用，他要的是「哪一类没排对」。
    """
    if want is None:
        return
    if not items:
        rep.na(group, item)
        return
    bad = [g for g in (get(f) for f in items) if not eq(want, g)]
    if not bad:
        rep.ok(group, item, fmt(want), note=note)
        return
    seen, vals = set(), []
    for v in bad:
        s = fmt(v) if v is not None else '未设置'
        if s not in seen:
            seen.add(s)
            vals.append(s)
    tail = '、'.join(vals[:3]) + ('…' if len(vals) > 3 else '')
    rep.bad(group, item, fmt(want), f'{len(bad)}/{len(items)} 段是 {tail}', note)


def spacing_lines(f, side):
    """段前 / 段后，统一折算成「行」。磅数只有 0 能安全折算（0 磅就是 0 行）。"""
    v = f.get(f'space_{side}')
    if v is not None:
        return v
    pt = f.get(f'space_{side}_pt')
    if pt is not None:
        return 0.0 if abs(pt) < EPS else None
    return 0.0


def spacing_pt(f, side):
    v = f.get(f'space_{side}_pt')
    if v is not None:
        return v
    lines = f.get(f'space_{side}')
    if lines is not None:
        return 0.0 if abs(lines) < EPS else None
    return 0.0


def indent(f):
    """首行缩进（字符）。用 twips 写的按四号字 14pt 折算，只为判断「是不是 0」。"""
    v = f.get('indent_chars')
    if v is not None:
        return v
    tw = f.get('indent_twips')
    if tw is not None:
        return 0.0 if tw == 0 else round(tw / ((f.get('size_pt') or 14) * 20), 2)
    return 0.0


# --------------------------------------------------------------------------
# 按角色归集段落
# --------------------------------------------------------------------------

def collect(path):
    """把文档里的段落按「它扮演什么角色」分堆，每段带上有效格式。"""
    doc = Document(path)
    R = Resolver(doc, path)
    roles = defaultdict(list)
    flow = body_paragraphs(doc)

    for el in flow:
        f = R.paragraph(el)
        f['_el'] = el
        nm = (f['style_name'] or '').strip()
        low = nm.lower()
        m = re.match(r'^heading (\d)$', low)
        if m:
            roles[('heading', int(m.group(1)))].append(f)
            roles['heading_any'].append(f)
            continue
        m = re.match(r'^af bullet (\d)$', low)
        if m:
            roles[('bullet', int(m.group(1)))].append(f)
            roles['bullet_any'].append(f)
            continue
        m = re.match(r'^af list (\d)$', low)
        if m:
            roles[('list', int(m.group(1)))].append(f)
            roles['list_any'].append(f)
            continue
        key = {'af body': 'body', 'af table caption': 'table_caption',
               'af figure caption': 'figure_caption', 'af figure': 'figure',
               'af toc title': 'toc_title', 'af cover title': 'cover_title',
               'af cover subtitle': 'cover_subtitle', 'af cover meta': 'cover_meta',
               'af equation': 'equation'}.get(low)
        if key == 'body' and has_field(el, 'TOC'):
            # 目录域那一段。里面的字是 Word 自己生成的目录，不是正文散文 ——
            # 拿「首行缩进 2 字符」去卡它，报的是一条永远修不掉的假阳性。
            roles['toc_field'].append(f)
        elif key == 'body' and next(el.iter(qn('w:tab')), None) is not None:
            # 带制表符的「正文」不是散文，是两列行 ——「功能点 <tab> 人天」这种
            # 工作量清单，或者靠制表位居中的公式。它们首行缩进必须是 0、左对齐，
            # 那是设计如此，不是排歪了。拿散文的规矩去卡它们只会报一堆假阳性。
            roles['tabbed_row'].append(f)
        elif key:
            roles[key].append(f)
        elif re.match(r'^toc \d$', low):
            roles['toc_entry'].append(f)
        elif f['has_text']:
            roles['other'].append(f)

    for t in doc.tables:
        for ri, row in enumerate(t.rows):
            for cell in row.cells:
                for p in cell.paragraphs:
                    f = R.paragraph(p._p)
                    low = (f['style_name'] or '').lower()
                    if low == 'af table header':
                        roles['table_header'].append(f)
                    elif low == 'af table text':
                        roles['table_text'].append(f)
    return doc, R, roles, flow


# --------------------------------------------------------------------------
# 逐条比对
# --------------------------------------------------------------------------

COMMON = (
    ('size_pt', '字号', lambda f: f.get('size_pt'), fmt_pt),
    ('bold', '加粗', lambda f: bool(f.get('bold')), fmt_bool),
    ('cjk_font', '中文字体', lambda f: f.get('cjk'), str),
    ('latin_font', '西文字体', lambda f: f.get('latin'), str),
    ('align', '对齐', lambda f: f.get('align'), str),
    ('line_spacing', '行距', lambda f: f.get('line'), lambda v: f'{v:g} 倍'),
    ('first_line_indent_chars', '首行缩进', indent, fmt_chars),
    ('space_before_lines', '段前', lambda f: spacing_lines(f, 'before'), fmt_lines),
    ('space_after_lines', '段后', lambda f: spacing_lines(f, 'after'), fmt_lines),
    ('space_before_pt', '段前', lambda f: spacing_pt(f, 'before'), fmt_pt),
    ('space_after_pt', '段后', lambda f: spacing_pt(f, 'after'), fmt_pt),
)


def check_role(rep, group, label, spec, items, defaults=None, keys=None):
    """一个角色的通用属性全查一遍。`spec` 里写了哪项就查哪项。"""
    spec = dict(defaults or {}, **(spec or {}))
    for key, name, get, fmt in COMMON:
        if keys is not None and key not in keys:
            continue
        if key not in spec:
            continue
        # 段前段后有 lines / pt 两套写法，配置用哪套就按哪套查，避免重复报
        if key.endswith('_lines') and key.replace('_lines', '_pt') in spec \
                and spec.get(key) is None:
            continue
        judge(rep, group, f'{label} · {name}' if label else name,
              spec[key], items, get, fmt)


def _page_already_fresh(f):
    """这一段前面是不是已经有东西把页翻过去了。

    分节符（next-page）和显式分页符本身就换页，紧随其后的一级标题**不该**再带
    pageBreakBefore。排版层按这条做，检查层也得按这条查，否则正确的输出会被
    判成不符合 —— 实测把一份自己生成的文档重排一遍就会踩到。
    """
    el = f.get('_el')
    if el is None:
        return False
    body = el.getparent()
    if body is None:
        return False
    kids = list(body)
    try:
        i = kids.index(el)
    except ValueError:
        return False
    for prev in reversed(kids[:i]):
        if prev.tag == qn('w:tbl'):
            return False
        if prev.tag != qn('w:p'):
            continue
        pPr = prev.find(qn('w:pPr'))
        if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
            return True
        if any(b.get(qn('w:type')) == 'page' for b in prev.iter(qn('w:br'))):
            return True
        if ''.join(x.text or '' for x in prev.iter(qn('w:t'))).strip():
            return False
    return False


def check_headings(rep, cfg, roles):
    maxl = int(cfg['heading'].get('max_level', 5))
    fonts = cfg['fonts']
    for lvl in range(1, maxl + 1):
        items = roles.get(('heading', lvl)) or []
        if not items:
            rep.na('标题', f'{lvl} 级标题')
            continue
        spec = dict(heading_spec(cfg, lvl))
        spec.setdefault('cjk_font', fonts['cjk'])
        spec.setdefault('latin_font', fonts['latin'])
        # 段前段后按「行」查：风格包用的是 space_*_lines，pt 只是它的兜底写法
        spec.pop('space_before_pt', None)
        spec.pop('space_after_pt', None)
        check_role(rep, '标题', f'{lvl} 级', spec, items)

        if spec.get('page_break_before'):
            # **前面已经有分节符 / 分页符的，不该再加分页。** 再加就凭空多一张
            # 白页 —— 排版层就是这么做的（reflow._starts_new_page_already），
            # 检查层不认这条就会把正确的输出判成不符合。
            got = [f for f in items
                   if not f.get('page_break') and not _page_already_fresh(f)]
            # 文档开头的一级标题不该分页，否则最前面凭空多一张白页
            first = items[0] is (roles['heading_any'] or [None])[0]
            allow = 1 if first else 0
            (rep.ok if len(got) <= allow else rep.bad)(
                '标题', f'{lvl} 级 · 另起一页', '是',
                f'{len(got)}/{len(items)} 段没分页',
                '文档首个标题不分页是对的' if got and len(got) <= allow else '')


def check_heading_numbering(rep, R, cfg, roles):
    """标题编号得是 1 / 1.1 / 1.1.1…，而且真的挂在段落上。"""
    levels = ((cfg['heading'].get('numbering') or {}).get('levels')) or []
    maxl = int(cfg['heading'].get('max_level', 5))
    for lvl in range(1, min(maxl, len(levels)) + 1):
        items = roles.get(('heading', lvl)) or []
        if not items:
            continue
        want = levels[lvl - 1].get('text')
        f = items[0]
        num_id = f.get('num_id')
        if not num_id:
            rep.bad('标题编号', f'{lvl} 级编号', want or '自动编号', '段落上没有编号')
            continue
        got = R.lvl_text(num_id, f.get('ilvl', lvl - 1))
        (rep.ok if got == want else rep.bad)(
            '标题编号', f'{lvl} 级编号', str(want), str(got) if got else '读不到')

    # 自动编号之外又手写了一遍编号，会显示成「1 1 概述」
    #
    # 「2026 年关键变量」不是手写编号，是年份。四位数后面直接跟「年/月/季度」
    # 的一律放过 —— 章节号不会长成那样，而误报会让人开始怀疑整张检查表。
    YEARish = re.compile(r'^\s*\d{4}\s*[年季月]')
    dup = [f for f in roles['heading_any']
           if f.get('num_id')
           and re.match(r'^\s*\d+(\.\d+)*[、.．\s]', f['text'])
           and not YEARish.match(f['text'])]
    (rep.ok if not dup else rep.bad)(
        '标题编号', '没有手写编号', '编号全部由样式自动生成',
        f'{len(dup)} 段正文里还留着手写编号',
        '会和自动编号叠成「1 1 概述」' if dup else '')

    tail = [f for f in roles['heading_any'] if re.search(r'[。，、；：,;]$', f['text'].strip())]
    (rep.ok if not tail else rep.bad)(
        '标题编号', '标题行末无标点', '无',
        f'{len(tail)} 段以标点结尾')


def check_body(rep, cfg, roles):
    spec = dict(cfg['body'])
    spec.setdefault('cjk_font', cfg['fonts']['cjk'])
    spec.setdefault('latin_font', cfg['fonts']['latin'])
    check_role(rep, '正文', '', spec, roles.get('body') or [])
    if roles.get('tabbed_row'):
        # 制表符行只查字面（字号字体行距），版面属性由制表位决定
        check_role(rep, '正文', '制表符行', spec, roles['tabbed_row'],
                   keys={'size_pt', 'cjk_font', 'latin_font', 'line_spacing'})


def check_lists(rep, R, cfg, roles):
    lst = cfg['list']
    # -- 无序列表符号 ---------------------------------------------------
    want_b = lst.get('bullet_levels') or []
    for i, w in enumerate(want_b):
        items = roles.get(('bullet', i + 1)) or []
        if not items:
            rep.na('无序列表', f'{i + 1} 级符号')
            continue
        f = items[0]
        got_txt = got_font = None
        if f.get('num_id'):
            a = R.abstract_for(f['num_id'])
            if a:
                m = re.search(rf'<w:lvl w:ilvl="{f.get("ilvl", i)}"[^>]*>(.*?)</w:lvl>', a, re.S)
                if m:
                    t = re.search(r'<w:lvlText w:val="(.*?)"\s*/>', m.group(1))
                    fo = re.search(r'w:ascii="([^"]+)"', m.group(1))
                    got_txt = t.group(1) if t else None
                    got_font = fo.group(1) if fo else None

        def show(ch, fo):
            return f'U+{ord(ch):04X} {fo}' if ch and len(ch) == 1 else f'{ch} {fo}'
        wt, wf = w.get('text'), w.get('latin_font')
        (rep.ok if (got_txt == wt and got_font == wf) else rep.bad)(
            '无序列表', f'{i + 1} 级符号', show(wt, wf), show(got_txt, got_font))

    used = sorted(k[1] for k in roles
                  if isinstance(k, tuple) and k[0] == 'bullet' and roles[k])
    if used:
        gap = [k for k in range(1, max(used) + 1) if k not in used]
        (rep.ok if not gap else rep.bad)(
            '无序列表', '层级连续', '用到的层级从 1 开始且不跳级',
            f'用到 {used}，缺 {gap}',
            '中间跳级说明原文的 ilvl 是编辑痕迹，不是真层级' if gap else '')

    # -- 列表段落格式 ---------------------------------------------------
    spec = {k: lst[k] for k in ('size_pt', 'line_spacing', 'first_line_indent_chars', 'align')
            if k in lst}
    spec.setdefault('cjk_font', cfg['fonts']['cjk'])
    if roles.get('bullet_any'):
        check_role(rep, '无序列表', '格式', spec, roles['bullet_any'])
    if roles.get('list_any'):
        check_role(rep, '有序列表', '格式', spec, roles['list_any'])

    # -- 有序列表编号 ---------------------------------------------------
    for i, w in enumerate(lst.get('levels') or []):
        items = roles.get(('list', i + 1)) or []
        if not items:
            rep.na('有序列表', f'{i + 1} 级编号')
            continue
        f = items[0]
        got = R.lvl_text(f['num_id'], f.get('ilvl', i)) if f.get('num_id') else None
        (rep.ok if got == w.get('text') else rep.bad)(
            '有序列表', f'{i + 1} 级编号', str(w.get('text')), str(got) if got else '读不到')

    # -- 句尾标点 -------------------------------------------------------
    bp = lst.get('bullet_end_punct')
    if bp and roles.get('bullet_any'):
        bad = [f for f in roles['bullet_any']
               if f['has_text'] and not f['text'].strip().endswith(bp)
               and not f['text'].strip().endswith(('：', '?', '？', '!', '！'))]
        (rep.ok if not bad else rep.bad)(
            '无序列表', '句尾标点', f'统一「{bp}」',
            f'{len(bad)}/{len(roles["bullet_any"])} 条不是')
    if roles.get('list_any'):
        # 有序列表分「当小标题用」和「当枚举用」，前者不留标点、后者句号 ——
        # 成品里区分不了，所以只查不该出现的那几个：逗号顿号分号结尾一定是错的。
        bad = [f for f in roles['list_any'] if re.search(r'[，、；,;]$', f['text'].strip())]
        (rep.ok if not bad else rep.bad)(
            '有序列表', '句尾标点', '句号或不留标点',
            f'{len(bad)} 条以逗号 / 顿号 / 分号结尾')


def check_tables_figures(rep, cfg, roles):
    tbl, fig = cfg['table'], cfg['figure']
    fonts = cfg['fonts']
    for key, group, label, spec in (
            ('table_header', '表格', '表头', tbl.get('header') or {}),
            ('table_text', '表格', '表格内容', tbl.get('text') or {}),
            ('table_caption', '表注', '表名', tbl.get('caption') or {}),
            ('figure_caption', '图注', '图名', fig.get('caption') or {}),
            ('figure', '图片', '图片段落', fig.get('paragraph') or {})):
        items = roles.get(key) or []
        if not items:
            rep.na(group, label)
            continue
        s = dict(spec)
        s.pop('enabled', None)
        if key in ('table_header', 'table_text'):
            # 单元格对齐是**列的属性**：Markdown 里 `---:` 就是要把数字列右对齐，
            # 作者是故意的。拿表格默认对齐去卡每个单元格，等于把「按列对齐」
            # 这个正当用法报成违规。
            s.pop('align', None)
        if key != 'figure':
            # 图片段落装的是图不是字，字号对它没有意义
            s.setdefault('size_pt', (tbl.get('text') or {}).get('size_pt'))
        if key != 'figure':
            s.setdefault('cjk_font', fonts['cjk'])
        check_role(rep, group, label, s, items)


def check_equations(rep, cfg, roles):
    """公式：居中靠制表位实现，所以段落本身是左对齐 —— 查的是编号形态和字号。"""
    items = roles.get('equation') or []
    if not items:
        rep.na('公式', '公式')
        return
    eq = cfg.get('formula') or {}
    check_role(rep, '公式', '公式', dict(eq, size_pt=eq.get('size_pt', cfg['body']['size_pt'])),
               items, keys={'size_pt', 'line_spacing', 'space_before_pt', 'space_after_pt'})
    if eq.get('numbered', True):
        pat = re.compile(r'[（(]\s*\d+[-–]\d+\s*[）)]\s*$')
        bad = [f for f in items if f['has_text'] and not pat.search(f['text'])]
        (rep.ok if not bad else rep.bad)(
            '公式', '编号', '（1-1）形式、行末右对齐',
            f'{len(bad)}/{len(items)} 条没有编号')
        # 编号靠右对齐制表位顶到版心右边，没有制表位就贴在公式后面了
        no_tab = [f for f in items if '\t' not in f['text']
                  and next(f['_el'].iter(qn('w:tab')), None) is None]
        (rep.ok if not no_tab else rep.bad)(
            '公式', '编号右对齐', '用右对齐制表位顶到版心右边',
            f'{len(no_tab)} 条没有制表位')


def check_widths(rep, cfg, doc):
    """表格和图片有没有压出版心。

    这条查的是**绝对宽度**，不是 `tblW=100%`。列宽写在 `w:gridCol` / `w:tcW` 里，
    是死的磅数：把一张 A3 上做的表原样粘到 A4，`tblW` 仍然写着 100%，表却已经
    压过右页边距了。图片同理，`a:ext cx` 是绝对 EMU。

    **必须按每个元素自己所在的节算版心。** 引擎会把宽表自动放到横排节里
    （`landscape_if_cols_over`），横排页的版心宽得多。拿第一节的宽度去卡所有表，
    等于把这个正当设计全报成违规。
    """
    TW, EMU_CM, EMU_IN = 1440.0, 360000, 914400
    body = doc.element.body
    sects = list(doc.sections)

    def width_of(i):
        s = sects[min(i, len(sects) - 1)]
        return (s.page_width.emu - s.left_margin.emu - s.right_margin.emu) / EMU_IN * TW

    # 节的切分点：带 sectPr 的段落之后就进入下一节
    si, limits = 0, []
    for el in body:
        limits.append((el, si))
        if el.tag == qn('w:p'):
            pPr = el.find(qn('w:pPr'))
            if pPr is not None and pPr.find(qn('w:sectPr')) is not None:
                si += 1
    sec_of = {id(el): i for el, i in limits}

    over, n = [], 0
    for el in body.iter(qn('w:tbl')):
        n += 1
        grid = el.find(qn('w:tblGrid'))
        if grid is None:
            continue
        total = sum(int(g.get(qn('w:w')) or 0) for g in grid.findall(qn('w:gridCol')))
        # 表格自己不在 sec_of 里时（嵌套表），退到它最近的顶层祖先
        anc = el
        while anc is not None and id(anc) not in sec_of:
            anc = anc.getparent()
        limit = width_of(sec_of.get(id(anc), 0))
        if total > limit + 20:          # 20 twips ≈ 0.035cm，留一点取整余量
            over.append(f'第 {n} 张宽 {total / TW * 2.54:.1f}cm（版心 {limit / TW * 2.54:.1f}cm）')
    if not n:
        rep.na('版心', '表格不超版心')
    else:
        (rep.ok if not over else rep.bad)(
            '版心', '表格不超版心', '不超过所在节的版心宽度',
            '、'.join(over[:3]) + ('…' if len(over) > 3 else ''))

    WPD = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
    wide, m = [], 0
    for el in body:
        limit_cm = width_of(sec_of.get(id(el), 0)) / TW * 2.54
        for ext in el.iter(WPD + 'extent'):
            m += 1
            cx = int(ext.get('cx') or 0)
            if cx > limit_cm * EMU_CM * 1.02:
                wide.append(f'第 {m} 张宽 {cx / EMU_CM:.1f}cm（版心 {limit_cm:.1f}cm）')
    if not m:
        rep.na('版心', '图片不超版心')
    else:
        (rep.ok if not wide else rep.bad)(
            '版心', '图片不超版心', '不超过所在节的版心宽度', '、'.join(wide[:3]))


def check_caption_format(rep, cfg, roles, flow):
    """题注的位置（表上图下）和编号形态（表 1-1）。"""
    # 第一章之前的题注（前言、对标说明这类）按全文序号编成「表 1」是**对的** ——
    # 那里没有章号可用，硬凑一个会和第 1 章的「表 1-1」撞号。所以分段判。
    first_ch = len(flow)
    for i, f in enumerate(roles.get('heading_any') or []):
        del i
        if f in (roles.get(('heading', 1)) or []):
            first_ch = flow.index(f['_el'])
            break

    for key, group, spec, kind in (('table_caption', '表注', cfg['table'].get('caption') or {}, '表'),
                                   ('figure_caption', '图注', cfg['figure'].get('caption') or {}, '图')):
        items = roles.get(key) or []
        if not items or not spec.get('enabled', True):
            rep.na(group, f'{kind}注编号')
            continue
        prefix = spec.get('prefix', kind)
        sep = re.escape(spec.get('sep', '-'))
        pat = re.compile(rf'^{re.escape(prefix)}\s*\d+{sep}\d+')
        front = re.compile(rf'^{re.escape(prefix)}\s*\d+')
        bad = [f for f in items if f['has_text'] and not (
            pat.match(f['text'].strip())
            or (flow.index(f['_el']) < first_ch and front.match(f['text'].strip())))]
        (rep.ok if not bad else rep.bad)(
            group, f'{kind}注编号', f'{prefix} 1{spec.get("sep", "-")}1 形式',
            f'{len(bad)}/{len(items)} 条不是这个形式')

    # 位置：表名在表格上方、图注在图片下方
    idx = {id(el): i for i, el in enumerate(flow)}
    tbl_spec = cfg['table'].get('caption') or {}
    if roles.get('table_caption') and tbl_spec.get('position') == 'above':
        body = list(next(iter([roles['table_caption'][0]['_el'].getparent()]), []))
        wrong = 0
        for f in roles['table_caption']:
            i = body.index(f['_el'])
            nxt = next((e for e in body[i + 1:]
                        if e.tag == qn('w:tbl')
                        or ''.join(t.text or '' for t in e.iter(qn('w:t'))).strip()), None)
            if nxt is None or nxt.tag != qn('w:tbl'):
                wrong += 1
        (rep.ok if not wrong else rep.bad)(
            '表注', '表名在表格上方', '紧接表格之前',
            f'{wrong}/{len(roles["table_caption"])} 条后面不是表格')
    del idx


def check_page(rep, cfg, doc):
    """纸张和页边距。"""
    pg = cfg.get('page') or {}
    if not doc.sections:
        return
    CM = 360000
    for name, attr, key in (('上边距', 'top_margin', 'margin_top_cm'),
                            ('下边距', 'bottom_margin', 'margin_bottom_cm'),
                            ('左边距', 'left_margin', 'margin_left_cm'),
                            ('右边距', 'right_margin', 'margin_right_cm')):
        want = pg.get(key)
        if want is None:
            continue
        bad = []
        for i, s in enumerate(doc.sections):
            v = getattr(s, attr)
            # 横排页是有意为之的，左右边距会互换，不算违规
            landscape = s.page_width > s.page_height
            if landscape and key in ('margin_left_cm', 'margin_right_cm'):
                continue
            if v is None or abs(v.emu / CM - want) > 0.05:
                bad.append(f'第 {i + 1} 节 {v.emu / CM:.2f}cm' if v else f'第 {i + 1} 节未设')
        (rep.ok if not bad else rep.bad)('页面', name, f'{want:g}cm',
                                         '、'.join(bad[:3]) + ('…' if len(bad) > 3 else ''))
    w, h = pg.get('width_cm'), pg.get('height_cm')
    if w and h:
        bad = [i + 1 for i, s in enumerate(doc.sections)
               if abs(min(s.page_width.emu, s.page_height.emu) / CM - w) > 0.05
               or abs(max(s.page_width.emu, s.page_height.emu) / CM - h) > 0.05]
        (rep.ok if not bad else rep.bad)('页面', '纸张', f'{w:g}×{h:g}cm',
                                         f'第 {bad} 节不是')


def check_cover(rep, cfg, roles, flow):
    cov = cfg.get('cover') or {}
    if not cov.get('enabled', True):
        rep.na('封面', '封面')
        return
    if not roles.get('cover_title') and not roles.get('cover_meta'):
        rep.na('封面', '封面', '这份文档没有封面')
        return
    fonts = cfg['fonts']
    for key, label, spec in (('cover_title', '标题', cov.get('title') or {}),
                             ('cover_subtitle', '副标题', cov.get('subtitle') or {}),
                             ('cover_meta', '单位与日期', cov.get('meta') or {})):
        items = roles.get(key) or []
        if not items:
            rep.na('封面', label)
            continue
        s = dict(spec)
        s.setdefault('cjk_font', fonts['cjk'])
        check_role(rep, '封面', label, s, items)

    # 标题上方空几行
    want_blank = cov.get('top_blank_lines')
    titles = roles.get('cover_title') or []
    if want_blank is not None and titles:
        first = titles[0]['_el']
        n = 0
        for el in flow:
            if el is first:
                break
            txt = ''.join(t.text or '' for t in el.iter(qn('w:t'))).strip()
            n = n + 1 if not txt else 0
        # 用 framePr 把标题定在版心某处时，空行数就不再有意义
        framed = first.find(qn('w:pPr')) is not None and \
            first.find(qn('w:pPr')).find(qn('w:framePr')) is not None
        if framed:
            rep.ok('封面', '标题上方空行', f'{want_blank} 行', note='标题用框定位，不靠空行')
        else:
            (rep.ok if n >= want_blank else rep.bad)(
                '封面', '标题上方空行', f'{want_blank} 行', f'{n} 行')

    # 日期形态
    metas = roles.get('cover_meta') or []
    # 「日期行」不能只认带「年」的：写成 2026.7 的恰恰是要报出来的那种，
    # 按「年」筛会把它当成单位名放过去 —— 检查漏掉的正好是它该抓的。
    dates = [f for f in metas
             if re.match(r'^[\d\s年月日./\-]{4,}$', f['text'].strip())
             and re.search(r'\d{4}', f['text'])]
    if dates:
        good = re.compile(r'^\s*\d{4}\s*年\s*\d{1,2}\s*月(\s*\d{1,2}\s*日)?\s*$')
        bad = [f for f in dates if not good.match(f['text'])]
        (rep.ok if not bad else rep.bad)(
            '封面', '日期格式', '2026年7月1日 / 2026年7月',
            '、'.join(f['text'].strip()[:16] for f in bad[:2]))


def check_toc(rep, cfg, doc, roles):
    toc = cfg.get('toc') or {}
    has_toc_field = has_field(doc.element.body, 'TOC')
    if not toc.get('enabled', True):
        rep.na('目录', '目录')
        return
    if not has_toc_field and not roles.get('toc_title'):
        rep.na('目录', '目录', '这份文档没有目录')
        return
    (rep.ok if has_toc_field else rep.bad)(
        '目录', '自动目录域', 'TOC 域（可 F9 更新）', '只有静态文字，页码不会更新')
    fonts = cfg['fonts']
    for key, label, spec in (('toc_title', '「目录」标题', toc.get('title_style') or {}),
                             ('toc_entry', '目录条目', toc.get('entry_style') or {})):
        items = roles.get(key) or []
        if not items:
            rep.na('目录', label)
            continue
        s = dict(spec)
        s.setdefault('cjk_font', fonts['cjk'])
        s.pop('space_after_pt', None) if key == 'toc_title' else None
        check_role(rep, '目录', label, s, items)


def check_page_numbers(rep, cfg, doc, path):
    pn = cfg.get('page_number') or {}
    if not pn.get('enabled', True):
        return
    secs = list(doc.sections)
    fmts = []
    for s in secs:
        pg = s._sectPr.find(qn('w:pgNumType'))
        has = any('PAGE' in (t.text or '')
                  for p in s.footer.paragraphs for t in p._p.iter(qn('w:instrText')))
        fmts.append((pg.get(qn('w:fmt')) if pg is not None else None,
                     pg.get(qn('w:start')) if pg is not None else None, has))
    has_toc = has_field(doc.element.body, 'TOC')
    front = pn.get('front_matter_format')
    if front and has_toc:
        roman = [i for i, (f, _s, _h) in enumerate(fmts) if f == front]
        (rep.ok if roman else rep.bad)(
            '页码', '目录用罗马数字', f'有一节 fmt={front}',
            '没有任何一节是罗马数字' if not roman else f'第 {roman[0] + 1} 节')
    elif front:
        rep.na('页码', '目录用罗马数字', '这份文档没有目录')
    dec = [i for i, (f, s, _h) in enumerate(fmts) if f == 'decimal' and s == '1']
    (rep.ok if dec else rep.bad)('页码', '正文从 1 重新起',
                                 '有一节 fmt=decimal 且 start=1',
                                 f'第 {dec[0] + 1} 节' if dec else '没有')
    if not pn.get('cover_numbered', True):
        if not has_toc and len(secs) == 1:
            rep.na('页码', '封面不编号', '这份文档没有封面')
        else:
            first_blank = (not fmts[0][2]) or secs[0].different_first_page_header_footer
            (rep.ok if first_blank else rep.bad)('页码', '封面不编号',
                                                 '第一节无页码或首页不同',
                                                 '第一页会显示页码' if not first_blank else '')
    settings = zipfile.ZipFile(path).read('word/settings.xml').decode('utf-8')
    odd_even = 'evenAndOddHeaders' in settings
    (rep.bad if odd_even else rep.ok)(
        '页码', '奇偶页页脚一致', '未开启 evenAndOddHeaders',
        '已开启，偶数页会没有页码' if odd_even else '未开启')


def check_theme_fonts(rep, cfg, doc, path):
    """还有没有样式挂着主题字体属性。

    **这是本项目最贵的一次翻车。** Word 内置 Heading 样式自带
    `eastAsiaTheme="majorEastAsia"`，它比同一个 rFonts 上写死的 `eastAsia="黑体"`
    优先级高；而主题的东亚字体是空的，于是回落到 settings.xml 里 themeFontLang
    的语言 —— python-docx 模板写的是 ja-JP，整篇中文标题用 MS Gothic 渲染，
    「视」「设」出来是日文字形。

    当时三道关一起没拦住：符合性检查只读 `w:eastAsia`（和生成器同一个盲点）、
    LibreOffice 只认写死的字体名所以 PDF 看着正常、单元测试没有一条覆盖它。
    用户在 Word 里一眼看出来。这条检查就是补那个洞。
    """
    W = qn
    bad = []
    for st in doc.styles.element.findall(W('w:style')):
        for rf in st.iter(W('w:rFonts')):
            th = [k.split('}')[-1] for k in rf.attrib
                  if k.split('}')[-1] in ('asciiTheme', 'eastAsiaTheme',
                                          'hAnsiTheme', 'cstheme')]
            if th:
                bad.append(st.get(W('w:styleId')))
                break
    if bad:
        rep.bad('字体', '样式不挂主题字体', '一个都没有',
                f'{len(bad)} 个样式还挂着（{"、".join(bad[:4])}…）',
                '主题属性优先于写死的字体名，会盖掉中文字体')
    else:
        rep.ok('字体', '样式不挂主题字体', '一个都没有')

    lang = ''
    try:
        import zipfile
        from lxml import etree
        with zipfile.ZipFile(path) as z:
            root = etree.fromstring(z.read('word/settings.xml'))
        el = root.find(W('w:themeFontLang'))
        lang = (el.get(W('w:eastAsia')) or '') if el is not None else ''
    except Exception:
        pass
    if lang in ('', 'zh-CN', 'zh-TW'):
        rep.ok('字体', '主题回落语言', 'zh-CN 或未设', lang or '未设')
    else:
        rep.bad('字体', '主题回落语言', 'zh-CN', lang,
                '主题东亚字体为空时按这个语言回落；ja-JP 会得到 MS Gothic')


def check_header(rep, cfg, doc):
    hdr = cfg.get('header') or {}
    texts = [p for s in doc.sections for p in s.header.paragraphs if p.text.strip()]
    if not texts:
        rep.ok('页眉', '页眉', '不新增页眉', '无页眉')
        return
    want = hdr.get('size_pt', 9)
    bad_sz, bad_jc, bad_bd = [], [], []
    for p in texts:
        sizes = [r.font.size.pt for r in p.runs if r.font.size]
        if not sizes or not all(abs(s - want) < EPS for s in sizes):
            bad_sz.append(sizes or '未设置')
        pPr = p._p.find(qn('w:pPr'))
        jc = pPr.find(qn('w:jc')) if pPr is not None else None
        if hdr.get('align') and (jc is None or jc.get(qn('w:val')) != hdr['align']):
            bad_jc.append(jc.get(qn('w:val')) if jc is not None else '未设置')
        if pPr is None or pPr.find(qn('w:pBdr')) is None:
            bad_bd.append(1)
    (rep.ok if not bad_sz else rep.bad)('页眉', '字号', f'{want:g}pt',
                                        f'{len(bad_sz)}/{len(texts)} 段不是')
    if hdr.get('align'):
        (rep.ok if not bad_jc else rep.bad)('页眉', '对齐', hdr['align'],
                                            f'{len(bad_jc)}/{len(texts)} 段不是')
    if hdr.get('bottom_border', True):
        (rep.ok if not bad_bd else rep.bad)('页眉', '下框线', '有',
                                            f'{len(bad_bd)}/{len(texts)} 段没有')


def check_captions_present(rep, cfg, doc):
    # 简历这类风格包会主动关掉题注（简历里没有「表 1-1」），那就不是缺陷
    fig_on = (cfg['figure'].get('caption') or {}).get('enabled', True)
    tbl_on = (cfg['table'].get('caption') or {}).get('enabled', True)
    if not fig_on and not tbl_on:
        rep.na('图表题注', '题注', '这套风格包关掉了题注')
        return
    top = list(doc.element.body)

    def has_img(e):
        return any(next(e.iter(qn(tg)), None) is not None
                   for tg in ('w:drawing', 'w:pict', 'w:object'))

    def text(e):
        return ''.join(x.text or '' for x in e.iter(qn('w:t'))).strip()

    def sid(e):
        pPr = e.find(qn('w:pPr'))
        s = pPr.find(qn('w:pStyle')) if pPr is not None else None
        return s.get(qn('w:val')) if s is not None else None

    figs = miss = unnamed = 0
    for i, el in enumerate(top):
        if el.tag != qn('w:p') or not has_img(el):
            continue
        figs += 1
        nxt = next((k for k in top[i + 1:]
                    if k.tag == qn('w:tbl') or text(k) or has_img(k)), None)
        if nxt is None or sid(nxt) != 'AFFigureCaption':
            miss += 1
        elif not re.sub(r'^图\s*[\d\-]+\s*', '', text(nxt)):
            unnamed += 1
    if figs and fig_on:
        (rep.ok if not miss else rep.bad)('图表题注', '每张图都有图注',
                                          f'{figs} 张图全有', f'{miss} 张缺图注')
        (rep.ok if not unnamed else rep.todo)('图表题注', '图注都有名字',
                                              '都有', f'{unnamed} 条只有编号没有名字',
                                              '用 --list-captions / --captions 补'
                                              if unnamed else '')
    tbls = len(doc.tables)
    tcaps = [p.text.strip() for p in doc.paragraphs
             if p.style.name == 'AF Table Caption' and p.text.strip()]
    caps = len(tcaps)
    if tbls and tbl_on:
        (rep.ok if caps >= tbls else rep.bad)('图表题注', '每张表都有表名',
                                              f'{tbls} 张表全有', f'只有 {caps} 条表注')
        # 图注查了「有没有名字」，表名以前只查了「有没有」—— 于是 28 条
        # 「表 1-1」这样光秃秃的编号一路报全绿，用户打开才看见。
        bare = sum(1 for c in tcaps if not re.sub(r'^表\s*[\d\-–]+\s*', '', c))
        (rep.ok if not bare else rep.todo)(
            '图表题注', '表名都有名字', '都有',
            f'{bare} 条只有编号没有名字',
            '用 --list-captions / --captions 补' if bare else '')


# --------------------------------------------------------------------------
# 相对默认规范的临时改动
# --------------------------------------------------------------------------

def diff_from_default(styles_dir, style_name, cfg):
    """列出本次配置相对**风格包默认规范**改了哪些项，逐叶子列，不整块打印。

    `--set` / `--config` 既改了排版，也改了「期望值」。拿改过的配置当基准去查，
    等于自己给自己打分 —— 怎么改都是 100 分。所以基准必须是风格包本身，
    临时改动单独列出来，让人一眼看到「这次哪里偏离了默认」。

    **必须在配置刚解析完时调用**：引擎跑起来之后会往配置里补字体之类的派生字段，
    那时再比会混进一堆不是用户改的噪音。"""
    base = resolve_config(styles_dir, style_name)
    out = []

    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(set(a) | set(b)):
                if k.startswith('_'):
                    continue
                walk(a.get(k), b.get(k), f'{path}.{k}' if path else k)
        elif isinstance(a, list) and isinstance(b, list):
            for i in range(max(len(a), len(b))):
                x = a[i] if i < len(a) else None
                y = b[i] if i < len(b) else None
                walk(x, y, f'{path}[{i + 1}]')
        elif a != b:
            out.append((path, a, b))

    walk(base, cfg, '')
    return out


def format_overrides(overrides, style_name, limit=15):
    """把差异列表排成人能读的几行。"""
    lines = [f'本次临时改了 {len(overrides)} 项默认规范（--set / --config）：']
    for k, base, now in overrides[:limit]:
        def short(v):
            s = repr(v)
            return s if len(s) <= 46 else s[:43] + '…'
        lines.append(f'  ~ {k}：默认 {short(base)} → 本次 {short(now)}')
    if len(overrides) > limit:
        lines.append(f'  ……还有 {len(overrides) - limit} 项')
    lines.append('  下面的符合性检查以**本次配置**为准。要按默认规范查：'
                 f'python3 scripts/conformance.py <文件> --style {style_name}')
    return lines


# --------------------------------------------------------------------------
# 入口
# --------------------------------------------------------------------------

def build_report(path, cfg):
    doc, R, roles, flow = collect(path)
    rep = Report()
    check_page(rep, cfg, doc)
    check_headings(rep, cfg, roles)
    check_heading_numbering(rep, R, cfg, roles)
    check_body(rep, cfg, roles)
    check_lists(rep, R, cfg, roles)
    check_tables_figures(rep, cfg, roles)
    check_equations(rep, cfg, roles)
    check_widths(rep, cfg, doc)
    check_caption_format(rep, cfg, roles, flow)
    check_captions_present(rep, cfg, doc)
    check_cover(rep, cfg, roles, flow)
    check_toc(rep, cfg, doc, roles)
    check_page_numbers(rep, cfg, doc, path)
    check_header(rep, cfg, doc)
    check_theme_fonts(rep, cfg, doc, path)
    return rep


def summarize(path, cfg, stream=None, overrides=None, style_name=None):
    """给 build / reflow 收尾时调用：只报不符合的和待办的，一行一条。

    传了 overrides 时，额外列出本次相对默认规范的临时改动（由调用方在配置
    刚解析完时用 diff_from_default 算好）。"""
    out = stream or sys.stderr
    if overrides:
        print('', file=out)
        for line in format_overrides(overrides, style_name or ''):
            print(line, file=out)
    try:
        rep = build_report(path, cfg)
    except Exception as e:                                  # noqa: BLE001
        print(f'\n（规范符合性检查跳过：{e}）', file=out)
        return 0, 0
    bad = [r for r in rep.rows if r[4] == BAD]
    todo = [r for r in rep.rows if r[4] == TODO]
    na = sum(1 for r in rep.rows if r[4] == NA)
    total = len(rep.rows) - na
    if not bad and not todo:
        print(f'\n规范符合性：{total}/{total} 条全部符合。', file=out)
        return 0, 0
    head = f'\n规范符合性：{total - len(bad) - len(todo)}/{total} 条符合'
    if bad:
        head += f'，{len(bad)} 条不符合'
    if todo:
        head += f'，{len(todo)} 条待办'
    print(head, file=out)
    for g, item, want, got, status, _note in bad + todo:
        mark = '✗' if status == BAD else '·'
        print(f'  {mark} {g} · {item}：期望 {want}，实际 {got}', file=out)
    print(f'  详细报告：python3 scripts/conformance.py <文件> '
          f'--style {style_name or "<风格包>"}', file=out)
    return len(bad), len(todo)


def run(path, cfg, only_bad=False):
    rep = build_report(path, cfg)
    n_bad = rep.show(only_bad=only_bad)
    total = len(rep.rows)
    n_todo = sum(1 for r in rep.rows if r[4] == TODO)
    n_na = sum(1 for r in rep.rows if r[4] == NA)
    print(f'\n{total - n_bad - n_todo - n_na}/{total - n_na} 条符合规范', end='')
    if n_bad:
        print(f'，{n_bad} 条不符合', end='')
    if n_todo:
        print(f'，{n_todo} 条待办', end='')
    if n_na:
        print(f'（另有 {n_na} 条本文档不适用）', end='')
    print()
    return n_bad


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('docx')
    ap.add_argument('--style', default='company')
    ap.add_argument('--config', action='append', default=[])
    ap.add_argument('--set', action='append', default=[], dest='sets', metavar='PATH=JSON')
    ap.add_argument('--only-bad', action='store_true', help='只列不符合的项')
    args = ap.parse_args()
    cfg = resolve_config(STYLES_DIR, args.style, args.config, args.sets)
    sys.exit(1 if run(args.docx, cfg, args.only_bad) else 0)


if __name__ == '__main__':
    main()
