#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Markdown -> formatted .docx.

    python3 build.py in.md out.docx                     # 默认 company（公司模板）
    python3 build.py in.md out.docx --style client      # 甲方模板
    python3 build.py in.md out.docx --style client --set page.margin_left_cm=3.5
    python3 build.py --list-styles

--set takes dotted paths into the config and accepts JSON values, so
  --set heading.default.size_pt=14
  --set 'toc.title="目 录"'
  --set heading.levels='[{"page_break_before":false}]'
all work. Use it for one-off tweaks; write a JSON override file when there are
more than a handful.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 依赖预检：缺 python-docx 时给出可直接执行的命令，而不是一句 ImportError。
# 设 AF_AUTO_INSTALL=1 可让它自己装上。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine.require import preflight       # noqa: E402
preflight()

from engine.ooxml import resolve_config, deep_merge, apply_set   # noqa: E402
from engine.parse import parse_markdown              # noqa: E402
from engine.render import build_document             # noqa: E402
from engine.styles import validate_numbering         # noqa: E402

STYLES_DIR = HERE / 'styles'


def list_styles():
    for p in sorted(STYLES_DIR.glob('*.json')):
        if p.stem == 'base':
            continue
        meta = json.loads(p.read_text(encoding='utf-8')).get('_meta', {})
        print(f'{p.stem:<14} {meta.get("label", ""):<20} {meta.get("use_for", "")}')


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input_md', nargs='?')
    ap.add_argument('output_docx', nargs='?')
    ap.add_argument('--style', default='company', help='style pack name (see --list-styles)')
    ap.add_argument('--config', action='append', default=[],
                    help='JSON override file; repeatable, applied in order')
    ap.add_argument('--set', action='append', default=[], dest='sets',
                    help='dotted.path=jsonvalue override')
    ap.add_argument('--no-conformance', action='store_true',
                    help='跳过收尾的规范符合性检查')
    ap.add_argument('--list-styles', action='store_true')
    ap.add_argument('--dump-config', action='store_true',
                    help='print the fully merged config and exit')
    args = ap.parse_args()

    if args.list_styles:
        list_styles()
        return

    # --dump-config 只是想看合并后的配置，不该要求先有一份输入文件
    md_path = Path(args.input_md) if args.input_md else None
    if args.dump_config and (md_path is None or not md_path.exists()):
        md_path = None
    text = md_path.read_text(encoding='utf-8') if md_path else ''
    meta, blocks = parse_markdown(text)

    # A `style:` key in the markdown frontmatter beats the default but loses to
    # an explicit --style on the command line.
    style = args.style
    if meta.get('style') and '--style' not in sys.argv:
        style = meta['style']

    cfg = resolve_config(STYLES_DIR, style, args.config)
    cfg = apply_set(cfg, args.sets)
    # 差异必须在这里算：引擎跑起来会往配置里补派生字段，之后再比全是噪音
    from conformance import diff_from_default
    _overrides = (diff_from_default(STYLES_DIR, style, cfg)
                  if style and not args.no_conformance else [])

    if args.dump_config:
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return

    if not md_path or not args.output_docx:
        ap.error('input_md and output_docx are required')

    warnings = validate_numbering(cfg)
    doc, render_warnings = build_document(meta, blocks, cfg, md_dir=md_path.resolve().parent)
    warnings += render_warnings
    doc.save(args.output_docx)

    # 出厂自检：Word 打不打得开。这一套校验（部件声明、关系、批注 id、图形
    # 数据）跟排版规范毫无重叠，规范查 136/136 全绿的文件照样可能双击就报
    # 「文档已损坏」；LibreOffice 又一律照开不误，不主动验就只能等用户报错。
    from engine.ooxml import verify_openable
    broken = verify_openable(args.output_docx)
    if broken:
        print(f'严重：{args.output_docx} Word 可能拒绝打开 —— 不要交付',
              file=sys.stderr)
        for x in broken:
            print(f'  - {x}', file=sys.stderr)
        sys.exit(1)

    for w in warnings:
        print(f'warning: {w}', file=sys.stderr)
    print(f'wrote {args.output_docx}  (style={style}, blocks={len(blocks)})')

    if not args.no_conformance:
        from conformance import summarize
        summarize(args.output_docx, cfg, overrides=_overrides, style_name=style)


if __name__ == '__main__':
    main()
