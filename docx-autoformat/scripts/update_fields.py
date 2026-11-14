#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pre-compute Word fields (TOC, PAGE, SEQ, STYLEREF, REF) via LibreOffice.

A TOC written by code is an empty field with a placeholder as its cached
result. Word rebuilds it on open only if the user lets it, and many users just
see the placeholder and assume the document is broken. Driving LibreOffice over
UNO to refresh the indexes and re-save bakes a real, populated TOC into the
file, so the document looks right the moment it is opened -- in Word, WPS,
Google Docs, or a PDF preview.

    python3 update_fields.py in.docx [out.docx]

THIS STEP IS LOSSY. Do not run it by default. Measured on LibreOffice 26.2
(re-measure with --self-test if the environment changed):

  works
    * The TOC is genuinely built -- real entries, correct hierarchy, dot
      leaders and page numbers, using the TOC 1/2/3 styles we pre-defined.
      Verified: 0 TOC paragraphs before, 10 after.
    * STYLEREF and SEQ fields survive the round-trip intact.

  costs
    * The TOC field itself is GONE afterwards. LibreOffice's .docx export
      flattens it into ordinary paragraphs, so the reader sees a correct table
      of contents but can no longer update it in Word. Add a chapter and it
      silently goes stale.
    * REF fields (cross-references) are flattened to plain text the same way.
    * w:updateFields is dropped, so Word will not offer to recalculate.
    * w:eastAsia font attributes are stripped from runs, so Chinese text falls
      back to the theme font. check.py reports this as cjk-font-missing; it is
      the single biggest reason not to use this step on a CJK document.

  therefore
    Use this only for read-only deliverables -- something being printed, sent
    to a client who will not edit it, or converted straight to PDF. For any
    document the recipient will keep working on, ship the live fields instead
    and tell them to press Ctrl+A then F9 once.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

PORT = 2002


def _url(p):
    return Path(p).resolve().as_uri()


def start_soffice():
    proc = subprocess.Popen(
        ['soffice', '--headless', '--norestore', '--invisible', '--nologo',
         f'--accept=socket,host=127.0.0.1,port={PORT};urp;'],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return proc


def connect(timeout=45):
    import uno
    ctx = uno.getComponentContext()
    resolver = ctx.ServiceManager.createInstanceWithContext(
        'com.sun.star.bridge.UnoUrlResolver', ctx)
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            return resolver.resolve(
                f'uno:socket,host=127.0.0.1,port={PORT};urp;StarOffice.ComponentContext')
        except Exception as e:                       # noqa: BLE001
            last = e
            time.sleep(1)
    raise RuntimeError(f'could not connect to soffice on port {PORT}: {last}')


def update(in_path, out_path):
    import uno                                        # noqa: F401
    from com.sun.star.beans import PropertyValue

    proc = start_soffice()
    try:
        ctx = connect()
        desktop = ctx.ServiceManager.createInstanceWithContext(
            'com.sun.star.frame.Desktop', ctx)

        def pv(name, value):
            p = PropertyValue()
            p.Name, p.Value = name, value
            return p

        doc = desktop.loadComponentFromURL(
            _url(in_path), '_blank', 0, (pv('Hidden', True), pv('UpdateDocMode', 3)))
        if doc is None:
            raise RuntimeError('LibreOffice refused to open the document')
        try:
            doc.getTextFields().refresh()
        except Exception as e:                        # noqa: BLE001
            print(f'note: text field refresh failed: {e}', file=sys.stderr)
        try:
            idx = doc.getDocumentIndexes()
            for i in range(idx.getCount()):
                idx.getByIndex(i).update()
        except Exception as e:                        # noqa: BLE001
            print(f'note: index refresh failed: {e}', file=sys.stderr)
        try:
            doc.refresh()
        except Exception:                             # noqa: BLE001
            pass
        doc.storeToURL(_url(out_path), (pv('FilterName', 'MS Word 2007 XML'),))
        doc.close(False)
        return True
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=15)
        except Exception:                             # noqa: BLE001
            proc.kill()


def toc_entry_count(path):
    """How many TOC entries actually made it into the file."""
    import zipfile
    import re
    with zipfile.ZipFile(path) as z:
        xml = z.read('word/document.xml').decode('utf-8', 'replace')
    return len(re.findall(r'w:styleId="TOC\d"|<w:pStyle w:val="TOC\d"', xml))


def main():
    if '--self-test' in sys.argv:
        src = sys.argv[sys.argv.index('--self-test') + 1]
        out = '/tmp/_selftest_updated.docx'
        update(src, out)
        print(f'before: {toc_entry_count(src)} TOC paragraphs')
        print(f'after : {toc_entry_count(out)} TOC paragraphs')
        return
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else src
    tmp = dst + '.tmp.docx'
    update(src, tmp)
    os.replace(tmp, dst)
    print(f'updated fields -> {dst}')


if __name__ == '__main__':
    main()
