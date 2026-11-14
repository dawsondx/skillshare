#!/usr/bin/env bash
# 全套回归。移植到新环境后先跑这个 —— 全绿才说明装对了。
set -u
cd "$(dirname "$0")/.."
fail=0
for f in tests/test_*.py; do
  printf '  %-24s ' "$(basename "$f" .py)"
  if out=$(timeout 300 python3 "$f" 2>&1); then echo "$out" | tail -1
  else echo FAIL; echo "$out" | grep -iE '★|FAIL|Error' | head -4 | sed 's/^/       /'; fail=1; fi
done
for s in $(python3 scripts/build.py --list-styles | awk '{print $1}'); do
  printf '  %-24s ' "风格包 $s"
  # 「待办」不是失败 —— fixture 里有一张故意不写表名的表，检查器把它报成
  # 待办（有人要补名字），那是设计如此。只有「不符合」才算挂。
  if python3 scripts/build.py tests/fixture.md /tmp/_rg.docx --style "$s" >/tmp/_rg.txt 2>&1 \
     && python3 scripts/check.py /tmp/_rg.docx --quiet >/dev/null 2>&1 \
     && ! grep -q 条不符合 /tmp/_rg.txt; then echo "build/check/符合性 通过"
  else echo FAIL; tail -3 /tmp/_rg.txt | sed 's/^/       /'; fail=1; fi
done
[ $fail = 0 ] && echo $'\n全部通过' || echo $'\n有失败项，不要交付'
exit $fail
