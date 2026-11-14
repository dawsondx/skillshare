# -*- coding: utf-8 -*-
"""Reading an existing .docx: resolve effective formatting, then classify
each paragraph into a role (heading / body / list / caption / ...).

Both inspect.py (derive a style pack from a reference document) and reflow.py
(restyle a messy document) depend on this. Documents produced by humans are
hostile input:

  * formatting is usually DIRECT, not styles -- everything claims to be
    "Normal" while looking like a heading
  * the same logical level is formatted inconsistently across the document
  * headings carry hand-typed numbers ("1.1 建设目标")
  * list markers are literal characters, not numbering definitions

So nothing here trusts a single paragraph. Baselines come from frequency
voting across the whole document, and a paragraph is only called a heading if
several independent signals agree.
"""

import re
from collections import Counter, defaultdict

from docx.oxml.ns import qn

# ---------------------------------------------------------------------------
# Text patterns
# ---------------------------------------------------------------------------

NUM_PREFIX_PATTERNS = [
    # "1 " / "1.2 " / "1.2.3 " / "1.2.3."
    (re.compile(r'^\s*(\d+(?:\.\d+)*)\.?[ 　\t]*'), 'decimal_dotted'),
    # "第1章" / "第一章" / "第 1 节"
    (re.compile(r'^\s*第\s*([0-9]+|[一二三四五六七八九十百]+)\s*[章节篇部分][ 　\t]*'), 'chapter_cn'),
    # "一、" / "（一）"
    (re.compile(r'^\s*[（(]?([一二三四五六七八九十百]+)[）)、.][ 　\t]*'), 'cn_counting'),
    # "1)" / "(1)" / "1、"
    (re.compile(r'^\s*[（(]?(\d+)[）).、][ 　\t]*'), 'decimal_paren'),
]

# 无序符号收得宽一些：粘贴进来的 Word 项目符号会变成私用区的 \uf0b7 / \uf0a7，
# 手打的多半是 ● ○ ■ ◆，Markdown 是 - * +。少收一个就会被当成正文。
BULLET_CHARS = '⚫•▪·・◦●○■◇◆★☆\uf0b7\uf0a7\uf076'
# `\d+.` 收得最紧：两位以内、后面不能再跟数字 —— 否则「1.5 倍行距」
# 「2026.10 月完成」会被当成列表项。真实文档里这两种误伤非常常见。
LIST_MARKER_RE = re.compile(
    r'^\s*(?:[（(]\s*\d+\s*[）)]|\d+\s*[）)]|[①-⑳]'
    r'|\d{1,2}\s*[.．]\s*(?=[^\d\s])'
    r'|[' + BULLET_CHARS + r']\s*|[o\-*+]\s)')
CAPTION_RE = re.compile(r'^\s*(表|图|Table|Figure|Tab\.|Fig\.)\s*[\d一二三四五六七八九十]')
CJK_RE = re.compile(r'[㐀-鿿豈-﫿぀-ヿ]')

# Headings are short. A "heading" three lines long is a paragraph in bold.
MAX_HEADING_CHARS = 40

# 「1.1」「2.3.4」—— 多级编号不会和列表项混淆，单级的「1.」会。
MULTI_LEVEL_NUM = re.compile(r'^\s*\d+\.\d')
# 「短标签：内容」。冒号出现得越早越像标签；给到 18 字，超过就多半是正文里
# 的一个冒号了。
LABEL_COLON = re.compile(r'^[^：:。！？\n]{1,18}[：:]\S')


def strip_number_prefix(text):
    """-> (clean_text, matched_prefix, kind). Leaves text alone if nothing matches."""
    for rx, kind in NUM_PREFIX_PATTERNS:
        m = rx.match(text)
        if m and m.end() < len(text):
            rest = text[m.end():].strip()
            if rest:
                return rest, m.group(0), kind
    return text, '', None


# ---------------------------------------------------------------------------
# Effective formatting
# ---------------------------------------------------------------------------

def _half_pt(el, tag):
    n = el.find(qn(tag)) if el is not None else None
    if n is None:
        return None
    v = n.get(qn('w:val'))
    return float(v) / 2 if v else None


def _on(el, tag):
    """Word booleans: absent -> None, present with no w:val -> True."""
    if el is None:
        return None
    n = el.find(qn(tag))
    if n is None:
        return None
    v = n.get(qn('w:val'))
    return v not in ('0', 'false', 'off')


class StyleResolver:
    """Resolves a paragraph's effective properties through the style chain.

    Word's cascade is docDefaults -> basedOn chain -> style -> direct
    formatting. Reading only direct formatting misses documents built properly;
    reading only styles misses documents built by hand. Both are common."""

    def __init__(self, doc):
        self.doc = doc
        self.styles = {}
        for st in doc.styles.element.findall(qn('w:style')):
            sid = st.get(qn('w:styleId'))
            if sid:
                self.styles[sid] = st
        self.default_rPr = None
        self.default_pPr = None
        dd = doc.styles.element.find(qn('w:docDefaults'))
        if dd is not None:
            rdef = dd.find(qn('w:rPrDefault'))
            if rdef is not None:
                self.default_rPr = rdef.find(qn('w:rPr'))
            pdef = dd.find(qn('w:pPrDefault'))
            if pdef is not None:
                self.default_pPr = pdef.find(qn('w:pPr'))
        self._cache = {}

    def _chain(self, style_id):
        """style, then its basedOn parent, ... (nearest first)"""
        if style_id in self._cache:
            return self._cache[style_id]
        out, seen, cur = [], set(), style_id
        while cur and cur in self.styles and cur not in seen:
            seen.add(cur)
            st = self.styles[cur]
            out.append(st)
            based = st.find(qn('w:basedOn'))
            cur = based.get(qn('w:val')) if based is not None else None
        self._cache[style_id] = out
        return out

    def effective(self, p):
        """-> dict of the properties we care about."""
        pPr = p._p.find(qn('w:pPr'))
        style_id = None
        if pPr is not None:
            ps = pPr.find(qn('w:pStyle'))
            if ps is not None:
                style_id = ps.get(qn('w:val'))

        # nearest-first: direct, then style chain, then doc defaults
        rprs = []
        pprs = []
        if pPr is not None:
            rprs.append(pPr.find(qn('w:rPr')))
            pprs.append(pPr)
        runs = [r for r in p._p.findall(qn('w:r'))]
        for r in runs[:4]:
            rprs.append(r.find(qn('w:rPr')))
        for st in self._chain(style_id):
            rprs.append(st.find(qn('w:rPr')))
            pprs.append(st.find(qn('w:pPr')))
        rprs.append(self.default_rPr)
        pprs.append(self.default_pPr)
        rprs = [x for x in rprs if x is not None]
        pprs = [x for x in pprs if x is not None]

        def first_rpr(fn):
            for el in rprs:
                v = fn(el)
                if v is not None:
                    return v
            return None

        def first_ppr(fn):
            for el in pprs:
                v = fn(el)
                if v is not None:
                    return v
            return None

        def font_attr(attr):
            """中西文字体要分开各找各的。

            原来一个函数同时返回 (eastAsia, ascii)，在级联里遇到第一个**带
            rFonts 的层**就停 —— 哪怕那层只写了 ascii。于是「段落标记的 rPr 里
            有个 rFonts 但没写 eastAsia」这种极常见的情况，会让整条级联下面
            样式里的 eastAsia 全部读不到，check.py 误报「没设中文字体」，
            分类器也拿不到中文字体做判断。"""
            def get(el):
                f = el.find(qn('w:rFonts'))
                return f.get(qn(attr)) if f is not None else None
            return get

        def jc(el):
            n = el.find(qn('w:jc'))
            return n.get(qn('w:val')) if n is not None else None

        def spacing(el):
            n = el.find(qn('w:spacing'))
            if n is None:
                return None
            return (n.get(qn('w:line')), n.get(qn('w:lineRule')),
                    n.get(qn('w:before')), n.get(qn('w:after')),
                    n.get(qn('w:beforeLines')), n.get(qn('w:afterLines')))

        def indent(el):
            n = el.find(qn('w:ind'))
            if n is None:
                return None
            return (n.get(qn('w:firstLineChars')), n.get(qn('w:firstLine')),
                    n.get(qn('w:leftChars')), n.get(qn('w:left')))

        def outline(el):
            n = el.find(qn('w:outlineLvl'))
            return int(n.get(qn('w:val'))) if n is not None else None

        ea_ascii = (first_rpr(font_attr('w:eastAsia')),
                    first_rpr(font_attr('w:ascii')))
        text = ''.join(t.text or '' for t in p._p.iter(qn('w:t')))
        numpr = numpr_id = None
        for el in pprs:
            n = el.find(qn('w:numPr'))
            if n is not None:
                ilvl = n.find(qn('w:ilvl'))
                nid = n.find(qn('w:numId'))
                numpr = int(ilvl.get(qn('w:val'))) if ilvl is not None else 0
                numpr_id = nid.get(qn('w:val')) if nid is not None else None
                break

        # 制表符在 XML 里是 <w:tab/> 元素，不是 w:t 里的字符，所以上面拼出来的
        # text 里根本看不到它 —— 必须单独查，而且只查 run 里的，pPr 的
        # <w:tabs><w:tab/> 是制表位定义，不是内容。
        has_tab = any(r.find(qn('w:tab')) is not None for r in p._p.iter(qn('w:r')))

        has_image = (next(p._p.iter(qn('w:drawing')), None) is not None
                     or next(p._p.iter(qn('w:pict')), None) is not None
                     or next(p._p.iter(qn('w:object')), None) is not None)

        return {
            'text': text,
            'has_image': has_image,
            'has_tab': has_tab,
            'style_id': style_id,
            'style_name': p.style.name if p.style is not None else None,
            'size_pt': first_rpr(lambda e: _half_pt(e, 'w:sz')),
            'bold': first_rpr(lambda e: _on(e, 'w:b')),
            'italic': first_rpr(lambda e: _on(e, 'w:i')),
            'cjk_font': ea_ascii[0],
            'latin_font': ea_ascii[1],
            'align': first_ppr(jc),
            'spacing': first_ppr(spacing),
            'indent': first_ppr(indent),
            'outline': first_ppr(outline),
            'numpr_level': numpr,
            'numpr_id': numpr_id,
            'len': len(text.strip()),
        }


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------

def profile(doc, resolver=None):
    """Whole-document statistics used as the baseline for classification."""
    resolver = resolver or StyleResolver(doc)
    feats = [resolver.effective(p) for p in doc.paragraphs]
    sizes = Counter()
    cjk_fonts = Counter()
    latin_fonts = Counter()
    for f in feats:
        if f['len'] < 10:
            continue                      # short lines skew the body baseline
        if f['size_pt']:
            sizes[f['size_pt']] += f['len']
        if f['cjk_font']:
            cjk_fonts[f['cjk_font']] += f['len']
        if f['latin_font']:
            latin_fonts[f['latin_font']] += f['len']
    body_size = sizes.most_common(1)[0][0] if sizes else 12.0
    return {
        'feats': feats,
        'resolver': resolver,
        'numbering': NumberingIndex(doc),
        'body_size_pt': body_size,
        'size_hist': sizes,
        'cjk_font': cjk_fonts.most_common(1)[0][0] if cjk_fonts else None,
        'latin_font': latin_fonts.most_common(1)[0][0] if latin_fonts else None,
        'cjk_font_hist': cjk_fonts,
        'latin_font_hist': latin_fonts,
    }


def classify(feats, body_size_pt, numbering=None):
    """Assign a role to every paragraph.

    role in {'heading', 'body', 'list', 'caption', 'empty', 'image'}
    headings additionally get 'level'.

    Strategy: trust explicit structure first (style name, outlineLvl). Fall
    back to appearance only when there is none, and then require agreement
    between size/boldness/length/numbering rather than any single signal."""
    # If the document already declares its structure, believe it and switch off
    # appearance-based guessing entirely. Otherwise a cover title, a "目 录"
    # heading or a pull quote -- all big and bold, none of them headings -- gets
    # dragged into the heading levels and poisons every statistic derived from
    # them.
    explicit = sum(1 for f in feats
                   if re.match(r'^Heading \d$', f['style_name'] or '')
                   or (f['outline'] is not None and f['outline'] < 9))
    trust_explicit = explicit >= 3

    roles = []
    for i, f in enumerate(feats):
        t = f['text'].strip()
        # 图片段落必须先于"空段落"判定：它没有文字，但绝不是空的。
        # 判错的后果是双重的 —— 套上正文样式后图片会跟着首行缩进偏到右边，
        # 而且会被当成填充空行删掉。
        if f.get('has_image') and not t:
            roles.append({'role': 'image', 'why': 'drawing'})
            continue
        if not t:
            roles.append({'role': 'empty'})
            continue
        m = re.match(r'^Heading (\d)$', f['style_name'] or '')
        if m:
            # 带制表符的标题先标记成候选，成不成清单行由后面的 demote_tabbed_runs
            # 按「是不是成串出现」决定 —— 单看这一段判不了。
            roles.append({'role': 'heading', 'level': int(m.group(1)), 'why': 'style',
                          'tabbed': bool(f.get('has_tab') or '\t' in f['text'])})
            continue
        if f['outline'] is not None and f['outline'] < 9:
            roles.append({'role': 'heading', 'level': f['outline'] + 1, 'why': 'outlineLvl'})
            continue
        if CAPTION_RE.match(t):
            roles.append({'role': 'caption', 'why': 'text'})
            continue
        if f['numpr_level'] is not None:
            roles.append({'role': 'list', 'level': f['numpr_level'], 'why': 'numPr',
                          'ordered': _is_ordered(t, f, numbering)})
            continue

        size = f['size_pt'] or body_size_pt
        bold = bool(f['bold'])
        _, prefix, kind = strip_number_prefix(t)
        short = f['len'] <= MAX_HEADING_CHARS
        no_period = not t.rstrip().endswith(('。', '.', '；', ';', '，', ','))
        multi = bool(kind == 'decimal_dotted' and MULTI_LEVEL_NUM.match(prefix))
        score = 0
        if size > body_size_pt + 0.4:
            score += 2
        if bold:
            score += 1
        if prefix and kind in ('decimal_dotted', 'chapter_cn'):
            # **单级编号（`1.` `2.`）不算强证据。** 它和列表项长得一模一样，
            # 而「1.1」「第 3 章」不会有歧义。原先一律给 2 分，在**完全没有
            # 格式信息**的文档上（样式被清空、字号加粗全无）会出事：光靠
            # 「短 +1、无句尾标点 +1、有编号 +2」就到阈值，于是每一条手打
            # 编号的列表项都成了标题。实测一份 4393 段的文档里 53% 被判成标题，
            # 其中 544 条是「1.抓取点生成：……」这种列表项。
            score += 2 if (multi or kind == 'chapter_cn') else 1
        if short:
            score += 1
        if no_period:
            score += 1
        if f['align'] == 'center':
            score += 1

        # 两条硬否决。都不是打分能表达的 —— 它们说明「这根本不是一行标题」。
        if not multi and kind != 'chapter_cn':
            if '\t' in t:
                # 拍平的表格行：「1<tab>阶段1<tab>75%<tab>300」。表格丢了样式
                # 之后就长这样，同一份文档里有 1052 行。
                score = 0
            elif LABEL_COLON.match(t):
                # 「1.抓取点生成：需在开放环境下保持稳定」—— 冒号后面跟着的是
                # 这一条自己的内容，标题不会这么写。
                score = 0

        if short and score >= 4 and not trust_explicit:
            roles.append({'role': 'heading', 'level': None, 'why': 'appearance',
                          'prefix': prefix, 'prefix_kind': kind})
            continue
        if LIST_MARKER_RE.match(t):
            roles.append({'role': 'list', 'level': None, 'why': 'marker',
                          'ordered': _is_ordered(t, f, numbering)})
            continue
        roles.append({'role': 'body'})

    _assign_appearance_levels(feats, roles)
    _assign_marker_list_levels(feats, roles)
    _detect_doc_title(feats, roles)
    demote_tabbed_runs(roles, feats)
    assign_list_structure(roles, feats, numbering)
    flag_unmarked_lists(roles, feats)
    flag_orphan_labels(roles, feats)
    return roles


# 「短标签：…」—— 冒号前两到八个字，中间不带句读。
# **冒号后面有没有内容都算。** 「工作安排：」后面跟着一张表，它和
# 「时间安排：2026年6月」是同一组里的兄弟，只是它自己是引导语。
# 早先要求冒号后必须有内容，结果这一条把整组切成两半，谁都凑不够三段。
LABEL_RE = re.compile(r'^[^：:。，；！？\s]{2,8}[：:]')
UNMARKED_RUN_MIN = 3


def flag_unmarked_lists(roles, feats):
    """标出**看着像列表、但原文一个编号都没写**的连续段落。

    真实文档里作者常常不一致：同一份文件里，A 章写「1.时间安排：… 2.工作安排：…」，
    B 章同样的东西一个编号都没有，直接排成正文。用户看到 B 章没编号会问
    「怎么没补上」。

    **引擎不自动补。** 给原文没有的段落加编号是**加内容**，不是排格式，和删静态
    目录一样属于动内容的操作。而且判据不可靠 —— 拿这份文档实测，9 组疑似里至少
    两组混进了「第二阶段：核心功能开发」这种小标题，自动编号会排出

        （1）高可用性设计…
        （2）第二阶段：核心功能开发      ← 这是小标题，不是同级条目
        （3）基础框架搭建…

    这种明显错误的东西。所以只标记、只上报，由人决定。"""
    n = len(roles)
    i = 0
    while i < n:
        if roles[i]['role'] != 'body' or not LABEL_RE.match(feats[i]['text'].strip()):
            i += 1
            continue
        j = i
        while j < n and roles[j]['role'] == 'body' \
                and LABEL_RE.match(feats[j]['text'].strip()):
            j += 1
        if j - i >= UNMARKED_RUN_MIN:
            for k in range(i, j):
                roles[k]['unmarked_list'] = True
            _mark_odd_endings(roles, feats, i, j)
        i = max(j, i + 1)


# 行末是冒号 / 破折号 → 这一段是**引导语**，在引出下面的内容，本身没讲完。
# 注意是「冒号在最末尾」，不是「句子里有冒号」。
LEAD_IN_TAIL = ('：', ':', '——', '—')
TERMINAL_TAIL = ('。', '？', '?', '！', '!', '…')


def _mark_odd_endings(roles, feats, i, j):
    """一组同构段落里，多数有句号、个别没有 —— 那是漏了，不是风格。

    判据是**组内一致性**，不是「这句话该不该有句号」。后者要判断它是不是完整
    陈述，那是语义；前者只要比较：同一组、同一种结构、同一个作者写的六条，
    五条带句号一条不带，不可能是故意的。

    真实例子 —— 一份工作计划里：

        时间安排：2026年6月                    ← 没有句号
        人员安排：…共工作 2 个人月。            ← 有
        工作内容：…可落地的系统需求成果。        ← 有
        调研对象：…技术支撑单位。               ← 有
        调研内容：…实际诉求。                   ← 有
        调研方式：…提供支撑。                   ← 有

    **引导语单独摘出去，不参与多数决，也永远不补。** 以冒号收尾说明**这一段**
    在引出下面的内容（「工作安排：」后面跟着一张表），句号该由下面那段带。
    以前的写法是「组里出现引导语就整组放弃」—— 那把同组里真正讲完了的句子
    也一起放过了。

    **为什么不能推广成「所有正文段落没句号就补」**：同一份文档里有 70 个
    ≤12 字的短标签段（「系统描述」这种），无差别补一遍就是一次造出 70 处新错。
    只有「成组 + 组内不一致」这个组合才够硬。
    """
    body = []
    for k in range(i, j):
        s = feats[k]['text'].strip()
        if s.endswith(LEAD_IN_TAIL):
            continue            # 引导语：不算数，也不补
        body.append((k, s.endswith(TERMINAL_TAIL)))
    if len(body) < 2:
        return
    n_yes = sum(1 for _k, has in body if has)
    # 多数有、个别没有，而且至少两条有 —— 一条对一条谈不上「多数」
    if n_yes >= 2 and n_yes > len(body) - n_yes:
        for k, has in body:
            if not has:
                roles[k]['needs_period'] = True


def flag_orphan_labels(roles, feats):
    """夹在两个标题之间、孤零零一个短标签的正文段。

    真实例子：

        第 2 章 功能模块开发与优化阶段     ← 标题
        系统描述                           ← 四个字，没有谓语，后面不跟内容
        2.1 知识仓储子系统开发             ← 标题

    **它的问题不是标点，是角色。** 给它补句号会变成「系统描述。」，更别扭。
    它要么本该是个标题，要么是作者写了一半忘了删 —— 两种可能机器都判不了，
    所以只报不动。
    """
    n = len(roles)
    for i in range(n):
        if roles[i]['role'] != 'body':
            continue
        s = feats[i]['text'].strip()
        if not s or len(s) > 12 or re.search(r'[。：:，；？！]$', s):
            continue
        if LABEL_RE.match(s):
            continue        # 「时间安排：…」那类有冒号的，归上面那条管

        def neighbour(rng):
            for k in rng:
                if roles[k]['role'] == 'empty':
                    continue
                return roles[k]['role']
            return None

        if neighbour(range(i - 1, -1, -1)) == 'heading' \
                and neighbour(range(i + 1, n)) == 'heading':
            roles[i]['orphan_label'] = True


def assign_list_structure(roles, feats, numbering=None):
    """给有序列表项补上**逻辑层级**、**分组**、**句尾标点**三项判断。

    为什么要单独一遍：这三件事都不是看一段就能定的。层级靠「哪种记号被哪种夹住」，
    分组靠「号码有没有回退」，标点靠「整组里有没有人以冒号收尾」—— 全是组内的
    相对关系。逐段扫过去的分类循环给不出这些，只能回头再走一趟。

    列表区按真标题切分：第 2 章的（1）和第 3 章的 1）之间没有父子关系，
    跨区比会得出荒谬结论。
    """
    from .listlevel import assign, parse_marker, form_from_lvltext

    region, gap = [], False
    base = [0]      # 分组号要跨区唯一：两个相邻列表区的组号都从 0 起的话，
                    # reflow 看不出「换区了」，编号不会重新从（1）开始。

    def flush():
        if region:
            assign([it for _i, it in region])
            top = base[0]
            for i, it in region:
                roles[i]['level'] = it['level']
                roles[i]['num_group'] = base[0] + it['group']
                top = max(top, base[0] + it['group'])
                roles[i]['no_punct'] = it['no_punct']
                roles[i]['heading_like'] = it['heading_like']
            base[0] = top + 1
        region.clear()

    for i, (r, f) in enumerate(zip(roles, feats)):
        if r['role'] == 'heading':
            flush()
            gap = False
            continue
        if r['role'] == 'empty':
            continue
        if r['role'] == 'list' and r.get('ordered', True):
            text = f['text']
            form, num, end = parse_marker(text)
            if form is None and f.get('numpr_id') is not None and numbering is not None:
                lv = numbering.levels_for(f['numpr_id']).get(f.get('numpr_level') or 0)
                if lv:
                    form = form_from_lvltext(lv.get('text'), lv.get('fmt'))
            region.append((i, {
                'form': form, 'num': num, 'num_id': f.get('numpr_id'),
                'text': text[end:] if end else text, 'gap_before': gap,
                'gap_after': False}))
            gap = False
            continue
        # 正文、图、表、题注 —— 都算「夹在中间的内容」
        gap = True
        # 这一段内容落在最近一个列表项后面 —— 记回去。「后面跟着属于它的内容」
        # 是判断引导语的唯一可靠信号（「工作安排」后面跟着一张表，它就是引导语，
        # 哪怕没写冒号）。
        if region:
            region[-1][1]['gap_after'] = True
    flush()


# 一串至少多长才算清单。真实文档里这个分界非常干脆：一份 1132 段的工作计划里，
# 527 段带制表符的标题分成 108 串，86 串长度为 1，其余全部 ≥3 —— 没有长度 2 的
# 中间地带。阈值取 2 或 3 结果一样，取 2 是因为「两条并排的行」已经是列表了。
TABBED_RUN_MIN = 2


def demote_tabbed_runs(roles, feats):
    """把**成串出现**的带制表符标题降级成正文（两列清单行）。

    早先的判据是「章节标题里不会有制表符」，一刀切。它在工作量清单上是对的，
    但会误伤另一种写法：小节标题后面挂一个工时数 ——
    `2.3.1.1 与"京办"平台对接接口开发 <tab> 2.00`，下面跟着时间安排、工作安排
    和一张表。那是货真价实的标题，降成正文就丢了一级结构和一条目录项。

    真正的区别不在这一段自己身上，而在**它有没有同伴**：

      * 清单行不会单独出现 —— 列表至少得有两项，实测都是 3 项以上成串排列；
      * 带工时的小节标题总是孤零零一条，后面跟着属于它的正文和表格。

    所以先把带制表符的标题标记成候选，再看连续候选有多长：≥2 才降级。
    中间只隔空段落不算断串（作者用空行拉开行距很常见）。"""
    run = []

    def flush():
        if len(run) >= TABBED_RUN_MIN:
            for i in run:
                roles[i] = {'role': 'body', 'why': 'heading-with-tab',
                            'was_heading': roles[i].get('level')}
        run.clear()

    for i, r in enumerate(roles):
        if r.get('role') == 'heading' and r.get('tabbed'):
            run.append(i)
            continue
        if r.get('role') == 'empty':
            continue          # 空段落不断串
        flush()
    flush()
    # **不要 pop('tabbed')** —— review 层要靠它把「这一串」重新圈出来，
    # 好让智能体裁决。分类内部用完就扔的话，后面没法回溯是哪几段。


BULLET_GLYPHS = BULLET_CHARS + 'o-*+'


def _is_ordered(text, feat, numbering=None):
    """这条列表项是有序还是无序。

    先看眼前的符号 —— 打字打出来的 `（1）` 和 `●` 一目了然。字面上看不出来
    （真·自动编号的文档里符号根本不在正文里）再去 numbering.xml 查 numFmt。
    两头都问不出来时按有序算，这是原来的行为。"""
    t = text.lstrip()
    if t[:1] in BULLET_GLYPHS and (len(t) < 2 or not t[1:2].isdigit()):
        return False
    if re.match(r'^(?:[（(]\s*\d|\d+\s*[）)]|[①-⑳])', t):
        return True
    nid = feat.get('numpr_id')
    if numbering is not None and nid is not None:
        lv = numbering.levels_for(nid).get(feat.get('numpr_level') or 0)
        if lv:
            return lv.get('fmt') != 'bullet'
    return True


def _detect_doc_title(feats, roles):
    """把文档大标题从一级标题里摘出来。

    一份文档最前面那行「XX项目实施方案」和它下面的「1 项目背景」长得很像
    —— 都是大字号、加粗、居中。但它不是章，给它编号会变成「1 XX项目实施
    方案」，再加上一级标题的强制分页，标题就自己独占一页了。

    判据要求同时成立，避免误伤只有一个章的短文档：
      1. 是正文里第一个标题，且它前面没有出现过任何正文段落
      2. 字号严格大于后面所有标题
      3. 后面确实还有别的标题（否则无从比较）
    """
    idxs = [i for i, r in enumerate(roles) if r['role'] == 'heading']
    if len(idxs) < 2:
        return
    first = idxs[0]
    if any(roles[i]['role'] in ('body', 'list', 'caption') for i in range(first)):
        return
    size = feats[first]['size_pt'] or 0
    rest = [feats[i]['size_pt'] or 0 for i in idxs[1:]]
    if size > max(rest):
        roles[first] = {'role': 'title', 'why': 'largest-heading-at-top'}


def _assign_appearance_levels(feats, roles):
    """Give appearance-detected headings a level.

    Preference order: the depth implied by a dotted number ("1.2.3" -> 3),
    since that is what the author intended; otherwise rank by font size, with
    larger meaning shallower."""
    unresolved = [i for i, r in enumerate(roles)
                  if r['role'] == 'heading' and r.get('level') is None]
    if not unresolved:
        return
    sizes = sorted({feats[i]['size_pt'] or 0 for i in unresolved}, reverse=True)
    rank = {s: n + 1 for n, s in enumerate(sizes)}
    for i in unresolved:
        prefix = roles[i].get('prefix') or ''
        kind = roles[i].get('prefix_kind')
        if kind == 'decimal_dotted':
            depth = prefix.strip().rstrip('.').count('.') + 1
            roles[i]['level'] = min(depth, 9)
        elif kind == 'chapter_cn':
            roles[i]['level'] = 1
        else:
            roles[i]['level'] = min(rank.get(feats[i]['size_pt'] or 0, 1), 9)


def _assign_marker_list_levels(feats, roles):
    """Marker-detected list items: derive depth from the marker glyph family,
    falling back to left indent."""
    family = {'（': 0, '(': 0}
    for i, r in enumerate(roles):
        if r['role'] != 'list' or r.get('level') is not None:
            continue
        t = feats[i]['text'].strip()
        if re.match(r'^[（(]\s*\d', t):
            r['level'] = 0
        elif re.match(r'^\d+\s*[）)]', t):
            r['level'] = 1
        elif re.match(r'^[①-⑳]', t):
            r['level'] = 2
        else:
            ind = feats[i]['indent'] or (None, None, None, None)
            left = ind[2] or ind[3]
            r['level'] = 0 if not left else min(int(int(left) / 200), 2)


class NumberingIndex:
    """Reads word/numbering.xml so real auto-numbering can be recovered exactly.

    Preferred over scraping visible prefixes: when a document is numbered
    properly the numbers are NOT in the paragraph text at all, so a text-based
    reader concludes there is no numbering scheme."""

    def __init__(self, doc):
        self.abstract = {}
        self.num2abstract = {}
        try:
            part = doc.part.numbering_part
        except (KeyError, AttributeError, ValueError):
            return
        root = part.numbering_definitions._numbering
        for a in root.findall(qn('w:abstractNum')):
            aid = a.get(qn('w:abstractNumId'))
            levels = {}
            for lvl in a.findall(qn('w:lvl')):
                ilvl = int(lvl.get(qn('w:ilvl')))

                def g(tag, attr='w:val'):
                    n = lvl.find(qn(tag))
                    return n.get(qn(attr)) if n is not None else None
                # 项目符号的**字体**必须一起读出来。`` 在 Symbol 里是实心圆点、
                # 在 Wingdings 里是别的东西 —— 只记字符不记字体，换个字体就是
                # 另一个符号。
                rf = lvl.find(qn('w:rPr/') + qn('w:rFonts')) \
                    if lvl.find(qn('w:rPr')) is not None else None
                if rf is None:
                    rpr = lvl.find(qn('w:rPr'))
                    rf = rpr.find(qn('w:rFonts')) if rpr is not None else None
                levels[ilvl] = {
                    'fmt': g('w:numFmt') or 'decimal',
                    'text': g('w:lvlText') or '',
                    'suff': g('w:suff') or 'tab',
                    'start': int(g('w:start') or 1),
                    'latin_font': (rf.get(qn('w:ascii')) if rf is not None else None),
                    'font_hint': (rf.get(qn('w:hint')) if rf is not None else None),
                }
            self.abstract[aid] = levels
        for n in root.findall(qn('w:num')):
            nid = n.get(qn('w:numId'))
            a = n.find(qn('w:abstractNumId'))
            if a is not None:
                self.num2abstract[nid] = a.get(qn('w:val'))

    def levels_for(self, num_id):
        aid = self.num2abstract.get(str(num_id))
        return self.abstract.get(aid, {})


def heading_numbering_from_styles(doc, index):
    """Recover the heading scheme from the numPr bound to Heading N styles."""
    out = {}
    for st in doc.styles.element.findall(qn('w:style')):
        sid = st.get(qn('w:styleId')) or ''
        m = re.match(r'^Heading(\d)$', sid) or re.match(r'^heading (\d)$', sid)
        if not m:
            continue
        pPr = st.find(qn('w:pPr'))
        numPr = pPr.find(qn('w:numPr')) if pPr is not None else None
        if numPr is None:
            continue
        nid = numPr.find(qn('w:numId'))
        ilvl = numPr.find(qn('w:ilvl'))
        if nid is None:
            continue
        levels = index.levels_for(nid.get(qn('w:val')))
        lv = levels.get(int(ilvl.get(qn('w:val'))) if ilvl is not None else 0)
        if lv:
            out[int(m.group(1))] = lv
    return out


def summarize(feats, roles):
    counts = Counter(r['role'] for r in roles)
    by_level = Counter(r.get('level') for r in roles if r['role'] == 'heading')
    return {'counts': dict(counts), 'heading_levels': dict(sorted(
        (k, v) for k, v in by_level.items() if k is not None))}


def consistency(feats, roles):
    """For each heading level, how consistently is it formatted?

    Real documents drift -- someone bolds one 二级标题 and not the next. Report
    the majority look plus any outliers so the user can see what was assumed."""
    buckets = defaultdict(Counter)
    for f, r in zip(feats, roles):
        if r['role'] != 'heading' or r.get('level') is None:
            continue
        key = (f['size_pt'], bool(f['bold']), f['cjk_font'], f['align'])
        buckets[r['level']][key] += 1
    out = {}
    for lvl, counter in sorted(buckets.items()):
        total = sum(counter.values())
        (size, bold, font, align), n = counter.most_common(1)[0]
        out[lvl] = {
            'count': total,
            'majority': {'size_pt': size, 'bold': bold, 'cjk_font': font,
                         'align': align},
            'agreement': round(n / total, 2),
            'variants': len(counter),
        }
    return out
