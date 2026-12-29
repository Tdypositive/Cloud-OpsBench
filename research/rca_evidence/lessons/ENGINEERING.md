# 工程与运行路径

[经验索引](README.md) · [实验前检查清单](CHECKLIST.md)

## 12 核实实际执行路径

**A 级** · [运行时调用审计](../audits/README.md) · [逐函数统计](../experiments/results/runtime_usage.json)

> 在进行算法优化、消融实验和效果分析前，应核实实际执行入口、配置开关、关键函数调用及最终行为变化。不能仅凭文件名称、模块导入关系或代码存在来认定算法功能已经启用。

**实验记录**　实测版本 `70f6814` 的 136 条 v3 独立回放中，`cdea_integrated.decide` 和共享的 `asrs_snapshot.evaluate_snapshot_candidates` 均覆盖 136 条轨迹。`cdea.select`、`asrs_decision.decide` 和 `asrs_stop.choose` 均未调用。每条轨迹对每个函数至多计一次。

**检查方法**　记录版本、入口和开关，分别追踪建议生成、评分、实际执行及提交控制。开关两侧对照关键函数与最终动作，区分共享证据判断与 ASRS 停止决策。

**适用边界**　某批未调用的函数可能服务于其他入口。入口、配置或模块迁移后重新追踪，不能据一次未命中认定模块废弃。
