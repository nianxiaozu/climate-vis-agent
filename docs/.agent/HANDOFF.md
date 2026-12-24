# HANDOFF.md — 最近一次上下文交接

> H-006，2026-12-23，对应 S-006，任务 B2-01 复核重构。

用户授权前后端重构，重点是后端。已完成并自测，未提交，等待验收。恢复时先核对 Git 状态、STATE 和 TODO。新增的 selection.py、serialization.py、nodes.py、derived_cache.py、conftest.py 均为本次实现的一部分。.DS_Store 仅从索引移除，保留本地副本。

后端 69 项、前端 74 项测试通过，构建成功，主包体积仍有警告。初次尝试离线重建锁文件时本机缺少部分索引。直接引用锁内已有的 cftime 和 pandas，更新根项目依赖声明后通过 uv lock --check --offline，未升级包版本。

查阅 README 的调用链、D-026 和 E-008。保留 v1 默认坐标别名、无权重空间平均与纯切片不缓存的行为。不要复用旧版派生结果，勿移动正在使用的 DataNode 目录。多进程共享写入和大数据压力测试尚未验证。
