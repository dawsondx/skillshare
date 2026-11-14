# -*- coding: utf-8 -*-
"""Builds the document's style definitions from a config.

Everything the renderer emits is bound to a named style. Nothing is formatted
paragraph-by-paragraph if a style can carry it instead. Three reasons:

  1. The user can restyle the whole document from Word's Styles pane afterwards.
  2. "Clear Formatting" doesn't destroy the layout.
  3. reflow.py can restyle an EXISTING document by running this exact same
     function over it and rebinding paragraphs -- the generation path and the
     reflow path therefore cannot drift apart.
"""

from docx.shared import Pt
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from .ooxml import (deep_merge, style_run_fonts, set_style_spacing, set_style_indent,
                    set_keep_with_next, set_outline_level, hex_to_rgbcolor,
                    set_paragraph_border_bottom, get_or_add_ordered, PPR_ORDER,
                    JC_MAP, cm2twips, content_width_cm,
                    clear_theme_fonts, set_theme_font_lang)
from .numbering import NumberingFactory, apply_numpr

# Style ids we own. Keeping them in one place lets check.py and reflow.py
# refer to the same names.
S_BODY = 'AF Body'
S_LIST = ['AF List 1', 'AF List 2', 'AF List 3']
S_BULLET = ['AF Bullet 1', 'AF Bullet 2', 'AF Bullet 3']
S_TABLE_CAPTION = 'AF Table Caption'
S_FIGURE_CAPTION = 'AF Figure Caption'
S_TABLE_TEXT = 'AF Table Text'
S_TABLE_HEADER = 'AF Table Header'
S_COVER_TITLE = 'AF Cover Title'
S_COVER_SUBTITLE = 'AF Cover Subtitle'
S_COVER_META = 'AF Cover Meta'
S_TOC_TITLE = 'AF TOC Title'
S_DOC_TITLE = 'AF Doc Title'
S_FIGURE = 'AF Figure'
S_CODE = 'AF Code'
S_QUOTE = 'AF Quote'
S_EQUATION = 'AF Equation'


def _get_or_add(doc, name, base='Normal', kind=WD_STYLE_TYPE.PARAGRAPH):
    try:
        return doc.styles[name]
    except KeyError:
        st = doc.styles.add_style(name, kind)
        if base:
            try:
                st.base_style = doc.styles[base]
            except KeyError:
                pass
        return st


def _set_jc(style, align):
    if not align:
        return
    pPr = style.element.get_or_add_pPr()
    pPr.get_or_add_jc().set(qn('w:val'), JC_MAP.get(align, 'both'))


def _set_page_break_before(style, value):
    pPr = style.element.get_or_add_pPr()
    old = pPr.find(qn('w:pageBreakBefore'))
    if old is not None:
        pPr.remove(old)
    if value:
        pPr.get_or_add_pageBreakBefore()


def _apply_block(style, spec, cfg, default_cjk=None, default_latin=None):
    """Apply one config block (size_pt / bold / align / spacing / indent /
    fonts / color) to a style."""
    fonts = cfg['fonts']
    cjk = spec.get('cjk_font') or default_cjk or fonts['cjk']
    latin = spec.get('latin_font') or default_latin or fonts['latin']
    if spec.get('size_pt'):
        style.font.size = Pt(spec['size_pt'])
    if spec.get('bold') is not None:
        style.font.bold = bool(spec['bold'])
    # Always explicit: Word's stock Heading 4 is italic and its Heading 1-3 are
    # blue. Leaving these unset means the built-in look bleeds through.
    style.font.italic = bool(spec.get('italic', False))
    style.font.color.rgb = hex_to_rgbcolor(spec.get('color', '000000'))
    style.font.name = latin
    style_run_fonts(style, cjk, latin)

    _set_jc(style, spec.get('align'))

    rule = spec.get('line_spacing_rule', 'multiple')
    kw = {}
    if spec.get('line_spacing') is not None:
        kw['line_spacing'] = spec['line_spacing']
        kw['line_rule'] = {'multiple': 'auto', 'exact': 'exact',
                           'atLeast': 'atLeast'}.get(rule, 'auto')
    # before/after in points and in lines are mutually exclusive in practice;
    # *Lines wins when present because CJK standards are specified in lines.
    if spec.get('space_before_lines') is not None:
        kw['before_lines'] = spec['space_before_lines']
        kw['before_pt'] = 0
    elif spec.get('space_before_pt') is not None:
        kw['before_pt'] = spec['space_before_pt']
    if spec.get('space_after_lines') is not None:
        kw['after_lines'] = spec['space_after_lines']
        kw['after_pt'] = 0
    elif spec.get('space_after_pt') is not None:
        kw['after_pt'] = spec['space_after_pt']
    if kw:
        set_style_spacing(style, **kw)

    if any(spec.get(k) is not None for k in
           ('first_line_indent_chars', 'left_indent_chars', 'hanging_indent_chars')):
        set_style_indent(style,
                         first_line_chars=spec.get('first_line_indent_chars'),
                         left_chars=spec.get('left_indent_chars'),
                         hanging_chars=spec.get('hanging_indent_chars'))
    if spec.get('keep_with_next') is not None:
        set_keep_with_next(style, spec['keep_with_next'])
    if spec.get('bottom_border'):
        # Section rules under headings -- common in resumes and English reports.
        set_paragraph_border_bottom(style, sz=int(spec.get('bottom_border_sz', 6)),
                                    color=spec.get('bottom_border_color'))
    return style


def validate_numbering(cfg):
    """Catch numbering schemes that OOXML cannot actually express.

    In a Word multilevel list, %N in a level's lvlText is rendered using the
    numFmt of level N-1 -- a level cannot ask for a different representation of
    an ancestor's counter. So a document whose level 1 reads 一、二、三、 but
    whose level 2 reads 1.1 is not one list: the "1" in "1.1" is the chapter
    counter, and with numFmt=chineseCounting on level 1 it comes out as 一.1.

    This is common in real Chinese documents because the author typed both
    schemes by hand and never had to reconcile them. Flag it loudly instead of
    shipping a document that renders 一.1."""
    warnings = []
    num = (cfg.get('heading') or {}).get('numbering') or {}
    if not num.get('enabled'):
        return warnings
    levels = num.get('levels') or []
    for i, lvl in enumerate(levels):
        fmt = (lvl or {}).get('fmt', 'decimal')
        if fmt == 'decimal':
            continue
        for j in range(i + 1, len(levels)):
            if f'%{i + 1}' in ((levels[j] or {}).get('text') or ''):
                warnings.append(
                    f'heading level {i + 1} uses numFmt={fmt!r} but level {j + 1} '
                    f'references it as %{i + 1} in {levels[j]["text"]!r}. Word renders '
                    f'%{i + 1} with level {i + 1}\'s own format, so this will come out '
                    f'like "一.1", not "1.1". Fix by setting level {i + 1} to '
                    f'fmt="decimal" (e.g. text "第%1章"), or by removing %{i + 1} from '
                    f'the deeper templates.')
                break
    return warnings


def heading_spec(cfg, level):
    """Merge heading.default with heading.levels[level-1]."""
    h = cfg['heading']
    spec = dict(h.get('default') or {})
    levels = h.get('levels') or []
    if level - 1 < len(levels) and levels[level - 1]:
        spec = deep_merge(spec, levels[level - 1])
    return spec




def _strip_all_theme_fonts(doc):
    """把整张样式表里的主题字体属性统统摘掉。

    只处理自己用到的那几个样式不够：`Heading1Char`、`Title`、`MediumList2`
    这些内置样式也带着 `eastAsiaTheme`，一旦有 run 挂了 `rStyle` 引用它们，
    主题又回来了。这些样式我们从不主动使用，但原文档里可能有，重排是「继承」
    过来的 —— 摘掉不影响任何显式设定，只是断掉那条回落到日文字体的路。

    返回摘掉的样式数。
    """
    n = 0
    for st in doc.styles.element.findall(qn('w:style')):
        for rf in st.iter(qn('w:rFonts')):
            before = len(rf.attrib)
            clear_theme_fonts(rf)
            if len(rf.attrib) != before:
                n += 1
    return n


def _fix_doc_defaults(doc, cjk, latin):
    """docDefaults 里的 rFonts 也要摘掉主题属性、写死字体。

    它是整条继承链的根。根上留着 `eastAsiaTheme="minorEastAsia"`，凡是没被
    下游样式显式覆盖的地方就全按主题走，而主题的东亚字体是空的。
    """
    root = doc.styles.element
    dd = root.find(qn('w:docDefaults'))
    if dd is None:
        return
    rd = dd.find(qn('w:rPrDefault'))
    if rd is None:
        return
    rpr = rd.find(qn('w:rPr'))
    if rpr is None:
        return
    rf = rpr.find(qn('w:rFonts'))
    if rf is None:
        rf = OxmlElement('w:rFonts')
        rpr.insert(0, rf)
    clear_theme_fonts(rf)
    rf.set(qn('w:ascii'), latin)
    rf.set(qn('w:hAnsi'), latin)
    rf.set(qn('w:cs'), latin)
    rf.set(qn('w:eastAsia'), cjk)
    rf.set(qn('w:hint'), 'eastAsia')


def setup_styles(doc, cfg):
    """Define every style the engine uses. Returns a dict of numbering ids the
    renderer needs."""
    fonts = cfg['fonts']
    cjk, latin = fonts['cjk'], fonts['latin']
    body = cfg['body']
    max_level = int(cfg['heading'].get('max_level', 5))

    # docDefaults 和主题的东亚语言：**两道保险，都得上。**
    # docDefaults 的 rFonts 也带 eastAsiaTheme，任何一处漏掉清主题属性，
    # 回落语言就决定了中文用什么字体 —— python-docx 的模板写的是 ja-JP。
    _fix_doc_defaults(doc, cjk, latin)
    set_theme_font_lang(doc, 'zh-CN')
    _strip_all_theme_fonts(doc)

    # ---- Normal: the root everything inherits from ----
    normal = doc.styles['Normal']
    normal.font.size = Pt(body['size_pt'])
    normal.font.name = latin
    style_run_fonts(normal, cjk, latin)
    normal.font.color.rgb = hex_to_rgbcolor('000000')
    set_style_spacing(normal, before_pt=0, after_pt=0)
    # Word's default template auto-spaces CJK/latin boundaries and applies
    # "snap to grid"; both fight explicit line spacing. Turn them off globally
    # here and let the config decide.
    pPr = normal.element.get_or_add_pPr()
    typo = cfg.get('typography') or {}
    for tag, want in (('autoSpaceDE', typo.get('auto_space_latin', True)),
                      ('autoSpaceDN', typo.get('auto_space_numbers', True))):
        get_or_add_ordered(pPr, tag, PPR_ORDER).set(qn('w:val'), '1' if want else '0')
    if not typo.get('snap_to_grid', False):
        get_or_add_ordered(pPr, 'snapToGrid', PPR_ORDER).set(qn('w:val'), '0')

    numfac = NumberingFactory(doc)
    ids = {'numfac': numfac}

    # ---- Body ----
    st_body = _get_or_add(doc, S_BODY)
    _apply_block(st_body, body, cfg)

    # ---- Headings ----
    hnum = cfg['heading'].get('numbering') or {}
    heading_num_id = None
    if hnum.get('enabled'):
        specs = hnum.get('levels') or []
    # 编号的**粗细必须显式声明**，不能留空。
    # Word 在编号定义没说粗细时，用**段落标记**（那个回车符）的格式来渲染号码。
    # 标题编号跟着**该级标题**的粗细走，否则会出现「1.1.1 加粗、编号不加粗」。
        for i, s in enumerate(specs):
            s.setdefault('cjk_font', cjk)
            s.setdefault('latin_font', latin)
            s.setdefault('bold', bool(heading_spec(cfg, i + 1).get('bold')))
        aid = numfac.abstract_from_levels(specs[:max_level], body['size_pt'])
        heading_num_id = numfac.instance(aid)
    ids['heading_num_id'] = heading_num_id

    for lvl in range(1, max_level + 1):
        name = f'Heading {lvl}'
        st = _get_or_add(doc, name, base=None)
        spec = heading_spec(cfg, lvl)
        _apply_block(st, spec, cfg)
        _set_page_break_before(st, False)   # renderer decides per-paragraph
        set_outline_level(st, lvl - 1)
        # Word's stock Heading styles carry w:link to a character style and a
        # blue theme colour; _apply_block already pinned colour, and binding
        # numbering at STYLE level (not per paragraph) is what Word itself does
        # when a user links a multilevel list to heading styles -- so headings
        # typed later by the user keep auto-numbering for free.
        if heading_num_id is not None and spec.get('numbered', True):
            apply_numpr(st, heading_num_id, lvl - 1)

    # ---- Lists ----
    lst = cfg['list']
    list_specs = lst.get('levels') or []
    # 编号的**粗细必须显式声明**，不能留空。
    # Word 在编号定义没说粗细时，用**段落标记**（那个回车符）的格式来渲染号码。
    # 重排别人的文档时，段落标记上常常挂着原作者的 <w:b/> —— 于是正文不粗、
    # 编号是粗的：「**（1）**假设当前现状底图…」。空着不等于「不加粗」。
    for s in list_specs:
        s.setdefault('cjk_font', cjk)
        s.setdefault('latin_font', latin)
        s.setdefault('bold', bool(lst.get('bold', False)))
    ids['list_abstract_id'] = (numfac.abstract_from_levels(list_specs, body['size_pt'])
                               if list_specs else None)
    shared = {k: v for k, v in lst.items()
              if k not in ('levels', 'bullet_levels', 'level_styles', 'bullet_style')}
    for i, name in enumerate(S_LIST[:max(1, len(list_specs))]):
        st = _get_or_add(doc, name)
        spec = deep_merge(shared,
                          (lst.get('level_styles') or [{}, {}, {}])[i]
                          if i < len(lst.get('level_styles') or []) else {})
        _apply_block(st, spec, cfg)

    # 无序列表是独立的一套：中文规范里圆点列表和 （1）/1）/① 编号列表
    # 是两种东西，缩进和悬挂方式都不一样，不能共用一个 abstractNum。
    bullet_specs = lst.get('bullet_levels') or []
    for s in bullet_specs:
        s.setdefault('cjk_font', cjk)
        s.setdefault('latin_font', latin)
        s.setdefault('bold', bool(lst.get('bold', False)))
    ids['bullet_abstract_id'] = (numfac.abstract_from_levels(bullet_specs, body['size_pt'])
                                 if bullet_specs else None)
    for i, name in enumerate(S_BULLET[:max(1, len(bullet_specs))]):
        st = _get_or_add(doc, name)
        _apply_block(st, deep_merge(shared, lst.get('bullet_style') or {}), cfg)

    # ---- 图片所在段落 ----
    # 图片是"一个占满整行的字符"，它的居中与留白由所在段落决定，不是图片本身
    # 的属性。给它一个独立样式，生成和重排两条路径就能共用同一套规则。
    fig = cfg['figure']
    st = _get_or_add(doc, S_FIGURE)
    _apply_block(st, deep_merge({'align': 'center', 'first_line_indent_chars': 0,
                                 'left_indent_chars': 0, 'line_spacing': 1.0,
                                 'space_before_pt': fig.get('space_before_pt', 6),
                                 'space_after_pt': fig.get('space_after_pt', 0),
                                 'keep_with_next': True},
                                fig.get('paragraph') or {}), cfg)
    set_style_indent(st, first_line_chars=0, left_chars=0)

    # 公式行左对齐、无缩进、靠制表位把公式顶到居中、编号顶到右边 —— 这些属性
    # 和正文正好相反。以前它套正文样式再打直接格式，结果检查分不清「这是公式」
    # 还是「这段正文排歪了」。给它独立样式，两条路径和检查就有共同语言。
    eq = cfg.get('formula') or {}
    st = _get_or_add(doc, S_EQUATION)
    _apply_block(st, deep_merge(
        {'align': 'left', 'first_line_indent_chars': 0, 'left_indent_chars': 0,
         'line_spacing': cfg['body'].get('line_spacing', 1.5),
         'size_pt': eq.get('size_pt', cfg['body']['size_pt']),
         'space_before_pt': eq.get('space_before_pt', 6),
         'space_after_pt': eq.get('space_after_pt', 6)},
        {k: v for k, v in eq.items()
         if k in ('align', 'line_spacing', 'size_pt',
                  'space_before_pt', 'space_after_pt')}), cfg)
    set_style_indent(st, first_line_chars=0, left_chars=0)

    # ---- Captions ----
    for name, key in ((S_TABLE_CAPTION, 'table'), (S_FIGURE_CAPTION, 'figure')):
        st = _get_or_add(doc, name)
        cap = (cfg[key].get('caption') or {})
        _apply_block(st, cap, cfg)
        set_style_indent(st, first_line_chars=0)

    # ---- Table text ----
    tbl = cfg['table']
    st = _get_or_add(doc, S_TABLE_TEXT)
    _apply_block(st, tbl.get('text') or {}, cfg)
    set_style_indent(st, first_line_chars=0)
    st = _get_or_add(doc, S_TABLE_HEADER, base=S_TABLE_TEXT)
    _apply_block(st, deep_merge(tbl.get('text') or {}, tbl.get('header') or {}), cfg)
    set_style_indent(st, first_line_chars=0)

    # ---- Cover ----
    cover = cfg.get('cover') or {}
    for name, key in ((S_COVER_TITLE, 'title'), (S_COVER_SUBTITLE, 'subtitle'),
                      (S_COVER_META, 'meta')):
        st = _get_or_add(doc, name)
        _apply_block(st, cover.get(key) or {}, cfg)
        set_style_indent(st, first_line_chars=0)

    # ---- 文档大标题（reflow 用；生成路径走 cover）----
    st = _get_or_add(doc, S_DOC_TITLE)
    _apply_block(st, deep_merge({'size_pt': 18, 'bold': True, 'align': 'center',
                                 'cjk_font': '黑体', 'first_line_indent_chars': 0,
                                 'space_before_pt': 0, 'space_after_pt': 18,
                                 'line_spacing': 1.5, 'keep_with_next': True},
                                cfg.get('doc_title') or {}), cfg)

    # ---- TOC ----
    toc = cfg.get('toc') or {}
    st = _get_or_add(doc, S_TOC_TITLE)
    _apply_block(st, toc.get('title_style') or {}, cfg)
    set_style_indent(st, first_line_chars=0)

    # Word only materialises TOC 1/2/3 when it BUILDS the field, using its own
    # generic look (11pt Calibri, single spaced). Pre-defining styles with the
    # exact built-in ids means Word applies ours to the generated entries
    # instead -- regardless of the user's Word UI language.
    width_twips = cm2twips(content_width_cm(cfg))
    entry = toc.get('entry_style') or {}
    for lvl in range(1, int(toc.get('levels', 3)) + 1):
        st = _get_or_add(doc, f'TOC {lvl}')
        spec = dict(entry)
        per = (toc.get('entry_levels') or [])
        if lvl - 1 < len(per) and per[lvl - 1]:
            spec = deep_merge(spec, per[lvl - 1])
        _apply_block(st, spec, cfg)
        set_style_indent(st, first_line_chars=0,
                         left_chars=spec.get('left_indent_chars', (lvl - 1) * 2))
        pPr = st.element.get_or_add_pPr()
        old = pPr.find(qn('w:tabs'))
        if old is not None:
            pPr.remove(old)
        tabs = pPr.get_or_add_tabs()
        tab = OxmlElement('w:tab')
        tab.set(qn('w:val'), 'right')
        tab.set(qn('w:leader'), toc.get('leader', 'dot'))
        tab.set(qn('w:pos'), str(width_twips))
        tabs.append(tab)

    # ---- Code / quote (used by the markdown parser when present) ----
    st = _get_or_add(doc, S_CODE)
    _apply_block(st, deep_merge({'size_pt': body['size_pt'] - 1.5,
                                 'latin_font': 'Consolas',
                                 'first_line_indent_chars': 0,
                                 'line_spacing': 1.0, 'align': 'left'},
                                cfg.get('code') or {}), cfg)
    st = _get_or_add(doc, S_QUOTE)
    _apply_block(st, deep_merge({'italic': True, 'left_indent_chars': 2,
                                 'first_line_indent_chars': 0},
                                cfg.get('quote') or {}), cfg)

    return ids
