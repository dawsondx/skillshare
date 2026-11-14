# docx-autoformat

Word 全自动排版引擎。把 Markdown（或大模型的输出）生成为严格符合排版规范的 `.docx`，或把已有的乱格式 `.docx` 原地重排。

**能力全部通过命令行暴露** —— 所以它既是一个 Claude Skill，也是一套任何 agent、任何脚本、任何人都能直接调用的工具。

---

## 30 秒上手

```bash
python3 scripts/build.py 输入.md 输出.docx     # 直接用，缺的依赖它自己装
```

**不需要先装东西。** 唯一的硬依赖是 `python-docx`，脚本第一次跑的时候发现缺了会
自动装上（几百 KB 的纯 Python 包）。不想让它动你的环境：`AF_NO_AUTO_INSTALL=1`。

想一次装齐、顺便把可选组件也装上：

```bash
bash setup.sh --full             # LibreOffice / poppler / graphviz，需要 sudo
bash tests/run_all.sh            # 全套回归，全绿才算装对

python3 scripts/build.py 输入.md 输出.docx          # Markdown → Word
python3 scripts/reflow.py 乱的.docx 整齐的.docx      # 重排别人的 Word
```

## 重排一份真实文档的完整流程

对付作者写得很随意的长文档，四步都要走：

```bash
# 1 判断题：规则判不了的地方，导出来交给智能体裁决
python3 scripts/reflow.py 原文.docx --review-plan plan.json
#   ← 读 plan.json，逐条填 decision（不填按 default 走，可跳过）

# 2 图名：引擎补得出「图 2-5」，补不出「图斑多版本模型示意图」
python3 scripts/reflow.py 原文.docx --list-captions > caps.json
#   ← 按 context 里的章节路径和前一句话，把名字逐条填上

# 3 排版
python3 scripts/reflow.py 原文.docx 排版稿.docx \
        --style company --toc --decisions plan.json --captions 图名.json

# 4 文字校对：明确的错自动改，拿不准的出一份带页码的清单
python3 scripts/textcheck.py 排版稿.docx -o 终稿.docx --report 检查报告.docx
```

第 3 步结束会自动跑两件事：**规范符合性检查**（约 150 项，查段落有效格式而不是
样式定义）和 **OOXML 结构修复**（段落属性归位、悬空批注标记、settings 顺序 ——
这些会让 Word 拒绝打开，而 LibreOffice 和一般的检查工具都发现不了）。

## 交付前必查

```bash
python3 scripts/check.py 终稿.docx                  # 文档有没有坏
python3 scripts/conformance.py 终稿.docx --style company   # 合不合规范
```

**LibreOffice 打得开不等于 Word 打得开。** 转 PDF 成功、`check.py` 零错误的文件，
Word 照样可能弹「遇到错误」。有 XSD 校验工具的话，交付前跑一遍。

不带 `--style` 用的是 `cn-standard`：A4、页边距 2.54/3.18、一二级标题三号黑体、正文四号宋体、1.5 倍行距、首行缩进两字符、自动目录与多级编号、表注图注按章编号、目录罗马页码正文阿拉伯。

---

## 目录结构

```
docx-autoformat/
├── SKILL.md                    ← Claude 系读这个（Agent Skills 规范）
├── README.md                   ← 人类和其他 agent 读这个
├── AGENTS.md                   ← 通用 agent 的操作约定
├── requirements.txt
├── references/                 ← 深入文档，按需查
│   ├── markdown_conventions.md     输入语法
│   ├── style_packs.md              配置项全表
│   ├── text_cleanup.md             标点与空格细则
│   └── troubleshooting.md          实测踩坑记录
├── scripts/
│   ├── doctor.py               环境自检
│   ├── build.py                Markdown → docx
│   ├── reflow.py               重排已有 docx
│   ├── inspect_docx.py         从参考文档反推规范
│   ├── check.py                排版自检
│   ├── proofread.py            校对（批注 / 直接改）
│   ├── update_fields.py        域预更新（有损，慎用）
│   ├── typo_rules.json         高置信错别字表
│   ├── styles/                 风格包（纯 JSON，加规范不改代码）
│   │   ├── base.json
│   │   ├── cn-standard.json        默认
│   │   ├── cn-official.json        公文
│   │   ├── cn-thesis.json          学位论文
│   │   └── cn-resume.json          简历
│   └── engine/                 排版引擎（与规范解耦）
└── tests/
    ├── run_all.sh              全套回归
    ├── fixture*.md             覆盖全要素的样例
    └── test_*.py               单项测试
```

---

## 五个命令

| 命令 | 做什么 |
|---|---|
| `build.py 输入.md 输出.docx` | 生成规范文档 |
| `reflow.py 原.docx 新.docx` | 重排已有文档，**批注和修订全保留** |
| `inspect_docx.py 参考.docx -o 规范.json` | 照着一份文件反推出配置 |
| `check.py 文档.docx` | 交付前自检，有 ERROR 时退出码非零 |
| `proofread.py 文档.docx --extract` | 导出全文供校对 |

常用参数：

```bash
--style cn-thesis                       # 换风格包
--list-styles                           # 看有哪些
--set page.margin_left_cm=3.5           # 临时改一项
--config 我的规范.json                   # 用整套覆盖
--dump-config                           # 看合并后的完整配置
--dry-run                               # reflow 专用，先看分类结果
```

---

## 安装到各平台

### Claude Code

```bash
# 个人：~/.claude/skills/    项目：<项目>/.claude/skills/
cp -r docx-autoformat ~/.claude/skills/
```

放进去就能被自动发现，不需要注册。

### claude.ai

打包成 zip 后在 设置 → 功能 里上传（需要 Pro/Max/Team/Enterprise 且开启代码执行）。

```bash
cd docx-autoformat && zip -r ../docx-autoformat.zip .
```

### Claude API

通过 `/v1/skills` 上传。**注意**：API 的沙箱**没有网络、不能装包**，只有预装包可用。如果 `python-docx` 不在预装列表里，这个 skill 在 API 上跑不起来 —— 用 Claude Code 或本地更稳。

### Cursor / Cline / 其他编码 agent

不需要"安装"。把目录放进项目里，让 agent 读 `AGENTS.md` 或 `README.md`，它就会直接调命令行。

### 纯手工 / 脚本调用

就是普通 Python 脚本，`pip install python-docx Pillow` 之后直接跑。

---

## 环境要求

`python3 scripts/doctor.py` 会把下面这些逐条查一遍。

| 档位 | 组件 | 缺了会怎样 |
|---|---|---|
| **必需** | `python-docx` | 完全跑不起来 |
| 推荐 | `Pillow` | 只有 Mermaid 内置绘图受影响；图片尺寸探测有纯 Python 实现 |
| 推荐 | LibreOffice、`pdftoppm` | 无法转 PDF 核对版面 |
| 可选 | Graphviz | Mermaid 用内置渲染器，仍然出图 |
| 可选 | mermaid-cli | 时序图/甘特图画不了，flowchart 不受影响 |
| 可选 | 中文字体 | 只影响 PDF 预览和 Mermaid 出图，`.docx` 本身不受影响 |

**必需只有一个 pip 包**是刻意压出来的：图片尺寸探测、Mermaid 渲染、PDF 预览全都做了降级。

一键装：`bash setup.sh`。脚本自己也会检测，缺了会打印可直接执行的命令；设 `AF_AUTO_INSTALL=1` 则自动装上再继续。

---

## 三条主线

**生成** —— Markdown 写内容，引擎负责所有格式。标题不要手写编号、列表不要手写 `（1）`，这些由 Word 原生多级列表自动生成，用户之后在 Word 里增删章节，编号会自动重排。输入语法见 `references/markdown_conventions.md`。

**重排** —— 保留原 `document.xml` 正文，只替换样式定义并重新绑定段落。所以**批注、修订痕迹、超链接、公式、脚注全部存活**，脚本结束时打印 before→after 对照表，出现 `LOST` 直接非零退出。先跑 `--dry-run` 看分类结果。

**学格式** —— 用户单位/学校的规范网上搜不到，只存在于一份旧文件里。`inspect_docx.py` 把页边距、字体、字号、行距、编号格式读出来变成配置，并报告源文档自身哪里不一致。

---

## 设计约束

**加一套新规范 = 加一个 JSON 文件，不改代码。** 这条守不住，引擎和规范的分层就是假的。

**所有格式落在样式上，不逐段刷。** 这样用户能从 Word 的样式面板整体改，"清除格式"也不会毁掉版面，而且生成和重排两条路径共用同一套样式定义，不会各走各的。

**判不准就不动。** 标点、空格、错别字全部只在中文语境下处理；不成对的引号、JSON 键值对、代码、URL、版本号一律跳过。漏掉的用户自己看得见，改坏的要等到出事才发现。

**改格式可以全自动，改文字必须人确认。** 所以校对默认写成 Word 批注，只有那份"错的写法根本不成词"的高置信词表才自动替换。

---

## 测试

```bash
bash tests/run_all.sh                    # 全套回归
SLOW=1 python3 tests/test_pagination.py  # 分页孤行全量扫描
```

改动 `scripts/engine/` 里任何东西之后都要跑一遍。几个测试值得单独说：

- `test_punctuation.py` — 41 条用例，**大半是"不该改的没被改"**
- `test_typo_rules.py` — 词表的子串陷阱（`急待` 会把「紧急待命」改坏）
- `test_pagination.py` — 表题会不会孤零零留在上一页
- `assert_preserved.py` — 重排后批注/修订/超链接/公式是否还在

---

## 已知不覆盖

- **参考文献著录格式**（GB/T 7714、APA 的标点卷期页码规则）—— 那是内容规范化，不是排版
- **公文法定版式**（GB/T 9704 的红头、发文字号、成文日期）—— 页边距字体字号能做，法定要素没实现
- **多份文档合并** —— 请先合好再丢进来
- 时序图、甘特图、类图 —— 只有装了 mermaid-cli 才能画

出问题先看 `references/troubleshooting.md`，里面记的是实测结论不是猜测。
