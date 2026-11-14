# -*- coding: utf-8 -*-
"""Low-level OOXML helpers. Nothing in this module knows about any particular
formatting standard -- every value comes from the caller."""

import collections
import copy
import re
import json
from pathlib import Path

from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# --------------------------------------------------------------------------
# Schema-ordered insertion
#
# Every OOXML property container is an xsd:sequence, so children must appear in
# a fixed order. Word and LibreOffice both SILENTLY IGNORE a misplaced element
# rather than complain -- the document opens fine and the formatting is just
# missing, which is the worst possible failure mode. python-docx only models a
# subset of these children (there is no get_or_add_pBdr, no get_or_add_pgNumType),
# so anything it does not model has to be positioned by hand against the
# ECMA-376 sequence below.
# --------------------------------------------------------------------------

PPR_ORDER = ('pStyle', 'keepNext', 'keepLines', 'pageBreakBefore', 'framePr',
             'widowControl', 'numPr', 'suppressLineNumbers', 'pBdr', 'shd', 'tabs',
             'suppressAutoHyphens', 'kinsoku', 'wordWrap', 'overflowPunct',
             'topLinePunct', 'autoSpaceDE', 'autoSpaceDN', 'bidi', 'adjustRightInd',
             'snapToGrid', 'spacing', 'ind', 'contextualSpacing', 'mirrorIndents',
             'suppressOverlap', 'jc', 'textDirection', 'textAlignment',
             'textboxTightWrap', 'outlineLvl', 'divId', 'cnfStyle', 'rPr', 'sectPr',
             'pPrChange')

RPR_ORDER = ('rStyle', 'rFonts', 'b', 'bCs', 'i', 'iCs', 'caps', 'smallCaps',
             'strike', 'dstrike', 'outline', 'shadow', 'emboss', 'imprint',
             'noProof', 'snapToGrid', 'vanish', 'webHidden', 'color', 'spacing',
             'w', 'kern', 'position', 'sz', 'szCs', 'highlight', 'u', 'effect',
             'bdr', 'shd', 'fitText', 'vertAlign', 'rtl', 'cs', 'em', 'lang',
             'eastAsianLayout', 'specVanish', 'oMath', 'rPrChange')

SECTPR_ORDER = ('footnotePr', 'endnotePr', 'type', 'pgSz', 'pgMar', 'paperSrc',
                'pgBorders', 'lnNumType', 'pgNumType', 'cols', 'formProt', 'vAlign',
                'noEndnote', 'titlePg', 'textDirection', 'bidi', 'rtlGutter',
                'docGrid', 'printerSettings', 'sectPrChange')

TBLPR_ORDER = ('tblStyle', 'tblpPr', 'tblOverlap', 'bidiVisual',
               'tblStyleRowBandSize', 'tblStyleColBandSize', 'tblW', 'jc',
               'tblCellSpacing', 'tblInd', 'tblBorders', 'shd', 'tblLayout',
               'tblCellMar', 'tblLook', 'tblCaption', 'tblDescription', 'tblPrChange')

TCPR_ORDER = ('cnfStyle', 'tcW', 'gridSpan', 'hMerge', 'vMerge', 'tcBorders', 'shd',
              'noWrap', 'tcMar', 'textDirection', 'tcFitText', 'vAlign', 'hideMark',
              'headers', 'cellIns', 'cellDel', 'cellMerge', 'tcPrChange')

TRPR_ORDER = ('cnfStyle', 'divId', 'gridBefore', 'gridAfter', 'wBefore', 'wAfter',
              'cantSplit', 'trHeight', 'tblHeader', 'tblCellSpacing', 'jc', 'hidden',
              'ins', 'del', 'trPrChange')

# Only the tail of CT_Settings matters here -- these are the elements python-docx's
# stock settings.xml actually contains, and w:updateFields must precede all of them.
SETTINGS_ORDER = ('zoom', 'embedTrueTypeFonts', 'saveSubsetFonts',
                  'bordersDoNotSurroundHeader', 'bordersDoNotSurroundFooter',
                  'defaultTabStop', 'drawingGridHorizontalSpacing',
                  'drawingGridVerticalSpacing', 'displayHorizontalDrawingGridEvery',
                  'displayVerticalDrawingGridEvery', 'noPunctuationKerning',
                  'characterSpacingControl', 'updateFields', 'hdrShapeDefaults',
                  'footnotePr', 'endnotePr', 'compat', 'docVars', 'rsids')

SETTINGS_SUCCESSORS = ('hdrShapeDefaults', 'footnotePr', 'endnotePr', 'compat',
                       'docVars', 'rsids', 'mathPr', 'themeFontLang',
                       'clrSchemeMapping', 'doNotIncludeSubdocsInStats',
                       'doNotAutoCompressPictures', 'shapeDefaults',
                       'decimalSymbol', 'listSeparator')


def insert_ordered(parent, el, order):
    """Insert `el` into `parent` at the position the schema requires."""
    tag = el.tag.split('}')[-1]
    try:
        idx = order.index(tag)
    except ValueError:
        parent.append(el)
        return el
    successors = {qn('w:' + t) for t in order[idx + 1:]}
    for child in parent:
        if child.tag in successors:
            child.addprevious(el)
            return el
    parent.append(el)
    return el



def normalize_order(parent, order):
    """把属性容器的子元素整理成 schema 顺序，并去掉重复项。

    真实文档里这些容器经常是坏的 —— 多年多人多版本 Word 编辑下来，会出现
    `tblW, tblLook, tblBorders, tblLayout, tblLook` 这种：顺序乱、tblLook 还有
    两个（schema 里 maxOccurs=1）。我们往里插东西时只保证自己插对位置，
    坏在别处的照样是坏的，而 Word 对付乱序的办法是**静默忽略**。

    order 里列的元素都是单次出现，所以「保留第一个、丢掉后面的重复」是安全的。
    不认识的元素原样留在末尾，不猜它该在哪。

    返回 (重排了几个, 删掉几个重复)。"""
    known = list(order)
    idx = {qn('w:' + t): i for i, t in enumerate(known)}
    kids = list(parent)
    seen, dups, keep, unknown = set(), 0, [], []
    for el in kids:
        if el.tag in idx:
            if el.tag in seen:
                parent.remove(el)
                dups += 1
                continue
            seen.add(el.tag)
            keep.append(el)
        else:
            unknown.append(el)
    ordered = sorted(keep, key=lambda e: idx[e.tag])
    moved = sum(1 for a, b in zip(keep, ordered) if a is not b)
    for el in ordered + unknown:
        parent.append(el)          # append 会把已有节点搬到末尾，等于重排
    return moved, dups


def get_or_add_ordered(parent, tagname, order):
    """tagname without the w: prefix."""
    el = parent.find(qn('w:' + tagname))
    if el is None:
        el = OxmlElement('w:' + tagname)
        insert_ordered(parent, el, order)
    return el


def replace_ordered(parent, tagname, order):
    """Drop any existing element and insert a fresh one in the right slot."""
    old = parent.find(qn('w:' + tagname))
    if old is not None:
        parent.remove(old)
    el = OxmlElement('w:' + tagname)
    insert_ordered(parent, el, order)
    return el

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def deep_merge(base, override):
    """Recursive dict merge. Lists REPLACE wholesale rather than merging --
    a style pack that redefines heading.numbering.levels means exactly that,
    and element-wise merging of a 5-element list onto a 3-element one has no
    sane semantics."""
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)



def apply_set(cfg, assignments):
    """--set 点分路径=JSON值。值不是合法 JSON 就当裸字符串。"""
    for a in assignments or ():
        if '=' not in a:
            raise SystemExit(f'--set 需要 key=value 的形式，收到 {a!r}')
        path, raw = a.split('=', 1)
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        node = cur = {}
        parts = path.strip().split('.')
        for k in parts[:-1]:
            cur[k] = {}
            cur = cur[k]
        cur[parts[-1]] = value
        cfg = deep_merge(cfg, node)
    return cfg


def resolve_config(styles_dir, style_name, override_paths=(), sets=()):
    """base.json <- 继承链 <- <style>.json <- 各 override 文件（按序）。

    风格包可以用 `"_extends": "另一个风格包"` 继承。这样「公司模板」和
    「甲方模板」一开始可以完全一样，之后要调其中一个，只在那个文件里写
    差异项就行 —— 不用复制整份配置，也就不会出现改了一处忘了另一处。"""
    styles_dir = Path(styles_dir)
    cfg = load_json(styles_dir / 'base.json')
    if not style_name:
        for p in override_paths:
            cfg = deep_merge(cfg, load_json(p))
        return extend_heading_levels(apply_set(cfg, sets))

    # 顺着 _extends 往上收集，最后从最远的祖先开始合并
    chain, seen, cur = [], set(), style_name
    while cur:
        if cur in seen:
            raise SystemExit(f'风格包继承成环：{" -> ".join(list(seen) + [cur])}')
        seen.add(cur)
        pack = styles_dir / f'{cur}.json'
        if not pack.exists():
            available = sorted(p.stem for p in styles_dir.glob('*.json')
                               if p.stem != 'base')
            raise SystemExit(f'没有名为 {cur!r} 的风格包；可用：{", ".join(available)}')
        data = load_json(pack)
        chain.append(data)
        cur = data.get('_extends')

    for data in reversed(chain):
        cfg = deep_merge(cfg, data)
    for p in override_paths:
        cfg = deep_merge(cfg, load_json(p))
    return extend_heading_levels(apply_set(cfg, sets))



# --------------------------------------------------------------------------
# 标题层级外推
# --------------------------------------------------------------------------

# 规范再深也就到这儿。真实文档里 6 级已经很罕见，7 级以上多半是结构本身有问题。
HEADING_EXTEND_TO = 6


def extend_heading_levels(cfg, want=HEADING_EXTEND_TO):
    """参考文档只到 N 级时，把更深的级别按规律**续出来**，而不是压回第 N 级。

    **为什么不能压。** 从参考文档反推格式（`inspect_docx.py`）时，
    `max_level` 取的是参考里出现过的最深级别。参考只到三级，待排版的文档有
    六级，重排就把 4/5/6 级一律 clamp 成 3 级 —— 三个不同层级的标题拿到同一个
    编号 `2.1.1`，目录塌成一层，交叉引用全废。**参考只到三级是它自己内容没那么
    深，不是规范禁止四级。**

    规范真正给的是「每级怎么递进」这条规律，续下去才叫照着规范排。外推的项：

    * 字号：按已知级差继续递减，**下限是正文字号**（标题不该比正文小）
    * 编号：按已知形态每级追加一段（`%1.%2.%3` → `%1.%2.%3.%4`）；
      形态不是递进式的（`（一）`、`一、`）就沿用最后一级，硬续会编出怪东西
    * 加粗 / 字体 / 对齐 / 段前段后：沿用最后一级
    * 另起一页：只有一级有，深层一律不加

    只补不改：已经定义过的级别一个字都不动。返回同一个 cfg（就地补齐）。
    """
    h = cfg.get('heading')
    if not isinstance(h, dict):
        return cfg
    levels = h.get('levels') or []
    if not levels:
        return cfg

    have = len(levels)
    cap = int(h.get('max_level') or 0)

    # **`max_level` 比 levels 短，说明那是有人**故意**设的上限，不是推出来的。**
    # 从参考文档反推出的配置里，max_level 恒等于 levels 的长度；只有
    # `--set heading.max_level=2` 这种手动指定才会出现「上限比定义还浅」。
    # 那是明确的意图，外推不许把它顶回去 —— 我第一版就是无条件抬到 levels
    # 长度，结果 `--set heading.max_level=2` 被悄悄改成 9。
    deliberate_cap = 0 < cap < have
    if deliberate_cap:
        return cfg

    want = max(want, cap, have)
    body_pt = float((cfg.get('body') or {}).get('size_pt') or 12)

    if want > have:
        # 字号级差：用最后两级的差；只有一级可参考就按 1pt 收
        sizes = [l.get('size_pt') for l in levels if l.get('size_pt')]
        step = 0.0
        if len(sizes) >= 2:
            step = max(0.0, float(sizes[-2]) - float(sizes[-1]))
        elif sizes:
            step = 1.0
        last = levels[-1]
        cur = float(sizes[-1]) if sizes else body_pt
        for _ in range(want - have):
            spec = copy.deepcopy(last)
            cur = max(body_pt, cur - step)
            if sizes:
                spec['size_pt'] = round(cur, 1)
            spec.pop('page_break_before', None)   # 只有一级另起页
            spec['_extrapolated'] = True
            levels.append(spec)
            last = spec
        h['levels'] = levels
        # 记一笔：哪几级是我们续出来的，不是规范里明写的。重排时要报给用户 ——
        # 不说的话他会以为参考文档里就定义了六级。
        h['_extrapolated_from'] = {'given': have, 'added': want - have}

    h['max_level'] = max(int(h.get('max_level') or 0), len(levels))

    num = h.get('numbering') or {}
    nlv = num.get('levels') or []
    if nlv and len(nlv) < len(levels):
        _extend_numbering(nlv, len(levels))
        num['levels'] = nlv
        h['numbering'] = num
    return cfg


# `%1.%2.%3` 这种「每级追加一段」的递进式编号
_PROGRESSIVE = re.compile(r'^%1(?:\.%\d+)*\.?$')


def _extend_numbering(nlv, want):
    """按已知形态把编号续到 want 级。续不出来就沿用最后一级。"""
    last = nlv[-1]
    text = (last.get('text') or '').strip()
    progressive = bool(_PROGRESSIVE.match(text))
    for i in range(len(nlv), want):
        spec = copy.deepcopy(last)
        if progressive:
            # `%1.%2.%3` → `%1.%2.%3.%4`；末尾带点的形态（`%1.`）保持带点
            core = text.rstrip('.')
            core = core + f'.%{i + 1}'
            spec['text'] = core + ('.' if text.endswith('.') else '')
            spec['fmt'] = last.get('fmt', 'decimal')
            spec['suff'] = last.get('suff', 'nothing')
            text = spec['text']
        spec['_extrapolated'] = True
        nlv.append(spec)
        last = spec


# --------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------

def cm2twips(cm):
    return int(round(cm * 566.929133858))


def pt2halfpt(pt_val):
    return str(int(round(pt_val * 2)))


def chars2twips(n_chars, font_pt):
    """First-line indent in 'characters'. A full-width CJK glyph is exactly one
    em wide, so N chars == N * font_size points."""
    return int(round(n_chars * font_pt * 20))


ALIGN_MAP = {
    'left': WD_ALIGN_PARAGRAPH.LEFT,
    'center': WD_ALIGN_PARAGRAPH.CENTER,
    'right': WD_ALIGN_PARAGRAPH.RIGHT,
    'both': WD_ALIGN_PARAGRAPH.JUSTIFY,
    'justify': WD_ALIGN_PARAGRAPH.JUSTIFY,
    'distribute': WD_ALIGN_PARAGRAPH.DISTRIBUTE,
}

# w:jc values, for writing straight into style definitions
JC_MAP = {
    'left': 'left', 'center': 'center', 'right': 'right',
    'both': 'both', 'justify': 'both', 'distribute': 'distribute',
}


def hex_to_rgbcolor(s):
    s = (s or '000000').lstrip('#')
    return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


# --------------------------------------------------------------------------
# Run-level
# --------------------------------------------------------------------------

# 主题字体属性。**它们比同一个 rFonts 上写死的字体名优先级高。**
THEME_FONT_ATTRS = ('w:asciiTheme', 'w:eastAsiaTheme', 'w:hAnsiTheme',
                    'w:cstheme')


def clear_theme_fonts(rFonts):
    """把 rFonts 上的 *Theme 属性清掉。

    Word 内置的 Heading 样式带 `w:eastAsiaTheme="majorEastAsia"`。我们往同一个
    rFonts 上写 `w:eastAsia="黑体"` 时，**Word 用的是主题那一个，不是我们写的
    这一个** —— 而这份主题的东亚字体是空的，于是回落到 settings.xml 里
    `themeFontLang` 的东亚语言。python-docx 的默认模板那里写的是 ja-JP，
    结果整篇中文标题用 MS Gothic 渲染：「视」「设」「门」这些字出来是日文字形。

    LibreOffice 只认写死的字体名，所以本地转 PDF 一切正常；我们的符合性检查
    当初也只读 `w:eastAsia`，同样看不见。三道关一起瞎，只有 Word 里能看出来。

    结论：凡是显式设字体，就必须先把主题属性摘掉。
    """
    for a in THEME_FONT_ATTRS:
        if rFonts.get(qn(a)) is not None:
            del rFonts.attrib[qn(a)]


def set_theme_font_lang(doc, east_asia='zh-CN'):
    """settings.xml 的 themeFontLang：主题东亚字体为空时的回落语言。

    python-docx 默认模板写的是 ja-JP。任何一处漏掉 clear_theme_fonts 的地方，
    回落结果就是日文字体。改成 zh-CN 至少让回落也落在中文字体上 —— 这是第二道
    保险，不是替代品。
    """
    from docx.oxml.ns import nsmap        # noqa: F401  (确保命名空间已注册)
    settings = doc.settings.element
    el = settings.find(qn('w:themeFontLang'))
    if el is None:
        el = OxmlElement('w:themeFontLang')
        settings.append(el)
    el.set(qn('w:eastAsia'), east_asia)
    return True


def set_run_fonts(run, cjk_font, latin_font):
    """Set BOTH the latin and the east-asian font on one run.

    This is the single most important detail in CJK docx generation: Word picks
    the font per character according to its script, so one run carrying
    w:ascii + w:eastAsia renders 宋体 for Chinese and Times New Roman for latin
    text without any manual tokenisation. Setting only run.font.name writes
    w:ascii alone and leaves Chinese glyphs on the theme default.

    **`w:hint="eastAsia"` 是必须的，不是可选装饰。** 中文引号 “ ” 、破折号 —— 、
    省略号 …… 这些码位落在 Unicode 的 General Punctuation 区，Word 认为它们
    「归属不明」：既可能是中文标点，也可能是西文标点。没有 hint 时它一律按西文
    处理，用 ascii 字体渲染 —— 于是 “京办” 的引号变成 Times New Roman 里那对又小
    又扁的弯引号，跟周围的宋体格格不入。hint="eastAsia" 让这些字符跟中文字体走。
    这也是中文版 Word 自己生成的文档里到处都是 hint="eastAsia" 的原因。
    """
    rPr = run._element.get_or_add_rPr()
    rFonts = get_or_add_ordered(rPr, 'rFonts', RPR_ORDER)
    clear_theme_fonts(rFonts)          # 主题属性会盖过下面写的字体名
    if latin_font:
        rFonts.set(qn('w:ascii'), latin_font)
        rFonts.set(qn('w:hAnsi'), latin_font)
        rFonts.set(qn('w:cs'), latin_font)
    if cjk_font:
        rFonts.set(qn('w:eastAsia'), cjk_font)
        rFonts.set(qn('w:hint'), 'eastAsia')


def style_run_fonts(style, cjk_font, latin_font):
    """样式一级的字体。hint 的道理见 set_run_fonts。"""
    rPr = style.element.get_or_add_rPr()
    rFonts = get_or_add_ordered(rPr, 'rFonts', RPR_ORDER)
    clear_theme_fonts(rFonts)          # 内置 Heading 样式自带 majorEastAsia
    if latin_font:
        rFonts.set(qn('w:ascii'), latin_font)
        rFonts.set(qn('w:hAnsi'), latin_font)
        rFonts.set(qn('w:cs'), latin_font)
    if cjk_font:
        rFonts.set(qn('w:eastAsia'), cjk_font)
        rFonts.set(qn('w:hint'), 'eastAsia')


# --------------------------------------------------------------------------
# Paragraph-level
# --------------------------------------------------------------------------

def _spacing_attrs(el, line_spacing=None, line_rule='auto', before_pt=None,
                   after_pt=None, before_lines=None, after_lines=None):
    if line_spacing is not None:
        if line_rule in ('exact', 'atLeast'):
            # exact/atLeast take an absolute measurement in twentieths of a point
            el.set(qn('w:line'), str(int(round(line_spacing * 20))))
        else:
            el.set(qn('w:line'), str(int(round(line_spacing * 240))))
        el.set(qn('w:lineRule'), line_rule)
    if before_pt is not None:
        el.set(qn('w:before'), str(int(round(before_pt * 20))))
    if after_pt is not None:
        el.set(qn('w:after'), str(int(round(after_pt * 20))))
    if before_lines is not None:
        el.set(qn('w:beforeLines'), str(int(before_lines * 100)))
    if after_lines is not None:
        el.set(qn('w:afterLines'), str(int(after_lines * 100)))


def set_paragraph_spacing(paragraph, **kw):
    # get_or_add_spacing() inserts w:spacing at the schema-correct position in
    # w:pPr no matter what siblings (numPr, jc, ind...) already exist. A plain
    # append() breaks element ordering and Word then silently ignores it.
    pPr = paragraph._p.get_or_add_pPr()
    _spacing_attrs(pPr.get_or_add_spacing(), **kw)


def set_style_spacing(style, **kw):
    pPr = style.element.get_or_add_pPr()
    _spacing_attrs(pPr.get_or_add_spacing(), **kw)


def set_first_line_indent(paragraph, chars):
    pPr = paragraph._p.get_or_add_pPr()
    ind = pPr.get_or_add_ind()
    if chars:
        ind.set(qn('w:firstLineChars'), str(int(chars * 100)))
    else:
        # Explicit zero, not absence: the style or a numbering definition may
        # otherwise supply an indent we do not want.
        ind.set(qn('w:firstLineChars'), '0')
        ind.set(qn('w:firstLine'), '0')


def set_style_indent(style, first_line_chars=None, left_chars=None, hanging_chars=None):
    pPr = style.element.get_or_add_pPr()
    ind = pPr.get_or_add_ind()
    if first_line_chars is not None:
        ind.set(qn('w:firstLineChars'), str(int(first_line_chars * 100)))
        if not first_line_chars:
            ind.set(qn('w:firstLine'), '0')
    if left_chars is not None:
        ind.set(qn('w:leftChars'), str(int(left_chars * 100)))
    if hanging_chars is not None:
        ind.set(qn('w:hangingChars'), str(int(hanging_chars * 100)))


def set_no_indent(paragraph):
    set_first_line_indent(paragraph, 0)


def set_keep_with_next(paragraph_or_style, value=True):
    el = getattr(paragraph_or_style, '_p', None)
    el = el if el is not None else paragraph_or_style.element
    pPr = el.get_or_add_pPr()
    tag = pPr.find(qn('w:keepNext'))
    if value and tag is None:
        pPr.get_or_add_keepNext()
    elif not value and tag is not None:
        pPr.remove(tag)


def set_outline_level(style, level):
    """Without w:outlineLvl a custom heading style never shows up in a TOC field."""
    pPr = style.element.get_or_add_pPr()
    pPr.get_or_add_outlineLvl().set(qn('w:val'), str(level))


def set_paragraph_border_bottom(target, sz=6, color='000000'):
    el = getattr(target, '_p', None)
    el = el if el is not None else target.element
    pPr = el.get_or_add_pPr()
    pbdr = replace_ordered(pPr, 'pBdr', PPR_ORDER)
    pbdr.append(_border('bottom', sz, (color or '000000').lstrip('#')))


# --------------------------------------------------------------------------
# Fields
# --------------------------------------------------------------------------

def add_field(paragraph, instr_text, cached_text='', bold=False, size_pt=None,
              cjk_font=None, latin_font=None):
    """Insert a Word field (PAGE, TOC, SEQ, STYLEREF, REF, NUMPAGES...).

    Emitted as the full five-run begin/instrText/separate/result/end form so
    that the cached result is visible before the field is ever recalculated."""
    def make_run():
        r = OxmlElement('w:r')
        rPr = OxmlElement('w:rPr')
        if cjk_font or latin_font:
            rFonts = OxmlElement('w:rFonts')
            if latin_font:
                rFonts.set(qn('w:ascii'), latin_font)
                rFonts.set(qn('w:hAnsi'), latin_font)
                rFonts.set(qn('w:cs'), latin_font)
            if cjk_font:
                rFonts.set(qn('w:eastAsia'), cjk_font)
                rFonts.set(qn('w:hint'), 'eastAsia')
            rPr.append(rFonts)
        if bold:
            rPr.append(OxmlElement('w:b'))
        if size_pt:
            sz = OxmlElement('w:sz'); sz.set(qn('w:val'), pt2halfpt(size_pt)); rPr.append(sz)
            szCs = OxmlElement('w:szCs'); szCs.set(qn('w:val'), pt2halfpt(size_pt)); rPr.append(szCs)
        r.append(rPr)
        return r

    parts = []
    r1 = make_run()
    f = OxmlElement('w:fldChar'); f.set(qn('w:fldCharType'), 'begin'); r1.append(f)
    parts.append(r1)

    r2 = make_run()
    instr = OxmlElement('w:instrText'); instr.set(qn('xml:space'), 'preserve')
    instr.text = instr_text
    r2.append(instr)
    parts.append(r2)

    r3 = make_run()
    f = OxmlElement('w:fldChar'); f.set(qn('w:fldCharType'), 'separate'); r3.append(f)
    parts.append(r3)

    r4 = make_run()
    t = OxmlElement('w:t'); t.set(qn('xml:space'), 'preserve'); t.text = cached_text
    r4.append(t)
    parts.append(r4)

    r5 = make_run()
    f = OxmlElement('w:fldChar'); f.set(qn('w:fldCharType'), 'end'); r5.append(f)
    parts.append(r5)

    for p in parts:
        paragraph._p.append(p)


def open_bookmark(paragraph, name, bookmark_id):
    """Start a bookmark at the current end of the paragraph.

    Cross-references need the bookmark to cover ONLY the label and number
    ("表 1-1"), not the whole caption paragraph -- a REF field returns whatever
    the bookmark spans, so bookmarking the entire caption makes every reference
    in the body expand to the full caption text."""
    el = OxmlElement('w:bookmarkStart')
    el.set(qn('w:id'), str(bookmark_id))
    el.set(qn('w:name'), name)
    paragraph._p.append(el)


def close_bookmark(paragraph, bookmark_id):
    el = OxmlElement('w:bookmarkEnd')
    el.set(qn('w:id'), str(bookmark_id))
    paragraph._p.append(el)


def add_bookmark(paragraph, name, bookmark_id):
    start = OxmlElement('w:bookmarkStart')
    start.set(qn('w:id'), str(bookmark_id))
    start.set(qn('w:name'), name)
    end = OxmlElement('w:bookmarkEnd')
    end.set(qn('w:id'), str(bookmark_id))
    # w:pPr must remain the first child of w:p -- inserting the bookmark at
    # index 0 would push it out of position and invalidate the paragraph.
    pPr = paragraph._p.find(qn('w:pPr'))
    if pPr is not None:
        pPr.addnext(start)
    else:
        paragraph._p.insert(0, start)
    paragraph._p.append(end)


EMU_PER_CM = 360000


def fit_images_to_width(paragraph, max_width_cm):
    """把段落里过宽的图片等比缩到版心以内。

    真实文档里图片超出版心极常见 —— 从别处粘过来的截图带着原始像素尺寸，
    右半边直接压到页边距外面甚至被裁掉。Word 不会自动收，因为图片尺寸是
    显式写在 XML 里的。

    同时改 wp:extent（Word 排版用的尺寸）和 a:ext（绘图对象自身的尺寸），
    两者不一致会导致图片被拉伸变形。返回被缩放的图片数量。"""
    max_emu = int(max_width_cm * EMU_PER_CM)
    changed = 0
    for anchor in list(paragraph._p.iter(qn('wp:inline'))) + \
            list(paragraph._p.iter(qn('wp:anchor'))):
        extent = anchor.find(qn('wp:extent'))
        if extent is None:
            continue
        try:
            cx, cy = int(extent.get('cx')), int(extent.get('cy'))
        except (TypeError, ValueError):
            continue
        if cx <= max_emu or cx <= 0:
            continue
        ratio = max_emu / cx
        new_cx, new_cy = max_emu, max(1, int(cy * ratio))
        extent.set('cx', str(new_cx))
        extent.set('cy', str(new_cy))
        # 只改 a:xfrm 下面那个 a:ext（图形的实际尺寸）。绘图 XML 里还有一种
        # 同名元素：a:extLst 里的 a:ext，那是扩展项，schema 只允许 uri 属性。
        # 往它身上写 cx/cy 会让文档变成非法 OOXML —— 一张图能污染四五处。
        for xfrm in anchor.iter(qn('a:xfrm')):
            for ext in xfrm.findall(qn('a:ext')):
                ext.set('cx', str(new_cx))
                ext.set('cy', str(new_cy))
        changed += 1
    return changed


def set_paragraph_shading(target, fill):
    """段落底纹。代码块靠它和正文区分开。"""
    el = getattr(target, '_p', None)
    el = el if el is not None else target.element
    pPr = el.get_or_add_pPr()
    shd = replace_ordered(pPr, 'shd', PPR_ORDER)
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), (fill or 'F5F5F5').lstrip('#'))


def set_paragraph_box(target, sides, sz=4, color='D0D0D0'):
    """给段落画边框，sides 是 top/left/bottom/right 的子集。

    代码块是多个段落拼出来的：第一段画上边和左右，中间只画左右，最后一段
    画下边和左右 —— 视觉上就连成一个完整的框。"""
    el = getattr(target, '_p', None)
    el = el if el is not None else target.element
    pPr = el.get_or_add_pPr()
    pbdr = replace_ordered(pPr, 'pBdr', PPR_ORDER)
    color = (color or 'D0D0D0').lstrip('#')
    # CT_PBdr 的顺序是 top,left,bottom,right,between,bar
    for tag in ('top', 'left', 'bottom', 'right'):
        if tag in sides:
            pbdr.append(_border(tag, sz, color))


def set_tab_stops(paragraph, stops):
    """stops: [(位置twips, 'left'|'center'|'right', leader或None)]"""
    pPr = paragraph._p.get_or_add_pPr()
    old = pPr.find(qn('w:tabs'))
    if old is not None:
        pPr.remove(old)
    tabs = pPr.get_or_add_tabs()
    for pos, align, leader in stops:
        t = OxmlElement('w:tab')
        t.set(qn('w:val'), align)
        t.set(qn('w:pos'), str(int(pos)))
        if leader:
            t.set(qn('w:leader'), leader)
        tabs.append(t)



def set_even_odd_headers(doc, enabled=False):
    """开关「奇偶页不同的页眉页脚」（w:evenAndOddHeaders）。

    这是文档级设置，一开，Word 在偶数页就只看偶数页页脚。而绝大多数文档
    根本没定义过偶数页页脚，于是**每隔一页就没有页码** —— 用户看到的是
    「目录第二页没页码」，查页脚却明明有 PAGE 域。

    我们的规范是页码一律底部居中、奇偶一样，所以默认关掉。返回是否改动过。"""
    settings = doc.settings.element
    el = settings.find(qn('w:evenAndOddHeaders'))
    if enabled:
        if el is None:
            el = OxmlElement('w:evenAndOddHeaders')
            insert_ordered(settings, el, SETTINGS_ORDER)
        return True
    if el is not None:
        settings.remove(el)
        return True
    return False


def set_updatefields(document):
    """Ask the consumer to recalculate every field on open. Word honours this;
    LibreOffice partially does."""
    settings = document.settings.element
    # python-docx's stock settings.xml ships <w:zoom/> with no w:percent, which
    # is schema-invalid on its own. Harmless in practice but it pollutes every
    # validation report, so patch it while we are here.
    zoom = settings.find(qn('w:zoom'))
    if zoom is not None and zoom.get(qn('w:percent')) is None:
        zoom.set(qn('w:percent'), '100')
    if settings.find(qn('w:updateFields')) is None:
        uf = OxmlElement('w:updateFields')
        uf.set(qn('w:val'), 'true')
        successors = {qn('w:' + t) for t in SETTINGS_SUCCESSORS}
        for child in settings:
            if child.tag in successors:
                child.addprevious(uf)
                break
        else:
            settings.append(uf)


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------

def _border(tag, sz, color='000000', val='single'):
    el = OxmlElement(f'w:{tag}')
    el.set(qn('w:val'), val)
    el.set(qn('w:sz'), str(sz))
    el.set(qn('w:space'), '0')
    el.set(qn('w:color'), color)
    return el


def set_table_borders(table, mode='grid', outer_sz=4, inner_sz=4, color='000000'):
    """mode='grid'  -> full gridlines (Chinese official/technical convention)
       mode='three_line' -> 三线表: thick top+bottom, single line under header
       mode='none'  -> no borders at all (layout tables, e.g. resumes)"""
    tblPr = table._tbl.tblPr
    normalize_order(tblPr, TBLPR_ORDER)
    for tc in table._tbl.iter(qn('w:tc')):
        tcPr = tc.find(qn('w:tcPr'))
        if tcPr is not None:
            normalize_order(tcPr, TCPR_ORDER)
    # **单元格级的边框会压过表级设置。** 真实文档里到处是作者手工去掉的边
    # （`<w:left w:val="nil"/>`），表级写了「全框线」也显不出来 —— 一份实测文档
    # 里有 148 处这种写死的「无边框」，表现就是外框缺一块、内线断几段。
    # 所以规范要求画线时，先把单元格上的覆盖清干净，让表级说了算。
    # 三线表反过来：它的横线本来就靠单元格边框实现，不能清。
    if mode != 'three_line':
        for tc in table._tbl.iter(qn('w:tc')):
            tcPr = tc.find(qn('w:tcPr'))
            if tcPr is None:
                continue
            for b in tcPr.findall(qn('w:tcBorders')):
                tcPr.remove(b)
    borders = replace_ordered(tblPr, 'tblBorders', TBLPR_ORDER)
    if mode == 'none':
        spec = {t: (0, 'none') for t in ('top', 'left', 'bottom', 'right',
                                         'insideH', 'insideV')}
    elif mode == 'three_line':
        spec = {'top': (outer_sz * 3, 'single'), 'bottom': (outer_sz * 3, 'single'),
                'left': (0, 'none'), 'right': (0, 'none'),
                'insideH': (0, 'none'), 'insideV': (0, 'none')}
    else:
        spec = {'top': (outer_sz, 'single'), 'left': (outer_sz, 'single'),
                'bottom': (outer_sz, 'single'), 'right': (outer_sz, 'single'),
                'insideH': (inner_sz, 'single'), 'insideV': (inner_sz, 'single')}
    # CT_TblBorders is a sequence: top, start, left, bottom, end, right,
    # insideH, insideV. Emitting bottom before left is silently rejected.
    for tag in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        sz, val = spec[tag]
        borders.append(_border(tag, sz, color, val=val))


def set_row_bottom_border(row, sz=8, color='000000'):
    """Used for the header rule of a 三线表."""
    for cell in row.cells:
        tcPr = cell._tc.get_or_add_tcPr()
        b = replace_ordered(tcPr, 'tcBorders', TCPR_ORDER)
        b.append(_border('bottom', sz, color))


def set_table_width_pct(table, pct=100):
    tblPr = table._tbl.tblPr
    tblW = get_or_add_ordered(tblPr, 'tblW', TBLPR_ORDER)
    tblW.set(qn('w:w'), str(int(pct * 50)))   # 5000 == 100%
    tblW.set(qn('w:type'), 'pct')
    layout = replace_ordered(tblPr, 'tblLayout', TBLPR_ORDER)
    layout.set(qn('w:type'), 'autofit')



def fit_table_to_width(table, content_width_cm):
    """把表格的列宽等比缩放到版心以内。

    只把 tblW 设成 100% 是不够的：列宽写在 w:tblGrid/w:gridCol 和每个单元格的
    w:tcW 里，都是绝对值（dxa）。原文档的页边距通常比目标规范窄，那些绝对列宽
    照搬过来就会溢出版心 —— 表格右边压到页边距外，打印出来直接被裁掉。

    Word 的 autofit 只在没有显式列宽时才起作用，所以必须自己按比例改。
    返回是否真的缩了。"""
    grid = table._tbl.find(qn('w:tblGrid'))
    if grid is None:
        return False
    cols = grid.findall(qn('w:gridCol'))
    widths = []
    for c in cols:
        try:
            widths.append(int(c.get(qn('w:w'))))
        except (TypeError, ValueError):
            return False            # 有列没写宽度，交给 Word 自己算
    total = sum(widths)
    limit = cm2twips(content_width_cm)
    if total <= limit or total <= 0:
        return False
    ratio = limit / total
    for c, w in zip(cols, widths):
        c.set(qn('w:w'), str(max(1, int(w * ratio))))
    for tc in table._tbl.iter(qn('w:tc')):
        tcPr = tc.find(qn('w:tcPr'))
        if tcPr is None:
            continue
        tcW = tcPr.find(qn('w:tcW'))
        if tcW is None or tcW.get(qn('w:type')) != 'dxa':
            continue
        try:
            tcW.set(qn('w:w'), str(max(1, int(int(tcW.get(qn('w:w'))) * ratio))))
        except (TypeError, ValueError):
            pass
    return True


def repeat_header_row(row):
    """w:tblHeader -- repeat this row at the top of every page the table spans.
    Word only honours it on rows at the very start of the table."""
    trPr = row._tr.get_or_add_trPr()
    get_or_add_ordered(trPr, 'tblHeader', TRPR_ORDER)


def set_row_cant_split(row):
    trPr = row._tr.get_or_add_trPr()
    get_or_add_ordered(trPr, 'cantSplit', TRPR_ORDER)


def cell_valign(cell, val='center'):
    tcPr = cell._tc.get_or_add_tcPr()
    va = replace_ordered(tcPr, 'vAlign', TCPR_ORDER)
    va.set(qn('w:val'), val)


# --------------------------------------------------------------------------
# Sections / headers / footers
# --------------------------------------------------------------------------

def apply_page_setup(section, cfg, landscape=False):
    page = cfg['page']
    w, h = Cm(page['width_cm']), Cm(page['height_cm'])
    if landscape:
        from docx.enum.section import WD_ORIENT
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = h, w
    else:
        section.page_width, section.page_height = w, h
    section.top_margin = Cm(page['margin_top_cm'])
    section.bottom_margin = Cm(page['margin_bottom_cm'])
    section.left_margin = Cm(page['margin_left_cm'])
    section.right_margin = Cm(page['margin_right_cm'])
    if page.get('header_distance_cm') is not None:
        section.header_distance = Cm(page['header_distance_cm'])
    if page.get('footer_distance_cm') is not None:
        section.footer_distance = Cm(page['footer_distance_cm'])


def content_width_cm(cfg, landscape=False):
    page = cfg['page']
    w = page['height_cm'] if landscape else page['width_cm']
    return w - page['margin_left_cm'] - page['margin_right_cm']


def content_height_cm(cfg, landscape=False):
    page = cfg['page']
    h = page['width_cm'] if landscape else page['height_cm']
    return h - page['margin_top_cm'] - page['margin_bottom_cm']


def clear_container(container):
    container.is_linked_to_previous = False
    for p in list(container.paragraphs):
        p._element.getparent().remove(p._element)


def blank_footer(section):
    clear_container(section.footer)
    section.footer.add_paragraph()


def set_page_number_footer(section, cfg, numfmt=None):
    pn = cfg['page_number']
    clear_container(section.footer)
    p = section.footer.add_paragraph()
    p.alignment = ALIGN_MAP.get(pn.get('align', 'center'), WD_ALIGN_PARAGRAPH.CENTER)
    instr = 'PAGE'
    if numfmt and numfmt != 'decimal':
        instr = f'PAGE \\* {numfmt}'
    prefix, suffix = pn.get('prefix', ''), pn.get('suffix', '')
    if prefix:
        r = p.add_run(prefix)
        r.font.size = Pt(pn['size_pt'])
        set_run_fonts(r, cfg['fonts']['cjk'], pn['font'])
    add_field(p, instr, cached_text='1', size_pt=pn['size_pt'],
              latin_font=pn['font'], cjk_font=pn['font'])
    if suffix:
        r = p.add_run(suffix)
        r.font.size = Pt(pn['size_pt'])
        set_run_fonts(r, cfg['fonts']['cjk'], pn['font'])


def set_page_numbering(section, start=None, fmt=None):
    """w:pgNumType -- restart numbering and/or switch to roman numerals."""
    sectPr = section._sectPr
    el = get_or_add_ordered(sectPr, 'pgNumType', SECTPR_ORDER)
    if start is not None:
        el.set(qn('w:start'), str(start))
    if fmt is not None:
        el.set(qn('w:fmt'), fmt)



def restyle_existing_header(section, cfg):
    """原文档自带的页眉：文字一个字不动，只统一字号、对齐和下框线。

    返回是否真的有页眉。空页眉（只有一个空段落）不算 —— 那种情况什么都不做，
    免得给本来没页眉的文档凭空加一条横线。"""
    hdr = cfg.get('header', {})
    paras = [p for p in section.header.paragraphs]
    if not any(p.text.strip() for p in paras):
        return False
    size = hdr.get('size_pt', 9)
    align = ALIGN_MAP.get(hdr.get('align', 'center'), WD_ALIGN_PARAGRAPH.CENTER)
    cjk, latin = cfg['fonts']['cjk'], cfg['fonts']['latin']
    for p in paras:
        if not p.text.strip():
            continue
        p.alignment = align
        set_first_line_indent(p, 0)
        for r in p.runs:
            r.font.size = Pt(size)
            set_run_fonts(r, cjk, latin)
        if hdr.get('bottom_border', True):
            set_paragraph_border_bottom(p, sz=6)
    return True


def set_chapter_header(section, cfg):
    """Header line that tracks the current chapter via STYLEREF."""
    hdr = cfg.get('header', {})
    if not hdr.get('enabled'):
        # 不新增页眉，但**原文档已有的页眉要留着** —— 那多半是单位名称、项目名
        # 这类必须保留的信息。只把它的字号、对齐、下框线按规范刷一遍。
        if hdr.get('restyle_existing', True):
            restyle_existing_header(section, cfg)
        return
    clear_container(section.header)
    p = section.header.add_paragraph()
    p.alignment = ALIGN_MAP.get(hdr.get('align', 'center'), WD_ALIGN_PARAGRAPH.CENTER)
    cjk, latin = cfg['fonts']['cjk'], cfg['fonts']['latin']
    size = hdr.get('size_pt', 9)
    if hdr.get('text'):
        r = p.add_run(hdr['text'])
        r.font.size = Pt(size)
        set_run_fonts(r, cjk, latin)
    elif hdr.get('styleref_level'):
        add_field(p, f'STYLEREF "Heading {hdr["styleref_level"]}" \\* MERGEFORMAT',
                  cached_text=' ', size_pt=size, cjk_font=cjk, latin_font=latin)
    if hdr.get('bottom_border', True):
        set_paragraph_border_bottom(p, sz=6)


def anchor_to_bottom(p, width_twips=None):
    """把段落钉在版心底部（w:framePr）。

    封面的单位和日期要贴着页面底部，用「填多少个空段落」去凑是算不准的：
    行高取决于字体的 ascent+descent，换个字体就偏，标题一换行更是全乱。
    framePr 把这件事交给 Word 自己算，一行代码顶掉一整套估算。

    连续几个 framePr 完全相同的段落，Word 会并成同一个框，所以单位、日期、
    底部空行各写一段就行。"""
    pPr = p._p.get_or_add_pPr()
    for old in pPr.findall(qn('w:framePr')):
        pPr.remove(old)
    fr = OxmlElement('w:framePr')
    fr.set(qn('w:vAnchor'), 'margin')      # 相对版心
    fr.set(qn('w:yAlign'), 'bottom')
    fr.set(qn('w:hAnchor'), 'margin')
    fr.set(qn('w:xAlign'), 'center')
    fr.set(qn('w:wrap'), 'around')
    if width_twips:
        fr.set(qn('w:w'), str(int(width_twips)))
    insert_ordered(pPr, fr, PPR_ORDER)
    return p

def field_instrs(el):
    """一个元素里所有域的指令文本。

    Word 有**两种**写域的方式，只认一种就会漏：
      * `fldChar begin` + `w:instrText` + `fldChar end` —— 复杂域，最常见；
      * `w:fldSimple w:instr="..."` —— 简单域，Word 自己也会生成，粘贴来的
        目录尤其容易是这一种。
    只扫 instrText 的话，`fldSimple` 写的目录会被判成「没有目录」，于是又插一份，
    读者拿到两份目录。这个坑踩过一次，所以统一走这里。"""
    for x in el.iter(qn('w:instrText')):
        if x.text:
            yield x.text
    for x in el.iter(qn('w:fldSimple')):
        v = x.get(qn('w:instr'))
        if v:
            yield v


def has_field(el, name):
    """这个元素里有没有指定类型的域（TOC / PAGE / SEQ …）。"""
    name = name.upper()
    return any(name in s.upper() for s in field_instrs(el))


WPD = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
# wp:inline 的 xsd:sequence。**注意 a:graphic 不在 wp: 命名空间里** ——
# 前四个是 wordprocessingDrawing，最后那个是 DrawingML（a:）。
# 按 wp: 去找 graphic 会找不到，转出来的 inline 只剩壳子、图没了，
# 而 XSD 校验不一定报（缺的是可选序列尾部），Word 直接拒绝打开。
A_NS = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
INLINE_ORDER = ((WPD, 'extent'), (WPD, 'effectExtent'), (WPD, 'docPr'),
                (WPD, 'cNvGraphicFramePr'), (A_NS, 'graphic'))


def anchors_to_inline(doc):
    """把**浮动图片**转成嵌入型。返回转了几张。

    浮动图片（`wp:anchor`，也就是 Word 里「四周型环绕」那些）**不占段落高度** ——
    它浮在文字层之上，由 positionH / positionV 决定落在哪儿。后果是：

      * 它上面那一段和下面那一段之间凭空空出一大块（图被浮出去了，
        但版面还是给它让了位）；
      * 图注插在图片段落后面，可是图片实际显示的位置和段落位置对不上，
        题注和图错位；
      * 「图片居中、超宽缩回版心」这些规则对它统统无效。

    规范要求图片独占一段、居中、下方跟图注 —— 那只有嵌入型（`wp:inline`）
    做得到。所以一律转。

    转换不能只改标签名：`wp:anchor` 有一堆 `wp:inline` 不接受的孩子
    （simplePos / positionH / positionV / wrapSquare…），必须只挑
    inline 允许的那几个，**并且按 schema 顺序放**。
    """
    n = 0
    for anchor in list(doc.element.body.iter(WPD + 'anchor')):
        parent = anchor.getparent()
        if parent is None:
            continue
        from docx.oxml import parse_xml as _px
        inline = _px(
            f'<wp:inline xmlns:wp="{WPD[1:-1]}" distT="0" distB="0" '
            f'distL="0" distR="0"/>')
        for ns, tag in INLINE_ORDER:
            for child in anchor.findall(ns + tag):
                inline.append(child)      # 直接搬走，保留全部图形数据
        if inline.find(A_NS + 'graphic') is None:
            continue                      # 没搬到图形数据，宁可不转也别转坏
        parent.replace(anchor, inline)
        n += 1
    return n


def repair_document(doc):
    """交付前的收尾修复：把**结构性违规**掰回来。返回统计。

    这些毛病多半是原文档带来的，不是我们弄的 —— 但**我们是最后碰这个文件的人**，
    交出去 Word 打不开，用户不会关心是谁弄坏的。而且 LibreOffice 打得开、
    XSD 只报 warning 的东西，Word 常常直接拒绝。

    修三类：

    * **`w:pPr` 不在段首**。CT_P 的 schema 是 `pPr?` 然后才是内容。
      实测原文档里有 8 段是 `bookmarkStart` 排在 `pPr` 前面。
    * **`w:updateFields` 位置错**。CT_Settings 是个 sequence，它必须排在
      `compat` / `docVars` / `rsids` 这些之前。已经存在但放错地方时要**搬**，
      不能看到「已存在」就放过。
    * **悬空的批注标记**。`commentRangeEnd` / `commentReference` 找不到配对的
      `commentRangeStart` —— Word 对这个零容忍。
    """
    body = doc.element.body
    stats = {}

    n = 0
    for para in body.iter(qn('w:p')):
        pPr = para.find(qn('w:pPr'))
        if pPr is not None and list(para).index(pPr) != 0:
            para.remove(pPr)
            para.insert(0, pPr)
            n += 1
    if n:
        stats['pPr_moved_to_front'] = n

    try:
        settings = doc.settings.element
    except Exception:                                   # noqa: BLE001
        settings = None
    if settings is not None:
        uf = settings.find(qn('w:updateFields'))
        if uf is not None:
            successors = {qn('w:' + x) for x in SETTINGS_SUCCESSORS}
            first = next((c for c in settings if c.tag in successors), None)
            if first is not None and list(settings).index(uf) > \
                    list(settings).index(first):
                settings.remove(uf)
                first.addprevious(uf)
                stats['updatefields_reordered'] = 1

    starts = {e.get(qn('w:id')) for e in body.iter(qn('w:commentRangeStart'))}
    dropped = 0
    for tag in ('w:commentRangeEnd', 'w:commentReference'):
        for el in list(body.iter(qn(tag))):
            if el.get(qn('w:id')) in starts:
                continue
            parent = el.getparent()
            if parent is None:
                continue
            # 引用通常独占一个 run，整条拿掉；否则只摘掉这个标记
            if tag == 'w:commentReference' and parent.tag == qn('w:r') \
                    and len(parent) <= 2 and parent.getparent() is not None:
                parent.getparent().remove(parent)
            else:
                parent.remove(el)
            dropped += 1
    if dropped:
        stats['orphan_comment_marks_removed'] = dropped
    return stats


# --------------------------------------------------------------------------
# 出厂自检：Word 到底打不打得开
# --------------------------------------------------------------------------

_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def verify_openable(path):
    """交付前最后一道关：这个 .docx，Word 会不会拒绝打开。

    **为什么不能只靠 check.py。** check.py 查的是排版对不对 —— 字号、边框、
    题注编号。那些查全绿，文件照样可能一双击就弹「Word 在试图打开文件时遇到
    错误」，因为 Word 加载时另有一套硬性校验，跟排版毫无关系：部件声明齐不齐、
    关系挂没挂上、批注 id 找不找得到。这两类问题**互不覆盖**。

    **为什么不能只靠 LibreOffice 渲染成功。** LO 宽容得多，这些包一律照开不误。
    我们这边 229 页正常出图，用户那边一个字都看不到。

    `repair_document` 是「修」，这里是「验」。修完还得验 —— 修的时候漏掉的类别，
    只有验才会暴露；不验就是把发现问题的时机推给用户。

    返回问题清单（空列表 = 没发现问题）。只报 Word 真的会拒绝的东西。
    """
    import zipfile
    from lxml import etree

    problems = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        try:
            doc = etree.fromstring(z.read('word/document.xml'))
        except (KeyError, etree.XMLSyntaxError) as e:
            return [f'word/document.xml 读不出来：{e}']

        # 1. pPr / rPr 必须是首子元素（CT_P / CT_R 的 xsd:sequence）
        for tag, parent in (('pPr', 'p'), ('rPr', 'r')):
            n = sum(1 for e in doc.iter(_W + parent)
                    if e.find(_W + tag) is not None
                    and list(e).index(e.find(_W + tag)) != 0)
            if n:
                problems.append(f'{n} 处 {tag} 不是 {parent} 的首子元素')

        # 2. 批注：标记、部件、内容类型、关系，四样缺一不可
        marks = {t: [e.get(_W + 'id') for e in doc.iter(_W + t)]
                 for t in ('commentRangeStart', 'commentRangeEnd',
                           'commentReference')}
        if any(marks.values()):
            if 'word/comments.xml' not in names:
                problems.append('正文有批注标记，却没有 word/comments.xml 部件')
            else:
                have = {e.get(_W + 'id') for e in
                        etree.fromstring(z.read('word/comments.xml')).iter(_W + 'comment')}
                miss = set().union(*marks.values()) - have - {None}
                if miss:
                    problems.append(f'批注 id 在 comments.xml 里不存在：{sorted(miss)}')
                ct = z.read('[Content_Types].xml').decode('utf-8', 'ignore')
                rl = z.read('word/_rels/document.xml.rels').decode('utf-8', 'ignore')
                if 'comments+xml' not in ct:
                    problems.append('comments.xml 没在 [Content_Types].xml 里声明')
                if '/comments' not in rl:
                    problems.append('comments.xml 没在 document.xml.rels 里挂关系')
            if set(marks['commentRangeStart']) != set(marks['commentRangeEnd']):
                problems.append('commentRangeStart / commentRangeEnd 没有配对')

        # 3. r:id / r:embed 指向的关系必须存在，且目标部件必须在包里
        rels = etree.fromstring(z.read('word/_rels/document.xml.rels'))
        targets = {x.get('Id'): (x.get('Target') or '', x.get('TargetMode') or '')
                   for x in rels}
        used = {e.get(k) for e in doc.iter() for k in e.attrib
                if k.startswith(_R)} - {None}
        if used - set(targets):
            problems.append(f'引用了不存在的关系：{sorted(used - set(targets))[:6]}')
        for rid in used & set(targets):
            tgt, mode = targets[rid]
            if mode == 'External' or tgt.startswith(('http://', 'https://')):
                continue
            if 'word/' + tgt.lstrip('/') not in names and tgt.lstrip('/') not in names:
                problems.append(f'关系 {rid} 指向的部件不在包里：{tgt}')

        # 4. 图形容器：必需子元素齐不齐、顺序对不对
        #
        # 不能只查 a:graphic 在不在。CT_Anchor 的 xsd:sequence 是硬性的，
        # 少一个 positionH 或者少一个环绕方式，Word 就拒绝打开整份文档 ——
        # 而 LibreOffice 照渲染不误，本地转 PDF 一切正常，问题只在用户那边
        # 才暴露。所以按 schema 逐项核对，不靠「我想得到的那几样」。
        problems += _check_drawing(doc)

    return problems


_A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
_WPD = ('{http://schemas.openxmlformats.org/drawingml/2006/'
        'wordprocessingDrawing}')

# (标签, 允许出现的子元素顺序, 必需的子元素)。取自 ECMA-376 的 CT_Anchor /
# CT_Inline。`WRAP` 那一组是「任选其一但必须有一个」。
_WRAP = ('wrapNone', 'wrapSquare', 'wrapTight', 'wrapThrough',
         'wrapTopAndBottom')
_DRAWING_SPEC = {
    'anchor': (
        ('simplePos', 'positionH', 'positionV', 'extent', 'effectExtent')
        + _WRAP + ('docPr', 'cNvGraphicFramePr', 'graphic'),
        ('simplePos', 'positionH', 'positionV', 'extent', 'docPr', 'graphic'),
    ),
    'inline': (
        ('extent', 'effectExtent', 'docPr', 'cNvGraphicFramePr', 'graphic'),
        ('extent', 'docPr', 'graphic'),
    ),
}


def _check_drawing(doc):
    out = []
    for tag, (order, need) in _DRAWING_SPEC.items():
        miss = collections.Counter()
        bad_order = 0
        no_wrap = 0
        for e in doc.iter(_WPD + tag):
            kids = [c.tag.split('}')[-1] for c in e]
            for n in need:
                if n not in kids:
                    miss[n] += 1
            if tag == 'anchor' and not any(w in kids for w in _WRAP):
                no_wrap += 1
            seen = -1
            for k in kids:
                if k not in order:
                    continue
                i = order.index(k)
                if i < seen:
                    bad_order += 1
                    break
                seen = i
        for n, c in miss.items():
            out.append(f'{c} 个 wp:{tag} 缺必需的 {n}')
        if no_wrap:
            out.append(f'{no_wrap} 个 wp:anchor 没有环绕方式（wrapSquare 等）')
        if bad_order:
            out.append(f'{bad_order} 个 wp:{tag} 的子元素顺序不符合 schema')
    return out
