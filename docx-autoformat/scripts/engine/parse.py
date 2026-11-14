# -*- coding: utf-8 -*-
"""A deliberately narrow Markdown subset.

This is not a general Markdown parser and should not become one. Auto-numbered
headings, chapter-scoped captions and TOC fields cannot be inferred reliably
from arbitrary Markdown structure, so the input grammar is constrained until
every construct maps unambiguously onto exactly one Word feature.

See references/markdown_conventions.md for the user-facing description."""

import re

HEADING_RE = re.compile(r'^(#{1,9})\s+(.*\S)\s*$')
# 有序和无序**分开**：它们在中文规范里是两种东西 —— 无序用圆点，有序用
# （1）/ 1）/ ① 这套编号。但同一类里，作者写的具体序号一律丢弃重新生成，
# 所以源文件里跳号、写错都没关系。
BULLET_RE = re.compile(r'^(\s*)[-*+•·]\s+(.*\S)\s*$')
ORDERED_RE = re.compile(r'^(\s*)(?:\d+[.)]|[（(]\d+[）)]|[①-⑳])\s*(.*\S)\s*$')
IMAGE_RE = re.compile(r'^!\[([^\]]*)\]\(([^)]+)\)\s*$')
TABLE_CAPTION_RE = re.compile(r'^(?:Table|表)\s*[:：]\s*(\S.*)$', re.IGNORECASE)
FIGURE_CAPTION_RE = re.compile(r'^(?:Figure|图)\s*[:：]\s*(\S.*)$', re.IGNORECASE)
TABLE_ROW_RE = re.compile(r'^\s*\|(.+)\|\s*$')
TABLE_SEP_RE = re.compile(r'^\s*\|?[\s:|-]*-[\s:|-]*$')
FENCE_RE = re.compile(r'^\s*```+\s*(\w*)\s*$')
QUOTE_RE = re.compile(r'^\s*>\s?(.*)$')
PAGEBREAK_RE = re.compile(r'^\s*(?:<!--\s*pagebreak\s*-->|\\pagebreak|\*\*\*+)\s*$',
                          re.IGNORECASE)
LANDSCAPE_RE = re.compile(r'^\s*<!--\s*landscape\s*-->\s*$', re.IGNORECASE)
# {#label} anywhere in a caption declares a cross-reference target
LABEL_RE = re.compile(r'\s*\{#([A-Za-z0-9_\-:.]+)\}\s*')


def parse_frontmatter(lines):
    meta = {}
    if lines and lines[0].strip() in ('---', '+++'):
        fence = lines[0].strip()
        for i in range(1, len(lines)):
            if lines[i].strip() == fence:
                return meta, lines[i + 1:]
            m = re.match(r'^([\w.-]+)\s*:\s*(.*)$', lines[i])
            if m:
                meta[m.group(1).strip()] = m.group(2).strip().strip('"\'')
        return meta, lines[1:]
    return meta, lines


def split_table_row(line):
    line = line.strip()
    if line.startswith('|'):
        line = line[1:]
    if line.endswith('|'):
        line = line[:-1]
    # allow escaped pipes inside cells
    parts, cur, esc = [], '', False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == '\\':
            esc = True
        elif ch == '|':
            parts.append(cur)
            cur = ''
        else:
            cur += ch
    parts.append(cur)
    return [c.strip() for c in parts]


def _pop_label(text):
    m = LABEL_RE.search(text)
    if not m:
        return text.strip(), None
    return (text[:m.start()] + text[m.end():]).strip(), m.group(1)


def parse_markdown(text):
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    meta, lines = parse_frontmatter(lines)
    blocks = []
    i, n = 0, len(lines)
    pending_table_caption = None
    pending_figure_caption = None
    pending_landscape = False

    while i < n:
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        if PAGEBREAK_RE.match(line):
            blocks.append({'type': 'pagebreak'})
            i += 1
            continue

        if LANDSCAPE_RE.match(line):
            pending_landscape = True
            i += 1
            continue

        m = FENCE_RE.match(line)
        if m:
            lang = m.group(1)
            body, j = [], i + 1
            while j < n and not FENCE_RE.match(lines[j]):
                body.append(lines[j])
                j += 1
            blk = {'type': 'code', 'lang': lang, 'lines': body}
            # mermaid 块会被渲染成图，所以它也能用前一行的 Figure: 当图注
            if lang.lower() == 'mermaid' and pending_figure_caption:
                cap, lbl = _pop_label(pending_figure_caption)
                blk['caption'], blk['label'] = cap or None, lbl
                pending_figure_caption = None
            blocks.append(blk)
            i = j + 1
            continue

        # 块级公式：$$ ... $$
        if line.strip() == '$$':
            body, j = [], i + 1
            while j < n and lines[j].strip() != '$$':
                body.append(lines[j])
                j += 1
            blocks.append({'type': 'formula', 'text': '\n'.join(body).strip()})
            i = j + 1
            continue

        m = HEADING_RE.match(line)
        if m:
            txt, label = _pop_label(m.group(2))
            blocks.append({'type': 'heading', 'level': len(m.group(1)),
                           'text': txt, 'label': label})
            i += 1
            continue

        m = QUOTE_RE.match(line)
        if m:
            body, j = [m.group(1)], i + 1
            while j < n and QUOTE_RE.match(lines[j]):
                body.append(QUOTE_RE.match(lines[j]).group(1))
                j += 1
            blocks.append({'type': 'quote', 'text': ' '.join(x.strip() for x in body if x.strip())})
            i = j
            continue

        m = TABLE_CAPTION_RE.match(line)
        if m:
            pending_table_caption = m.group(1).strip()
            i += 1
            continue

        m = FIGURE_CAPTION_RE.match(line)
        if m:
            pending_figure_caption = m.group(1).strip()
            i += 1
            continue

        m = IMAGE_RE.match(line)
        if m:
            alt, src = m.group(1).strip(), m.group(2).strip()
            raw = pending_figure_caption if pending_figure_caption else alt
            caption, label = _pop_label(raw or '')
            blocks.append({'type': 'image', 'src': src,
                           'caption': caption or None, 'label': label})
            pending_figure_caption = None
            i += 1
            continue

        if TABLE_ROW_RE.match(line):
            tl = [line]
            j = i + 1
            while j < n and TABLE_ROW_RE.match(lines[j]):
                tl.append(lines[j])
                j += 1
            if len(tl) >= 2 and TABLE_SEP_RE.match(tl[1]):
                caption, label = _pop_label(pending_table_caption or '')
                aligns = []
                for spec in split_table_row(tl[1]):
                    s = spec.strip()
                    if s.startswith(':') and s.endswith(':'):
                        aligns.append('center')
                    elif s.endswith(':'):
                        aligns.append('right')
                    elif s.startswith(':'):
                        aligns.append('left')
                    else:
                        aligns.append(None)
                blocks.append({'type': 'table',
                               'header': split_table_row(tl[0]),
                               'rows': [split_table_row(x) for x in tl[2:]],
                               'aligns': aligns,
                               'caption': caption or None,
                               'label': label,
                               'landscape': pending_landscape})
                pending_table_caption = None
                pending_landscape = False
                i = j
                continue

        m = BULLET_RE.match(line)
        if m:
            blocks.append({'type': 'list_item', 'ordered': False,
                           'indent': len(m.group(1).expandtabs(4)),
                           'text': m.group(2).strip()})
            i += 1
            continue

        m = ORDERED_RE.match(line)
        if m:
            blocks.append({'type': 'list_item', 'ordered': True,
                           'indent': len(m.group(1).expandtabs(4)),
                           'text': m.group(2).strip()})
            i += 1
            continue

        blocks.append({'type': 'p', 'text': line.strip()})
        i += 1

    _assign_list_levels(blocks)
    return meta, blocks


def promote_headings(blocks):
    """把最浅的标题层级提升到一级，其余同步平移。返回 (提升了几级, 原最浅级)。

    很多 Markdown 并不从 `#` 开始：大模型输出常把 `#` 留给文档标题、正文从
    `##` 起；从别处复制的片段可能整段是 `###`。照字面映射的话，这些文档在
    Word 里就没有一级标题 —— 目录塌陷、章节编号从 1.1 开始、一级标题的分页
    和字号规则全部落空。

    只平移不压平：`##` `###` `#####` 提升后是 1 / 2 / 4，中间的空档保留原样，
    因为那可能是作者有意的层级（要不要补平交给 check.py 提示）。"""
    levels = [b['level'] for b in blocks if b['type'] == 'heading']
    if not levels:
        return 0, 0
    top = min(levels)
    if top <= 1:
        return 0, top
    for b in blocks:
        if b['type'] == 'heading':
            b['level'] -= top - 1
    return top - 1, top


def _assign_list_levels(blocks):
    """Turn raw indent widths into 0-based nesting levels.

    Counting spaces and dividing by a fixed unit is wrong: authors use 2, 3 or
    4 spaces, tabs, or whatever their editor produced, and a hard-coded unit
    silently flattens or over-nests the list. Instead each contiguous list
    block gets its own indent stack, so only the RELATIVE ordering of indents
    matters and any consistent style works."""
    stack = []
    kind = None
    for blk in blocks:
        if blk['type'] != 'list_item':
            stack, kind = [], None
            continue
        # 有序切无序（或反过来）视为新列表，各自从头缩进计层
        if blk.get('ordered') != kind:
            stack, kind = [], blk.get('ordered')
        indent = blk.pop('indent', 0)
        while stack and indent < stack[-1]:
            stack.pop()
        if not stack or indent > stack[-1]:
            stack.append(indent)
        blk['level'] = len(stack) - 1


# --------------------------------------------------------------------------
# Inline markup
# --------------------------------------------------------------------------

# Order matters: bold before italic so ** is not eaten by *.
INLINE_RE = re.compile(
    r'(\*\*\*(?P<bi>.+?)\*\*\*)'
    r'|(\*\*(?P<b>.+?)\*\*)'
    r'|(\*(?P<i>[^*]+?)\*)'
    r'|(`(?P<code>[^`]+?)`)'
    r'|(\[\[(?P<ref>[A-Za-z0-9_\-:.]+)\]\])'
    r'|(\[(?P<ltext>[^\]]+)\]\((?P<lhref>[^)]+)\))'
)


def parse_inline(text):
    """-> list of ('text'|'ref'|'link', payload, {bold, italic, code})"""
    out, pos = [], 0
    for m in INLINE_RE.finditer(text):
        if m.start() > pos:
            out.append(('text', text[pos:m.start()], {}))
        if m.group('bi') is not None:
            out.append(('text', m.group('bi'), {'bold': True, 'italic': True}))
        elif m.group('b') is not None:
            out.append(('text', m.group('b'), {'bold': True}))
        elif m.group('i') is not None:
            out.append(('text', m.group('i'), {'italic': True}))
        elif m.group('code') is not None:
            out.append(('text', m.group('code'), {'code': True}))
        elif m.group('ref') is not None:
            out.append(('ref', m.group('ref'), {}))
        else:
            out.append(('link', (m.group('ltext'), m.group('lhref')), {}))
        pos = m.end()
    if pos < len(text):
        out.append(('text', text[pos:], {}))
    return out
