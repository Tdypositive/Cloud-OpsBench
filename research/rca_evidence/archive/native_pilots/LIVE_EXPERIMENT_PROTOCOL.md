# 真实 LLM 开发预实验执行协议

本协议是 RESEARCH_PLAN.md v3.1 的执行补充，不修改研究目的、官方 Agent、数据、评分器或严格 BMLX 接受条件。所有当前案例均按开发暴露记录处理，不称为正式盲测。

## 已核验的离线边界

- 754 个快照通过来源机会审计；452 个 Boutique 非代码故障快照已完成原生读取机会探测。另 302 个（98 个 Boutique 代码故障、204 个 TrainTicket）只完成来源审计，不能声称已经通过语义验证。
- 452 例中 212 例存在唯一局部 BML 归因机会，严格 BMLX 正向接受机会为 0。当前 X 构造没有正向竞争范围覆盖验证路径。采集时存在性、当前节点条件和后端标签等局部反证不能替代历史尝试及完整竞争范围证明。
- 53 个详细暴露开发案例的固定清单与 Oracle 身份初始化探测均为受控原生读取，不是自主模型轨迹。当前局部链接检验优先级在 Oracle 组的 106 组配对中，产生 16 组不同轨迹、4 组更早达到 BML、2 组仅 CDEA 达到 BML；两组仅 CDEA 达到为同一案例两个预算。固定清单组没有优势。不能据此声称准确率、正式泛化或真实模型成本提升。
- 四因素路径的固定脚本响应集成检查覆盖共同运行器、原生工具、官方评分、原始证据导出、原生 Skill Agent 外部参考及续跑。脚本响应不作为真实 LLM 性能数据。
- 正式独立数据划分仍需完整核对历史暴露与近重复来源。当前没有宣称任何剩余样本为盲测集。

## 实验组

| 组 | 获取 | 停止 | 用途 |
| --- | --- | --- | --- |
| A / direct_autonomous | Direct-fill | 模型自主提交、原生格式检查 | RQ1 对照 |
| B / cdea_autonomous | CDEA | 模型自主提交、原生格式检查 | RQ1 方法 |
| C / direct_strict | Direct-fill | 严格 ASRS | 当前仅探索性未决对照 |
| D / cdea_strict | CDEA | 严格 ASRS | 当前仅探索性未决对照 |
| 原生外部参考 | 官方 Skill Agent | 原生停止 | 原生实用效果，不纳入两因素因果估计 |

A/B/C/D 共用原生工具、模型、知识、状态、候选池、诊断和复核预算。自主组保留格式门而不执行 ASRS 提交前证据复核。原生外部参考使用原始 run_case，不植入研究算法；官方原生只有单迭代上限，采用 min(工具上限, 模型上限)，与核心组的双预算不同。报告该差异而不是冒充等预算。

旧开发矩阵 historical / strict / bml_ablation / bml_direct_fill 保留。BML 消融只代表局部归因，不作为严格 ASRS 方法替代。

## 首次真实模型开发批次

先使用 8 例显式暴露开发 cohort，仅 A/B 两组。20 次工具、30 次模型、每次诊断/复核输出上限 550 token，温度 0.6，随机化案例与组顺序种子 20261208。种子只约束实验顺序，不保证模型可重复生成。16 个运行的上限：320 次工具、480 次模型请求、264000 completion token；输入 token 未由该上限约束。另跑原生参考的单迭代上限是 20，8 例最多 160 次模型请求。实际费用取决于所选模型和真实 token 消耗。

在仓库根目录、固定已通过 CI 的提交上，使用 Python 3.11：

```bash
python -m pip install -r research/rca_evidence/runtime/requirements.txt
python research/rca_evidence/runtime/run_agent.py check
```

在批准的执行环境设置 RCA_MODEL、RCA_API_BASE、RCA_API_KEY。凭据不要写入仓库、计划、命令输出、聊天或评审材料。使用 HTTPS 远程端点或受控 loopback 本地端点。只有实际批准的 Qwen 模型需要加 --qwen，其他兼容模型省略。以下命令生成真实模型 ID 对应的计划；CI 的 frozen-fixture-not-live 计划不能直接用于真实实验。

```bash
python research/rca_evidence/runtime/run_development.py prepare \
  --cohort research/rca_evidence/runtime/development_cohort.json \
  --acquisition-only --validator-advisor --model "$RCA_MODEL" \
  --plan results/rca-live-ab-plan.json
python research/rca_evidence/runtime/run_development.py preflight \
  --plan results/rca-live-ab-plan.json --out results/rca-live-ab-preflight.json
```

预检不连接供应商、不发送模型请求、不读取评分标签。核验案例指纹、代码提交、原生工具与评分源文件指纹、预算、各组策略以及凭据/端点配置是否存在。即使配置有效也不能证明模型服务可用，首次真实请求才能验证协议兼容和模型身份。

### 实际运行（需要真实 LLM 与用户批准的服务配置）

```bash
python research/rca_evidence/runtime/run_development.py run \
  --plan results/rca-live-ab-plan.json --output results/rca-live-ab
python research/rca_evidence/runtime/run_development.py report \
  --output results/rca-live-ab --out results/rca-live-ab-report.json
python research/rca_evidence/runtime/run_development.py score \
  --output results/rca-live-ab --out results/rca-live-ab-score.json
python research/rca_evidence/runtime/offline/native_reference.py run \
  --plan results/rca-live-ab-plan.json --output results/rca-live-native
python research/rca_evidence/runtime/offline/native_reference.py score \
  --output results/rca-live-native --out results/rca-live-native-score.json
```

运行目录必须新建；中断后只允许用相同计划和 --resume 续跑尚未尝试的研究组。已开始或已建目录的组不会自动重跑。不要同时启动多个进程写入同一目录。服务拒绝时记录错误类型、可识别 HTTP 状态和原始请求日志，不把失败补写为答案。报告保留缺失组、未决和异常；不只统计成功提交。记录的模型调用数与日志核对；供应商 usage 缺失不得当成零 token。

## 同首稿及独立审查

在真实 A/B 运行后，下面的同前缀门控比较使用自主提交的原始候选及同一份证据账本，不调用模型、不产生新读取；它只验证 ASRS 门控部分，不是完整 ASRS 复核或续查效果。

```bash
python research/rca_evidence/runtime/offline/fixed_prefix_review.py \
  --output results/rca-live-ab --official results/rca-live-ab-score.json \
  --out results/rca-live-ab-prefix.json
python research/rca_evidence/runtime/offline/independent_evidence.py export \
  --output results/rca-live-ab --destination results/rca-live-ab-review
```

将 review_packets.json 和 review_template.json 提供给独立审核者；private_mapping.json 不提供给审核者。审核者核验 B/M/L/X、引用实际观测并给出理由，未知与冲突保留。原始工具响应可能含应用配置，材料应限制在批准的研究环境，不上传到未批准服务。策略字段隐藏不等于从证据内容绝对无法推断策略。真实独立审核完成后：

```bash
python research/rca_evidence/runtime/offline/independent_evidence.py assess \
  --directory results/rca-live-ab-review --ratings results/independent-ratings.json \
  --official results/rca-live-ab-score.json --out results/rca-live-ab-evidence-score.json
```

官方首位 JRA、局部证据充分性、严格资格、覆盖、条件错交、实际工具/模型、token、耗时、模型对建议的同轮动作匹配分别报告。建议匹配不是因果采纳证明。正式同覆盖比较必须在存在共同非零覆盖时进行；零提交的条件错交率未定义。自然首稿与独立审核结果不能由固定脚本替代。

## 53 例扩大试点与四组探索性预检

首次真实 A/B 批次通过协议、预算和数据质量核验后，可以另冻 53 例暴露开发集合。将 --cohort 替换为 --expanded-cohort，其他配置保持同批一致。四组探索性矩阵改用 --factorial；53 例共 212 次运行，上限 4240 次工具、6360 次模型请求、3498000 completion token（不含输入）。严格 C/D 的正向覆盖验证尚未实现；运行四组时必须显式给出 --acknowledge-strict-coverage-limit，不能将它们的零提交作为可靠性胜利。原生参考另计预算。

## 修订版 ASRS 分级停止矩阵（2026-12-08）

在上述严格与 BML 消融矩阵之外，`--graded-factorial` 使用 direct_autonomous / cdea_autonomous / direct_graded / cdea_graded。保持共同预算、动作池和原始评分器。全局 X 与局部证书分开：目前只有同一绑定 Service 后端的选择器/目标端口/协议比较可产生局部确认证书；暂定归因不提交，原生评分仍是 abstain。独立报告已实际复核的最终暂定首选候选的 CA/FA/JRA（复用官方 prediction_scores 函数），不与原生接受 JRA 合并。

已通过 CI 的 89eac67 原生机会探测（非模型诊断准确率）：452 例中 217 例具备唯一 BML 机会，29 例有界局部确认、188 例暂定归因、全局 X 正向机会 0。31/58 准入例可交叉核验当前显示的配额维度；3 个较早账号拒绝在时间区间严格有序且当前账号存在时转为保留历史解释的暂定归因。运行时有 5 个存活探针端口错配增加独立同 Pod 地址的正向连通性证据；不据此断言历史监听器不存在。启动 Secret 空结果不能充当反证。

在 102 个同前缀、额外 2 次工具预算的受控探测中，未优化分级补查 52 次实际读、44 次有效、8 次未知；修订后 16 次读全部有效，94 次暂定归因、8 次局部确认，无仍未决。该比较同时包含历史关系修订及补查目标过滤，不是单一 CDEA 因果效应。可选 capture-audit 探测保留背景核验，与默认停止相关读取分开。新运行时连接证据扩展后形成 114 个探测，默认分级补查仍为 16 次，106 次暂定归因、8 次局部确认。均为多预算/策略重复探测，不是独立样本。

先做开发试点，不以 217/452 作为模型效果。修订版四组首次试点应包含已暴露的 Service 有界正向例、准入历史竞争例、调度部分约束例和运行时端口例，否则测试不到新版停止行为。可使用显式 `--case` 参数冻结小规模开发样本；使用 `--graded-factorial --validator-advisor`，仍保留原生外部参考与同前缀三种门控比较。53 例完整扩展矩阵的预算上限与四组严格矩阵相同，先小批真实模型确认协议、建议采纳与人工独立证据审查。不可将暂定候选正确率替代官方 JRA。

## 基础设施证据扩展及新版小批试点

在 `d7a4391` 的原生审计中，独立绑定组件状态、节点 Ready 条件及同节点 Pod 事件，得到 containerd 10 例、kubelet 11 例局部 BML 机会。452 例合计 238 例唯一 BML、29 例有界确认、209 例暂定归因、严格 X 正向机会 0。新组件判别不依赖归档调度组件规则。`b0a8092` 的 264 项单元及实际固定响应组件停止回放通过：三次原生读取，五次固定响应，暂定而未原生提交。以上都不是实际模型准确率。性能告警样例仍不具备按请求绑定的因果路径测量；没有为提高覆盖率降低证据标准。

新增 `runtime/graded_pilot_cohort.json` 冻结 8 个已暴露开发案例，保留原 53 例对照集合不变。四组计划及原生工具注册预检已通过，32 次运行上限为 640 次工具、960 次模型请求、528000 completion tokens，输入 token 不在此上限内。实际运行前先批准模型、端点及预算；预检没有配置凭据或连接供应商。首次真实试点的实际命令：

```bash
python research/rca_evidence/runtime/run_development.py prepare \
  --cohort research/rca_evidence/runtime/graded_pilot_cohort.json \
  --graded-factorial --validator-advisor --model "$RCA_MODEL" \
  --plan results/rca-graded-pilot-plan.json
python research/rca_evidence/runtime/run_development.py preflight \
  --plan results/rca-graded-pilot-plan.json --out results/rca-graded-pilot-preflight.json
python research/rca_evidence/runtime/run_development.py run \
  --plan results/rca-graded-pilot-plan.json --output results/rca-graded-pilot
python research/rca_evidence/runtime/run_development.py report \
  --output results/rca-graded-pilot --out results/rca-graded-pilot-report.json
python research/rca_evidence/runtime/run_development.py score \
  --output results/rca-graded-pilot --out results/rca-graded-pilot-score.json
```

先运行并审查这一小批真实诊断，不再依据 Oracle 机会统计反复放宽门控；观察自然首稿、实际补查、停止资格与错误接受，保留所有未决和失败。独立评审与正式独立样本划分仍待完成。

## 实验执行完整性（最终预检）

新冻结计划同时记录研究运行时代码、证据规则、归档清单和源归档的 SHA-256 指纹；即使 Git HEAD 未变化，本地代码或归档字节发生变化也拒绝执行或重新评分。历史计划仍可用于已有结果的核查，但新模型执行要求新指纹。运行首次记录模型服务端点指纹（不保存 URL 明文或 API key），续跑必须匹配该端点；模型 ID、预算、案例、运行顺序仍由冻结计划约束。端点一致不能证明供应商模型权重或别名版本不变，实际响应模型 ID 和缺失 token 用量仍需独立报告。

本阶段 8 例试点的目的仅为发现真实模型的解析、建议采纳、错误接受、证据不足、停止与成本问题，不用于显著性结论。实际确认同一模型端点和预算后，先运行该冻结矩阵，再使用原有官方评分、暂定首选候选补充评分、同前缀门控比较和策略盲证据审阅。不得将模型调用失败或缺失的结果静默删除。53 例扩大对照需在试点之后单独冻结。

## 进入真实模型及正式研究的边界

当前离线程序能验证的运行接口、原生读取、规划策略、证据门控和结果统计可在 CI 重复运行。自然模型选择、格式兼容、建议采纳、真实诊断准确率与成本需要真实 LLM；独立证据充分性需要真实审核。严格 X 正向验证还需要能证明实质竞争范围及目标时点/范围的独立证据或经研究批准的严谨范围定义，不能由模型主张、更多相同快照读取或 BML 消融代替。正式独立样本分配须先核对历史暴露。开发预实验不冒充正式验证。
