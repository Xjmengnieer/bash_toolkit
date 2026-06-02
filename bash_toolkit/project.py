"""Resolve the target ML project root (train_data.py / algo_test_utils.py live here)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Union

ENV_PROJECT_ROOT = "BASH_TOOLKIT_PROJECT_ROOT"

PathLike = Union[str, Path]


def resolve_project_root(explicit: Optional[PathLike] = None) -> Path:
    """
    解析要修改的配置文件所在项目根目录。

    优先级:
      1. 显式参数 ``explicit``（CLI ``--project-root`` 或 JSON ``project_root``）
      2. 环境变量 ``BASH_TOOLKIT_PROJECT_ROOT``
      3. 从当前工作目录向上查找含 ``train_data.py`` 或 ``algo_test_utils.py`` 的目录
      4. 当前工作目录
    """
    if explicit is not None:
        root = Path(explicit).expanduser().resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"project root 不是目录: {root}")
        return root

    env = os.environ.get(ENV_PROJECT_ROOT, "").strip()
    if env:
        root = Path(env).expanduser().resolve()
        if root.is_dir():
            return root

    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "train_data.py").is_file() or (candidate / "algo_test_utils.py").is_file():
            return candidate
    return cwd


def default_algo_test_utils_path(project_root: Optional[PathLike] = None) -> Path:
    return resolve_project_root(project_root) / "algo_test_utils.py"


def package_root() -> Path:
    """本库安装目录的上一级（含 bash_register_csv_jobs/、install_cli.sh）。"""
    return Path(__file__).resolve().parent.parent
