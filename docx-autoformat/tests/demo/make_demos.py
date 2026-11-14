#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成录屏演示用的全套素材。

    python3 make_demos.py [输出目录]

产出分五组，对应视频脚本里的每一个镜头需求：

  01_开场痛点/   六份"Ctrl+V 之后就炸了"的文档，用于开场六连击
  02_反面教材/   看起来正经、但目录和编号都是死的文档，用于"点一下你的目录"
  03_生成演示/   三份内容素材 + 排好版的成品（工作总结／论文／简历）
  04_重排演示/   多人拼稿脏文档（含批注、修订、超链接）+ 重排后的成品
  05_学格式演示/ 一份"单位老文件"+ 从中反推出的规范

所有文档共用同一套虚构素材（某市大数据中心 / 智慧城市三期项目），这样连续
录屏时看起来像同一个人手上的真实工作，而不是彼此无关的样例。
"""

import copy
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / 'scripts'
SRC = HERE / 'src'
ASSETS = HERE / 'assets'
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
NS = f'xmlns:w="{W}"'


# --------------------------------------------------------------------------
# 排版小工具
# --------------------------------------------------------------------------

def para(doc, text, size=12, bold=False, align=None, cjk='宋体',
         latin='Times New Roman', indent=0, spacing=1.5, after=0,
         color=None, italic=False, underline=False, shade=None):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.bold = bold
    r.italic = italic
    r.underline = underline
    r.font.name = latin
    if color:
        r.font.color.rgb = RGBColor(*color)
    rPr = r._element.get_or_add_rPr()
    rPr.get_or_add_rFonts().set(qn('w:eastAsia'), cjk)
    if shade:
        sh = OxmlElement('w:shd')
        sh.set(qn('w:val'), 'clear')
        sh.set(qn('w:fill'), shade)
        rPr.append(sh)
    pf = p.paragraph_format
    pf.line_spacing = spacing
    pf.space_after = Pt(after)
    if indent:
        pf.first_line_indent = Pt(size * indent)
    return p


def save(doc, path):
    """python-docx 的默认模板里 <w:zoom/> 缺 w:percent，本身就不合 schema。
    素材是要给别人看的，顺手补上，免得演示时被 XSD 校验刷屏。"""
    settings = doc.settings.element
    zoom = settings.find(qn('w:zoom'))
    if zoom is not None and zoom.get(qn('w:percent')) is None:
        zoom.set(qn('w:percent'), '100')
    doc.save(str(path))


def a4(doc, top=2.5, bottom=2.0, left=2.0, right=2.0):
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    s.top_margin, s.bottom_margin = Cm(top), Cm(bottom)
    s.left_margin, s.right_margin = Cm(left), Cm(right)
    return doc


def grid_table(doc, header, rows, size=10.5):
    t = doc.add_table(rows=1 + len(rows), cols=len(header))
    t.style = 'Table Grid'
    for c, v in enumerate(header):
        cell = t.rows[0].cells[c]
        cell.text = ''
        r = cell.paragraphs[0].add_run(v)
        r.bold = True
        r.font.size = Pt(size)
        r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '宋体')
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for i, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = t.rows[i + 1].cells[c]
            cell.text = ''
            r = cell.paragraphs[0].add_run(v)
            r.font.size = Pt(size)
            r._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '宋体')
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    return t


# ==========================================================================
# 01 开场痛点 —— 六份"粘贴之后就炸了"的文档
# ==========================================================================

def pain_01_ai_markdown(out):
    """镜头 A：从 AI 对话框复制答案，直接粘进 Word —— 满屏井号和星号。"""
    d = a4(Document())
    lines = [
        '## 一、项目建设背景',
        '',
        '随着城市治理精细化要求不断提高，**数据分散、标准不一、更新滞后**三类问题日益突出。',
        '',
        '### 1.1 现状分析',
        '',
        '- 各部门自建系统 41 个，数据标准互不兼容',
        '- 跨部门数据调取平均耗时 **3 个工作日**',
        '- 存量数据质量合格率不足 `85%`',
        '',
        '### 1.2 建设必要性',
        '',
        '1. 落实国家数据要素市场化配置改革要求',
        '2. 支撑"高效办成一件事"改革落地',
        '3. 为城市运行"一网统管"提供数据底座',
        '',
        '## 二、建设目标',
        '',
        '> 用 18 个月时间，建成覆盖全域的城市时空数据底座。',
        '',
        '| 阶段 | 时间 | 目标 |',
        '| --- | --- | --- |',
        '| 一期 | 6个月 | 完成数据接入 |',
        '| 二期 | 6个月 | 完成治理与服务发布 |',
        '| 三期 | 6个月 | 完成应用推广 |',
        '',
        '---',
        '',
        '## 三、技术路线',
        '',
        '采用**云原生架构**，全部组件容器化部署，具体包括：',
        '',
        '* 接入层：支持数据库直连、文件交换、消息订阅三种方式',
        '* 治理层：清洗、比对、质检、脱敏',
        '* 服务层：切片服务、要素服务、三维服务',
    ]
    for ln in lines:
        para(d, ln, size=11, cjk='等线', latin='Calibri', spacing=1.0, after=0)
    save(d, out)


def pain_02_font_mix(out):
    """镜头 B：用"保留源格式"粘贴 —— 微软雅黑混进一整篇宋体正文。"""
    d = a4(Document())
    para(d, '二、建设目标与总体思路', 15, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para(d, '按照全市数字政府建设总体部署，本项目拟用 18 个月时间，建成覆盖全域、'
            '要素齐全、更新及时的城市时空数据底座，为各部门提供统一的数据服务支撑。',
         12, indent=2)
    # 这一段是"粘进来的"
    para(d, '本项目采用云原生架构，全部组件实现容器化部署，支持横向弹性扩展。'
            '数据接入层支持数据库直连、文件交换、消息订阅三种方式，可满足不同'
            '业务系统的对接需求。',
         12, indent=2, cjk='微软雅黑', latin='Calibri', spacing=1.15, after=6)
    para(d, '数据治理层围绕完整性、一致性、时效性三个维度构建质量规则库，'
            '实现问题数据的自动识别与告警。', 12, indent=2,
         cjk='微软雅黑', latin='Calibri', spacing=1.15, after=6)
    para(d, '平台建成后，将支撑不动产登记、企业开办、新生儿出生等 12 个主题应用，'
            '预计每年减少群众提交材料 47 项。', 12, indent=2)
    para(d, '三、实施计划', 15, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para(d, '项目分三期实施，每期六个月，具体安排见下表。', 12, indent=2)
    grid_table(d, ['阶段', '起止时间', '主要交付物'],
               [['一期', '2026.03-2026.08', '数据接入平台'],
                ['二期', '2026.09-2027.02', '治理与服务体系'],
                ['三期', '2027.03-2027.08', '应用推广与验收']])
    save(d, out)


def pain_03_md_flat(out):
    """镜头 C：Markdown 转 Word —— 一二三级标题全变成一样大。"""
    d = a4(Document())
    items = [
        ('一、项目概述', 1), ('1.1 建设背景', 2), ('1.1.1 数据分散问题', 3),
        ('1.1.2 标准不一问题', 3), ('1.2 建设目标', 2),
        ('二、总体设计', 1), ('2.1 架构设计', 2), ('2.1.1 接入层', 3),
        ('2.1.2 治理层', 3), ('2.2 技术选型', 2),
        ('三、实施计划', 1), ('3.1 进度安排', 2), ('3.2 保障措施', 2),
    ]
    body = ('本节内容说明相关工作的具体安排，包括责任分工、时间节点与'
            '交付成果，确保各项任务按期完成。')
    for text, _lvl in items:
        # 关键：不管几级，全部一样大、一样粗、一样对齐
        para(d, text, 14, True, WD_ALIGN_PARAGRAPH.LEFT, '黑体', spacing=1.15, after=4)
        para(d, body, 11, cjk='等线', latin='Calibri', spacing=1.15, after=8)
    save(d, out)


def pain_04_mixed_sizes(out):
    """镜头 D：领导发来的参考资料粘进来 —— 一段一个字号，一段一个行距。"""
    d = a4(Document())
    para(d, '关于加快推进城市时空数据底座建设的工作方案', 16, True,
         WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    specs = [
        ('为深入贯彻落实全市数字政府建设工作部署，加快推进城市时空数据底座建设，'
         '结合我市实际，制定本工作方案。', 12, '宋体', 1.5, 2),
        ('一、总体要求', 14, '黑体', 1.5, 0),
        ('坚持统筹规划、分步实施、共建共享的原则，用三年时间建成全域覆盖、'
         '动态更新、安全可控的城市时空数据底座。', 11, '仿宋_GB2312', 1.15, 2),
        ('二、主要任务', 15, '楷体', 2.0, 0),
        ('（一）加快数据汇聚。各部门要按照全市统一的数据资源目录，'
         '于2026年6月底前完成本部门业务系统数据接入。', 12, '微软雅黑', 1.0, 2),
        ('（二）强化数据治理。建立数据质量管理制度，明确数据责任人，'
         '实现问题数据的及时发现和整改。', 10.5, '宋体', 1.75, 2),
        ('（三）深化数据应用。围绕高频民生事项，梯次推出一批数据服务场景。',
         13, '等线', 1.15, 2),
        ('三、保障措施', 14, '黑体', 1.5, 0),
        ('成立工作专班，由市政府分管领导任组长，各相关部门主要负责同志为成员，'
         '统筹推进各项工作。', 12, '宋体', 1.5, 2),
        ('各区县、各部门要高度重视，加强协同配合，确保各项任务落到实处。',
         11, '楷体', 1.25, 0),
    ]
    for text, size, cjk, sp, ind in specs:
        para(d, text, size, cjk in ('黑体',), None, cjk, spacing=sp, indent=ind,
             after=4)
    save(d, out)


def pain_05_web_paste(out):
    """镜头 E：网页复制 —— 带灰底、蓝色下划线，清除格式也有残留。"""
    d = a4(Document())
    para(d, '三、政策依据', 15, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para(d, '本项目建设依据以下政策文件：', 12, indent=2)
    # 从网页粘来的一段：灰底 + 蓝色 + 下划线
    p = d.add_paragraph()
    for text, blue in [('《关于构建数据基础制度更好发挥数据要素作用的意见》', True),
                       ('（中发〔2022〕xx号），', False),
                       ('《"十四五"数字经济发展规划》', True),
                       ('（国发〔2021〕xx号），以及本市《数字政府建设三年行动计划》。', False)]:
        r = p.add_run(text)
        r.font.size = Pt(12)
        r.font.name = 'Calibri'
        rPr = r._element.get_or_add_rPr()
        rPr.get_or_add_rFonts().set(qn('w:eastAsia'), '微软雅黑')
        sh = OxmlElement('w:shd')
        sh.set(qn('w:val'), 'clear')
        sh.set(qn('w:fill'), 'EDEDED')
        rPr.append(sh)
        if blue:
            r.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
            r.underline = True
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.space_after = Pt(10)
    para(d, '上述文件对公共数据的汇聚、治理、开放和安全提出了明确要求，'
            '是本项目建设的根本遵循。', 12, indent=2)
    save(d, out)


def pain_06_manual_numbers(out):
    """镜头 F：手打的 1.1 1.2 1.3 —— 中间插一段之后全错。"""
    d = a4(Document())
    para(d, '第一章  项目概述', 16, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    blocks = [
        ('1.1 建设背景', '随着城市治理精细化要求不断提高，数据分散、标准不一、'
                        '更新滞后三类问题日益突出，亟需统一的数据底座支撑。'),
        # 这一段是"后来插进来的"，于是它和后面所有编号都错了
        ('1.1 政策依据', '本项目依据国家数据要素市场化配置改革相关部署，'
                        '结合本市数字政府建设三年行动计划组织实施。'),
        ('1.2 建设目标', '用 18 个月时间建成覆盖全域、要素齐全、更新及时的'
                        '城市时空数据底座，为各部门提供统一数据服务。'),
        ('1.3 建设内容', '包括数据接入、数据治理、服务发布、门户应用四大模块，'
                        '同步建立标准规范与安全保障体系。'),
        ('1.4 建设原则', '坚持统筹规划、分步实施、共建共享，避免重复建设。'),
    ]
    for title, body in blocks:
        para(d, title, 14, True, WD_ALIGN_PARAGRAPH.LEFT, '黑体', spacing=1.5, after=2)
        para(d, body, 12, indent=2, spacing=1.5, after=6)
    para(d, '（注：中间插入"政策依据"一节后，后续编号未同步调整）', 10.5,
         italic=True, cjk='楷体', color=(0x99, 0x99, 0x99))
    save(d, out)


# ==========================================================================
# 02 反面教材 —— 假目录、假编号
# ==========================================================================

def fake_toc_doc(out):
    """看起来完全正常，但目录是静态文字、图表编号是手打的。

    这是全片开场的王牌素材：观众点一下目录，光标能直接进去改字。"""
    d = a4(Document())
    # ---- 封面 ----
    for _ in range(6):
        d.add_paragraph()
    para(d, '城市时空数据底座建设技术方案', 26, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para(d, '一期工程 · 送审稿', 16, False, WD_ALIGN_PARAGRAPH.CENTER)
    for _ in range(8):
        d.add_paragraph()
    para(d, '示例科技有限公司', 14, False, WD_ALIGN_PARAGRAPH.CENTER)
    para(d, '2026年8月', 14, False, WD_ALIGN_PARAGRAPH.CENTER)
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---- 假目录：纯文字 + 手打的点和页码 ----
    para(d, '目  录', 16, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体', after=14)
    entries = [
        ('1 项目概述', 1, 0), ('1.1 建设背景', 1, 1), ('1.2 建设目标', 1, 1),
        ('1.3 建设范围', 2, 1),
        ('2 总体设计', 3, 0), ('2.1 总体架构', 3, 1), ('2.2 关键技术', 3, 1),
        ('3 实施计划', 4, 0), ('3.1 进度安排', 4, 1), ('3.2 保障措施', 4, 1),
    ]
    for text, page, lvl in entries:
        dots = '·' * max(4, 46 - len(text) * 2 - lvl * 4)
        p = para(d, '　' * (lvl * 2) + f'{text}{dots}{page}', 12, spacing=1.5)
        p.paragraph_format.first_line_indent = Pt(0)
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # ---- 正文：编号全部手打 ----
    body = [
        ('1 项目概述', 1),
        ('本章说明项目的建设背景、目标与总体范围。数据分散、标准不一、更新滞后'
         '三类问题日益突出，亟需统一的数据底座支撑城市治理精细化要求。', 0),
        ('1.1 建设背景', 2),
        ('各部门自建业务系统 41 个，数据标准互不兼容，跨部门数据调取平均耗时'
         '三个工作日，难以支撑实时决策需求。', 0),
        ('1.2 建设目标', 2),
        ('用 18 个月时间，建成覆盖全域、要素齐全、更新及时的城市时空数据底座。', 0),
        ('1.3 建设范围', 2),
        ('覆盖矢量、栅格、实景三维三类数据源，接入 41 个业务系统。', 0),
    ]
    for text, lvl in body:
        if lvl:
            para(d, text, 16 if lvl == 1 else 14, True,
                 WD_ALIGN_PARAGRAPH.CENTER if lvl == 1 else WD_ALIGN_PARAGRAPH.LEFT,
                 '黑体', spacing=1.5, after=4)
        else:
            para(d, text, 12, indent=2, spacing=1.5, after=4)

    # 手打的表题
    para(d, '表 1-1  建设内容与优先级', 10.5, False, WD_ALIGN_PARAGRAPH.CENTER, after=3)
    grid_table(d, ['模块', '功能描述', '优先级', '工期(月)'],
               [['数据接入', '支持多源异构数据接入', '高', '4'],
                ['数据治理', '清洗、比对、质检', '高', '6'],
                ['服务发布', '切片、要素、三维服务', '中', '5']])
    d.add_paragraph()
    # 手打的图题
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(ASSETS / 'arch.png'), width=Cm(15))
    para(d, '图 1-1  系统总体架构', 10.5, True, WD_ALIGN_PARAGRAPH.CENTER, after=8)
    para(d, '如图 1-1 所示，平台自下而上分为接入层、治理层、服务层、应用层。'
            '各模块建设优先级见表 1-1。', 12, indent=2)
    save(d, out)


# ==========================================================================
# 04 多人拼稿 —— 带批注、修订、超链接
# ==========================================================================

def multi_author_doc(out):
    """五个人写的五个部分，格式各异，还带着批注和修订痕迹。"""
    d = a4(Document(), top=3.2, bottom=2.1, left=3.1, right=2.4)

    para(d, '智慧城市三期项目实施方案（汇总稿）', 18, True,
         WD_ALIGN_PARAGRAPH.CENTER, '黑体', after=12)
    para(d, '（本稿由规划部汇总，各部分由承办处室分别起草，格式待统一）', 10.5,
         italic=True, align=WD_ALIGN_PARAGRAPH.CENTER, cjk='楷体',
         color=(0x88, 0x88, 0x88), after=10)

    # —— 第一部分：规划部，宋体小四，规矩 ——
    para(d, '1 项目背景与总体要求', 16, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体')
    para(d, '为深入贯彻落实全市数字政府建设总体部署，加快推进城市治理数字化转型，'
            '结合我市实际，制定本实施方案。', 12, indent=2)
    for _ in range(3):
        d.add_paragraph()          # 手动空行撑版面

    # 带修订与批注的合同金额段
    p = d.add_paragraph()
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.first_line_indent = Pt(24)
    p._p.append(parse_xml(f'<w:commentRangeStart {NS} w:id="1"/>'))
    p._p.append(parse_xml(
        f'<w:r {NS}><w:rPr><w:rFonts w:ascii="Times New Roman" '
        f'w:eastAsia="宋体"/><w:sz w:val="24"/></w:rPr>'
        f'<w:t xml:space="preserve">项目总投资概算为</w:t></w:r>'))
    p._p.append(parse_xml(
        f'<w:ins {NS} w:id="900" w:author="财务处 王工" w:date="2026-08-01T10:12:00Z">'
        f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:eastAsia="宋体"/>'
        f'<w:sz w:val="24"/></w:rPr>'
        f'<w:t xml:space="preserve">人民币 3860 万元</w:t></w:r></w:ins>'))
    p._p.append(parse_xml(
        f'<w:del {NS} w:id="901" w:author="财务处 王工" w:date="2026-08-01T10:12:00Z">'
        f'<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:eastAsia="宋体"/>'
        f'<w:sz w:val="24"/></w:rPr>'
        f'<w:delText xml:space="preserve">若干万元</w:delText></w:r></w:del>'))
    p._p.append(parse_xml(
        f'<w:r {NS}><w:rPr><w:rFonts w:ascii="Times New Roman" w:eastAsia="宋体"/>'
        f'<w:sz w:val="24"/></w:rPr>'
        f'<w:t>，分三年安排，具体付款节点见附件二。</w:t></w:r>'))
    p._p.append(parse_xml(f'<w:commentRangeEnd {NS} w:id="1"/>'))
    p._p.append(parse_xml(
        f'<w:r {NS}><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr>'
        f'<w:commentReference w:id="1"/></w:r>'))

    # —— 第二部分：技术处，微软雅黑，行距 1.15 ——
    para(d, '2 建设内容', 15, True, WD_ALIGN_PARAGRAPH.LEFT, '微软雅黑',
         latin='Calibri', spacing=1.15, after=4)
    para(d, '本期建设内容包括数据接入、数据治理、服务发布、门户应用四大模块，'
            '同步建立标准规范体系与安全保障体系。', 11, cjk='微软雅黑',
         latin='Calibri', spacing=1.15, after=6)
    for txt in ['（1）数据接入模块：支持数据库直连、文件交换、消息订阅三种方式；',
                '（2）数据治理模块：提供清洗、比对、质检、脱敏能力；',
                '（3）服务发布模块：提供切片服务、要素服务、三维服务；',
                '（4）门户应用模块：提供目录检索、在线制图、订阅推送。']:
        para(d, txt, 11, cjk='微软雅黑', latin='Calibri', spacing=1.15, after=2)

    # 一个真正的 OMML 公式：数据质量合格率定义。
    # 放在这里是为了让"重排之后公式还在"这句话有东西可拍。
    para(d, '数据质量合格率按下式计算：', 11, cjk='微软雅黑', latin='Calibri',
         spacing=1.15, after=2)
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p._p.append(parse_xml(
        # m:e 是下标的"基"，不能留空，否则 Word/LibreOffice 会画一个占位方框
        f'<m:oMathPara xmlns:m="{M}" {NS}><m:oMath>'
        f'<m:r><m:t>Q = </m:t></m:r>'
        f'<m:f>'
        f'<m:num><m:sSub><m:e><m:r><m:t>N</m:t></m:r></m:e>'
        f'<m:sub><m:r><m:t>pass</m:t></m:r></m:sub></m:sSub></m:num>'
        f'<m:den><m:sSub><m:e><m:r><m:t>N</m:t></m:r></m:e>'
        f'<m:sub><m:r><m:t>total</m:t></m:r></m:sub></m:sSub></m:den>'
        f'</m:f>'
        f'<m:r><m:t> × 100%</m:t></m:r>'
        f'</m:oMath></m:oMathPara>'))
    for _ in range(4):
        d.add_paragraph()

    # —— 第三部分：标准所，仿宋，行距 2.0 ——
    para(d, '三、标准规范建设', 14, True, WD_ALIGN_PARAGRAPH.LEFT, '楷体',
         spacing=2.0, after=0)
    para(d, '本期拟编制发布数据资源目录编制规范、数据质量管理办法、'
            '接口服务技术要求等标准规范六项，为跨部门数据协同提供依据。',
         10.5, cjk='仿宋_GB2312', spacing=2.0, indent=2, after=0)

    # 超链接（政策原文）
    p = d.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(21)
    rid = d.part.relate_to(
        'https://www.example.gov.cn/zcwj/2025/sjyszd.html',
        'http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink',
        is_external=True)
    p._p.append(parse_xml(
        f'<w:r {NS}><w:rPr><w:rFonts w:eastAsia="仿宋_GB2312"/><w:sz w:val="21"/>'
        f'</w:rPr><w:t xml:space="preserve">编制依据见 </w:t></w:r>'))
    p._p.append(parse_xml(
        f'<w:hyperlink {NS} xmlns:r="http://schemas.openxmlformats.org/'
        f'officeDocument/2006/relationships" r:id="{rid}">'
        f'<w:r><w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/>'
        f'<w:sz w:val="21"/></w:rPr><w:t>《数据要素市场化配置改革实施意见》</w:t>'
        f'</w:r></w:hyperlink>'))
    for _ in range(3):
        d.add_paragraph()

    # —— 第四部分：财务处，等线，表格 ——
    para(d, '4. 投资概算', 13, True, WD_ALIGN_PARAGRAPH.LEFT, '等线',
         latin='Calibri', spacing=1.0, after=4)
    para(d, '表 4-1 分年度投资安排表', 10.5, False, WD_ALIGN_PARAGRAPH.CENTER,
         cjk='等线', after=2)
    grid_table(d, ['年度', '硬件(万元)', '软件(万元)', '服务(万元)', '合计(万元)'],
               [['2026', '860', '520', '340', '1720'],
                ['2027', '310', '480', '290', '1080'],
                ['2028', '180', '460', '420', '1060'],
                ['合计', '1350', '1460', '1050', '3860']])
    d.add_paragraph()
    for _ in range(3):
        d.add_paragraph()

    # —— 第五部分：办公室，黑体大字，居中 ——
    para(d, '五  保 障 措 施', 17, True, WD_ALIGN_PARAGRAPH.CENTER, '黑体',
         spacing=1.75, after=6)
    para(d, '成立由市政府分管领导任组长的工作专班，各相关部门主要负责同志为成员，'
            '实行月调度、季通报。加大人才培养力度，全年组织业务培训不少于十二场次。',
         12.5, cjk='楷体', spacing=1.75, indent=2)
    para(d, '各区县、各部门要高度重视，加强协同配合，确保各项任务落到实处、见到实效。',
         12.5, cjk='楷体', spacing=1.75, indent=2)

    save(d, out)
    _inject_comment(out, '这里的金额需要法务和财务共同复核，另请补充资金来源说明。',
                    author='法规处 李处', initials='LC')


def _inject_comment(path, text, author='审阅人', initials='SY'):
    """写入 comments.xml 及其关系与内容类型（python-docx 不建模这些部件）。"""
    zin = zipfile.ZipFile(path)
    items = {n: zin.read(n) for n in zin.namelist()}
    zin.close()

    items['word/comments.xml'] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{W}"><w:comment w:id="1" w:author="{author}" '
        f'w:date="2026-08-02T09:30:00Z" w:initials="{initials}">'
        f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:comment></w:comments>'
    ).encode('utf-8')

    rels = items['word/_rels/document.xml.rels'].decode('utf-8')
    if 'comments.xml' not in rels:
        items['word/_rels/document.xml.rels'] = rels.replace(
            '</Relationships>',
            '<Relationship Id="rIdComments" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/comments" Target="comments.xml"/>'
            '</Relationships>').encode('utf-8')

    ct = items['[Content_Types].xml'].decode('utf-8')
    if 'comments+xml' not in ct:
        items['[Content_Types].xml'] = ct.replace(
            '</Types>',
            '<Override PartName="/word/comments.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
            '</Types>').encode('utf-8')

    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for n, b in items.items():
            z.writestr(n, b)


# ==========================================================================
# 05 单位老文件 —— 用于 inspect_docx.py 反推规范
# ==========================================================================

def reference_doc(out):
    """一份格式自洽的"我们单位去年那个文件"。

    刻意采用一套与内置风格包不同的规范（页边距 3.1/2.4、仿宋正文、
    黑体标题、行距固定 28 磅、第X章编号），这样反推出来的结果一看就
    知道是"学"来的，而不是内置的。"""
    d = a4(Document(), top=3.2, bottom=2.8, left=3.1, right=2.4)
    d.sections[0].page_height = Cm(29.7)

    def h(text, size, cjk='黑体', align=WD_ALIGN_PARAGRAPH.CENTER):
        p = para(d, text, size, True, align, cjk, spacing=1.5, after=6)
        return p

    def body(text):
        return para(d, text, 12, cjk='仿宋_GB2312', spacing=1.5, indent=2, after=4)

    h('XX市大数据中心2024年度工作总结', 18)
    body('2024年，中心在市局党组的坚强领导下，紧扣全市数字政府建设主线，'
         '扎实推进数据汇聚、治理、共享各项工作，全年各项目标任务圆满完成。')

    h('第1章  总体情况', 16)
    body('全年累计汇聚各类政务数据 11.2 亿条，新增接入部门 18 个，'
         '支撑各类应用 106 个，数据共享调用量同比增长 43%。')
    h('1.1  主要指标', 14, align=WD_ALIGN_PARAGRAPH.LEFT)
    body('五项主要指标全部完成年初目标，其中数据共享调用量完成率达到 138%。')
    para(d, '表 1-1  2024年度主要指标完成情况', 10.5, False,
         WD_ALIGN_PARAGRAPH.CENTER, '黑体', after=2)
    grid_table(d, ['指标名称', '年初目标', '实际完成', '完成率'],
               [['新增汇聚数据量（亿条）', '9.0', '11.2', '124%'],
                ['新增接入部门（个）', '16', '18', '113%'],
                ['数据共享调用量（万次）', '6200', '8560', '138%']])
    d.add_paragraph()
    h('1.2  存在不足', 14, align=WD_ALIGN_PARAGRAPH.LEFT)
    body('部分行业数据汇聚进度滞后，数据质量治理仍以事后核查为主，'
         '面向基层的数据服务能力有待加强。')

    h('第2章  重点工作', 16)
    h('2.1  数据汇聚', 14, align=WD_ALIGN_PARAGRAPH.LEFT)
    body('全年完成 18 个部门、32 个业务系统的数据接入，建立数据汇聚台账，'
         '实行"一系统一档案"管理。')
    h('2.1.1  接入方式优化', 12, align=WD_ALIGN_PARAGRAPH.LEFT)
    body('推广数据库直连与消息订阅两种实时汇聚方式，实时数据占比提升至 31%。')
    h('2.2  平台建设', 14, align=WD_ALIGN_PARAGRAPH.LEFT)
    body('完成数据中台二期升级，计算集群扩容至 48 个节点，'
         '日均处理任务 1.7 万个。')
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(ASSETS / 'arch.png'), width=Cm(14))
    para(d, '图 2-1  平台总体架构', 10.5, False, WD_ALIGN_PARAGRAPH.CENTER,
         '黑体', after=8)

    h('第3章  下步打算', 16)
    body('2025年，中心将以数据要素市场化配置改革为牵引，重点推进公共数据'
         '授权运营，实现从"能用"向"好用"转变。')
    save(d, out)


# ==========================================================================
# 主流程
# ==========================================================================

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(f'  ! 失败: {" ".join(str(c) for c in cmd)}')
        print('   ', (r.stderr or r.stdout).strip()[:400])
        return False
    return True


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else HERE / '演示素材')
    dirs = {k: out / k for k in
            ['01_开场痛点', '02_反面教材', '03_生成演示', '04_重排演示', '05_学格式演示']}
    for p in dirs.values():
        p.mkdir(parents=True, exist_ok=True)

    print('01 开场痛点（六连击）')
    pain_01_ai_markdown(dirs['01_开场痛点'] / 'A_AI答案直接粘贴_满屏井号星号.docx')
    pain_02_font_mix(dirs['01_开场痛点'] / 'B_保留源格式_雅黑混进宋体.docx')
    pain_03_md_flat(dirs['01_开场痛点'] / 'C_Markdown转换_标题层级全丢.docx')
    pain_04_mixed_sizes(dirs['01_开场痛点'] / 'D_参考资料粘贴_一段一个样.docx')
    pain_05_web_paste(dirs['01_开场痛点'] / 'E_网页复制_灰底蓝链清不掉.docx')
    pain_06_manual_numbers(dirs['01_开场痛点'] / 'F_手打编号_插一节后全错.docx')
    print('   6 份')

    print('02 反面教材（假目录）')
    fake_toc_doc(dirs['02_反面教材'] / '大模型一键排版结果_目录和编号都是死的.docx')
    print('   1 份')

    print('03 生成演示')
    jobs = [('工作总结.md', 'cn-official', '成品_市大数据中心2025年度工作总结.docx'),
            ('毕业论文.md', 'cn-thesis', '成品_硕士学位论文.docx'),
            ('简历.md', 'cn-resume', '成品_个人简历.docx')]
    for md, style, docx in jobs:
        shutil.copy(SRC / md, dirs['03_生成演示'] / ('输入_' + md))
        ok = run([sys.executable, str(SCRIPTS / 'build.py'), str(SRC / md),
                  str(dirs['03_生成演示'] / docx), '--style', style])
        print(f'   {style:<12} {"OK" if ok else "FAILED"}  {docx}')

    print('04 重排演示')
    before = dirs['04_重排演示'] / '前_智慧城市三期方案_五人拼稿.docx'
    after = dirs['04_重排演示'] / '后_统一格式后.docx'
    multi_author_doc(before)
    ok = run([sys.executable, str(SCRIPTS / 'reflow.py'), str(before), str(after),
              '--style', 'cn-official', '--toc'])
    print(f'   reflow {"OK" if ok else "FAILED"}')

    print('05 学格式演示')
    ref = dirs['05_学格式演示'] / '参考_XX市大数据中心2024年度工作总结.docx'
    derived = dirs['05_学格式演示'] / '学到的规范.json'
    reference_doc(ref)
    ok = run([sys.executable, str(SCRIPTS / 'inspect_docx.py'), str(ref),
              '-o', str(derived)])
    if ok:
        run([sys.executable, str(SCRIPTS / 'build.py'), str(SRC / '工作总结.md'),
             str(dirs['05_学格式演示'] / '用学到的规范排出来的新文档.docx'),
             '--config', str(derived)])
    print(f'   inspect {"OK" if ok else "FAILED"}')

    print(f'\n全部素材已生成到：{out}')


if __name__ == '__main__':
    main()
