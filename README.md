# E2705 · The Green Intelligence Paradox

NYC 311 三类服务的建模研究：区分真实问题与登记量，再在相同服务边界下比较 AI 方案的能源、碳、水与覆盖。当前为 **v0.8 历史锚点、现场处置与五项部署闸门**，不是实地效果或采购预测。

- [建模完整版](docs/建模完整版.md)：五问、原式与改造、历史基线、条件阈值、分期策略和失败域。
- [现场处置与部署闸门](research/现场处置与部署闸门_v0.8.md)：行政结果与物理活动分账、同址多户、五项证据缺口；现阶段不放行。
- [链路核验与试点闸门](research/链路核验与试点闸门_v0.7.md)：311 登记键、HPD 投诉/问题对应关系、独立服务审计和可证扩张范围。
- [联合压力参数及假设](research/联合压力参数.md)：所有测试输入、来源、算例和撤回条件。
- [原式证据](research/资料检索与证据.md) · [历年获奖作品节选研读](research/专题补证与获奖作品_v0.5.md) · [历史试采](research/历史数据试采.md)。

```text
python research/e2705_v05_checks.py
python research/e2705_joint_checks.py
python research/e2705_evidence_checks.py
python research/e2705_dispatch_checks.py
```

上述四项只用 Python 标准库，可独立复算，无需任何账户或原始附件。历史试采与链路审计脚本另需本地 API 归档（`research/pilot/`），公开版不含原响应、行键或题面。外部原始论文、数据与法规模型的引用不改变原许可。远端已有仓库名称沿用 e2703，本题本地编号 E2705。
