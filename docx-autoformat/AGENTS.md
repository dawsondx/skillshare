# 给 Agent 的操作约定

面向任何能执行 shell 的 agent（Cursor、Cline、Windsurf、自建 Agent 等）。
Claude 系请读 `SKILL.md`，内容更完整。

## 这是什么

一套 Word 排版工具，能力全部通过命令行暴露。你不需要理解它的内部实现，
只要按下面的流程调命令即可。

## 动手之前必须问用户

排版任务几乎总是欠定义的。**不要假设默认值就是用户要的**，先确认：

1. **哪套规范** —— 用户有没有单位/学校的模板文件？**如果有，一定要先要过来跑
   `inspect_docx.py`**，这比任何预设都准。没有就用默认的 `cn-standard`。
2. **要不要封面、目录、页码、页眉**
3. **有没有要偏离规范的地方** —— "页边距改 3 厘米""标题别加粗"。很多人要的是
   "以这套为基础改几处"，不是照搬。
4. **重排已有文档时**：里面有没有批注和修订痕迹？（会保留，但要让用户知道）

## 缺依赖怎么办

硬依赖只有 `python-docx`。用户报错缺它时**直接装，不用问**：

```bash
pip install python-docx || pip install python-docx --break-system-packages
```

脚本会自己检测并打印可执行的命令，退出码 2。也可以 `AF_AUTO_INSTALL=1` 让它自己装。

**但不要擅自装 LibreOffice、Graphviz、mermaid-cli** —— 系统级软件，体积大、要
sudo，必须先问用户。它们全都有降级路径，不装也能用。

## 标准流程

### 生成文档

```bash
python3 scripts/doctor.py                       # 首次使用先自检
python3 scripts/build.py 内容.md 输出.docx       # 默认 cn-standard
python3 scripts/check.py 输出.docx               # 必做，ERROR 时退出码非零
```

写 Markdown 之前**先读 `references/markdown_conventions.md`** —— 输入语法是
刻意收窄的：标题不写编号、列表不写 `（1）`、表题用 `Table:` 开头。

### 重排已有文档

```bash
python3 scripts/reflow.py 原.docx --dry-run                    # 先看分类
python3 scripts/reflow.py 原.docx 新.docx --style cn-standard  # 再执行
```

**必须先 `--dry-run` 并把分类结果给用户看。** 段落分类是启发式的，用户比程序
更清楚哪段是标题。

输出末尾有 before→after 对照表。**出现 `LOST` 就不要交付**，说明有内容丢了。

### 照着参考文档做格式

```bash
python3 scripts/inspect_docx.py 参考.docx -o 规范.json
python3 scripts/build.py 内容.md 输出.docx --config 规范.json
```

`inspect_docx.py` 的输出里有一致性统计。**把 `review these before using the
result` 那段读给用户听** —— 源文档自己不一致时脚本取的是众数，那是个猜测。

### 校对

```bash
python3 scripts/proofread.py 文档.docx --extract > 全文.txt   # 1 导出通读
# 2 你读全文，把可疑处写成 JSON：
#   [{"find":"原文","suggest":"建议","reason":"理由","kind":"typo"}]
python3 scripts/proofread.py 文档.docx 意见.json -o 带批注.docx  # 3 写成批注
```

**默认必须用批注模式**，让用户在 Word 里逐条决定。只有用户明确说"直接改"才
加 `--apply`。原因：格式错了肉眼看得见，文字改错了看不出来 —— 标书里的
「甲供材」「标包」，任何通用规则都会判成错别字。

内置高置信词表可以直接自动改：`--auto-typo`。

## 交付前

1. `python3 scripts/check.py 输出.docx` 必须 0 error
2. 有条件就转 PDF 抽看几页：
   ```bash
   soffice --headless --convert-to pdf 输出.docx --outdir /tmp
   pdftoppm -jpeg -r 80 /tmp/输出.pdf /tmp/page
   ```
   重点看封面、目录页、含表格和图片的正文页。

## 必须告诉用户的两件事

**目录是一行提示文字，这是正确状态。** 生成的是真正的 `TOC` 域，用户在 Word
里打开后全选按 F9 就会算出来。所有程序化生成 Word 域的方案都这样。

**PDF 预览里字体不对不是 bug。** Linux 环境通常没装宋体黑体仿宋，预览会回退，
用户的 Word 里是对的。不要因为预览字体不对去改配置。

## 不要做的事

- 不要绕过 `--dry-run` 直接重排用户的文档
- 不要用 `--apply` 批量改文字，除非用户明确要求
- 不要跑 `update_fields.py`，除非交付的是只读成果（它会把目录域压平成死文本、
  剥掉中文字体属性）
- 不要因为 PDF 预览字体不对就改配置

## 深入文档

| 文件 | 什么时候读 |
|---|---|
| `README.md` | 总览、安装、目录结构 |
| `references/markdown_conventions.md` | 写输入之前 |
| `references/style_packs.md` | 要改配置项时 |
| `references/text_cleanup.md` | 标点空格被改坏或没改时 |
| `references/troubleshooting.md` | 出任何问题时先看这里 |

## 两件必须由**你**（agent）做的事

脚本做不了，跳过就等着用户来投诉。

### 一、判断题裁决

```bash
python3 scripts/reflow.py 原文.docx --review-plan plan.json
```

有一类判断在 OOXML 层面**没有任何可区分的特征**。最典型的：

```
[heading 4] 工作底图上传                          ← 是章节标题
[heading 5] 工作底图数据模板制定及下载   2.00

[heading 4] 影像、照片样本的更新与维护              ← 是工作量清单
[heading 5] TIFF、IMG等多类型影像样本自动、批量读取  1.50
```

同样的样式、同样带制表符和工时数、同样成串出现。区别只在语义。
`plan.json` 每条给问题、可选答案、默认值、章节路径、样例，你填 `decision`，
然后 `--decisions plan.json` 执行。不填按默认走。

### 二、给图拟名

```bash
python3 scripts/reflow.py 原文.docx --list-captions > caps.json
```

引擎补得出「图 2-5」，补不出「图斑多版本模型示意图」—— 它不知道图里画的是什么，
**但你读得懂上下文**。输出里每条带章节路径和前一句话，按它拟名，写成字符串数组，
`--captions` 回填。跳过这一步，交出去就是满屏「图 2-1」「图 2-2」。

## 交付前

```bash
python3 scripts/check.py 终稿.docx
python3 scripts/conformance.py 终稿.docx --style company
python3 scripts/textcheck.py 排版稿.docx -o 终稿.docx --report 检查报告.docx
```

**LibreOffice 打得开不等于 Word 打得开。** 转 PDF 成功、`check.py` 零错误的文件，
Word 照样可能弹「遇到错误」。`reflow` 结尾会自动修三类会让 Word 拒绝打开的结构
问题（段落属性不在段首、悬空批注标记、settings 顺序），但有 XSD 校验工具的话
仍然建议跑一遍。
