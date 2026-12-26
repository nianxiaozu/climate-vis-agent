# HANDOFF.md — 最近一次上下文交接

> H-007，2026-12-26，对应 S-007。任务：预处理收尾（空间函数迁移 + save 文件名修复），已实现并全量测试通过，**未提交**。

## 断点

- 预处理（后端管线 + 前端视图）已在 main 提交；本次会话末段两项收尾（空间函数迁移、save 文件名修复）已实现，后端 116 passed、前端 104 passed，**尚未 commit**。
- 下一安全操作：让用户验收后 `git add` 上述 7 个未提交文件并提交（迁移与文件名修复可拆两个 commit）；然后按 S-007 结构方案启动 B3-02 时序分析（功率谱）。

## 恢复顺序

1. `git status` / `git log --oneline`（HEAD `22a22e3`，ahead origin/main 2），确认 7 个未提交文件仍在。
2. 读 STATE S-007、DECISIONS D-027~D-032、MEMORY EXP-010~EXP-015。
3. 若仍未提交，先与用户确认是否提交迁移 + 文件名修复（两者相互独立）。

## 关键约束（勿违背）

- 预处理算子统一按 `_operator(ParamsModel, fn, estimate=...)` 注册于 `processing/preprocess/__init__.py` 的 `OPERATORS`；新增算子 = 写纯函数 + 注册一行。
- 派生缓存键含 `preprocess_version` 与规范化后的 operations；改算法/默认值/语义须递增 `PREPROCESS_VERSION`，否则可能命中旧缓存。
- 空间统计函数已迁入 `spatial_field.py`；**勿再引用已删除的 `processing/spatial.py`**（README 链接已改）。
- `preprocess/save` 结果序列化为 NetCDF 写 `data/update/{新id}/`，复用列表/下载/读取机制；`preprocess_history` 为 JSON 全局属性。

## 未完成 / 失败尝试

- 未完成：时序分析（功率谱/小波/周期/相关，见 turn 22 结构建议，4 个决策点待确认）；`regrid` 用 `interp_mesh2mesh` 重写（turn 20 提出，被 turn 21 打断，**未做**）。
- 失败记录（均已修复）：① 侧栏拖拽 `startWidth` 每次累加 → 宽度不跟手、只停 MIN/MAX；② `save` 文件名 `preprocess_{源}.nc` 当源已含 `.nc` 产生 `.nc.nc`；③ dask 懒加载数组 `.median()`/`.quantile()` 报 NotImplementedError（robust 标准化需先 `.load()` 物化）。

## 证据

- E-009（本次会话）：后端 116 passed、前端 104 passed、迁移 + 文件名修复的 git diff（7 文件）。
- 详见 INDEX.md 与 STATE S-007。
