"""Write ~/.bashrc block for bash_toolkit CLI (PATH + optional project root)."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

MARK_BEGIN = "# --- bash_toolkit CLI ---"
MARK_END = "# --- end bash_toolkit CLI ---"

_LEGACY_BLOCK_RE = re.compile(
    r"\n?# --- (?:bash_toolkit|250123_smt_defect_classification) CLI[^\n]*\n"
    r".*?"
    r"# --- end (?:bash_toolkit|250123_smt_defect_classification) CLI ---\n?",
    re.DOTALL,
)
_LEGACY_ENV_SH_RE = re.compile(
    r'\n\[ -f "[^"]*/scripts/env\.sh" \] && \. "[^"]*/scripts/env\.sh"\n'
)
_LEGACY_SMT_ENV_RE = re.compile(
    r"\n# 250123_smt_defect_classification: bash_utils / bash_register_csv\n"
    r"(?:.*\n)*?"
    r"unset _SMT_ENV_SH\n"
)
_LEGACY_PATH_RE = re.compile(
    r'\nexport PATH="[^"]*/250123_smt_defect_classification/scripts:\$\{PATH\}"\n'
)


def _bash_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def build_block(cli_bin_dir: Path, project_root: Path | None = None) -> str:
    cli = str(cli_bin_dir.resolve())
    lines = [
        "",
        MARK_BEGIN,
        'case ":${PATH}:" in',
        f'  *":{cli}:"*) ;;',
        f'  *) export PATH="{cli}:${{PATH}}" ;;',
        "esac",
    ]
    if project_root is not None:
        root = _bash_escape(str(project_root.resolve()))
        lines.append(f'export BASH_TOOLKIT_PROJECT_ROOT="{root}"')
    lines.extend([MARK_END, ""])
    return "\n".join(lines) + "\n"


def _validate_project_root(project_root: Path) -> None:
    if not project_root.is_dir():
        raise FileNotFoundError(f"project root 不是目录: {project_root}")
    markers = ("train_data.py", "algo_test_utils.py")
    if not any((project_root / name).is_file() for name in markers):
        print(
            f"warning: {project_root} 下未找到 train_data.py 或 algo_test_utils.py",
            file=sys.stderr,
        )


def write_bashrc(
    cli_bin_dir: Path,
    project_root: Path | None = None,
) -> tuple[Path, bool]:
    """
    更新 ~/.bashrc 中的 bash_toolkit 配置段。

    Returns:
        (bashrc 路径, 是否为更新已有配置)
    """
    if project_root is not None:
        project_root = project_root.expanduser().resolve()
        _validate_project_root(project_root)

    bashrc = Path.home() / ".bashrc"
    bashrc.parent.mkdir(parents=True, exist_ok=True)
    if not bashrc.exists():
        bashrc.touch()

    text = bashrc.read_text(encoding="utf-8") if bashrc.stat().st_size else ""
    text, removed = _LEGACY_BLOCK_RE.subn("\n", text)
    text = _LEGACY_ENV_SH_RE.sub("\n", text)
    text = _LEGACY_SMT_ENV_RE.sub("\n", text)
    text = _LEGACY_PATH_RE.sub("\n", text)
    if text and not text.endswith("\n"):
        text += "\n"

    block = build_block(cli_bin_dir, project_root)
    bashrc.write_text(text + block, encoding="utf-8")
    return bashrc, removed > 0


def configure_install(
    cli_bin_dir: Path | None = None,
    project_root: str | Path | None = None,
) -> Path | None:
    """
    安装时写入 ~/.bashrc。

    ``project_root`` 省略时仅写 PATH；若传入字符串会先读环境变量
    ``BASH_TOOLKIT_PROJECT_ROOT``（当值为 None 且未显式传参时由调用方决定）。
    """
    if cli_bin_dir is None:
        cli_bin_dir = Path(__file__).resolve().parent.parent / "bin"

    root: Path | None = None
    if project_root is not None:
        raw = str(project_root).strip()
        if raw:
            root = Path(raw).expanduser()

    bashrc, updated = write_bashrc(cli_bin_dir, root)
    action = "已更新" if updated else "已写入"
    root_msg = f"，BASH_TOOLKIT_PROJECT_ROOT={root.resolve()}" if root else ""
    print(f"{action} {bashrc} 中的 CLI 配置段{root_msg}")
    return bashrc


def main() -> None:
    cli_bin = os.environ.get("CLI_BIN_DIR", "").strip()
    project_root = os.environ.get("PROJECT_ROOT_FOR_BASHRC", "").strip() or None
    if not cli_bin:
        print("error: 缺少环境变量 CLI_BIN_DIR", file=sys.stderr)
        raise SystemExit(1)
    configure_install(Path(cli_bin), project_root)


if __name__ == "__main__":
    main()
