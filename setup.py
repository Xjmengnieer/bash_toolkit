"""Optional ~/.bashrc hook when BASH_TOOLKIT_PROJECT_ROOT is set during pip install."""

from __future__ import annotations

import os
from pathlib import Path

from setuptools import setup
from setuptools.command.develop import develop
from setuptools.command.editable_wheel import editable_wheel
from setuptools.command.install import install


def _maybe_configure_bashrc() -> None:
    root = os.environ.get("BASH_TOOLKIT_PROJECT_ROOT", "").strip()
    if not root:
        return
    from bash_toolkit.install_config import configure_install

    pkg_root = Path(__file__).resolve().parent
    configure_install(cli_bin_dir=pkg_root / "bin", project_root=root)
    print(
        "提示: 新开终端自动生效；当前终端请执行 source ~/.bashrc",
        flush=True,
    )


class DevelopWithBashrc(develop):
    def run(self) -> None:
        super().run()
        _maybe_configure_bashrc()


class InstallWithBashrc(install):
    def run(self) -> None:
        super().run()
        _maybe_configure_bashrc()


class EditableWheelWithBashrc(editable_wheel):
    def run(self) -> None:
        super().run()
        _maybe_configure_bashrc()


setup(
    cmdclass={
        "develop": DevelopWithBashrc,
        "install": InstallWithBashrc,
        "editable_wheel": EditableWheelWithBashrc,
    }
)
