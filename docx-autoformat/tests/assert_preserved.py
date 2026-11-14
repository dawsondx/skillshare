#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assert that reflow kept everything it promised to keep.

    python3 assert_preserved.py before.docx after.docx

Also asserts the fixture actually CONTAINS each feature -- a preservation test
against a document with no comments in it passes for the wrong reason."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
from reflow import integrity                                   # noqa: E402

MUST_SURVIVE = ('comments', 'tracked_insertions', 'tracked_deletions',
                'hyperlinks', 'equations', 'tables')


def main():
    before, after = integrity(sys.argv[1]), integrity(sys.argv[2])
    problems = []
    for k in MUST_SURVIVE:
        if before[k] == 0:
            problems.append(f'{k}: fixture contains none -- this test proves nothing')
        elif after[k] != before[k]:
            problems.append(f'{k}: {before[k]} -> {after[k]}')
    if problems:
        for p in problems:
            print(f'  {p}', file=sys.stderr)
        sys.exit(1)
    print('  ' + ', '.join(f'{k}={before[k]}' for k in MUST_SURVIVE) + ' all intact')


if __name__ == '__main__':
    main()
