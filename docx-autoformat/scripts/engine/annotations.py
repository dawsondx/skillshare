#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清理批注、修订痕迹、高亮 —— 也就是「把审阅痕迹抹掉，交一份干净稿」。

引擎默认**一个都不动**：批注是别人花时间写的意见，修订痕迹是协作记录，删错了
不可撤销。所以清理必须是用户明说的动作，不能顺手做。

三件事各有各的坑：

**修订痕迹不能靠删标签解决。** `w:ins`（插入）和 `w:del`（删除）是一对相反的东西：
接受修订 = 把 `w:ins` 的外壳拆掉但保留里面的文字，同时把 `w:del` 连内容一起删掉。
两个都删标签的话，被删除的文字会复活；两个都保留内容的话，文档里会同时出现
新旧两版文字。此外还有 `w:moveFrom`/`w:moveTo`（移动）和 `w:pPrChange`/
`w:rPrChange`/`w:tblPrChange`（格式修订），格式类的直接删标签就行。

**批注不止在正文里。** 正文里是 `w:commentRangeStart/End` 加一个带
`w:commentReference` 的 run，批注正文在 `word/comments.xml`，还有
`commentsExtended.xml` / `commentsIds.xml` / `people.xml` 三个附属部件。
只删正文里的引用，Word 打开时会因为悬空引用报错。

**高亮和底纹是两回事。** `w:highlight` 是荧光笔（有限的几个色名），`w:shd` 是
底纹（任意颜色）。用户说的「高亮」两种都可能是，所以都清。但**表格单元格的
`w:shd` 不能碰** —— 那是表格设计的一部分，不是审阅痕迹。
"""

import re
import shutil
import zipfile
from pathlib import Path

from docx.oxml.ns import qn

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'

# 只删标签、内容留下的：格式类修订
FORMAT_REVISIONS = ('w:pPrChange', 'w:rPrChange', 'w:tblPrChange',
                    'w:tcPrChange', 'w:trPrChange', 'w:sectPrChange',
                    'w:tblGridChange', 'w:cellIns', 'w:cellDel', 'w:cellMerge')

# 拆外壳、保留里面内容的：插入 / 移入
UNWRAP = ('w:ins', 'w:moveTo')

# 连内容一起删掉的：删除 / 移出
DROP = ('w:del', 'w:moveFrom')


def _unwrap(el):
    """把一个元素的孩子提到它自己的位置上，然后删掉它。"""
    parent = el.getparent()
    if parent is None:
        return
    i = list(parent).index(el)
    for child in list(el):
        parent.insert(i, child)
        i += 1
    parent.remove(el)


def accept_revisions(body):
    """接受所有修订：插入的留下，删除的消失，格式修订的痕迹清掉。

    返回 (接受的插入数, 接受的删除数, 消失的字符数)。字符数要报给完整性检查，
    否则它会把「接受删除」当成内容丢失，直接判 LOST 拒绝交付。
    """
    n_ins = n_del = n_chars = 0

    # 先处理删除：连内容一起走。文字在 w:delText 里，不是 w:t。
    for tag in DROP:
        for el in list(body.iter(qn(tag))):
            if el.getparent() is None:
                continue
            n_chars += sum(len(t.text or '') for t in el.iter(qn('w:delText')))
            n_chars += sum(len(t.text or '') for t in el.iter(qn('w:t')))
            n_del += 1
            el.getparent().remove(el)

    # 段落标记上的 w:del 表示「这一段被删了」—— 段落本身要和下一段合并。
    # 这件事没法只靠删标签做对，保守起见只清痕迹，段落留着（内容不会丢，
    # 顶多多一个空段落，后面的空段落清理会收走）。
    for rpr in list(body.iter(qn('w:rPr'))):
        parent = rpr.getparent()
        if parent is not None and parent.tag == qn('w:pPr'):
            for d in rpr.findall(qn('w:del')):
                rpr.remove(d)

    for tag in UNWRAP:
        for el in list(body.iter(qn(tag))):
            if el.getparent() is None:
                continue
            n_ins += 1
            _unwrap(el)

    for tag in FORMAT_REVISIONS:
        for el in list(body.iter(qn(tag))):
            if el.getparent() is not None:
                el.getparent().remove(el)

    return n_ins, n_del, n_chars


def drop_comments(body):
    """删掉正文里的批注引用。附属部件由 `purge_comment_parts` 收尾。"""
    n = 0
    for tag in ('w:commentRangeStart', 'w:commentRangeEnd'):
        for el in list(body.iter(qn(tag))):
            if el.getparent() is not None:
                el.getparent().remove(el)
    for ref in list(body.iter(qn('w:commentReference'))):
        n += 1
        run = ref.getparent()
        # 引用所在的 run 通常只装这一个引用，整条删掉；万一还有别的内容就只删引用
        if run is not None and run.tag == qn('w:r') and len(run) <= 2:
            if run.getparent() is not None:
                run.getparent().remove(run)
        elif run is not None:
            run.remove(ref)
    return n


def drop_highlight(body):
    """清掉荧光笔和字符底纹。**表格单元格的底纹不动** —— 那是表格设计。"""
    n = 0
    for rpr in body.iter(qn('w:rPr')):
        for h in list(rpr.findall(qn('w:highlight'))):
            rpr.remove(h)
            n += 1
        for s in list(rpr.findall(qn('w:shd'))):
            rpr.remove(s)
            n += 1
    # 段落级底纹（整段刷成黄色那种）也算审阅痕迹
    for ppr in body.iter(qn('w:pPr')):
        for s in list(ppr.findall(qn('w:shd'))):
            ppr.remove(s)
            n += 1
    return n


COMMENT_PARTS = ('word/comments.xml', 'word/commentsExtended.xml',
                 'word/commentsIds.xml', 'word/commentsExtensible.xml',
                 'word/people.xml')


def purge_comment_parts(docx_path):
    """把批注的附属部件清空 —— 只删正文引用会留下悬空批注，Word 会报错。

    做法是重打包：把 comments.xml 换成一个空的 `<w:comments/>`，其余批注部件
    整个拿掉，并从 `[Content_Types].xml` 和 rels 里摘掉对应条目。**不能只删文件**
    —— 部件没了但关系还在，Word 会直接判文档损坏。
    """
    path = Path(docx_path)
    tmp = path.with_suffix('.purge.tmp')
    empty = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             f'<w:comments xmlns:w="{W}"/>').encode('utf-8')
    drop = set(COMMENT_PARTS) - {'word/comments.xml'}

    with zipfile.ZipFile(path) as zin, \
            zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        names = set(zin.namelist())
        for item in zin.infolist():
            if item.filename in drop:
                continue
            data = zin.read(item.filename)
            if item.filename == 'word/comments.xml':
                data = empty
            elif item.filename == '[Content_Types].xml':
                s = data.decode('utf-8')
                for part in drop:
                    s = re.sub(rf'<Override[^>]*PartName="/{re.escape(part)}"[^>]*/>',
                               '', s)
                data = s.encode('utf-8')
            elif item.filename.endswith('.rels'):
                s = data.decode('utf-8')
                for part in drop:
                    tail = part.split('/')[-1]
                    s = re.sub(rf'<Relationship[^>]*Target="[^"]*{re.escape(tail)}"[^>]*/>',
                               '', s)
                data = s.encode('utf-8')
            zout.writestr(item, data)
        del names
    shutil.move(str(tmp), str(path))


def clean(body, revisions=False, comments=False, highlight=False):
    """按开关清理，返回一份统计。调用方负责把字符数报给完整性检查。"""
    stats = {}
    if revisions:
        n_ins, n_del, n_chars = accept_revisions(body)
        if n_ins:
            stats['revisions_accepted_ins'] = n_ins
        if n_del:
            stats['revisions_accepted_del'] = n_del
        if n_chars:
            stats['chars_revision_deleted'] = n_chars
    if comments:
        n = drop_comments(body)
        if n:
            stats['comments_dropped'] = n
    if highlight:
        n = drop_highlight(body)
        if n:
            stats['highlight_cleared'] = n
    return stats
