# -*- coding: utf-8 -*-
"""把 Markdown 里的 Mermaid 流程图渲染成图片。

三级降级，**什么都不装也能出图**：

  1. `mmdc`（@mermaid-js/mermaid-cli）—— 全语法、最好看，但要拖 300MB
     Chromium，多数人不会装
  2. `dot`（Graphviz）—— 流程图效果很好，装起来很轻，但仍是系统级工具
  3. 内置 Pillow 渲染器 —— 零额外依赖（Pillow 本来就在依赖里），覆盖
     flowchart / graph 这个最常用的场景

这个降级顺序是为"把 skill 发给别人"设计的：对方零安装就能跑通，装了
Graphviz 效果更好，装了 mermaid-cli 最好。

内置渲染器支持的语法子集：

    flowchart TD / graph LR        方向：TD TB（上下）/ LR RL（左右）
    A[矩形]  B{菱形}  C(圆角)  D([体育场])  E((圆))
    A --> B                        实线箭头
    A -->|标签| B                  带标签
    A --- B                        实线无箭头
    A -.-> B                       虚线箭头

不支持时序图、甘特图、类图、状态图 —— 这些的布局算法完全不同，硬做出来
只会难看。遇到这类图会原样渲染成代码块并给出提示。
"""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None

# 内置渲染器只认这几种图；其余交给 mmdc，没有 mmdc 就降级成代码块

# 图内文字的目标字号（磅）和栅格分辨率（dpi）。
#
# **这两个数决定了「纸上看到的字有多大」，必须一起管。** 关键等式：
# 以 F 磅布局、按 D dpi 栅格化，再**按 px/D 英寸**插进 Word —— 纸上的字号
# 就精确等于 F 磅。任何一环用错数，字就跟着整张图一起被放大或缩小。
#
# 之前正是这里出的问题：按 192 dpi 渲染，但 PNG 里**没写 pHYs 块**，
# 读图的一方只好按默认 96 dpi 算，得出的物理宽度整整大一倍（15.7cm 而不是
# 7.8cm），超过版心又被缩回来 —— 图占满整幅、字比正文大一圈。
DIAGRAM_FONT_PT = 10.5      # 比正文小半号，中文文档里图内文字的惯例
DIAGRAM_DPI = 192           # 印刷够清晰，文件也不至于太大


def write_png_dpi(path, dpi=DIAGRAM_DPI):
    """给 PNG 补上 pHYs 块，声明它的物理分辨率。

    没有这一块，任何读图的人都只能按 96 dpi 猜 —— 一张 192 dpi 渲染的图会被
    当成两倍大。补上之后「图多大」就有据可依，不用到处传 dpi 参数。
    """
    import struct
    import zlib
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError:
        return False
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        return False
    ppm = int(round(dpi / 0.0254))              # 每米像素数
    body = struct.pack('>IIB', ppm, ppm, 1)
    chunk = (struct.pack('>I', len(body)) + b'pHYs' + body
             + struct.pack('>I', zlib.crc32(b'pHYs' + body) & 0xffffffff))

    # 逐块扫，已有 pHYs 就替换，否则插在第一个 IDAT 前面
    out, i, done = bytearray(data[:8]), 8, False
    while i < len(data) - 8:
        ln = struct.unpack('>I', data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        seg = data[i:i + 12 + ln]
        if typ == b'pHYs':
            out += chunk
            done = True
        elif typ == b'IDAT' and not done:
            out += chunk
            out += seg
            done = True
        else:
            out += seg
        i += 12 + ln
    out += data[i:]
    try:
        path.write_bytes(bytes(out))
    except OSError:
        return False
    return True


SUPPORTED_BUILTIN = ('flowchart', 'graph')

NODE_SHAPES = [
    (re.compile(r'^\(\((.*)\)\)$'), 'circle'),
    (re.compile(r'^\(\[(.*)\]\)$'), 'stadium'),
    (re.compile(r'^\[\((.*)\)\]$'), 'cylinder'),
    (re.compile(r'^\{(.*)\}$'), 'diamond'),
    (re.compile(r'^\((.*)\)$'), 'round'),
    (re.compile(r'^\[(.*)\]$'), 'rect'),
]

# A[标签] -->|边标签| B{标签}
EDGE_RE = re.compile(
    r'^\s*(?P<a>\w[\w\-]*)\s*(?P<abody>[\[\({].*?[\]\)}])?\s*'
    r'(?P<arrow>-{2,3}>|-{3}|-\.->|==>)\s*'
    r'(?:\|(?P<label>[^|]*)\|\s*)?'
    r'(?P<b>\w[\w\-]*)\s*(?P<bbody>[\[\({].*?[\]\)}])?\s*$')
NODE_ONLY_RE = re.compile(r'^\s*(?P<id>\w[\w\-]*)\s*(?P<body>[\[\({].*?[\]\)}])\s*$')
DIR_RE = re.compile(r'^\s*(?:flowchart|graph)\s+(TD|TB|BT|LR|RL)\s*$', re.I)
KIND_RE = re.compile(r'^\s*(\w+)')

CJK_FONTS = [
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
    '/System/Library/Fonts/PingFang.ttc',
    'C:/Windows/Fonts/msyh.ttc',
    'C:/Windows/Fonts/simhei.ttf',
]


def diagram_kind(code):
    for line in code.splitlines():
        line = line.strip()
        if not line or line.startswith('%%'):
            continue
        m = KIND_RE.match(line)
        return m.group(1).lower() if m else ''
    return ''


# --------------------------------------------------------------------------
# 解析
# --------------------------------------------------------------------------

def _shape_of(body):
    if not body:
        return 'rect', None
    body = body.strip()
    for rx, shape in NODE_SHAPES:
        m = rx.match(body)
        if m:
            return shape, m.group(1).strip().strip('"\'')
    return 'rect', body.strip('[](){}"\' ')


def parse_flowchart(code):
    """-> (direction, nodes{id:{label,shape}}, edges[(a,b,label,dashed)])"""
    direction = 'TD'
    nodes, edges = {}, []

    def touch(nid, body):
        shape, label = _shape_of(body)
        if nid not in nodes:
            nodes[nid] = {'label': label or nid, 'shape': shape}
        elif body:
            nodes[nid] = {'label': label or nid, 'shape': shape}

    for raw in code.splitlines():
        line = raw.strip()
        if not line or line.startswith('%%'):
            continue
        m = DIR_RE.match(line)
        if m:
            direction = m.group(1).upper()
            continue
        if re.match(r'^\s*(flowchart|graph)\b', line, re.I):
            continue
        # 一行里可能串联多段：A --> B --> C
        segs = re.split(r'(?<=[\]\)\}\w])\s+(?=-)', line)
        m = EDGE_RE.match(line)
        if m:
            touch(m.group('a'), m.group('abody'))
            touch(m.group('b'), m.group('bbody'))
            edges.append((m.group('a'), m.group('b'),
                          (m.group('label') or '').strip(),
                          '-.' in m.group('arrow')))
            continue
        m = NODE_ONLY_RE.match(line)
        if m:
            touch(m.group('id'), m.group('body'))
    return direction, nodes, edges


def back_edges(nodes, edges):
    """找出**回边**（构成环的那些边）。用 DFS 的灰色节点判定。

    流程图里回边太常见了：「失败案例回流」「重新处理」「打回上一步」，
    随手一画就是环。分层算法必须先把它们摘掉，否则整张图排不出来。
    """
    color = {n: 0 for n in nodes}       # 0 白 / 1 灰（在栈上）/ 2 黑
    outs = {n: [] for n in nodes}
    for i, (a, b, _l, _d) in enumerate(edges):
        if a in nodes and b in nodes:
            outs[a].append((b, i))
    back = set()

    def dfs(u):
        color[u] = 1
        for v, ei in outs[u]:
            if color[v] == 1:
                back.add(ei)            # 指回栈上的节点 → 回边
            elif color[v] == 0:
                dfs(v)
        color[u] = 2

    import sys as _sys
    limit = _sys.getrecursionlimit()
    _sys.setrecursionlimit(max(limit, len(nodes) * 4 + 100))
    try:
        for n in nodes:
            if color[n] == 0:
                dfs(n)
    finally:
        _sys.setrecursionlimit(limit)
    return back


def layer_nodes(nodes, edges):
    """把节点排进层。

    **先摘回边，再按最长路径定层。** 原来用的是 Kahn 算法：从入度为 0 的节点
    开始往下推。流程图但凡有一条回流边，就可能一个入度为 0 的节点都没有 ——
    这时它退化成「取第一个节点当起点」，推两层就推不动了，剩下的节点**全部
    塞进同一层**。实测

        A→B→C→D，D→E，E→A（回流），D→F，F→C（回流）

    排出来是 `A / B / C D E F` —— 后四个挤在一行，边标签压在框上，
    正是用户看到的那张图。

    最长路径定层保证「每个节点都排在它所有前驱的下一层」，这是分层图的基本
    要求；回边照画，只是不参与定层。
    """
    back = back_edges(nodes, edges)
    outs = {n: [] for n in nodes}
    preds = {n: [] for n in nodes}
    for i, (a, b, _l, _d) in enumerate(edges):
        if i in back or a not in nodes or b not in nodes or a == b:
            continue
        outs[a].append(b)
        preds[b].append(a)

    # 最长路径：rank(v) = max(rank(u) + 1)，u 是 v 的前驱
    rank = {}

    def rank_of(n, seen=None):
        if n in rank:
            return rank[n]
        seen = seen or set()
        if n in seen:                   # 摘完回边理论上不会有环，兜个底
            return 0
        seen = seen | {n}
        r = 0
        for u in preds[n]:
            r = max(r, rank_of(u, seen) + 1)
        rank[n] = r
        return r

    for n in nodes:
        rank_of(n)

    深 = max(rank.values()) + 1 if rank else 1
    layers = [[] for _ in range(深)]
    for n in nodes:                     # 保持源码里的出现顺序，图才稳定
        layers[rank[n]].append(n)
    layers = [L for L in layers if L]

    # 同层内按「前驱的平均位置」排一下，少几条交叉线
    index = {n: i for L in layers for i, n in enumerate(L)}
    for _ in range(2):
        for li in range(1, len(layers)):
            prev = {n: i for i, n in enumerate(layers[li - 1])}
            def key(n):
                ps = [prev[u] for u in preds[n] if u in prev]
                return (sum(ps) / len(ps)) if ps else index[n]
            layers[li] = sorted(layers[li], key=key)
    return layers


# --------------------------------------------------------------------------
# 内置渲染
# --------------------------------------------------------------------------

def _font(size):
    for p in CJK_FONTS:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    try:
        return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', size)
    except Exception:
        return ImageFont.load_default()


def _text_size(draw, text, font):
    box = draw.textbbox((0, 0), text, font=font)
    return box[2] - box[0], box[3] - box[1]


def _arrow(draw, p0, p1, color, dashed=False, width=3):
    import math
    x0, y0 = p0
    x1, y1 = p1
    if dashed:
        total = math.hypot(x1 - x0, y1 - y0)
        n = max(2, int(total / 12))
        for i in range(n):
            if i % 2:
                continue
            a = (x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n)
            b = (x0 + (x1 - x0) * (i + 1) / n, y0 + (y1 - y0) * (i + 1) / n)
            draw.line([a, b], fill=color, width=width)
    else:
        draw.line([p0, p1], fill=color, width=width)
    ang = math.atan2(y1 - y0, x1 - x0)
    h = 11
    draw.polygon([(x1, y1),
                  (x1 - h * math.cos(ang - 0.45), y1 - h * math.sin(ang - 0.45)),
                  (x1 - h * math.cos(ang + 0.45), y1 - h * math.sin(ang + 0.45))],
                 fill=color)


def render_builtin(code, out_path, font_pt=DIAGRAM_FONT_PT,
                   dpi=DIAGRAM_DPI):
    """纯 Pillow 渲染。scale=2 出两倍图，缩到文档里不糊。

    这是唯一真正需要 Pillow 的地方 —— 画图得有绘图库。没装 Pillow 时
    Mermaid 会降级成代码块并给出提示，其余功能完全不受影响。"""
    if Image is None:
        raise RuntimeError(
            '画图需要 Pillow（pip install Pillow），或者装 graphviz / mermaid-cli')
    direction, nodes, edges = parse_flowchart(code)
    if not nodes:
        raise ValueError('没有解析出任何节点')

    horizontal = direction in ('LR', 'RL')
    layers = layer_nodes(nodes, edges)

    # **字号按 pt→px 换算，和 graphviz 走同一套。** 1 磅 = 1/72 英寸，
    # 所以 F 磅在 D dpi 下就是 F*D/72 像素。这样两个后端画出来的图，
    # 按 px/dpi 插进 Word 之后字号一样大，换后端不会突然变个样子。
    FS = max(8, int(round(font_pt * dpi / 72.0)))
    scale = max(1.0, dpi / 96.0)          # 其余留白按分辨率等比放大
    PAD_X, PAD_Y = int(16 * scale), int(11 * scale)
    GAP_MAIN = int(42 * scale)   # 层与层之间（够放边标签就行，太大图会被拉得很长）
    GAP_CROSS = int(28 * scale)  # 同层之间
    MARGIN = int(26 * scale)

    probe = Image.new('RGB', (10, 10))
    pd = ImageDraw.Draw(probe)
    font = _font(FS)
    small = _font(int(FS * 0.8))

    box = {}
    for nid, n in nodes.items():
        tw, th = _text_size(pd, n['label'], font)
        w, h = tw + PAD_X * 2, th + PAD_Y * 2
        if n['shape'] == 'diamond':
            w, h = int(w * 1.45), int(h * 1.7)
        elif n['shape'] == 'circle':
            w = h = max(w, h)
        box[nid] = [w, h]

    # 每层的主轴尺寸 / 交叉轴总长
    layer_main = [max(box[n][1 if not horizontal else 0] for n in L) for L in layers]
    layer_cross = [sum(box[n][0 if not horizontal else 1] for n in L)
                   + GAP_CROSS * (len(L) - 1) for L in layers]

    # **层间距要按边标签算，不能用固定值。** 「失败案例回流」这种标签画在
    # 两层中间，层间距不够它就压在下一层的框上 —— 用户看到的就是文字和方框
    # 叠在一起。按「这一层往下发出的边里最长的那个标签」把间距撑开。
    rank_of_node = {n: li for li, L in enumerate(layers) for n in L}
    label_need = [0] * len(layers)
    for a, b, label, _d in edges:
        if not label or a not in rank_of_node or b not in rank_of_node:
            continue
        lw, lh = _text_size(pd, label, small)
        li = min(rank_of_node[a], rank_of_node[b])
        need = (lw if horizontal else lh) + 14 * scale
        label_need[li] = max(label_need[li], need)
    gaps = [max(GAP_MAIN, GAP_MAIN // 2 + label_need[li])
            for li in range(len(layers))]

    main_total = sum(layer_main) + sum(gaps[:-1] or [0])
    cross_total = max(layer_cross) if layer_cross else 100
    W = (cross_total if not horizontal else main_total) + MARGIN * 2
    H = (main_total if not horizontal else cross_total) + MARGIN * 2

    im = Image.new('RGB', (int(W), int(H)), (255, 255, 255))
    d = ImageDraw.Draw(im)

    FILL = {'rect': (219, 233, 250), 'round': (219, 240, 235),
            'diamond': (252, 240, 214), 'stadium': (228, 232, 246),
            'circle': (224, 240, 224), 'cylinder': (236, 232, 244)}
    LINE = (52, 84, 132)
    TEXT = (23, 38, 62)

    pos = {}
    main_at = MARGIN
    for li, L in enumerate(layers):
        cross_at = MARGIN + (cross_total - layer_cross[li]) / 2
        for nid in L:
            w, h = box[nid]
            if horizontal:
                x, y = main_at, cross_at
                cross_at += h + GAP_CROSS
            else:
                x, y = cross_at, main_at
                cross_at += w + GAP_CROSS
            pos[nid] = (x, y, w, h)
        main_at += layer_main[li] + gaps[li]

    # 已经放下的标签框，用来避让。**光把层间距撑开还不够** —— 同一个节点
    # 分出两条带标签的边时，两个标签落在几乎同一高度，会左右撞在一起，
    # 前一个的末尾被后一个的白底盖掉（实测「失败案例回流」被截成「失败案例回」）。
    placed_labels = []

    def _free_spot(x0, y0, x1, y1):
        """和已有标签重叠就沿主轴挪开，直到不撞。"""
        step = (12 * scale) if not horizontal else 0
        step_x = (12 * scale) if horizontal else 0
        for _ in range(12):
            hit = any(not (x1 <= ox0 or x0 >= ox1 or y1 <= oy0 or y0 >= oy1)
                      for ox0, oy0, ox1, oy1 in placed_labels)
            if not hit:
                break
            x0, x1 = x0 + step_x, x1 + step_x
            y0, y1 = y0 + step, y1 + step
        placed_labels.append((x0, y0, x1, y1))
        return x0, y0, x1, y1

    # 先画边，节点压在上面
    for a, b, label, dashed in edges:
        if a not in pos or b not in pos:
            continue
        ax, ay, aw, ah = pos[a]
        bx, by, bw, bh = pos[b]
        # 连接点按**相对位置**选，不能写死「从下边出、到上边进」。
        # 回边（「失败案例回流」那种指回上游的边）的目标在上方，写死的话
        # 线要从下框的底边一路穿过两个框画到上框的顶边 —— 看着就是几条
        # 莫名其妙横穿版面的斜线。
        if horizontal:
            if bx >= ax:
                p0, p1 = (ax + aw, ay + ah / 2), (bx, by + bh / 2)
            else:
                p0, p1 = (ax, ay + ah / 2), (bx + bw, by + bh / 2)
        else:
            if by >= ay:
                p0, p1 = (ax + aw / 2, ay + ah), (bx + bw / 2, by)
            else:
                p0, p1 = (ax + aw / 2, ay), (bx + bw / 2, by + bh)
        _arrow(d, p0, p1, LINE, dashed, width=max(2, scale))
        if label:
            # 标签放在**靠近起点的三分之一处**，不是正中间：正中间最容易和
            # 下一层的方框、以及别的边的标签撞在一起。
            f = 0.38
            mx = p0[0] + (p1[0] - p0[0]) * f
            my = p0[1] + (p1[1] - p0[1]) * f
            tw, th = _text_size(d, label, small)
            x0, y0, x1, y1 = _free_spot(mx - tw / 2 - 4 * scale,
                                        my - th / 2 - 2 * scale,
                                        mx + tw / 2 + 4 * scale,
                                        my + th / 2 + 3 * scale)
            d.rectangle([x0, y0, x1, y1], fill=(255, 255, 255))
            d.text((x0 + 4 * scale, y0 + 2 * scale), label, font=small, fill=TEXT)

    for nid, (x, y, w, h) in pos.items():
        shape = nodes[nid]['shape']
        fill = FILL.get(shape, FILL['rect'])
        if shape == 'diamond':
            d.polygon([(x + w / 2, y), (x + w, y + h / 2),
                       (x + w / 2, y + h), (x, y + h / 2)],
                      fill=fill, outline=LINE, width=max(2, scale))
        elif shape in ('circle', 'stadium', 'round'):
            r = h / 2 if shape != 'round' else 10 * scale
            d.rounded_rectangle([x, y, x + w, y + h], radius=r,
                                fill=fill, outline=LINE, width=max(2, scale))
        else:
            d.rounded_rectangle([x, y, x + w, y + h], radius=4 * scale,
                                fill=fill, outline=LINE, width=max(2, scale))
        label = nodes[nid]['label']
        tw, th = _text_size(d, label, font)
        d.text((x + (w - tw) / 2, y + (h - th) / 2 - 2), label, font=font, fill=TEXT)

    # Pillow 的 dpi= 参数会写 pHYs，但只有整数才靠谱；统一走自己那套，
    # 保证三个后端出来的 PNG 都带同样的物理尺寸信息。
    im.save(out_path)
    write_png_dpi(out_path, dpi)
    return out_path


# --------------------------------------------------------------------------
# Graphviz
# --------------------------------------------------------------------------

DOT_SHAPE = {'rect': 'box', 'round': 'box', 'diamond': 'diamond',
             'stadium': 'box', 'circle': 'circle', 'cylinder': 'cylinder'}





def _dot_font():
    """给 graphviz 挑一个**当前系统真的有**的中文字体。

    graphviz 的 `fontname` **不支持 CSS 那样的后备列表** —— 写
    `"Noto Sans CJK SC,Microsoft YaHei,SimHei"` 它会把整个字符串当成一个
    字体名去匹配，匹配不上就回落到默认西文字体，中文变方块或被丢掉。
    所以只能给一个名字，而且要按平台给。
    """
    import platform
    s = platform.system()
    if s == 'Windows':
        return 'Microsoft YaHei'
    if s == 'Darwin':
        return 'PingFang SC'
    # Linux：先按常见名字找，找不到再问 fontconfig。
    #
    # **不能直接信 `fc-match :lang=zh` 的结果** —— 它经常返回 DejaVu Sans
    # 这种根本没有汉字的字体（fontconfig 认为它「支持中文排版规则」，
    # 不等于「有中文字形」）。所以要拿一个真汉字去问：`:charset=4e2d`
    # （「中」的码位），能通过才算数。
    import subprocess as _sp
    for name in ('Noto Sans CJK SC', 'Source Han Sans SC',
                 'WenQuanYi Zen Hei', 'Noto Serif CJK SC'):
        try:
            r = _sp.run(['fc-list', '-f', '%{family}\n', f':family={name}'],
                        capture_output=True, text=True, timeout=10)
            if (r.stdout or '').strip():
                return name
        except Exception:                          # noqa: BLE001
            break
    try:
        r = _sp.run(['fc-match', '-f', '%{family}', 'sans-serif:charset=4e2d'],
                    capture_output=True, text=True, timeout=10)
        fam = (r.stdout or '').split(',')[0].strip()
        if fam:
            return fam
    except Exception:                              # noqa: BLE001
        pass
    return 'Noto Sans CJK SC'


def to_dot(code, font_pt=DIAGRAM_FONT_PT):
    direction, nodes, edges = parse_flowchart(code)
    rankdir = 'LR' if direction in ('LR', 'RL') else 'TB'
    font = _dot_font()
    # `charset="UTF-8"` 必须显式写。**不写的话 dot 按平台默认猜编码** ——
    # 中文 Windows 上猜成 GBK，而我们喂进去的是 UTF-8 字节，整张图的中文
    # 全变成「仿真环境批量生成 → ???ÀÕ滴???Áú???Éú」这样的乱码。
    # 图形本身完全正常，坏的只有文字，很容易误判成字体问题。
    out = [f'digraph G {{ charset="UTF-8"; rankdir={rankdir}; bgcolor="white";',
           f'  node [fontname="{font}", '
           'style="filled,rounded", fillcolor="#DBE9FA", color="#345484", '
           f'fontcolor="#17263E", fontsize={font_pt:g}];',
           f'  edge [fontname="{font}", color="#345484", fontsize={font_pt * 0.85:g}];']
    for nid, n in nodes.items():
        label = n['label'].replace('"', r'\"')
        shape = DOT_SHAPE.get(n['shape'], 'box')
        extra = ' fillcolor="#FCF0D6"' if n['shape'] == 'diamond' else ''
        out.append(f'  "{nid}" [label="{label}", shape={shape}{extra}];')
    for a, b, label, dashed in edges:
        attrs = []
        if label:
            attrs.append(f'label="{label}"')
        if dashed:
            attrs.append('style=dashed')
        out.append(f'  "{a}" -> "{b}" [{", ".join(attrs)}];')
    out.append('}')
    return '\n'.join(out)


def render_graphviz(code, out_path, font_pt=DIAGRAM_FONT_PT, dpi=DIAGRAM_DPI):
    dot = shutil.which('dot')
    if not dot:
        raise RuntimeError('graphviz 未安装')
    src = to_dot(code, font_pt)
    # **一定要自己编码成 UTF-8 字节。** `text=True` 会用 locale 的首选编码
    # 去编 —— 中文 Windows 上那是 cp936(GBK)，而 dot 按 UTF-8 读，
    # 出来整张图的中文全是乱码。这个坑不会报错，只会静默画错。
    r = subprocess.run([dot, '-Tpng', f'-Gdpi={dpi:g}', '-o', str(out_path)],
                       input=src.encode('utf-8'), capture_output=True,
                       timeout=60)
    if r.returncode != 0:
        err = (r.stderr or b'').decode('utf-8', 'replace')
        raise RuntimeError(f'dot 失败: {err[:200]}')
    write_png_dpi(out_path, dpi)     # graphviz 不写 pHYs，我们补上
    return out_path


# --------------------------------------------------------------------------
# mermaid-cli
# --------------------------------------------------------------------------

def render_mmdc(code, out_path):
    mmdc = shutil.which('mmdc')
    if not mmdc:
        raise RuntimeError('mmdc 未安装')
    with tempfile.NamedTemporaryFile('w', suffix='.mmd', delete=False,
                                     encoding='utf-8') as f:
        f.write(code)
        src = f.name
    try:
        r = subprocess.run([mmdc, '-i', src, '-o', str(out_path),
                            '-b', 'white', '-s', '2'],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not Path(out_path).exists():
            raise RuntimeError(f'mmdc 失败: {(r.stderr or r.stdout)[:200]}')
    finally:
        os.unlink(src)
    return out_path


# --------------------------------------------------------------------------
# 对外
# --------------------------------------------------------------------------

def render(code, out_dir, prefer=None, font_pt=DIAGRAM_FONT_PT,
           dpi=DIAGRAM_DPI):
    """-> (图片路径, 用了哪个后端, 警告信息或 None)

    prefer 可以指定 'mmdc' / 'graphviz' / 'builtin' 强制使用某一个。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.md5(code.encode('utf-8')).hexdigest()[:10]
    out = out_dir / f'mermaid-{digest}.png'
    kind = diagram_kind(code)

    order = ['mmdc', 'graphviz', 'builtin']
    if prefer in order:
        order = [prefer]
    # 内置和 graphviz 都只懂 flowchart；别的图型只有 mmdc 能画
    if kind and kind not in SUPPORTED_BUILTIN:
        order = [b for b in order if b == 'mmdc']
        if not order:
            return None, None, (
                f'这是 {kind} 图，内置渲染器只支持 flowchart/graph。'
                f'装 mermaid-cli（npm i -g @mermaid-js/mermaid-cli）后可渲染，'
                f'当前按代码块原样输出。')

    # **第一次要画流程图时，顺手把 graphviz 装上。**
    # 内置渲染器只是兜底，效果明显差一截；能无痛装就别让用户凑合。
    # `ensure_graphviz` 只在「当前是 root 或有免密 sudo」时才真的动手，
    # 否则立刻返回一条能复制的命令 —— 绝不会停在那儿等用户输密码。
    install_note = None
    if 'graphviz' in order and prefer is None and not shutil.which('dot'):
        try:
            from .require import ensure_graphviz
            okk, note = ensure_graphviz()
            if not okk:
                install_note = note
        except Exception:                          # noqa: BLE001
            pass

    errors = []
    for backend in order:
        try:
            if backend == 'mmdc':
                path = render_mmdc(code, out)
                write_png_dpi(path, DIAGRAM_DPI)
                return path, 'mmdc', None
            if backend == 'graphviz':
                return (render_graphviz(code, out, font_pt, dpi),
                        'graphviz', None)
            path = render_builtin(code, out, font_pt, dpi)
            # **成功也要说一声。** 内置渲染器是没有系统工具时的兜底：分层、
            # 连线、标签避让都是自己算的，复杂流程图（多分支、回流边）出来的
            # 效果明显不如 graphviz —— 线是直的、不绕开方框。以前它悄悄画完
            # 就完事，用户拿到一张勉强能看的图，完全不知道装个 graphviz
            # （apt install graphviz，几 MB）就能好一大截。
            hint = None
            if prefer != 'builtin':
                from .require import install_hint
                hint = ('Mermaid 用的是内置渲染器：流程图分支一多，连线不会'
                        '绕开方框。装 graphviz 效果明显更好 —— '
                        + (install_note or install_hint()))
            return path, 'builtin', hint
        except Exception as e:                     # noqa: BLE001
            errors.append(f'{backend}: {e}')
    return None, None, '；'.join(errors)
