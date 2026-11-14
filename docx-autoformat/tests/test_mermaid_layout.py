#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内置 Mermaid 渲染器：有回流边的流程图不许排塌。

内置渲染器是**没装 graphviz / mermaid-cli 时的兜底**，而「小白拿着就能用」
恰恰意味着大多数人走的就是这条路。它排坏了，用户看到的就是坏图。

真实反馈的那张图：

    flowchart TD
        A[仿真环境批量生成] --> B[策略预训练]
        B --> C[真机小样本微调]
        C --> D[真实场景部署]
        D -->|失败案例回流| E[场景库扩充]
        E --> A
        D -->|成功轨迹| F[数据集沉淀]
        F --> C

排出来是 `A / B / C D E F` —— 后四个方框挤在一行、互相压盖，边标签被截成
「失败案例回」。**根因是分层用了 Kahn 算法**：它从入度为 0 的节点往下推，
而这张图有两条回边（E→A、F→C），一个入度为 0 的节点都没有 —— 退化成
「取第一个节点当起点」，推两层就推不动，剩下的全塞进同一层。

现在的做法：先 DFS 摘掉回边，再按最长路径定层；层间距按边标签的尺寸撑开；
标签互相撞就沿主轴挪开；连接点按相对位置选（回边从上边出、进下边）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from engine.mermaid import (parse_flowchart, layer_nodes,   # noqa: E402
                            back_edges, render)

ok = fail = 0

CYCLIC = '''flowchart TD
    A[仿真环境批量生成] --> B[策略预训练]
    B --> C[真机小样本微调]
    C --> D[真实场景部署]
    D -->|失败案例回流| E[场景库扩充]
    E --> A
    D -->|成功轨迹| F[数据集沉淀]
    F --> C
'''


def check(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def main():
    import tempfile
    tmp = Path(tempfile.mkdtemp())
    _dir, nodes, edges = parse_flowchart(CYCLIC)

    # --- 1. 回边认得出来 ---------------------------------------------------
    back = back_edges(nodes, edges)
    labels = {(nodes[a]['label'], nodes[b]['label'])
              for i, (a, b, _l, _d) in enumerate(edges) if i in back}
    check('认出了两条回边', len(back) == 2, labels)

    # --- 2. 分层不塌 -------------------------------------------------------
    layers = layer_nodes(nodes, edges)
    got = [[nodes[n]['label'] for n in L] for L in layers]
    check('分成 5 层，不是 3 层', len(layers) == 5, got)
    check('每层最多 2 个节点（不许四个挤一行）',
          max(len(L) for L in layers) <= 2, got)

    rank = {n: li for li, L in enumerate(layers) for n in L}
    # 前向边必须严格往下走
    bad = [(nodes[a]['label'], nodes[b]['label'])
           for i, (a, b, _l, _d) in enumerate(edges)
           if i not in back and rank[b] <= rank[a]]
    check('前向边都往下走一层以上', not bad, bad)

    # --- 3. 画出来：竖版、标签不互相压 -------------------------------------
    import struct
    out, backend, hint = render(CYCLIC, tmp / 'p1', prefer='builtin')
    check('内置渲染跑通', out is not None and backend == 'builtin', backend)
    if out:
        head = Path(out).read_bytes()[:33]
        w, h = struct.unpack('>II', head[16:24])
        check('竖版而不是扁的（宽高比 < 1）', w / h < 1.0, f'{w}x{h}')

    # --- 4. 只有一条链时也别退化 -------------------------------------------
    chain = 'flowchart TD\n' + '\n'.join(
        f'    N{i}[第{i}步] --> N{i + 1}[第{i + 1}步]' for i in range(5))
    _d2, n2, e2 = parse_flowchart(chain)
    l2 = layer_nodes(n2, e2)
    check('直链分成 6 层', len(l2) == 6, [[n2[x]['label'] for x in L] for L in l2])

    # --- 5. 自环不许把算法转死 ---------------------------------------------
    selfloop = 'flowchart TD\n    A[甲] --> A\n    A --> B[乙]\n'
    _d3, n3, e3 = parse_flowchart(selfloop)
    l3 = layer_nodes(n3, e3)
    check('自环能排出来', len(l3) == 2, [[n3[x]['label'] for x in L] for L in l3])

    # --- 6. 走内置时必须提示可以装 graphviz --------------------------------
    # 以前它悄悄画完就完事，用户拿到一张勉强能看的图，完全不知道
    # 装个 graphviz 就能好一大截。
    import os
    saved = os.environ.get('PATH', '')
    os.environ['PATH'] = '/nonexistent'
    try:
        _o, b4, hint4 = render(CYCLIC, tmp / 'p2')
    finally:
        os.environ['PATH'] = saved
    check('没有系统工具时退到内置', b4 == 'builtin', b4)
    check('并且提示了装 graphviz',
          bool(hint4) and 'graphviz' in hint4, hint4)

    # 显式指定 builtin 就不啰嗦
    _o5, _b5, hint5 = render(CYCLIC, tmp / 'p3', prefer='builtin')
    check('显式指定 builtin 时不提示', hint5 is None, hint5)


    # --- 7. graphviz 自动安装：能装就装，装不了立刻放弃 --------------------
    # **绝不能停下来等密码。** 自动装如果卡在 sudo 提示上，比不装糟得多 ——
    # 整条流水线挂在那儿，用户还不知道为什么。
    import shutil as _sh
    import engine.require as R
    real_which = _sh.which
    try:
        _sh.which = lambda n, *a, **k: (None if n in ('dot', 'sudo', 'apt-get',
                                                      'dnf', 'yum', 'apk',
                                                      'brew', 'winget', 'choco')
                                        else real_which(n, *a, **k))
        R._SYS_TRIED.clear()
        okk, note = R.ensure_graphviz()
        check('装不了时干净返回 False', okk is False, (okk, note))
        check('并给出能直接复制的命令',
              bool(note) and ('install' in note), note)

        R._SYS_TRIED.clear()
        os.environ['AF_NO_SYSTEM_INSTALL'] = '1'
        try:
            okk2, note2 = R.ensure_graphviz()
        finally:
            os.environ.pop('AF_NO_SYSTEM_INSTALL', None)
        check('AF_NO_SYSTEM_INSTALL=1 能完全禁掉',
              okk2 is False and '禁用' in (note2 or ''), note2)

        R._SYS_TRIED.clear()
        R.ensure_graphviz()
        before = len(R._SYS_TRIED)
        R.ensure_graphviz()
        check('同一次运行不重复尝试安装', len(R._SYS_TRIED) == before)
    finally:
        _sh.which = real_which
        R._SYS_TRIED.clear()


    # --- 8. Markdown 引用块默认按正文排 ------------------------------------
    # Markdown 里的 `>` 多半只是作者想强调一段话。中文公文/技术文档没有
    # 「西式引用块」这种体裁 —— 排成左侧竖线 + 灰底 + 缩进，夹在满页宋体
    # 正文中间非常突兀，而且和「首行缩进两字符」的规范直接冲突。
    import subprocess
    import docx as _docx
    md = tmp / 'q.md'
    md.write_text('# 概述\n\n正文一段，说明背景与目标，句子要够长。\n\n'
                  '> 我们对这个行业最大的判断分歧不在技术能不能成，'
                  '而在成本什么时候降到工厂愿意批量采购的那条线以下。\n\n'
                  '正文二段，继续展开。\n', encoding='utf-8')
    build = ROOT / 'scripts' / 'build.py'
    for extra, want, label in (([], 'AF Body', '默认'),
                               (['--set', 'quote.as_body=false'],
                                'AF Quote', '关掉 as_body')):
        outd = tmp / f'q_{want}.docx'
        subprocess.run([sys.executable, str(build), str(md), str(outd),
                        '--style', 'company', '--no-conformance'] + extra,
                       capture_output=True, timeout=300)
        dd = _docx.Document(outd)
        got = next((q.style.name for q in dd.paragraphs
                    if '判断分歧' in (q.text or '')), None)
        check(f'引用块（{label}）→ {want}', got == want, got)


    # --- 9. graphviz 的中文：编码和字体 ------------------------------------
    # 用户装好 graphviz 之后，图形全对、**只有中文是乱码**
    # （「仿真环境批量生成」变成「???ÀÕ滴???Áú???Éú」）。两个原因叠在一起：
    #
    #   1. DOT 源没声明 charset，dot 按平台默认猜 —— 中文 Windows 猜成 GBK
    #   2. `subprocess(..., text=True)` 用 locale 首选编码去编字符串，
    #      中文 Windows 上就是 cp936，而我们以为传的是 UTF-8
    #
    # 两个都不报错，只会静默画错，很容易误判成「字体没装」。
    from engine.mermaid import to_dot, _dot_font
    src = to_dot(CYCLIC)
    check('DOT 源显式声明了 charset="UTF-8"',
          'charset="UTF-8"' in src, src.splitlines()[0])
    check('fontname 是单个字体名，不是逗号列表',
          ',' not in (_dot_font() or ''), _dot_font())

    # Linux 上挑出来的字体必须真的有汉字。`fc-match :lang=zh` 会返回
    # DejaVu Sans 这种没有中文字形的字体 —— fontconfig 认为它「支持中文
    # 排版规则」，不等于「有中文字形」。
    import platform
    import subprocess as _sp
    if platform.system() == 'Linux':
        try:
            r = _sp.run(['fc-list', '-f', '%{family}\n',
                         f':family={_dot_font()}:charset=4e2d'],
                        capture_output=True, text=True, timeout=10)
            check('挑的中文字体真的有汉字字形',
                  bool((r.stdout or '').strip()), _dot_font())
        except Exception:                          # noqa: BLE001
            pass

    if _sh.which('dot'):
        out9, b9, _h9 = render(CYCLIC, tmp / 'p9', prefer='graphviz')
        check('graphviz 渲染跑通', b9 == 'graphviz' and out9, b9)
        # 传字节而不是 str：拿 GBK 编码的源喂 dot，出来的图必然和 UTF-8 的不同
        gbk = _sp.run(['dot', '-Tpng', '-o', str(tmp / 'gbk.png')],
                      input=src.encode('gbk', 'replace'), capture_output=True)
        utf = _sp.run(['dot', '-Tpng', '-o', str(tmp / 'utf.png')],
                      input=src.encode('utf-8'), capture_output=True)
        if gbk.returncode == 0 and utf.returncode == 0:
            a = (tmp / 'gbk.png').read_bytes()
            b = (tmp / 'utf.png').read_bytes()
            check('GBK 和 UTF-8 喂进去结果不同（证明编码确实有影响）',
                  a != b, '一样大说明这个测试没测到东西')


    # --- 10. 图有多大、字有多大：必须可控且稳定 ----------------------------
    # 用户反馈「图片有点大，里面的字和正文不协调」。根因是**尺寸链断了**：
    # 按 192 dpi 渲染，但 PNG 里没写 pHYs 块，读图的一方只能按默认 96 dpi 猜，
    # 算出的物理宽度整整大一倍（15.7cm 而不是 7.8cm）—— 超过版心又被缩回来，
    # 图占满整幅、字比正文大一圈。
    #
    # 关键等式：以 F 磅布局、按 D dpi 栅格化，再按 px/D 英寸插进 Word，
    # 纸上的字号就**精确等于 F 磅**。三个环节任何一个用错数，字就跟着变。
    import struct as _st
    from engine.mermaid import DIAGRAM_DPI, write_png_dpi
    from engine.imagesize import size_cm

    for pref in (['builtin'] + (['graphviz'] if _sh.which('dot') else [])):
        o, _b, _h = render(CYCLIC, tmp / f'dpi_{pref}', prefer=pref)
        raw = Path(o).read_bytes()
        check(f'{pref}: PNG 写了 pHYs 块', b'pHYs' in raw[:2000], pref)
        w, _hh = _st.unpack('>II', raw[16:24])
        cm = size_cm(str(o))
        want_cm = w / DIAGRAM_DPI * 2.54
        check(f'{pref}: 物理尺寸按 {DIAGRAM_DPI}dpi 算，不是 96dpi',
              abs(cm[0] - want_cm) < 0.05, f'{cm[0]:.2f} vs {want_cm:.2f}')
        check(f'{pref}: 放得进 A4 版心（14.66cm），不用缩',
              cm[0] < 14.66, f'{cm[0]:.2f} cm')

    # 字号可配：调大一档，图必须跟着变大
    o1, _, _ = render(CYCLIC, tmp / 'f9', prefer='builtin', font_pt=9)
    o2, _, _ = render(CYCLIC, tmp / 'f16', prefer='builtin', font_pt=16)
    w1 = _st.unpack('>II', Path(o1).read_bytes()[16:24])[0]
    w2 = _st.unpack('>II', Path(o2).read_bytes()[16:24])[0]
    check('font_pt 真的起作用（9pt 的图比 16pt 的窄）', w1 < w2, (w1, w2))

    # 端到端：图在 Word 里的宽度 = 原生物理宽度（没有被拉伸）
    mdm = tmp / 'mm.md'
    mdm.write_text('# 概述\n\n正文一段，用来对比图里的字和正文协不协调。\n\n'
                   '```mermaid\n' + CYCLIC + '```\n\n正文二段。\n',
                   encoding='utf-8')
    outm = tmp / 'mm.docx'
    subprocess.run([sys.executable, str(build), str(mdm), str(outm),
                    '--style', 'company', '--no-conformance'],
                   capture_output=True, timeout=300)
    dm = _docx.Document(outm)
    shapes = list(dm.inline_shapes)
    check('图插进去了', len(shapes) == 1, len(shapes))
    if shapes:
        check('Word 里的宽度没被拉到版心宽（说明没有被放大）',
              shapes[0].width.cm < 12.0, f'{shapes[0].width.cm:.2f} cm')

    print(f'{ok}/{ok + fail} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
