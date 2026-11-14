# 风格包配置参考

一个风格包就是一个 JSON 文件，放在 `scripts/styles/`。合并顺序：

```
base.json  ←  <风格包>.json  ←  --config 文件（可多个，按序）  ←  --set 参数
```

**对象逐键深合并；数组整体替换。** 数组替换是有意为之 —— 把一个 5 元素的 `heading.numbering.levels` 逐元素合并到 3 元素上没有合理语义。所以覆盖 `levels` 时要写全。

看合并结果：

```bash
python3 scripts/build.py in.md out.docx --style cn-thesis --dump-config
```

## 通用格式块

下面这些键在 `body` / `heading.default` / `heading.levels[i]` / `list` / `table.text` / `table.header` / `*.caption` / `cover.*` / `toc.title_style` / `toc.entry_style` / `code` / `quote` 里含义一致：

| 键 | 说明 |
|---|---|
| `size_pt` | 字号（磅）。三号=16，小三=15，四号=14，小四=12，五号=10.5，小五=9 |
| `bold` / `italic` | 粗体 / 斜体。**不写等同于 false** —— Word 内置 Heading 4 是斜体、Heading 1-3 是蓝色，必须显式压掉 |
| `color` | 十六进制，默认 `000000` |
| `cjk_font` / `latin_font` | 中文 / 西文字体，缺省用 `fonts.cjk` / `fonts.latin` |
| `align` | `left` / `center` / `right` / `both` / `distribute` |
| `line_spacing` + `line_spacing_rule` | rule 为 `multiple` 时是倍数（1.5）；为 `exact` / `atLeast` 时是磅值（20 = 固定值20磅） |
| `space_before_pt` / `space_after_pt` | 段前段后（磅） |
| `space_before_lines` / `space_after_lines` | 段前段后（行）。**与磅值互斥，行优先** —— 中文规范多按行给 |
| `first_line_indent_chars` | 首行缩进（字符）。中文用 `w:firstLineChars`，跟着字号走，不是固定磅值 |
| `left_indent_chars` / `hanging_indent_chars` | 左缩进 / 悬挂缩进（字符） |
| `keep_with_next` | 与下段同页 |
| `bottom_border` / `bottom_border_sz` / `bottom_border_color` | 段落下框线（简历的二级标题、英文报告常用） |

## page

```json
"page": {
  "width_cm": 21.0, "height_cm": 29.7,
  "margin_top_cm": 2.5, "margin_bottom_cm": 2.0,
  "margin_left_cm": 2.0, "margin_right_cm": 2.0,
  "header_distance_cm": 1.5, "footer_distance_cm": 1.75
}
```

A4 = 21 × 29.7；US Letter = 21.59 × 27.94。

## heading

```json
"heading": {
  "max_level": 5,
  "default": { /* 所有级别的公共设置 */ },
  "levels": [ { /* 一级，深合并到 default 上 */ }, { /* 二级 */ } ],
  "numbering": { "enabled": true, "levels": [ … ] }
}
```

`levels[i]` 额外支持 `page_break_before`（该级标题前强制分页）和 `numbered`（设 false 则该级不参与自动编号）。

### numbering.levels[i]

| 键 | 说明 |
|---|---|
| `fmt` | `decimal` / `chineseCounting`（一二三）/ `decimalEnclosedCircle`（①）/ `upperRoman` / `lowerLetter` / `bullet` … |
| `text` | lvlText 模板。`%N` = 第 N 级计数器，**用第 N 级自己的 fmt 渲染**（见 troubleshooting） |
| `suff` | 编号与文字之间：`nothing` / `space` / `tab` |
| `start` | 起始值，默认 1 |
| `indent_chars` / `hanging_chars` | 编号自身的缩进 |
| `bold` / `cjk_font` / `latin_font` | 编号字符的格式，可与标题文字不同 |

**不要把空格写进 `text` 末尾**，用 `suff: "space"`，否则 `STYLEREF` 会把空格带进题注。

## list

结构同 heading：顶层是所有列表段落的公共格式，`levels` 是三级编号定义，`level_styles[i]` 可覆盖单级的段落格式。

## table

| 键 | 说明 |
|---|---|
| `border` | `grid` 全网格 / `three_line` 三线表 / `none` 无框（布局表） |
| `border_sz` / `inner_border_sz` | 线宽（1/8 磅） |
| `width_pct` | 占版心百分比 |
| `align` / `valign` | 单元格水平 / 垂直对齐 |
| `repeat_header` | 表头跨页重复（`w:tblHeader`） |
| `cant_split` | 禁止行内断页（`w:cantSplit`） |
| `landscape_if_cols_over` | 超过这个列数自动转横向页，0 = 关闭 |
| `text` / `header` | 正文单元格 / 表头单元格的格式块 |
| `caption` | 见下 |

## caption（table.caption / figure.caption）

| 键 | 说明 |
|---|---|
| `enabled` | 关掉就不生成题注（简历用） |
| `position` | `above`（表）/ `below`（图） |
| `prefix` / `prefix_sep` | `表` + 分隔符 |
| `seq_name` | SEQ 域的计数器名，通常同 prefix |
| `scope` | `chapter` 按章重编号 / `document` 全文连续 |
| `chapter_level` | 按第几级标题分章，默认 1 |
| `sep` / `text_sep` | 章号与序号之间 / 编号与题注文字之间 |
| `chapter_field` | `styleref`（域，跟随章节调整）/ `literal`（生成时算好的纯文字）。标题编号带文字（`第%1章`）时必须用 literal |

## toc

| 键 | 说明 |
|---|---|
| `enabled` | |
| `title` | 目录页标题文字 |
| `levels` | 收录到第几级标题 |
| `leader` | 前导符：`dot` / `hyphen` / `underscore` / `none` |
| `title_style` / `entry_style` | 格式块 |
| `entry_levels[i]` | 逐级覆盖 entry_style |
| `placeholder` | 域的缓存文字（用户更新域之前看到的） |

## page_number

| 键 | 说明 |
|---|---|
| `enabled` | |
| `font` / `size_pt` / `align` | |
| `prefix` / `suffix` | 页码前后的固定文字，如 `第` `页` |
| `start` | 正文起始页码 |
| `front_matter_format` | 前置部分（封面+目录）的编号格式，如 `upperRoman`。设了它，前置部分用罗马数字、正文从 1 重新起 |

## header

| 键 | 说明 |
|---|---|
| `enabled` | |
| `text` | 固定文字；不设则用 `styleref_level` |
| `styleref_level` | 页眉显示第几级标题的文字（随章节变） |
| `align` / `size_pt` / `bottom_border` | |

## cover

`enabled`、`top_blank_lines`、`mid_blank_lines`，以及 `title` / `subtitle` / `meta` 三个格式块。内容来自 Markdown frontmatter。

## punctuation

| 键 | 说明 | 默认 |
|---|---|---|
| `enabled` | 总开关 | true |
| `quotes` | `"…"` → `“…”`，`'…'` → `‘…’` | true |
| `ellipsis` | `...` → `……` | true |
| `dashes` | `--` → `——` | true |
| `fullwidth` | 汉字后的 `, . : ; ? ! ( )` 转全角 | **false** |
| `protect_code` | 反引号包裹的行内代码整段跳过 | true |

只在中文语境下转换（标点紧邻的上下文里有汉字）。判不准的一律不动 —— 漏掉的用户自己看得见，改坏的要等到代码跑不起来才发现。

## typography

| 键 | 说明 |
|---|---|
| `auto_space_latin` / `auto_space_numbers` | 中西文、中文与数字之间自动加空隙 |
| `snap_to_grid` | 对齐到网格。默认关 —— 它会和显式行距打架 |

## 新增一个风格包

1. 在 `scripts/styles/` 新建 `名字.json`
2. 写 `_meta`（`name` / `label` / `use_for` / `note`），`--list-styles` 会显示
3. 只写与 `base.json` 不同的部分；但**规范里明确规定的数值建议写全**，这样以后改 base 不会把它带偏（`cn-official.json` 就是这么做的）
4. 用 `tests/fixture.md` 生成一遍，跑 `check.py`，再转 PDF 看几页

有参考文档的话，直接 `inspect_docx.py 参考.docx -o scripts/styles/名字.json` 起个草稿再手工修。
