# 排查手册

这里记的是**实测结论**，不是推测。每条都注明了是在什么环境下观察到的。

---

## 标题编号变成 `一.1`、`I.1` 这类怪东西

**原因（OOXML 规则，非 bug）**：多级列表里 `%N` 是用**第 N 级自己的 numFmt** 渲染的。某一级没法要求换一种方式显示祖先的计数器。

所以"一级用 `一、二、三、`，二级用 `1.1`"这套写法**根本无法用一个 Word 多级列表表达** —— 二级里那个 `1` 就是章计数器，而章计数器的格式是 `chineseCounting`，于是渲染成 `一.1`。

真实的中文文档里这种混搭很常见，因为作者是手打的，从来不需要自洽。

**处理**：`build.py` 和 `inspect_docx.py` 都会检测并打印 warning。两条出路：

- 一级改成 decimal：`{"fmt":"decimal","text":"第%1章","suff":"space"}` → `第1章` / `1.1`
- 或者深层不引用 `%1`，各级独立编号

---

## 题注变成 `图 第1章-1`

**原因**：`STYLEREF "Heading 1" \n` 返回的是该段落**渲染出来的编号**。一级标题的 lvlText 是 `第%1章` 时，返回的就是 `第1章`，不是 `1`。

**已实测**：LibreOffice 26.2 下确认如此。Word 的行为未在本环境验证，微软文档对 `\n` 开关的措辞有歧义。

**处理**：风格包里设 `caption.chapter_field: "literal"`，章号改成生成时算好的纯文字。

```bash
--set figure.caption.chapter_field=literal --set table.caption.chapter_field=literal
```

代价：在 Word 里调整章节顺序后，题注的章号不会自动跟着变（序号仍然会）。`cn-thesis` 已默认设成 `literal`，因为它用 `第%1章`。`cn-official` 用纯数字编号，保持 `styleref` 全动态。

---

## 题注里数字和连字符之间多一个空格：`表 1 -1`

**原因**：一级标题的 lvlText 写成了 `%1 `（末尾带空格），`STYLEREF \n` 把这个空格一起带出来了。

**处理**：不要把空格写进 lvlText，改用 `suff`：

```json
{ "fmt": "decimal", "text": "%1", "suff": "space" }
```

内置风格包都已经是这个写法。

---

## 目录是一行提示文字，没有内容

**这是正确状态**，不是 bug。代码写入的是一个 `TOC` 域加一段占位缓存。Word 打开时通常会提示更新域；没提示就全选（Ctrl+A）按 F9。

所有程序化生成 Word 域的方案都有这个特性。

要"打开即正确"就用 `update_fields.py`，但先读它的头部说明 —— **有损**。

---

## 用了 update_fields.py 之后中文字体不对了

**已实测**：LibreOffice 的 .docx 导出会剥掉 run 上的 `w:eastAsia` 属性，中文回退到主题字体。同时目录域被压平成死文本、交叉引用被压平、`w:updateFields` 丢失。

`check.py` 会报 `cjk-font-missing` 和 `toc-static`。

**处理**：中文文档基本不要用这一步。要用就只用在"对方不会再编辑"的只读交付件上，且用完必须重跑 `check.py`。

---

## ①②③ 在预览里显示不出来

**已实测**：LibreOffice 对 `decimalEnclosedCircle` 支持不全。Word 和 WPS 正常。

**处理**：不用管。这是预览工具的问题，不改配置。

---

## PDF 预览里字体全不对（宋体变成别的）

Linux 环境没装中文字体，转 PDF 时会回退。用户的 Word 里是对的。

**不要**因为预览字体不对去改配置。要判断字体是否正确，看 XML：

```bash
python3 scripts/check.py 输出.docx     # fonts-used 那条 NOTE
```

---

## 表格超出版心 / 出血到页边距外

`check.py` 会报 `table-overflows`，并且会按**该表所在的节**来判断 —— 横向页上的宽表不会被误报。

**处理**：列太多就让它自动转横向（`table.landscape_if_cols_over`），或者减少列数、缩小字号。

---

## 目录条目字体行距不对

Word 只在**真正生成目录时**才创建 `TOC 1/2/3` 样式，用的是它自己的默认值（11pt Calibri 单倍行距）。

引擎已经提前把这三个样式按风格包写进 `styles.xml`，所以 Word 更新域时直接套用我们的。如果还是不对，检查 `toc.entry_style` 和 `toc.entry_levels`。

---

## 段落的某个格式设了但没生效

**最可能的原因：XML 元素顺序错了。** OOXML 每个属性容器都是 `xsd:sequence`，顺序错了 Word 和 LibreOffice 都**静默忽略**，文档照开，格式就是没有。这是最难查的一类问题。

`engine/ooxml.py` 里有各容器的规范顺序表（`PPR_ORDER`、`RPR_ORDER`、`SECTPR_ORDER`、`TBLPR_ORDER`、`TCPR_ORDER`、`TRPR_ORDER`）和 `insert_ordered()`。**新增任何 python-docx 没建模的元素，一律走 `insert_ordered` / `get_or_add_ordered`，不要直接 `append`。**

验证手段：

```bash
python3 <docx skill 路径>/scripts/office/validate.py 输出.docx
```

它做 XSD 校验，顺序错会直接报出来。注意 python-docx 自带模板的 `w:zoom` 缺 `w:percent`，本引擎已顺手补上。

---

## reflow 把某段判错了

段落分类是启发式的。文档里有显式的 Heading 样式或 `outlineLvl` 时，引擎**完全信任它**并关闭外观猜测；只有在没有任何显式结构时才靠字号、粗体、长度、编号前缀、居中投票。

**永远先 `--dry-run`**，把分类结果给用户看。

判错了的处理办法：在原文档里给那几段套上正确的 Heading 样式再跑一次 —— 显式结构优先级最高。

---

## reflow 报 LOST

说明有内容在重排中丢了。**不要交付**，脚本已经非零退出。

把原文件和参数贴出来排查。设计上正文 XML 是原地改的，正常情况下不该出现 LOST。

---

## 标点被改坏了 / 该改的没改

标点规范化只在**中文语境**下动手：标点紧邻的上下文里要有汉字。

**改坏了**（比如代码里的引号被转成中文引号）——把那段内容用反引号包起来，行内代码整段跳过。或者直接关掉：

```bash
--set punctuation.enabled=false
--set punctuation.quotes=false        # 只关引号
```

**该改的没改**，常见三种原因：

1. 引号不成对。奇数个引号一律不动 —— 判不准就不判。
2. 这段里有 `":` 模式，被当成 JSON/配置整段跳过了。
3. 它在 `w:ins` / `w:del` 里。修订痕迹里的文字是别人写下的原话，不会被改。

**全角标点没转**：`fullwidth` 默认是关的，它误伤风险最高（URL、小数点、版本号、英文缩写都带这些符号）。要开：

```bash
--set punctuation.fullwidth=true
```

改动逻辑前先跑 `python3 tests/test_punctuation.py`，25 条用例里大半是"不该改的没被改"。

---

## 表题孤零零留在上一页，表格在下一页

**已实测：不会发生。** 用 21 种不同的分页位置扫过表题前后，没有一次拆开
（`tests/test_pagination.py`，日常回归跑精简集，`SLOW=1` 跑全量）。

靠的是 `w:keepNext`（与下段同页）：

- **表题**在表格上方 → 表题段落设 `keepNext`，把它和表格绑在一起
- **图注**在图片下方 → 反过来，**图片段落**设 `keepNext`。OOXML 没有
  `keepPrev`，只能从上面那一侧往下绑

两者都写在样式里（`AF Table Caption` / `AF Figure`），不是逐段刷的，所以
用户在 Word 里编辑时新加的表题也会继承。

表格本身跨页时：表头自动重复（`repeat_header`），单元格不会从中间断开
（`cant_split`）。`keepNext` 只保证表题和**表格第一行**同页 —— 这正是想要
的效果，否则一张三页长的表会被整个推到下一页，留下大半页空白。

要关掉（比如某规范要求表题独立成行）：

```bash
--set table.caption.keep_with_next=false
```

> 写这个测试时踩了一个坑值得记下来：第一版用「图注是不是某页的第一行」
> 判断图和图注是否分家，结果 21 例里误报了 9 例 —— 图片在 PDF 里没有文字，
> `pdftotext` 提取时那一行是空的，图注天然就是"第一行"。改用 `pdfimages
> -list` 定位图片真实所在页才对。**测试自己有 bug，和被测代码有 bug 一样致命。**
