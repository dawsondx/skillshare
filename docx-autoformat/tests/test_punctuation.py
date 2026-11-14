#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""标点规范化的单元测试。

这个模块唯一的风险是误伤，所以"不该改的没被改"的用例比"该改的改对了"更多。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
from engine.punctuation import normalize   # noqa: E402

FULL = {'fullwidth': True}
BRK = {'brackets': True}
FULL_BRK = {'fullwidth': True, 'brackets': True}

# (输入, 期望输出, 配置, 说明)
CASES = [
    # ---------- 该改的 ----------
    ('围绕"高效办成一件事"改革',
     '围绕“高效办成一件事”改革', None, '中文语境的双引号'),
    ('他说"OK"，然后走了',
     '他说“OK”，然后走了', None, '引号内是英文，但整句是中文'),
    ('建设"一网统管"平台，实现从"能用"向"好用"转变',
     '建设“一网统管”平台，实现从“能用”向“好用”转变', None, '一句多对引号'),
    ("这是'重点'内容",
     '这是‘重点’内容', None, '中文语境的单引号'),
    ('数据、平台、应用...三条主线',
     '数据、平台、应用……三条主线', None, '中文省略号'),
    ('全部完成 -- 无一遗漏',
     '全部完成 —— 无一遗漏', None, '中文破折号'),
    ('本项目分三期实施,每期六个月.',
     '本项目分三期实施，每期六个月。', FULL, '全角化（需显式开启）'),
    ('完成情况(截至年底)如下:',
     '完成情况（截至年底）如下：', FULL_BRK, '括号与冒号一起全角化'),
    ('完成情况(截至年底)如下',
     '完成情况（截至年底）如下', BRK, '只开 brackets：括号转，其余不动'),
    ('本项目(一期)投资 3860 万元',
     '本项目（一期）投资 3860 万元', BRK, '括号内含数字'),
    ('见 https://a.com/x?a=(1) 的说明',
     '见 https://a.com/x?a=(1) 的说明', BRK, 'URL 里的括号'),
    ('调用 `foo(bar)` 完成配置',
     '调用 `foo(bar)` 完成配置', BRK, '行内代码里的括号'),
    ('The function foo(x) returns a value',
     'The function foo(x) returns a value', BRK, '英文句子里的括号'),

    # ---------- 空格清理 ----------
    ('本项目  分三期   实施。',
     '本项目 分三期 实施。', None, '连续空格归一'),
    ('　　为贯彻落实相关部署，现通知如下。',
     '为贯彻落实相关部署，现通知如下。', None, '用全角空格顶的首行缩进'),
    ('  行首行尾都有空格   ',
     '行首行尾都有空格', None, '段首段尾空格'),
    ('采用 Spark 与 Flink 构建',
     '采用 Spark 与 Flink 构建', None, '中英文之间的空格默认保留 —— 删了更难读'),
    ('采用 Spark 与 Flink 构建',
     '采用Spark与Flink构建', {'_ws': {'cjk_latin_gap': True}},
     '要求贴紧的规范才显式开 cjk_latin_gap'),
    ('数据 、 平台 、 应用',
     '数据、平台、应用', None, '中文标点两侧的空格'),
    ('（ 截至年底 ）完成',
     '（截至年底）完成', None, '中文括号内侧空格'),

    # ---------- 空格：绝不能改的 ----------
    ('The quick brown fox jumps.',
     'The quick brown fox jumps.', None, '英文词间距是语法，保留'),
    ('访问 https://a.example.com/x  y 查看',
     '访问 https://a.example.com/x y 查看', None, 'URL 内部不动，外面照常归一'),
    ('联系 zhang.san@example.com 咨询',
     '联系 zhang.san@example.com 咨询', None, '邮箱不动'),
    ('执行 `git commit -m "fix  bug"` 提交',
     '执行 `git commit -m "fix  bug"` 提交', None, '行内代码里的空格不动'),

    # ---------- 绝不能改的 ----------
    ('He said "hello world" and left.',
     'He said "hello world" and left.', None, '纯英文句子'),
    ('See "Chapter 2, Section 3.1" for details.',
     'See "Chapter 2, Section 3.1" for details.', None, '英文引用'),
    ('printf("%s\\n", "test")',
     'printf("%s\\n", "test")', None, '代码'),
    ('调用 `printf("%s", "test")` 输出结果',
     '调用 `printf("%s", "test")` 输出结果', None, '行内代码被中文包围'),
    ('设置 `--set punctuation.fullwidth=true` 即可开启,注意大小写.',
     '设置 `--set punctuation.fullwidth=true` 即可开启，注意大小写。', FULL,
     '行内代码不动，但代码外的中文标点照常全角化'),
    ('配置项 "timeout": 30 需要调整',
     '配置项 "timeout": 30 需要调整', None, 'JSON 键名紧邻中文但改了就错'),
    ("don't worry, it's fine",
     "don't worry, it's fine", None, '英文缩写单引号'),
    ('访问 https://a.example.com/b?x=1&y=2 查看',
     '访问 https://a.example.com/b?x=1&y=2 查看', FULL, 'URL 里的标点'),
    ('圆周率 3.14，总计 1,000 元',
     '圆周率 3.14，总计 1,000 元', FULL, '小数点与千分位'),
    ('版本号 v1.2.3 已发布',
     '版本号 v1.2.3 已发布', FULL, '版本号'),
    ('邮箱 zhang.san@example.com 已失效',
     '邮箱 zhang.san@example.com 已失效', FULL, '邮箱'),
    ('文件名 config.json 与 data.csv',
     '文件名 config.json 与 data.csv', FULL, '文件扩展名'),
    ('参见 e.g. 附件二',
     '参见 e.g. 附件二', FULL, '英文缩写句点'),
    ('缺一个引号"在这里',
     '缺一个引号"在这里', None, '不成对的引号一律不动'),
    ('已经是“中文引号”了',
     '已经是“中文引号”了', None, '已规范的不重复处理'),
    ('wait... and then',
     'wait... and then', None, '英文省略号'),
    ('range 1--5 in English',
     'range 1--5 in English', None, '英文里的双减号'),
]


def main():
    bad = 0
    for src, want, cfg, note in CASES:
        cfg = dict(cfg or {})
        ws = cfg.pop('_ws', None)
        got, _ = normalize(src, cfg or None, whitespace=ws)
        ok = got == want
        if not ok:
            bad += 1
            print(f'  FAIL  {note}')
            print(f'        输入 {src!r}')
            print(f'        期望 {want!r}')
            print(f'        实际 {got!r}')
        else:
            print(f'  ok    {note}')
    print(f'\n{len(CASES) - bad}/{len(CASES)} 通过')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
