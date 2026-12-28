# MEMORY.md — 长期知识、经验与学习记录

> 初始化内容为来源文档中的知识与要求，并非本次实际实验结论。只有可复现证据才能进入“已验证经验”。

## 1. 来源知识：必须持续遵守的科学语义

| 主题       | 需要记住的约束                                                    |
|------------|-------------------------------------------------------------------|
| 时间轴     | 区分 index、真实 coordinate、BP/CE/ka、非标准日历；未知单位询问   |
| 不规则采样 | 先验证算法前提，不默认插值                                        |
| 空间聚合   | 纬度权重仅适用于相应网格；优先真实面积；sum 不等于面积积分        |
| 缺失值     | 明确掩码、有效样本数与覆盖率，不默认补零                          |
| 滤波       | 检查采样间隔、Nyquist、短序列、边界效应、周期单位                 |
| 预处理     | 去趋势→滤波→标准化；记录已有处理，不自动重复                      |
| 谱分析     | REDFIT、MTM、周期图不可互相冒充；Burg 不用自相关替代              |
| 小波/突变  | 小波需明确母小波、尺度、显著性、影响锥；MK 趋势检验不等于突变定位 |
| 跨文件     | 明确单位、日历、容差、重复坐标与交集；无交集返回错误              |
| 随机算法   | 记录种子、方法与参数；显著性不夸大因果                            |
| 数据资源   | 按需读取关闭句柄，限制内存、并发和输出；不默认全量 load           |
| Agent      | 模型只选择受控工具，真实服务产生结果；大型数组不进入模型上下文    |

来源：PROJECT_GUIDE.md §4、§6、§9、§10；具体算法实现和版本待验证。

## 2. 旧项目经验线索（仅需求参考）

- 旧 README 记载 easyclimate `filter_eemd` 等能力；新版签名、种子和输出维度未验证。
- 旧版支持 5 种数据布局、常见坐标轴名称、0–360 经度换算、cftime 非标准日历；新版需要独立实现与验证。
- 旧版跨文件对齐、预处理记录、NetCDF 来源属性与 68 个测试用例提供验收参考，不代表新版现状。
- 旧项目因 Vibe Coding 维护困难而重建；避免把所有逻辑放进 App.tsx 或大而全的模块。

## 3. 学习协作偏好（来自原提示词）

- 先讲设计、选型、数据流，再实现一个明确功能。
- Debug 先引导定位，再给最小修改；每个模块提供测试、边界条件和独立练习。
- 必须掌握：Python 类型与异常、HTTP、Pydantic、service 边界、数据协议、科学库适用条件、Tool Calling、状态流转、Debug、测试断言。
- 可交给 AI：脚手架、重复 CRUD、CSS、图表样式、测试样板；用户仍需理解核心业务。
- 学习闭环：Define → Design contract → AI-assisted implementation → Understand and test → Modify independently → Reflect and commit。
- 原指南建议每天 2–3 小时，AI 协作 40%、阅读 25%、独立编码与 Debug 20%、测试复盘 15%；不是已实际执行的时间记录。

## 4. 已验证经验

### B2-01 复核（E-008，2026-12-23）

- datetime64 强转微秒丢失纳秒，强转纳秒又可能把古代日期回绕到其他年份。用时间索引的精度做比较，缓存键使用完整 ISO 表示。非标准日历由 cftime 原日历判断日期合法性。
- 区域序列可直接命中缓存，测试记录打开的 DataNode 路径，确认跳过气候态空间场。缺测时平均次序影响标量结果。
- 同一个数据集在刷新期间仍然有效。用延迟返回的请求验证表单保留及旧响应丢弃，避免只测即时返回。


- **EXP-001 / 2026-12-22 / CTX-01 / 环境与测试基线**：后端虚拟环境 Python 3.12.16，uv 0.13.14；当时 `uv run pytest -q` 实测 **22 passed**（2026-12-23 日志任务后为 23 passed，见 EXP-006/E-002）。前端 Node v22.24.0、npm 10.9.9；`npm test` 实测 **37 passed**（6 个测试文件），`npm run build` 成功（Vite 提示主 JS chunk 约 1.11 MB，仅警告）。证据：E-001、E-002、E-003。
- **EXP-002 / 2026-12-21 / B1 / easyclimate 读取边界**：锁定版 easyclimate 2026.12.0 的 `open_datanode(filepath)` 经源码阅读和最小实验验证为 `DataNode.load()`，读取 `to_zarr()` 保存的目录（`metadata.json` + `dataset.zarr`），直接传 `.nc` 文件报 `NotADirectoryError`；读取 NetCDF 用 `xarray.open_dataset(..., engine="netcdf4")`（xarray 2026.12.0 / netcdf4 1.7.6）。证据：用户确认、`backend/app/services/files.py`、`dataset_store.py`、`tests/test_datasets.py`。
- **EXP-003 / 2026-12-21 / B1 / DataNode 与元数据**：`DataNode` 持有 `xr.Dataset` 后可往返保存/读取缓存；缓存命中时不依赖 `data/update` 原文件；原始 NetCDF 与 Zarr 读回后变量/坐标顺序可能不同，`extract_dataset_metadata()` 需对维度/变量/坐标按名称排序保持响应稳定。证据：`backend/app/services/files.py`、测试 `test_dataset_builds_datanode_and_returns_metadata` 与 `test_dataset_reads_cached_datanode_without_update_file`。
- **EXP-004 / 2026-12-22 / F0-F1 部分 / 前端框架与交互**：前端已有真实 Design Tokens/AntD 主题、Feature Registry、双路由外壳、侧栏折叠、Toolbar 溢出（历史 Chromium 在 740px 验证）、数据集列表/弹框/删除确认。测试与构建存在，ECharts 依赖已安装但未绘制图表。证据：E-003、E-005、`frontend/src/features/registry.ts`。
- **EXP-005 / 2026-12-22 / B1 / 删除语义**：删除接口为 `DELETE /api/v1/datasets/delete/{dataset_id}`，先校验 32 位小写十六进制 ID，再同时清理 `data/update/{id}` 与 `data/output/{id}`；只有缓存存在也可删除；成功 204。原始文件和缓存都不能残留。证据：`backend/app/services/dataset_store.py`、`tests/test_datasets.py`。
- **EXP-006 / 2026-12-23 / B0-04 / 日志配置与 loguru 集成**：① OmegaConf `OmegaConf.structured(AppConfig)` 会把 dataclass 没有默认值的字段视为 mandatory；yaml 缺少 `llm` 时 `to_object` 抛 `MissingMandatoryValue: llm`，使导入 `core.log`/应用失败。给 `LLMConfig` 字段默认空字符串并给 `llm` 默认工厂后，未配置 LLM 也可加载日志配置（但调用 LLM 前必须补真实配置与校验）。② `Path("logs")` 相对 CWD；改为相对 `project_root`（`backend/config/app_config.py` 的 `parents[2]`）后，任意启动目录都写仓库根 `logs/app.log`。③ loguru 格式引用 `{extra[request_id]}` 前必须 `logger.configure(extra={"request_id": "-"})` 提供默认值；HTTP middleware 中用 `logger.contextualize(request_id=...)` 可让同请求内 service 日志自动带同一 ID（直接调用 service 时显示 `-`）。④ `load_dotenv` 只填充 `os.environ`，不会自动替换 OmegaConf 字段；需 yaml 使用 `${oc.env:...}` 或显式读取。⑤ `pyproject.toml` 写的是 `dotenv>=0.9.9`（会拉入 `python-dotenv` 并同时安装 dotenv 顶层包），直接导入来源口径待确认是否改为 `python-dotenv`。证据：E-002、E-006、`logs/app.log` 样本。
- **EXP-007 / 2026-12-23 / B2-01 增量 / 单变量计算与独立派生 DataNode**：① `ecl.open_datanode()` 读回的 `dataset`/派生 xarray 是懒加载 Zarr；对同一 `node_dir` 直接 `node.to_zarr(node_dir)` 会边读边覆盖，实测原始 dataset 变成 NaN。因此派生结果不写回原始根 DataNode：每个缓存条目是独立 DataNode 目录 `output/{dataset_id}/derived/{operation}_{cache_key}/`，由 `ecl.DataNode` 持有 `result`（xarray DataArray，底层 `to_zarr(Zarr v2, consolidated=False)`）和 `metadata`（provenance JSON：operation/variable/dimensions/time_range/spatial_range/method/time_count/overall_mean/computed_at）；原始根 `metadata.json` 只保留 dataset/filename。② `DataArray.to_zarr` 读回 `open_zarr`/`open_datanode` 得到 Dataset，需按变量名取回并 `.load()` 后再关闭句柄。③ dask-backed 标量需 `.values`/`.compute()` 后取 float。④ 范围切片优先用 xarray `.sel(slice(start,end))`（支持数值/datetime64/cftime），自定义代码只保留边界类型转换与越界校验；`keep_attrs=True`、无权重 `.mean()`。⑤ 路由/服务层只校验一次 `ResolvedSelection` 并传入计算函数；`reduce_dims` 必须进入缓存键。⑥ 派生条目写入在 `DatasetStore._build_lock` 内，4 线程并发测试只有 1 个 miss。证据：E-002、E-007、`backend/tests/test_spatial.py`、`backend/app/services/spatial_analysis.py`。
- **EXP-008 / 2026-12-23 / 代码精简复盘**：用户指出简单功能新增 1866 行（`spatial.py` 1180 + `spatial_analysis.py` 453 + `derived_cache.py` 233）属于过度防御。复盘：把每一类坐标/错误/缓存损坏都写成独立分支、重复构造错误 details、重复校验 Selection、为内部缓存自造存储层，都会放大维护成本。精简为 xarray 标准 `.sel`/`.mean` + 每结果独立 DataNode（`DataNode.to_zarr` 管理 metadata/zarr）后三文件 782 行（-58%），50 条测试仍通过。后续新功能先写最小库调用与契约测试，防护只放在用户输入和持久化边界。
- **EXP-009 / 2026-12-23 / 追加调整**：① 不是所有计算结果都有必要入缓存：`variable-data` 纯切片只是读已有数据，不产生新的派生数据，因此不写 DataNode 缓存、`cache_hit=false`；仅 `reduce_dims` 平均值结果缓存，减少目录/元数据维护和等待。② xarray `.sel(slice(start,end))` 依赖坐标有序；对降序或无序坐标先 `data.sortby(dimension)` 升序化再 `.sel(slice)`，输出坐标/数值为排序后的升序；范围起止倒置仍需在校验阶段拒绝（不自动交换），保持 `INVALID_RANGE` 语义。③ `to_json_safe` 对 `datetime64[ns]` ndarray 不能直接 `.tolist()`（会变整数纳秒），应先按数组元素转 `np.datetime64` → ISO 字符串。证据：E-002、E-007、`backend/tests/test_spatial.py`。
- **EXP-010 / 2026-12-24~25 / 预处理管线架构**：预处理用「有序 operations」而非每算子一个端点；`OPERATORS = {op: _operator(ParamsModel, fn, estimate=...)}`，`prepare_operations` 先 `model_validate` 整条管线（补齐默认值、拒绝未知 op/非法参数），`apply_operations` 顺序执行并在每步后做 `work_limit`/`output_limit` 规模护栏、用 `_step_error` 给错误附加 `operation_index`/`op`。缓存键含 `preprocess_version` 与规范化 operations。新增算子 = 写纯函数 + 注册一行。证据：`processing/preprocess/{__init__,base,time_series,spatial_field}.py`、`services/preprocess_service.py`、`test_preprocess.py`。
- **EXP-011 / 2026-12-24 / dask 懒加载与 easyclimate**：zarr 读回是 dask 懒加载数组；easyclimate 的 robust 标准化用 `.median()`/`.quantile()`，dask 的 `nanmedian` 对全轴归约抛 `NotImplementedError`，故管线执行前须 `selected.data.load()` 物化。easyclimate 顶层 import 会拉起 matplotlib，应懒加载（函数内 import）。证据：`preprocess_service.py`、`time_series.py`、失败复现记录。
- **EXP-012 / 2026-12-24~26 / 前端侧栏拖拽 resize**：用 Pointer Events + `setPointerCapture`；关键坑是 `onResizeMove` 里**不能累加 `startWidth`**（起点固定、每次用 `初始宽度 + (clientX - startX)`），否则宽度按累计位移增长、很快撞 MIN/MAX 表现为「只停两个固定宽度、不跟手」。最终值用 ref 的 `latest` 记录并在 `onResizeEnd` 持久化到 localStorage。拖拽时用 `.sidebarResizing{transition:none}` 关掉宽度过渡避免跟手滞后。证据：`components/navigation/Sidebar.tsx`、`navigation.module.css`。
- **EXP-013 / 2026-12-26 / save 文件名与溯源**：`preprocess/save` 序列化 NetCDF 写 `update/{新id}/` 即复用列表/下载/读取；文件名 `f"preprocess_{Path(source).stem}.nc"` 避免源名已含 `.nc` 时出现 `.nc.nc`（修复后测试断言 `preprocess_preprocess.nc`）。溯源 `preprocess_history` 存 JSON 全局属性，前端从 `attributes` 解析。证据：`dataset_store.save_derived_dataset`、`preprocess_service.save_preprocess`、`test_save_preprocess_stores_history`。
- **EXP-014 / 2026-12-26 / 空间统计函数迁移**：`compute_climatology`/`compute_regional_mean` 由 `processing/spatial.py` 迁入 `preprocess/spatial_field.py` 后删除旧文件，更新 `spatial_analysis.py`/`test_spatial.py` 的 import 与 README 链接；无循环导入（`selection` 不反向依赖 `preprocess`）。全量测试 116 passed 验证接口未受影响。证据：本次 git diff（未提交）。
- **EXP-015 / 2026-12-26 / easyclimate 时序分析能力核验（为 B3 铺路）**：`calc_time_spectrum(data, time_dim)` 多维逐点（沿 time），返回 `(谱, 频率/周期)` tuple（docstring 说返回 DataNode，实为 tuple，勿照抄）；`calc_timeseries_wavelet_transform` 仅 1D、需 `dt`/`mother`/`significance_level`，返回 Dataset；`calc_redfit` 支持非均匀时间；**无相关性函数**，需 xarray/scipy 自实现。证据：`.venv/.../easyclimate/filter/{spectrum,wavelet,redfit}.py` 源码核验。
- **EXP-016 / 2026-12-26 / 首批时序接口**。锁定 SciPy 1.18.1 和 EasyClimate 2026.12.0。实验对周期为 32 的信号测得周期图 32.0、小波最大平均功率尺度对应周期 33.06、不规则 REDFIT 谱峰对应周期约 32.02。EasyClimate 该版本的 `calc_time_spectrum` 安装源码实际构造 DataNode，时间间隔硬编码为 1，修正 EXP-015 的对应记述。本实现用 SciPy 周期图显式指定采样率。REDFIT 在临时子进程运行，隔离其 `chdir` 和固定文件名。小波 `sig` 为功率除以阈值，且需要结合 COI 判读。复现见 E-010。
- **EXP-017 / 2026-12-26 / 校验服务重构的缓存兼容性**。用同一合成数据分别保存重构前的冷启动响应及派生 DataNode。重构后以全新数据目录再算一次，并用旧目录重放相同请求，分别核对数值一致和实际缓存命中。两个路径均对照原始缓存键。结果见 E-011。
- **EXP-018 / 2026-12-27 / LangChain 与 LangGraph**。`ToolRuntime` 注入本轮数据选择，工具结果的 `content` 进入模型请求，`artifact` 用于 HTTP 结果。LangChain 将解析失败的调用放入 `AIMessage.invalid_tool_calls`，工作流按调用 ID 补齐错误消息。OpenAI SDK 3 的无密钥兼容端点需要显式省略认证头，已通过模拟传输验证。证据 E-013。

## 5. 学习日志

- 任务 / 日期：B0 → F0/F1 部分 → 文件 CRUD/元数据/DataNode/列表/选择/删除/日志（2026-12-21 至 2026-12-23，由 AI 辅助实现并提交）→ 单变量计算 API 与空间场处理（2026-12-23，未提交）。
- 必须掌握的知识点：ASGI/FastAPI/Pydantic、服务与 HTTP 解耦、xarray Dataset 与 easyclimate DataNode 的职责边界、DataNode 缓存生命周期、xarray 切片/算术平均与 dask 懒加载、JSON 安全序列化、显式维度角色映射、缓存键规范化、UUID 与路径安全、React 组件/Context/路由、Feature Registry 状态语义、请求取消与过期响应。
- 已独立完成 / 待练习：多次布置健康字段、元数据字段、边界/弹框等练习；**没有收到用户独立提交或验证结果**，不能记为已掌握。
- 用户实际反馈 / 待理解问题：未记录具体卡点。
- 知识点与实现证据：见 EXP-001–EXP-007 与 `docs/screenshots/`。

## 6. 待验证事项

- B1-04 的坐标轴/变量角色/单位语义识别尚未设计或实验；不能按名称猜测时间轴。
- 上传大小限制、超限 413、只读示例保护、句柄关闭的显式验证尚未完成。
- B2 纯时序 Selection、真实坐标/日历/经度/缺失值语义、空间聚合与跨文件对齐。
- B3 各分析算法的锁定版本 API、参数、单位、显著性与输出形状（需逐个最小实验并记录来源）。
- A0–A4 的 Native Tool Calling、LangChain/LangGraph 对照、评估与真实结果引用。

每次完成实验后移入已验证经验并关联证据；失败经验同样保留。
