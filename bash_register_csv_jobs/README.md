# bash_register_csv 任务模板（JSONC）

复制一份到 `my_jobs/` 或任意目录，改字段后执行。支持 `//` 注释。

| 文件 | 对应逻辑 | 子命令 |
|------|----------|--------|
| `train_singlepinpad.jsonc` | `apply_train_data_train_and_test` | `train` / `td` |
| `train_padgroup.jsonc` | `apply_train_data_padgroup` | `train` |
| `supply_singlepad.jsonc` | `apply_special_supply` | `supply` / `ss` |
| `algo.jsonc` | `apply_algo_test_utils` | `algo` / `at` |
| `purge.jsonc` | `purge_data_files_on_disk` | `purge` / `del` |

```bash
# 预览（推荐先跑）
bash_register_csv -j bash_register_csv_jobs/algo.jsonc --dry-run

# 确认后写入（去掉 --dry-run）
bash_register_csv -j my_jobs/algo_singlepinpad.jsonc

# 命令行可覆盖 JSON 里单项，例如临时预览
bash_register_csv -j my_jobs/train_singlepinpad.jsonc --dry-run
```

**purge**（删磁盘文件，不改 Python 配置）：

- 按关键字：`purge_root` + `file_name_keyword`（多个关键字 OR，逗号/分号或 JSON 数组）
- 全删：`purge_root` + `"all_csv_tar": true`（或 CLI `--all-csv-tar`，无需 `file_name_keyword`）

常用字段（登记模式）：`part_name`、`file_name_keyword`、`desp`、`csv_root`、各 `*_csvs` / `data_folder`。
