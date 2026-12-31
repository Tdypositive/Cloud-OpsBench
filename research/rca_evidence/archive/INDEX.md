# 历史实验索引

[研究首页](../README.md) · [当前任务](../RESEARCH_ROADMAP.md#当前任务) · [阶段记录](STAGES.md) · [旧版复现说明](early_research/README_v3.1.md)

这里保留各阶段当时的实验设计、结果和局限。研究进度与后续安排以[研究路线](../RESEARCH_ROADMAP.md)为准。

| 查找方式 | 目录 |
| --- | --- |
| 按阶段编号 | [001–050](stages/001-050/) · [051–100](stages/051-100/) · [101–150](stages/101-150/) |
| 按算法 | [CDEA 取证](cdea/) · [ASRS 停止与复核](asrs/) · [CDEA 验收记录](CDEA_VALIDATION.md) |
| 按实验版本 | [早期方案](early_research/) · [真实模型试点与协议](native_pilots/) · [旧版研究方案](early_research/RESEARCH_PLAN_v3.1.md) · [预实验清单](../pilots/README.md) |
| 按复现要求 | [历史执行协议](native_pilots/LIVE_EXPERIMENT_PROTOCOL.md) · [旧原型清理记录](early_research/CLEANUP.md) · [原始轨迹保留要求](early_research/RAW_TRACE_RETENTION.md) |

[实验数据与复算入口](../experiments/README.md) · [已归档的批次授权](authorizations/) · [语义试点协议](native_pilots/semantic_pilot_protocol.json)

[早期审计记录](reports/) · [按阶段查找复算代码](../audits/README.md)

## 文档索引

| 研究问题 | 计划与证据 |
| --- | --- |
| 历史回答如何使用清单、日志与连接失败 | [第 127 阶段旧提示复原和人工判读](stages/101-150/USE127.md) · [逐轨迹数据](../experiments/results/USE127.json) |
| 如何区分 Pod 名称、状态、控制器与清单覆盖 | [第 128 阶段对象来源核查](stages/101-150/OBJECT128.md) · [逐项对照](../experiments/results/OBJECT128.json) |
| 清单范围说明能在哪一轮送达，是否覆盖误读当轮 | [第 129 阶段输入与时机对照](stages/101-150/COVERAGE129.md) · [逐项对照](../experiments/results/COVERAGE129.json) |
| 何时能从日志定位服务并确认后端状态 | [第 130 阶段时机比较](stages/101-150/TIMING130.md) · [逐项核查](../experiments/results/TIMING130.json) |
| 如何检验清单范围说明会不会改变下一步有效取证 | [第 131 阶段实验设计](stages/101-150/PANEL131.md) · [冻结顺序与离线复算](../experiments/results/PANEL131.json) |
| 一句说明能否帮助模型发现遗漏副本，哪些路径退化 | [第 131.1 阶段真实结果与逐次复盘](stages/101-150/PANEL131_RESULTS.md) · [40 条记录](../experiments/results/PANEL131_LIVE.json) |
| 副本不足为何未写入事实却仍可产生详情建议 | [第 132 阶段证据状态审查](stages/101-150/STATE132.md) · [投影与边界检查](../experiments/results/STATE132.json) |
| 证据标为未知时，模型能收到什么限制 | [第 126 阶段固定输入对照](stages/101-150/SCOPE126.md) · [提示差异及边界检查](../experiments/results/SCOPE126.json) |
| 哪些前置动作值得优先执行 | [第 125 阶段清单与后端对照](stages/101-150/PREREQ125.md) · [逐位置数据](../experiments/results/PREREQ125.json) |
| 建议为什么没有转成自动补查 | [第 124 阶段逐项核查](stages/101-150/OFFERS124.md) · [配对与让行明细](../experiments/results/OFFERS124.json) |
| 工具返回失败时，模型能知道记录缺失吗 | [第 123 阶段回执来源与不确定性](stages/101-150/RECEIPT123.md) · [逐回执数据](../experiments/results/RECEIPT123.json) |
| 第 119 阶段真实输入输出和介入怎样影响诊断 | [第 122 阶段逐请求复盘与回执来源复查](../experiments/results/REVIEW119.md) · [复盘标准](../experiments/TRACE_REVIEW.md) |
| 两轮交叉验证表现如何 | [第 119.2 阶段反序复验](CDEA_VALIDATION.md#第-1192-阶段-反序复验与两轮结果) · [两轮统计](../experiments/results/CROSSOVER119.json) |
| 首轮真实诊断是否改善 | [第 119.1 阶段原始 Agent 与 CDEA](CDEA_VALIDATION.md#第-1191-阶段-原始-agent-与-cdea-首轮真实配对) · [逐例统计](../experiments/results/NATIVE119_1.json) |
| 哪些开发案例和版本已冻结 | [第 119 阶段配对预检](CDEA_VALIDATION.md#第-119-阶段-开发版冻结与两轮配对预检) · [两轮原生计划](../experiments/results/PAIRED119.json) |
| 三组输入如何分歧，哪些前置检查未执行 | [第 118 阶段原生回放](CDEA_VALIDATION.md#第-118-阶段-三组原生入口回放与多步取证) · [逐轨迹计数](../experiments/results/NATIVE118.json) |
| 原生实验入口如何启用、核验和计入补查 | [第 117 阶段离线演练](CDEA_VALIDATION.md#第-117-阶段-原生实验入口与回执校验) |
| 证据在状态里和在模型输入中有何区别 | [第 116 阶段交付核查](CDEA_VALIDATION.md#在线状态与模型输入核查) · [逐轨迹计数](../experiments/results/STATE_DELIVERY116.json) |
| 新来源是提前查询还是发现遗漏证据 | [03.5.3–5 候选生成](CDEA_VALIDATION.md#cdea-0353-至-0355-候选动作生成) · [离线数据](../experiments/results/PROPOSALS115.json) |
| 模型实际执行的动作有多少能提前生成 | [03.5.1–2 来源与历史行为](CDEA_VALIDATION.md#cdea-0351-与-0352-动作来源和历史模型行为) · [逐轨迹统计](../experiments/results/GENERATION114.json) |
| 节点检查如何交付给模型 | [03.4.1 生成与交付](CDEA_VALIDATION.md#cdea-0341-节点检查的生成与交付) · [回放统计](../experiments/results/NODE_PREFIX113.json) |
| 机制证据与因果关联还缺什么 | [03.4 机制与关联](CDEA_VALIDATION.md#cdea-034-机制与关联证据核查) · [核查统计](../experiments/results/LINKAGE112.json) |
| 动态排序能否改变选择，未决缺口是否有可排的动作 | [CDEA-03.3.5 动态排序复核](stages/101-150/RANKING111.md) · [分组与逐轨迹统计](../experiments/results/RANKING111.json) |
| 单次补查能否区分共同获支持的机制 | [CDEA-03.3.3 竞争解释与独立分支](stages/101-150/DISCRIMINATION110.md) · [位置与逐轨迹统计](../experiments/results/DISCRIMINATION110.json) |
| 继承优先级能否改变下一步选择 | [CDEA-03.3.2 固定候选集对照](stages/101-150/INHERITANCE109.md) · [候选与并列统计](../experiments/results/INHERITANCE109.json) |
| 哪些前置查询能提前识别，互补证据是否有顺序要求 | [CDEA-03.3.1 参数依赖与证据组合](stages/101-150/DEPENDENCIES108.md) · [参数来源复核](../experiments/results/IDENTITY108.json) · [组合与删除实验](../experiments/results/COMBINATION108.json) |
| 当步没变的判断会在以后改变吗 | [CDEA-03.2 选择性补查与延迟收益](stages/101-150/SELECTIVE107.md) · [固定动作逐轨迹结果](../experiments/results/FIXED107.json) |
| 前置动作是否有用，已有观测能否复用 | [103.1–2 复用与依赖](stages/101-150/EVIDENCE_REUSE103.md) · [103.3 计划](stages/101-150/FORECAST103_PLAN.md) · [离线结果](stages/101-150/FORECAST103.md) |
| 选择症状后丢失了哪些提示 | [102 真实回执与离线对照](stages/101-150/SYMPTOM_TRANSITIONS.md) |
| 缺口管理、动作排序与提示分别验证了什么 | [101 计划](stages/101-150/GAP_DECISION_PLAN.md) · [离线结果](stages/101-150/GAP_DECISION_RESULTS.md) · [101.4 计划](stages/101-150/GAP_PANEL_PLAN.md) · [真实单步结果](stages/101-150/GAP_PANEL_RESULTS.md) |
| 状态摘要是否改变下一步和完整诊断 | [100 计划](stages/051-100/STATE_GUIDANCE_PLAN.md) · [离线核查](stages/051-100/STATE_GUIDANCE.md) · [单步计划](stages/051-100/STATE_PANEL_PLAN.md) · [单步结果](stages/051-100/STATE_PANEL_RESULTS.md) · [完整计划](stages/051-100/STATE_ONLINE_PLAN.md) · [完整结果](stages/051-100/STATE_ONLINE_RESULTS.md) |

<details>
<summary>第 81–99 阶段 · 从检查建议到完整诊断</summary>

- CDEA 需要再次提醒吗，首次就采纳会怎样　[第九十九阶段](stages/051-100/PENDING_CHECKS.md)
- 调查快结束时遗漏了什么，哪些旧建议值得再检查　[第九十八阶段](stages/051-100/MISSED_EVIDENCE.md)
- 哪些检查 Agent 自己就会做，怎样避免不断加规则　[第九十七阶段](stages/051-100/GENERAL_EVIDENCE.md)
- 服务 6 如何复用已有配置，区分 DNS 报错与下游端口差异　[第九十六阶段](stages/051-100/SERVICE_ADDRESS.md)
- [95 判定边界](../ALGORITHM_DESIGN.md) · [94 配对计划](stages/051-100/INTEGRATED_NATIVE_PLAN.md) · [94 真实诊断](stages/051-100/INTEGRATED_NATIVE.md) · [93 集成回放](stages/051-100/INTEGRATED_GUIDANCE.md)
- [92 约束重叠数据](../experiments/results/PLACEMENT_SETS.json) · [91 提示交付](stages/051-100/PLACEMENT_NOTICE.md) · [90 竞争证据](stages/051-100/PLACEMENT_GAPS.md) · [89 竞争解释](stages/051-100/EVIDENCE_CONTRAST.md)
- [88 追加补查](stages/051-100/EVIDENCE_REPLAY.md) · [87 副本查询](stages/051-100/CONTROLLER_TIMING.md) · [86 创建失败](stages/051-100/CREATION_RIVALS.md) · [85 提示价值](stages/051-100/SUGGESTION_PURPOSE.md)
- [84 调度来源](stages/051-100/PLACEMENT_SOURCES.md) · [83 节点事件](stages/051-100/PLACEMENT_CONTRAST.md) · [82 候选交付](stages/051-100/CANDIDATE_CONTEXT.md) · [81 计划](stages/051-100/GAP_GUIDANCE_NATIVE_PLAN.md) · [81 结果](stages/051-100/GAP_GUIDANCE_NATIVE.md)

</details>

<details>
<summary>第 57–80 阶段 · 事件盲评、三组对照与选择性介入</summary>

| 研究问题 | 入口 |
| --- | --- |
| 查询是否重复，证据是否送达，精简提示能省多少 | [第五十七阶段开发回放](stages/051-100/CDEA_DELIVERY_RESULTS.md) |
| 事件是否改变首选，回答引用了哪条证据 | [第五十八阶段历史回答复算](stages/051-100/BLIND_EVENT_ATTRIBUTION.md) |
| 较早事件是否提供额外信息 | [第五十九阶段真实盲评](stages/051-100/BLIND_EVENT_RESULTS.md) |
| 相同输入会改选吗，交换顺序后能复现吗 | [第六十阶段交叉复测](stages/051-100/BLIND_EVENT_REPEAT_RESULTS.md) |
| 重复纠正和退化有什么区别，三个引用位置是否够用 | [第六十一阶段证据复盘](stages/051-100/BLIND_EVENT_MECHANISMS.md) |
| 如何分别核验联合约束、单条事件和变化方向 | [第六十二阶段分字段举证](stages/051-100/BLIND_EVENT_EVIDENCE.md) |
| 反向事件是否属于待核验节点，哪些样本能作对照 | [第六十三阶段开发样本核查](stages/051-100/EVENT_COVERAGE_RESULTS.md) |
| 最少需几份来源，如何避免把其他节点的事件归给目标 | [第六十四阶段证据归属与引用冗余](stages/051-100/EVIDENCE_BINDING_RESULTS.md) |
| 三组如何对照，哪些错误可纠正，哪些正确首稿要保护 | [第六十五阶段三组冻结与首稿核查](stages/051-100/THREE_ARM_RESULTS.md) |
| 三组主实验为何中断，已结算的 4 个配对说明了什么 | [第六十六阶段主实验部分结果](stages/051-100/THREE_ARM_MAIN_RESULTS.md) |
| 方向正确为何仍未命中，联合约束能区分哪些候选 | [第六十七阶段对象和机制核对](stages/051-100/THREE_ARM_AMBIGUITY.md) |
| 两次超时有何影响，机制纠正时对象是否保留 | [第六十八阶段主实验续批](stages/051-100/THREE_ARM_CONTINUATION.md) |
| C 组等待时间与推理用量有什么关系，复测波动多大 | [第六十九阶段超时核查](stages/051-100/THREE_ARM_LATENCY.md) |
| 节点候选何时进入，为什么会改错对象 | [第七十阶段轨迹与对象核查](stages/051-100/THREE_ARM_LINEAGE.md) |
| 如果原首稿就选错对象，最早缺了什么证据 | [第七十一阶段对象反例与轨迹分歧](stages/051-100/OBJECT_TRAJECTORY.md) |
| 缺副本时能否取到拒绝证据，早查会挤掉哪一步 | [第七十二阶段控制器查询对照](stages/051-100/PREFIX_CREATION.md) |
| 介入时机如何影响官方过程证据，报错应用与配置归属是否一致 | [第七十三阶段共同步数与应用对象复核](stages/051-100/PREFIX_HORIZON.md) |
| 保留原调查到首稿，何时需要交付新候选 | [第七十四阶段首稿补查与交还](stages/051-100/PREFIX_HANDOFF.md) |
| 静默 CDEA 是否在真实诊断中帮助纠错 | [第七十五阶段四对真实实验](stages/051-100/QUIET_PLACEMENT.md) |
| 同一份历史下，证据能否改变下一步选择 | [第七十六阶段配对决策](stages/051-100/QUIET_DECISION.md) · [预登记](stages/051-100/QUIET_DECISION_PLAN.md) |
| 选症状后再展示证据，能否改变首选 | [第七十七阶段配对结果](stages/051-100/QUIET_CONTINUATION.md) · [冻结方案](stages/051-100/QUIET_CONTINUATION_PLAN.md) |
| 正文正确但未提交，下一步能否恢复 | [第七十八阶段恢复结果](stages/051-100/QUIET_RECOVERY.md) · [冻结方案](stages/051-100/QUIET_RECOVERY_PLAN.md) |
| 从首轮统一格式提醒后，静默 CDEA 是否改善完整诊断 | [第七十九阶段双组在线结果](stages/051-100/QUIET_NATIVE.md) · [冻结方案](stages/051-100/QUIET_NATIVE_PLAN.md) |
| 什么时候建议独立核验，什么时候复用已有观测 | [第八十阶段 CDEA 缺口建议与离线回放](stages/051-100/GAP_GUIDANCE.md) |

</details>

<details>
<summary>第 44–56 阶段 · 问题规划、对象核验与候选交付</summary>

- [第四十四阶段 · 诊断问题规划的独立贡献](stages/001-050/QUESTION_ROUTING_RESULTS.md)
- [第四十五阶段 · 诊断问题规划与模型请求中的证据](stages/001-050/QUESTION_DELIVERY_RESULTS.md)
- [第四十六阶段 · 固定候选核验与重复呈现消融](stages/001-050/QUESTION_VALUE_RESULTS.md)
- [第四十七阶段 · 对象核验为什么没有执行](stages/001-050/BINDING_PATH_RESULTS.md)
- [第四十八阶段 · 独立对象核验的闭环回放](stages/001-050/BINDING_LOOP_RESULTS.md)
- [第四十九阶段 · 自动读取后还需要再查一次对象吗？](stages/001-050/BINDING_BATCH_RESULTS.md)
- [第五十阶段 · 选择性语义复核能否区分机制](stages/001-050/REVIEW_SENSITIVITY_RESULTS.md)
- [第五十一阶段 · 首稿、真实编号复核和最终提交](stages/051-100/ARCHIVE_REVIEW_RESULTS.md)
- [第五十二阶段 · 正确候选为什么没有获得核验](stages/051-100/REVIEW_CANDIDATE_GAP.md)
- [第五十三阶段 · 节点事件与候选扩展的开发对照](stages/051-100/BLIND_NODE_REVIEW.md)
- [第五十三阶段 · 候选扩展和节点事件的三组盲评](stages/051-100/BLIND_NODE_REVIEW_RESULTS.md)
- [第五十四阶段 · 盲评中断复盘与证据对照](stages/051-100/BLIND_PAIR_DIAGNOSIS.md)
- [第五十五阶段 · CDEA 证据价值开发对照](stages/051-100/BLIND_FACTORS.md)
- [第五十五阶段 · CDEA 节点事件的配对盲评结果](stages/051-100/BLIND_FACTORS_RESULTS.md)
- [第五十六阶段 · CDEA 在提交前交付节点事件](stages/051-100/NODE_EVENT_NATIVE_RESULTS.md)

</details>

<details>
<summary>历史研究计划、配置与实验规范</summary>

- [算法通用性与诊断信息隔离审计](early_research/GENERALIZATION_AUDIT.md)
- [Hard-only native four-arm development pilot (round 10)](native_pilots/HARD_DEVELOPMENT_PROTOCOL.md)
- [Main Agent-level factorial experiment (development round 8)](native_pilots/MAIN_EXPERIMENT_PROTOCOL.md)
- [CDEA / ASRS：基于已验证故障的改进顺序](early_research/NEXT_RESEARCH_PRIORITIES.md)
- [Progressive research design and research-content-one freeze](early_research/PROGRESSIVE_RESEARCH_PROTOCOL.md)
- [Raw development experiment retention](early_research/RAW_TRACE_RETENTION.md)
- [CDEA and ASRS: decision-level validation plan](early_research/RCA_ALGORITHM_VALIDATION_PLAN.md)
- [Round 11: fixed development regression and separate fresh candidate sample](native_pilots/ROUND11_REGRESSION_PROTOCOL.md)
- [Round 12: fixed three-case development regression](native_pilots/ROUND12_REGRESSION_PROTOCOL.md)
- [Round 13 interrupted-session recovery boundary](native_pilots/ROUND13_RECOVERY_PROTOCOL.md)
- [Round 13: progressive ASRS recovery development regression](native_pilots/ROUND13_REGRESSION_PROTOCOL.md)
- [Round 14: frozen CDEA discriminative-evidence regression](native_pilots/ROUND14_REGRESSION_PROTOCOL.md)
- [Round 15: joint-context efficiency development regression](native_pilots/ROUND15_REGRESSION_PROTOCOL.md)
- [Round 16 expanded native development evaluation (proposed, not authorized)](native_pilots/ROUND16_DEVELOPMENT_PROTOCOL.md)
- [Unified configuration for subsequent native Agent experiments](native_pilots/UNIFIED_NATIVE_CONFIG.md)

</details>

<details>
<summary>取证算法与动作选择的历史实现</summary>

- [CDEA certificate reuse: expansion result and component path](cdea/CDEA_CERTIFICATE_EXPANSION_RESULTS.md)
- [CDEA observed certificate offer recovery](cdea/CDEA_CERTIFICATE_OFFER_RECOVERY.md)
- [CDEA joint nominal competition planning](cdea/CDEA_JOINT_COMPETITION_REFACTOR.md)
- [CDEA native ranking comparison and observed offer recovery](cdea/CDEA_NATIVE_PAIR_RESULTS_AND_OFFER_RECOVERY.md)
- [CDEA 在线诊断状态与执行反馈](cdea/CDEA_ONLINE_STATE.md)
- [CDEA open candidate sets and nominal discriminators](cdea/CDEA_OPEN_CANDIDATE_SETS.md)
- [CDEA proactive node component discovery](cdea/CDEA_PROACTIVE_COMPONENT_DISCOVERY.md)
- [CDEA-bound diagnostic recovery](cdea/CDEA_PROGRESS_RECOVERY.md)
- [CDEA quality-first evidence acquisition: first implementation](cdea/CDEA_QUALITY_FIRST_REFACTOR.md)
- [CDEA ranking-only ablation](cdea/CDEA_RANKING_ABLATION_DESIGN.md)
- [CDEA ranking-only results and ceiling sensitivity](cdea/CDEA_RANKING_RESULTS_AND_SENSITIVITY.md)
- [CDEA proactive workload discovery](cdea/CDEA_WORKLOAD_DISCOVERY_RESULTS.md)
- [继续核验对象归属与调度竞争解释](cdea/DEPENDENCY_CHAIN_RESULTS.md)
- [Pre-submit diagnostic progress recovery (experimental)](cdea/DIAGNOSTIC_PROGRESS_RECOVERY.md)
- [57 条领域知识与快照验证器对照](early_research/KNOWLEDGE_SCOPE_AUDIT.md)
- [CDEA 动作选择与参数依赖回放](cdea/SELECTION_FEEDBACK_RESULTS.md)
- [第四十三阶段 · CDEA 在哪些步骤真正改变了动作](stages/001-050/SELECTION_FUNNEL_RESULTS.md)
- [证据来源可获取性审计](cdea/SOURCE_REACHABILITY.md)

</details>

<details>
<summary>停止判定与语义复核的历史实现</summary>

- [ASRS 工作负载绑定恢复与 Liveness 探针有界确认](asrs/ASRS_BINDING_AND_PROBE_REFINEMENT.md)
- [ASRS 容量与创建失败有界确认扩展](asrs/ASRS_CAPACITY_AND_CREATION_REFINEMENT.md)
- [ASRS exact-revision paired replay and supplementary draft evaluation](asrs/ASRS_EXACT_REVISION_PAIRED_REPLAY.md)
- [第四轮真实开发试点前冻结与剩余证据限制](asrs/ASRS_FOURTH_PILOT_BOUNDARY.md)
- [Inventory evidence source availability and ASRS abstention](asrs/ASRS_INVENTORY_SOURCE_BOUNDARY.md)
- [ASRS 固定证据纠错：离线验收和下一次真实对照](asrs/ASRS_MATCHED_CORRECTION_VALIDATION.md)
- [ASRS 过度拒绝改进：有界确认域扩展与证据合格候选修复](asrs/ASRS_OVERREJECTION_REFINEMENT.md)
- [ASRS experimental submission policy](asrs/ASRS_RANKED_STOP.md)
- [ASRS pairwise relation and stop-obligation refactoring](asrs/ASRS_RELATION_REFACTOR.md)
- [ASRS 真实运行时失败机制审计](asrs/ASRS_RUNTIME_AUDIT.md)
- [Native source limits and pre-submit progress audit](asrs/ASRS_SOURCE_CDEA_AUDIT.md)
- [ASRS unified proof and condition-obligation refactoring](asrs/ASRS_UNIFIED_PROOF_REFACTOR.md)
- [Unified ASRS stop controller and fixed-prefix qualification comparison](asrs/ASRS_UNIFIED_STOP_REFACTOR.md)
- [固定草稿的 ASRS 判定与官方正确性](asrs/FROZEN_GATE_RESULTS.md)
- [Stage 2: Semantic fact admission (offline prototype)](asrs/SEMANTIC_FACT_STAGE2.md)
- [Independent semantic comparison development pilot](native_pilots/SEMANTIC_PILOT.md)

</details>

<details>
<summary>早期试点与补充实验协议</summary>

- [第 59 阶段 · 双组开发盲评批次登记](stages/051-100/BLIND_EVENT_BATCH.md)
- [第五十九阶段 · 较早事件是否提供了增量信息](stages/051-100/BLIND_EVENT_PREVIEW.md)
- [第六十阶段 · 同输入复测与顺序交叉](stages/051-100/BLIND_EVENT_REPEAT_PLAN.md)
- [第六十三阶段 · 开发样本覆盖核查方案](stages/051-100/EVENT_COVERAGE_PLAN.md)
- [第六十四阶段 · 取证对象、最少来源与同前缀对照](stages/051-100/EVIDENCE_BINDING_PLAN.md)
- [第二轮 Qwen 真实模型开发试点：带审计的重复运行](native_pilots/QWEN38_AUDITED_PILOT_RESULTS.md)
- [Qwen 3.8 Flash 首轮真实模型开发试点](native_pilots/QWEN38_DEVELOPMENT_PILOT_RESULTS.md)
- [Qwen 3.8 Flash fifth matched development pilot](native_pilots/QWEN38_FIFTH_PILOT_RESULTS.md)
- [第三轮 Qwen 真实开发试点：ASRS 过度拒绝改进验证](native_pilots/QWEN38_REFINED_PILOT_RESULTS.md)
- [Sixth pilot: ranked factorial execution readiness](native_pilots/QWEN38_SIXTH_PILOT_READINESS.md)
- [Sixth live development pilot: recovered evidence and analysis](native_pilots/QWEN38_SIXTH_PILOT_RESULTS.md)
- [第六十八阶段 · 续批前的分析约定](stages/051-100/THREE_ARM_CONTINUATION_PROTOCOL.md)
- [第六十五阶段 · 三组开发对照预先约定](stages/051-100/THREE_ARM_PROTOCOL.md)

</details>
