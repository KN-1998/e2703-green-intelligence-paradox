# E2705 · The Green Intelligence Paradox

NYC 311 三类服务的建模研究：区分真实问题与登记量，再在相同服务边界下比较 AI 方案的能源、碳、水与覆盖。当前为 **v0.12 供热接入旁证与分层缺测审计**，不是实地效果或采购预测。

- [建模移交与委员会简报底稿](docs/建模移交与委员会简报底稿.md)：建议、撤回条件、五问对数与首个共同复算节点。
- [建模完整版](docs/建模完整版.md)：五问、原式与改造、历史基线、条件阈值、分期策略和失败域。
- [v0.11 社区登记对码与采证设计](research/社区公平与分期重放_v0.11.md)：36 格行政分母对账，区分社区区、联合利益区、未指定及未知；登记不是需求或服务结果。[v0.10 分期重放](research/社区公平与分期重放_v0.10.md)的 39 个决策节点与 234 条分层容量明细不变。
- [独立服务证据协议](research/独立服务证据协议_v0.11.md)：先抽真实事件，再独立裁定义务与实体结果；给 `event_service` 定义入证规则，尚无实地干预数据。
- [v0.12 供热接入旁证与分层缺测](research/住房供热接入与分层缺测_v0.12.md)：独立调查分母、加权缺测界及分层反例；非同期处置率。
- [独立供热证据与抽样验收](research/独立供热证据与抽样验收_v0.9.md)：2023 NYCHVS 调查定义、不能用来计算的比率与独立评估办法。
- [现场处置与部署闸门](research/现场处置与部署闸门_v0.8.md)：行政结果与物理活动分账、同址多户、五项证据缺口；现阶段不放行。
- [链路核验与试点闸门](research/链路核验与试点闸门_v0.7.md)：311 登记键、HPD 投诉/问题对应关系、独立服务审计和可证扩张范围。
- [联合压力参数及假设](research/联合压力参数.md)：所有测试输入、来源、算例和撤回条件。
- [早期文献检索与原式摘记](research/资料检索与证据.md) · [历年获奖作品节选研读](research/专题补证与获奖作品_v0.5.md) · [历史试采](research/历史数据试采.md)。现行公式、参数适用范围及引用位置见《建模完整版》。

```text
python research/e2705_v05_checks.py
python research/e2705_joint_checks.py
python research/e2705_evidence_checks.py
python research/e2705_dispatch_checks.py
python research/e2705_community_audit.py
python research/e2705_pathway.py
python research/e2705_boundary_audit.py
python research/e2705_heat_contact.py
```

上述八项只用 Python 标准库，可独立复算，无需任何账户或原始附件。历史试采与链路审计脚本另需本地 API 归档（`research/pilot/`），公开版不含原响应、行键或题面。外部原始论文、数据与法规模型的引用不改变原许可。远端已有仓库名称沿用 e2703，本题本地编号 E2705。


从公开数据状态重建三张结果表（可将输出指向临时目录；Windows 若 `python` 无法启动，改用 `py`）：

```text
python research/e2705_community_audit.py --coverage results/community_coverage_v10.csv
python research/e2705_pathway.py --write results/pathway_v10.csv results/manual_capacity_v10.csv
```

上述社区命令重建 v0.10 冻结提交里的缺档夹具。12 月 10 日的实取快照另存[对账表](results/nyc311_community_2024_20261210/coverage.csv)，36 格均与冻结登记总数一致。可用 `--archive` 指定月度归档、`--require-complete` 对账，并用 `--coverage` 和 `--detail` 输出结果。v0.11 对码程序可用 `python research/e2705_boundary_audit.py --require-valid --out-dir <临时目录>` 重建五张辖区审计表。仅核文本标签到 26c 代码，不验证事件地址、历史区界或独立服务分母。路径表的 `tested_active_envelope` 记录合成决策标签，`h_added_slots_to_clear_deficits` 记录清除人工容量赤字所需的槽数。
