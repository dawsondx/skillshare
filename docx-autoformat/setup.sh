#!/usr/bin/env bash
# 装依赖。**一般不用手工跑** —— 脚本第一次运行时会自己把缺的装上。
# 这个文件留给「想一次装齐、包括可选组件」的场合。
#
#   bash setup.sh            装必需的（python-docx）
#   bash setup.sh --full     连可选的一起装（LibreOffice / poppler / graphviz，需要 sudo）

set -u
PY=${PYTHON:-python3}

pip_install() {
  $PY -m pip install "$@" 2>/dev/null \
    || $PY -m pip install "$@" --break-system-packages 2>/dev/null \
    || $PY -m pip install "$@" --user 2>/dev/null
}

echo "== 必需依赖 =="
if $PY -c 'import docx' 2>/dev/null; then
  echo "  python-docx 已安装"
else
  pip_install python-docx \
    && echo "  python-docx 安装完成" \
    || { echo "  ✗ python-docx 装不上，手工执行：pip install python-docx"; exit 1; }
fi

echo "== 推荐依赖（Pillow，Mermaid 绘图用；缺了不影响排版）=="
$PY -c 'import PIL' 2>/dev/null && echo "  Pillow 已安装" \
  || { pip_install Pillow && echo "  Pillow 安装完成" || echo "  Pillow 没装上，不影响排版"; }

if [ "${1:-}" = "--full" ]; then
  echo "== 可选组件（需要 sudo）=="
  echo "   这几个装了效果更好，缺了都有降级路径："
  echo "     LibreOffice    转 PDF 核对版面、报告里的页码"
  echo "     poppler-utils  pdftotext / pdftoppm"
  echo "     graphviz       Mermaid 流程图"
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update -qq && sudo apt-get install -y libreoffice poppler-utils graphviz \
      || echo "  安装失败，可手工执行上面那条 apt 命令"
  else
    echo "  不是 apt 系统，请按发行版自行安装"
  fi
fi

echo
$PY scripts/doctor.py
