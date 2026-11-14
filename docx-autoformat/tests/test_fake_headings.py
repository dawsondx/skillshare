#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""被当成别的东西用的标题样式，外加页眉处理。

真实案例：一份 1132 段的项目工作计划，578 段套着 Heading 1~5。其中 527 段其实是
「功能点 <tab> 人天」的工作量清单行 —— 作者套标题样式只是为了在导航窗格里能折叠。
照着当标题排，得到 535 个编号标题和 535 条目录项，整份文档就废了。

判据：**成串出现的才是清单行。** 早先一刀切「标题里不会有制表符」，会误伤另一种
写法：小节标题后面挂一个工时数 —— `2.3.1.1 与"京办"平台对接接口开发 <tab> 2.00`，
下面跟着时间安排、工作安排和一张表。那是真标题，降成正文就丢了一级结构。

区别不在这一段自己身上，而在它有没有同伴：清单行不会单独出现（列表至少两项，
实测都是 3 项以上连排），带工时的小节标题总是孤零零一条、后面跟着自己的正文。
同一份文档里 527 段带制表符的标题分成 108 串，86 串长度为 1（全是真标题），
其余全部 ≥3 —— 没有长度 2 的中间地带，分界非常干脆。

另外两个同一批暴露出来的问题：
  * 层级超过风格包定义的最深级别时，原来静默压平（395 个五级标题全变四级，
    和原本的四级混在一起再也分不开），现在会报数；
  * `header.enabled: false` 的含义是「不新增页眉」，原文档已有的要留着 ——
    那多半是单位名、项目名这类必须保留的信息 —— 但字号、对齐、下框线要按规范刷。
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

ROOT = Path(__file__).resolve().parent.parent
REFLOW = ROOT / 'scripts' / 'reflow.py'
sys.path.insert(0, str(ROOT / 'scripts'))
from engine.analyze import profile, classify        # noqa: E402


def add_tab(run):
    """真正的制表符是 <w:tab/> 元素，不是 w:t 里的 \\t —— 这正是第一版没抓到的原因。"""
    run._element.append(OxmlElement('w:tab'))


def make_worklist(path):
    d = Document()
    sec = d.sections[0]
    hp = sec.header.add_paragraph()
    hp.add_run('别人模板里的页眉')

    def head(text, lvl, tail=None):
        p = d.add_paragraph(style=d.styles[f'Heading {lvl}'])
        r = p.add_run(text)
        r.font.size = Pt(14)
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '宋体')
        if tail is not None:
            add_tab(r)
            p.add_run(tail).font.size = Pt(14)
        return p

    head('第 2 章 功能模块开发', 1)
    head('2.1 知识仓储子系统', 2)
    head('2.1.1 样本管理模块', 3)
    # 下面这些是清单行，不是标题
    for name, days in [('影像样本自动批量读取', '1.50'),
                       ('举证照片样本上传', '1.00'),
                       ('元数据自动检查和校验', '2.00'),
                       ('样本条件批量删除', '0.50')]:
        head(name, 4, days)
    head('分组行没有工时', 4, '')
    head('更深一层的清单行', 5, '2.50')
    d.add_paragraph('正文内容若干。' * 8).runs[0].font.size = Pt(12)

    # 反例：孤零零一条带工时的小节标题，后面跟着属于它的正文和表格。
    # 这是真标题，不能因为带制表符就降级。
    head('2.2 与「京办」互通', 2)
    head('与「京办」平台对接接口开发', 3, '2.00')
    d.add_paragraph('1.时间安排：2026 年 10 月').runs[0].font.size = Pt(12)
    d.add_paragraph('2.工作安排：').runs[0].font.size = Pt(12)
    tb = d.add_table(rows=2, cols=2)
    tb.cell(0, 0).text = '工作阶段'
    tb.cell(0, 1).text = '人天'
    tb.cell(1, 0).text = '需求设计'
    tb.cell(1, 1).text = '2'
    d.save(path)


def main():
    bad = 0

    def chk(note, cond, detail=''):
        nonlocal bad
        if cond:
            print(f'  ok    {note}')
        else:
            bad += 1
            print(f'  FAIL  {note}' + (f'\n        {detail}' if detail else ''))

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src, out = tmp / 'worklist.docx', tmp / 'out.docx'
        make_worklist(src)

        # ---- 分类 ----------------------------------------------------
        doc = Document(src)
        prof = profile(doc)
        roles = classify(prof['feats'], prof['body_size_pt'], prof.get('numbering'))
        heads = [r for r in roles if r['role'] == 'heading']
        tabbed = [r for r in roles if r.get('why') == 'heading-with-tab']
        # 3 个不带制表符的 + 1 个孤立的带制表符小节标题 + 1 个 2.2 = 5
        chk('成串的清单行降级，孤立的带工时标题保留', len(heads) == 5,
            f'实际 {len(heads)} 个：{[r.get("level") for r in heads]}')
        chk('6 个成串的假标题被降为正文', len(tabbed) == 6,
            f'实际 {len(tabbed)} 个')

        texts = [f['text'] for f, r in zip(prof['feats'], roles)
                 if r['role'] == 'heading']
        chk('孤立的「对接接口开发 <tab> 2.00」仍然是标题',
            any('对接接口开发' in x for x in texts), f'标题们：{texts}')
        demoted = [f['text'] for f, r in zip(prof['feats'], roles)
                   if r.get('why') == 'heading-with-tab']
        chk('成串的清单行确实被降了',
            any('元数据自动检查' in x for x in demoted), f'降级的：{demoted}')

        # 制表符是元素不是字符 —— 确认特征提取真的看到了
        tab_feats = [f for f in prof['feats'] if f.get('has_tab')]
        chk('has_tab 认出了 <w:tab/> 元素', len(tab_feats) == 7,
            f'实际 {len(tab_feats)} 段')

        # ---- 重排 ----------------------------------------------------
        r = subprocess.run([sys.executable, str(REFLOW), str(src), str(out),
                            '--style', 'company', '--no-toc'],
                           capture_output=True, text=True)
        chk('重排跑通', r.returncode == 0, r.stderr[-300:])
        if r.returncode != 0:
            print(f'\n{bad} 项失败')
            sys.exit(1)

        chk('提示里点名了带制表符的行', '制表符' in r.stderr, f'stderr={r.stderr[:200]!r}')

        d2 = Document(out)
        h = [p for p in d2.paragraphs if re.match(r'^Heading \d$', p.style.name or '')]
        chk('输出里只剩 5 个标题（4 个真的 + 1 个孤立带工时的）', len(h) == 5,
            f'实际 {len(h)}：{[p.text for p in h]}')
        chk('孤立带工时的标题在输出里也还是标题',
            any('对接接口开发' in p.text for p in h), f'{[p.text for p in h]}')

        rows = [p for p in d2.paragraphs
                if p.style.name == 'AF Body' and '1.50' in p.text]
        chk('清单行成了正文', len(rows) == 1, f'实际 {len(rows)}')
        if rows:
            pPr = rows[0]._p.find(qn('w:pPr'))
            tabs = pPr.find(qn('w:tabs')) if pPr is not None else None
            stop = tabs.find(qn('w:tab')) if tabs is not None else None
            chk('清单行加了右对齐制表位（工时列才能对齐）',
                stop is not None and stop.get(qn('w:val')) == 'right',
                f'实际 {stop.attrib if stop is not None else None}')

        # ---- 页眉：原文有就留着，只刷格式；原文没有就别加 -----------------
        hp = [p for s in d2.sections for p in s.header.paragraphs if p.text.strip()]
        chk('原文档的页眉留下来了（文字一个字不动）',
            any(p.text.strip() == '别人模板里的页眉' for p in hp),
            f'实际 {[p.text for p in hp]}')
        if hp:
            sizes = [r.font.size.pt for r in hp[0].runs if r.font.size]
            pPr = hp[0]._p.find(qn('w:pPr'))
            chk('页眉刷成小五号（9pt）', sizes and all(s == 9 for s in sizes),
                f'实际 {sizes}')
            chk('页眉加了下框线',
                pPr is not None and pPr.find(qn('w:pBdr')) is not None)
            chk('页眉居中', str(hp[0].alignment).startswith('CENTER'),
                f'实际 {hp[0].alignment}')

        # 原文没有页眉的文档，不能凭空长出一条横线
        plain, plain_out = tmp / 'plain.docx', tmp / 'plain_out.docx'
        pd = Document()
        pd.add_paragraph('章节', style=pd.styles['Heading 1'])
        pd.add_paragraph('正文内容若干。' * 8)
        pd.save(plain)
        subprocess.run([sys.executable, str(REFLOW), str(plain), str(plain_out),
                        '--style', 'company', '--no-toc'], capture_output=True, text=True)
        pd2 = Document(plain_out)
        empty_hdr = all(not p.text.strip()
                        for s in pd2.sections for p in s.header.paragraphs)
        no_border = all(p._p.find(qn('w:pPr')) is None
                        or p._p.find(qn('w:pPr')).find(qn('w:pBdr')) is None
                        for s in pd2.sections for p in s.header.paragraphs)
        chk('原文没页眉就不加页眉', empty_hdr and no_border)

        # ---- 封面区原样保留 --------------------------------------------
        cov, cov_out = tmp / 'cover.docx', tmp / 'cover_out.docx'
        cd = Document()
        for txt in ['某某委员会', '某某平台建设', '工作计划']:
            cp = cd.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = cp.add_run(txt)
            r.font.size = Pt(22)
            r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '黑体')
        for _ in range(8):
            cd.add_paragraph()
        for txt in ['某某委员会', '二〇二六年四月']:
            cp = cd.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = cp.add_run(txt)
            r.font.size = Pt(15)
            r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '宋体')
        cd.add_paragraph('第一章', style=cd.styles['Heading 1']).runs[0].font.size = Pt(16)
        cd.add_paragraph('正文内容若干。' * 8).runs[0].font.size = Pt(12)
        cd.save(cov)
        r3 = subprocess.run([sys.executable, str(REFLOW), str(cov), str(cov_out),
                             '--style', 'company', '--no-toc'],
                            capture_output=True, text=True)
        cd2 = Document(cov_out)
        title = [p for p in cd2.paragraphs if p.text.strip() == '某某平台建设']
        chk('封面标题保持居中 22pt（没被拍成正文）',
            bool(title) and str(title[0].alignment).startswith('CENTER')
            and any(r.font.size and r.font.size.pt == 22 for r in title[0].runs),
            f'实际 对齐={title[0].alignment if title else None} '
            f'字号={[r.font.size.pt for r in title[0].runs if r.font.size] if title else None}')
        chk('提示里说了封面已保留', '封面' in r3.stderr, f'stderr={r3.stderr[:160]!r}')
        chk('封面页不显示页码（首页不同 + 空首页页脚）',
            cd2.sections[0].different_first_page_header_footer
            and not any('PAGE' in (x.text or '')
                        for p in cd2.sections[0].first_page_footer.paragraphs
                        for x in p._p.iter(qn('w:instrText'))))

        # 没有封面的文档不能被误判 —— 开头几段必须照常排版
        chk('没有封面的文档不会被误判',
            all(p.style.name != 'Normal' or not p.text.strip()
                for p in pd2.paragraphs))

        # ---- 五级标题不再被静默压平 ------------------------------------
        cfg_out = tmp / 'four.docx'
        r2 = subprocess.run([sys.executable, str(REFLOW), str(src), str(cfg_out),
                             '--style', 'company', '--no-toc',
                             '--set', 'heading.max_level=2'],
                            capture_output=True, text=True)
        chk('层级被压平时会报出来',
            r2.returncode == 0 and '层级' in r2.stderr,
            f'stderr={r2.stderr[:200]!r}')

    print(f'\n{"全部通过" if not bad else f"{bad} 项失败"}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
