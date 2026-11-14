#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审阅痕迹的保留与清除。

两个方向都要测，而且**保留方向更重要** —— 误删批注不可撤销，而漏删顶多再跑一次。
"""

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'scripts'))

REFLOW = ROOT / 'scripts' / 'reflow.py'
HOSTILE = HERE / 'make_hostile.py'

results = []


def ok(name, cond, detail=''):
    results.append(cond)
    print(f'  {"ok  " if cond else "FAIL"}  {name}' + (f'   {detail}' if not cond else ''))


def counts(path):
    d = zipfile.ZipFile(path).read('word/document.xml').decode('utf-8')
    return {
        'comment_ref': d.count('commentReference'),
        'comment_range': d.count('commentRangeStart'),
        'ins': d.count('<w:ins '),
        'del': d.count('<w:del '),
        'highlight': d.count('w:highlight'),
        'shd_run': d.count('<w:shd '),
        'text': d,
    }


def run(src, out, *flags):
    r = subprocess.run([sys.executable, str(REFLOW), str(src), str(out),
                        '--style', 'company', '--no-conformance', *flags],
                       capture_output=True, text=True)
    return r


def main():
    tmp = Path(tempfile.mkdtemp())
    src = tmp / 'hostile.docx'
    subprocess.run([sys.executable, str(HOSTILE), str(src)],
                   check=True, capture_output=True)
    b = counts(src)
    if not (b['comment_ref'] and b['ins'] and b['del']):
        print('★ 测试素材里没有批注/修订，测不了')
        return 1

    # ---- 默认：一个都不许动 --------------------------------------------
    out = tmp / 'keep.docx'
    r = run(src, out)
    ok('默认不清理：退出码 0', r.returncode == 0, r.stderr[-300:])
    a = counts(out)
    ok('默认保留批注', a['comment_ref'] == b['comment_ref'],
       f'{b["comment_ref"]} → {a["comment_ref"]}')
    ok('默认保留批注范围', a['comment_range'] == b['comment_range'])
    ok('默认保留修订插入', a['ins'] == b['ins'], f'{b["ins"]} → {a["ins"]}')
    ok('默认保留修订删除', a['del'] == b['del'], f'{b["del"]} → {a["del"]}')

    # ---- 只删批注 -------------------------------------------------------
    out = tmp / 'nocomment.docx'
    r = run(src, out, '--drop-comments')
    ok('只删批注：退出码 0（不能因为 LOST 被自己拦下）', r.returncode == 0,
       r.stderr[-300:])
    a = counts(out)
    ok('批注引用清空', a['comment_ref'] == 0)
    ok('批注范围标记清空', a['comment_range'] == 0)
    ok('只删批注时修订不动', a['ins'] == b['ins'] and a['del'] == b['del'])
    z = zipfile.ZipFile(out).namelist()
    ok('comments.xml 留着但已清空（删掉部件会让 rels 悬空）',
       'word/comments.xml' in z
       and b'<w:comment ' not in zipfile.ZipFile(out).read('word/comments.xml'))

    # ---- 只接受修订 -----------------------------------------------------
    out = tmp / 'norev.docx'
    r = run(src, out, '--accept-revisions')
    ok('接受修订：退出码 0', r.returncode == 0, r.stderr[-300:])
    a = counts(out)
    ok('修订痕迹清空', a['ins'] == 0 and a['del'] == 0)
    ok('接受修订时批注不动', a['comment_ref'] == b['comment_ref'])
    # 接受 = 插入的留下、删除的消失。两者搞反的话被删的文字会复活。
    src_txt = zipfile.ZipFile(src).read('word/document.xml').decode()
    import re
    dels = re.findall(r'<w:delText[^>]*>([^<]+)</w:delText>', src_txt)
    ok('被删除的文字确实没了', all(x not in a['text'] for x in dels if x.strip()),
       f'仍能找到 {dels}')

    # ---- 全清 -----------------------------------------------------------
    out = tmp / 'clean.docx'
    r = run(src, out, '--clean-annotations')
    ok('全清：退出码 0', r.returncode == 0, r.stderr[-300:])
    a = counts(out)
    ok('全清后批注/修订/高亮都没了',
       a['comment_ref'] == 0 and a['ins'] == 0 and a['del'] == 0
       and a['highlight'] == 0)
    ok('全清后文档仍能通过 check.py',
       subprocess.run([sys.executable, str(ROOT / 'scripts' / 'check.py'),
                       str(out), '--quiet'], capture_output=True).returncode == 0)

    print(f'\n{sum(results)}/{len(results)} 通过')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
