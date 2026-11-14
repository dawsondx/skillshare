#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校对工作流的测试。

批注在 PDF 预览里看不见（LibreOffice 默认不导出批注），所以这里改为直接
校验 OOXML 结构：批注部件、关系、内容类型、以及每条批注的三个锚点 id 是否
配对。id 对不上时 Word 会静默丢掉那条批注 —— 又是一个"打开正常但东西没了"
的失败模式。"""

import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
sys.path.insert(0, str(SCRIPTS))

from docx import Document                       # noqa: E402
from docx.shared import Pt                      # noqa: E402
from docx.oxml.ns import qn                     # noqa: E402

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'

NOTES = [
    {"find": "帐号", "suggest": "账号", "reason": "规范用字为「账」", "kind": "typo"},
    {"find": "本方案将被我们所实施。", "suggest": "我们将实施本方案。",
     "reason": "被动句冗余", "kind": "style"},
    {"find": "相关资料库", "suggest": "相关资料库", "reason": "跨 run 定位", "kind": "term"},
    {"find": "文档里没有这句话", "suggest": "x", "reason": "验证未命中提示", "kind": "typo"},
]


def make_doc(path):
    d = Document()

    def para(segs, size=12, bold=False):
        p = d.add_paragraph()
        for s in (segs if isinstance(segs, list) else [segs]):
            r = p.add_run(s)
            r.font.size = Pt(size)
            r.bold = bold
            r._element.get_or_add_rPr().get_or_add_rFonts().set(
                qn('w:eastAsia'), '宋体')

    para('1 项目概述', 16, True)
    para('本项目的帐号体系需要重新设计，帐号与权限分离管理。')
    para('本方案将被我们所实施。')
    # 故意把目标文字拆到三个 run 里
    para(['系统验证通过后方可访问相关', '资', '料库。'])
    para('专业术语不该被改：甲供材、标包划分、费率下浮均按招标文件执行。')
    d.save(str(path))


def check_structure(path):
    """-> 问题列表，空表示结构完好。"""
    problems = []
    z = zipfile.ZipFile(path)
    names = set(z.namelist())

    if 'word/comments.xml' not in names:
        return ['缺少 word/comments.xml']
    if COMMENTS_CT not in z.read('[Content_Types].xml').decode('utf-8'):
        problems.append('[Content_Types].xml 未登记 comments 部件')
    if 'comments.xml' not in z.read('word/_rels/document.xml.rels').decode('utf-8'):
        problems.append('document.xml.rels 未登记 comments 关系')

    import re
    comments = z.read('word/comments.xml').decode('utf-8')
    body = z.read('word/document.xml').decode('utf-8')
    declared = set(re.findall(r'<w:comment w:id="(\d+)"', comments))
    starts = set(re.findall(r'<w:commentRangeStart w:id="(\d+)"', body))
    ends = set(re.findall(r'<w:commentRangeEnd w:id="(\d+)"', body))
    refs = set(re.findall(r'<w:commentReference w:id="(\d+)"', body))

    if not declared:
        problems.append('comments.xml 里没有批注')
    for label, s in (('commentRangeStart', starts), ('commentRangeEnd', ends),
                     ('commentReference', refs)):
        if s != declared:
            problems.append(f'{label} 的 id 与 comments.xml 不一致：'
                            f'{sorted(s)} vs {sorted(declared)}')
    return problems


COMMENTS_CT = 'wordprocessingml.comments+xml'


def para_texts(path):
    d = Document(str(path))
    return [''.join(t.text or '' for t in p._p.iter(qn('w:t')))
            for p in d.paragraphs]


def main():
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / 'src.docx'
        notes = tmp / 'notes.json'
        make_doc(src)
        notes.write_text(json.dumps(NOTES, ensure_ascii=False), encoding='utf-8')

        # ---- 批注模式 ----
        out = tmp / 'commented.docx'
        r = subprocess.run([sys.executable, str(SCRIPTS / 'proofread.py'),
                            str(src), str(notes), '-o', str(out)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(f'  FAIL  批注模式退出码 {r.returncode}\n{r.stderr}')
            bad += 1
        else:
            print('  ok    批注模式运行')

        problems = check_structure(out)
        if problems:
            bad += 1
            print('  FAIL  批注 OOXML 结构')
            for p in problems:
                print(f'        {p}')
        else:
            print('  ok    批注 OOXML 结构（部件/关系/内容类型/三处 id 全部配对）')

        if '文档里没有这句话' in r.stderr:
            print('  ok    未命中的条目有明确提示')
        else:
            bad += 1
            print('  FAIL  未命中的条目没有提示')

        # 批注模式绝不能改动正文
        if para_texts(src) == para_texts(out):
            print('  ok    批注模式没有改动任何正文')
        else:
            bad += 1
            print('  FAIL  批注模式改动了正文')

        # ---- apply 模式 ----
        applied = tmp / 'applied.docx'
        subprocess.run([sys.executable, str(SCRIPTS / 'proofread.py'),
                        str(src), str(notes), '-o', str(applied), '--apply'],
                       capture_output=True, text=True)
        texts = ' '.join(para_texts(applied))
        for want, note in [('账号体系', '错别字已替换'),
                           ('我们将实施本方案。', '整句替换'),
                           ('访问相关资料库。', '跨 run 替换后文字连续'),
                           ('甲供材、标包划分、费率下浮', '专业术语未被波及')]:
            if want in texts:
                print(f'  ok    {note}')
            else:
                bad += 1
                print(f'  FAIL  {note}（找不到 {want!r}）')
        if '帐号' not in texts:
            print('  ok    原错别字已全部消失')
        else:
            bad += 1
            print('  FAIL  仍有未替换的「帐号」')

    print(f'\n{"全部通过" if not bad else str(bad) + " 项失败"}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
