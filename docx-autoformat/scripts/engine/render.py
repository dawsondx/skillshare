# -*- coding: utf-8 -*-
"""Turns parsed blocks + config into a Document."""

from collections import Counter
from pathlib import Path

from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_BREAK
from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn

from .ooxml import (ALIGN_MAP, add_field, add_bookmark, anchor_to_bottom, open_bookmark, close_bookmark,
                    apply_page_setup, blank_footer, cm2twips, content_height_cm,
                    set_paragraph_shading, set_paragraph_box, set_tab_stops,
                    cell_valign, content_width_cm, repeat_header_row, set_chapter_header,
                    set_first_line_indent, set_page_number_footer, set_page_numbering,
                    set_paragraph_spacing, set_row_bottom_border, set_row_cant_split,
                    set_run_fonts, set_table_borders, set_table_width_pct,
                    set_updatefields, set_even_odd_headers)
from .numbering import apply_numpr
from .parse import parse_inline, promote_headings
from .punctuation import (normalize, strip_trailing_punct, unify_list_ending,
                          normalize_cover_date)
from .styles import (setup_styles, heading_spec, S_BODY, S_LIST, S_BULLET, S_CODE, S_QUOTE,
                     S_EQUATION,
                     S_TABLE_CAPTION, S_FIGURE_CAPTION, S_TABLE_TEXT, S_TABLE_HEADER,
                     S_COVER_TITLE, S_COVER_SUBTITLE, S_COVER_META, S_TOC_TITLE,
                     S_FIGURE)
from .imagesize import size_cm


def _code_shading(p, cfg, first, last):
    """代码块的视觉：浅灰底 + 四周细框。

    框是逐段拼出来的 —— 第一段画上边、最后一段画下边、每段都画左右，
    连起来就是一个完整的框，而且中间可以自然跨页。"""
    code = cfg.get('code') or {}
    if not code.get('shading', True):
        return
    set_paragraph_shading(p, code.get('fill', 'F6F8FA'))
    if code.get('border', True):
        sides = ['left', 'right']
        if first:
            sides.append('top')
        if last:
            sides.append('bottom')
        set_paragraph_box(p, sides, sz=code.get('border_sz', 4),
                          color=code.get('border_color', 'D7DCE3'))


class Renderer:
    def __init__(self, cfg, md_dir='.'):
        self.cfg = cfg
        self.md_dir = Path(md_dir)
        self.doc = Document()
        self.ids = setup_styles(self.doc, cfg)
        self.chapter = 0
        self.counters = {'table': 0, 'figure': 0, 'formula': 0}
        self.bookmark_id = 1000
        self.labels = {}          # label -> ('table'|'figure', bookmark name)
        self.warnings = []
        self.known_labels = set()
        self.unnamed = []      # 自动补出来的、还没名字的题注
        self._list_num_id = None
        self._list_kind = None
        self._prev = None
        self._landscape = False

    def prescan(self, blocks):
        """Collect every label that will actually produce a bookmark.

        Needed because a [[ref]] may appear before its target, and because a
        style pack can disable captions entirely (a resume has no 表 1-1) --
        emitting a REF field to a bookmark that never gets written renders as
        "Error! Reference source not found" in Word."""
        for blk in blocks:
            if not blk.get('label'):
                continue
            if blk['type'] == 'heading':
                self.known_labels.add(blk['label'])
            elif blk['type'] == 'table' and (self.cfg['table'].get('caption') or {}).get('enabled', True) and blk.get('caption'):
                self.known_labels.add(blk['label'])
            elif blk['type'] == 'image' and (self.cfg['figure'].get('caption') or {}).get('enabled', True) and blk.get('caption'):
                self.known_labels.add(blk['label'])
            elif blk['type'] == 'code' and (blk.get('lang') or '').lower() == 'mermaid' \
                    and blk.get('caption') \
                    and (self.cfg['figure'].get('caption') or {}).get('enabled', True):
                # mermaid 会被渲染成图，所以它也是合法的图注引用目标
                self.known_labels.add(blk['label'])

    # -- helpers -----------------------------------------------------------

    def _runs(self, paragraph, items, size_pt, base_bold=False, cjk=None, latin=None):
        cfg = self.cfg
        cjk = cjk or cfg['fonts']['cjk']
        latin = latin or cfg['fonts']['latin']
        for kind, payload, flags in items:
            if kind == 'ref':
                if payload not in self.known_labels:
                    # Degrade to plain text rather than shipping a broken field.
                    self.warnings.append(
                        f'cross-reference [[{payload}]] has no target '
                        f'(missing {{#{payload}}}, or captions are disabled in this '
                        f'style pack) -- written as literal text')
                    r = paragraph.add_run(payload)
                    r.font.size = Pt(size_pt)
                    set_run_fonts(r, cjk, latin)
                    continue
                # Resolved against a bookmark written at the caption. \h makes
                # it a hyperlink so ctrl-click jumps to the target.
                add_field(paragraph, f'REF {self._bookmark_for(payload)} \\h',
                          cached_text=payload, size_pt=size_pt,
                          cjk_font=cjk, latin_font=latin)
                continue
            if kind == 'link':
                text, href = payload
                r = paragraph.add_run(text)
                r.font.size = Pt(size_pt)
                r.font.underline = True
                set_run_fonts(r, cjk, latin)
                continue
            r = paragraph.add_run(payload)
            r.font.size = Pt(size_pt)
            r.bold = True if flags.get('bold') else base_bold
            if flags.get('italic'):
                r.italic = True
            if flags.get('code'):
                set_run_fonts(r, cjk, 'Consolas')
            else:
                set_run_fonts(r, cjk, latin)

    def _bookmark_for(self, label):
        return f'AF_{label.replace("-", "_").replace(".", "_").replace(":", "_")}'

    def _new_paragraph(self, style):
        return self.doc.add_paragraph(style=self.doc.styles[style])

    # -- caption -----------------------------------------------------------

    def _caption(self, kind, text, label):
        """kind is 'table' or 'figure'. Emits e.g.  表 2-1 系统功能对比

        The chapter part is a STYLEREF field and the sequence part a SEQ field
        with \\s 1 -- byte for byte what Word's own Insert Caption > Include
        chapter number produces. Nothing here is a literal string, so the
        numbers stay correct after the user reorders chapters."""
        cfg = self.cfg
        cap = cfg[kind].get('caption') or {}
        if not cap.get('enabled', True):
            return None
        if not text:
            # 原文没写名字。默认还是排出题注，只有编号没有名字 —— 缺题注比
            # 缺名字严重得多：整份文档的图表编号和交叉引用都靠它。
            if not cap.get('auto_generate', True):
                return None
            text = ''
            self.unnamed.append((kind, self.counters[kind] + 1))
        self.counters[kind] += 1
        seq = self.counters[kind]
        style = S_TABLE_CAPTION if kind == 'table' else S_FIGURE_CAPTION
        p = self._new_paragraph(style)
        size = cap.get('size_pt', cfg['body']['size_pt'])
        bold = bool(cap.get('bold'))
        cjk = cap.get('cjk_font') or cfg['fonts']['cjk']
        latin = cap.get('latin_font') or cfg['fonts']['latin']
        prefix = cap.get('prefix', '表' if kind == 'table' else '图')
        seq_name = cap.get('seq_name', prefix)
        fk = {'size_pt': size, 'bold': bold, 'cjk_font': cjk, 'latin_font': latin}

        def txt(s):
            r = p.add_run(s)
            r.font.size = Pt(size)
            r.bold = bold
            set_run_fonts(r, cjk, latin)

        bid = None
        if label:
            self.bookmark_id += 1
            bid = self.bookmark_id
            open_bookmark(p, self._bookmark_for(label), bid)
            self.labels[label] = kind

        if prefix:
            txt(prefix + cap.get('prefix_sep', ' '))
        # 还没进第一章（前言、说明这类）的题注按全文序号编，否则会和第 1 章的题注撞成两个「表 1-1」
        if cap.get('scope', 'chapter') == 'chapter' and self.chapter > 0:
            if cap.get('chapter_field', 'styleref') == 'literal':
                # Literal chapter number. Loses auto-renumbering on reorder, but
                # is immune to STYLEREF \n dragging along literal text baked into
                # the heading numbering format (e.g. a lvlText of "第%1章" can
                # surface as "图 第1章-1"). Use when the heading scheme is not a
                # bare number.
                txt(str(self.chapter or 1))
            else:
                add_field(p, f'STYLEREF "Heading {cap.get("chapter_level", 1)}" \\n',
                          cached_text=str(self.chapter or 1), **fk)
            txt(cap.get('sep', '-'))
            add_field(p, f'SEQ {seq_name} \\* ARABIC \\s {cap.get("chapter_level", 1)}',
                      cached_text=str(seq), **fk)
        else:
            add_field(p, f'SEQ {seq_name} \\* ARABIC', cached_text=str(seq), **fk)

        # bookmark closes here: references resolve to "表 1-1", not the caption
        if bid is not None:
            close_bookmark(p, bid)
        if text:
            txt(cap.get('text_sep', ' ') + text)
        return p

    # -- sections ----------------------------------------------------------

    def _ensure_orientation(self, landscape):
        if landscape == self._landscape:
            return
        sec = self.doc.add_section(WD_SECTION.NEW_PAGE)
        apply_page_setup(sec, self.cfg, landscape=landscape)
        # add_section() clones the previous sectPr, which carries the body
        # section's <w:pgNumType w:start="1"/>. Left in place, every rotated
        # page would restart page numbering at 1. Drop the restart but keep the
        # format, and leave header/footer linked so numbering runs straight
        # through the rotated pages.
        pgnum = sec._sectPr.find(qn('w:pgNumType'))
        if pgnum is not None and pgnum.get(qn('w:start')) is not None:
            del pgnum.attrib[qn('w:start')]
        self._landscape = landscape

    # -- block dispatch ----------------------------------------------------

    def _normalize_punctuation(self, blocks):
        """在整块文本上做标点规范化，而不是逐个 run。

        引号要配对才能判断开闭，也要看上下文才能判断是不是中文语境 —— 拆散
        了就都判不准。代码块整体跳过。"""
        pcfg = self.cfg.get('punctuation') or {}
        wcfg = self.cfg.get('whitespace') or {}
        if not pcfg.get('enabled', True) and not wcfg.get('enabled', True):
            return
        total = Counter()

        def fix(s):
            if not s:
                return s
            out, st = normalize(s, pcfg, whitespace=wcfg)
            total.update(st)
            return out

        strip_heading_punct = (self.cfg['heading'] or {}).get(
            'no_trailing_punctuation', False)
        for blk in blocks:
            if blk['type'] in ('code', 'formula'):
                continue
            for key in ('text', 'caption'):
                if blk.get(key):
                    blk[key] = fix(blk[key])
            if strip_heading_punct and blk['type'] == 'heading':
                blk['text'], n = strip_trailing_punct(blk['text'])
                total['heading_punct'] = total.get('heading_punct', 0) + (1 if n else 0)
            if blk['type'] == 'table':
                blk['header'] = [fix(c) for c in blk['header']]
                blk['rows'] = [[fix(c) for c in row] for row in blk['rows']]
        n = sum(total.values())
        if n:
            parts = [f'引号 {total["quotes"]}', f'省略号 {total["ellipsis"]}',
                     f'破折号 {total["dashes"]}', f'全角/括号 {total["fullwidth"]}',
                     f'空格 {total["spaces"]}']
            if total.get('heading_punct'):
                parts.append(f'标题末尾标点 {total["heading_punct"]}')
            self.warnings.append(f'文字清理：{n} 处（' + '、'.join(parts) + '）')

    def _promote_headings(self, blocks):
        if not (self.cfg['heading'] or {}).get('auto_promote', True):
            return
        shift, top = promote_headings(blocks)
        if shift:
            self.warnings.append(
                f'标题层级已整体提升 {shift} 级：原文最浅的标题是 '
                f'{"#" * top}（{top} 级），已作为 Word 一级标题处理，'
                f'其余各级同步平移')

    def render_blocks(self, blocks):
        self._promote_headings(blocks)
        self._normalize_punctuation(blocks)
        self.prescan(blocks)
        for blk in blocks:
            getattr(self, f'_do_{blk["type"]}', self._do_unknown)(blk)
        return self.doc

    def _do_unknown(self, blk):
        self.warnings.append(f'unhandled block type: {blk.get("type")}')

    def _do_pagebreak(self, blk):
        p = self.doc.add_paragraph()
        p.add_run().add_break(WD_BREAK.PAGE)
        self._prev = 'pagebreak'

    def _do_heading(self, blk):
        cfg = self.cfg
        level = min(blk['level'], int(cfg['heading'].get('max_level', 5)))
        if level == 1:
            self.chapter += 1
            if (cfg['table'].get('caption') or {}).get('scope', 'chapter') == 'chapter':
                self.counters['table'] = 0
            if (cfg['figure'].get('caption') or {}).get('scope', 'chapter') == 'chapter':
                self.counters['figure'] = 0
            if (cfg.get('formula') or {}).get('scope', 'chapter') == 'chapter':
                self.counters['formula'] = 0
        p = self.doc.add_paragraph(style=self.doc.styles[f'Heading {level}'])
        spec = heading_spec(cfg, level)
        # Break unless this page is already blank. Skipping the break for
        # chapter 1 unconditionally (the old rule) assumed the first heading
        # is the first thing in the body section — false whenever front matter
        # precedes it in the same section (a 对标参照 table, a version block,
        # an abstract), which left chapter 1 stranded mid-page. `_prev` is None
        # only before the first block and 'pagebreak' right after a hard break.
        fresh_page = self._prev is None or self._prev == 'pagebreak'
        if spec.get('page_break_before') and not fresh_page:
            p.paragraph_format.page_break_before = True
        self._runs(p, parse_inline(blk['text']), spec.get('size_pt', cfg['body']['size_pt']),
                   base_bold=bool(spec.get('bold')),
                   cjk=spec.get('cjk_font'), latin=spec.get('latin_font'))
        if blk.get('label'):
            self.bookmark_id += 1
            add_bookmark(p, self._bookmark_for(blk['label']), self.bookmark_id)
        self._list_num_id = None
        self._prev = 'heading'

    def _do_p(self, blk):
        p = self._new_paragraph(S_BODY)
        self._runs(p, parse_inline(blk['text']), self.cfg['body']['size_pt'])
        self._list_num_id = None
        self._prev = 'p'

    def _do_formula(self, blk):
        """公式居中、编号右对齐，用制表位实现。

        这是 Word 里做公式编号的标准手法：一个居中制表位在版心中线，一个
        右对齐制表位在版心右边，文本写成 `\\t公式\\t(1-1)`。比用三列表格干净，
        而且公式仍然是正文的一部分，能跟着段落流动。"""
        cfg = self.cfg
        fcfg = cfg.get('formula') or {}
        self.counters['formula'] += 1
        width = cm2twips(content_width_cm(cfg, landscape=self._landscape))
        p = self._new_paragraph(S_EQUATION)
        set_first_line_indent(p, 0)
        p.alignment = ALIGN_MAP['left']
        set_tab_stops(p, [(width // 2, 'center', None), (width, 'right', None)])
        size = fcfg.get('size_pt', cfg['body']['size_pt'])
        cjk, latin = cfg['fonts']['cjk'], fcfg.get('latin_font', 'Cambria Math')

        r = p.add_run('\t' + blk['text'] + '\t')
        r.font.size = Pt(size)
        set_run_fonts(r, cjk, latin)

        if fcfg.get('numbered', True):
            num = fcfg.get('format', '（{chapter}-{seq}）')
            txt = num.replace('{chapter}', str(self.chapter or 1)) \
                     .replace('{seq}', str(self.counters['formula']))
            r = p.add_run(txt)
            r.font.size = Pt(size)
            set_run_fonts(r, cjk, cfg['fonts']['latin'])
        set_paragraph_spacing(p, before_pt=fcfg.get('space_before_pt', 6),
                              after_pt=fcfg.get('space_after_pt', 6))
        self._prev = 'formula'

    def _do_quote(self, blk):
        """Markdown 的 `>` 引用块。

        **默认按正文排。** Markdown 里的 `>` 多半只是作者想强调一段话，
        而中文公文/技术文档里没有「西式引用块」这种体裁 —— 排成左侧竖线 +
        灰底 + 缩进，夹在满页宋体正文中间非常突兀，而且和「首行缩进两字符」
        的规范直接冲突。真要引用别人的话，中文的做法是加引号写在正文里。

        需要保留引用块样式：`--set quote.as_body=false`。
        """
        qcfg = self.cfg.get('quote') or {}
        if qcfg.get('as_body', True):
            p = self._new_paragraph(S_BODY)
            self._runs(p, parse_inline(blk['text']), self.cfg['body']['size_pt'])
            self._prev = 'body'
            return
        p = self._new_paragraph(S_QUOTE)
        self._runs(p, parse_inline(blk['text']),
                   qcfg.get('size_pt', self.cfg['body']['size_pt']))
        self._prev = 'quote'

    def _do_code(self, blk):
        # Mermaid 代码块渲染成图片，走和普通图片一样的居中 + 图注编号
        if (blk.get('lang') or '').lower() == 'mermaid' and \
                (self.cfg.get('mermaid') or {}).get('enabled', True):
            if self._render_mermaid(blk):
                return

        lines = blk['lines']
        for i, line in enumerate(lines):
            p = self._new_paragraph(S_CODE)
            _code_shading(p, self.cfg, first=(i == 0), last=(i == len(lines) - 1))
            r = p.add_run(line if line.strip() else ' ')
            set_run_fonts(r, self.cfg['fonts']['cjk'],
                          (self.cfg.get('code') or {}).get('latin_font', 'Consolas'))
        self._prev = 'code'

    def _render_mermaid(self, blk):
        from .mermaid import render as render_mermaid
        mcfg = self.cfg.get('mermaid') or {}
        code = '\n'.join(blk['lines'])
        try:
            # 图内字号从配置来，默认比正文小半号 —— 图里的字和正文一样大
            # 会显得图很「吵」，而中文文档的惯例是图内文字小一号。
            body_pt = float(self.cfg['body']['size_pt'])
            path, backend, warn = render_mermaid(
                code, self._mermaid_dir(), prefer=mcfg.get('backend'),
                font_pt=float(mcfg.get('font_pt') or max(8, body_pt - 1.5)),
                dpi=float(mcfg.get('dpi') or 192))
        except Exception as e:                     # noqa: BLE001
            self.warnings.append(f'Mermaid 渲染失败，按代码块输出：{e}')
            return False
        if not path:
            self.warnings.append(f'Mermaid 未渲染：{warn}')
            return False
        self.warnings.append(f'Mermaid 已渲染（{backend}）')
        self._do_image({'type': 'image', 'src': str(path),
                        'caption': blk.get('caption'), 'label': blk.get('label')})
        return True

    def _mermaid_dir(self):
        import tempfile
        if not hasattr(self, '_mmdir'):
            self._mmdir = tempfile.mkdtemp(prefix='af-mermaid-')
        return self._mmdir

    def _do_list_item(self, blk):
        cfg = self.cfg
        ordered = blk.get('ordered', True)
        key = 'levels' if ordered else 'bullet_levels'
        levels = cfg['list'].get(key) or []
        if not levels:
            return self._do_p(blk)
        level = min(blk['level'], len(levels) - 1)
        if not ordered:
            end = cfg['list'].get('bullet_end_punct')
            if end:
                fixed, changed = unify_list_ending(blk['text'], end)
                if changed:
                    blk['text'] = fixed
                    self.counters['list_endings_unified'] = \
                        self.counters.get('list_endings_unified', 0) + 1
        abstract = self.ids['list_abstract_id' if ordered else 'bullet_abstract_id']
        styles = S_LIST if ordered else S_BULLET

        # 一段连续的同类列表共用一个 numId；换一种（有序↔无序）或中间被其他
        # 内容打断，都要换新的 numId 并显式 startOverride，否则会接着上一段数。
        if self._prev != 'list_item' or self._list_kind != ordered or self._list_num_id is None:
            self._list_num_id = self.ids['numfac'].instance(
                abstract, restart_levels=list(range(len(levels))))
            self._list_kind = ordered
        style = styles[min(level, len(styles) - 1)]
        p = self._new_paragraph(style)
        self._runs(p, parse_inline(blk['text']), cfg['list'].get('size_pt', cfg['body']['size_pt']))
        apply_numpr(p, self._list_num_id, level)
        self._prev = 'list_item'

    def _do_table(self, blk):
        cfg, tcfg = self.cfg, self.cfg['table']
        cap_cfg = tcfg.get('caption') or {}
        auto_ls = (tcfg.get('landscape_if_cols_over') or 0)
        want_ls = bool(blk.get('landscape')) or (auto_ls and len(blk['header']) > auto_ls)
        self._ensure_orientation(bool(want_ls))

        if cap_cfg.get('position', 'above') == 'above':
            self._caption('table', blk.get('caption'), blk.get('label'))

        header, rows = blk['header'], blk['rows']
        ncols = len(header)
        width = ncols and max(len(r) for r in ([header] + rows)) or ncols
        table = self.doc.add_table(rows=1 + len(rows), cols=width)
        set_table_borders(table, mode=tcfg.get('border', 'grid'),
                          outer_sz=tcfg.get('border_sz', 4),
                          inner_sz=tcfg.get('inner_border_sz', tcfg.get('border_sz', 4)))
        set_table_width_pct(table, tcfg.get('width_pct', 100))
        if tcfg.get('repeat_header', True):
            repeat_header_row(table.rows[0])

        aligns = blk.get('aligns') or [None] * width
        default_align = tcfg.get('align', 'center')

        def fill(cell, text, style, align):
            cell_valign(cell, tcfg.get('valign', 'center'))
            para = cell.paragraphs[0]
            para.style = self.doc.styles[style]
            para.alignment = ALIGN_MAP.get(align or default_align)
            set_first_line_indent(para, 0)
            # Header falls back to the body-cell size, not the document body
            # size -- `header` is usually just {"bold": true}, and the old
            # `header or text` chain never reached `text` because that dict is
            # truthy, so headers silently rendered a size larger than the cells.
            size = (tcfg.get('text') or {}).get('size_pt')
            if style == S_TABLE_HEADER:
                size = (tcfg.get('header') or {}).get('size_pt') or size
            self._runs(para, parse_inline(text), size or cfg['body']['size_pt'],
                       base_bold=(style == S_TABLE_HEADER and bool((tcfg.get('header') or {}).get('bold', True))))

        for c in range(width):
            fill(table.rows[0].cells[c], header[c] if c < len(header) else '',
                 S_TABLE_HEADER, aligns[c] if c < len(aligns) else None)
        for ri, row in enumerate(rows):
            if tcfg.get('cant_split', True):
                set_row_cant_split(table.rows[ri + 1])
            for c in range(width):
                fill(table.rows[ri + 1].cells[c], row[c] if c < len(row) else '',
                     S_TABLE_TEXT, aligns[c] if c < len(aligns) else None)
        if tcfg.get('border') == 'three_line':
            set_row_bottom_border(table.rows[0], sz=tcfg.get('border_sz', 4) * 2)

        if cap_cfg.get('position', 'above') == 'below':
            self._caption('table', blk.get('caption'), blk.get('label'))
        # two adjacent tables with nothing between them merge into one in Word
        self.doc.add_paragraph(style=self.doc.styles[S_BODY])
        # A rotated page is for the wide table only -- go straight back to
        # portrait so the following text does not inherit the rotation.
        if want_ls:
            self._ensure_orientation(False)
        self._prev = 'table'

    def _do_image(self, blk):
        cfg, fcfg = self.cfg, self.cfg['figure']
        cap_cfg = fcfg.get('caption') or {}
        src = blk['src']
        path = Path(src)
        if not path.is_absolute():
            path = (self.md_dir / src).resolve()

        if cap_cfg.get('position', 'below') == 'above':
            self._caption('figure', blk.get('caption'), blk.get('label'))

        # 宽和高都要约束。只管宽度的话，竖长的图（流程图最常见）缩到版心宽度
        # 之后高度可能超过一整页 —— 图会独占一页，图注被挤到下一页去，看起来
        # 像是图注丢了。默认最高占版心的 82%，剩下的留给图注和上下文。
        max_w = content_width_cm(cfg, landscape=self._landscape) * \
            (fcfg.get('max_width_pct', 100) / 100.0)
        max_h = content_height_cm(cfg, landscape=self._landscape) * \
            (fcfg.get('max_height_pct', 82) / 100.0)
        width, height = Cm(max_w), None
        if path.exists():
            # 尺寸探测走 engine.imagesize：装了 Pillow 用 Pillow，没装用内置的
            # 纯 Python 解析器。这样 Pillow 就不是必需依赖了。
            nat = size_cm(str(path))
            if nat:
                nat_w, nat_h = nat
                if nat_w > 0 and nat_h > 0:
                    scale = min(max_w / nat_w, max_h / nat_h, 1.0)
                    width = Cm(nat_w * scale)
                    height = Cm(nat_h * scale)
        # 居中、无缩进、段前后留白全部由 AF Figure 样式承担，和 reflow 走同一套
        p = self._new_paragraph(S_FIGURE)
        if path.exists():
            if height is not None:
                p.add_run().add_picture(str(path), width=width, height=height)
            else:
                p.add_run().add_picture(str(path), width=width)
        else:
            r = p.add_run(f'[缺失图片 missing image: {src}]')
            set_run_fonts(r, cfg['fonts']['cjk'], cfg['fonts']['latin'])
            self.warnings.append(f'image not found: {src}')

        if cap_cfg.get('position', 'below') == 'below':
            self._caption('figure', blk.get('caption'), blk.get('label'))
        self._prev = 'image'


# --------------------------------------------------------------------------
# Front matter
# --------------------------------------------------------------------------

def _line_pt(spec, cfg, factor):
    """一段占多高（磅）。行距是「多倍」时 Word 拿单倍行高去乘，单倍行高又比
    字号大一点 —— factor 就是这个"一点"，不同字体不一样，可在风格包里调。"""
    size = spec.get('size_pt', cfg['body']['size_pt'])
    spacing = spec.get('line_spacing', cfg['body'].get('line_spacing', 1.0)) or 1.0
    return size * spacing * factor


def _cover(doc, meta, cfg):
    """封面：标题上方固定空几行，单位和日期贴着页面底部。

    中间的空行数是算出来的，不是写死的 —— 写死的话标题一长换行，底下的单位
    日期就被顶到第二页去了。"""
    cover = cfg.get('cover') or {}
    if not cover.get('enabled', True):
        return False
    # 没有标题就不出封面：只剩单位和日期的一页纸不叫封面
    if cover.get('require_title') and not meta.get('title'):
        return False
    if not [k for k in ('title', 'subtitle', 'org', 'date') if meta.get(k)]:
        return False

    meta_spec = cover.get('meta') or {}
    title_spec = cover.get('title') or {}
    sub_spec = cover.get('subtitle') or {}
    factor = float(cover.get('line_factor', 1.18))
    fonts = cfg['fonts']

    def blank(n=1):
        for _ in range(int(n)):
            doc.add_paragraph(style=doc.styles[S_COVER_META])

    def line(text, style, spec):
        p = doc.add_paragraph(style=doc.styles[style])
        r = p.add_run(text)
        set_run_fonts(r, spec.get('cjk_font') or fonts['cjk'],
                      spec.get('latin_font') or fonts['latin'])
        return p

    top = int(cover.get('top_blank_lines', 3))
    bottom = cover.get('bottom_blank_lines')
    bottom = 1 if bottom is None else int(bottom)

    blank(top)
    if meta.get('title'):
        line(meta['title'], S_COVER_TITLE, title_spec)
    if meta.get('subtitle'):
        line(meta['subtitle'], S_COVER_SUBTITLE, sub_spec)

    date_text = meta.get('date')
    if date_text and (cover.get('date_format') == 'cn'):
        date_text = normalize_cover_date(date_text)
    tail = [t for t in (meta.get('org'), date_text) if t]
    if not tail:
        return True

    # 单位和日期钉在版心底部。不用「填 N 个空行」去凑：行高取决于字体的
    # ascent+descent，实测同一份配置在不同字体下差了 20%，标题一换行更是全错。
    width = int(content_width_cm(cfg) / 2.54 * 1440)
    for t in tail:
        anchor_to_bottom(line(t, S_COVER_META, meta_spec), width)
    for _ in range(bottom):          # 日期距底部留出的空行，同属一个框
        anchor_to_bottom(doc.add_paragraph(style=doc.styles[S_COVER_META]), width)
    return True


def _toc(doc, cfg, after_cover):
    toc = cfg.get('toc') or {}
    if not toc.get('enabled', True):
        return False
    # 封面之后不需要手动分页符：封面自成一节，节本身就换页了
    if toc.get('title'):
        p = doc.add_paragraph(style=doc.styles[S_TOC_TITLE])
        r = p.add_run(toc['title'])
        set_run_fonts(r, (toc.get('title_style') or {}).get('cjk_font') or cfg['fonts']['cjk'],
                      cfg['fonts']['latin'])
    p = doc.add_paragraph()
    switches = f'\\o "1-{int(toc.get("levels", 3))}" \\h \\z \\u'
    add_field(p, f'TOC {switches}',
              cached_text=toc.get('placeholder',
                                  '目录将在 Word 中生成：全选后按 F9 更新域 / '
                                  'Select all and press F9 in Word to build this table of contents.'),
              size_pt=(toc.get('entry_style') or {}).get('size_pt', cfg['body']['size_pt']),
              cjk_font=cfg['fonts']['cjk'], latin_font=cfg['fonts']['latin'])
    return True


def build_document(meta, blocks, cfg, md_dir='.'):
    r = Renderer(cfg, md_dir=md_dir)
    doc = r.doc
    pn = cfg.get('page_number') or {}

    # 三节：封面 / 目录 / 正文。分开的唯一理由是页码——封面不编号，目录从
    # Ⅰ 重新起，正文从 1 重新起。挤在一节里做不到，w:pgNumType 是节的属性。
    sec1 = doc.sections[0]
    apply_page_setup(sec1, cfg)
    blank_footer(sec1)

    has_cover = _cover(doc, meta, cfg)
    if has_cover:
        if not pn.get('cover_numbered', True):
            blank_footer(sec1)
        toc_sec = doc.add_section(WD_SECTION.NEW_PAGE)
        apply_page_setup(toc_sec, cfg)
    else:
        toc_sec = sec1

    has_toc = _toc(doc, cfg, has_cover)

    front_fmt = pn.get('front_matter_format')
    if has_toc and front_fmt and pn.get('enabled', True):
        # 目录用自己的一套页码（Ⅰ Ⅱ Ⅲ），从目录第一页起算
        set_page_number_footer(toc_sec, cfg, numfmt=None)
        set_page_numbering(toc_sec, start=int(pn.get('front_matter_start', 1)),
                           fmt=front_fmt)
    elif has_cover:
        blank_footer(toc_sec)

    if has_cover or has_toc:
        body_sec = doc.add_section(WD_SECTION.NEW_PAGE)
        apply_page_setup(body_sec, cfg)
    else:
        body_sec = sec1
    if pn.get('enabled', True):
        set_page_number_footer(body_sec, cfg)
        set_page_numbering(body_sec, start=int(pn.get('start', 1)), fmt='decimal')
    else:
        blank_footer(body_sec)
    set_chapter_header(body_sec, cfg)

    # 奇偶页不同的页脚会让偶数页丢页码（几乎没人定义过偶数页页脚）
    set_even_odd_headers(doc, False)

    r.render_blocks(blocks)

    # 列表父项和它的下级子项之间不许分页 —— 子项被甩到下一页开头，
    # 读者不知道那几条属于谁。和 reflow 走同一个函数，两条路一致。
    from reflow import keep_list_parent_with_children
    keep_list_parent_with_children(doc, cfg, {})

    set_updatefields(doc)
    if r.unnamed:
        which = '、'.join(f'{"表" if k == "table" else "图"} {n}'
                          for k, n in r.unnamed[:8])
        more = f' 等 {len(r.unnamed)} 处' if len(r.unnamed) > 8 else ''
        r.warnings.append(
            f'有 {len(r.unnamed)} 个表/图原文没写名字，已按顺序补了编号但名字是空的'
            f'（{which}{more}）。在 Markdown 里表格上方加一行 `Table: 名字`、'
            f'图片上方加一行 `Figure: 名字` 就能补上。')
    return doc, r.warnings
