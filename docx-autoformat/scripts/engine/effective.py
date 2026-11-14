#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""段落**有效格式**解析：文档打开后眼睛看到的到底是什么。

**为什么不能只读 styles.xml。** 样式定义只是格式的一个来源。Word 的优先级是

    docDefaults  →  样式继承链（basedOn 一路上溯）  →  段落/字符直接格式

后面的盖前面的。所以「样式里写着四号宋体」完全可能显示成二号楷体 —— 只要段落上
挂了直接格式。真实文档（尤其是要重排的那种）遍地是直接格式，重排剥格式又是启发式
的，剥漏了就成了「检查说符合、打开一看不符合」。

这个模块把三层合并出**最终生效值**，让检查去查它，而不是查样式定义。

三个容易踩的坑：

1. **`<w:b w:val="0"/>` 不是「没设加粗」，是「明确不加粗」**，它必须能盖掉继承来的
   加粗。所以布尔值是三态：None（没说）/ True / False，不能用 `bool(找到没)`。
2. **`w:line` 的单位取决于 `w:lineRule`**：auto 时是 240 分之一的倍数，
   exact/atLeast 时是二十分之一磅。用同一个除数会把「固定 20 磅」读成「1.67 倍」。
3. **段前段后有两套单位**：`w:before`（二十分之一磅）和 `w:beforeLines`（百分之一
   行）。规范按「行」写，所以优先读 Lines，没有再拿磅数折算。
"""

import re
import zipfile

from docx.oxml.ns import qn

# 一段里字数最少要占到这个比例，才算「这段的主要格式」。
# 标题里夹一个半角括号编号之类的零碎 run 不该左右判断。
DOMINANT_MIN_CHARS = 1


def _tri(el, tag):
    """三态布尔：None 没说 / True 开 / False 明确关。"""
    e = el.find(qn(tag)) if el is not None else None
    if e is None:
        return None
    v = e.get(qn('w:val'))
    return True if v is None else v not in ('0', 'false', 'off')


def read_ppr(ppr):
    """从一个 w:pPr 里读出它**声明了**哪些段落属性（没声明的键不出现）。"""
    out = {}
    if ppr is None:
        return out
    jc = ppr.find(qn('w:jc'))
    if jc is not None:
        out['align'] = jc.get(qn('w:val'))

    sp = ppr.find(qn('w:spacing'))
    if sp is not None:
        rule = sp.get(qn('w:lineRule')) or 'auto'
        line = sp.get(qn('w:line'))
        if line is not None:
            out['line_rule'] = rule
            out['line'] = int(line) / (240 if rule == 'auto' else 20)
        for key, lines_attr, pts_attr in (('space_before', 'w:beforeLines', 'w:before'),
                                          ('space_after', 'w:afterLines', 'w:after')):
            v = sp.get(qn(lines_attr))
            if v is not None:
                out[key] = int(v) / 100          # 百分之一行 → 行
            else:
                v = sp.get(qn(pts_attr))
                if v is not None:
                    out[key + '_pt'] = int(v) / 20

    ind = ppr.find(qn('w:ind'))
    if ind is not None:
        v = ind.get(qn('w:firstLineChars'))
        if v is not None:
            out['indent_chars'] = int(v) / 100
        elif ind.get(qn('w:firstLine')) is not None:
            out['indent_twips'] = int(ind.get(qn('w:firstLine')))
        elif ind.get(qn('w:hanging')) is not None or ind.get(qn('w:hangingChars')) is not None:
            out['indent_chars'] = 0

    b = _tri(ppr, 'w:pageBreakBefore')
    if b is not None:
        out['page_break'] = b

    npr = ppr.find(qn('w:numPr'))
    if npr is not None:
        nid = npr.find(qn('w:numId'))
        ilvl = npr.find(qn('w:ilvl'))
        if nid is not None:
            out['num_id'] = nid.get(qn('w:val'))
        if ilvl is not None:
            out['ilvl'] = int(ilvl.get(qn('w:val')))
    return out



# --------------------------------------------------------------------------
# 主题字体
#
# rFonts 上的 `*Theme` 属性比同一个元素上写死的字体名**优先级更高**。主题里
# 东亚字体常常是空字符串（python-docx 的默认模板就是），这时 Word 回落到
# settings.xml 里 `themeFontLang` 的东亚语言 —— 那个模板写的是 ja-JP，于是
# 一篇中文文档的标题全用 MS Gothic 渲染。
#
# 只读 `w:eastAsia` 得出的结论是「字体是黑体」，屏幕上却是日文字形。检查器
# 必须跟着 Word 的规则走，否则它和生成器犯的是同一个错。
# --------------------------------------------------------------------------

# 主题东亚字体为空时，Word 按 themeFontLang 回落到系统默认。这里只列常见的
# 几个，够用来把问题**报出来**；报出来之后人就知道要清主题属性了。
_LANG_FALLBACK = {'ja-JP': 'MS Gothic', 'ko-KR': 'Malgun Gothic',
                  'zh-CN': '宋体', 'zh-TW': '新細明體'}


def _read_theme(docx_path):
    """theme1.xml 里的 major / minor 字体。读不到就返回空。"""
    if not docx_path:
        return {}
    import zipfile
    from lxml import etree
    A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
    try:
        with zipfile.ZipFile(docx_path) as z:
            names = [n for n in z.namelist() if n.startswith('word/theme/')]
            if not names:
                return {}
            root = etree.fromstring(z.read(names[0]))
    except Exception:
        return {}
    out = {}
    for grp, key in (('majorFont', 'major'), ('minorFont', 'minor')):
        g = next(root.iter(A + grp), None)
        if g is None:
            continue
        for tag, kind in (('ea', 'EastAsia'), ('latin', 'HAnsi')):
            e = g.find(A + tag)
            if e is not None:
                out[key + kind] = e.get('typeface') or ''
    return out


def _read_theme_lang(docx_path):
    if not docx_path:
        return {}
    import zipfile
    from lxml import etree
    try:
        with zipfile.ZipFile(docx_path) as z:
            root = etree.fromstring(z.read('word/settings.xml'))
    except Exception:
        return {}
    el = root.find(qn('w:themeFontLang'))
    return dict(el.attrib) if el is not None else {}


def _resolve_theme_font(theme, theme_lang, token, want_cjk):
    """`majorEastAsia` / `minorHAnsi` 这类记号 → 实际字体名。

    主题里是空字符串时按 themeFontLang 回落 —— 这一步最关键，因为「空」正是
    出问题的那种情况，直接返回空会让调用方以为主题没生效。
    """
    if not token:
        return None
    key = token.replace('minorEastAsia', 'minorEastAsia')
    name = theme.get(key.replace('Bidi', 'HAnsi'))
    if name:
        return name
    if want_cjk:
        lang = theme_lang.get(qn('w:eastAsia')) or theme_lang.get('eastAsia')
        return _LANG_FALLBACK.get(lang, f'主题东亚字体为空（回落 {lang or "系统默认"}）')
    return None


def read_rpr(rpr):
    """从一个 w:rPr 里读出它**声明了**哪些字符属性。"""
    out = {}
    if rpr is None:
        return out
    sz = rpr.find(qn('w:sz'))
    if sz is not None and sz.get(qn('w:val')):
        out['size_pt'] = int(sz.get(qn('w:val'))) / 2
    for key, tag in (('bold', 'w:b'), ('italic', 'w:i')):
        v = _tri(rpr, tag)
        if v is not None:
            out[key] = v
    f = rpr.find(qn('w:rFonts'))
    if f is not None:
        # 每个属性单独判断：一个 rFonts 只写了 ascii，不代表它把 eastAsia 也覆盖了。
        # （旧版本这里一旦看到 rFonts 就整层截断，于是「没设中文字体」误报了一片。）
        for key, attr in (('cjk', 'w:eastAsia'), ('latin', 'w:ascii'), ('hint', 'w:hint')):
            v = f.get(qn(attr))
            if v:
                out[key] = v
        # **主题属性优先于写死的字体名。** 同一个 rFonts 上既有
        # eastAsiaTheme="majorEastAsia" 又有 eastAsia="黑体" 时，Word 用主题
        # 那一个。只读 eastAsia 就会得出「字体是黑体」的结论，而屏幕上是
        # MS Gothic —— 检查器和生成器犯同一个错，等于没有检查。
        for key, attr in (('cjk', 'w:eastAsiaTheme'), ('latin', 'w:asciiTheme')):
            v = f.get(qn(attr))
            if v:
                out[key + '_theme'] = v
    return out


class Resolver:
    """按 docDefaults → 样式链 → 直接格式 的顺序合并出有效格式。"""

    def __init__(self, doc, docx_path=None):
        self.doc = doc
        self.by_id, self.name2id, self.based_on = {}, {}, {}
        self.default_pstyle = None
        root = doc.styles.element
        for st in root.findall(qn('w:style')):
            sid = st.get(qn('w:styleId'))
            self.by_id[sid] = st
            nm = st.find(qn('w:name'))
            if nm is not None:
                self.name2id.setdefault((nm.get(qn('w:val')) or '').lower(), sid)
            bo = st.find(qn('w:basedOn'))
            if bo is not None:
                self.based_on[sid] = bo.get(qn('w:val'))
            if st.get(qn('w:type')) == 'paragraph' and st.get(qn('w:default')) in ('1', 'true'):
                self.default_pstyle = sid

        dd = root.find(qn('w:docDefaults'))
        self.def_p, self.def_r = {}, {}
        if dd is not None:
            pd = dd.find(qn('w:pPrDefault'))
            if pd is not None:
                self.def_p = read_ppr(pd.find(qn('w:pPr')))
            rd = dd.find(qn('w:rPrDefault'))
            if rd is not None:
                self.def_r = read_rpr(rd.find(qn('w:rPr')))

        self._chain_cache = {}
        self._numbering = None
        self._path = docx_path
        self._theme = _read_theme(docx_path)
        self._theme_lang = _read_theme_lang(docx_path)

    # -- 样式链 ------------------------------------------------------------
    def chain(self, sid):
        """从最根的祖先排到自己。basedOn 成环时就地截断，别把自己转死。"""
        if sid in self._chain_cache:
            return self._chain_cache[sid]
        out, seen, cur = [], set(), sid
        while cur and cur in self.by_id and cur not in seen:
            seen.add(cur)
            out.append(cur)
            cur = self.based_on.get(cur)
        out.reverse()
        self._chain_cache[sid] = out
        return out

    def style_props(self, sid):
        """一个样式**连同它所有祖先**的有效格式。"""
        p, r = dict(self.def_p), dict(self.def_r)
        for s in self.chain(sid):
            st = self.by_id[s]
            p.update(read_ppr(st.find(qn('w:pPr'))))
            r.update(read_rpr(st.find(qn('w:rPr'))))
        return p, r

    def style_id_of(self, p_el):
        ppr = p_el.find(qn('w:pPr'))
        s = ppr.find(qn('w:pStyle')) if ppr is not None else None
        return s.get(qn('w:val')) if s is not None else self.default_pstyle

    def style_name(self, sid):
        st = self.by_id.get(sid)
        if st is None:
            return ''
        nm = st.find(qn('w:name'))
        return (nm.get(qn('w:val')) or '') if nm is not None else ''

    # -- 段落 --------------------------------------------------------------
    def _apply_theme_fonts(self, out):
        """主题属性存在时，它说了算 —— 把 cjk / latin 换成主题解析后的结果。

        不这么做，检查器读到的是 `w:eastAsia="黑体"`，Word 显示的是 MS Gothic，
        两边永远对不上，而检查还一路报「符合」。
        """
        for key, want_cjk in (('cjk', True), ('latin', False)):
            token = out.get(key + '_theme')
            if not token:
                continue
            real = _resolve_theme_font(self._theme, self._theme_lang,
                                       token, want_cjk)
            if real:
                out[key] = real
                out[key + '_from_theme'] = token

    def paragraph(self, p_el):
        """一段的最终生效格式。

        字符属性取**字数最多的那个 run** —— 一段里零星的空 run、书签、批注锚点
        不该左右判断，但正文那一大段文字必须说了算。
        """
        sid = self.style_id_of(p_el)
        p, r = self.style_props(sid) if sid else (dict(self.def_p), dict(self.def_r))

        ppr = p_el.find(qn('w:pPr'))
        p.update(read_ppr(ppr))

        # 段落标记自带的 rPr 是「回车符的格式」，不是正文的，只在没有 run 时兜底。
        mark_r = dict(r)
        if ppr is not None:
            mark_r.update(read_rpr(ppr.find(qn('w:rPr'))))

        best, best_len = None, 0
        for run in p_el.findall(qn('w:r')):
            txt = ''.join(t.text or '' for t in run.findall(qn('w:t')))
            n = len(txt.strip())
            if n < DOMINANT_MIN_CHARS:
                continue
            eff = dict(r)
            rs = run.find(qn('w:rPr'))
            if rs is not None:
                cs = rs.find(qn('w:rStyle'))
                if cs is not None:
                    _, cr = self.style_props(cs.get(qn('w:val')))
                    eff.update(cr)
                eff.update(read_rpr(rs))
            if n > best_len:
                best, best_len = eff, n

        out = dict(p)
        out.update(best if best is not None else mark_r)
        self._apply_theme_fonts(out)
        out['style_id'] = sid
        out['style_name'] = self.style_name(sid)
        out['text'] = ''.join(t.text or '' for t in p_el.iter(qn('w:t')))
        out['has_text'] = bool(out['text'].strip())
        return out

    # -- 编号 --------------------------------------------------------------
    def numbering_xml(self):
        if self._numbering is None:
            try:
                self._numbering = zipfile.ZipFile(self._path).read(
                    'word/numbering.xml').decode('utf-8')
            except (KeyError, TypeError, FileNotFoundError):
                self._numbering = ''
        return self._numbering

    def abstract_for(self, num_id):
        x = self.numbering_xml()
        m = re.search(rf'<w:num w:numId="{num_id}"[^>]*>.*?'
                      rf'<w:abstractNumId w:val="(\d+)"', x, re.S)
        if not m:
            return None
        m2 = re.search(rf'<w:abstractNum w:abstractNumId="{m.group(1)}"[^>]*>.*?</w:abstractNum>',
                       x, re.S)
        return m2.group(0) if m2 else None

    def lvl_text(self, num_id, ilvl):
        """某个编号定义在某一级的 lvlText，例如 `%1.%2`。"""
        a = self.abstract_for(num_id)
        if not a:
            return None
        m = re.search(rf'<w:lvl w:ilvl="{ilvl}"[^>]*>(.*?)</w:lvl>', a, re.S)
        if not m:
            return None
        t = re.search(r'<w:lvlText w:val="(.*?)"\s*/>', m.group(1))
        return t.group(1) if t else None


def body_paragraphs(doc):
    """正文流里的段落（不含表格内），保持文档顺序。"""
    return [el for el in doc.element.body if el.tag == qn('w:p')]
