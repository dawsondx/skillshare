# -*- coding: utf-8 -*-
"""中文标点规范化。

从 AI 回答、网页、Markdown 里粘过来的中文，标点几乎总是错的：引号是英文
直引号 " " 而不是 “ ”，省略号是三个点而不是 ……，破折号是两个减号。在一份
宋体正文里这些一眼就能看出来是粘的。

这件事危险的地方不在于"怎么替换"，而在于**什么时候不能替换**：

    He said "hello world".        英文句子里的直引号是对的
    printf("%s\\n", x)            代码里动一个字符就跑不起来
    https://a.com/b?x=1&y=2       URL 里的标点是语法
    3.14 / 1,000 / v1.2.3         数字和版本号
    don't / it's / '90s           英文缩写里的单引号
    e.g. / i.e. / Ph.D.           英文缩写里的句点

所以唯一的判据是**中文语境**：一处标点只有在它紧邻的上下文里出现汉字时才
转换。宁可漏掉几处，也不能改坏一处 —— 漏掉的用户自己能看见，改坏的要等到
代码跑不起来才发现。

两类替换分开处理，因为它们对 run 结构的影响不同：
  * 等长替换（引号、全角化）：字符数不变，可以在整段文本上做完再切回各个 run
  * 变长替换（... → ……、-- → ——）：只在单个 run 内部做，避免跨 run 时长度对不齐
"""

import re

# 汉字 + 中文标点 + 全角字符
CJK_RANGES = ('㐀-䶿'      # 扩展A
              '一-鿿'      # 基本汉字
              '　-〿'      # 中文标点 。、「」
              '＀-￯')     # 全角字符 ，。（）
CJK_RE = re.compile(f'[{CJK_RANGES}]')

DEFAULTS = {
    'enabled': True,
    'quotes': True,        # "…" → “…”   '…' → ‘…’
    'ellipsis': True,      # ...  → ……
    'dashes': True,        # --   → ——
    # 括号单独一档：它比逗号句号安全得多（数字和缩写里不会出现成对括号），
    # 又是中文文档里最常见的错误之一，所以可以单独开而不必开整个 fullwidth。
    'brackets': False,     # ( ) → （ ）
    'fullwidth': False,    # , . : ; ? ! → ，。：；？！  风险最高，默认关
    'protect_code': True,  # 反引号包裹的行内代码整段不动
}


def has_cjk(s):
    return bool(s) and bool(CJK_RE.search(s))


def _near_cjk(text, start, end, window=6):
    """引号内部或紧邻的上下文里有没有汉字。

    只看内部不够：「他说"OK"，然后走了」内部是纯英文，但整句是中文，
    引号仍然该用中文的。往两侧各看几个字符就能覆盖这种情况。"""
    if has_cjk(text[start:end]):
        return True
    left = text[max(0, start - window):start]
    right = text[end:end + window]
    return has_cjk(left) or has_cjk(right)


# --------------------------------------------------------------------------
# 等长替换
# --------------------------------------------------------------------------

# 成对的直双引号，不跨行。孤立的引号（奇数个）整段不动 —— 判不准就不判。
DQUOTE_PAIR = re.compile(r'"([^"\n]*)"')
# 单引号更保守：两侧必须不是字母或数字，否则就是 don't / it's / '90s / 5'6"
SQUOTE_PAIR = re.compile(r"(?<![A-Za-z0-9])'([^'\n]*)'(?![A-Za-z0-9])")


# 键值对特征：引号紧接冒号。命中就说明这段里的双引号是语法而不是标点，
# 比如「配置项 "timeout": 30 需要调整」——它被中文包着，但改了就是错的。
# 整段跳过双引号处理，比逐个判断可靠。
CONFIG_LIKE = re.compile(r'"\s*:')


def _quotes(text, stats):
    config_like = bool(CONFIG_LIKE.search(text))

    def dq(m):
        if config_like or not _near_cjk(text, m.start(), m.end()):
            return m.group(0)
        stats['quotes'] += 1
        return '“' + m.group(1) + '”'      # “ ”

    def sq(m):
        # 单引号内部必须有汉字才动。英文里 'foo' 是合法用法，不该被改成 ‘foo’
        if not has_cjk(m.group(1)):
            return m.group(0)
        stats['quotes'] += 1
        return '‘' + m.group(1) + '’'      # ‘ ’

    text = DQUOTE_PAIR.sub(dq, text)
    text = SQUOTE_PAIR.sub(sq, text)
    return text


# 半角 → 全角。前一个字符必须是汉字，这一条挡掉了绝大多数误伤。
FULLWIDTH_MAP = {',': '，', '.': '。', ':': '：', ';': '；',
                 '?': '？', '!': '！', '(': '（', ')': '）'}
FULLWIDTH_RE = re.compile(f'(?<=[{CJK_RANGES}])([,.:;?!])')
# 数字里的点和逗号：3.14、1,000
NUMERIC_PUNCT = re.compile(r'(?<=\d)[.,](?=\d)')

# 成对的半角括号，且内部或紧邻有汉字。要求成对是关键 —— 单独一个 ")"
# 多半是 "1)" 这样的编号或代码残片，不能动。
BRACKET_PAIR = re.compile(r'\(([^()\n]*)\)')


def _brackets(text, stats):
    def repl(m):
        # 编号用法「(1)」「(a)」不转：它们通常出现在行首，是列表标记
        inner = m.group(1)
        if re.fullmatch(r'\s*[0-9a-zA-Z]{1,3}\s*', inner) and m.start() == 0:
            return m.group(0)
        if not _near_cjk(text, m.start(), m.end()):
            return m.group(0)
        stats['fullwidth'] += 1
        return '（' + inner + '）'
    return BRACKET_PAIR.sub(repl, text)


def _fullwidth(text, stats):
    protected = {m.start() for m in NUMERIC_PUNCT.finditer(text)}

    def repl(m):
        if m.start() in protected:
            return m.group(0)
        stats['fullwidth'] += 1
        return FULLWIDTH_MAP[m.group(1)]

    return FULLWIDTH_RE.sub(repl, text)


def normalize_equal_length(text, cfg, stats):
    """只做不改变字符数的替换。"""
    if cfg.get('quotes', True):
        text = _quotes(text, stats)
    if cfg.get('brackets', False):
        text = _brackets(text, stats)
    if cfg.get('fullwidth', False):
        text = _fullwidth(text, stats)
    return text


# --------------------------------------------------------------------------
# 变长替换
# --------------------------------------------------------------------------

ELLIPSIS_RE = re.compile(r'(\.{3,6}|。{3,6})')
DASH_RE = re.compile(r'-{2,3}')

# --------------------------------------------------------------------------
# 空格清理
#
# 从别处粘过来的文字里，空格几乎都是多余的：用空格凑的首行缩进、用空格凑的
# 对齐、中英文之间手打的"美化"空格。这些在 Word 里全是负担 ——
#   * 首行缩进该由样式的 firstLineChars 给，用空格顶会在改字号后错位
#   * 中英文之间的视觉间距 Word 自己会加（autoSpaceDE/DN），再手打一个就宽了
#   * 用空格凑的对齐在换行位置变化后立刻失效
# --------------------------------------------------------------------------

WS_DEFAULTS = {
    'enabled': True,
    'collapse_runs': True,        # 连续多个空格 → 一个
    'keep_space_run_from': 4,     # 但连续 >=4 个空格是填空位，原样保留
    'trim_edges': True,           # 段首段尾空格
    'ideographic_space': True,    # 全角空格 U+3000（多半是用来顶首行缩进的）
    'around_cjk_punct': True,     # 中文标点两侧的空格
    # 删除汉字与英文/数字之间的空格。**默认关闭**：这条规则我一开始设成
    # 默认开，测试立刻打脸 ——「版本号 v1.2.3 已发布」变成「版本号v1.2.3已发布」，
    # 「圆周率 3.14」变成「圆周率3.14」，明显更难读。中英文之间的空格在中文
    # 排版里是被推荐的写法，不是多余的。只有确实要求贴紧的规范才开这个。
    'cjk_latin_gap': False,
}

MULTI_SPACE = re.compile(r'[ \t]{2,}')
# 汉字 与 拉丁字母/数字 之间的单个空格（两个方向）
CJK_LATIN_L = re.compile(f'(?<=[{CJK_RANGES}])[ \t]+(?=[A-Za-z0-9])')
CJK_LATIN_R = re.compile(f'(?<=[A-Za-z0-9])[ \t]+(?=[{CJK_RANGES}])')
# 中文标点两侧的空格。
# 破折号 —— 和省略号 …… 刻意不列入：「全部完成 —— 无一遗漏」两侧的空格是
# 作者的排版选择，贴紧了反而挤。
CJK_PUNCT = '，。、；：？！）】》」』'
CJK_PUNCT_OPEN = '（【《「『'
PUNCT_AFTER = re.compile(f'[ \t]+(?=[{re.escape(CJK_PUNCT)}])')
PUNCT_BEFORE = re.compile(f'(?<=[{re.escape(CJK_PUNCT)}])[ \t]+(?=[^ \tA-Za-z0-9])')
PUNCT_OPEN_AFTER = re.compile(f'(?<=[{re.escape(CJK_PUNCT_OPEN)}])[ \t]+')
IDEO_SPACE = re.compile('　+')


def clean_whitespace(text, cfg, stats, is_first=False, is_last=False):
    """清理多余空格。URL 与行内代码由调用方先摘出去保护。

    英文词与词之间的单个空格永远保留 —— 那是语法，不是排版。"""
    if not text:
        return text

    if cfg.get('ideographic_space', True):
        def ideo(m):
            stats['spaces'] += len(m.group(0))
            return ''
        text = IDEO_SPACE.sub(ideo, text)

    if cfg.get('collapse_runs', True):
        # 长连续空格不动。合同、表单里「甲方支付乙方（大写）     陆拾万元」
        # 这种是**填空位**，压成一个空格等于把版面改了。两三个空格才是粘贴
        # 带进来的垃圾。阈值可配，设成 0 表示一律压。
        keep_from = int(cfg.get('keep_space_run_from', 4) or 0)

        def collapse(m):
            run = m.group(0)
            if keep_from and len(run) >= keep_from:
                return run
            stats['spaces'] += len(run) - 1
            return ' '
        text = MULTI_SPACE.sub(collapse, text)

    if cfg.get('cjk_latin_gap', False):
        for rx in (CJK_LATIN_L, CJK_LATIN_R):
            def drop(m):
                stats['spaces'] += len(m.group(0))
                return ''
            text = rx.sub(drop, text)

    if cfg.get('around_cjk_punct', True):
        for rx in (PUNCT_AFTER, PUNCT_BEFORE, PUNCT_OPEN_AFTER):
            def drop2(m):
                stats['spaces'] += len(m.group(0))
                return ''
            text = rx.sub(drop2, text)

    if cfg.get('trim_edges', True):
        if is_first:
            stripped = text.lstrip(' \t　')
            stats['spaces'] += len(text) - len(stripped)
            text = stripped
        if is_last:
            stripped = text.rstrip(' \t　')
            stats['spaces'] += len(text) - len(stripped)
            text = stripped
    return text


# URL / 邮箱：里面的内容一个字符都不能碰
URL_RE = re.compile(r'(?:https?://|ftp://|www\.)\S+|\S+@\S+\.\S+')


def normalize_variable_length(text, cfg, stats):
    """会改变字符数的替换，只在单个 run 内部使用。"""
    if cfg.get('ellipsis', True):
        def ell(m):
            if not _near_cjk(text, m.start(), m.end()):
                return m.group(0)
            stats['ellipsis'] += 1
            return '……'                    # ……
        text = ELLIPSIS_RE.sub(ell, text)

    if cfg.get('dashes', True):
        def dash(m):
            if not _near_cjk(text, m.start(), m.end()):
                return m.group(0)
            stats['dashes'] += 1
            return '——'                    # ——
        text = DASH_RE.sub(dash, text)
    return text


# 行内代码。`printf("%s")` 里的引号是语法，改一个字符就跑不起来了，
# 而它周围又常常全是汉字 —— 靠上下文判断必然误伤，只能先摘出来。
BACKTICK = re.compile(r'`[^`\n]+`')
_SENTINEL = '\x00%d\x00'
_SENTINEL_RE = re.compile('\x00(\\d+)\x00')


def _protect(text, patterns):
    """把不能碰的片段换成占位符，返回 (新文本, 存档)。"""
    stash = []

    def keep(m):
        stash.append(m.group(0))
        return _SENTINEL % (len(stash) - 1)

    for rx in patterns:
        text = rx.sub(keep, text)
    return text, stash


def _restore(text, stash):
    if not stash:
        return text
    return _SENTINEL_RE.sub(lambda m: stash[int(m.group(1))], text)


def new_stats():
    return {'quotes': 0, 'ellipsis': 0, 'dashes': 0, 'fullwidth': 0, 'spaces': 0}


def normalize(text, cfg=None, whitespace=None):
    """独立使用（生成路径）：标点 + 空格一次做完。返回 (新文本, 统计)。"""
    cfg = {**DEFAULTS, **(cfg or {})}
    ws = {**WS_DEFAULTS, **(whitespace or {})}
    stats = new_stats()
    if not text:
        return text, stats

    protect = []
    if cfg.get('protect_code', True):
        protect.append(BACKTICK)
    protect.append(URL_RE)          # URL / 邮箱永远保护
    text, stash = _protect(text, protect)

    if cfg.get('enabled', True):
        text = normalize_equal_length(text, cfg, stats)
        text = normalize_variable_length(text, cfg, stats)
    if ws.get('enabled', True):
        text = clean_whitespace(text, ws, stats, is_first=True, is_last=True)

    return _restore(text, stash), stats


# --------------------------------------------------------------------------
# 段落级处理（重排路径）
# --------------------------------------------------------------------------

def normalize_paragraph(paragraph, cfg, qn, skip_tags=(), whitespace=None):
    """就地规范化一个段落里的文本。

    等长替换在整段拼接后的文本上做（引号配对需要跨 run 的上下文），再按各
    run 原来的长度切回去 —— 字符数没变，切回来必然对齐。变长替换只在单个
    run 内做，长度变化就局限在那一个 run 里。

    skip_tags 里的祖先元素（w:ins / w:del 等）整个跳过：修订痕迹里的文字是
    别人写下的原话，排版工具无权改动。"""
    cfg = {**DEFAULTS, **(cfg or {})}
    ws = {**WS_DEFAULTS, **(whitespace or {})}
    stats = new_stats()
    if not cfg.get('enabled', True) and not ws.get('enabled', True):
        return stats

    def blocked(el):
        parent = el.getparent()
        while parent is not None:
            if parent.tag in skip_tags:
                return True
            parent = parent.getparent()
        return False

    nodes = [t for t in paragraph._p.iter(qn('w:t')) if not blocked(t)]
    if not nodes:
        return stats

    # —— 等长替换：整段做，再按原长度切回 ——
    if cfg.get('enabled', True):
        lengths = [len(n.text or '') for n in nodes]
        joined = ''.join(n.text or '' for n in nodes)
        updated = normalize_equal_length(joined, cfg, stats)
        if len(updated) == len(joined) and updated != joined:
            pos = 0
            for n, ln in zip(nodes, lengths):
                n.text = updated[pos:pos + ln]
                n.set(qn('xml:space'), 'preserve')
                pos += ln

    # —— 变长替换 + 空格清理：逐 run 做 ——
    # 长度会变，所以不能整段做完再切回。跨 run 边界的多余空格会漏掉几个，
    # 但那种情况很少，比切错 run 边界破坏行内格式的代价小得多。
    last = len(nodes) - 1
    for i, n in enumerate(nodes):
        before = n.text or ''
        if not before:
            continue
        text, stash = _protect(before, [BACKTICK, URL_RE]
                               if cfg.get('protect_code', True) else [URL_RE])
        if cfg.get('enabled', True):
            text = normalize_variable_length(text, cfg, stats)
        if ws.get('enabled', True):
            text = clean_whitespace(text, ws, stats,
                                    is_first=(i == 0), is_last=(i == last))
        text = _restore(text, stash)
        if text != before:
            n.text = text
            n.set(qn('xml:space'), 'preserve')

    return stats


# 标题末尾不该有的标点。破折号和省略号不在其中 —— 「未完待续……」这种
# 标题是有意为之。
TRAILING_PUNCT = '。，、；：,.;:'


def strip_trailing_punct(text):
    """-> (清理后的文字, 去掉了几个字符)。标题行末尾不留标点。"""
    if not text:
        return text, 0
    stripped = text.rstrip()
    out = stripped.rstrip(TRAILING_PUNCT)
    return out, len(stripped) - len(out)


def count_issues(text):
    """给 check.py 用：数一数还剩多少处中文语境里的半角标点。"""
    issues = {'straight_quotes': 0, 'ascii_ellipsis': 0, 'ascii_dash': 0,
              'halfwidth_punct': 0}
    for m in DQUOTE_PAIR.finditer(text):
        if _near_cjk(text, m.start(), m.end()):
            issues['straight_quotes'] += 1
    for m in ELLIPSIS_RE.finditer(text):
        if m.group(0).startswith('.') and _near_cjk(text, m.start(), m.end()):
            issues['ascii_ellipsis'] += 1
    for m in DASH_RE.finditer(text):
        if _near_cjk(text, m.start(), m.end()):
            issues['ascii_dash'] += 1
    protected = {m.start() for m in NUMERIC_PUNCT.finditer(text)}
    for m in FULLWIDTH_RE.finditer(text):
        if m.start() not in protected:
            issues['halfwidth_punct'] += 1
    return issues


# --- 无序列表统一句尾标点 -------------------------------------------------
# 同一份文档里列表项常常三种写法混着：有的句号、有的分号、有的什么都不带。
# 逐条统一成句号。问号、叹号、省略号是有语义的，留着。

_LIST_KEEP = '？！?!…'                 # 这些结尾不动
_LIST_STRIP = '，。；、,.;:：'          # 这些结尾换掉


def unify_list_ending(text, punct='。'):
    """把一条列表项的句尾标点统一成 `punct`。返回 (新文本, 是否改过)。"""
    if not punct:
        return text, False
    body = text.rstrip()
    if not body:
        return text, False
    tail = text[len(body):]            # 原样保留尾部空白
    if body[-1] in _LIST_KEEP:
        return text, False
    stripped = body.rstrip(_LIST_STRIP)
    if not stripped:                   # 整条只有标点，不管
        return text, False
    out = stripped + punct
    return (out + tail, True) if out != body else (text, False)


# --- 封面日期规范化 -------------------------------------------------------

_CN_DIGITS = {c: i for i, c in enumerate('〇一二三四五六七八九')}
_CN_DIGITS.update({'零': 0, '两': 2})

_DATE_PATTERNS = [
    # 「2026.8」这种只到月、后面没有分隔符的写法。必须排在通用式前面：
    # 通用式要求月份后面还跟一个 - / . 月，`2026.8` 会被它当成光一个年份，
    # 封面上的「2026.8」就规范成了「2026年」，月份凭空丢掉。
    re.compile(r'^(?P<y>\d{4})\s*[-/.]\s*(?P<m>\d{1,2})\s*$'),
    re.compile(r'(?P<y>\d{4})\s*[-/.年]\s*(?:(?P<m>\d{1,2})\s*[-/.月]\s*'
               r'(?:(?P<d>\d{1,2})\s*日?)?)?'),
    re.compile(r'(?P<y>[〇零一二三四五六七八九]{4})\s*年\s*'
               r'(?:(?P<m>[〇零一二三四五六七八九十]{1,3})\s*月\s*'
               r'(?:(?P<d>[〇零一二三四五六七八九十]{1,3})\s*日?)?)?'),
    re.compile(r'^(?P<y>\d{4})$'),                      # 光一个年份
    re.compile(r'^(?P<y>[〇零一二三四五六七八九]{4})$'),
]


def _cn2int(s):
    if s is None:
        return None
    if s.isdigit():
        return int(s)
    if '十' in s:                       # 十 / 十二 / 二十 / 二十一
        a, _, b = s.partition('十')
        return (_CN_DIGITS.get(a, 1) if a else 1) * 10 + (_CN_DIGITS.get(b, 0) if b else 0)
    n = 0
    for ch in s:
        if ch not in _CN_DIGITS:
            return None
        n = n * 10 + _CN_DIGITS[ch]
    return n


def normalize_cover_date(text):
    """封面日期统一成 2026年7月1日。月、日缺了就只出到年或月。

    认得 2026-07-01 / 2026/7/1 / 2026.7.1 / 2026年07月01日 / 二〇二六年七月一日。
    一个都对不上就原样返回 —— 封面上写的可能根本不是日期。"""
    if not text:
        return text
    s = text.strip()
    for pat in _DATE_PATTERNS:
        m = pat.search(s)
        if not m:
            continue
        y = _cn2int(m.group('y'))
        if y is None or not (1000 <= y <= 9999):
            continue
        g = m.groupdict()
        mo, d = _cn2int(g.get('m')), _cn2int(g.get('d'))
        if mo is not None and not (1 <= mo <= 12):
            return s
        if d is not None and not (1 <= d <= 31):
            d = None
        out = f'{y}年'
        if mo is not None:
            out += f'{mo}月'
            if d is not None:
                out += f'{d}日'
        return out
    return s
