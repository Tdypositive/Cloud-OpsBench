# 实验数据与复算

[研究首页](../README.md) · [历史实验索引](../archive/INDEX.md) · [全部结果文件](results/)

左列链接到实验说明，右列链接到原始统计文件。各阶段的样本、指标与模型设置可能不同，比较前请先核对对应协议。

## 真实模型实验结束后

按[完整轨迹复盘标准与记录模板](TRACE_REVIEW.md)逐次核验，按批登记结论和数据入口。第 119 阶段可对照[逐请求分析与回执来源更正](results/REVIEW119.md)、[两轮汇总](results/CROSSOVER119.json)和[归档核验程序](../audits/analysis/review119.py)。新进度统一更新[研究路线](../RESEARCH_ROADMAP.md)。

## 代码使用情况

[运行时调用审计](../audits/README.md#运行时调用审计) · [逐模块清单](results/runtime_inventory.csv) · [函数覆盖统计](results/runtime_usage.json)

## 本地复算

从仓库根目录执行以下命令，可用 Python 3.11 标准库复算第 100–103 阶段的七份汇总。脚本只读本地文件，不发起模型请求。

```bash
for script in research/rca_evidence/audits/aggregate*.py; do
  python -B "$script" || exit 1
done
```

## 第 101 阶段起

| 实验说明 | JSON 数据 |
| --- | --- |
| [第 127 阶段 · 历史证据使用](../archive/stages/101-150/USE127.md) · [复算](../audits/analysis/use127.py) | [34 条轨迹与 60 个回执位置](results/USE127.json) |
| [第 128 阶段 · 具名 Pod 查询与状态依据](../archive/stages/101-150/OBJECT128.md) · [复算](../audits/analysis/object128.py) | [历史 128 次、第 119 阶段另 17 次及状态对照](results/OBJECT128.json) |
| [第 129 阶段 · 清单范围与出现时机](../archive/stages/101-150/COVERAGE129.md) · [复算](../audits/analysis/coverage129.py) | [161 个脱敏输入与 1,233 个历史投影](results/COVERAGE129.json) |
| [第 130 阶段 · 下游对象与核查时机](../archive/stages/101-150/TIMING130.md) · [复算](../audits/analysis/timing130.py) | [两组时机记录与 19 个对照](results/TIMING130.json) |
| [第 131 阶段 · 清单范围单步对照设计](../archive/stages/101-150/PANEL131.md) · [复算](../audits/analysis/panel131.py) | [10 个案例、40 个模拟请求位置](results/PANEL131.json) |
| [第 131.1 阶段 · 真实下一步与 40 条复盘](../archive/stages/101-150/PANEL131_RESULTS.md) · [复算](../audits/analysis/score131.py) | [配对、状态、用量和结算关联](results/PANEL131_LIVE.json) |
| [第 132 阶段 · 清单、状态和下一步建议](../archive/stages/101-150/STATE132.md) · [复算](../audits/analysis/state132.py) | [40 个位置、11 组构造对照、119 实录核查](results/STATE132.json) |
| [第 126 阶段 · 未知回执的输入对照](../archive/stages/101-150/SCOPE126.md) · [复算](../audits/analysis/scope126.py) | [161 条历史输入与 948 组快照对照](results/SCOPE126.json) |
| [第 125 阶段 · 前置检查价值](../archive/stages/101-150/PREREQ125.md) · [复算](../audits/analysis/prereq125.py) | [7 个历史位置与另 34 个开发案例](results/PREREQ125.json) |
| [第 124 阶段 · 建议到取证](../archive/stages/101-150/OFFERS124.md) · [复算](../audits/analysis/offers124.py) | [14 项建议、2 次补查和 29 次让行](results/OFFERS124.json) |
| [第 123 阶段 · 回执来源与不确定性](../archive/stages/101-150/RECEIPT123.md) · [复算](../audits/analysis/receipt123.py) | [115 条回执与 948 组离线对照](results/RECEIPT123.json) |
| [第 119.2 阶段 · 反序复验](../archive/CDEA_VALIDATION.md#第-1192-阶段-反序复验与两轮结果) · [复算](../audits/aggregate_paired119.py) | [第二轮](results/NATIVE119_2.json) · [两轮统计](results/CROSSOVER119.json) |
| [第 119.1 阶段 · 首轮真实配对](../archive/CDEA_VALIDATION.md#第-1191-阶段-原始-agent-与-cdea-首轮真实配对) · [汇总复算](../audits/aggregate_paired119.py) | [NATIVE119_1](results/NATIVE119_1.json) |
| [第 119 阶段 · 开发版冻结与配对预检](../archive/CDEA_VALIDATION.md#第-119-阶段-开发版冻结与两轮配对预检) | [PAIRED119](results/PAIRED119.json) |
| [第 118 阶段 · 三组原生入口回放](../archive/CDEA_VALIDATION.md#第-118-阶段-三组原生入口回放与多步取证) | [NATIVE118](results/NATIVE118.json) |
| [第 116 阶段 · 在线状态与模型输入](../archive/CDEA_VALIDATION.md#在线状态与模型输入核查) | [STATE_DELIVERY116](results/STATE_DELIVERY116.json) |
| [候选动作生成与诊断增量](../archive/CDEA_VALIDATION.md#cdea-0353-至-0355-候选动作生成) | [PROPOSALS115](results/PROPOSALS115.json) |
| [第 112–114 阶段 · 机制关联、节点检查与动作来源](../archive/CDEA_VALIDATION.md) | [GENERATION114](results/GENERATION114.json) · [LINKAGE112](results/LINKAGE112.json) · [NODE_PREFIX113](results/NODE_PREFIX113.json) |
| [CDEA-03.3.5 · 动态排序改变了哪一步？](../archive/stages/101-150/RANKING111.md) | [RANKING111](results/RANKING111.json) |
| [CDEA-03.3.3 · 补齐机制证据后，能否区分根因？](../archive/stages/101-150/DISCRIMINATION110.md) | [DISCRIMINATION110](results/DISCRIMINATION110.json) |
| [CDEA-03.3.2 · 优先级继承能改变哪一步？](../archive/stages/101-150/INHERITANCE109.md) | [INHERITANCE109](results/INHERITANCE109.json) |
| [CDEA-03.3.1 · 哪些前置查询可以提前识别？](../archive/stages/101-150/DEPENDENCIES108.md) | [COMBINATION108](results/COMBINATION108.json) · [IDENTITY108](results/IDENTITY108.json) |
| [CDEA-03.2 · 只看当步收益会漏掉哪些证据？](../archive/stages/101-150/SELECTIVE107.md) | [FIXED107](results/FIXED107.json) · [SELECTIVE107](results/SELECTIVE107.json) |
| [第 103.1–103.2 阶段 · 已有证据能否复用，第一步补查有什么用？](../archive/stages/101-150/EVIDENCE_REUSE103.md) | [DEPENDENCY103](results/DEPENDENCY103.json) · [EVIDENCE_REUSE103](results/EVIDENCE_REUSE103.json) |
| [103.3 · CDEA 能提前识别有价值的前置检查吗？](../archive/stages/101-150/FORECAST103.md) | [FORECAST103](results/FORECAST103.json) · [FORECAST_PAIRS103](results/FORECAST_PAIRS103.json) |
| [第 102 阶段 · 选完症状，证据缺口还在吗？](../archive/stages/101-150/SYMPTOM_TRANSITIONS.md) | [SYMPTOM_CARRY102](results/SYMPTOM_CARRY102.json) · [SYMPTOM_HISTORY102](results/SYMPTOM_HISTORY102.json) · [SYMPTOM_PANEL102](results/SYMPTOM_PANEL102.json) · [SYMPTOM_RECEIPTS102](results/SYMPTOM_RECEIPTS102.json) |
| [第 101.1–101.3 阶段 · 提醒漏在哪一步？](../archive/stages/101-150/GAP_DECISION_RESULTS.md) | [GAP_AUDIT101](results/GAP_AUDIT101.json) · [GAP_PAIRS101](results/GAP_PAIRS101.json) · [GAP_RECEIPTS101](results/GAP_RECEIPTS101.json) |
| [第 101.4 阶段 · 解释检查价值后，模型多拿到了多少证据？](../archive/stages/101-150/GAP_PANEL_RESULTS.md) | [GAP_PANEL_RESULTS](results/GAP_PANEL_RESULTS.json) |

## 第 81–100 阶段

| 实验说明 | JSON 数据 |
| --- | --- |
| [第 100.1 阶段 · 有哪些在线证据真正进入了模型输入？](../archive/stages/051-100/STATE_GUIDANCE.md) | [STATE_GUIDANCE](results/STATE_GUIDANCE.json) |
| [第 100.3 阶段 · 状态摘要对完整诊断的影响](../archive/stages/051-100/STATE_ONLINE_RESULTS.md) | [STATE_ONLINE_RESULTS](results/STATE_ONLINE_RESULTS.json) |
| [第 100.2 阶段 · 证据状态摘要是否改变了模型的下一步？](../archive/stages/051-100/STATE_PANEL_RESULTS.md) | [STATE_PANEL_RESULTS](results/STATE_PANEL_RESULTS.json) |
| [第 99 阶段 · CDEA 什么时候值得再提醒一次？](../archive/stages/051-100/PENDING_CHECKS.md) | [PENDING_CHECKS](results/PENDING_CHECKS.json) |
| [第 98 阶段 · 调查快结束时，CDEA 还能补到什么？](../archive/stages/051-100/MISSED_EVIDENCE.md) | [MISSED_EVIDENCE](results/MISSED_EVIDENCE.json) |
| [第 97 阶段 · CDEA 推荐的检查，Agent 自己会查吗？](../archive/stages/051-100/GENERAL_EVIDENCE.md) | [GENERAL_EVIDENCE](results/GENERAL_EVIDENCE.json) |
| [第 96 阶段 · 服务地址比较与两段调用的区分](../archive/stages/051-100/SERVICE_ADDRESS.md) | [SERVICE_ADDRESS](results/SERVICE_ADDRESS.json) |
| [第 94 阶段｜新版 CDEA 的首次真实配对实验](../archive/stages/051-100/INTEGRATED_NATIVE.md) | [INTEGRATED_NATIVE](results/INTEGRATED_NATIVE.json) |
| [第 93 阶段｜CDEA 如何在调查过程中提供帮助](../archive/stages/051-100/INTEGRATED_GUIDANCE.md) | [INTEGRATED_GUIDANCE](results/INTEGRATED_GUIDANCE.json) |
| [第 92 阶段 · 调度约束重叠](../archive/STAGES.md) | [PLACEMENT_SETS](results/PLACEMENT_SETS.json) |
| [第 91 阶段｜证据相同，为什么首选不同？](../archive/stages/051-100/PLACEMENT_NOTICE.md) | [PLACEMENT_NOTICE](results/PLACEMENT_NOTICE.json) |
| [第 90 阶段｜解除节点禁调后，调度问题还会存在吗？](../archive/stages/051-100/PLACEMENT_GAPS.md) | [PLACEMENT_GAPS](results/PLACEMENT_GAPS.json) |
| [第 89 阶段｜哪些补查能帮助区分竞争根因？](../archive/stages/051-100/EVIDENCE_CONTRAST.md) | [EVIDENCE_CONTRAST](results/EVIDENCE_CONTRAST.json) |
| [第 88 阶段｜哪些错例缺证据，哪些拿到证据仍会选错？](../archive/stages/051-100/EVIDENCE_REPLAY.md) | [EVIDENCE_REPLAY](results/EVIDENCE_REPLAY.json) |
| [第 87 阶段 · 何时建议检查工作负载副本？](../archive/stages/051-100/CONTROLLER_TIMING.md) | [CONTROLLER_TIMING](results/CONTROLLER_TIMING.json) |
| [第 86 阶段 · 哪些证据能区分 Pod 创建失败的原因？](../archive/stages/051-100/CREATION_RIVALS.md) | [CREATION_RIVALS](results/CREATION_RIVALS.json) |
| [第 85 阶段 · 哪些补查可以省，哪些会丢证据？](../archive/stages/051-100/SUGGESTION_PURPOSE.md) | [SUGGESTION_PURPOSE](results/SUGGESTION_PURPOSE.json) |
| [第 84 阶段 · 调度限制的变化时间能从快照中取得吗？](../archive/stages/051-100/PLACEMENT_SOURCES.md) | [PLACEMENT_SOURCES](results/PLACEMENT_SOURCES.json) |
| [第 83 阶段 · 节点事件能区分两个调度解释吗？](../archive/stages/051-100/PLACEMENT_CONTRAST.md) | [PLACEMENT_CONTRAST](results/PLACEMENT_CONTRAST.json) |
| [第 82 阶段 · 哪些候选可以交给原始 Agent？](../archive/stages/051-100/CANDIDATE_CONTEXT.md) | [CANDIDATE_CONTEXT](results/CANDIDATE_CONTEXT.json) |
| [第 81 阶段 · CDEA 给出建议后，Agent 实际查了什么？](../archive/stages/051-100/GAP_GUIDANCE_NATIVE.md) | [GAP_GUIDANCE_NATIVE](results/GAP_GUIDANCE_NATIVE.json) |

## 第 80 阶段及以前

| 实验说明 | JSON 数据 |
| --- | --- |
| [第 80 阶段 · 让 CDEA 按证据缺口建议下一步](../archive/stages/051-100/GAP_GUIDANCE.md) | [GAP_GUIDANCE](results/GAP_GUIDANCE.json) |
| [第 79 阶段 · 全程统一格式提醒后，静默 CDEA 是否改善诊断？](../archive/stages/051-100/QUIET_NATIVE.md) | [QUIET_NATIVE](results/QUIET_NATIVE.json) |
| [第 78 阶段 · 答案已经正确，为什么提交仍然失败？](../archive/stages/051-100/QUIET_RECOVERY.md) | [QUIET_RECOVERY](results/QUIET_RECOVERY.json) |
| [第 77 阶段 · 选症状后再展示一次证据，首选诊断有变化吗？](../archive/stages/051-100/QUIET_CONTINUATION.md) | [QUIET_CONTINUATION](results/QUIET_CONTINUATION.json) |
| [第七十七阶段 · 症状选择后还能看到原证据吗](../archive/stages/051-100/QUIET_CONTINUATION_PLAN.md) | [QUIET_CONTINUATION_REPLAY](results/QUIET_CONTINUATION_REPLAY.json) |
| [第 76 阶段 · 同一份提交前历史，新增调度证据能否纠错](../archive/stages/051-100/QUIET_DECISION.md) | [QUIET_DECISION](results/QUIET_DECISION.json) |
| [第 75 阶段 · 静默 CDEA 的真实配对实验](../archive/stages/051-100/QUIET_PLACEMENT.md) | [QUIET_PLACEMENT](results/QUIET_PLACEMENT.json) |
| [第 74 阶段 · 哪些新证据值得交给 Agent](../archive/stages/051-100/PREFIX_HANDOFF.md) | [PREFIX_HANDOFF](results/PREFIX_HANDOFF.json) |
| [第七十三阶段 · 保留原查询的代价和错选对象的两种来源](../archive/stages/051-100/PREFIX_HORIZON.md) | [PREFIX_HORIZON](results/PREFIX_HORIZON.json) |
| [第七十二阶段 · 控制器创建失败证据能否从原轨迹取到](../archive/stages/051-100/PREFIX_CREATION.md) | [PREFIX_CREATION](results/PREFIX_CREATION.json) |
| [第七十一阶段 · 从原首稿对象错误的反例回查候选来源](../archive/stages/051-100/OBJECT_TRAJECTORY.md) | [OBJECT_TRAJECTORY](results/OBJECT_TRAJECTORY.json) |
| [第七十阶段 · 节点和应用为何被混为同一诊断对象](../archive/stages/051-100/THREE_ARM_LINEAGE.md) | [THREE_ARM_LINEAGE](results/THREE_ARM_LINEAGE.json) |
| [第六十九阶段 · C 组超时与同文复测](../archive/stages/051-100/THREE_ARM_LATENCY.md) | [THREE_ARM_LATENCY](results/THREE_ARM_LATENCY.json) |
| [第六十八阶段 · 三组主实验续批和对象、机制错误](../archive/stages/051-100/THREE_ARM_CONTINUATION.md) | [THREE_ARM_CONTINUATION](results/THREE_ARM_CONTINUATION.json) |
| [第六十七阶段 · 联合约束能否区分根因候选](../archive/stages/051-100/THREE_ARM_AMBIGUITY.md) | [THREE_ARM_AMBIGUITY](results/THREE_ARM_AMBIGUITY.json) |
| [第六十六阶段 · 三组主实验中断与已结算结果](../archive/stages/051-100/THREE_ARM_MAIN_RESULTS.md) | [THREE_ARM_MAIN_RESULTS](results/THREE_ARM_MAIN_RESULTS.json) |
| [第六十五阶段 · 三组开发对照与首稿核查](../archive/stages/051-100/THREE_ARM_RESULTS.md) | [THREE_ARM_FREEZE](results/THREE_ARM_FREEZE.json) · [THREE_ARM_HISTORY](results/THREE_ARM_HISTORY.json) |
| [第六十四阶段 · 证据能否回答原定检查问题](../archive/stages/051-100/EVIDENCE_BINDING_RESULTS.md) | [EVIDENCE_BINDING_RESULTS](results/EVIDENCE_BINDING_RESULTS.json) |
| [第六十三阶段 · 节点事件方向和取证范围](../archive/stages/051-100/EVENT_COVERAGE_RESULTS.md) | [EVENT_COVERAGE_RESULTS](results/EVENT_COVERAGE_RESULTS.json) |
| [第六十二阶段 · 联合约束和事件变化能否分别举证](../archive/stages/051-100/BLIND_EVENT_EVIDENCE.md) | [BLIND_EVENT_EVIDENCE](results/BLIND_EVENT_EVIDENCE.json) |
| [第六十一阶段 · 重复纠正、退化与证据引用](../archive/stages/051-100/BLIND_EVENT_MECHANISMS.md) | [BLIND_EVENT_MECHANISMS](results/BLIND_EVENT_MECHANISMS.json) |
| [第六十阶段 · 交叉复测较早事件对首选的影响](../archive/stages/051-100/BLIND_EVENT_REPEAT_RESULTS.md) | [BLIND_EVENT_REPEAT_RESULTS](results/BLIND_EVENT_REPEAT_RESULTS.json) |
| [第五十九阶段 · 较早事件对根因首选的影响](../archive/stages/051-100/BLIND_EVENT_RESULTS.md) | [BLIND_EVENT_RESULTS](results/BLIND_EVENT_RESULTS.json) |
| [第五十八阶段 · 节点事件、证据引用与首选变化](../archive/stages/051-100/BLIND_EVENT_ATTRIBUTION.md) | [BLIND_EVENT_ATTRIBUTION](results/BLIND_EVENT_ATTRIBUTION.json) |
| [第五十五阶段 · CDEA 节点事件的配对盲评结果](../archive/stages/051-100/BLIND_FACTORS_RESULTS.md) | [BLIND_FACTORS_RESULTS](results/BLIND_FACTORS_RESULTS.json) |
