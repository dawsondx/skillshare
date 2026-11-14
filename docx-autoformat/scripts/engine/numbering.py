# -*- coding: utf-8 -*-
"""word/numbering.xml construction, driven entirely by config.

Every numbering scheme in this engine -- heading numbers, list markers -- is a
real Word multilevel list, not a string baked into the paragraph text. That is
what makes the numbers survive editing: insert a chapter in Word and everything
after it renumbers itself."""

from xml.sax.saxutils import escape

from docx.oxml import parse_xml, OxmlElement
from docx.oxml.ns import qn

NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

# numFmt values worth knowing about:
#   decimal 1 2 3 | chineseCounting 一 二 三 | chineseCountingThousand
#   decimalEnclosedCircle ① ② ③ | ideographDigital 一 二 三
#   upperRoman I II III | lowerRoman | upperLetter A B C | lowerLetter | bullet
DEFAULT_LEVEL = {
    'fmt': 'decimal',
    'text': '%1',
    'start': 1,
    'suff': 'nothing',      # nothing | space | tab
    'align': 'left',
    'bold': None,
    'cjk_font': None,
    'latin_font': None,
    'font_hint': None,      # 'default' forces the ascii font onto a symbol char
    'indent_chars': None,   # left indent, in characters
    'hanging_chars': None,
}


class NumberingFactory:
    """Creates abstractNum / num definitions in word/numbering.xml."""

    def __init__(self, document):
        self.document = document
        part = document.part.numbering_part
        self.numbering_elm = part.numbering_definitions._numbering
        # python-docx's default template ships its own abstractNum/num entries
        # (for the built-in List Bullet / List Number styles). New ids MUST
        # start above those or Word silently prefers the pre-existing
        # definition over ours.
        abstract_ids = [int(el.get(qn('w:abstractNumId')))
                        for el in self.numbering_elm.findall(qn('w:abstractNum'))]
        num_ids = [int(el.get(qn('w:numId')))
                   for el in self.numbering_elm.findall(qn('w:num'))]
        self._next_abstract_id = (max(abstract_ids) + 1) if abstract_ids else 0
        self._next_num_id = (max(num_ids) + 1) if num_ids else 1

    # -- internals ---------------------------------------------------------

    def _level_xml(self, ilvl, spec, body_pt):
        s = dict(DEFAULT_LEVEL)
        s.update({k: v for k, v in (spec or {}).items() if v is not None})

        rpr = ''
        rfonts = ''
        if s['latin_font']:
            rfonts += (f' w:ascii="{escape(s["latin_font"], {chr(34): "&quot;"})}"'
                       f' w:hAnsi="{escape(s["latin_font"], {chr(34): "&quot;"})}"')
        if s['cjk_font'] and not s['font_hint']:
            rfonts += f' w:eastAsia="{escape(s["cjk_font"], {chr(34): "&quot;"})}"'
        # Word's stock bullets live in the private-use area (Symbol U+F0B7,
        # Wingdings U+F0A7). Word classifies those code points as east-Asian and
        # would render them in 宋体 -- a much larger glyph than the one you get
        # from the Bullets button. hint="default" pins them to the ascii font.
        if s['font_hint']:
            rfonts += f' w:hint="{s["font_hint"]}"'
        if rfonts:
            rpr += f'<w:rFonts{rfonts}/>'
        if s['bold'] is True:
            rpr += '<w:b/>'
        elif s['bold'] is False:
            rpr += '<w:b w:val="0"/>'
        # Numbers inherit the paragraph colour otherwise, which for Word's stock
        # Heading styles is blue -- pin it to black.
        rpr += '<w:color w:val="000000"/>'

        ind_attrs = ''
        if s['indent_chars'] is not None:
            ind_attrs += f' w:leftChars="{int(s["indent_chars"] * 100)}"'
        if s['hanging_chars'] is not None:
            ind_attrs += f' w:hangingChars="{int(s["hanging_chars"] * 100)}"'
        if not ind_attrs:
            # Flush-left: the paragraph style owns all indentation. Without this
            # Word applies its own escalating default indents per level.
            ind_attrs = ' w:left="0" w:firstLine="0"'

        return (
            f'<w:lvl w:ilvl="{ilvl}">'
            f'<w:start w:val="{int(s["start"])}"/>'
            f'<w:numFmt w:val="{s["fmt"]}"/>'
            f'<w:suff w:val="{s["suff"]}"/>'
            f'<w:lvlText w:val="{escape(s["text"], {chr(34): "&quot;"})}"/>'
            f'<w:lvlJc w:val="{s["align"]}"/>'
            f'<w:pPr><w:ind{ind_attrs}/></w:pPr>'
            f'<w:rPr>{rpr}</w:rPr>'
            f'</w:lvl>'
        )

    def _add_abstract(self, levels_xml, multilevel=True):
        aid = self._next_abstract_id
        self._next_abstract_id += 1
        mlt = 'multilevel' if multilevel else 'hybridMultilevel'
        xml = (f'<w:abstractNum {NS} w:abstractNumId="{aid}">'
               f'<w:multiLevelType w:val="{mlt}"/>'
               f'{levels_xml}</w:abstractNum>')
        el = parse_xml(xml)
        # Schema requires every w:abstractNum to precede every w:num, and the
        # stock template already ends with w:num elements.
        existing = self.numbering_elm.findall(qn('w:abstractNum'))
        if existing:
            existing[-1].addnext(el)
        else:
            self.numbering_elm.insert(0, el)
        return aid

    # -- public ------------------------------------------------------------

    def abstract_from_levels(self, level_specs, body_pt=12):
        xml = ''.join(self._level_xml(i, spec, body_pt)
                      for i, spec in enumerate(level_specs))
        return self._add_abstract(xml)

    def instance(self, abstract_id, restart_levels=None):
        """A w:num pointing at an abstractNum.

        restart_levels forces <w:startOverride w:val="1"/>. Relying on the
        abstractNum's own w:start is not enough: LibreOffice has been observed
        to continue counting across separate numIds that share one abstractNum,
        so a second list block picks up at (3) instead of (1). startOverride is
        exactly what Word writes for "Restart at 1" in its UI."""
        nid = self._next_num_id
        self._next_num_id += 1
        overrides = ''
        for lvl in (restart_levels or []):
            overrides += (f'<w:lvlOverride w:ilvl="{lvl}">'
                          f'<w:startOverride w:val="1"/></w:lvlOverride>')
        el = parse_xml(f'<w:num {NS} w:numId="{nid}">'
                       f'<w:abstractNumId w:val="{abstract_id}"/>'
                       f'{overrides}</w:num>')
        self.numbering_elm.append(el)
        return nid


def apply_numpr(target, num_id, ilvl):
    """Bind a paragraph OR a style to a numbering level."""
    el = getattr(target, '_p', None)
    el = el if el is not None else target.element
    pPr = el.get_or_add_pPr()
    old = pPr.find(qn('w:numPr'))
    if old is not None:
        pPr.remove(old)
    numPr = pPr.get_or_add_numPr()
    i = OxmlElement('w:ilvl'); i.set(qn('w:val'), str(ilvl)); numPr.append(i)
    n = OxmlElement('w:numId'); n.set(qn('w:val'), str(num_id)); numPr.append(n)


def clear_numpr(paragraph):
    pPr = paragraph._p.get_or_add_pPr()
    old = pPr.find(qn('w:numPr'))
    if old is not None:
        pPr.remove(old)
