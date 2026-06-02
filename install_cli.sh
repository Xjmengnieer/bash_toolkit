#!/usr/bin/env bash
# bash_toolkit：克隆后安装 bash_utils / bash_register_csv（每人每台机器一次）
# 也可: pip install -e /path/to/bash_toolkit && source install_cli.sh
#
# ┌─────────────────────────────────────────────────────────────────────────────┐
# │ 三种用法（任选其一）                                                         │
# ├──────────────────────────────┬──────────────────┬───────────────────────────┤
# │ 命令                          │ ~/.bashrc        │ 当前这个终端立刻能用？     │
# ├──────────────────────────────┼──────────────────┼───────────────────────────┤
# │ bash scripts/install_cli.sh  │ 写入             │ 否 → 再 source ~/.bashrc │
# │ source scripts/install_cli.sh│ 写入             │ 是（推荐，一条命令搞定）   │
# │ source .../install_cli.sh \  │ 不写             │ 是（临时试用）             │
# │   --no-bashrc                │                  │                           │
# └──────────────────────────────┴──────────────────┴───────────────────────────┘
#
# bash 与 source 的区别：
#   bash  在「子 shell」里跑，改不了你现在这个终端的环境变量，只会改磁盘上的 ~/.bashrc。
#   source 在「当前终端」里跑，既能写 ~/.bashrc，又能立刻把 scripts/bin/ 加进 PATH。
#
# 因此「bash install_cli.sh」和「source install_cli.sh」都会写 ~/.bashrc，差别只是
# 后者不用再多敲一行 source ~/.bashrc。
set -euo pipefail

usage() {
  cat <<'EOF'
用法: install_cli.sh [选项]

选项:
  --bashrc      写入 ~/.bashrc（默认）
  --no-bashrc   不写 ~/.bashrc（须用 source 运行）
  -h, --help    显示此说明

三种用法（任选其一）:

  1) 默认（分两步，适合不想 source 脚本时）
       bash scripts/install_cli.sh
       source ~/.bashrc
     → 写入 ~/.bashrc；当前终端第二步才生效

  2) 推荐（一步，写 bashrc + 当前终端立刻生效）
       source scripts/install_cli.sh

  3) 仅当前终端试用（不改 ~/.bashrc）
       source scripts/install_cli.sh --no-bashrc

bash 与 source: bash 在子 shell 里执行，PATH 不会留到当前终端；
source 在当前终端执行，可立刻使用 bash_utils / bash_register_csv。
EOF
}

_is_sourced() {
  [[ "${BASH_SOURCE[0]}" != "${0}" ]]
}

WRITE_BASHRC=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --bashrc) WRITE_BASHRC=1; shift ;;
    --no-bashrc) WRITE_BASHRC=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "error: 未知参数: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLI_BIN_DIR="${SCRIPT_DIR}/bin"
MARK_BEGIN="# --- bash_toolkit CLI ---"
MARK_END="# --- end bash_toolkit CLI ---"

chmod +x "${CLI_BIN_DIR}/bash_utils" "${CLI_BIN_DIR}/bash_register_csv"

_prepend_cli_path() {
  case ":${PATH}:" in
    *":${CLI_BIN_DIR}:"*) ;;
    *) export PATH="${CLI_BIN_DIR}:${PATH}" ;;
  esac
}

_write_bashrc() {
  local bashrc="${HOME}/.bashrc"
  touch "${bashrc}"
  CLI_BIN_DIR="${CLI_BIN_DIR}" MARK_BEGIN="${MARK_BEGIN}" MARK_END="${MARK_END}" \
    python3 <<'PY'
import os
import re
from pathlib import Path

bashrc = Path(os.environ["HOME"]) / ".bashrc"
cli_bin_dir = os.environ["CLI_BIN_DIR"]
begin = os.environ["MARK_BEGIN"]
end = os.environ["MARK_END"]
block = (
    f"\n{begin}\n"
    f'case ":${{PATH}}:" in\n'
    f'  *":{cli_bin_dir}:"*) ;;\n'
    f'  *) export PATH="{cli_bin_dir}:${{PATH}}" ;;\n'
    f"esac\n"
    f"{end}\n"
)
text = bashrc.read_text(encoding="utf-8") if bashrc.stat().st_size else ""
# 删除旧配置段（含曾引用 env.sh 的版本）
pat = re.compile(
    r"\n?# --- (?:bash_toolkit|250123_smt_defect_classification) CLI[^\n]*\n.*?# --- end (?:bash_toolkit|250123_smt_defect_classification) CLI ---\n?",
    re.DOTALL,
)
text, n = pat.subn("\n", text)
# 删除遗留的单独 env.sh source 行
text = re.sub(r'\n\[ -f "[^"]*/scripts/env\.sh" \] && \. "[^"]*/scripts/env\.sh"\n', "\n", text)
text = re.sub(
    r"\n# 250123_smt_defect_classification: bash_utils / bash_register_csv\n(?:.*\n)*?unset _SMT_ENV_SH\n",
    "\n",
    text,
)
# 旧版 PATH 指向 scripts/（非 scripts/bin/）的 export 行
text = re.sub(
    r'\nexport PATH="[^"]*/250123_smt_defect_classification/scripts:\$\{PATH\}"\n',
    "\n",
    text,
)
if not text.endswith("\n"):
    text += "\n"
bashrc.write_text(text + block, encoding="utf-8")
print("已更新" if n else "已写入", f"{bashrc} 中的 CLI 配置段")
PY
}

if (( WRITE_BASHRC )); then
  _write_bashrc
  if _is_sourced; then
    _prepend_cli_path
    hash -r 2>/dev/null || true
    echo "已写 ~/.bashrc，当前终端已生效（已 hash -r）。验证: bash_utils -h"
  else
    echo "已写 ~/.bashrc（新开的终端会自动生效）。"
    echo "当前终端还须执行: source scripts/install_cli.sh"
    echo "（会更新 PATH 并 hash -r，避免仍指向已删除的 scripts/bash_utils）"
    echo "验证: bash_utils -h && bash_register_csv -h"
  fi
else
  if _is_sourced; then
    _prepend_cli_path
    hash -r 2>/dev/null || true
    echo "未写 ~/.bashrc，当前 shell 已生效。验证: bash_utils -h"
  else
    echo "error: --no-bashrc 须用 source 运行，例如:" >&2
    echo "  source scripts/install_cli.sh --no-bashrc" >&2
    exit 1
  fi
fi
