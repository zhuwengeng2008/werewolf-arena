# 数据、隐私与研究边界

公开的数据分三类：

1. `data/latest_anonymized/` — 来源于真实比赛的 **结构化匿名票向与我方离线结果**，不含语音和原始发言，不含真实对手身份。仍然需要原平台数据发布权审查。
2. `data/historical/` — 冻结研究报告的**聚合指标**，不包含原始房间 ID 或逐局轨迹。历史结果不能据此完整重新复算。
3. `evidence/v33/bench/`、`evidence/v33/targeted/` 等 — 本地裁判生成的**模拟游戏**证据，与真实比赛严格区分。

`evidence/v33/field/` 已替换成 24 条明确标记为 synthetic 的公共夹具；其中的 calibration.rates 来自原始历史模型，不能声称在该合成数据上重新训练。`evidence/v33/replay/report.json` 只保留历史总计；原始 126 个公开投票前缀中的真实发言和房间 ID 均不在公开候选包内。

**禁止**把 `offline_labels.jsonl` 的结果、其他人的身份或最终选票直接注入推断时刻的策略输入；这会发生未来信息泄漏。按整局隔离评估，使用独立未触及的种子与来源做最终测试；本次展示的时间划分不属于严格未见盲测。

正式 GitHub 发布前，请核实赛事日志的二次传播政策、其他 Agent 和 SDK 源码的第三方授权；若不能确认，先从仓库中移除 `data/latest_anonymized/` 和有权属争议的 fixtures，再发布。

**V3.2 privacy cleanup:** Historical raw `v32/evidence/history_v31/`, `references/`, and `runs/` directories were excluded. The V3.2 synthetic final-results folder was retained. `v32/tests/fixtures/field_*` is a synthetic 10-example substitute; model.train_rooms IDs were anonymized while historical numeric rates were retained for compatibility. This also breaks byte identity with the original V3.2 training evidence.
