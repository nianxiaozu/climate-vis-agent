# STATE.md — 当前开发状态

> S-007，2026-12-26，Asia/Shanghai。取代 S-006。分支 main，HEAD `22a22e3`（ahead origin/main 2，未推送），工作树有未提交改动。

## 当前任务与断点

预处理功能（后端管线 + 前端视图）已实现并提交到 main。本次会话（末段）完成两项**收尾，尚未提交**：

1. **空间统计函数迁移**（用户 2026-12-26 指令，见 D-031）：`compute_climatology` / `compute_regional_mean` 从 `backend/app/processing/spatial.py` 迁入 `backend/app/processing/preprocess/spatial_field.py`，删除 `spatial.py`。
2. **`preprocess/save` 派生文件名修复**（用户选 B 方案，见 D-032）：`preprocess_{源文件名}.nc` → `preprocess_{Path(源文件名).stem}.nc`，消除 `.nc.nc` 重复后缀。

下一业务任务：**时序分析（功率谱 / 小波 / 周期 / 相关性）**，结构方案已给出待用户确认（本会话 turn 22），尚未开工。

## 相对 S-006 之后已实现并提交的范围（main）

- **后端预处理**：`POST /{id}/preprocess`（管线，13 个算子：时序 `detrend`/`standardize`/`deseasonalize`/`filter`/`smooth`/`interp` + 空间 `weighted_mean`/`weighted_std`/`std_field`/`anomaly`/`regrid`/`spatial_smooth`/`mask`）；`POST /{id}/preprocess/save`（另存为新数据集）；`preprocess_history` 溯源全局属性。
- **前端**：`/workspace?view=preprocess` 预处理视图（管线编辑 + 结果渲染）、侧栏宽度拖拽、「预处理」入口移至「数据」下拉框、ECharts 结果渲染。

## 未提交改动（本次会话，7 个文件）

| 文件 | 改动 |
|---|---|
| `backend/app/processing/preprocess/spatial_field.py` | 新增 `compute_climatology` / `compute_regional_mean` |
| `backend/app/processing/spatial.py` | 删除 |
| `backend/app/services/spatial_analysis.py` | import 改为 `preprocess.spatial_field` |
| `backend/app/services/preprocess_service.py` | save 文件名用 `Path(...).stem` |
| `backend/tests/test_spatial.py` | import 改为 `preprocess.spatial_field` |
| `backend/tests/test_preprocess.py` | save 文件名断言改为 `preprocess_preprocess.nc` |
| `README.md` | 「后端调用链」spatial.py 链接改为 spatial_field.py |

## 验证（本次会话实际运行）

| 工作目录 | 命令 | 结果 |
|---|---|---|
| backend | `MPLCONFIGDIR=… TMPDIR=… .venv/bin/python -m pytest -q` | 退出 0，**116 passed**（2026-12-26） |
| frontend | `npm test` | 退出 0，**104 passed**（2026-12-26） |
| frontend | `npm run build` | 退出 0，仅主 JS 包 >500 kB 警告 |

后端测试需设置可写 `TMPDIR` 与 `MPLCONFIGDIR`（本沙箱 `/tmp` 不可写）。未做浏览器端到端、多进程并发、大气候数据压力测试。

## 已知边界与后续

- 区域加权用 `cos(lat)`（非球面面积积分）；时序平滑/插值用 xarray（easyclimate 无时间序列版）。
- 时序分析（B3-02 功率谱等）未实现。easyclimate 能力已核验：`calc_time_spectrum` 多维逐点、`calc_timeseries_wavelet_transform` 仅 1D、`calc_redfit` 支持非均匀时间；**无相关性函数**（需 xarray/scipy）。
- 缓存锁作用于同一 DatasetStore 进程内的单个数据集；勿多写进程共用输出目录；DataNode 记录绝对路径。
