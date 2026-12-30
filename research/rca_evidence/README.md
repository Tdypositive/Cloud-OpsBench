# 微服务根因诊断研究 · CDEA 与 ASRS

[当前任务与下一步](RESEARCH_ROADMAP.md#当前任务) · [研究总方案](RESEARCH_PLAN.md) · [算法设计](ALGORITHM_DESIGN.md) · [研究经验库](lessons/README.md) · [历史实验索引](archive/INDEX.md)

研究分两步进行。先比较原始 Agent 和加入 CDEA 的 Agent，检验关键证据能否更早取得、诊断准确率能否提高。再固定 CDEA，检验 ASRS 能否减少过早提交与过度调查。当前处于开发验证阶段，正式样本、配置与算法版本尚未冻结。

## 从代码看诊断过程

从 [原生 Agent 接入口](runtime/native_treatment.py) 的 `execute` 开始，先看实验开关，再跟踪一条工具回执从进入证据账本到改变下一步检查的过程。

| 问题 | 代码入口 |
| --- | --- |
| 工具返回后，哪些证据和缺口发生变化 | [证据账本](runtime/state/evidence_ledger.py) · [在线状态](runtime/state/cdea_online_state.py) · [缺口更新](runtime/state/cdea_lifecycle.py) |
| CDEA v3 怎么产生建议和补查 | [建议生成](runtime/acquisition/cdea_integrated.py) · [动作筛选](runtime/acquisition/cdea_actions.py) · [按需补查](runtime/acquisition/cdea_supplement.py) |
| ASRS 怎么判断能否提交 | [停止入口](runtime/stopping/asrs.py) · [候选判定](runtime/stopping/asrs_decision.py) · [停止动作](runtime/stopping/asrs_stop.py) |
| 算法怎样影响原始 Agent | [原生接入](runtime/native_treatment.py) · [调查进度](runtime/integration/native_progress.py) · [停止后续处理](runtime/integration/native_stop_recovery.py) |

[运行代码指南](runtime/README.md) · [实际调用与依赖](audits/README.md#运行时调用审计) · [测试命令](tests/README.md) · [离线复算](audits/README.md) · [历史预检](preflight/README.md)

## 从哪里开始

| 想了解什么 | 阅读入口 |
| --- | --- |
| 接下来做什么，哪些结论尚未验证 | [研究路线与验收](RESEARCH_ROADMAP.md) |
| 如何选择检查、判断何时停止 | [算法设计](ALGORITHM_DESIGN.md) · [领域知识边界](DOMAIN_KNOWLEDGE.md) |
| 如何设计对照、隔离样本和核算失败 | [实验协议](EXPERIMENT_PROTOCOL.md) · [泛化协议](GENERALIZATION_PROTOCOL.md) · [暴露台账](EXPOSURE_INVENTORY.md) |
| 如何接入原始 Agent | [运行入口](runtime/run_agent.py) · [原生实验封装](runtime/native_treatment.py) · [运行代码](runtime/) |
| 真实 LLM 实验后如何复盘 | [逐请求核查标准与模板](experiments/TRACE_REVIEW.md) · [第 119 阶段完整轨迹分析](experiments/results/REVIEW119.md) |
| 如何复算和追溯实验 | [离线分析](audits/) · [执行预检](preflight/) · [实验记账](accounting/) · [早期试点](pilots/) |

## 实验数据与配置

| 用途 | 入口 |
| --- | --- |
| 查实验统计、复算结果 | [数据索引](experiments/README.md) · [结果文件](experiments/results/) |
| 查领域规则、工具能力和观测约束 | [配置目录](configs/) · [领域知识边界](DOMAIN_KNOWLEDGE.md) |
| 查旧批次的执行依据 | [历史授权](archive/authorizations/) · [旧试点协议](archive/native_pilots/semantic_pilot_protocol.json) |

## 文档索引

- 按研究问题查阅[历史实验索引](archive/INDEX.md)，按时间查阅[阶段记录](archive/STAGES.md)。
- 查阅 [CDEA 验收记录](archive/CDEA_VALIDATION.md)，核对代码接入、离线回放与真实模型结果。
- 复现旧版时，使用[历史版本说明](archive/early_research/README_v3.1.md)和各实验的冻结提交。历史文件中的“下一步”和批次授权仅适用于当时的记录。

## 维护约定

日常进度更新[研究路线](RESEARCH_ROADMAP.md)。算法或评测方法改变时，同步更新对应设计或协议。需要独立留存的方案和报告按阶段放入 `archive/stages/`，并在[历史实验索引](archive/INDEX.md)登记。统计结果存入 `experiments/results/`，运行配置存入 `configs/`。历史授权只用于追溯，不能用于启动实验。
