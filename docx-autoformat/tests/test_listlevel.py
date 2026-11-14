#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""有序列表定级 / 分组 / 标点的单元测试。

这一层是纯逻辑，不碰 OOXML，所以可以密集地测边界。重点是两个方向都要锁住：
同样是 `（1）`，在一份文档里是父、在另一份里是子，两种都得判对。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from engine.listlevel import assign, parse_marker, order_forms  # noqa: E402

results = []


def ok(name, got, want):
    good = got == want
    results.append(good)
    print(f'  {"ok  " if good else "FAIL"}  {name}')
    if not good:
        print(f'          期望 {want}\n          实际 {got}')


def mk(lines):
    """把几行文字变成 assign 要的结构。

    标记约定：
      行首 `~`  这一项**前面**夹了别的内容（正文 / 图 / 表）
      行尾 `>`  这一项**后面**跟着属于它的内容 —— 这是判引导语的关键信号
    """
    items = []
    for raw in lines:
        after = raw.endswith('>')
        s = raw.rstrip('>')
        before = s.startswith('~')
        s = s.lstrip('~')
        form, num, end = parse_marker(s)
        items.append({'form': form, 'num': num, 'num_id': None,
                      'text': s[end:], 'gap_before': before,
                      'gap_after': after, 'raw': s})
    return items


def levels(items):
    return [it['level'] for it in items]


def groups(items):
    return [it['group'] for it in items]


# --------------------------------------------------------------------------
# 记号识别
# --------------------------------------------------------------------------
ok('识别（1）', parse_marker('（1）甲')[:2], ('paren_num', 1))
ok('识别 1）', parse_marker('1）甲')[:2], ('num_paren', 1))
ok('识别 ①', parse_marker('①甲')[:2], ('circled', 1))
ok('识别 1.', parse_marker('1.甲')[:2], ('num_dot', 1))
ok('识别 一、', parse_marker('一、甲')[:2], ('cjk_dun', 1))
ok('识别（一）', parse_marker('（一）甲')[:2], ('paren_cjk', 1))
ok('1.5 倍行距 不是列表项', parse_marker('1.5 倍行距是标准')[0], None)
ok('2026.10 月 不是列表项', parse_marker('2026.10 月完成')[0], None)
ok('光一个（1）不算列表项', parse_marker('（1）')[0], None)
ok('版本0代表… 不是列表项', parse_marker('版本0代表初始版本，即底图。')[0], None)


# --------------------------------------------------------------------------
# 夹住关系定级
# --------------------------------------------------------------------------
a = mk(['（1）假设当前现状底图如下所示：',
        '1）空间单元表',
        '2）版本表',
        '（2）当现状底图发生变更如下所示：',
        '1）空间单元表'])
assign(a)
ok('用户文档：（1）是父，1）是子', levels(a), [0, 1, 1, 0, 1])

b = mk(['1.甲',
        '（1）子甲',
        '（2）子乙',
        '2.乙',
        '（1）子丙'])
assign(b)
ok('国标写法：1. 是父，（1）是子（结论相反）', levels(b), [0, 1, 1, 0, 1])

c = mk(['（1）甲', '（2）乙', '（3）丙'])
assign(c)
ok('只有一种形态 → 全是一级', levels(c), [0, 0, 0])

d = mk(['1.时间安排：2026年10月', '2.工作安排：'])
assign(d)
ok('只有 1. 一种形态 → 全是一级', levels(d), [0, 0])

e = mk(['（1）甲', '1）乙', '①丙', '2）丁', '（2）戊'])
assign(e)
ok('三级嵌套', levels(e), [0, 1, 2, 1, 0])

f = mk(['（1）甲', '1）乙', '（2）丙', '2）丁'])
assign(f)
ok('交替但仍有夹套 → 按夹套定', levels(f), [0, 1, 0, 1])


# --------------------------------------------------------------------------
# 分组：号码回退 = 作者重启了
# --------------------------------------------------------------------------
g = mk(['（1）快', '（2）稳', '（1）贵', '（2）重'])
assign(g)
ok('号码回退 → 分成两组', groups(g), [0, 0, 1, 1])

h = mk(['（1）甲', '（2）乙', '（2）丙', '（3）丁'])
assign(h)
ok('重号不算回退 → 仍是一组（顺手修正作者笔误）', groups(h), [0, 0, 0, 0])

i = mk(['（1）甲', '（1）乙', '（1）丙'])
assign(i)
ok('全是 (1) 不算回退 → 一组（修正复制粘贴没改号）', groups(i), [0, 0, 0])

j = mk(['（1）甲', '1）子一', '2）子二', '（2）乙', '1）子一', '2）子二'])
assign(j)
ok('子级跟着父级重启，但仍是同一组一级', groups(j), [0, 0, 0, 0, 1, 1])

k = [{'form': 'num_paren', 'num': 1, 'num_id': '22', 'text': '空间单元表',
      'gap_before': False},
     {'form': 'num_paren', 'num': 2, 'num_id': '22', 'text': '版本表',
      'gap_before': False},
     {'form': 'num_paren', 'num': 1, 'num_id': '23', 'text': '空间单元表',
      'gap_before': False}]
assign(k)
ok('原文换了 numId 实例 → 新组', groups(k), [0, 0, 1])


# --------------------------------------------------------------------------
# 标点
# --------------------------------------------------------------------------
# 引导语（冒号收尾）只管自己，不拖累兄弟。
#   工作安排：           ← 引出下面的表格，句号由那段带 → 不加
#   时间安排：2026年10月  ← 冒号后有内容，这一项自己讲完了 → 加
p1 = mk(['1.时间安排：2026年10月', '2.工作安排：'])
assign(p1)
ok('引导语不加、讲完了的要加', [x['no_punct'] for x in p1], [False, True])

p1b = mk(['（1）时间安排：2026年10月', '（2）工作安排：>', '~（3）工作内容：>'])
assign(p1b)
ok('引导语后面跟的内容只归它自己，不影响兄弟',
   [x['no_punct'] for x in p1b], [False, True, True])

p2 = mk(['（1）查得快', '（2）信得过', '（3）写得省'])
assign(p2)
ok('普通枚举 → 加句号', [x['no_punct'] for x in p2], [False, False, False])

p3 = mk(['（1）总体目标>', '~（2）建设内容>'])
assign(p3)
ok('每一项后面都跟着自己的内容 → 都是引导语，不加标点',
   [x['no_punct'] for x in p3], [True, True])

p4 = mk(['（1）甲', '（2）乙？', '（3）丙'])
assign(p4)
# no_punct 只回答「该不该有」，不回答「有没有」。
# 已经带问号的那条由 unify_list_ending 保留，不在这一层判。
ok('已有标点不影响「该不该有」的判断',
   [x['no_punct'] for x in p4], [False, False, False])

# 分组引导语（「第一阶段：」）落在组与组之间，不是「夹在列表项中间的正文」。
# 算进去的话整级都判成标题式，几十条长句子全都不加句号 —— 踩过。
q = mk(['1）业务需求调研与分析：与业务部门深入沟通，形成数据需求规格说明文件',
        '2）数据源与接口技术调研：与平台技术团队对接，评估确定技术路径',
        '~1）开发环境与联调通道搭建：在测试环境部署服务框架，打通网络连接',
        '2）接口协议与 API 文档定义：详细定义每个接口的 URL、方法、状态码'])
assign(q)
ok('组边界的引导语不算「夹在中间」→ 仍是枚举式，加句号',
   [x['no_punct'] for x in q], [False, False, False, False])

# 对照：同一组内部真的夹了正文 —— 那才是标题式
q2 = mk(['（1）总体目标>', '~（2）建设内容>', '~（3）实施步骤>'])
assign(q2)
ok('每项后面各跟一段内容 → 都是引导语，不加标点',
   [x['no_punct'] for x in q2], [True, True, True])

# 组尾那一项后面跟的是**分组引导语**（「第二阶段：…」），不是它的内容。
# 不排掉的话每组最后一项都被误判成引导语 —— 实测 13 条六十多字的完整句子丢了句号。
q3 = mk(['1）接口与安全详细设计：完成接口参数、错误码与加解密方式设计',
         '2）高可用性设计：包括失败重试、熔断降级策略，确保接口高可用>',
         '~1）基础框架搭建：完成项目开发环境初始化与依赖集成',
         '2）接口协议定义：详细定义每个接口的方法与状态码'])
assign(q3)
ok('组尾后面是分组引导语 → 不算它的内容，照样加句号',
   [x['no_punct'] for x in q3], [False, False, False, False])

p5 = mk(['（1）父一：', '1）子一', '2）子二', '（2）父二：', '1）子三'])
assign(p5)
ok('父级有冒号不影响子级', [x['no_punct'] for x in p5],
   [True, False, False, True, False])



# --------------------------------------------------------------------------
# 端到端：真的重排一份文档，看渲染出来的编号
# --------------------------------------------------------------------------

def e2e():
    import subprocess
    import shutil
    import tempfile
    from docx import Document
    from docx.shared import Pt

    tmp = Path(tempfile.mkdtemp())
    src, out = tmp / 'in.docx', tmp / 'out.docx'
    d = Document()

    def para(txt, style=None):
        p = d.add_paragraph(style=d.styles[style]) if style else d.add_paragraph()
        if txt:
            p.add_run(txt).font.size = Pt(12)

    para('2.3.1 与「京办」互通', 'Heading 3')
    para('（1）假设当前现状底图如下所示：')
    para('这里是夹在中间的一段说明正文。' * 3)
    para('1）空间单元表')
    para('版本0代表初始版本，即底图。')
    para('2）版本表')
    para('（2）当现状底图发生变更如下所示：')
    para('1）空间单元表')
    para('2.3.2 接口开发', 'Heading 3')
    para('1.时间安排：2026年10月')
    para('2.工作安排：')
    para('2.3.3 核心价值', 'Heading 3')
    para('（1）查得快')
    para('（2）信得过')
    para('（3）写得省')
    d.save(src)

    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(src), str(out), '--style', 'company',
                        '--no-toc', '--no-conformance'],
                       capture_output=True, text=True)
    ok('端到端：重排跑通', r.returncode, 0)
    if r.returncode:
        print(r.stderr[-400:])
        return

    if not shutil.which('soffice') or not shutil.which('pdftotext'):
        print('  SKIP  渲染校验需要 LibreOffice + pdftotext')
        return
    subprocess.run(['soffice', '--headless', '--convert-to', 'pdf',
                    '--outdir', str(tmp), str(out)], capture_output=True, timeout=180)
    txt = subprocess.run(['pdftotext', '-layout', str(tmp / 'out.pdf'), '-'],
                         capture_output=True, text=True).stdout
    lines = [x.strip() for x in txt.splitlines() if x.strip()]

    def seq(*keys):
        """按关键词取出这些行渲染后的开头记号。"""
        got = []
        for k in keys:
            hit = next((x for x in lines if k in x), None)
            got.append(hit.split(k)[0].strip() if hit else '缺失')
        return got

    ok('端到端：（1）1）2）（2）1） 层级与连续性',
       seq('假设当前现状底图', '空间单元表', '版本表', '当现状底图发生变更'),
       ['（1）', '1）', '2）', '（2）'])
    ok('端到端：1. 转成（1）（2）',
       seq('时间安排', '工作安排'), ['（1）', '（2）'])
    ok('端到端：跨标题后编号重新从（1）起',
       seq('查得快', '信得过', '写得省'), ['（1）', '（2）', '（3）'])
    ok('端到端：冒号保住了，没被当标点抹掉',
       [any('如下所示：' in x for x in lines), any('工作安排：' in x for x in lines)],
       [True, True])
    ok('端到端：枚举组加了句号',
       [any(x.endswith('查得快。') for x in lines)], [True])
    ok('端到端：带冒号的组没加句号',
       [any('工作安排：。' in x for x in lines)], [False])


def e2e_keep_existing_period():
    """原文已经写对的句号，不能在重排时被抹掉。

    踩过一次，而且**极其隐蔽**：`no_punct` 这个标志同时被用来表示「不该有句号」
    和「已经有句号」，调用方看到它就去剥行末标点 —— 于是原文 69 条正确的句号
    一条条消失，而分类日志里一切正常，因为分类确实判对了。
    """
    import subprocess
    import tempfile
    from docx import Document
    from docx.shared import Pt

    tmp = Path(tempfile.mkdtemp())
    src, out = tmp / 'k_in.docx', tmp / 'k_out.docx'
    # 样本要有真实结构 —— 只有三行的文档里，引擎没有任何依据分辨
    # 「3）这一条…」是列表项还是标题，会按外观猜，测的就不是想测的东西了。
    d = Document()
    for lv, txt in ((1, '第 1 章 系统建设'), (2, '1.1 总体方案'), (3, '1.1.1 接口开发')):
        h = d.add_paragraph(style=d.styles[f'Heading {lv}'])
        h.add_run(txt).font.size = Pt(16 - lv)
    d.add_paragraph('本节说明接口开发的具体安排与分工。' * 2).runs[0].font.size = Pt(12)
    for txt in ('1）业务需求调研与分析：与业务部门深入沟通，形成数据需求规格说明文件。',
                '2）数据源与接口技术调研：与平台技术团队对接，评估确定技术路径。',
                '3）这一条原文漏了句号，应该补上，内容也足够长可以当完整句子看'):
        d.add_paragraph(txt).runs[0].font.size = Pt(12)
    d.save(src)

    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(src), str(out), '--style', 'company',
                        '--no-toc', '--no-conformance'], capture_output=True, text=True)
    ok('保留句号用例：重排跑通', r.returncode, 0)
    if r.returncode:
        print(r.stderr[-300:])
        return
    got = [p.text.strip().endswith('。') for p in Document(out).paragraphs
           if (p.style.name or '').startswith('AF List') and p.text.strip()]
    ok('原文已有的句号保住了，漏的那条补上了', got, [True, True, True])


def e2e_bold():
    """列表号不能因为原文段落标记加粗就跟着粗。

    Word 在编号定义没显式说粗细时，用**段落标记**（回车符）的格式渲染号码。
    原文段落标记上挂着 <w:b/>，输出就是「**（1）**假设…」—— 正文不粗、号码粗。
    """
    import subprocess
    import tempfile
    import zipfile
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    tmp = Path(tempfile.mkdtemp())
    src, out = tmp / 'b_in.docx', tmp / 'b_out.docx'
    d = Document()
    h = d.add_paragraph(style=d.styles['Heading 3'])
    h.add_run('2.3.1 测试小节').font.size = Pt(14)
    for txt in ('（1）第一条：', '（2）第二条：'):
        par = d.add_paragraph()
        r = par.add_run(txt)
        r.font.size = Pt(12)
        r.bold = True
        ppr = par._p.get_or_add_pPr()
        rpr = OxmlElement('w:rPr')
        rpr.append(OxmlElement('w:b'))
        ppr.insert(0, rpr)          # 段落标记也加粗 —— 号码的粗就是从这来的
    d.save(src)

    r = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'reflow.py'),
                        str(src), str(out), '--style', 'company',
                        '--no-toc', '--no-conformance'], capture_output=True, text=True)
    ok('加粗用例：重排跑通', r.returncode, 0)
    if r.returncode:
        print(r.stderr[-300:])
        return

    doc = Document(out)
    marks = []
    for par in doc.paragraphs:
        if '第一条' in par.text or '第二条' in par.text:
            ppr = par._p.find(qn('w:pPr'))
            mk = ppr.find(qn('w:rPr')) if ppr is not None else None
            marks.append(mk is not None and mk.find(qn('w:b')) is not None)
    ok('段落标记上的加粗被清掉了（否则号码会是粗的）', marks, [False, False])

    import re as _re
    x = zipfile.ZipFile(out).read('word/numbering.xml').decode()
    m = _re.search(r'<w:lvl [^>]*>(?:(?!</w:lvl>).)*?（%1）(?:(?!</w:lvl>).)*?</w:lvl>',
                   x, _re.S)
    ok('编号定义显式声明了不加粗（空着不等于不加粗）',
       bool(m) and '<w:b w:val="0"/>' in m.group(0), True)


e2e()
e2e_bold()
e2e_keep_existing_period()

print(f'\n{sum(results)}/{len(results)} 通过')
sys.exit(0 if all(results) else 1)
