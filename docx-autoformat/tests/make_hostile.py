#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Builds a deliberately awful .docx to test reflow.py's preservation promise.

Contains, on purpose: direct formatting instead of styles, hand-typed heading
numbers, literal list markers, inconsistent formatting for the same level,
a hyperlink, a tracked insertion, a tracked deletion, an OMML equation, and a
comment anchored to real text. Everything except the layout must survive."""

import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
NS = f'xmlns:w="{W}"'


def run_xml(text, bold=False, size=24, font='宋体'):
    b = '<w:b/>' if bold else ''
    return (f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" '
            f'w:eastAsia="{font}"/>{b}<w:sz w:val="{size}"/></w:rPr>'
            f'<w:t xml:space="preserve">{text}</w:t></w:r>')


def build(out):
    d = Document()
    s = d.sections[0]
    s.top_margin = Cm(3.2); s.bottom_margin = Cm(2.1)
    s.left_margin = Cm(3.1); s.right_margin = Cm(2.4)

    def para(text, size=12, bold=False, align=None, cjk='宋体', indent=False):
        p = d.add_paragraph()
        if align:
            p.alignment = align
        r = p.add_run(text)
        r.font.size = Pt(size)
        r.bold = bold
        r.font.name = 'Times New Roman'
        r.font.color.rgb = RGBColor(0x22, 0x22, 0x22)
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), cjk)
        p.paragraph_format.line_spacing = 1.25
        p.paragraph_format.space_after = Pt(7)
        if indent:
            p.paragraph_format.first_line_indent = Pt(size * 2)
        return p

    para('1 项目背景与总体要求', 16, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para('本段用于确立正文的基准字号与行距，内容需要足够长才能进入统计样本，'
         '因此这里多写一些说明性的文字来保证长度达到阈值。', 12, indent=True)

    # tracked insertion + deletion in one paragraph
    p = d.add_paragraph()
    p._p.append(parse_xml(f'<w:r {NS}><w:rPr><w:rFonts w:eastAsia="宋体"/>'
                          f'<w:sz w:val="24"/></w:rPr>'
                          f'<w:t xml:space="preserve">合同金额为</w:t></w:r>'))
    p._p.append(parse_xml(
        f'<w:ins {NS} w:id="900" w:author="张三" w:date="2026-08-01T10:00:00Z">'
        f'{run_xml("人民币壹佰万元整")}</w:ins>'))
    p._p.append(parse_xml(
        f'<w:del {NS} w:id="901" w:author="张三" w:date="2026-08-01T10:00:00Z">'
        f'<w:r><w:rPr><w:sz w:val="24"/></w:rPr>'
        f'<w:delText xml:space="preserve">若干</w:delText></w:r></w:del>'))
    p._p.append(parse_xml(f'<w:r {NS}><w:rPr><w:sz w:val="24"/></w:rPr>'
                          f'<w:t>，付款方式见附件。</w:t></w:r>'))

    # inconsistent level-2 headings: one bold, one not
    para('1.1 建设目标', 14, True, WD_ALIGN_PARAGRAPH.LEFT, '黑体')
    para('围绕重点任务明确年度目标，形成可量化的考核指标体系，确保工作落到实处。',
         12, indent=True)
    para('1.2 建设原则', 14, False, WD_ALIGN_PARAGRAPH.LEFT, '黑体')
    para('坚持统筹协调、分级负责、务实高效的原则，推进各项工作有序开展落实。',
         12, indent=True)

    # literal list markers
    para('（1）第一项具体要求的说明文字', 12, indent=True)
    para('（2）第二项具体要求的说明文字', 12, indent=True)
    para('（3）第三项具体要求的说明文字', 12, indent=True)

    # hyperlink
    p = d.add_paragraph()
    part = d.part
    rid = part.relate_to('https://example.gov.cn/policy',
                         'http://schemas.openxmlformats.org/officeDocument/2006/'
                         'relationships/hyperlink', is_external=True)
    p._p.append(parse_xml(
        f'<w:hyperlink {NS} xmlns:r="http://schemas.openxmlformats.org/'
        f'officeDocument/2006/relationships" r:id="{rid}">'
        f'<w:r><w:rPr><w:color w:val="0000FF"/><w:u w:val="single"/>'
        f'<w:sz w:val="24"/></w:rPr><w:t>政策原文链接</w:t></w:r></w:hyperlink>'))

    # equation
    p = d.add_paragraph()
    p._p.append(parse_xml(
        f'<m:oMath xmlns:m="{M}" {NS}>'
        f'<m:r><m:t>E = mc</m:t></m:r>'
        f'<m:sSup><m:e><m:r><m:t>c</m:t></m:r></m:e>'
        f'<m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup></m:oMath>'))

    para('2 重点任务', 16, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para('表 2-1 任务分工表', 10.5, False, WD_ALIGN_PARAGRAPH.CENTER)
    t = d.add_table(rows=3, cols=3)
    t.style = 'Table Grid'
    for i, v in enumerate(['序号', '任务名称', '责任单位']):
        t.rows[0].cells[i].text = v
    for i, v in enumerate(['1', '数据汇聚与治理', '信息中心']):
        t.rows[1].cells[i].text = v
    for i, v in enumerate(['2', '标准规范编制', '标准所']):
        t.rows[2].cells[i].text = v

    para('2.1 任务分解', 14, True, WD_ALIGN_PARAGRAPH.LEFT, '黑体')
    para('将总体任务分解到各责任单位，明确时间节点与交付成果，形成任务清单台账。',
         12, indent=True)

    d.save(out)
    add_comment(out)
    print(f'wrote {out}')


def add_comment(path):
    """Attach a real comment anchored to text inside the tracked-change run.

    Comments live in six cross-linked parts; python-docx models none of them,
    so this writes them into the package directly. Worth the trouble: comments
    are the thing users most fear losing when a document gets reformatted, and
    an automated test that does not include one proves nothing."""
    import zipfile

    zin = zipfile.ZipFile(path)
    items = {n: zin.read(n) for n in zin.namelist()}
    zin.close()

    doc = items['word/document.xml'].decode('utf-8')
    open_tag = ('<w:r><w:rPr><w:rFonts w:eastAsia="宋体"/><w:sz w:val="24"/></w:rPr>'
                '<w:t xml:space="preserve">合同金额为</w:t>')
    close_tag = '<w:t xml:space="preserve">合同金额为</w:t></w:r>'
    if open_tag not in doc:
        raise SystemExit('anchor text not found; make_hostile.py and add_comment '
                         'have drifted apart')
    doc = doc.replace(close_tag,
                      close_tag + '<w:commentRangeEnd w:id="1"/>'
                      '<w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr>'
                      '<w:commentReference w:id="1"/></w:r>', 1)
    doc = doc.replace(open_tag, '<w:commentRangeStart w:id="1"/>' + open_tag, 1)
    items['word/document.xml'] = doc.encode('utf-8')

    items['word/comments.xml'] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W}"><w:comment w:id="1" w:author="李四" '
        f'w:date="2026-08-02T09:00:00Z" w:initials="LS">'
        f'<w:p><w:r><w:t>这里的金额需要法务复核</w:t></w:r></w:p>'
        f'</w:comment></w:comments>').encode('utf-8')

    rels = items['word/_rels/document.xml.rels'].decode('utf-8')
    items['word/_rels/document.xml.rels'] = rels.replace(
        '</Relationships>',
        '<Relationship Id="rIdComments" Type="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships/comments" Target="comments.xml"/>'
        '</Relationships>').encode('utf-8')

    ct = items['[Content_Types].xml'].decode('utf-8')
    items['[Content_Types].xml'] = ct.replace(
        '</Types>',
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        '</Types>').encode('utf-8')

    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in items.items():
            z.writestr(n, b)


if __name__ == '__main__':
    build(sys.argv[1] if len(sys.argv) > 1 else '/tmp/hostile.docx')
