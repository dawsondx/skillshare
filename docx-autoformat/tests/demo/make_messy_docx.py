#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成一份**故意做坏**的 Word 文档，用来演示这个 skill 能修什么。

    python3 tests/demo/make_messy_docx.py 演示-待排版.docx [--pages 200]

真实文档里的毛病是零散撞见的，一份一份试太慢。这里把踩过的每一类坑集中做进
一份文档 —— 排版一遍，能修的都修了，修不了的都报出来，一次看全。

**每一条缺陷都对应一次真实的踩坑**，不是凭空想的。缺陷清单见 `DEFECTS`，
生成时会打印出来，方便对着检查输出。
"""

import argparse
import random
import struct
import sys
import zlib
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

DEFECTS = [
    '封面：手打空行定位、日期格式五花八门（2026.8 / 二〇二六年八月）',
    '目录：手打的静态目录，页码是死的，不会更新',
    '标题：套着标题样式的工作量清单（带制表符 + 工时数），会撑出几百条目录项',
    '标题：五级以上标题，超过风格包定义的深度',
    '标题：夹在两个标题之间的孤立短标签（「系统描述」）',
    '正文：明显错别字（帐号 / 一如继往 / 按装 / 布署 / 迫不急待）',
    '正文：重复词（虚词叠用「的的」、长串重复、实词重复「工作工作」）',
    '正文：长句结尾缺句号',
    '正文：同一组「标签：内容」里个别缺句号',
    '正文：英文直引号 "…" 和半角括号、半角逗号',
    '正文：多余空格、连续空行、段首空格',
    '列表：A 章用 1. 2. 3.，B 章用 1）2）3）—— 编号形态不一致',
    '列表：C 章用圆点 ●，D 章用方块 ■ —— 无序符号不一致',
    '列表：手打编号写在正文里，没有用 Word 的自动编号',
    '列表：层级用 ilvl=2 起步（编辑痕迹），实际没有一级二级',
    '表格：表名缺失',
    '表格：表名在页面最后一行，表格被挤到下一页',
    '表格：表格和单元格内容没有居中',
    '表格：部分单元格边框被手工去掉（w:val="nil"）',
    '表格：列宽超出版心（在 A3 上做的表粘到 A4）',
    '图片：图注缺失，只有图没有说明',
    '图片：浮动图片（四周型环绕），不占段落高度',
    '交叉引用：手打的「详见 9.9.9」，指向不存在的章节',
    '结构：冗余分节符（两侧版面完全一样，只起换页作用）',
    '审阅：真批注（带 comments.xml 部件，--clean-annotations 会连部件一起清）',
    '审阅：修订痕迹（插入 / 删除）与荧光笔高亮底纹',
    '页面：没有页眉、没有页码、没有分节',
]

LOREM = [
    '本节围绕具身智能在该场景下的技术路径展开说明，重点分析感知、决策、控制三个环节的实现方式与工程取舍',
    '该方向按照先仿真验证、再真机小批量试点的原则推进，覆盖抓取、搬运、装配三类基础动作并保障作业安全',
    '在数据采集环节，团队采用真机遥操作、仿真批量生成和历史轨迹回放三种方式，满足不同阶段的训练需要。',
    '策略评估按任务类型独立配置，包括成功率、时延、能耗和干预频次四个维度，评估口径变更无需重新训练。',
    '本体控制统一走实时中间件，中间件负责指令仲裁、限速保护和轨迹记录，所有作业日志保留一百八十天以备追溯。',
    '本模块与上游调度系统通过标准接口对接，接口规范由双方共同确认后冻结，后续变更走正式的评审流程。',
    '为保障作业连续性，部署架构采用边缘推理加云端训练，边缘节点断网时本体自动降级到本地保守策略。',
    '训练数据按周归档，归档时同时保留原始传感器流和标注后的轨迹，便于后续追溯和重新训练',
]

# 八个一级标题。**刻意控制在十个以内** —— 一份研究报告不会有八十章，
# 深度要靠二三四级标题撑，不是靠把每个小节都提成一级标题。
CHAPTERS = [
    ('行业概览', [
        '研究范围与方法', '概念界定', '与相邻概念的区别', '技术成熟度曲线',
        '产业链上游', '产业链中游', '产业链下游', '全球市场规模测算',
        '中国市场规模测算', '出货量结构', '价格带分布', '区域格局',
        '政策环境', '标准化进展', '本章小结',
    ]),
    ('技术路线', [
        '总体架构', '分层方案与端到端方案之争', '视觉感知', '深度与点云',
        '触觉与力感知', '多模态融合', '任务分解与长程规划', '运动规划',
        '全身控制', '力控与柔顺', '仿真环境选型', '仿真到现实的差距',
        '数据采集方式对比', '评测基准与指标', '本章小结',
    ]),
    ('核心零部件', [
        '谐波减速器', '行星减速器', '力矩电机', '无框电机',
        '关节模组集成度', '六维力传感器', '灵巧手方案对比', '触觉皮肤',
        '边缘算力平台', '车规与工规之争', '电池能量密度', '热管理',
        '国产化率测算', '成本下探路径', '本章小结',
    ]),
    ('应用场景', [
        '场景筛选框架', '工业柔性装配', '精密插接', '外观质量检测',
        '在线复检', '仓储混合拣选', '软包装抓取难题', '无人叉车',
        '货到人系统改造', '餐饮与配送', '酒店服务', '导览讲解',
        '科研与教育', '特种作业', '本章小结',
    ]),
    ('竞争格局', [
        '厂商分层框架', '通用模型厂商', '本体制造商', '关节模组厂商',
        '场景集成商', '数据服务商', '海外头部对比', '国内头部对比',
        '创业公司图谱', '融资节奏', '人才流动', '专利布局',
        '开源生态', '并购与整合', '本章小结',
    ]),
    ('商业模式', [
        '整机销售', '机器人即服务', '按任务计费', '算法授权',
        '数据服务', '备件与运维', '渠道与代理', '客户结构',
        '单台成本拆解', '毛利率测算', '规模效应临界点', '回款周期',
        '融资租赁方案', '标杆项目经济性', '本章小结',
    ]),
    ('风险分析', [
        '泛化能力不及预期', '端到端可解释性', '安全认证门槛',
        '成本下探慢于预期', '客户采购决策周期', '场景集成商被挤压',
        '上游供应链集中度', '关键器件断供', '数据合规边界',
        '人机共处责任认定', '标准缺位', '同质化价格战',
        '人才成本', '技术路线切换', '本章小结',
    ]),
    ('趋势展望', [
        '三年节奏判断', '2026 年关键变量', '2027 年关键变量',
        '2028 年关键变量', '技术收敛方向', '成本曲线预测',
        '场景渗透顺序', '产业链价值转移', '关键观察指标',
        '投资建议：上游', '投资建议：中游', '投资建议：下游',
        '需要证伪的假设', '研究局限', '本章小结',
    ]),
]
# 每个二级小节下面还要再铺三级、四级，撑出页数
TOPICS = [
    '技术现状', '主要玩家', '成本构成', '瓶颈判断', '演进路径',
    '典型案例', '数据支撑', '同业对比', '落地条件', '风险提示',
    '指标定义', '测算假设', '敏感性分析', '结论',
]
CAPABILITIES = [
    '目标检测与位姿估计', '抓取点生成', '力控柔顺装配', '多模态指令理解',
    '长程任务分解', '失败自恢复', '人机协作避让', '跨本体策略迁移',
    '触觉反馈闭环', '视觉伺服跟踪', '动态避障', '能耗优化调度',
    '远程遥操作接管', '轨迹数据回流', '安全速度监控', '异常工况告警',
]

def tiny_png(path, rgb=(210, 226, 244)):
    """手写一张 1x1 PNG。不依赖 Pillow —— 它是可选依赖。"""
    def chunk(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))
    Path(path).write_bytes(
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(b'\x00' + bytes(rgb)))
        + chunk(b'IEND', b''))


def run(p, text, size=12, bold=False, cjk='宋体', latin='Times New Roman',
        highlight=None):
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.bold = bold
    rPr = r._element.get_or_add_rPr()
    f = rPr.get_or_add_rFonts()
    f.set(qn('w:ascii'), latin)
    f.set(qn('w:hAnsi'), latin)
    f.set(qn('w:eastAsia'), cjk)
    if highlight:
        h = OxmlElement('w:highlight')
        h.set(qn('w:val'), highlight)
        rPr.append(h)
    return r


def para(d, text='', size=12, **kw):
    p = d.add_paragraph()
    if text:
        run(p, text, size, **kw)
    return p


def heading(d, level, text, tabbed_value=None):
    """套 Heading N 样式。`tabbed_value` 不为空时在后面加制表符 + 工时数 ——
    这就是「拿标题样式排工作量清单」那种假标题的长相。"""
    p = d.add_paragraph(style=d.styles[f'Heading {min(level, 9)}'])
    r = run(p, text, 16 - min(level, 5), bold=(level >= 3), cjk='黑体')
    if tabbed_value is not None:
        r._element.append(OxmlElement('w:tab'))
        run(p, tabbed_value, 12)
    return p


def add_table(d, rows, cols, header, data, *, center=False,
              nil_borders=False, wide=False):
    t = d.add_table(rows=rows, cols=cols)
    t.style = 'Table Grid'
    for j, h in enumerate(header):
        c = t.rows[0].cells[j]
        c.text = ''
        run(c.paragraphs[0], h, 12, bold=True)
        if center:
            c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for i, row in enumerate(data, start=1):
        for j, v in enumerate(row):
            c = t.rows[i].cells[j]
            c.text = ''
            run(c.paragraphs[0], str(v), 12)
            if center:
                c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if nil_borders:
        # 作者手工去掉过几条边 —— 表级写「全框线」也压不过它
        for cell, sides in ((t.rows[0].cells[0], ('top', 'left')),
                            (t.rows[-1].cells[-1], ('right', 'bottom'))):
            tcPr = cell._tc.get_or_add_tcPr()
            b = OxmlElement('w:tcBorders')
            for s in sides:
                e = OxmlElement('w:' + s)
                e.set(qn('w:val'), 'nil')
                b.append(e)
            tcPr.append(b)
    if wide:
        # A3 上做的表原样粘到 A4：tblW 还写着 100%，列宽却是死的磅数
        grid = t._tbl.find(qn('w:tblGrid'))
        for g in grid.findall(qn('w:gridCol')):
            g.set(qn('w:w'), '3200')
    return t


def add_float_image(d, img):
    """浮动图片（四周型环绕）。它不占段落高度，会在上下文之间空出一大块。

    **anchor 不是「换个标签名的 inline」。** CT_Anchor 的 xsd:sequence 要求
    simplePos / positionH / positionV / extent / 环绕方式 / docPr / graphic
    一个都不能少，顺序也不能错。只把 inline 的子元素搬过来，缺了前三样和
    环绕方式 —— LibreOffice 照渲染不误，能出 229 页 PDF，Word 那边一双击就是
    「Word 在试图打开文件时遇到错误」。这份文档是故意做坏的，但要坏在排版上，
    不能坏到打不开。
    """
    p = d.add_paragraph()
    p.add_run().add_picture(str(img), width=Cm(9))
    WPD = '{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
    A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    inline = next(p._p.iter(WPD + 'inline'), None)
    if inline is None:
        return p
    anchor = inline.makeelement(WPD + 'anchor', {
        'distT': '0', 'distB': '0', 'distL': '114300', 'distR': '114300',
        'simplePos': '0', 'relativeHeight': '251658240', 'behindDoc': '0',
        'locked': '0', 'layoutInCell': '1', 'allowOverlap': '1'})

    def sub(parent, tag, attrs=None, ns=WPD):
        e = parent.makeelement(ns + tag, attrs or {})
        parent.append(e)
        return e

    sub(anchor, 'simplePos', {'x': '0', 'y': '0'})
    ph = sub(anchor, 'positionH', {'relativeFrom': 'column'})
    sub(ph, 'posOffset').text = '0'
    pv = sub(anchor, 'positionV', {'relativeFrom': 'paragraph'})
    sub(pv, 'posOffset').text = '0'
    for child in list(inline):
        if child.tag in (WPD + 'extent', WPD + 'effectExtent'):
            anchor.append(child)
    sub(anchor, 'wrapSquare', {'wrapText': 'bothSides'})
    for tag in ('docPr', 'cNvGraphicFramePr'):
        el = inline.find(WPD + tag)
        if el is not None:
            anchor.append(el)
    g = inline.find(A + 'graphic')
    if g is None:                    # 搬不到图形数据就别转，转了就是个空壳
        return p
    anchor.append(g)
    inline.getparent().replace(inline, anchor)
    return p


def add_bookmark(p, name, ident=900):
    """给一段加书签。放在 pPr 后面，也就是**合法**的位置。

    引擎另有一条修复：把排在 pPr 前面的 bookmarkStart 挪回去（CT_P 的 schema
    要求 pPr 是首子元素）。那种文件 Word 会直接拒绝打开，所以不往演示文档里
    放 —— 演示文档的第一要务是能打开。那条修复由 tests/test_crossref_borders.py
    覆盖，那里是拿造出来的坏文件跑的，不需要谁去双击它。
    """
    bm = OxmlElement('w:bookmarkStart')
    bm.set(qn('w:id'), str(ident))
    bm.set(qn('w:name'), name)
    pPr = p._p.find(qn('w:pPr'))
    p._p.insert(1 if pPr is not None else 0, bm)
    end = OxmlElement('w:bookmarkEnd')
    end.set(qn('w:id'), str(ident))
    p._p.append(end)


COMMENTS = []          # (id, 作者, 内容)，最后统一写进 word/comments.xml


def add_comment(p, text, author='王五'):
    """给整段挂一条真批注：start / end / reference 三件套齐全。

    **不能只放 commentRangeEnd。** 悬空的批注标记确实是真实文档里会有的毛病
    （引擎也照样处理，见 tests/test_annotations.py），但那种文件 Word 直接
    拒绝打开 —— 演示文档首先得能打开，不然一个缺陷也演示不了。
    """
    cid = str(700 + len(COMMENTS))
    COMMENTS.append((cid, author, text))
    start = OxmlElement('w:commentRangeStart')
    start.set(qn('w:id'), cid)
    p._p.insert(1 if p._p.find(qn('w:pPr')) is not None else 0, start)
    end = OxmlElement('w:commentRangeEnd')
    end.set(qn('w:id'), cid)
    p._p.append(end)
    r = OxmlElement('w:r')
    ref = OxmlElement('w:commentReference')
    ref.set(qn('w:id'), cid)
    r.append(ref)
    p._p.append(r)


COMMENTS_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
    '2006/main">{body}</w:comments>')
COMMENT_TMPL = (
    '<w:comment w:id="{cid}" w:author="{author}" w:initials="{ini}" '
    'w:date="2026-08-05T14:30:00Z"><w:p><w:r><w:t xml:space="preserve">'
    '{text}</w:t></w:r></w:p></w:comment>')


def write_comments_part(path):
    """把批注写成 word/comments.xml，并补上内容类型和关系条目。

    三样东西缺一不可，少哪一样 Word 都报「文档已损坏」：部件本身、
    [Content_Types].xml 里的 Override、document.xml.rels 里的 Relationship。
    """
    if not COMMENTS:
        return
    import re as _re
    import shutil
    import zipfile
    body = ''.join(
        COMMENT_TMPL.format(cid=c, author=a, ini=a[:1],
                            text=t.replace('&', '&amp;').replace('<', '&lt;'))
        for c, a, t in COMMENTS)
    ct_over = ('<Override PartName="/word/comments.xml" ContentType='
               '"application/vnd.openxmlformats-officedocument.'
               'wordprocessingml.comments+xml"/>')
    rel = ('<Relationship Id="rIdComments" Type="http://schemas.openxmlformats'
           '.org/officeDocument/2006/relationships/comments" '
           'Target="comments.xml"/>')
    tmp = str(path) + '.tmp'
    with zipfile.ZipFile(path) as zin, \
            zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == '[Content_Types].xml':
                s = data.decode('utf-8')
                if 'comments+xml' not in s:
                    s = s.replace('</Types>', ct_over + '</Types>')
                data = s.encode('utf-8')
            elif item.filename == 'word/_rels/document.xml.rels':
                s = data.decode('utf-8')
                if 'rIdComments' not in s:
                    s = _re.sub(r'</Relationships>\s*$', rel + '</Relationships>', s)
                data = s.encode('utf-8')
            zout.writestr(item, data)
        zout.writestr('word/comments.xml', COMMENTS_XML.format(body=body))
    shutil.move(tmp, path)


def add_tracked_change(d):
    """一段带修订痕迹的正文：插入 + 删除。"""
    p = d.add_paragraph()
    run(p, '本期建设内容包括')
    ins = OxmlElement('w:ins')
    ins.set(qn('w:id'), '801')
    ins.set(qn('w:author'), '张三')
    ins.set(qn('w:date'), '2026-08-01T09:00:00Z')
    r = OxmlElement('w:r')
    t = OxmlElement('w:t')
    t.text = '数据汇聚与治理两个子系统'
    r.append(t)
    ins.append(r)
    p._p.append(ins)
    dele = OxmlElement('w:del')
    dele.set(qn('w:id'), '802')
    dele.set(qn('w:author'), '李四')
    dele.set(qn('w:date'), '2026-08-02T10:00:00Z')
    r2 = OxmlElement('w:r')
    dt = OxmlElement('w:delText')
    dt.text = '（此处原文已删除）'
    r2.append(dt)
    dele.append(r2)
    p._p.append(dele)
    run(p, '，详见后文各章。')
    return p


def new_section(d, landscape=False, redundant=False):
    s = d.add_section(WD_SECTION.NEW_PAGE)
    if landscape:
        s.orientation = WD_ORIENT.LANDSCAPE
        s.page_width, s.page_height = s.page_height, s.page_width
    elif redundant:
        # 两侧版面完全一样 —— 这个分节符不携带任何信息，只起强制换页作用
        pass
    return s


def build_cover(d):
    for _ in range(6):                       # 手打空行定位，不是靠段前距
        para(d)
    p = para(d, '具身智能行业研究报告', 22, bold=True, cjk='黑体')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = para(d, '从技术路线到商业落地', 18, bold=True, cjk='黑体')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for _ in range(12):
        para(d)
    for line in ('示例产业研究院', '2026.8'):     # 日期格式不规范
        p = para(d, line, 14)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def build_static_toc(d):
    """手打的静态目录 —— 页码是死的，不会跟着内容变。"""
    p = para(d, '目  录', 16, bold=True, cjk='黑体')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for i, (name, _) in enumerate(CHAPTERS, start=1):
        para(d, f'第 {i} 章 {name}' + '.' * 40 + str(i * 12), 12)
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def build_subsection(d, ch, sec, title, img, rng, n):
    """一个二级小节。缺陷按 (章,节) 的序号轮换，保证每一类都出现好几次。

    **深度靠层级，不靠章数。** 一份研究报告只有八个一级标题，页数是靠二三四级
    标题和内容铺出来的 —— 上一版把每个小节都做成一级标题，八十章、几百条目录
    项，看着就不像人写的东西。
    """
    k = n                                   # 全局序号，用来轮换缺陷
    heading(d, 2, f'{ch}.{sec} {title}')
    para(d, rng.choice(LOREM))
    para(d, f'本节讨论{title}的建设内容。上一版的的判断已经作废，'
            '请以本版为准', 12)              # 虚词叠用 + 缺句号

    if k % 3 == 0:
        para(d, '')
        para(d, '')                          # 连续空行
        para(d, '  开发者需要先注册帐号，按装仿真环境后才能复现本节结果。', 12)
        para(d, '各厂商一如继往地投入本方向，布署节奏正在加快。', 12)

    if k % 4 == 1:
        # 英文引号 + 半角标点
        para(d, '业内把这一步称为"仿真到现实",相关工作(sim-to-real)已有大量积累。', 12)

    if k % 5 == 2:
        # 长串重复 + 实词重复
        para(d, '每项工作工作节奏如下表所示，需求分析与设计需求分析与设计'
                '两个阶段并行推进。', 12)

    # ---- 一组「标签：内容」，个别缺句号 ----
    heading(d, 3, f'{ch}.{sec}.1 {rng.choice(TOPICS)}')
    para(d, '时间窗口：2026 年第三季度', 12)   # 缺句号，兄弟们都有
    para(d, '参与主体：头部本体厂商 3 家，算法厂商 2 家，集成商 5 家。', 12)
    para(d, '核心结论：成本仍是首要约束，技术成熟度不是当前瓶颈。', 12)
    para(d, '数据来源：公开财报、厂商访谈与第三方出货量统计。', 12)

    if k % 6 == 1:
        para(d, f'详细口径参见 9.9.{k % 9 + 1} 节，此处不再展开。', 12)  # 死引用

    # ---- 列表：编号形态按小节轮换 ----
    heading(d, 3, f'{ch}.{sec}.2 能力要求')
    caps = CAPABILITIES[k % 8:k % 8 + 4] or CAPABILITIES[:4]
    if k % 2 == 1:
        for i, f in enumerate(caps, 1):
            para(d, f'{i}.{f}：需在开放环境下保持稳定，失败可自动回退', 12)
    else:
        for i, f in enumerate(caps, 1):
            para(d, f'{i}）{f}：需在开放环境下保持稳定，失败可自动回退', 12)

    # ---- 列表：无序符号按小节轮换 ----
    heading(d, 3, f'{ch}.{sec}.3 约束条件')
    bullet = '●' if k % 2 == 1 else '■'
    for f in CAPABILITIES[(k + 4) % 8:(k + 4) % 8 + 3] or CAPABILITIES[:3]:
        para(d, f'{bullet} {f}，并保证连续作业八小时不出现累积误差', 12)

    # ---- 表格 ----
    heading(d, 3, f'{ch}.{sec}.4 关键数据')
    header = ['序号', '阶段', '关键指标', '数值', '样本量']
    data = [[i, f'阶段{(i - 1) // 2 + 1}',
             CAPABILITIES[(i + k) % len(CAPABILITIES)],
             f'{rng.randint(60, 98)}%', rng.randint(80, 400)]
            for i in range(1, 7)]
    cap = f'表 {ch}-{sec} {title}关键数据'
    if k % 5 == 1:
        add_table(d, 7, 5, header, data, center=False, nil_borders=True)  # 表名缺失
    elif k % 5 == 2:
        for _ in range(3):
            para(d, rng.choice(LOREM))
        para(d, cap, 12)
        d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)   # 表名孤在页尾
        add_table(d, 7, 5, header, data, center=False)
    elif k % 5 == 3:
        para(d, cap, 12)
        add_table(d, 7, 5, header, data, center=False, wide=True)  # 超版心
    else:
        para(d, cap, 12)
        add_table(d, 7, 5, header, data, center=False)
    para(d, '')

    # ---- 图片 ----
    if k % 3 == 1:
        heading(d, 3, f'{ch}.{sec}.5 示意图')
        if k % 9 == 1:
            add_float_image(d, img)                     # 浮动图
            para(d, rng.choice(LOREM))
        else:
            pic = d.add_paragraph()
            pic.add_run().add_picture(str(img), width=Cm(11))
            pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if k % 6 == 1:
                para(d, f'图 {ch}-{sec} {title}示意', 12)
            # 其余的图注缺失

    # ---- 四级标题 + 少量带制表符的假标题 ----
    # 只在个别小节放，别铺满全篇 —— 上一版四百多行制表符清单，通篇像机器吐的。
    if k % 7 == 3:
        heading(d, 4, f'{ch}.{sec}.4.1 能力打分表')
        for f in CAPABILITIES[:5]:
            heading(d, 5, f, tabbed_value=f'{rng.choice([3.0, 3.5, 4.0, 4.5]):.1f}')

    if k % 11 == 5:
        heading(d, 4, f'{ch}.{sec}.4.2 深层结构')
        heading(d, 5, f'{ch}.{sec}.4.2.1 五级标题')
        heading(d, 6, f'{ch}.{sec}.4.2.1.1 六级标题（超出默认深度）')
        para(d, rng.choice(LOREM))

    # ---- 审阅痕迹 / 高亮 / 批注 ----
    if k % 12 == 4:
        add_tracked_change(d)
        pp = d.add_paragraph()
        run(pp, '这一段被人用荧光笔标了出来，需要复核。', 12, highlight='yellow')
        add_comment(pp, '这里的口径和第 1 章不一致，发版前确认一下。')

    if k % 13 == 6:
        pp = para(d, f'小结：{title}的判断到此为止，后续小节继续展开。', 12)
        add_bookmark(pp, f'_S{ch}_{sec}', 900 + k)

    if k % 17 == 9:
        new_section(d, redundant=True)      # 冗余分节符


def build_chapter(d, ch, name, subs, img, rng, counter):
    heading(d, 1, f'第 {ch} 章 {name}')
    if ch == 1:
        para(d, '研究说明', 12)              # 孤立短标签，夹在两个标题之间
    for sec, title in enumerate(subs, start=1):
        counter[0] += 1
        build_subsection(d, ch, sec, title, img, rng, counter[0])


# --------------------------------------------------------------------------
# 出厂自检
# --------------------------------------------------------------------------

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def assert_openable(path):
    """交货前先确认 Word 打得开。

    这份文档是**故意做坏**的，但坏也要坏在排版上。有几类毛病 Word 会直接判
    「文档已损坏」拒绝打开 —— 那样一条缺陷也演示不成，而且从生成到用户双击
    之间没有任何一步会发现，全靠对方报错才知道。所以在这里挡住。

    检查的都是 Word 加载时真的会拒绝的东西，不是排版好不好看。
    """
    import zipfile
    from lxml import etree
    problems = []
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        doc = etree.fromstring(z.read('word/document.xml'))

        # 1. pPr / rPr 必须是首子元素
        for tag, parent in (('pPr', 'p'), ('rPr', 'r')):
            n = sum(1 for e in doc.iter(W + parent)
                    if e.find(W + tag) is not None
                    and list(e).index(e.find(W + tag)) != 0)
            if n:
                problems.append(f'{n} 处 {tag} 不是 {parent} 的首子元素')

        # 2. 批注：id 要能在 comments.xml 里找到，start/end 要配对
        marks = {t: [e.get(W + 'id') for e in doc.iter(W + t)]
                 for t in ('commentRangeStart', 'commentRangeEnd',
                           'commentReference')}
        if any(marks.values()):
            if 'word/comments.xml' not in names:
                problems.append('正文有批注标记，却没有 word/comments.xml 部件')
            else:
                have = {e.get(W + 'id') for e in
                        etree.fromstring(z.read('word/comments.xml')).iter(W + 'comment')}
                miss = set().union(*marks.values()) - have
                if miss:
                    problems.append(f'批注 id 在 comments.xml 里不存在：{sorted(miss)}')
            if set(marks['commentRangeStart']) != set(marks['commentRangeEnd']):
                problems.append('commentRangeStart / End 没有配对')
            if 'word/comments.xml' in names:
                ct = z.read('[Content_Types].xml').decode('utf-8')
                rels = z.read('word/_rels/document.xml.rels').decode('utf-8')
                if 'comments+xml' not in ct:
                    problems.append('comments.xml 没在 [Content_Types].xml 里声明')
                if '/comments' not in rels:
                    problems.append('comments.xml 没在 document.xml.rels 里挂关系')

        # 3. 关系引用不能悬空
        rels = etree.fromstring(z.read('word/_rels/document.xml.rels'))
        have = {x.get('Id') for x in rels}
        used = {e.get(k) for e in doc.iter() for k in e.attrib
                if k.startswith(R)} - {None}
        if used - have:
            problems.append(f'引用了不存在的关系：{sorted(used - have)}')

    if problems:
        raise SystemExit('生成的文档 Word 打不开：\n  - ' + '\n  - '.join(problems))



def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out', nargs='?', default='演示-待排版.docx')
    ap.add_argument('--pages', type=int, default=200,
                    help='目标页数（靠章节数逼近，实际以渲染为准）')
    ap.add_argument('--seed', type=int, default=20260820)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    img = out.parent / '_demo_shot.png'
    tiny_png(img)

    d = Document()
    # 故意什么都不设：没有页眉、没有页码、页边距是 Word 默认值
    build_cover(d)
    build_static_toc(d)

    # 一级标题固定八个（研究报告不会有八十章）。页数靠每章下面的二级小节
    # 反复铺开来撑 —— 目标页数除以「每个小节约 5 页」，得到每章要几个小节。
    # 一级标题固定八个 —— 研究报告不会有八十章。页数靠每章十五个二级小节
    # 和它们下面的三四级标题铺出来，实测一个小节约 1.5 页（未排版）。
    counter = [0]
    for ch, (name, subs) in enumerate(CHAPTERS, start=1):
        n = max(1, round(len(subs) * args.pages / 180))
        full = (subs * ((n // len(subs)) + 1))[:max(len(subs), n)] \
            if n > len(subs) else subs[:n]
        build_chapter(d, ch, name, full, img, rng, counter)
    n_chapters = len(CHAPTERS)

    d.save(out)
    write_comments_part(out)
    img.unlink(missing_ok=True)
    assert_openable(out)

    print(f'已生成 {out}（{n_chapters} 个一级标题，{counter[0]} 个二级小节）')
    print(f'\n刻意做进去的缺陷共 {len(DEFECTS)} 类：')
    for i, x in enumerate(DEFECTS, 1):
        print(f'  {i:>2}. {x}')
    print('\n排版一遍看效果：')
    print(f'  python3 scripts/reflow.py {out} 排版稿.docx --style company --toc')
    print(f'  python3 scripts/textcheck.py 排版稿.docx -o 终稿.docx --report 检查报告.docx')
    return 0


if __name__ == '__main__':
    sys.exit(main())
