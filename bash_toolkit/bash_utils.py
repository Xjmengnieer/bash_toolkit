#!/usr/bin/env python3
"""
Bash / 版本目录常用工具（从 ceshi.py、bash_add_suffix.py 抽离）。

子命令与函数对照
----------------
+----------------------+--------+---------------------+------------------------------------------+
| CLI 子命令           | 缩写   | Python 函数         | 作用                                     |
+======================+========+=====================+==========================================+
| rewrite-bash-dir     | rwbd   | rewrite_bash_dir    | 批量改 .sh 内 --key=value 参数内容       |
| rename-bash-date     | rnbd   | rename_bash_date    | 批量重命名子目录下 .sh 文件名            |
| print-model-version  | pmv    | print_model_version | 列出 checkpoint 目录名，便于粘贴配置     |
| append-test-suite    | ats    | append_test_suite     | 将源测试集 CSV 登记追加到目标测试集     |
+----------------------+--------+---------------------+------------------------------------------+

安装为 shell 命令（一次性）::

  cd /path/to/bash_toolkit && pip install -e .
  source install_cli.sh                # 见 install_cli.sh 注释

用法（任选一种写法）::

  # 推荐: -func 指定功能，后面跟该功能的参数
  bash_utils -func rwbd \\
    --bash-dir bash_scripts/body/260527_test \\
    --rules-json '{"--version_name=": {"replace": [["v2.16.15", "v2.16.17"]]}}' \\
    --dry-run

  bash_utils -func rnbd \\
    --bash-dir bash_scripts/body \\
    --folders 260526,260526_tg --replace 260526 --new 260527

  bash_utils -func pmv \\
    --version-dir /mnt/seaweedfs-hdd/xianjianming/temp/body

  # 等价简写: 子命令直接写在第一位（无需 -func）
  bash_utils rewrite-bash-dir --bash-dir bash_scripts/body/260527_test --rules-file rules.json

  # 函数名也可用下划线: rewrite_bash_dir
  bash_utils -f print_model_version --version-dir /mnt/.../temp/body

  bash_utils -func ats \\
    --part-name singlepinpad --from jira3632_xh_op,jira3859_xh_op --to jiraissues --dry-run

  # 仍可用 python（不加入 PATH 时）
  python3 scripts/bash_utils.py -func rename-bash-date --bash-dir bash_scripts/body ...

默认 rules 模板: 库内 ``rewrite_bash_dir_rules.jsonc``（JSONC，可用 ``//`` 注释；复制后按需修改）。

跨项目使用时在目标项目根目录执行，或通过 ``--algo-file`` / 环境变量 ``BASH_TOOLKIT_PROJECT_ROOT`` 指定项目路径。

rules.json 示例（仅 rwbd 需要，也可用 --rules-json 代替）::

  {
    "--version_name=": {
      "replace": [["v2.16.15", "v2.16.17"]],
      "suffix": "tg"
    },
    "--ckp=": {
      "replace": [["v2.16.15", "v2.16.17"]]
    },
    "--specila_issue_list=": {
      "suffix": ",jira_4019_tg"
    }
  }
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union

# rewrite_bash_dir 的 rules 结构：
#   key   -> 要匹配的参数前缀，须与 .sh 里写法一致，如 "--version_name="、"--ckp="
#   value -> {"replace": [[old, new], ...], "suffix": "可选追加后缀"}
RuleDict = Dict[str, Dict[str, Any]]

# 子命令缩写（rwbd / rnbd / pmv）
COMMAND_ALIASES = {
    "rwbd": "rewrite-bash-dir",
    "rnbd": "rename-bash-date",
    "pmv": "print-model-version",
    "ats": "append-test-suite",
}

from bash_toolkit.project import default_algo_test_utils_path, package_root

_PACKAGE_ROOT = package_root()
_DEFAULT_RULES_JSONC = _PACKAGE_ROOT / "rewrite_bash_dir_rules.jsonc"


def _parse_csv_list(value: str) -> List[str]:
    """将逗号/分号分隔的字符串解析为列表（用于 --folders）。"""
    return [x.strip() for x in value.replace(";", ",").split(",") if x.strip()]


def _apply_replace_pairs(val: str, replace_pairs: Sequence[Sequence[Any]]) -> str:
    """
    按顺序做字符串替换；old 后若紧跟数字则跳过，避免 ``v2.16.15`` 误改 ``v2.16.150`` / ``v2.16.1500``。
    多条 replace 时按 old 长度降序，先替换更长片段。
    """
    pairs = [(str(old), str(new)) for old, new in replace_pairs]
    pairs.sort(key=lambda p: len(p[0]), reverse=True)
    out = val
    for old, new in pairs:
        if not old:
            continue
        out = re.sub(re.escape(old) + r"(?!\d)", new, out)
    return out


def rewrite_bash_dir(
    bash_dir: Union[str, Path],
    rules: RuleDict,
    exts: Sequence[str] = (".sh", ".bash"),
    backup: bool = False,
    dry_run: bool = False,
) -> int:
    """
    批量修改目录下 bash 脚本中的命令行参数值（不改文件名）。

    来源: bash_add_suffix.py

    功能
    ----
    递归扫描 ``bash_dir`` 下所有 ``.sh`` / ``.bash``，按 ``rules`` 匹配并改写参数值。
    支持两种写法（与训练脚本里常见格式一致）::

        --version_name=v2.16.15whiteslimf1
        --ckp="/mnt/.../bodywhiteslimf1v2.16.14"

    每条 rule 可配置:
      - ``replace``: ``[[old, new], ...]``，对参数 value 做字符串替换（按 old 长度降序；old 后紧跟数字时不替换，避免版本号叠加）
      - ``suffix``: 在 value 末尾追加字符串（若已以该后缀结尾则跳过）

    参数
    ----
    bash_dir:
        bash 脚本根目录，会 ``rglob`` 递归子目录。
    rules:
        见模块顶部 ``RuleDict`` 说明及 ``rules.json`` 示例。
    exts:
        要处理的文件后缀，默认 ``.sh``、``.bash``。
    backup:
        为 True 且实际写入时，若不存在 ``*.sh.bak`` 则备份原始内容（默认不写备份）。
    dry_run:
        为 True 时只打印 ``[MODIFY]`` 路径，不写盘。

    返回
    ----
    发生内容变更的文件数量（dry_run 时同样统计“将会修改”的数量）。

    示例
    ----
    ::

        rules = {
            "--version_name=": {"replace": [["v2.16.15", "v2.16.17"]]},
            "--ckp=": {"replace": [["v2.16.15", "v2.16.17"]]},
            "--specila_issue_list=": {"suffix": ",jira_4019_tg"},
        }
        rewrite_bash_dir("bash_scripts/body/260527_test", rules, dry_run=True)
    """
    bash_dir = Path(bash_dir)
    if not bash_dir.is_dir():
        raise FileNotFoundError(f"bash_dir not found: {bash_dir}")

    modified = 0
    for path in bash_dir.rglob("*"):
        if not path.is_file() or path.suffix not in exts:
            continue

        text = path.read_text(encoding="utf-8")
        orig_text = text

        for key, rule in rules.items():
            suffix = rule.get("suffix")
            replace_pairs = rule.get("replace")

            # 匹配 --key="quoted" 或 --key=unquoted（到下一个空白为止）
            pattern = re.compile(rf"({re.escape(key)})(?:\"([^\"]*)\"|([^\s]*))")

            def repl(match: re.Match, _suffix=suffix, _replace_pairs=replace_pairs) -> str:
                key_part = match.group(1)
                quoted_val = match.group(2)
                plain_val = match.group(3)
                val = quoted_val if quoted_val is not None else plain_val

                if _replace_pairs:
                    val = _apply_replace_pairs(val, _replace_pairs)

                if _suffix and not val.endswith(str(_suffix)):
                    val = f"{val}{_suffix}"

                if quoted_val is not None:
                    return f'{key_part}"{val}"'
                return f"{key_part}{val}"

            text = pattern.sub(repl, text)

        if text != orig_text:
            modified += 1
            print(f"[MODIFY] {path}")
            if dry_run:
                continue
            if backup:
                bak = path.with_suffix(path.suffix + ".bak")
                if not bak.exists():
                    bak.write_text(orig_text, encoding="utf-8")
            path.write_text(text, encoding="utf-8")

    if dry_run:
        print(f"[dry-run] would modify {modified} file(s)")
    else:
        print(f"modified {modified} file(s)")
    return modified


def rename_bash_date(
    bash_dir: Union[str, Path],
    version_list: Iterable[str],
    replace_s: str,
    new_s: str,
    dry_run: bool = False,
) -> int:
    """
    批量重命名 bash 脚本文件（只改文件名，不改文件内容）。

    来源: ceshi.py ``rename_bash_date``

    功能
    ----
    对 ``bash_dir/<子目录>/`` 下每个 ``*.sh``，将文件名中的 ``replace_s`` 替换为 ``new_s``。
    典型场景: 复制 ``bash_scripts/body/260526`` 为 ``260527`` 后，把脚本名里的日期一并改掉。

    参数
    ----
    bash_dir:
        如 ``bash_scripts/body``。
    version_list:
        子目录名列表，如 ``["260526", "260526_tg"]``。
    replace_s / new_s:
        文件名替换对，如 ``replace_s="260526"``, ``new_s="260527"``。
    dry_run:
        为 True 时只打印 ``[RENAME]``，不执行 ``mv``。

    返回
    ----
    实际（或 dry_run 下将要）重命名的文件数。

    示例
    ----
    ::

        rename_bash_date(
            "bash_scripts/body",
            version_list=["260526", "260526_tg"],
            replace_s="260526",
            new_s="260527",
        )
        # bodywhitef1v1exp_260526.sh -> bodywhitef1v1exp_260527.sh
    """
    bash_dir = Path(bash_dir)
    renamed = 0
    for version_dir in version_list:
        sub = bash_dir / version_dir
        if not sub.is_dir():
            print(f"[SKIP] not a directory: {sub}", file=sys.stderr)
            continue
        for sh in sorted(sub.glob("*.sh")):
            new_name = sh.name.replace(replace_s, new_s)
            if new_name == sh.name:
                continue
            dst = sh.parent / new_name
            print(f"[RENAME] {sh} -> {dst}")
            if not dry_run:
                shutil.move(str(sh), str(dst))
            renamed += 1
    print(f"renamed {renamed} file(s)")
    return renamed


def print_model_version(version_dir: Union[str, Path]) -> None:
    """
    列出目录下的条目名，输出为 Python 字符串列表格式，便于粘贴到配置。

    来源: ceshi.py ``print_model_version``

    功能
    ----
    遍历 ``version_dir`` 下所有文件/子目录，每行打印::

        '目录或文件名',

    常用于:
      - 查看 ``/mnt/.../temp/body`` 下已有 checkpoint 版本文件夹
      - 复制到 train_data / 文档里做版本对照

    参数
    ----
    version_dir:
        模型 checkpoint 根目录，如 ``/mnt/seaweedfs-hdd/xianjianming/temp/body``。

    示例
    ----
    ::

        print_model_version("/mnt/seaweedfs-hdd/xianjianming/temp/body/v2.16.14")
        # 输出:
        # 'bodywhiteslimf1v2.16.14mdbdg',
        # 'bodywhiteslimf1v2.16.14mdbdgts',
    """
    version_dir = Path(version_dir)
    for name in sorted(version_dir.iterdir()):
        if name.is_dir() or name.is_file():
            print(f"'{name.name}',")


def _resolve_command_name(name: str) -> str:
    """下划线转连字符，并解析缩写 rwbd / rnbd / pmv。"""
    key = name.replace("_", "-")
    return COMMAND_ALIASES.get(key, key)


def _normalize_argv(argv: Sequence[str]) -> List[str]:
    """
  统一 CLI 入参，支持:
    bash_utils -func rwbd ...
    bash_utils -f rewrite_bash_dir ...   (下划线自动转连字符)
    bash_utils rewrite-bash-dir ...      (完整子命令名)
    """
    out = list(argv)
    if len(out) >= 2 and out[0] in ("-func", "--func", "-f"):
        out = [out[1]] + out[2:]
    if out and not out[0].startswith("-"):
        out[0] = _resolve_command_name(out[0])
    return out


def _strip_json_line_comments(text: str) -> str:
    """去掉 ``//`` 行注释（标准 JSON 不支持；rules 文件里便于临时禁用某条 rule）。"""
    out_lines = []
    for line in text.splitlines():
        if "//" not in line:
            out_lines.append(line)
            continue
        # 忽略字符串内的 //（rules 里 value 一般不含 //）
        in_str = False
        escape = False
        cut = len(line)
        for i, ch in enumerate(line):
            if escape:
                escape = False
                continue
            if ch == "\\":
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if not in_str and ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                cut = i
                break
        out_lines.append(line[:cut].rstrip())
    return "\n".join(out_lines)


def _import_register_csvs():
    from bash_toolkit import register_csvs as rcc  # noqa: WPS433

    return rcc


def _read_algo_test_utils_lines(path: Path) -> List[str]:
    text = path.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    return text.splitlines(keepends=True)


def extract_valdataset_algo_keys(
    lines: Sequence[str],
    part_name: str,
    suite_name: str,
) -> List[str]:
    """
    从 ``get_test_all_csvs`` 中解析某 ``part_name`` + ``valdataset`` 分支里
    ``val_image_pair_path_list`` 引用的 ``algo_test_csvs[part_name]['key']``（保持顺序）。
    """
    rcc = _import_register_csvs()
    pb = rcc.find_part_branch_line_in_get_test(list(lines), part_name)
    nxt = rcc.find_next_part_branch_or_func_return(list(lines), pb)
    vd_line = rcc.find_valdataset_branch_line(list(lines), pb, nxt, suite_name)
    if vd_line is None:
        raise ValueError(
            f"未找到 part_name == {part_name!r} 下 valdataset == {suite_name!r} 的分支"
        )
    span = rcc.find_val_image_pair_list_span(list(lines), vd_line, nxt)
    if span is None:
        raise ValueError(
            f"valdataset == {suite_name!r} 存在，但无法解析 val_image_pair_path_list 字面列表"
        )
    assign, close_line, _close_col = span
    ordered: List[str] = []
    seen: set[str] = set()
    for i in range(assign, close_line + 1):
        for m in rcc.VAL_LIST_KEY_RE.finditer(lines[i]):
            key = m.group(1)
            if key not in seen:
                seen.add(key)
                ordered.append(key)
    return ordered


def collect_valdataset_algo_keys_from_suites(
    lines: Sequence[str],
    part_name: str,
    source_suites: Iterable[str],
) -> List[str]:
    """按顺序合并多个源测试集的 key，跨测试集去重（保留首次出现顺序）。"""
    merged: List[str] = []
    seen: set[str] = set()
    for suite in source_suites:
        suite = suite.strip()
        if not suite:
            continue
        keys = extract_valdataset_algo_keys(lines, part_name, suite)
        if not keys:
            print(
                f"[WARN] 源测试集 {suite!r} 未解析到任何 key，已跳过",
                file=sys.stderr,
            )
            continue
        print(f"[INFO] 源 {suite!r}: {len(keys)} 个 key")
        for key in keys:
            if key not in seen:
                seen.add(key)
                merged.append(key)
    return merged


def append_test_suite(
    part_name: str,
    source_suites: Union[str, Iterable[str]],
    target_suite: str,
    algo_test_utils_path: Optional[Union[str, Path]] = None,
    dry_run: bool = False,
    backup: bool = True,
) -> int:
    """
    把源测试集（``--from``，可多个）在 ``get_test_all_csvs`` 里登记的 CSV 引用，
    **追加**到目标测试集（``--to``）的 ``val_image_pair_path_list`` 末尾。

    说明
    ----
    - 不是把两个测试集合并成一个新名字，而是「A 的条目加入 B 的列表」。
    - ``--from`` 支持逗号/分号分隔多个测试集名，按书写顺序合并 key，跨源去重。
    - 不移动/复制 CSV 文件，只改 ``algo_test_utils.py``；源测试集分支仍保留。
    - 源里的 ``algo_test_csvs[part_name]['…']`` key 须已在 ``algo_test_csvs_recent`` 等 dict 中定义。
    - 目标列表里已有的 key 会跳过，不重复追加。

    示例
    ----
    ::

        append_test_suite(
            "singlepinpad",
            ["jira3632_xh_op", "jira3859_xh_op"],
            "jiraissues",
            dry_run=True,
        )
        # CLI: --from jira3632_xh_op,jira3859_xh_op

    返回
    ----
    本次新追加到目标测试集的 key 数量。
    """
    algo_path = Path(algo_test_utils_path or default_algo_test_utils_path())
    if not algo_path.is_file():
        raise FileNotFoundError(
            f"algo_test_utils 不存在: {algo_path}（可设 --algo-file 或环境变量 BASH_TOOLKIT_PROJECT_ROOT）"
        )

    lines = _read_algo_test_utils_lines(algo_path)
    if isinstance(source_suites, str):
        suite_list = _parse_csv_list(source_suites)
    else:
        suite_list = [s.strip() for s in source_suites if str(s).strip()]
    if not suite_list:
        raise ValueError("--from 至少需要一个源测试集名")

    print(f"[INFO] 源测试集 ({len(suite_list)}): {suite_list}")
    source_keys = collect_valdataset_algo_keys_from_suites(lines, part_name, suite_list)
    if not source_keys:
        print("[WARN] 所有源测试集均未解析到 key，未修改文件", file=sys.stderr)
        return 0

    print(f"[INFO] 合并后共 {len(source_keys)} 个 key: {source_keys}")

    rcc = _import_register_csvs()
    out_lines, preview, msgs = rcc.merge_algo_valdataset_branch(
        list(lines), part_name, target_suite, source_keys
    )
    for msg in msgs:
        print(f"[INFO] {msg}")

    added = 0
    for row in preview:
        for m in rcc.VAL_LIST_KEY_RE.finditer(row):
            added += 1
    if added == 0 and not msgs:
        # merge 可能因 target 已含全部 key 而未产生 preview
        target_existing = set()
        try:
            pb = rcc.find_part_branch_line_in_get_test(list(lines), part_name)
            nxt = rcc.find_next_part_branch_or_func_return(list(lines), pb)
            vd_tgt = rcc.find_valdataset_branch_line(list(lines), pb, nxt, target_suite)
            if vd_tgt is not None:
                span = rcc.find_val_image_pair_list_span(list(lines), vd_tgt, nxt)
                if span:
                    assign, close_line, _ = span
                    target_existing = rcc.parse_val_list_algo_keys(
                        list(lines), assign, close_line
                    )
        except SystemExit:
            pass
        added = len([k for k in source_keys if k not in target_existing])
        if added == 0:
            print(f"[INFO] 目标 {target_suite!r} 已包含源测试集全部 key，无需修改")
            return 0

    print(f"[INFO] 将向 {target_suite!r} 追加 {added} 个 key")
    if preview:
        print("[PREVIEW] 追加行:")
        for row in preview:
            print(row, end="" if row.endswith("\n") else "\n")

    if dry_run:
        print("[dry-run] 未写入 algo_test_utils.py")
        return added

    if backup:
        bak = algo_path.with_suffix(algo_path.suffix + ".bak")
        if not bak.exists():
            bak.write_text("".join(lines), encoding="utf-8")
            print(f"[INFO] 已备份 -> {bak}")

    algo_path.write_text("".join(out_lines), encoding="utf-8")
    print(f"[OK] 已更新 {algo_path}")
    return added


def _load_rules_json(path: Path) -> RuleDict:
    """从 JSON 文件加载 rewrite_bash_dir 的 rules，并校验结构（支持 // 行注释）。"""
    raw = path.read_text(encoding="utf-8")
    data = json.loads(_strip_json_line_comments(raw))
    if not isinstance(data, dict):
        raise ValueError("rules JSON must be a top-level object")
    for key, rule in data.items():
        if not isinstance(rule, dict):
            raise ValueError(f"rule for {key!r} must be an object")
        if "replace" in rule:
            rule["replace"] = [(str(pair[0]), str(pair[1])) for pair in rule["replace"]]
    return data


def _build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器（各子命令对应上方公开函数）。"""
    parser = argparse.ArgumentParser(
        description="Bash scripts / version dir utilities.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # --- rewrite-bash-dir: 改 .sh 内容 ---
    p_rewrite = sub.add_parser(
        "rewrite-bash-dir",
        aliases=["rwbd"],
        help="批量改 .sh 内 --key=value / --key\"value\"（对应 rewrite_bash_dir，缩写 rwbd）",
    )
    p_rewrite.add_argument(
        "--bash-dir",
        required=True,
        type=Path,
        help="bash 脚本根目录（递归处理子目录）",
    )
    g = p_rewrite.add_mutually_exclusive_group(required=True)
    g.add_argument("--rules-file", type=Path, help="rules JSON 文件路径")
    g.add_argument("--rules-json", type=str, help="rules JSON 字符串（无需单独建文件）")
    p_rewrite.add_argument(
        "--backup",
        action="store_true",
        help="写入前生成 .sh.bak 备份（默认不写备份）",
    )
    p_rewrite.add_argument(
        "--no-backup",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    p_rewrite.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印将修改的文件，不写盘",
    )

    # --- rename-bash-date: 改 .sh 文件名 ---
    p_rename = sub.add_parser(
        "rename-bash-date",
        aliases=["rnbd"],
        help="重命名 bash_dir/<子目录>/*.sh 文件名（对应 rename_bash_date，缩写 rnbd）",
    )
    p_rename.add_argument(
        "--bash-dir",
        required=True,
        type=Path,
        help="如 bash_scripts/body",
    )
    p_rename.add_argument(
        "--folders",
        required=True,
        help="子目录名，逗号或分号分隔，如 260526,260526_tg",
    )
    p_rename.add_argument(
        "--replace",
        required=True,
        dest="replace_s",
        help="文件名中要替换的字符串",
    )
    p_rename.add_argument(
        "--new",
        required=True,
        dest="new_s",
        help="替换后的字符串",
    )
    p_rename.add_argument("--dry-run", action="store_true", help="只打印，不 mv")

    # --- print-model-version: 列 checkpoint 目录 ---
    p_pmv = sub.add_parser(
        "print-model-version",
        aliases=["pmv"],
        help="输出 'name', 格式目录列表（对应 print_model_version，缩写 pmv）",
    )
    p_pmv.add_argument(
        "--version-dir",
        required=True,
        type=Path,
        help="模型版本根目录",
    )

    # --- append-test-suite: 源测试集条目追加到目标测试集 ---
    p_ats = sub.add_parser(
        "append-test-suite",
        aliases=["ats"],
        help="源测试集 CSV 登记追加到目标测试集列表（改 algo_test_utils.py，缩写 ats）",
    )
    p_ats.add_argument(
        "--part-name",
        required=True,
        help="region：body / singlepinpad / singlepad / padgroup 等",
    )
    p_ats.add_argument(
        "--from",
        required=True,
        dest="source_suites",
        help="源测试集名，逗号或分号分隔多个，如 jira3632_xh_op,jira3859_xh_op",
    )
    p_ats.add_argument(
        "--to",
        required=True,
        dest="target_suite",
        help="目标测试集名，如 jiraissues",
    )
    p_ats.add_argument(
        "--algo-file",
        type=Path,
        default=None,
        help="algo_test_utils.py 路径（默认: 自动解析项目根下的 algo_test_utils.py）",
    )
    p_ats.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    p_ats.add_argument("--no-backup", action="store_true", help="写入前不生成 .bak")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI 入口：根据子命令调用对应函数。"""
    if argv is None:
        argv = sys.argv[1:]
    argv = _normalize_argv(argv)
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "rewrite-bash-dir":
        if args.rules_file:
            rules = _load_rules_json(args.rules_file)
        else:
            rules = json.loads(args.rules_json)
            for key, rule in rules.items():
                if "replace" in rule:
                    rule["replace"] = [(str(pair[0]), str(pair[1])) for pair in rule["replace"]]
        rewrite_bash_dir(
            args.bash_dir,
            rules,
            backup=args.backup and not args.no_backup,
            dry_run=args.dry_run,
        )
        return 0

    if args.command == "rename-bash-date":
        rename_bash_date(
            args.bash_dir,
            _parse_csv_list(args.folders),
            args.replace_s,
            args.new_s,
            dry_run=args.dry_run,
        )
        return 0

    if args.command == "print-model-version":
        print_model_version(args.version_dir)
        return 0

    if args.command == "append-test-suite":
        append_test_suite(
            args.part_name,
            args.source_suites,
            args.target_suite,
            algo_test_utils_path=args.algo_file,
            dry_run=args.dry_run,
            backup=not args.no_backup,
        )
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
