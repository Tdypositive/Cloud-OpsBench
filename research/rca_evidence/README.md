# 微服务根因诊断研究 · CDEA 与 ASRS

**继续研究请先打开[当前任务与验收条件](RESEARCH_ROADMAP.md#当前任务)。** 本分支在[研究路线](RESEARCH_ROADMAP.md)集中维护任务顺序、代码接入、离线证据和真实模型结果。历史报告保留当时的结论，不单独安排后续工作。

研究先验证 CDEA 能否让原始 Agent 更早取得关键证据并提高诊断准确率，再固定 CDEA，验证 ASRS 能否减少过早提交和过度调查。当前为开发验证，正式样本、配置和算法版本尚未冻结。

| 要解决的问题 | 去哪里看 |
| --- | --- |
| 研究目标是什么，怎样判断没有增益 | [研究总方案 v4.0](RESEARCH_PLAN.md) |
| 何时补查、何时交还控制权、何时可以提交 | [算法设计 v4.1](ALGORITHM_DESIGN.md) · [领域知识边界](DOMAIN_KNOWLEDGE.md) |
| 怎样设置对照、核算失败、隔离开发样本 | [实验协议](EXPERIMENT_PROTOCOL.md) · [泛化协议](GENERALIZATION_PROTOCOL.md) · [暴露台账](EXPOSURE_INVENTORY.md) |
| 如何追踪实际运行和复算 | [原生实验封装](runtime/native_treatment.py) · [运行代码](runtime/) · [离线审计](audits/) · [历史实验](pilots/) |

## 文档索引

按问题查阅。阶段计划用于核对当时承诺做什么，结果用于核对做到了哪一步。需要按时间浏览时，打开[阶段记录](RESEARCH_ROADMAP.md#阶段记录)。

| 近期问题 | 计划与证据 |
| --- | --- |
| 动态排序能否改变选择，未决缺口是否有可排的动作 | [CDEA-03.3.5 动态排序复核](RANKING111.md) · [分组与逐轨迹统计](RANKING111.json) |
| 单次补查能否区分共同获支持的机制 | [CDEA-03.3.3 竞争解释与独立分支](DISCRIMINATION110.md) · [位置与逐轨迹统计](DISCRIMINATION110.json) |
| 继承优先级能否改变下一步选择 | [CDEA-03.3.2 固定候选集对照](INHERITANCE109.md) · [候选与并列统计](INHERITANCE109.json) |
| 哪些前置查询能提前识别，互补证据是否有顺序要求 | [CDEA-03.3.1 参数依赖与证据组合](DEPENDENCIES108.md) · [参数来源复核](IDENTITY108.json) · [组合与删除实验](COMBINATION108.json) |
| 当步没变的判断会在以后改变吗 | [CDEA-03.2 选择性补查与延迟收益](SELECTIVE107.md) · [固定动作逐轨迹结果](FIXED107.json) |
| 前置动作是否有用，已有观测能否复用 | [103.1–2 复用与依赖](EVIDENCE_REUSE103.md) · [103.3 计划](FORECAST103_PLAN.md) · [离线结果](FORECAST103.md) |
| 选择症状后丢失了哪些提示 | [102 真实回执与离线对照](SYMPTOM_TRANSITIONS.md) |
| 缺口管理、动作排序与提示分别验证了什么 | [101 计划](GAP_DECISION_PLAN.md) · [离线结果](GAP_DECISION_RESULTS.md) · [101.4 计划](GAP_PANEL_PLAN.md) · [真实单步结果](GAP_PANEL_RESULTS.md) |
| 状态摘要是否改变下一步和完整诊断 | [100 计划](STATE_GUIDANCE_PLAN.md) · [离线核查](STATE_GUIDANCE.md) · [单步计划](STATE_PANEL_PLAN.md) · [单步结果](STATE_PANEL_RESULTS.md) · [完整计划](STATE_ONLINE_PLAN.md) · [完整结果](STATE_ONLINE_RESULTS.md) |

<details>
<summary>第 81–99 阶段 · 从检查建议到完整诊断</summary>

- CDEA 需要再次提醒吗，首次就采纳会怎样　[第九十九阶段](PENDING_CHECKS.md)
- 调查快结束时遗漏了什么，哪些旧建议值得再检查　[第九十八阶段](MISSED_EVIDENCE.md)
- 哪些检查 Agent 自己就会做，怎样避免不断加规则　[第九十七阶段](GENERAL_EVIDENCE.md)
- 服务 6 如何复用已有配置，区分 DNS 报错与下游端口差异　[第九十六阶段](SERVICE_ADDRESS.md)
- [95 判定边界](ALGORITHM_DESIGN.md) · [94 配对计划](INTEGRATED_NATIVE_PLAN.md) · [94 真实诊断](INTEGRATED_NATIVE.md) · [93 集成回放](INTEGRATED_GUIDANCE.md)
- [92 约束重叠数据](PLACEMENT_SETS.json) · [91 提示交付](PLACEMENT_NOTICE.md) · [90 竞争证据](PLACEMENT_GAPS.md) · [89 竞争解释](EVIDENCE_CONTRAST.md)
- [88 追加补查](EVIDENCE_REPLAY.md) · [87 副本查询](CONTROLLER_TIMING.md) · [86 创建失败](CREATION_RIVALS.md) · [85 提示价值](SUGGESTION_PURPOSE.md)
- [84 调度来源](PLACEMENT_SOURCES.md) · [83 节点事件](PLACEMENT_CONTRAST.md) · [82 候选交付](CANDIDATE_CONTEXT.md) · [81 计划](GAP_GUIDANCE_NATIVE_PLAN.md) · [81 结果](GAP_GUIDANCE_NATIVE.md)

</details>

<details>
<summary>第 57–80 阶段 · 事件盲评、三组对照与选择性介入</summary>

| 研究问题 | 入口 |
| --- | --- |
| 查询是否重复，证据是否送达，精简提示能省多少 | [第五十七阶段开发回放](CDEA_DELIVERY_RESULTS.md) |
| 事件是否改变首选，回答引用了哪条证据 | [第五十八阶段历史回答复算](BLIND_EVENT_ATTRIBUTION.md) |
| 较早事件是否提供额外信息 | [第五十九阶段真实盲评](BLIND_EVENT_RESULTS.md) |
| 相同输入会改选吗，交换顺序后能复现吗 | [第六十阶段交叉复测](BLIND_EVENT_REPEAT_RESULTS.md) |
| 重复纠正和退化有什么区别，三个引用位置是否够用 | [第六十一阶段证据复盘](BLIND_EVENT_MECHANISMS.md) |
| 如何分别核验联合约束、单条事件和变化方向 | [第六十二阶段分字段举证](BLIND_EVENT_EVIDENCE.md) |
| 反向事件是否属于待核验节点，哪些样本能作对照 | [第六十三阶段开发样本核查](EVENT_COVERAGE_RESULTS.md) |
| 最少需几份来源，如何避免把其他节点的事件归给目标 | [第六十四阶段证据归属与引用冗余](EVIDENCE_BINDING_RESULTS.md) |
| 三组如何对照，哪些错误可纠正，哪些正确首稿要保护 | [第六十五阶段三组冻结与首稿核查](THREE_ARM_RESULTS.md) |
| 三组主实验为何中断，已结算的 4 个配对说明了什么 | [第六十六阶段主实验部分结果](THREE_ARM_MAIN_RESULTS.md) |
| 方向正确为何仍未命中，联合约束能区分哪些候选 | [第六十七阶段对象和机制核对](THREE_ARM_AMBIGUITY.md) |
| 两次超时有何影响，机制纠正时对象是否保留 | [第六十八阶段主实验续批](THREE_ARM_CONTINUATION.md) |
| C 组等待时间与推理用量有什么关系，复测波动多大 | [第六十九阶段超时核查](THREE_ARM_LATENCY.md) |
| 节点候选何时进入，为什么会改错对象 | [第七十阶段轨迹与对象核查](THREE_ARM_LINEAGE.md) |
| 如果原首稿就选错对象，最早缺了什么证据 | [第七十一阶段对象反例与轨迹分歧](OBJECT_TRAJECTORY.md) |
| 缺副本时能否取到拒绝证据，早查会挤掉哪一步 | [第七十二阶段控制器查询对照](PREFIX_CREATION.md) |
| 介入时机如何影响官方过程证据，报错应用与配置归属是否一致 | [第七十三阶段共同步数与应用对象复核](PREFIX_HORIZON.md) |
| 保留原调查到首稿，何时需要交付新候选 | [第七十四阶段首稿补查与交还](PREFIX_HANDOFF.md) |
| 静默 CDEA 是否在真实诊断中帮助纠错 | [第七十五阶段四对真实实验](QUIET_PLACEMENT.md) |
| 同一份历史下，证据能否改变下一步选择 | [第七十六阶段配对决策](QUIET_DECISION.md) · [预登记](QUIET_DECISION_PLAN.md) |
| 选症状后再展示证据，能否改变首选 | [第七十七阶段配对结果](QUIET_CONTINUATION.md) · [冻结方案](QUIET_CONTINUATION_PLAN.md) |
| 正文正确但未提交，下一步能否恢复 | [第七十八阶段恢复结果](QUIET_RECOVERY.md) · [冻结方案](QUIET_RECOVERY_PLAN.md) |
| 从首轮统一格式提醒后，静默 CDEA 是否改善完整诊断 | [第七十九阶段双组在线结果](QUIET_NATIVE.md) · [冻结方案](QUIET_NATIVE_PLAN.md) |
| 什么时候建议独立核验，什么时候复用已有观测 | [第八十阶段 CDEA 缺口建议与离线回放](GAP_GUIDANCE.md) |
| [RESEARCH_PLAN_v3.1.md](RESEARCH_PLAN_v3.1.md) | 当前方案、研究问题、CDEA、ASRS、双诊断范围和未来正式实验条件 |
| [runtime/](runtime/) | 启动入口、CDEA 选查实现、ASRS 路由、证据账本和模型适配 |
| [pilots/](pilots/) | 实验协议和结果、历史来源索引、可恢复的完整归档 |
| [故障知识](evidence_rules.json) · [工具能力](tool_capabilities.json) | 既有规则草案和工具元数据。实际程序核验覆盖随各实验登记 |

</details>

<details>
<summary>第 44–56 阶段 · 问题规划、对象核验与候选交付</summary>

- [第四十四阶段 · 诊断问题规划的独立贡献](QUESTION_ROUTING_RESULTS.md)
- [第四十五阶段 · 诊断问题规划与模型请求中的证据](QUESTION_DELIVERY_RESULTS.md)
- [第四十六阶段 · 固定候选核验与重复呈现消融](QUESTION_VALUE_RESULTS.md)
- [第四十七阶段 · 对象核验为什么没有执行](BINDING_PATH_RESULTS.md)
- [第四十八阶段 · 独立对象核验的闭环回放](BINDING_LOOP_RESULTS.md)
- [第四十九阶段 · 自动读取后还需要再查一次对象吗？](BINDING_BATCH_RESULTS.md)
- [第五十阶段 · 选择性语义复核能否区分机制](REVIEW_SENSITIVITY_RESULTS.md)
- [第五十一阶段 · 首稿、真实编号复核和最终提交](ARCHIVE_REVIEW_RESULTS.md)
- [第五十二阶段 · 正确候选为什么没有获得核验](REVIEW_CANDIDATE_GAP.md)
- [第五十三阶段 · 节点事件与候选扩展的开发对照](BLIND_NODE_REVIEW.md)
- [第五十三阶段 · 候选扩展和节点事件的三组盲评](BLIND_NODE_REVIEW_RESULTS.md)
- [第五十四阶段 · 盲评中断复盘与证据对照](BLIND_PAIR_DIAGNOSIS.md)
- [第五十五阶段 · CDEA 证据价值开发对照](BLIND_FACTORS.md)
- [第五十五阶段 · CDEA 节点事件的配对盲评结果](BLIND_FACTORS_RESULTS.md)
- [第五十六阶段 · CDEA 在提交前交付节点事件](NODE_EVENT_NATIVE_RESULTS.md)

</details>

<details>
<summary>历史研究计划、配置与实验规范</summary>

- [算法通用性与诊断信息隔离审计](GENERALIZATION_AUDIT.md)
- [Hard-only native four-arm development pilot (round 10)](HARD_DEVELOPMENT_PROTOCOL.md)
- [Main Agent-level factorial experiment (development round 8)](MAIN_EXPERIMENT_PROTOCOL.md)
- [CDEA / ASRS：基于已验证故障的改进顺序](NEXT_RESEARCH_PRIORITIES.md)
- [Progressive research design and research-content-one freeze](PROGRESSIVE_RESEARCH_PROTOCOL.md)
- [Raw development experiment retention](RAW_TRACE_RETENTION.md)
- [CDEA and ASRS: decision-level validation plan](RCA_ALGORITHM_VALIDATION_PLAN.md)
- [Round 11: fixed development regression and separate fresh candidate sample](ROUND11_REGRESSION_PROTOCOL.md)
- [Round 12: fixed three-case development regression](ROUND12_REGRESSION_PROTOCOL.md)
- [Round 13 interrupted-session recovery boundary](ROUND13_RECOVERY_PROTOCOL.md)
- [Round 13: progressive ASRS recovery development regression](ROUND13_REGRESSION_PROTOCOL.md)
- [Round 14: frozen CDEA discriminative-evidence regression](ROUND14_REGRESSION_PROTOCOL.md)
- [Round 15: joint-context efficiency development regression](ROUND15_REGRESSION_PROTOCOL.md)
- [Round 16 expanded native development evaluation (proposed, not authorized)](ROUND16_DEVELOPMENT_PROTOCOL.md)
- [Unified configuration for subsequent native Agent experiments](UNIFIED_NATIVE_CONFIG.md)

</details>

<details>
<summary>取证算法与动作选择的历史实现</summary>

- [CDEA certificate reuse: expansion result and component path](CDEA_CERTIFICATE_EXPANSION_RESULTS.md)
- [CDEA observed certificate offer recovery](CDEA_CERTIFICATE_OFFER_RECOVERY.md)
- [CDEA joint nominal competition planning](CDEA_JOINT_COMPETITION_REFACTOR.md)
- [CDEA native ranking comparison and observed offer recovery](CDEA_NATIVE_PAIR_RESULTS_AND_OFFER_RECOVERY.md)
- [CDEA 在线诊断状态与执行反馈](CDEA_ONLINE_STATE.md)
- [CDEA open candidate sets and nominal discriminators](CDEA_OPEN_CANDIDATE_SETS.md)
- [CDEA proactive node component discovery](CDEA_PROACTIVE_COMPONENT_DISCOVERY.md)
- [CDEA-bound diagnostic recovery](CDEA_PROGRESS_RECOVERY.md)
- [CDEA quality-first evidence acquisition: first implementation](CDEA_QUALITY_FIRST_REFACTOR.md)
- [CDEA ranking-only ablation](CDEA_RANKING_ABLATION_DESIGN.md)
- [CDEA ranking-only results and ceiling sensitivity](CDEA_RANKING_RESULTS_AND_SENSITIVITY.md)
- [CDEA proactive workload discovery](CDEA_WORKLOAD_DISCOVERY_RESULTS.md)
- [继续核验对象归属与调度竞争解释](DEPENDENCY_CHAIN_RESULTS.md)
- [Pre-submit diagnostic progress recovery (experimental)](DIAGNOSTIC_PROGRESS_RECOVERY.md)
- [57 条领域知识与快照验证器对照](KNOWLEDGE_SCOPE_AUDIT.md)
- [CDEA 动作选择与参数依赖回放](SELECTION_FEEDBACK_RESULTS.md)
- [第四十三阶段 · CDEA 在哪些步骤真正改变了动作](SELECTION_FUNNEL_RESULTS.md)
- [证据来源可获取性审计](SOURCE_REACHABILITY.md)

</details>

<details>
<summary>停止判定与语义复核的历史实现</summary>

- [ASRS 工作负载绑定恢复与 Liveness 探针有界确认](ASRS_BINDING_AND_PROBE_REFINEMENT.md)
- [ASRS 容量与创建失败有界确认扩展](ASRS_CAPACITY_AND_CREATION_REFINEMENT.md)
- [ASRS exact-revision paired replay and supplementary draft evaluation](ASRS_EXACT_REVISION_PAIRED_REPLAY.md)
- [第四轮真实开发试点前冻结与剩余证据限制](ASRS_FOURTH_PILOT_BOUNDARY.md)
- [Inventory evidence source availability and ASRS abstention](ASRS_INVENTORY_SOURCE_BOUNDARY.md)
- [ASRS 固定证据纠错：离线验收和下一次真实对照](ASRS_MATCHED_CORRECTION_VALIDATION.md)
- [ASRS 过度拒绝改进：有界确认域扩展与证据合格候选修复](ASRS_OVERREJECTION_REFINEMENT.md)
- [ASRS experimental submission policy](ASRS_RANKED_STOP.md)
- [ASRS pairwise relation and stop-obligation refactoring](ASRS_RELATION_REFACTOR.md)
- [ASRS 真实运行时失败机制审计](ASRS_RUNTIME_AUDIT.md)
- [Native source limits and pre-submit progress audit](ASRS_SOURCE_CDEA_AUDIT.md)
- [ASRS unified proof and condition-obligation refactoring](ASRS_UNIFIED_PROOF_REFACTOR.md)
- [Unified ASRS stop controller and fixed-prefix qualification comparison](ASRS_UNIFIED_STOP_REFACTOR.md)
- [固定草稿的 ASRS 判定与官方正确性](FROZEN_GATE_RESULTS.md)
- [Stage 2: Semantic fact admission (offline prototype)](SEMANTIC_FACT_STAGE2.md)
- [Independent semantic comparison development pilot](SEMANTIC_PILOT.md)

</details>

<details>
<summary>早期试点与补充实验协议</summary>

- [第 59 阶段 · 双组开发盲评批次登记](BLIND_EVENT_BATCH.md)
- [第五十九阶段 · 较早事件是否提供了增量信息](BLIND_EVENT_PREVIEW.md)
- [第六十阶段 · 同输入复测与顺序交叉](BLIND_EVENT_REPEAT_PLAN.md)
- [第六十三阶段 · 开发样本覆盖核查方案](EVENT_COVERAGE_PLAN.md)
- [第六十四阶段 · 取证对象、最少来源与同前缀对照](EVIDENCE_BINDING_PLAN.md)
- [第二轮 Qwen 真实模型开发试点：带审计的重复运行](QWEN38_AUDITED_PILOT_RESULTS.md)
- [Qwen 3.8 Flash 首轮真实模型开发试点](QWEN38_DEVELOPMENT_PILOT_RESULTS.md)
- [Qwen 3.8 Flash fifth matched development pilot](QWEN38_FIFTH_PILOT_RESULTS.md)
- [第三轮 Qwen 真实开发试点：ASRS 过度拒绝改进验证](QWEN38_REFINED_PILOT_RESULTS.md)
- [Sixth pilot: ranked factorial execution readiness](QWEN38_SIXTH_PILOT_READINESS.md)
- [Sixth live development pilot: recovered evidence and analysis](QWEN38_SIXTH_PILOT_RESULTS.md)
- [第六十八阶段 · 续批前的分析约定](THREE_ARM_CONTINUATION_PROTOCOL.md)
- [第六十五阶段 · 三组开发对照预先约定](THREE_ARM_PROTOCOL.md)

</details>

## 历史版本与复现说明

<details>
<summary>展开 v3.1 原始说明、旧版运行命令及开发期四组对照</summary>

以下保留 v3.1 原始说明，文中的“当前”、起始预算、样本范围及分组均以当时版本为准。旧组别不能直接映射到 v4.0。后续正式实验以新版协议和具体冻结清单为准。

这里提供[v3.1 研究方案](RESEARCH_PLAN_v3.1.md)、[统一 Agent 入口](runtime/run_agent.py)和[预实验索引](pilots/README.md)。研究关注何时补查关键证据，以及何时已有证据足以提交。当前里程碑为开发预实验。

| 入口 | 内容 |
| --- | --- |
| [RESEARCH_PLAN_v3.1.md](RESEARCH_PLAN_v3.1.md) | 当前方案、研究问题、CDEA、ASRS、双诊断范围和未来正式实验条件 |
| [runtime/](runtime/) | 启动入口、CDEA 选查实现、ASRS 路由、证据账本和模型适配 |
| [pilots/](pilots/) | 实验协议和结果、历史来源索引、可恢复的完整归档 |
| [故障知识](evidence_rules.json) · [工具能力](tool_capabilities.json) | 既有规则草案和工具元数据。实际程序核验覆盖随各实验登记 |

### 运行与复现

命令从 Cloud-OpsBench 仓库根目录运行。发布包装在 Python 3.10.10 上进行了验证。

```bash
python -m pip install -r research/rca_evidence/runtime/requirements.txt
python research/rca_evidence/runtime/run_agent.py check
python research/rca_evidence/runtime/smoke_test.py
```

`smoke_test.py` 复现归档中的快照、报障及证据身份复用轨迹，逐轮核对原提示哈希且不发出模型请求。开发版运行时从去重归档里加载实际实验依赖，只在临时目录内解析路径。CDEA 选择器可直接阅读，ASRS、账本以及完整的冻结源代码均有索引和校验值。

真实模型运行通过环境变量配置 `RCA_API_KEY` 和 `RCA_API_BASE`。`RCA_MODEL` 或 `--model` 指定兼容模型，Qwen 环境可以加 `--qwen`。提交和重审与其他模型调用共享预算。

```bash
python research/rca_evidence/runtime/run_agent.py snapshot \
  --case boutique/admission/41 --model YOUR_MODEL_ID --output results/rca-v31-case
```

`snapshot` 接收本仓库 Boutique 快照，诊断当前可核实的对象和机制。通过全局 `--data-root` 可定位另一个具有同一工具接口的 Cloud-OpsBench 检出。`incident` 接受独立来源已封存且归一化的报障、后端及审计收据。当前接通的是 Pod 配额请求归因，要求同一请求编号及时间窗口。可从归档复取一次真实采集的示例。

```bash
python research/rca_evidence/runtime/run_agent.py restore results/rca-archive \
  --prefix '预实验_v2.2_2026-11-30/双轨冻结与基线预实验/v3.1配额报障在线验收/results/quota-incident-directional-20261207/tool_views.json'
python research/rca_evidence/runtime/run_agent.py incident --model YOUR_MODEL_ID \
  --receipts 'results/rca-archive/预实验_v2.2_2026-11-30/双轨冻结与基线预实验/v3.1配额报障在线验收/results/quota-incident-directional-20261207/tool_views.json' \
  --window r01 --output results/rca-v31-incident
```

`incident` 包含配额命名空间规范化和准入审计身份复用。记录身份包括采集批次、命名空间和审计编号，归因仍核验时点及工作负载身份。同编号的冲突内容保持未决，缺少可匹配的关键记录时保留暂缓。[新采集的真实 Qwen 预实验](pilots/experiments/receipt-identity-reuse/README.md)提供运行轨迹和本地边界回放。调度接替的实验专用采集适配器仍按其自身范围记录。

`pilots/manifest.csv` 中的 `sha256` 指发布内容。`source_sha256` 为空时原始内容与发布内容相同。本机路径已泛化的文件会标记为 `paths_generalized`。归档恢复命令可按路径前缀定位并校验原结果，旧运行的预算、评分、失败和暂缓记录同样可以查到。

### 当前开发与历史复现

当前开发优先使用 Cloud-OpsBench 原始快照与诊断工具；在线报障轨道保留为补充研究。唯一当前研究运行入口为 `runtime/run_agent.py`。旧版 v0.2 原型、配套测试及真实集群准入微实验不再保留在当前工作树，可在[删除前冻结提交 bc60b17](https://github.com/Tdypositive/Cloud-OpsBench/tree/bc60b17b8c32456e808cbc04c3bf4ace60e9fa1a/research/rca_evidence)复现。

```bash
python -m unittest discover -s research/rca_evidence/runtime -p 'test_*.py' -v
python research/rca_evidence/runtime/audit_runtime_imports.py
```

参见 [CLEANUP.md](CLEANUP.md)。当前运行仍依赖历史归档，正式评估入口与算法闭环仍待统一；不应将单元测试或冻结回放通过视作正式 RCA 实验结果。原始 Agent、数据、共享知识及历史评估协议保持不变。


### 真实模型开发实验前置协议

参见 [LIVE_EXPERIMENT_PROTOCOL.md](LIVE_EXPERIMENT_PROTOCOL.md)。已补齐共同运行器的 A/B/C/D 两因素矩阵、原生 Skill Agent 外部参考、8 例 A/B 最小试点、53 例扩展开发预检、同首稿门控评估、独立证据审查材料与实际成本统计。所有预检和固定脚本响应仅证明执行链路，不是实时模型效果。

**当前严格快照 X 没有完整竞争范围正向验证路径。** 452 例原生机会探测中 212 例存在唯一局部 BML 归因机会，严格 BMLX 机会为 0。因此真实模型首次批次建议优先使用 `--acquisition-only --validator-advisor`；完整 `--factorial` 矩阵的 C/D 暂为探索性未决对照，运行前须显式确认限制。历史四组及 BML 消融继续保留其原来含义。

### 当前开发分支：证据覆盖与四组对照

当前运行入口支持历史停止策略、严格 BMLX 及 BML 局部归因消融。BML 消融保持 X 的原始状态，不代表竞争解释已被穷尽。独立 CDEA 对照固定 BML 停止策略，比较 CDEA 与 Direct-fill；两组均使用相同动作准入、可达性、预算约束和原生工具。

离线审计不调用模型，也不读取标准答案生成候选。全量缓存扫描是来源可获得性审计；原生工具探测枚举已记录查询键，仅用于测定验证器在可获得证据下的机会，不是自主 Agent 轨迹或准确率。执行：

```bash
python research/rca_evidence/runtime/benchmark_evidence_audit.py --probe-creation --out results/benchmark-evidence-audit.json
python research/rca_evidence/runtime/benchmark_scheduling_probe.py --out results/benchmark-scheduling-probe.json
```

已暴露开发样本见 [development_cohort.json](runtime/development_cohort.json)：8 个案例，其中包含不充分及联合阻断场景。此前 754 案例来源审计、58 个 Admission 和 164 个 Scheduling 原生读取探测须按不同暴露类型登记；历史暴露尚未完成核对，不可将其余案例自动视为盲测集。

真实模型实验需先在执行环境中配置经批准的 RCA_MODEL、RCA_API_BASE、RCA_API_KEY；不要将凭据写入仓库、计划或日志。下例按原有 Qwen 设置准备四组配对实验，其他模型按协议去掉 --qwen。8 案例、4 组、每组 20 次工具和 30 次模型的上限分别为 640 次工具、960 次模型请求，并非实际消耗。

```bash
python research/rca_evidence/runtime/run_development.py prepare \
  --cohort research/rca_evidence/runtime/development_cohort.json \
  --include-cdea-ablation --validator-advisor --model "$RCA_MODEL" --qwen \
  --plan results/development-plan.json
python research/rca_evidence/runtime/run_development.py run \
  --plan results/development-plan.json --output results/development-run
python research/rca_evidence/runtime/run_development.py report \
  --output results/development-run --out results/development-report.json
python research/rca_evidence/runtime/run_development.py score \
  --output results/development-run --out results/development-score.json
```

计划绑定当前代码提交和案例文件哈希。诊断阶段不读取评分标签，评分阶段调用原版评分器。工具实际收费计数、原生轨迹步骤、补查账本记录分别报告；官方过程指标仍以未修改的原生轨迹为输入。保留缺失运行及异常状态，不能只报告成功提交。此开发对照不替代研究方案要求的正式数据划分和冻结后实验。

</details>
