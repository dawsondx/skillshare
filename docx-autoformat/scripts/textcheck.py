#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文字校对：**明确的错自动改，拿不准的出一份带页码的清单。**

    python3 scripts/textcheck.py 文档.docx -o 已修正.docx --report 检查报告.docx

排版和文字是两件事，失败的代价也不一样：**排版错了重跑一遍就好，文字改错了你不
一定发现。** 所以这里的分界线卡得比排版严得多 —— 只有「错的那个写法在现代汉语里
根本不成词」才自动改，剩下的一律出清单。

## 自动改（三类）

| 类别 | 例子 | 为什么敢改 |
|---|---|---|
| 虚词叠用 | `的的` → `的` | 虚词是语法零件，叠起来没有任何合法用法 |
| 长串重复 | `需求分析与设计需求分析与设计` → 一份 | 动词重叠最多两个音节，四字以上重复只可能是复制事故 |
| 高置信错别字 | `帐号` → `账号` | `typo_rules.json`，只收「错的写法不成词」的条目 |
| 长句缺句末标点 | `…形成需求对接文档` → 补 `。` | 25 字以上、完全没有收尾符号的正文段，只可能是漏了 |

**故意不自动改的**：两三字实词重复（`工作工作` 可能错，`研究研究` 是正常说法，
中文动词重叠是能产的）、的地得、其他/其它、制定/制订 —— 全部进清单。

## 清单

一份 .docx，每条给四样东西：**第几页、哪一节、原话、疑似什么问题**。

页码是真渲染出来的（LibreOffice 转 PDF 再读回来），不是估的。写「第 137 段有问题」
等于没写 —— 用户手里是一份 Word，他没法数到第 137 段。
"""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from engine.require import preflight          # noqa: E402
preflight()

from docx import Document                                     # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH                 # noqa: E402
from docx.oxml.ns import qn                                   # noqa: E402
from docx.shared import Pt, RGBColor                          # noqa: E402

from engine import pagemap                                    # noqa: E402
from engine.crossref import (scan_repeats, FUNCTION_WORDS,    # noqa: E402
                             REPEAT_LONG)

TYPO_RULES = HERE / 'typo_rules.json'


# --------------------------------------------------------------------------
# 自动改
# --------------------------------------------------------------------------

def _para_runs(p):
    """段落里所有非删除态的 run（w:ins 里的也要算 —— 那是接受后的正文）。"""
    return [r for r in p._p.iter(qn('w:r'))
            if not (r.getparent() is not None
                    and r.getparent().tag == qn('w:del'))]


def replace_in_paragraph(p, old, new):
    """把段落里的 old 换成 new，**跨 run 也能换**。

    Word 会把一句话拆成好几个 run（改过一次字体、拼写检查标记过、光标停过），
    「的的」两个字很可能一个在 run A 末尾、一个在 run B 开头。逐 run 查找会
    永远找不到。所以先拼成整串定位，再按字符位置切回各个 run。
    """
    runs = _para_runs(p)
    nodes = [t for r in runs for t in r.findall(qn('w:t'))]
    if not nodes:
        return 0
    full = ''.join(n.text or '' for n in nodes)
    if old not in full:
        return 0

    n_done = 0
    while old in full:
        at = full.index(old)
        # 把 [at, at+len(old)) 这段从各 node 里抠掉，替换文字塞进第一个 node
        pos, remaining, first = 0, len(old), True
        for n in nodes:
            s = n.text or ''
            if pos + len(s) <= at:
                pos += len(s)
                continue
            if remaining <= 0:
                break
            lo = max(0, at - pos)
            hi = min(len(s), lo + remaining)
            cut = hi - lo
            if cut > 0:
                n.text = s[:lo] + (new if first else '') + s[hi:]
                first = False
                remaining -= cut
            pos += len(s)
        full = ''.join(n.text or '' for n in nodes)
        n_done += 1
        if n_done > 50:      # 防御：替换后仍含 old 会死循环
            break
    return n_done


def all_paragraphs(doc):
    """正文 + 表格里的所有段落。"""
    out = list(doc.paragraphs)
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                out.extend(cell.paragraphs)
    return out


# 补句号的门槛。25 字以上的正文段落，行末**一个收尾符号都没有** —— 那只可能是
# 漏了。门槛不能再低：一份真实文档里有 70 个 ≤12 字的短标签段（「系统描述」这种），
# 给它们补句号是一次造出 70 处新错。
PERIOD_MIN_CHARS = 25
# 这些结尾说明「这一段自己没讲完」或者「已经有收尾了」，都不补
NO_PERIOD_TAIL = ('。', '！', '？', '；', '…', '：', '——', '—', '.', '!', '?', ';', ':')
SKIP_STYLES = ('AF Table Caption', 'AF Figure Caption', 'AF Cover', 'AF TOC',
               'AF Figure', 'AF Code', 'AF Equation')


def _needs_period(p):
    """这一段该不该补句号。宁可漏，不可错。"""
    s = p.text.strip()
    style = (p.style.name or '')
    if len(s) < PERIOD_MIN_CHARS:
        return False
    if style.lower().startswith('heading') or style.startswith(SKIP_STYLES):
        return False
    if style.startswith('AF List'):
        return False        # 列表项的标点由排版层按组判，见 engine/listlevel.py
    # 带制表符的是两列行（「功能点 <tab> 人天」），不是句子
    if '\t' in s or next(p._p.iter(qn('w:tab')), None) is not None:
        return False
    if s.endswith(NO_PERIOD_TAIL):
        return False
    # 行末是右括号 / 引号：里面那句话仍然需要句号（「…（响应时间、并发量）」），
    # 但也可能是「（见附件）」这种整段就是个补充说明。取中间 —— 只在括号
    # 不是从段首开始时才补。
    if s.endswith(('）', ')', '」', '》', '”')) and s[0] in '（(「《“':
        return False
    return True


def auto_fix(doc):
    """改掉四类明确的错。返回 (统计, [改动明细])。"""
    rules = json.loads(TYPO_RULES.read_text(encoding='utf-8'))['rules']
    stats = {'虚词叠用': 0, '长串重复': 0, '错别字': 0, '补句号': 0}
    log = []

    for i, p in enumerate(all_paragraphs(doc)):
        t = p.text
        if not t.strip():
            continue

        # 1) 虚词叠用：的的 → 的
        for ch in FUNCTION_WORDS:
            if ch * 2 in t:
                n = replace_in_paragraph(p, ch * 2, ch)
                if n:
                    stats['虚词叠用'] += n
                    log.append((i, '虚词叠用', f'{ch}{ch} → {ch}', t[:40]))
                    t = p.text

        # 2) 长串重复：AAAA AAAA → AAAA
        for m in REPEAT_LONG.finditer(re.sub(r'\s+', '', t)):
            w = m.group(1)
            n = replace_in_paragraph(p, w + w, w)
            if n:
                stats['长串重复'] += n
                log.append((i, '长串重复', f'「{w}」写了两遍', t[:40]))
                t = p.text

        # 3) 高置信错别字
        for r in rules:
            if r['find'] in t:
                n = replace_in_paragraph(p, r['find'], r['suggest'])
                if n:
                    stats['错别字'] += n
                    log.append((i, '错别字',
                                f"{r['find']} → {r['suggest']}（{r.get('reason', '')}）",
                                t[:40]))
                    t = p.text

        # 4) 长句缺句末标点
        if _needs_period(p):
            nodes = [n for r in _para_runs(p) for n in r.findall(qn('w:t'))]
            if nodes:
                nodes[-1].text = (nodes[-1].text or '').rstrip() + '。'
                stats['补句号'] += 1
                log.append((i, '补句号', '行末补「。」', p.text[-30:]))
    return stats, log


# --------------------------------------------------------------------------
# 拿不准的：出清单
# --------------------------------------------------------------------------

# 行末缺句号：只在**同构成组**时才算问题，理由见 analyze._mark_odd_endings。
# 这里查的是另一件事：整段是完整长句却没有任何句末标点。
LONG_NO_PUNCT = 40


def collect_issues(doc):
    """扫出所有「拿不准、需要人看」的地方。返回 [(段序号, 类别, 说明, 原文)]。"""
    paras = all_paragraphs(doc)
    texts = [(i, p.text) for i, p in enumerate(paras) if p.text.strip()]
    issues = []

    # 短实词重复 —— 可能是手误，也可能是合法的动词重叠
    for i, w, frag, kind in scan_repeats(texts):
        if kind == 'high':
            continue        # 高置信的已经自动改掉了
        issues.append((i, '疑似重复词',
                       f'「{w}」连着出现两遍。如果是名词就是手误；'
                       f'如果当动词用（研究研究＝稍微研究一下）则是正常说法',
                       frag))

    # 长句没有句末标点
    for i, t in texts:
        s = t.strip()
        style = (paras[i].style.name or '')
        if style.lower().startswith('heading') or style.startswith('AF Table Caption') \
                or style.startswith('AF Figure Caption') or style.startswith('AF Cover'):
            continue
        # 带制表符的段落是**两列行**（「功能点 <tab> 人天」），不是句子 ——
        # 给它补句号会变成「…条件查询）2.00。」。和排版那边同一个判据。
        if '\t' in t or next(paras[i]._p.iter(qn('w:tab')), None) is not None:
            continue
        # 该补的已经在 auto_fix 里补掉了；这里只报**补不了**的那种 ——
        # 以右括号收尾、且整段就是一个括号补充说明，加句号未必对。
        if len(s) >= LONG_NO_PUNCT and not re.search(r'[。！？；：…]$', s):
            issues.append((i, '句末标点存疑',
                           f'{len(s)} 个字，行末是「{s[-1]}」而不是句末标点，'
                           f'没有自动补 —— 请确认这一段是不是完整句子', s[-30:]))

    # 中西文标点混用：句子里出现半角逗号 / 句点，两侧都是中文
    for i, t in texts:
        for m in re.finditer(r'[一-鿿]\s*([,;?!])\s*[一-鿿]', t):
            issues.append((i, '半角标点',
                           f'中文之间用了半角「{m.group(1)}」，应为全角',
                           t[max(0, m.start() - 12):m.end() + 12]))
            break

    # 空括号、成对符号不配对
    for i, t in texts:
        for l, r, name in (('（', '）', '中文括号'), ('(', ')', '半角括号'),
                           ('“', '”', '双引号'), ('《', '》', '书名号')):
            if t.count(l) != t.count(r):
                issues.append((i, '符号不配对',
                               f'{name} 左 {t.count(l)} 个、右 {t.count(r)} 个', t[:44]))
                break
    return issues


# --------------------------------------------------------------------------
# 报告
# --------------------------------------------------------------------------

def write_report(path, src_name, fixed_log, issues, where, sections,
                 total_pages, labels=(), layout=()):
    doc = Document()
    st = doc.styles['Normal']
    st.font.size = Pt(10.5)
    st.font.name = 'Times New Roman'
    st.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')
    st.element.rPr.rFonts.set(qn('w:hint'), 'eastAsia')

    def para(text, size=10.5, bold=False, align=None, space_after=4, color=None):
        p = doc.add_paragraph()
        r = p.add_run(text)
        r.font.size = Pt(size)
        r.bold = bold
        if color:
            r.font.color.rgb = RGBColor(*color)
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '宋体')
        if align:
            p.alignment = align
        p.paragraph_format.space_after = Pt(space_after)
        return p

    para(f'{src_name} — 文字检查报告', 16, True, WD_ALIGN_PARAGRAPH.CENTER, 12)
    body_pages = sum(1 for l, k in labels if k == 'arabic')
    scope = f'正文 {body_pages} 页' if body_pages else f'共 {total_pages or "?"} 页'
    lay_todo = [x for x in layout if x.get('todo')]
    lay_done = [x for x in layout if not x.get('todo')]
    para(f'{scope} · 已自动修正 {len(fixed_log)} 处 · '
         f'需人工确认 {len(issues) + len(lay_todo)} 处', 10.5, False,
         WD_ALIGN_PARAGRAPH.CENTER, 16)

    # ---- 已改 ----
    para('一、已自动修正', 14, True, space_after=6)
    if not fixed_log:
        para('　　没有命中任何一条自动修正规则。')
    else:
        para('只有「错的写法在现代汉语里根本不成词」才自动改。'
             '下面每一条都可以在原件里核对。', 9.5, color=(0x66, 0x66, 0x66))
        t = doc.add_table(rows=1, cols=4)
        t.style = 'Table Grid'
        for c, w in zip(t.rows[0].cells, ('在哪一页', '所在章节', '类别', '改动')):
            c.text = w
            c.paragraphs[0].runs[0].bold = True
        for idx, kind, what, frag in fixed_log:
            row = t.add_row().cells
            row[0].text = where(idx)
            row[1].text = sections.get(idx, '')[:26]
            row[2].text = kind
            row[3].text = what
        doc.add_paragraph()

    # ---- 待确认 ----
    para('二、需要你确认', 14, True, space_after=6)
    if not issues:
        para('　　没有发现需要确认的地方。')
    else:
        para('这些**没有改动**。规则判不了的东西一律留给人 —— '
             '改错一个字比漏改一个字麻烦得多。', 9.5, color=(0x66, 0x66, 0x66))
        by_kind = {}
        for it in issues:
            by_kind.setdefault(it[1], []).append(it)
        for kind, items in sorted(by_kind.items(), key=lambda x: -len(x[1])):
            para(f'{kind}（{len(items)} 处）', 12, True, space_after=4)
            t = doc.add_table(rows=1, cols=4)
            t.style = 'Table Grid'
            for c, w in zip(t.rows[0].cells,
                        ('在哪一页', '所在章节', '原文', '疑似问题')):
                c.text = w
                c.paragraphs[0].runs[0].bold = True
            for idx, _k, why, frag in items:
                row = t.add_row().cells
                row[0].text = where(idx)
                row[1].text = sections.get(idx, '')[:26]
                row[2].text = frag[:60]
                row[3].text = why
            doc.add_paragraph()

    # ---- 排版侧：已处理 / 待确认 -----------------------------------------
    # reflow 那边的结论以前只打在 stderr，一闪而过。用户要的是「确定的直接修，
    # 不确定的写进报告」—— 那报告就得把两者都收进来，而且分开列。
    if lay_done:
        para('三、排版环节已自动处理', 14, True, space_after=6)
        para('这些是排版时**已经改好**的，列在这里只是让你知道动过什么。',
             9.5, color=(0x66, 0x66, 0x66))
        tb = doc.add_table(rows=1, cols=2)
        tb.style = 'Table Grid'
        for c, w in zip(tb.rows[0].cells, ('做了什么', '说明')):
            c.text = w
            c.paragraphs[0].runs[0].bold = True
        for it in lay_done:
            row = tb.add_row().cells
            row[0].text = it['head']
            row[1].text = ' '.join(b for b in (it.get('body') or [])
                                   if not b.startswith('样例：'))[:220]
        doc.add_paragraph()

    if lay_todo:
        para('四、排版环节需要你判断', 14, True, space_after=6)
        para('这些**没有动**。机器判不了、或者动了就是改内容 —— '
             '规则拿不准的地方一律留给人。', 9.5, color=(0x66, 0x66, 0x66))
        tb = doc.add_table(rows=1, cols=3)
        tb.style = 'Table Grid'
        for c, w in zip(tb.rows[0].cells, ('问题', '为什么没改 / 怎么办', '样例')):
            c.text = w
            c.paragraphs[0].runs[0].bold = True
        for it in lay_todo:
            row = tb.add_row().cells
            row[0].text = it['head']
            # 「样例：…」那一行不要重复塞进说明列 —— 样例自己有一列。
            why = [b for b in (it.get('body') or [])
                   if not b.startswith('样例：')]
            row[1].text = ' '.join(why)[:220]
            row[2].text = ' ／ '.join(it.get('samples') or [])[:80]
        doc.add_paragraph()

    doc.save(path)
    _assert_openable(path)


def _assert_openable(path):
    """交出去之前先确认 Word 打得开。

    文字检查改的是文本，本来不该动坏结构 —— 但跨 run 替换要拆合 w:r，
    真出了岔子最先坏的就是这里。不验就得等用户双击了才知道。
    """
    from engine.ooxml import verify_openable
    broken = verify_openable(path)
    if broken:
        print(f'严重：{path} Word 可能拒绝打开 —— 不要交付', file=sys.stderr)
        for x in broken:
            print(f'  - {x}', file=sys.stderr)
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('docx')
    ap.add_argument('-o', '--out', help='修正后的文档；不给就只出报告，不改原文')
    ap.add_argument('--report', help='检查报告 .docx')
    ap.add_argument('--issues', metavar='FILE',
                    help='reflow 写出的排版问题清单 JSON。不给的话会自动找输入'
                         '文件旁边的 <同名>.issues.json —— 排版环节「已处理」和'
                         '「要你判断」的项会一并写进检查报告')
    ap.add_argument('--no-pages', action='store_true',
                    help='不算页码（省掉一次渲染，快但报告里只有章节路径）')
    args = ap.parse_args()

    # 排版环节的问题清单：显式给的优先，否则找输入文件旁边的同名 json
    layout = []
    cand = Path(args.issues) if args.issues else \
        Path(args.docx).with_suffix('.issues.json')
    if cand.exists():
        try:
            layout = json.loads(cand.read_text(encoding='utf-8')).get('items') or []
        except (ValueError, OSError) as e:
            print(f'（排版问题清单读不了，忽略：{e}）', file=sys.stderr)

    doc = Document(args.docx)
    fixed_log = []
    stats = {}
    if args.out:
        stats, fixed_log = auto_fix(doc)
        doc.save(args.out)
        _assert_openable(args.out)
        print(f'已自动修正 {sum(stats.values())} 处 -> {args.out}')
        for k, v in stats.items():
            if v:
                print(f'    {k} {v} 处')
        doc = Document(args.out)

    issues = collect_issues(doc)
    paras = all_paragraphs(doc)

    if args.no_pages or not pagemap.available():
        if not args.no_pages:
            print('（没有 LibreOffice / pdftotext，报告里只给章节路径，没有页码）',
                  file=sys.stderr)
        pages = [None] * len(paras)
        labels = []
        total = None
    else:
        target = args.out or args.docx
        pages, labels = pagemap.locate(target, [p.text for p in paras])
        total = max([x for x in pages if x] or [0]) or None

    st = [((p.style.name or ''), p.text) for p in paras]
    wanted = {i for i, *_ in fixed_log} | {i for i, *_ in issues}
    sections = {i: (pagemap.section_path(st, i) or '（正文开头，无所属章节）')
                for i in wanted}

    def where(idx):
        """这一条在文档的哪一页 —— 用**文档自己印的页码**，不是 PDF 的物理序号。

        用户手里是一份 Word。写「第 137 页」而他翻到的是第 135 页，比不写还糟。
        封面不编号、目录是罗马数字，这两种直接说「封面」「目录 Ⅱ」。
        """
        n = pages[idx] if idx < len(pages) else None
        if not n or n > len(labels):
            return '—'
        label, kind = labels[n - 1]
        return pagemap.describe(label, kind, n == 1)

    if args.report:
        write_report(args.report, Path(args.docx).stem, fixed_log, issues,
                     where, sections, total, labels, layout)
        n_lay = sum(1 for x in layout if x.get('todo'))
        extra = f' + 排版 {n_lay} 项' if n_lay else ''
        print(f'检查报告 -> {args.report}'
              f'（{len(issues)} 处待确认{extra}）')
    else:
        for idx, kind, why, frag in issues[:40]:
            print(f'  {where(idx)} · {kind}：{frag[:40]}  —— {why[:40]}')
        if len(issues) > 40:
            print(f'  ……还有 {len(issues) - 40} 处，用 --report 出完整清单')
    return 0


if __name__ == '__main__':
    sys.exit(main())
