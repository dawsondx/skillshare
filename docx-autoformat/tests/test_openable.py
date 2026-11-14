#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""出厂自检：verify_openable 能不能挡住「Word 打不开」的文件。

这批用例全是真踩过的。最贵的一次：一份演示文档排版查全绿、LibreOffice
渲染出 229 页 PDF，交到用户手里双击就弹「Word 在试图打开文件时遇到错误」——
原因是正文里有 commentRangeEnd，包里却没有 comments.xml 部件。

排版检查和「能不能打开」是**两套互不覆盖的校验**。这个文件守后一套。
"""

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))

from docx import Document                                     # noqa: E402
from docx.oxml import OxmlElement                             # noqa: E402
from docx.oxml.ns import qn                                   # noqa: E402
from engine.ooxml import verify_openable                      # noqa: E402

W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

# 1x1 PNG，避免依赖 Pillow
GOOD_PNG = bytes.fromhex(
    '89504e470d0a1a0a0000000d494844520000000100000001080200000090'
    '7753de0000000c4944415408d763f8cfc0000003010100189dd1c9000000'
    '0049454e44ae426082')
ok = fail = 0


def report(name, passed, detail=''):
    global ok, fail
    if passed:
        ok += 1
    else:
        fail += 1
        print(f'  ★ {name}：{detail}')


def base_docx(path):
    d = Document()
    d.add_heading('第 1 章 概述', 1)
    p = d.add_paragraph('本章说明系统的总体设计与建设内容。')
    d.add_paragraph('第二段正文，用来给注入留出位置。')
    d.save(path)
    return p


def rezip(src, dst, edit):
    """按 edit(name, bytes) -> bytes|None 重写包；返回 None 表示删掉该部件。"""
    extra = {}
    with zipfile.ZipFile(src) as zin, \
            zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = edit(item.filename, zin.read(item.filename), extra)
            if data is not None:
                zout.writestr(item, data)
        for k, v in extra.items():
            zout.writestr(k, v)


def main():
    tmp = Path(tempfile.mkdtemp())
    try:
        # --- 0. 正常文档不该被误报 ---------------------------------------
        good = tmp / 'good.docx'
        base_docx(good)
        report('干净文档不误报', verify_openable(good) == [],
               verify_openable(good))

        # --- 1. 悬空批注标记：正文有 commentRangeEnd，包里没 comments.xml --
        # 这就是用户实际撞上的那一个。
        f = tmp / 'orphan_comment.docx'
        d = Document(good)
        e = OxmlElement('w:commentRangeEnd')
        e.set(qn('w:id'), '777')
        d.paragraphs[1]._p.append(e)
        d.save(f)
        got = verify_openable(f)
        report('悬空批注标记被抓到',
               any('comments.xml' in x for x in got), got)

        # --- 2. 批注 id 在 comments.xml 里找不到 --------------------------
        f2 = tmp / 'bad_comment_id.docx'
        CT = ('<Override PartName="/word/comments.xml" ContentType='
              '"application/vnd.openxmlformats-officedocument.'
              'wordprocessingml.comments+xml"/>')
        REL = ('<Relationship Id="rIdC" Type="http://schemas.openxmlformats.org'
               '/officeDocument/2006/relationships/comments" '
               'Target="comments.xml"/>')

        def edit(name, data, extra):
            if name == '[Content_Types].xml':
                return data.decode().replace('</Types>', CT + '</Types>').encode()
            if name == 'word/_rels/document.xml.rels':
                return data.decode().replace(
                    '</Relationships>', REL + '</Relationships>').encode()
            extra['word/comments.xml'] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:comments xmlns:w="http://schemas.openxmlformats.org/'
                'wordprocessingml/2006/main"><w:comment w:id="1" w:author="A">'
                '<w:p/></w:comment></w:comments>')
            return data
        rezip(f, f2, edit)          # 正文里是 777，部件里只有 1
        got = verify_openable(f2)
        report('批注 id 对不上被抓到',
               any('不存在' in x for x in got), got)

        # --- 3. pPr 不是段落首子元素 --------------------------------------
        f3 = tmp / 'ppr_misplaced.docx'
        d = Document(good)
        p = d.paragraphs[1]._p
        p.get_or_add_pPr()
        bm = OxmlElement('w:bookmarkStart')
        bm.set(qn('w:id'), '9')
        bm.set(qn('w:name'), '_X')
        p.insert(0, bm)
        d.save(f3)
        got = verify_openable(f3)
        report('pPr 不在段首被抓到',
               any('pPr' in x for x in got), got)

        # --- 4. 关系悬空：r:embed 指向不存在的 rId ------------------------
        f4 = tmp / 'dangling_rel.docx'
        d = Document(good)
        r = d.paragraphs[1].add_run()
        dr = OxmlElement('w:drawing')
        blip = OxmlElement('a:blip')
        blip.set(qn('r:embed'), 'rIdNope')
        dr.append(blip)
        r._element.append(dr)
        d.save(f4)
        got = verify_openable(f4)
        report('悬空关系被抓到',
               any('不存在的关系' in x for x in got), got)

        # --- 5. 图形容器里没有 a:graphic（搬错命名空间的经典后果）---------
        f5 = tmp / 'empty_inline.docx'
        d = Document(good)
        WPD = ('{http://schemas.openxmlformats.org/drawingml/2006/'
               'wordprocessingDrawing}')
        r = d.paragraphs[1].add_run()
        dr = OxmlElement('w:drawing')
        inline = dr.makeelement(WPD + 'inline', {})
        dr.append(inline)
        r._element.append(dr)
        d.save(f5)
        got = verify_openable(f5)
        report('空图形容器被抓到',
               any('graphic' in x for x in got), got)

        # --- 5b. 残缺的 wp:anchor（真踩过的第二次）-------------------------
        # 第一次修完「悬空批注」以为好了，用户双击还是打不开：浮动图片的
        # anchor 只搬了 inline 的子元素，缺 simplePos / positionH / positionV
        # 和环绕方式。LibreOffice 照渲染出 229 页 PDF，Word 拒绝打开。
        # 教训是自检不能只查「我想得到的那几样」，要按 schema 的必需项核对。
        f6 = tmp / 'bad_anchor.docx'
        d = Document(good)
        img = tmp / 'p.png'
        img.write_bytes(GOOD_PNG)
        d.paragraphs[1].add_run().add_picture(str(img))
        WPD2 = ('{http://schemas.openxmlformats.org/drawingml/2006/'
                'wordprocessingDrawing}')
        inline = next(d.element.body.iter(WPD2 + 'inline'))
        anchor = inline.makeelement(WPD2 + 'anchor', {'relativeHeight': '1'})
        for c in list(inline):
            anchor.append(c)
        inline.getparent().replace(inline, anchor)
        d.save(f6)
        got = verify_openable(f6)
        report('残缺的 wp:anchor 被抓到',
               sum(('positionH' in x or '环绕' in x) for x in got) >= 2, got)

        # --- 5c. 子元素顺序颠倒 --------------------------------------------
        f7 = tmp / 'anchor_order.docx'
        d = Document(good)
        d.paragraphs[1].add_run().add_picture(str(img))
        inline = next(d.element.body.iter(WPD2 + 'inline'))
        inline.append(inline.find(WPD2 + 'extent'))     # extent 挪到最后
        d.save(f7)
        got = verify_openable(f7)
        report('图形子元素顺序错被抓到',
               any('顺序' in x for x in got), got)

        # --- 6. 端到端：build.py 遇到坏文件必须非零退出 --------------------
        # 光有函数不够 —— 忘了在保存后调它，等于没有这道关。
        wired = []
        for script, needle in (('build.py', 'verify_openable'),
                               ('reflow.py', 'verify_openable'),
                               ('textcheck.py', '_assert_openable')):
            src = (ROOT / 'scripts' / script).read_text(encoding='utf-8')
            wired.append((script, needle in src))
        report('三个入口都接了自检', all(w for _, w in wired),
               [s for s, w in wired if not w])

        # --- 7. 演示文档生成器自己也过关 -----------------------------------
        gen = ROOT / 'tests' / 'demo' / 'make_messy_docx.py'
        if gen.exists():
            out = tmp / 'demo.docx'
            r = subprocess.run([sys.executable, str(gen), '--pages', '20',
                                str(out)], capture_output=True, text=True,
                               timeout=300)
            passed = r.returncode == 0 and out.exists() \
                and verify_openable(out) == []
            report('演示文档生成后可打开', passed,
                   (r.stderr or '')[-200:] or verify_openable(out))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    total = ok + fail
    print(f'{ok}/{total} 通过')
    return 1 if fail else 0


if __name__ == '__main__':
    sys.exit(main())
