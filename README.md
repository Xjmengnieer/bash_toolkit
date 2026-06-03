# bash_toolkit

独立 CLI 库：`bash_utils`（批量改训练 `.sh` 等）与 `bash_register_csv`（登记 CSV 到 `train_data.py` / `special_supply_data.py` / `algo_test_utils.py`）。

可在任意 SMT / 缺陷分类项目中复用，不绑定单一仓库。

## 安装

指定业务项目根目录（含 `train_data.py` / `algo_test_utils.py`），**安装时写一次** `~/.bashrc`，之后每个终端自动生效：

```bash
git clone <你的仓库地址> bash_toolkit
cd bash_toolkit

# 方式 1（推荐）：source 安装，PATH + 项目路径一步完成
BASH_TOOLKIT_PROJECT_ROOT=/path/to/250123_smt_defect_classification \
  source install_cli.sh

# 方式 2：pip 安装时指定（同样写入 ~/.bashrc）
BASH_TOOLKIT_PROJECT_ROOT=/path/to/250123_smt_defect_classification pip install -e .
source ~/.bashrc

bash_utils -h
bash_register_csv -h
```

仅写 PATH、不绑定业务项目（之后在业务项目目录下执行命令即可）：

```bash
pip install -e .
source install_cli.sh
```

仅试用、不写 `~/.bashrc`：

```bash
source install_cli.sh --no-bashrc --project-root /path/to/your_ml_project
```

## 在业务项目中使用

若安装时已写入 `BASH_TOOLKIT_PROJECT_ROOT`，可直接在任意目录执行；否则在**目标项目根目录**下执行，或显式指定：

```bash
cd /path/to/250123_smt_defect_classification

bash_register_csv algo -j /path/to/bash_toolkit/bash_register_csv_jobs/algo.jsonc --dry-run
bash_utils -func rwbd --bash-dir bash_scripts/body/260527_test --rules-file /path/to/bash_toolkit/rewrite_bash_dir_rules.jsonc --dry-run
```

切换业务项目时重新安装并指定新路径即可（会更新 `~/.bashrc` 中的 `BASH_TOOLKIT_PROJECT_ROOT`）：

```bash
BASH_TOOLKIT_PROJECT_ROOT=/path/to/other_project source install_cli.sh
```

JSONC 任务文件可写 `"project_root": "/path/to/your_project"`，或 CLI `--project-root`。

## 目录结构

```
bash_toolkit/
  install_cli.sh              # PATH 安装
  bin/bash_utils              # shell 入口
  bin/bash_register_csv
  bash_toolkit/               # Python 包
    bash_utils.py
    register_csvs.py
    project.py                # 解析目标项目根目录
  bash_register_csv_jobs/     # JSONC 任务模板
  rewrite_bash_dir_rules.jsonc
```

## 与旧仓库 `scripts/` 的关系

原 `250123_smt_defect_classification/scripts/` 中的实现已迁到本库。旧项目可：

1. 克隆本库到机器上，按上文安装；
2. 在业务项目里继续用 `scripts/bin/` 薄封装（若仍保留），或直接调用 `bash_utils` / `bash_register_csv`。

## 环境变量

| 变量 | 含义 |
|------|------|
| `BASH_TOOLKIT_PROJECT_ROOT` | 要修改的 Python 配置所在项目根目录 |

## 开发

```bash
pip install -e .
cd /path/to/your_ml_project
bash_register_csv -j bash_register_csv_jobs/algo.jsonc --dry-run
```
