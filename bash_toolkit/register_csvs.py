#!/usr/bin/env python3
"""
按目录扫描 .csv（及 train_data 的 .tar），将登记写入 train_data.py / special_supply_data.py /
algo_test_utils.py（插入列表或 dict 顶部）。只扫描目录下一层；须 ``--desp`` 或 ``--desp-file``（UTF-8）。

通用
  --part-name          文件名子串（区分大小写，必含）
  --file-name-keyword  可选；逗号或分号分隔多关键字时为 OR（文件名须至少含其中一项）
  --csv-root           默认 /home/sailyond/xianjianming/data/defect_processed_data
                       ``--train-csvs`` 等写相对名 ``clean_train`` → ``<csv-root>/clean_train``；
                       绝对路径不受 csv-root 影响

--target train_data  → 改 train_data.py；可选 openpai_config/<part>/train.yaml（body/padgroup/
                       singlepad/singlepinpad；colorband 无 yaml）
  非 padgroup    --train-csvs / --test-csvs（至少其一）；train/test 都传时一侧无匹配只跳过该侧
  padgroup       --rgb-train-csvs / --rgb-test-csvs / --rgb-mask-csvs / --white-mask-csvs（至少其一）
  --tar-folder   本地目录扫 .tar 登记进 yaml；yaml 内路径固定 pvc_data/<文件名>，不写本地路径

--target special_supply_data  → 改 special_supply_data.py；须 --supply-key
  --train-csvs / --test-csvs 至少其一；supply 已存在则顶插 train/val 文件名，否则新建整块

--target algo_test_utils  → 改 algo_test_utils.py；须 --data-folder
  --part-name 为 body/singlepad/singlepinpad/padgroup；写 algo_test_csvs_recent 与 get_test_all_csvs
  测试集名：``--algo-valdataset`` 或 ``--algo-entry-keys`` 逗号第一项

示例:
  # train_data + 默认 csv-root 子目录名
  bash_register_csv train --project-root /path/to/your_project \\
    --part-name singlepinpad --train-csvs clean_train --test-csvs clean_test \\
    --file-name-keyword jira3859_xnlj --tar-folder /home/sailyond/xianjianming/data/defect_processed_data --desp "# jira3859" --dry-run

  # train_data：padgroup + tar
  python3 scripts/register_csvs_in_config.py --target train_data --part-name padgroup \\
    --rgb-train-csvs tg_train --rgb-test-csvs tg_test --file-name-keyword DA3821 \\
    --tar-folder /home/sailyond/xianjianming/data/defect_processed_data --desp "# pad tg"

  # special_supply
  python3 scripts/register_csvs_in_config.py --target special_supply_data \\
    --part-name singlepad --supply-key jira3803_3542_tg \\
    --train-csvs tg_train --test-csvs tg_test --file-name-keyword jira3803,jira3542 --desp "# tg"

  # algo
  python3 scripts/register_csvs_in_config.py --target algo_test_utils \\
    --part-name singlepinpad --data-folder clean_test --file-name-keyword DA3821 \\
    --desp "# 测" --algo-entry-keys k1 --dry-run

推荐：安装 ``bash_register_csv`` 后用 JSONC 任务文件，避免每次敲一长串参数::

  source scripts/install_cli.sh
  bash_register_csv -j my_jobs/jira3859_algo.jsonc --dry-run
  bash_register_csv algo -j my_jobs/jira3859_algo.jsonc

子命令（可省略，任务文件里写 ``target`` 即可）: ``train``/``td``、``supply``/``ss``、``algo``/``at``、``purge``/``del``（删磁盘上的 .csv/.tar）。
``-j`` 指向 JSONC；模板见库目录 ``bash_register_csv_jobs/``。仍支持旧写法 ``--target train_data ...``。
目标项目根目录：``--project-root`` 或环境变量 ``BASH_TOOLKIT_PROJECT_ROOT``（默认从 cwd 向上查找含 train_data.py 的目录）。

purge 示例（递归 ``--purge-root`` 下所有子目录）::

  # 按关键字删（文件名须至少含一项）
  bash_register_csv purge --purge-root /home/sailyond/xianjianming/data/defect_processed_data \\
    --file-name-keyword jira_3977 --dry-run

  # 删该目录下全部 .csv / .tar（无需 --file-name-keyword）
  bash_register_csv purge --purge-root /path/to/some_folder --all-csv-tar --dry-run
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, List, Sequence, Tuple

TRAIN_DATA_REGIONS = ("singlepinpad", "padgroup", "singlepad", "body", "colorband")
SPECIAL_TOP_KEYS = ("body", "singlepad", "singlepinpad", "padgroup")
OPENPAI_TRAIN_YAML_PARTS = ("body", "padgroup", "singlepad", "singlepinpad")
# train.yaml 中 skip-old-files 的 tar 路径须与现网 pvc 一致（不用 --tar-folder 的本地绝对路径）
OPENPAI_PVC_TAR_DIR = "/mnt/seaweedfs-ssd/xianjianming/pvc_data"
# 各 --*-csvs / --data-folder 的默认根目录；可传绝对路径，或相对名如 clean_train（拼到 --csv-root 下）
DEFAULT_CSV_ROOT = Path("/home/sailyond/xianjianming/data/defect_processed_data")
from bash_toolkit.project import package_root, resolve_project_root

_PACKAGE_ROOT = package_root()
# 子命令缩写（train / supply / algo）
COMMAND_ALIASES = {
    "td": "train",
    "train_data": "train",
    "ss": "supply",
    "special_supply_data": "supply",
    "at": "algo",
    "algo_test_utils": "algo",
    "del": "purge",
    "delete_files": "purge",
}
COMMAND_TO_TARGET = {
    "train": "train_data",
    "supply": "special_supply_data",
    "algo": "algo_test_utils",
    "purge": "purge_data_files",
}
_PATH_JOB_KEYS = frozenset(
    {
        "project_root",
        "csv_root",
        "purge_root",
        "train_csvs",
        "test_csvs",
        "rgb_train_csvs",
        "rgb_test_csvs",
        "rgb_mask_csvs",
        "white_mask_csvs",
        "data_folder",
        "tar_folder",
        "desp_file",
        "config_file",
        "openpai_train_yaml",
    }
)

TRAIN_VAR = "aug_train_pair_data_filenames"
VAL_VAR = "aug_val_pair_data_filenames"

PLUS_TRAIN_RE = re.compile(rf"^\s*{re.escape(TRAIN_VAR)}\s*\+=\s*\[\s*$")

# train_data.py 列表项：os.path.join(annotation_folder, 'x.csv') / os.path.join(annotation_folder,'x') / f'x' 等
TRAIN_DATA_ANNOTATION_CSV_RE = re.compile(
    r"os\.path\.join\s*\(\s*annotation_folder\s*,\s*(?:f\s*)?['\"](?P<fn>[^'\"]+)['\"]\s*\)"
)


def region_branch_header(region: str) -> str:
    if region == "singlepinpad":
        return "    if region == 'singlepinpad':"
    return f"    elif region == '{region}':"


def find_region_block(lines: list[str], region: str) -> tuple[int, int]:
    header = region_branch_header(region)
    start = None
    for i, ln in enumerate(lines):
        if ln.rstrip("\n") == header:
            start = i
            break
    if start is None:
        raise SystemExit(f"未在 train_data.py 中找到分支: {header!r}")
    nxt = re.compile(r"^    (if|elif) region == ")
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if nxt.match(lines[j]):
            end = j
            break
    return start, end


def find_first_list_assignment(block: list[str], var_name: str) -> int | None:
    pat = re.compile(rf"^(\s*){re.escape(var_name)}\s*=\s*\[\s*$")
    for k, ln in enumerate(block):
        if pat.match(ln.rstrip("\n")):
            return k
    return None


def content_indents(block: list[str], assign_idx: int) -> tuple[str, str]:
    comment_indent: str | None = None
    path_indent: str | None = None
    for ln in block[assign_idx + 1 :]:
        if comment_indent is None and ln.lstrip().startswith("#"):
            m = re.match(r"^(\s*)#", ln)
            if m:
                comment_indent = m.group(1)
        if path_indent is None and "os.path.join" in ln:
            m = re.match(r"^(\s*)os\.path\.join", ln)
            if m:
                path_indent = m.group(1)
        if comment_indent and path_indent:
            break
    assign_m = re.match(r"^(\s*)", block[assign_idx])
    base = assign_m.group(1) if assign_m else ""
    if not path_indent:
        path_indent = (comment_indent or base) + "    "
    if not comment_indent:
        comment_indent = path_indent
    return comment_indent, path_indent


def content_indents_after_line(lines: list[str], bracket_line_idx: int) -> tuple[str, str]:
    sub = [lines[bracket_line_idx]] + lines[bracket_line_idx + 1 : bracket_line_idx + 80]
    return content_indents(sub, 0)


def resolve_csv_dir(raw: Path | None, csv_root: Path, option_label: str) -> Path | None:
    """将 CSV 目录参数解析为绝对路径：绝对路径原样；否则 ``csv_root / 相对名``（不使用当前工作目录）。"""
    if raw is None:
        return None
    p = Path(raw)
    if p.is_absolute():
        resolved = p.resolve()
        if not resolved.is_dir():
            raise SystemExit(f"{option_label}: 不是目录: {resolved}")
        return resolved
    resolved = (csv_root.resolve() / p).resolve()
    if not resolved.is_dir():
        raise SystemExit(f"{option_label}: 找不到目录: {resolved}")
    return resolved


def apply_csv_dir_roots(args: argparse.Namespace, csv_root: Path) -> None:
    """解析所有 CSV 相关目录参数（train/test/rgb/data-folder）。"""
    root = csv_root.resolve()
    mapping = (
        ("train_csvs", "--train-csvs"),
        ("test_csvs", "--test-csvs"),
        ("rgb_train_csvs", "--rgb-train-csvs"),
        ("rgb_test_csvs", "--rgb-test-csvs"),
        ("rgb_mask_csvs", "--rgb-mask-csvs"),
        ("white_mask_csvs", "--white-mask-csvs"),
        ("data_folder", "--data-folder"),
    )
    used = False
    for attr, label in mapping:
        val = getattr(args, attr, None)
        if val is None:
            continue
        used = True
        setattr(args, attr, resolve_csv_dir(val, root, label))
    if used:
        print(f"提示: CSV 目录根路径 --csv-root={root}", file=sys.stderr)


def normalize_comment(desp: str) -> str:
    t = desp.strip()
    if not t:
        return "#"
    if not t.lstrip().startswith("#"):
        t = "# " + t
    return t


def _utf8_safe_text(text: str) -> str:
    """Remove lone surrogates so pathlib write_text(encoding=utf-8) cannot fail."""
    return text.encode("utf-8", errors="surrogatepass").decode("utf-8", errors="replace")


def _validate_write_payload(
    path: Path,
    original_text: str,
    new_text: str,
    *,
    allow_shrink: bool,
) -> None:
    if not new_text:
        raise SystemExit(f"拒绝写回 {path}: 生成内容为空，原文件未改动")
    if not allow_shrink and len(new_text) < len(original_text):
        raise SystemExit(
            f"拒绝写回 {path}: 生成内容 ({len(new_text)} 字节) 比原文件 "
            f"({len(original_text)} 字节) 更短，疑似处理异常，原文件未改动"
        )


def _atomic_write_text(path: Path, text: str) -> None:
    """Write via temp file + replace so a failed encode never truncates the target."""
    safe = _utf8_safe_text(text)
    if not safe.strip():
        raise SystemExit(f"拒绝写回 {path}: 生成内容为空，原文件未改动")
    tmp = path.with_suffix(path.suffix + ".register_tmp")
    try:
        tmp.write_text(safe, encoding="utf-8")
        tmp.replace(path)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


# ``--file-name-keyword`` 逗号/分号分隔为多个子串（OR）；JSONC 里也可写数组
FileNameKeywords = Tuple[str, ...]


def parse_file_name_keywords(raw: str | None) -> FileNameKeywords | None:
    """将 ``--file-name-keyword`` 解析为去重后的关键字元组；无有效项则为 ``None``。

    支持 ``jira_3977,jira_3978`` 或 ``jira_3977;jira_3978``（文件名须**至少**含其中一项）。
    """
    if raw is None:
        return None
    text = str(raw).replace(";", ",")
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not parts:
        return None
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return tuple(out)


def scan_filter_desc(part_substr: str, extra_keywords: FileNameKeywords | None) -> str:
    """用于报错：描述「文件名须包含 …」。"""
    if not extra_keywords:
        return f"{part_substr!r}"
    if len(extra_keywords) == 1:
        return f"{part_substr!r} 与 {extra_keywords[0]!r}"
    inner = "、".join(repr(k) for k in extra_keywords)
    return f"{part_substr!r} 且（文件名须含以下至少一项：{inner}）"


def file_name_matches_scan(name: str, part_substr: str, extra_keywords: FileNameKeywords | None) -> bool:
    if part_substr not in name:
        return False
    if not extra_keywords:
        return True
    return any(k in name for k in extra_keywords)


def file_name_matches_keywords(name: str, keywords: FileNameKeywords) -> bool:
    """文件名须至少包含 ``keywords`` 中一项（OR）。"""
    return any(k in name for k in keywords)


def find_csv_tar_files_recursive(
    root: Path, keywords: FileNameKeywords | None = None
) -> tuple[list[Path], list[Path]]:
    """递归扫描 ``root`` 下所有 ``.csv`` / ``.tar``；``keywords`` 为 ``None`` 时不按文件名过滤。"""
    if not root.is_dir():
        raise SystemExit(f"不是目录: {root}")
    csvs: list[Path] = []
    tars: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if keywords is not None and not file_name_matches_keywords(p.name, keywords):
            continue
        suf = p.suffix.lower()
        if suf == ".csv":
            csvs.append(p)
        elif suf == ".tar":
            tars.append(p)
    return sorted(csvs), sorted(tars)


def purge_data_files_on_disk(
    root: Path,
    keywords: FileNameKeywords | None,
    *,
    dry_run: bool,
) -> tuple[list[Path], list[Path]]:
    """删除 ``root`` 下（含子目录）的 .csv / .tar。``keywords`` 为 ``None`` 时删全部。返回已删或拟删的 (csv, tar) 列表。"""
    csvs, tars = find_csv_tar_files_recursive(root, keywords)
    targets = csvs + tars
    if not targets:
        if keywords is None:
            raise SystemExit(f"{root} 下（含子目录）没有 .csv 或 .tar 文件")
        kw_desc = "、".join(repr(k) for k in keywords)
        raise SystemExit(
            f"{root} 下（含子目录）没有文件名同时满足「至少含以下之一：{kw_desc}」的 .csv 或 .tar"
        )
    verb = "将删除" if dry_run else "已删除"
    print(f"--- {root} 下匹配文件 {verb}（共 {len(targets)} 个）---")
    for p in targets:
        tag = "csv" if p.suffix.lower() == ".csv" else "tar"
        print(f"  [{tag}] {p}")
        if not dry_run:
            p.unlink()
    print("--- 结束 ---")
    if dry_run:
        print("--dry-run：未删除任何文件")
    else:
        print(f"共删除 {len(csvs)} 个 .csv、{len(tars)} 个 .tar")
    return csvs, tars


def list_csvs_dir(
    folder: Path, part_substr: str, extra_name_keywords: FileNameKeywords | None = None
) -> list[Path]:
    """目录下一层 .csv；文件名须含 ``part_substr``；若 ``extra_name_keywords`` 非空则还须至少含其中一条子串（OR）。"""
    if not folder.is_dir():
        raise SystemExit(f"不是目录: {folder}")
    out: list[Path] = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.suffix.lower() != ".csv":
            continue
        if not file_name_matches_scan(p.name, part_substr, extra_name_keywords):
            continue
        out.append(p)
    return out


def list_csvs_dir_lenient(
    folder: Path,
    part_substr: str,
    extra_name_keywords: FileNameKeywords | None,
    option_label: str,
) -> list[Path]:
    """同 ``list_csvs_dir``；无匹配时 stderr 提示并返回空列表（不退出），便于 train/test 一侧为空时仍登记另一侧。"""
    matched = list_csvs_dir(folder.resolve(), part_substr, extra_name_keywords)
    if not matched:
        fdesc = scan_filter_desc(part_substr, extra_name_keywords)
        print(
            f"提示: {option_label} {folder} 下没有文件名同时包含 {fdesc} 的 .csv，跳过该目录。",
            file=sys.stderr,
        )
    return matched


def csv_already_in_annotation_folder_joins(text: str, csv_name: str) -> bool:
    """是否已有指向该文件名的 annotation_folder join（避免重复插入）。整行注释不计入。"""
    for ln in text.splitlines():
        if ln.lstrip().startswith("#"):
            continue
        for m in TRAIN_DATA_ANNOTATION_CSV_RE.finditer(ln):
            if m.group("fn") == csv_name:
                return True
    return False


def join_line_train_data(csv_path: Path, indent: str) -> str:
    return f"{indent}os.path.join(annotation_folder, {csv_path.name!r}),\n"


def is_payload_line(ln: str) -> bool:
    s = ln.strip()
    return bool(s) and not s.startswith("#")


def preview_has_payload(preview: list[str]) -> bool:
    return bool(preview) and any(is_payload_line(ln) for ln in preview)


def insert_train_joins_after_line(
    lines: list[str],
    text: str,
    bracket_line_idx: int,
    matched: list[Path],
    desp: str,
) -> tuple[list[str], list[str], list[str]]:
    """在 bracket_line_idx 这一行（… = [ 或 … += [）之后插入注释 + os.path.join 行。"""
    cmt_i, path_i = content_indents_after_line(lines, bracket_line_idx)
    new_lines: list[str] = [f"{cmt_i}{normalize_comment(desp)}\n"]
    skipped: list[str] = []
    for csv_path in matched:
        if csv_already_in_annotation_folder_joins(text, csv_path.name):
            skipped.append(str(csv_path))
            continue
        new_lines.append(join_line_train_data(csv_path, path_i))
    insert_at = bracket_line_idx + 1
    out = lines[:insert_at] + new_lines + lines[insert_at:]
    return out, skipped, new_lines


def apply_train_data_train_and_test(
    lines: list[str],
    text: str,
    region: str,
    train_folder: Path | None,
    test_folder: Path | None,
    part_keyword: str,
    file_name_keyword: FileNameKeywords | None,
    desp: str,
) -> tuple[list[str], list[str], list[str]]:
    out_lines = lines
    text_accum = text
    preview_all: list[str] = []
    skipped_all: list[str] = []
    matched_train: list[Path] = []
    matched_val: list[Path] = []
    if train_folder is not None:
        matched_train = list_csvs_dir_lenient(
            train_folder, part_keyword, file_name_keyword, "--train-csvs"
        )
    if test_folder is not None:
        matched_val = list_csvs_dir_lenient(
            test_folder, part_keyword, file_name_keyword, "--test-csvs"
        )
    if not matched_train and not matched_val:
        fdesc = scan_filter_desc(part_keyword, file_name_keyword)
        raise SystemExit(
            f"所指定目录下均无文件名同时包含 {fdesc} 的 .csv（train/test 均未匹配）"
        )

    if matched_train:
        start, end = find_region_block(out_lines, region)
        block = out_lines[start:end]
        ai = find_first_list_assignment(block, TRAIN_VAR)
        if ai is None:
            raise SystemExit(f"在 region={region!r} 分支内未找到 {TRAIN_VAR} = [")
        out_lines, sk, prv = insert_train_joins_after_line(
            out_lines, text_accum, start + ai, matched_train, desp
        )
        preview_all.extend(prv)
        skipped_all.extend(sk)
        text_accum = "".join(out_lines)

    if matched_val:
        start, end = find_region_block(out_lines, region)
        block = out_lines[start:end]
        ai = find_first_list_assignment(block, VAL_VAR)
        if ai is None:
            raise SystemExit(f"在 region={region!r} 分支内未找到 {VAL_VAR} = [")
        out_lines, sk, prv = insert_train_joins_after_line(
            out_lines, text_accum, start + ai, matched_val, desp
        )
        preview_all.extend(prv)
        skipped_all.extend(sk)

    return out_lines, skipped_all, preview_all


def _first_join_after(lines: list[str], j: int, end: int) -> str:
    for k in range(j + 1, min(j + 25, end)):
        if "os.path.join" in lines[k]:
            return lines[k]
    return ""


def find_padgroup_masked_train_plus_lines(lines: list[str]) -> tuple[int | None, int | None]:
    """rgb_mask / white_mask 两个 aug_train … += [ 所在行号（含 rgb_mask 块、white_mask 块）。"""
    start, end = find_region_block(lines, "padgroup")
    rgb_line: int | None = None
    white_line: int | None = None
    i = start
    while i < end:
        if "if 'masked' in version_name:" in lines[i]:
            for j in range(i + 1, min(i + 35, end)):
                if PLUS_TRAIN_RE.match(lines[j].rstrip("\n")):
                    fc = _first_join_after(lines, j, end)
                    if "white_mask" in fc:
                        if white_line is None:
                            white_line = j
                    elif "rgb_mask" in fc:
                        if rgb_line is None:
                            rgb_line = j
                    break
        i += 1
    return rgb_line, white_line


def apply_train_data_padgroup(
    lines: list[str],
    text: str,
    part_keyword: str,
    rgb_train: Path | None,
    rgb_test: Path | None,
    rgb_mask: Path | None,
    white_mask: Path | None,
    file_name_keyword: FileNameKeywords | None,
    desp: str,
) -> tuple[list[str], list[str], list[str]]:
    """padgroup：各 rgb/white_mask 目录经 ``list_csvs_dir``（须含 ``part_keyword``；若 ``file_name_keyword`` 非空则文件名还须至少命中其中一条子串，OR）后插入 ``train_data.py``。"""
    start, end = find_region_block(lines, "padgroup")
    block = lines[start:end]
    train_main = find_first_list_assignment(block, TRAIN_VAR)
    val_main = find_first_list_assignment(block, VAL_VAR)
    if train_main is None or val_main is None:
        raise SystemExit("padgroup 分支内未找到主 aug_train / aug_val 的 = [ 定义")
    rgb_mask_line, white_mask_line = find_padgroup_masked_train_plus_lines(lines)
    fdesc = scan_filter_desc(part_keyword, file_name_keyword)

    jobs: list[tuple[int, str, list[Path], str]] = []
    if white_mask is not None:
        m = list_csvs_dir_lenient(white_mask, part_keyword, file_name_keyword, "--white-mask-csvs")
        if m:
            if white_mask_line is None:
                raise SystemExit("未找到 padgroup 下 if 'masked' … 中 white_mask 的 aug_train_pair_data_filenames += [ 锚点")
            jobs.append((white_mask_line, "white_mask", m, f"{desp} (padgroup white_mask train +=)"))
    if rgb_mask is not None:
        m = list_csvs_dir_lenient(rgb_mask, part_keyword, file_name_keyword, "--rgb-mask-csvs")
        if m:
            if rgb_mask_line is None:
                raise SystemExit("未找到 padgroup 下 if 'masked' … 中 rgb_mask 的 aug_train_pair_data_filenames += [ 锚点")
            jobs.append((rgb_mask_line, "rgb_mask", m, f"{desp} (padgroup rgb_mask train +=)"))
    if rgb_test is not None:
        m = list_csvs_dir_lenient(rgb_test, part_keyword, file_name_keyword, "--rgb-test-csvs")
        if m:
            jobs.append((start + val_main, "rgb_test", m, f"{desp} (padgroup aug_val)"))
    if rgb_train is not None:
        m = list_csvs_dir_lenient(rgb_train, part_keyword, file_name_keyword, "--rgb-train-csvs")
        if m:
            jobs.append((start + train_main, "rgb_train", m, f"{desp} (padgroup aug_train)"))

    if not jobs:
        raise SystemExit(
            f"padgroup 所指定目录下均无文件名同时包含 {fdesc} 的 .csv（请检查 --rgb-* / --white-mask-csvs 与筛选条件）"
        )

    jobs.sort(key=lambda x: -x[0])
    out_lines = lines
    text_accum = text
    skipped_all: list[str] = []
    previews: dict[str, list[str]] = {}

    for line_idx, tag, matched, desp_note in jobs:
        out_lines, sk, prv = insert_train_joins_after_line(
            out_lines, text_accum, line_idx, matched, desp_note
        )
        previews[tag] = prv
        skipped_all.extend(sk)
        text_accum = "".join(out_lines)

    preview_all: list[str] = []
    for tag in ("rgb_train", "rgb_test", "rgb_mask", "white_mask"):
        if tag in previews:
            preview_all.extend(previews[tag])

    return out_lines, skipped_all, preview_all


def special_toplevel_blocks(lines: list[str]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for i, ln in enumerate(lines):
        m = re.match(r"^    '(?P<k>[a-z_]+)':\s*\{", ln)
        if m:
            out.append((i, m.group("k")))
    return out


def find_special_part_range(lines: list[str], part_name: str) -> tuple[int, int]:
    blocks = special_toplevel_blocks(lines)
    idx = next((i for i, (_, k) in enumerate(blocks) if k == part_name), None)
    if idx is None:
        raise SystemExit(f"special_supply_data.py 中未找到顶层 '{part_name}':{{")
    start_line = blocks[idx][0]
    end_line = blocks[idx + 1][0] if idx + 1 < len(blocks) else len(lines)
    return start_line, end_line


def find_supply_block_start(lines: list[str], a: int, b: int, supply_key: str) -> int | None:
    """``'supply_key': {`` 所在行号；不存在则返回 None。"""
    esc = re.escape(supply_key)
    pat = re.compile(rf"^\s*'{esc}'\s*:\s*\{{")
    for i in range(a, b):
        if pat.match(lines[i].rstrip("\n")):
            return i
    return None


def find_supply_block_end_line(lines: list[str], block_start: int, part_end: int) -> int:
    """从 ``'supply_key': {`` 行起用大括号深度配对，返回该 supply 块结束行（含 ``}},`` 或 ``},`` 的那一行）。"""
    depth = 0
    opened = False
    for i in range(block_start, min(block_start + 1200, part_end)):
        for ch in lines[i]:
            if ch == "{":
                depth += 1
                opened = True
            elif ch == "}" and opened:
                depth -= 1
                if depth == 0:
                    return i
    raise SystemExit(
        f"自第 {block_start + 1} 行起未配对到 supply 字典结束 `}}`（块过大或格式异常）"
    )


def special_supply_key_chunk(lines: list[str], part_name: str, supply_key: str) -> str:
    """当前 ``supply_key`` 对应字典在文件中的文本（仅用于该 key 内去重）。"""
    a, b = find_special_part_range(lines, part_name)
    bs = find_supply_block_start(lines, a, b, supply_key)
    if bs is None:
        return ""
    be = find_supply_block_end_line(lines, bs, b)
    return "".join(lines[bs : be + 1])


def find_supply_train_open_idx(lines: list[str], a: int, b: int, supply_key: str, part_label: str) -> int:
    """``'train': [`` 所在行（紧凑 ``'key': {'train': [`` 时为该行；多行块则为 ``'train': [`` 行）。"""
    bs = find_supply_block_start(lines, a, b, supply_key)
    if bs is None:
        raise SystemExit(
            f"在 '{part_label}' 段内未找到 \"'{supply_key}': {{\"（检查 --supply-key，或省略已有 key 以自动新建）"
        )
    ln0 = lines[bs].rstrip("\n")
    if re.search(r"\{\s*'train'\s*:\s*\[\s*$", ln0):
        return bs
    for j in range(bs + 1, min(bs + 60, b)):
        if re.match(r"^\s*'train'\s*:\s*\[\s*$", lines[j].rstrip("\n")):
            return j
    raise SystemExit(
        f"在 '{part_label}' 段内找到 \"'{supply_key}': {{\" 但未发现 'train': [（格式异常？）"
    )


def find_supply_val_open(lines: list[str], train_header_idx: int) -> int:
    depth = 0
    for k in range(train_header_idx, min(train_header_idx + 400, len(lines))):
        for ch in lines[k]:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    for j in range(k + 1, min(k + 80, len(lines))):
                        if re.search(r"'val'\s*:\s*\[", lines[j]):
                            return j
                    raise SystemExit("找到 train 列表结束但未发现紧随的 'val': [")
    raise SystemExit("未找到 train 列表结束位置（括号不匹配或块过大）")


def string_list_indents(lines: list[str], list_open_idx: int) -> tuple[str, str]:
    cmt: str | None = None
    sst: str | None = None
    for ln in lines[list_open_idx + 1 : list_open_idx + 80]:
        if not ln.strip():
            continue
        if ln.lstrip().startswith("#"):
            if cmt is None:
                m = re.match(r"^(\s*)#", ln)
                if m:
                    cmt = m.group(1)
            continue
        m = re.match(r"^(\s*)['\"]", ln)
        if m and sst is None:
            sst = m.group(1)
            break
    base_m = re.match(r"^(\s*)", lines[list_open_idx])
    base = base_m.group(1) if base_m else ""
    if not sst:
        sst = base + " " * 32
    if not cmt:
        cmt = sst
    return cmt, sst


def format_new_special_supply_block(
    supply_key: str,
    train_names: list[str],
    val_names: list[str],
    desp: str,
) -> list[str]:
    """新建 ``'supply_key': {'train': [...], 'val': [...]},`` 块（与 body/singlepinpad 紧凑写法一致）。"""
    ik = "            "
    t36 = "                                    "
    t29 = "                             "
    v19 = "                   "
    v28 = "                            "
    cmt = normalize_comment(desp)
    out: list[str] = [
        f"{ik}{cmt}\n",
        f"{ik}'{supply_key}': {{'train': [\n",
    ]
    for fn in train_names:
        out.append(f"{t36}{fn!r},\n")
    out.append(f"{t29}],\n")
    out.append(f"{v19}'val': [\n")
    for fn in val_names:
        out.append(f"{v28}{fn!r},\n")
    out.append(f"{v28}]\n")
    out.append("                           },\n\n")
    return out


def apply_special_supply_split(
    lines: list[str],
    part_name: str,
    supply_key: str,
    split: str,
    matched: list[Path],
    desp: str,
) -> tuple[list[str], list[str], list[str]]:
    """向 supply_key 块内 ``'train'`` 或 ``'val'`` 字符串列表顶部插入 ``repr(文件名)`` 行。split 为 ``'train'`` 或 ``'val'``。"""
    if split not in ("train", "val"):
        raise ValueError(split)
    a, b = find_special_part_range(lines, part_name)
    train_hdr = find_supply_train_open_idx(lines, a, b, supply_key, part_name)
    open_idx = train_hdr if split == "train" else find_supply_val_open(lines, train_hdr)
    chunk = special_supply_key_chunk(lines, part_name, supply_key)
    cmt_i, str_i = string_list_indents(lines, open_idx)
    new_lines: list[str] = [f"{cmt_i}{normalize_comment(desp)}\n"]
    skipped: list[str] = []
    for csv_path in matched:
        bn = csv_path.name
        if f"{bn!r}," in chunk or f"'{bn}'," in chunk:
            skipped.append(str(csv_path))
            continue
        new_lines.append(f"{str_i}{bn!r},\n")
    insert_at = open_idx + 1
    out = lines[:insert_at] + new_lines + lines[insert_at:]
    return out, skipped, new_lines


def apply_special_supply(
    lines: list[str],
    part_name: str,
    supply_key: str,
    train_folder: Path | None,
    test_folder: Path | None,
    part_keyword: str,
    file_name_keyword: FileNameKeywords | None,
    desp: str,
) -> tuple[list[str], list[str], list[str]]:
    """若 ``--supply-key`` 已存在则向 train/val 列表顶插入；否则在 ``'part': {`` 后新建整块。
    已有块时先写 val 再写 train，避免行号错位。``--train-csvs`` / ``--test-csvs`` 均经 ``list_csvs_dir``（``part_keyword`` + 可选逗号多关键字 OR）。"""
    matched_train: list[Path] = []
    matched_val: list[Path] = []
    if train_folder is not None:
        matched_train = list_csvs_dir_lenient(
            train_folder, part_keyword, file_name_keyword, "--train-csvs"
        )
    if test_folder is not None:
        matched_val = list_csvs_dir_lenient(
            test_folder, part_keyword, file_name_keyword, "--test-csvs"
        )
    if not matched_train and not matched_val:
        fdesc = scan_filter_desc(part_keyword, file_name_keyword)
        raise SystemExit(
            f"所指定目录下均无文件名同时包含 {fdesc} 的 .csv（train/val 均未匹配）"
        )

    out_lines = lines
    preview_all: list[str] = []
    skipped_all: list[str] = []

    a, b = find_special_part_range(out_lines, part_name)

    if find_supply_block_start(out_lines, a, b, supply_key) is not None:
        if matched_val:
            out_lines, sk, pr = apply_special_supply_split(
                out_lines, part_name, supply_key, "val", matched_val, desp
            )
            preview_all.extend(pr)
            skipped_all.extend(sk)
        if matched_train:
            out_lines, sk, pr = apply_special_supply_split(
                out_lines, part_name, supply_key, "train", matched_train, desp
            )
            preview_all.extend(pr)
            skipped_all.extend(sk)
        return out_lines, skipped_all, preview_all

    def unique_filenames(paths: list[Path]) -> tuple[list[str], list[str]]:
        seen: set[str] = set()
        names: list[str] = []
        skipped: list[str] = []
        for p in paths:
            if p.name in seen:
                skipped.append(str(p))
                continue
            seen.add(p.name)
            names.append(p.name)
        return names, skipped

    train_names, sk_tr = unique_filenames(matched_train)
    val_names, sk_va = unique_filenames(matched_val)
    skipped_all.extend(sk_tr)
    skipped_all.extend(sk_va)
    if not train_names and not val_names:
        raise SystemExit(
            "新建 supply 块时没有可写入的 csv（目录无匹配，或同一目录内文件名重复后无剩余）"
        )
    new_block = format_new_special_supply_block(supply_key, train_names, val_names, desp)
    insert_at = a + 1
    out_lines = out_lines[:insert_at] + new_block + out_lines[insert_at:]
    preview_all.extend(new_block)
    return out_lines, skipped_all, preview_all


def auto_algo_key(csv_path: Path, used: set[str]) -> str:
    stem = re.sub(r"[^0-9a-zA-Z_]+", "_", csv_path.stem).strip("_")
    if not stem:
        stem = "csv"
    stem = stem[:55]
    k = f"csv_{stem}"
    base = k
    n = 2
    while k in used:
        k = f"{base}_{n}"
        n += 1
    used.add(k)
    return k


def find_algo_test_csvs_recent_start_line(lines: list[str]) -> int | None:
    """返回 ``algo_test_csvs_recent`` 赋值行起、首次出现字典开括号 ``{`` 的行号（``{`` 可在下面几行）。"""
    for i, ln in enumerate(lines):
        if "algo_test_csvs_recent" not in ln or "=" not in ln:
            continue
        ha, eq = ln.find("#"), ln.find("=")
        if ha != -1 and ha < eq:
            continue
        if "{" in ln:
            return i
        for j in range(i + 1, min(i + 12, len(lines))):
            if "{" in lines[j]:
                return j
    return None


def find_dict_close_line_from_open(lines: list[str], open_line_idx: int) -> int:
    """从含 ``{`` 的起始行做大括号深度配对，返回使深度回到 0 的那一行索引。"""
    depth = 0
    started = False
    for i in range(open_line_idx, min(open_line_idx + 4000, len(lines))):
        for ch in lines[i]:
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}" and started:
                depth -= 1
                if depth == 0:
                    return i
    raise SystemExit("无法配对 algo_test_csvs_recent 的结束大括号（块过大或格式异常）")


def find_algo_region_open_in_range(
    lines: list[str], part_name: str, range_start: int, range_end: int
) -> int | None:
    for i in range(range_start, min(range_end + 1, len(lines))):
        if re.match(rf"^\s*'{re.escape(part_name)}'\s*:\s*\{{", lines[i]):
            return i
    return None


def find_first_algo_part_in_recent(lines: list[str], range_start: int, range_end: int) -> int:
    """用于推断缩进：``algo_test_csvs_recent`` 内第一个 ``'xxx': {`` 子块行号。"""
    pat = re.compile(r"^\s*'(?P<n>[a-zA-Z0-9_]+)'\s*:\s*\{")
    for i in range(range_start + 1, range_end):
        if pat.match(lines[i].rstrip("\n")):
            return i
    raise SystemExit(
        "algo_test_csvs_recent 内没有任何 ``'part': {`` 子块，无法推断缩进；请先手工添加一个 region 再运行"
    )


def line_indent_before_opening_quote(lines: list[str], line_idx: int) -> str:
    m = re.match(r"^(\s*)'", lines[line_idx])
    return m.group(1) if m else "               "


def ensure_comma_on_line_before_outer_close(lines: list[str], outer_close_idx: int) -> None:
    """在 ``algo_test_csvs_recent`` 最外层 ``}}`` 行之前，给上一段非空行的末尾 ``}}`` 补上逗号（便于追加新子 dict）。"""
    j = outer_close_idx - 1
    while j >= 0 and not lines[j].strip():
        j -= 1
    if j < 0:
        return
    raw = lines[j].rstrip("\n")
    if raw.rstrip().endswith(","):
        return
    if raw.rstrip().endswith("}"):
        rb = raw.rstrip()
        lines[j] = rb[:-1] + "}," + raw[len(rb) :] + "\n"


def expand_algo_entry_keys(entry_keys: list[str], matched: list[Path], used: set[str]) -> list[str]:
    """与 ``matched`` 对齐的 key 列表：长度一致则原样；仅 1 个 key 时生成 ``base, base2, base3, …``（数字接在命名后，并避开 ``used`` 与本次已分配 key）。"""
    n = len(matched)
    if n == 0:
        return []
    m = len(entry_keys)
    if m == n:
        return list(entry_keys)
    if m == 1 and n >= 1:
        base = entry_keys[0]
        if base in used:
            raise SystemExit(f"dict key 已存在: {base!r}")
        if n == 1:
            return [base]
        out: list[str] = [base]
        taken: set[str] = set(used) | set(out)
        for idx in range(2, n + 1):
            suffix = idx
            k = f"{base}{suffix}"
            while k in taken:
                suffix += 1
                k = f"{base}{suffix}"
            out.append(k)
            taken.add(k)
        return out
    raise SystemExit(
        f"--algo-entry-keys 可为 1 个（多 CSV 时自动变为 base、base2、…）或与 CSV 数量一致的逗号分隔列表；当前 {m} 个 key、{n} 个 CSV"
    )


def collect_keys_in_algo_recent(lines: list[str]) -> set[str]:
    keys: set[str] = set()
    for ln in lines:
        m = re.match(r"^\s*'([^']+)'\s*:\s*os\.path\.join", ln)
        if m:
            keys.add(m.group(1))
    return keys


def find_algo_part_dict_end_line(lines: list[str], part_open_idx: int) -> int:
    """``part_open_idx`` 为 ``'body': {{`` 所在行，返回与之配对、深度归零的 ``}}``/``,`` 行。"""
    depth = 0
    started = False
    for i in range(part_open_idx, min(part_open_idx + 3000, len(lines))):
        for ch in lines[i]:
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}" and started:
                depth -= 1
                if depth == 0:
                    return i
    raise SystemExit("无法配对 algo_test_csvs_recent 内某 part 子字典的结束大括号")


ALGO_JOIN_FILENAME_RE = re.compile(r"f['\"]([^'\"]+)['\"]")


def collect_filenames_algo_recent_part(
    lines: list[str], part_open_idx: int, part_close_idx: int
) -> set[str]:
    """同一 part 子 dict 内，``os.path.join(..., f'xxx.csv')`` 已登记的 ``f'…'`` 文件名集合。"""
    out: set[str] = set()
    for i in range(part_open_idx + 1, part_close_idx):
        if "os.path.join" not in lines[i]:
            continue
        m = ALGO_JOIN_FILENAME_RE.search(lines[i])
        if m:
            out.add(m.group(1))
    return out


def collect_filename_to_key_algo_recent_part(
    lines: list[str], part_open_idx: int, part_close_idx: int
) -> dict[str, str]:
    """``文件名`` -> dict key（与 ``collect_filenames_algo_recent_part`` 同一扫描范围）。"""
    out: dict[str, str] = {}
    key_ln = re.compile(r"^\s*'([^']+)'\s*:\s*os\.path\.join")
    for i in range(part_open_idx + 1, part_close_idx):
        km = key_ln.match(lines[i])
        if not km:
            continue
        k = km.group(1)
        fm = ALGO_JOIN_FILENAME_RE.search(lines[i])
        if fm:
            out[fm.group(1)] = k
    return out


RESERVED_ALGO_VALDATASET = frozenset({"test_csv"})


def find_get_test_all_csvs_def_line(lines: list[str]) -> int:
    for i, ln in enumerate(lines):
        if re.match(r"^def get_test_all_csvs\s*\(", ln):
            return i
    raise SystemExit("algo_test_utils.py 中未找到 get_test_all_csvs 定义")


def find_next_part_branch_or_func_return(lines: list[str], part_line_idx: int) -> int:
    """当前 ``part_name`` 分支之后：下一 ``elif/if part_name ==``，或函数体末尾 ``return val_image_pair_path_list``。"""
    part_pat = re.compile(r"^    (elif|if) part_name == ")
    ret_pat = re.compile(r"^    return val_image_pair_path_list\s*$")
    ret_idx: int | None = None
    lim = min(part_line_idx + 8000, len(lines))
    for i in range(part_line_idx + 1, lim):
        if part_pat.match(lines[i]):
            return i
        if ret_pat.match(lines[i].rstrip("\n")) and ret_idx is None:
            ret_idx = i
    if ret_idx is not None:
        return ret_idx
    raise SystemExit(
        "get_test_all_csvs 内从某 part 分支起未找到下一 part 分支或函数末尾 return（文件格式可能已变）"
    )


def find_part_branch_line_in_get_test(lines: list[str], part_name: str) -> int:
    gs = find_get_test_all_csvs_def_line(lines)
    esc = re.escape(part_name)
    pat = re.compile(rf"^    (elif|if) part_name == ['\"]{esc}['\"]\s*:\s*$")
    for i in range(gs + 1, min(gs + 8000, len(lines))):
        if pat.match(lines[i].rstrip("\n")):
            return i
    raise SystemExit(
        f"get_test_all_csvs 内未找到 part_name == {part_name!r} 的分支（须为以下之一: {', '.join(SPECIAL_TOP_KEYS)}）"
    )


def find_valdataset_branch_line(
    lines: list[str], part_start: int, part_end: int, suite: str
) -> int | None:
    pat = re.compile(
        rf"^\s+(?:if|elif)\s+valdataset\s*==\s*['\"]{re.escape(suite)}['\"]\s*:\s*$"
    )
    for i in range(part_start + 1, part_end):
        if pat.match(lines[i].rstrip("\n")):
            return i
    return None


def find_val_image_pair_list_span(
    lines: list[str], vd_line: int, part_end: int
) -> tuple[int, int, int] | None:
    """返回 ``(assign_line, close_line, close_bracket_col)``；``close_bracket_col`` 为闭 ``]`` 在该行内的列号。"""
    vd_raw = lines[vd_line].rstrip("\n")
    vd_indent = len(vd_raw) - len(vd_raw.lstrip(" "))
    assign: int | None = None
    open_col: int | None = None
    for i in range(vd_line + 1, part_end):
        raw = lines[i].rstrip("\n")
        if not raw.strip():
            continue
        ind = len(raw) - len(raw.lstrip(" "))
        if ind == vd_indent and re.match(r"^\s*(?:if|elif)\s+valdataset\s*==", raw):
            return None
        m = re.search(r"val_image_pair_path_list\s*=\s*\[", lines[i])
        if m:
            assign = i
            open_col = m.end() - 1
            break
    if assign is None or open_col is None:
        return None
    depth = 0
    started = False
    in_sq = False
    in_dq = False
    esc = False
    li, col = assign, open_col
    while li < part_end:
        line = lines[li]
        while col < len(line):
            ch = line[col]
            if esc:
                esc = False
                col += 1
                continue
            if in_sq:
                if ch == "\\":
                    esc = True
                elif ch == "'":
                    in_sq = False
                col += 1
                continue
            if in_dq:
                if ch == "\\":
                    esc = True
                elif ch == '"':
                    in_dq = False
                col += 1
                continue
            if ch == "'":
                in_sq = True
                col += 1
                continue
            if ch == '"':
                in_dq = True
                col += 1
                continue
            if ch == "[":
                depth += 1
                started = True
            elif ch == "]" and started:
                depth -= 1
                if depth == 0:
                    return assign, li, col
            col += 1
        col = 0
        li += 1
    return None


VAL_LIST_KEY_RE = re.compile(
    r"algo_test_csvs\s*\[\s*part_name\s*\]\s*\[\s*['\"]([^'\"]+)['\"]\s*\]"
)


def parse_val_list_algo_keys(lines: list[str], assign: int, close: int) -> set[str]:
    keys: set[str] = set()
    for i in range(assign, close + 1):
        for m in VAL_LIST_KEY_RE.finditer(lines[i]):
            keys.add(m.group(1))
    return keys


def ensure_trailing_comma_on_line_before_close(
    lines: list[str], assign_idx: int, close_idx: int
) -> None:
    if close_idx <= assign_idx:
        return
    j = close_idx - 1
    while j > assign_idx and not lines[j].strip():
        j -= 1
    if j <= assign_idx:
        return
    if lines[j].lstrip().startswith("#"):
        return
    raw = lines[j].rstrip("\n").rstrip()
    if raw.endswith(",") or raw.endswith("["):
        return
    if re.match(r"^\s*\]\s*,?\s*$", lines[j]):
        return
    lines[j] = lines[j].rstrip().rstrip("\n") + ",\n"


def ensure_comma_then_insert_before_list_close_same_line(
    lines: list[str], line_idx: int, close_col: int, to_add: list[str]
) -> list[str]:
    """在单行 ``... = [ ... ]`` 的闭 ``]`` 前插入 ``to_add`` 元素；返回插入文本片段（用于 preview）。"""
    line = lines[line_idx]
    before = line[:close_col]
    after = line[close_col:]
    b = before.rstrip()
    if not b.endswith(","):
        b = b + ", "
    ins = ", ".join(f"algo_test_csvs[part_name][{k!r}]" for k in to_add)
    new_line = b + ins + after
    lines[line_idx] = new_line
    return [f"{ins}\n"] if ins else []


def infer_val_list_item_indent(lines: list[str], assign: int, close: int) -> str:
    for i in range(assign + 1, close):
        s = lines[i]
        if not s.strip() or s.lstrip().startswith("#"):
            continue
        m = re.match(r"^(\s+)algo_test_csvs\s*\[\s*part_name\s*\]", s)
        if m:
            return m.group(1)
    m2 = re.match(r"^(\s*)val_image_pair_path_list", lines[assign])
    base = m2.group(1) if m2 else "            "
    return base + "    "


def resolve_algo_valdataset_suite_name(
    override: str | None,
    entry_keys_raw: list[str] | None,
    keys: list[str],
) -> str:
    """``valdataset`` 字符串：``--algo-valdataset`` > ``--algo-entry-keys`` 首项 > 自动生成 ``keys[0]``。"""
    ident = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")
    if override is not None and str(override).strip():
        s = str(override).strip()
        if not ident.match(s):
            raise SystemExit(
                "--algo-valdataset 须为合法 Python 标识符（字母、数字、下划线，首字符不能为数字）"
            )
        return s
    if entry_keys_raw:
        s0 = entry_keys_raw[0].strip()
        if s0:
            if not ident.match(s0):
                raise SystemExit(
                    f"--algo-entry-keys 的首项 {s0!r} 不是合法标识符，不能作为默认测试集名；请改 key 或显式传 --algo-valdataset"
                )
            return s0
    s = keys[0]
    if not ident.match(s):
        raise SystemExit(
            f"自动生成的测试集名 {s!r} 非法；请使用 --algo-entry-keys 或 --algo-valdataset 指定合法标识符"
        )
    return s


def build_algo_valdataset_branch_lines(keys: list[str], suite_name: str) -> list[str]:
    i8, i12, i16 = "        ", "            ", "                "
    out: list[str] = [
        f"{i8}elif valdataset == {suite_name!r}:\n",
        f"{i12}val_image_pair_path_list = [\n",
    ]
    for ek in keys:
        out.append(f"{i16}algo_test_csvs[part_name][{ek!r}],\n")
    out.append(f"{i12}]\n")
    out.append("\n")
    return out


def merge_algo_valdataset_branch(
    lines: list[str],
    part_name: str,
    suite_name: str,
    new_keys: list[str],
) -> tuple[list[str], list[str], list[str]]:
    """无 ``valdataset`` 分支则插入整块；已有则只向 ``val_image_pair_path_list`` 追加「本次新 key」且列表中尚未出现的 ``algo_test_csvs[part_name][…]`` 行。返回 (out, preview, stderr_msgs)。"""
    msgs: list[str] = []
    preview: list[str] = []
    if not new_keys:
        return lines, preview, msgs
    if part_name not in SPECIAL_TOP_KEYS:
        raise SystemExit(f"插入 valdataset 分支只支持 --part-name 为: {', '.join(SPECIAL_TOP_KEYS)}")
    pb = find_part_branch_line_in_get_test(lines, part_name)
    nxt = find_next_part_branch_or_func_return(lines, pb)
    vd_line = find_valdataset_branch_line(lines, pb, nxt, suite_name)
    if vd_line is None:
        block = build_algo_valdataset_branch_lines(new_keys, suite_name)
        out = lines[:nxt] + block + lines[nxt:]
        preview.extend(block)
        return out, preview, msgs
    span = find_val_image_pair_list_span(lines, vd_line, nxt)
    if span is None:
        msgs.append(
            f"提示: valdataset == {suite_name!r} 已存在，但未找到可解析的 ``val_image_pair_path_list = [`` 字面列表，未改测试集列表。"
        )
        return list(lines), preview, msgs
    assign, close_line, close_col = span
    joined = "".join(lines[assign : close_line + 1])
    existing = parse_val_list_algo_keys(lines, assign, close_line)
    if not existing and (
        ".values()" in joined
        or ".items()" in joined
        or re.search(r"=\s*\[[^\]]*\bfor\b", joined)
    ):
        msgs.append(
            f"提示: valdataset == {suite_name!r} 的列表非「字面 ``algo_test_csvs[part_name]['…']``」形式，脚本未自动追加。"
        )
        return list(lines), preview, msgs
    to_add = [k for k in new_keys if k not in existing]
    if not to_add:
        msgs.append(
            f"提示: valdataset == {suite_name!r} 的列表中已包含本次全部 key，未追加。"
        )
        return list(lines), preview, msgs
    out = list(lines)
    if assign == close_line:
        p = ensure_comma_then_insert_before_list_close_same_line(out, assign, close_col, to_add)
        preview.extend(p)
    else:
        item_ind = infer_val_list_item_indent(lines, assign, close_line)
        ensure_trailing_comma_on_line_before_close(out, assign, close_line)
        new_rows = [f"{item_ind}algo_test_csvs[part_name][{k!r}],\n" for k in to_add]
        for offset, row in enumerate(new_rows):
            out.insert(close_line + offset, row)
        preview.extend(new_rows)
    return out, preview, msgs


def algo_entry_indent(lines: list[str], region_open_idx: int) -> tuple[str, str]:
    cmt: str | None = None
    key_indent: str | None = None
    for ln in lines[region_open_idx + 1 : region_open_idx + 40]:
        if ln.lstrip().startswith("#") and cmt is None:
            m = re.match(r"^(\s*)#", ln)
            if m:
                cmt = m.group(1)
        m = re.match(r"^(\s*)'[^']+'\s*:", ln)
        if m:
            key_indent = m.group(1)
            break
    base_m = re.match(r"^(\s*)", lines[region_open_idx])
    base = base_m.group(1) if base_m else ""
    if not key_indent:
        key_indent = base + " " * 12
    if not cmt:
        cmt = key_indent
    return cmt, key_indent


def apply_algo_test_utils(
    lines: list[str],
    part_name: str,
    matched: list[Path],
    desp: str,
    entry_keys: list[str] | None,
    suite_name_override: str | None = None,
) -> tuple[list[str], list[str], list[str]]:
    rs = find_algo_test_csvs_recent_start_line(lines)
    if rs is None:
        raise SystemExit("未在 algo_test_utils.py 中找到 algo_test_csvs_recent = {")
    re_close = find_dict_close_line_from_open(lines, rs)
    ro = find_algo_region_open_in_range(lines, part_name, rs, re_close)

    used = collect_keys_in_algo_recent(lines)
    skipped: list[str] = []

    existing_fn: set[str] = set()
    part_close_idx: int | None = None
    fn_to_key: dict[str, str] = {}
    if ro is not None:
        part_close_idx = find_algo_part_dict_end_line(lines, ro)
        existing_fn = collect_filenames_algo_recent_part(lines, ro, part_close_idx)
        fn_to_key = collect_filename_to_key_algo_recent_part(lines, ro, part_close_idx)

    matched_new: list[Path] = []
    for p in matched:
        if p.name in existing_fn:
            skipped.append(
                f"algo_test_csvs_recent[{part_name}] 已含 f'{p.name}'，跳过写入 recent（仍将尝试写入测试集列表）"
            )
        else:
            matched_new.append(p)

    if entry_keys is not None:
        if len(set(entry_keys)) != len(entry_keys):
            raise SystemExit("--algo-entry-keys 中存在重复 key")

    keys_for_recent: list[str] = []
    if matched_new:
        if entry_keys is not None:
            n_new = len(matched_new)
            n_all = len(matched)
            if len(entry_keys) == n_all:
                keys_for_recent = [
                    entry_keys[i] for i, p in enumerate(matched) if p.name not in existing_fn
                ]
            elif len(entry_keys) == 1 and n_new >= 1:
                keys_for_recent = expand_algo_entry_keys(entry_keys, matched_new, used)
            elif len(entry_keys) == n_new:
                keys_for_recent = list(entry_keys)
            else:
                raise SystemExit(
                    f"--algo-entry-keys 数量与可登记 CSV 不匹配：目录匹配 {n_all} 个、其中未登记 {n_new} 个；"
                    f"请传 {n_all} 个（与扫描顺序一一对应）、{n_new} 个（仅对应未登记文件）、或 1 个（多文件时自动 base/base2/…）"
                )
            for ek in keys_for_recent:
                if ek in used:
                    raise SystemExit(f"dict key 已存在: {ek!r}")
        else:
            keys_for_recent = [auto_algo_key(p, used) for p in matched_new]

    new_key_iter = iter(keys_for_recent)
    keys_for_valdataset: list[str] = []
    for p in matched:
        if p.name in existing_fn:
            k = fn_to_key.get(p.name)
            if k is None:
                raise SystemExit(
                    f"无法在 algo_test_csvs_recent[{part_name}] 中为 f'{p.name}' 解析 dict key；"
                    "请确认该行形如 'your_key' : os.path.join(..., f'文件名.csv')"
                )
            keys_for_valdataset.append(k)
        else:
            keys_for_valdataset.append(next(new_key_iter))

    suite_name = resolve_algo_valdataset_suite_name(
        suite_name_override, entry_keys, keys_for_valdataset
    )
    if suite_name in RESERVED_ALGO_VALDATASET:
        raise SystemExit(
            f"测试集名 {suite_name!r} 与 get_test_all_csvs 保留逻辑冲突，请换名或使用 --algo-valdataset"
        )

    new_lines: list[str] = []
    if matched_new:
        if ro is not None:
            assert part_close_idx is not None
            cmt_i, key_i = algo_entry_indent(lines, ro)
            new_lines = [f"{cmt_i}{normalize_comment(desp)}\n"]
            for csv_path, ek in zip(matched_new, keys_for_recent):
                fn = csv_path.name
                new_lines.append(
                    f"{key_i}{ek!r} : os.path.join(image_folder, 'merged_annotation', date, f'{fn}'),\n"
                )
            out = lines[:part_close_idx] + new_lines + lines[part_close_idx:]
        else:
            sib = find_first_algo_part_in_recent(lines, rs, re_close)
            cmt_i, key_i = algo_entry_indent(lines, sib)
            pi = line_indent_before_opening_quote(lines, sib)
            new_lines = [
                f"{pi}'{part_name}':{{\n",
                f"{cmt_i}{normalize_comment(desp)}\n",
            ]
            for csv_path, ek in zip(matched_new, keys_for_recent):
                fn = csv_path.name
                new_lines.append(
                    f"{key_i}{ek!r} : os.path.join(image_folder, 'merged_annotation', date, f'{fn}'),\n"
                )
            new_lines.append(f"{pi}" + "},\n")
            out_lines = list(lines)
            ensure_comma_on_line_before_outer_close(out_lines, re_close)
            insert_at = re_close
            out = out_lines[:insert_at] + new_lines + out_lines[insert_at:]
    else:
        out = list(lines)

    out2, val_preview, val_msgs = merge_algo_valdataset_branch(
        out, part_name, suite_name, keys_for_valdataset
    )
    for msg in val_msgs:
        print(msg, file=sys.stderr)

    if not matched_new and not val_preview:
        reason = " ".join(val_msgs) if val_msgs else ""
        raise SystemExit(
            f"全部 {len(matched)} 个 CSV 已在 algo_test_csvs_recent 中登记；"
            f"get_test_all_csvs 中 valdataset == {suite_name!r} 未写入新行（列表可能已含全部 key、或列表无法解析）。{reason}".rstrip()
        )

    preview: list[str] = list(new_lines) if new_lines else []
    if val_preview:
        preview.extend(["\n# --- get_test_all_csvs: valdataset ---\n"])
        preview.extend(val_preview)
    return out2, skipped, preview


def list_tar_dir(
    folder: Path, part_substr: str, extra_name_keywords: FileNameKeywords | None = None
) -> list[Path]:
    """目录下一层 .tar；文件名须含 ``part_substr``；若 ``extra_name_keywords`` 非空则还须至少含其中一条子串（OR）。"""
    if not folder.is_dir():
        raise SystemExit(f"不是目录: {folder}")
    out: list[Path] = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or not p.name.lower().endswith(".tar"):
            continue
        if not file_name_matches_scan(p.name, part_substr, extra_name_keywords):
            continue
        out.append(p)
    return out


def openpai_train_yaml_tar_line_path(tar_file: Path) -> str:
    """写入 train.yaml 的 .tar 绝对路径（目录固定为 pvc_data，仅文件名来自扫描结果）。"""
    return str(Path(OPENPAI_PVC_TAR_DIR) / tar_file.name)


def find_train_yaml_insert_before_overwrite(lines: list[str]) -> int:
    """定位第一个 ``tar --overwrite`` 所在条目的 ``- >-`` 行号，在其前插入 skip-old-files 条目。"""
    for i, ln in enumerate(lines):
        if "tar --overwrite" not in ln:
            continue
        j = i - 1
        while j >= 0:
            if re.match(r"^\s+-\s+>-\s*$", lines[j].rstrip("\n")):
                return j
            j -= 1
    raise SystemExit("train.yaml 中未找到 tar --overwrite 锚点，无法插入 tar 步骤")


def tar_yaml_block(tar_abs: str) -> str:
    return (
        "      - >-\n"
        "        tar --skip-old-files -xf\n"
        f"        {tar_abs}\n"
        "        -C /xjm_temp/xianjianming/data/\n"
    )


def apply_add_tar_train_yaml(
    lines: list[str],
    text: str,
    tars: list[Path],
) -> tuple[list[str], list[str], list[str]]:
    insert_at = find_train_yaml_insert_before_overwrite(lines)
    skipped: list[str] = []
    to_add: list[str] = []
    for t in tars:
        ap = openpai_train_yaml_tar_line_path(t)
        if ap in text:
            skipped.append(ap)
            continue
        to_add.append(tar_yaml_block(ap))
    if not to_add:
        return lines, skipped, []
    new_lines: list[str] = []
    for chunk in to_add:
        new_lines.extend(chunk.splitlines(keepends=True))
    preview = new_lines.copy()
    out = lines[:insert_at] + new_lines + lines[insert_at:]
    return out, skipped, preview


def _strip_json_line_comments(text: str) -> str:
    """去掉 ``//`` 行注释（JSONC 任务文件）。"""
    out_lines: List[str] = []
    for line in text.splitlines():
        if "//" not in line:
            out_lines.append(line)
            continue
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


def _load_job_file(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"--job-file 找不到或不是文件: {path}")
    try:
        raw = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as e:
        raise SystemExit(f"--job-file 须为 UTF-8（解码失败: {e}）") from e
    try:
        data = json.loads(_strip_json_line_comments(raw))
    except json.JSONDecodeError as e:
        raise SystemExit(f"--job-file JSON 解析失败: {path}\n{e}") from e
    if not isinstance(data, dict):
        raise SystemExit(f"--job-file 根节点须为 JSON 对象: {path}")
    return {str(k).replace("-", "_"): v for k, v in data.items()}


def _normalize_job_value(key: str, value: Any) -> Any:
    if value is None:
        return None
    if key == "file_name_keyword" and isinstance(value, list):
        return ",".join(str(x).strip() for x in value if str(x).strip())
    if key in _PATH_JOB_KEYS:
        return Path(value) if not isinstance(value, Path) else value
    return value


def _resolve_command_name(name: str) -> str:
    key = name.replace("_", "-")
    return COMMAND_ALIASES.get(key, key)


def _normalize_argv(argv: Sequence[str]) -> List[str]:
    out = list(argv)
    if len(out) >= 2 and out[0] in ("-func", "--func", "-f"):
        out = [out[1]] + out[2:]
    if out and not out[0].startswith("-"):
        out[0] = _resolve_command_name(out[0])
    return out


def _is_legacy_argv(argv: Sequence[str]) -> bool:
    return any(a == "--target" or a.startswith("--target=") for a in argv)


def _preextract_modern_globals(argv: Sequence[str]) -> tuple[List[str], Path | None, bool]:
    """从任意位置抽出 -j/--job-file、--dry-run，避免须写在子命令前。"""
    rest: List[str] = []
    job_file: Path | None = None
    dry_run = False
    i = 0
    av = list(argv)
    while i < len(av):
        a = av[i]
        if a in ("-j", "--job-file"):
            if i + 1 >= len(av):
                raise SystemExit(f"{a} 需要路径参数")
            job_file = Path(av[i + 1])
            i += 2
            continue
        if a.startswith("--job-file="):
            job_file = Path(a.split("=", 1)[1])
            i += 1
            continue
        if a == "--dry-run":
            dry_run = True
            i += 1
            continue
        rest.append(a)
        i += 1
    return rest, job_file, dry_run


def _add_common_arguments(ap: argparse.ArgumentParser, *, require_part_name: bool = False) -> None:
    ap.add_argument(
        "--part-name",
        required=require_part_name,
        default=None,
        help="文件名筛选子串（见文档「通用」）",
    )
    ap.add_argument(
        "--csv-root",
        type=Path,
        default=None,
        help=f"CSV 目录根（默认 {DEFAULT_CSV_ROOT}）；相对名拼在此下",
    )
    ap.add_argument(
        "--file-name-keyword",
        default=None,
        help="可选；多个关键字用逗号或分号分隔（OR：文件名至少含其中一项）；JSONC 可写数组",
    )
    ap.add_argument("--train-csvs", type=Path, default=None, help="train_data aug_train / supply train")
    ap.add_argument("--test-csvs", type=Path, default=None, help="train_data aug_val / supply val")
    ap.add_argument("--rgb-train-csvs", type=Path, default=None, help="padgroup 主 aug_train")
    ap.add_argument("--rgb-test-csvs", type=Path, default=None, help="padgroup 主 aug_val")
    ap.add_argument("--rgb-mask-csvs", type=Path, default=None, help="padgroup rgb_mask train +=")
    ap.add_argument("--white-mask-csvs", type=Path, default=None, help="padgroup white_mask train +=")
    ap.add_argument("--datasetsplit", choices=("train", "test"), default=None, help=argparse.SUPPRESS)
    ap.add_argument("--data-folder", type=Path, default=None, help="algo_test_utils 扫描目录")
    ap.add_argument(
        "--tar-folder",
        type=Path,
        default=None,
        help=f"train_data：扫 .tar 写 yaml（登记路径为 {OPENPAI_PVC_TAR_DIR}/<名>）",
    )
    ap.add_argument(
        "--purge-root",
        type=Path,
        default=None,
        help=f"purge：递归扫描该目录（默认 {DEFAULT_CSV_ROOT}）",
    )
    ap.add_argument(
        "--all-csv-tar",
        action="store_true",
        help="purge：删除 purge-root 下全部 .csv/.tar（无需 --file-name-keyword；与关键字模式互斥）",
    )
    ap.add_argument("--desp", default=None, help="注释；与 --desp-file 二选一（同时给则以文件为准）")
    ap.add_argument("--desp-file", type=Path, default=None, help="UTF-8 注释文件")
    ap.add_argument("--supply-key", default=None, help="special_supply_data 必填")
    ap.add_argument("--algo-entry-keys", default=None, help="algo：逗号分隔 dict key；仅 1 个时多 CSV 自动编号")
    ap.add_argument("--algo-valdataset", default=None, help="algo：get_test_all_csvs 分支名（优先于 entry-keys 第一项）")
    ap.add_argument("--config-file", type=Path, default=None, help="覆盖默认 train_data.py 等路径")
    ap.add_argument(
        "--project-root",
        type=Path,
        default=None,
        help="目标项目根目录（含 train_data.py；也可用环境变量 BASH_TOOLKIT_PROJECT_ROOT）",
    )
    ap.add_argument("--openpai-train-yaml", type=Path, default=None, help="覆盖 openpai train.yaml 路径")
    ap.add_argument("--dry-run", action="store_true", help="只预览不写文件")


def _build_legacy_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--target",
        required=True,
        choices=("train_data", "special_supply_data", "algo_test_utils", "purge_data_files"),
    )
    _add_common_arguments(ap, require_part_name=True)
    ap.set_defaults(csv_root=DEFAULT_CSV_ROOT)
    return ap


def _build_modern_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="登记 CSV 到 train_data / special_supply / algo_test_utils（推荐 -j 任务文件）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  bash_register_csv -j my_jobs/jira3859_algo.jsonc --dry-run\n"
            "  bash_register_csv algo -j my_jobs/jira3859_algo.jsonc\n"
            "  bash_register_csv -func train -j my_jobs/jira3859_train.jsonc\n"
            "  bash_register_csv purge --purge-root .../defect_processed_data --file-name-keyword jira_3977 --dry-run\n"
            "  bash_register_csv purge --purge-root .../some_folder --all-csv-tar --dry-run\n"
            f"\n任务模板: {_PACKAGE_ROOT}/bash_register_csv_jobs/*.jsonc（支持 // 注释）\n"
        ),
    )
    ap.add_argument(
        "-j",
        "--job-file",
        type=Path,
        default=None,
        help="JSONC 任务文件（字段用 snake_case；命令行参数覆盖文件）",
    )
    common = argparse.ArgumentParser(add_help=False)
    _add_common_arguments(common)
    sub = ap.add_subparsers(dest="command", metavar="COMMAND")
    parents = [common]
    sub.add_parser(
        "train",
        aliases=["td", "train_data"],
        parents=parents,
        help="登记 train_data.py（及可选 train.yaml tar）",
    )
    sub.add_parser(
        "supply",
        aliases=["ss", "special_supply_data"],
        parents=parents,
        help="登记 special_supply_data.py",
    )
    sub.add_parser(
        "algo",
        aliases=["at", "algo_test_utils"],
        parents=parents,
        help="登记 algo_test_utils.py",
    )
    sub.add_parser(
        "purge",
        aliases=["del", "delete_files"],
        parents=parents,
        help="递归删除 purge-root 下 .csv / .tar（按关键字或 --all-csv-tar 全删；不改 train_data.py）",
    )
    return ap


def _default_register_fields() -> dict[str, Any]:
    return {
        "target": None,
        "part_name": None,
        "csv_root": DEFAULT_CSV_ROOT,
        "file_name_keyword": None,
        "train_csvs": None,
        "test_csvs": None,
        "rgb_train_csvs": None,
        "rgb_test_csvs": None,
        "rgb_mask_csvs": None,
        "white_mask_csvs": None,
        "datasetsplit": None,
        "data_folder": None,
        "tar_folder": None,
        "purge_root": None,
        "desp": None,
        "desp_file": None,
        "supply_key": None,
        "algo_entry_keys": None,
        "algo_valdataset": None,
        "config_file": None,
        "project_root": None,
        "openpai_train_yaml": None,
        "all_csv_tar": False,
        "dry_run": False,
    }


def _merge_job_and_cli(job: dict[str, Any], parsed: argparse.Namespace) -> argparse.Namespace:
    merged = _default_register_fields()
    for key, val in job.items():
        if key == "target" and isinstance(val, str):
            merged["target"] = val.replace("-", "_")
        elif key in merged:
            merged[key] = _normalize_job_value(key, val)
        else:
            raise SystemExit(f"--job-file 未知字段: {key!r}")

    if parsed.command:
        merged["target"] = COMMAND_TO_TARGET[parsed.command]

    skip = {"command", "job_file"}
    for key, val in vars(parsed).items():
        if key in skip or val is None:
            continue
        if key not in merged:
            continue
        if key in ("dry_run", "all_csv_tar"):
            if val:
                merged[key] = True
            continue
        merged[key] = val

    target = merged.get("target")
    if not target:
        raise SystemExit(
            "须指定目标：使用子命令 train/supply/algo/purge，或在 --job-file 里写 \"target\""
        )
    if target != "purge_data_files" and not merged.get("part_name"):
        raise SystemExit("缺少 --part-name（可在 --job-file 中配置）")

    return argparse.Namespace(**merged)


def main(argv: Sequence[str] | None = None) -> None:
    if argv is None:
        argv = sys.argv[1:]
    if _is_legacy_argv(argv):
        args = _build_legacy_parser().parse_args(argv)
    else:
        body_argv, pre_job, pre_dry = _preextract_modern_globals(argv)
        norm = _normalize_argv(body_argv)
        parsed = _build_modern_parser().parse_args(norm)
        if pre_job is not None:
            parsed.job_file = pre_job
        if pre_dry:
            parsed.dry_run = True
        job: dict[str, Any] = {}
        if parsed.job_file is not None:
            job = _load_job_file(parsed.job_file)
        elif not parsed.command:
            raise SystemExit(
                "请指定 -j/--job-file（模板见 scripts/bash_register_csv_jobs/），或使用子命令 train/supply/algo/purge"
            )
        args = _merge_job_and_cli(job, parsed)
    execute_register(args)


def execute_purge_data_files(args: argparse.Namespace) -> None:
    """递归删除磁盘上的 .csv / .tar（不修改 train_data.py 等配置）。"""
    all_csv_tar = bool(getattr(args, "all_csv_tar", False))
    file_kw = parse_file_name_keywords(args.file_name_keyword)
    if all_csv_tar and file_kw:
        raise SystemExit("purge：--all-csv-tar 与 --file-name-keyword 不能同时使用")
    if not all_csv_tar and not file_kw:
        raise SystemExit(
            "purge 须指定 --file-name-keyword（逗号/分号分隔，OR），"
            "或加 --all-csv-tar 删除 purge-root 下全部 .csv/.tar"
        )
    raw_root = args.purge_root if args.purge_root is not None else args.csv_root
    root = Path(raw_root).resolve()
    if not root.is_dir():
        raise SystemExit(f"--purge-root 不是目录: {root}")
    mode = "全部 .csv/.tar" if all_csv_tar else f"关键字 {file_kw}"
    print(f"purge: 扫描目录 {root}（含子目录），模式={mode}", file=sys.stderr)
    purge_data_files_on_disk(root, None if all_csv_tar else file_kw, dry_run=bool(args.dry_run))


def execute_register(args: argparse.Namespace) -> None:
    if args.target == "purge_data_files":
        execute_purge_data_files(args)
        return

    apply_csv_dir_roots(args, args.csv_root)

    file_kw = parse_file_name_keywords(args.file_name_keyword)

    if args.target in ("train_data", "special_supply_data", "algo_test_utils"):
        has_desp = bool(args.desp and str(args.desp).strip())
        has_file = args.desp_file is not None
        if not has_desp and not has_file:
            raise SystemExit(f"--target {args.target} 需要提供 --desp 或 --desp-file")

    if args.desp_file is not None:
        if not args.desp_file.is_file():
            raise SystemExit(f"--desp-file 找不到或不是文件: {args.desp_file}")
        try:
            from_file = args.desp_file.read_text(encoding="utf-8")
        except UnicodeDecodeError as e:
            raise SystemExit(f"--desp-file 须为 UTF-8 编码（解码失败: {e}）") from e
        from_file = from_file.replace("\ufeff", "").strip()
        if not from_file:
            raise SystemExit("--desp-file 读到的内容为空（去掉空白后）")
        if args.desp and str(args.desp).strip():
            print("提示: 使用 --desp-file 内容作为注释，忽略命令行 --desp。", file=sys.stderr)
        args.desp = from_file

    repo = resolve_project_root(getattr(args, "project_root", None))
    default_paths = {
        "train_data": repo / "train_data.py",
        "special_supply_data": repo / "special_supply_data.py",
        "algo_test_utils": repo / "algo_test_utils.py",
    }
    print(f"目标项目根: {repo}", file=sys.stderr)
    path = args.config_file or default_paths[args.target]
    if not path.is_file():
        raise SystemExit(f"找不到文件: {path}")

    pad_opts = (args.rgb_train_csvs, args.rgb_test_csvs, args.rgb_mask_csvs, args.white_mask_csvs)
    legacy_tt = (args.train_csvs, args.test_csvs)

    if args.target == "train_data":
        if args.part_name == "padgroup":
            if any(legacy_tt):
                raise SystemExit("padgroup 请使用 --rgb-train-csvs / --rgb-test-csvs / --rgb-mask-csvs / --white-mask-csvs，不要使用 --train-csvs / --test-csvs")
            if not any(pad_opts):
                raise SystemExit("padgroup 须至少指定上述 rgb/white_mask 目录参数之一")
        else:
            if any(pad_opts):
                raise SystemExit("--rgb-* / --white-mask-csvs 仅适用于 --part-name padgroup")
            if args.train_csvs is None and args.test_csvs is None:
                raise SystemExit("须至少指定 --train-csvs 或 --test-csvs 之一")
        if args.datasetsplit is not None:
            print("提示: train_data 忽略 --datasetsplit。", file=sys.stderr)
        if args.data_folder is not None:
            print("提示: train_data 忽略 --data-folder。", file=sys.stderr)
        if args.tar_folder is not None:
            if args.part_name not in OPENPAI_TRAIN_YAML_PARTS:
                raise SystemExit(
                    f"--tar-folder 仅适用于有 openpai train.yaml 的 part，须为 {OPENPAI_TRAIN_YAML_PARTS} 之一；"
                    f"当前为 {args.part_name!r}"
                )
    elif args.target == "special_supply_data":
        if args.train_csvs is None and args.test_csvs is None:
            raise SystemExit("special_supply_data 须至少指定 --train-csvs 或 --test-csvs 之一")
        if args.data_folder is not None:
            print(
                "提示: special_supply_data 请使用 --train-csvs / --test-csvs，忽略 --data-folder。",
                file=sys.stderr,
            )
        if args.datasetsplit is not None:
            print(
                "提示: special_supply_data 忽略 --datasetsplit。",
                file=sys.stderr,
            )
        if any(pad_opts):
            print("提示: special_supply_data 忽略 --rgb-* / --white-mask-csvs。", file=sys.stderr)
        if args.tar_folder is not None:
            print("提示: special_supply_data 忽略 --tar-folder。", file=sys.stderr)
    elif args.target == "algo_test_utils":
        if args.data_folder is None:
            raise SystemExit("algo_test_utils 需要 --data-folder")
        if args.datasetsplit is not None:
            print("提示: algo_test_utils 忽略 --datasetsplit。", file=sys.stderr)
        if any(legacy_tt) or any(pad_opts):
            print("提示: algo_test_utils 只使用 --data-folder。", file=sys.stderr)
        if args.tar_folder is not None:
            print("提示: algo_test_utils 忽略 --tar-folder。", file=sys.stderr)

    if args.target == "train_data" and args.openpai_train_yaml is not None and args.tar_folder is None:
        print("提示: 未使用 --tar-folder，忽略 --openpai-train-yaml。", file=sys.stderr)

    if args.target == "special_supply_data" and not args.supply_key:
        raise SystemExit("special_supply_data 必须提供 --supply-key")

    if args.target == "train_data" and args.part_name not in TRAIN_DATA_REGIONS:
        raise SystemExit(f"--part-name 须为 {TRAIN_DATA_REGIONS} 之一")

    if args.target == "special_supply_data" and args.part_name not in SPECIAL_TOP_KEYS:
        raise SystemExit(f"--part-name 须为 {SPECIAL_TOP_KEYS} 之一")

    text = path.read_text(encoding="utf-8", errors="surrogateescape")
    lines = text.splitlines(keepends=True)

    yaml_path: Path | None = None
    yaml_out_lines: list[str] | None = None
    yaml_read_text: str | None = None
    preview_yaml: list[str] = []
    skipped_yaml: list[str] = []

    if args.target == "train_data":
        if args.part_name == "padgroup":
            out_lines, skipped, preview_lines = apply_train_data_padgroup(
                lines,
                text,
                args.part_name,
                args.rgb_train_csvs,
                args.rgb_test_csvs,
                args.rgb_mask_csvs,
                args.white_mask_csvs,
                file_kw,
                args.desp,
            )
        else:
            out_lines, skipped, preview_lines = apply_train_data_train_and_test(
                lines,
                text,
                args.part_name,
                args.train_csvs,
                args.test_csvs,
                args.part_name,
                file_kw,
                args.desp,
            )
        if args.tar_folder is not None:
            yaml_path = args.openpai_train_yaml or (repo / "openpai_config" / args.part_name / "train.yaml")
            if not yaml_path.is_file():
                raise SystemExit(f"找不到 train.yaml: {yaml_path}")
            yaml_read_text = yaml_path.read_text(encoding="utf-8")
            yaml_lines = yaml_read_text.splitlines(keepends=True)
            matched_tar = list_tar_dir(args.tar_folder.resolve(), args.part_name, file_kw)
            if not matched_tar:
                tdesc = scan_filter_desc(args.part_name, file_kw)
                raise SystemExit(
                    f"--tar-folder {args.tar_folder} 下没有文件名同时包含 {tdesc} 的 .tar"
                )
            yaml_out_lines, skipped_yaml, preview_yaml = apply_add_tar_train_yaml(
                yaml_lines, yaml_read_text, matched_tar
            )
            skipped = skipped + skipped_yaml
    elif args.target == "special_supply_data":
        out_lines, skipped, preview_lines = apply_special_supply(
            lines,
            args.part_name,
            args.supply_key,
            args.train_csvs,
            args.test_csvs,
            args.part_name,
            file_kw,
            args.desp,
        )
    elif args.target == "algo_test_utils":
        if args.part_name not in SPECIAL_TOP_KEYS:
            allowed = ", ".join(SPECIAL_TOP_KEYS)
            raise SystemExit(
                f"--target algo_test_utils 时 --part-name 须为以下之一: {allowed}（get_test_all_csvs 仅有这些 part 分支）"
            )
        matched = list_csvs_dir(args.data_folder.resolve(), args.part_name, file_kw)
        if not matched:
            fdesc = scan_filter_desc(args.part_name, file_kw)
            raise SystemExit(
                f"{args.data_folder} 下没有文件名同时包含 {fdesc} 的 .csv"
            )
        ek_list = None
        if args.algo_entry_keys:
            ek_list = [x.strip() for x in args.algo_entry_keys.split(",") if x.strip()]
        out_lines, skipped, preview_lines = apply_algo_test_utils(
            lines,
            args.part_name,
            matched,
            args.desp,
            ek_list,
            args.algo_valdataset,
        )
    else:
        raise AssertionError(f"未知 target: {args.target}")

    if skipped:
        print("已存在、跳过:", file=sys.stderr)
        for s in skipped:
            print(f"  {s}", file=sys.stderr)

    has_py = preview_has_payload(preview_lines)
    has_yaml = preview_has_payload(preview_yaml)
    has_payload = has_py or has_yaml

    if not has_payload and skipped:
        raise SystemExit("所有匹配项均已存在，未做修改")
    if not has_payload:
        raise SystemExit("没有可插入的内容")

    if has_py:
        print(f"--- {path.name} 将插入 ---")
        print("".join(preview_lines))
        print("--- 结束 ---")
    if has_yaml and yaml_path is not None:
        print(f"--- {yaml_path} 将插入 ---")
        print("".join(preview_yaml))
        print("--- 结束 ---")

    if args.dry_run:
        print("--dry-run：未写回文件")
        return

    new_py_text = "".join(out_lines)
    _validate_write_payload(path, text, new_py_text, allow_shrink=False)
    _atomic_write_text(path, new_py_text)
    print(f"已写回: {path}")
    if yaml_path is not None and yaml_out_lines is not None and yaml_read_text is not None:
        new_y = "".join(yaml_out_lines)
        if new_y != yaml_read_text:
            _validate_write_payload(yaml_path, yaml_read_text, new_y, allow_shrink=False)
            _atomic_write_text(yaml_path, new_y)
            print(f"已写回: {yaml_path}")


if __name__ == "__main__":
    main()
