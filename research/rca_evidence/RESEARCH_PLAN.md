# 面向微服务根因分析智能体的关键证据自适应获取与可靠诊断停止方法研究

**v4.0 · dot 验证分支执行方案 · 2026-12-25**

本页将研究问题与[主研究分支的 v4.0 方案](https://github.com/Tdypositive/Cloud-OpsBench/blob/1e717629929faf7ffd06dfdd81851e8631508c4e/research/rca_evidence/RESEARCH_PLAN.md)对齐。方案版本与执行代码版本分开记录。此分支保留原生配对、查询等价、过程测量和失败复现工作。[v3.1 原文](RESEARCH_PLAN_v3.1.md)及旧批次计划供历史复现。更新文档不会改变已注册的分组、计量规则、在途实验或执行权限。

## 1. 目标与判据

主要任务是 Cloud-OpsBench 快照根因诊断。原始 Skill Agent、Benchmark、过程标注和官方评分器保持冻结。真实报障归因另行报告。开发阶段先比较原始 Agent 与独立 CDEA，再在相同取证配置上比较是否加入 ASRS。

| 问题 | 主要结果 | 不能据此声称成功的情形 |
| --- | --- | --- |
| RQ1　选择性取证能否提高诊断质量 | 同案例首位联合准确率 JRA、错转对与对转错，关键事实出现时点 | 仅送达更多回执、增加源码读取或少用 Token |
| RQ2　分级停止能否纠正误诊并保护正确稿 | 同首稿的最终正确提交率、正确稿损失、过早停止和过度调查 | 两条独立轨迹中的联合首稿已正确，或靠增加弃权降低已提交错误率 |
| RQ3　效果能否脱离特定领域知识和开发案例 | 等知识对照、留出机制与跨系统复现 | 只在重复开发案例或单一告警模板上触发 |

## 2. 方法与实现边界

用 $S_t=(E_t,F_t,R_t,H_t,Q_t,A_t,C_t)$ 记录有出处的观测、事实、关系、候选、待核验命题、动作及贡献历史。候选 $h_i=(o_i,m_i)$ 由对象和机制构成。缺失、冲突和竞争覆盖不足分别处理。保留原始调用、响应、作用范围和顺序，不把模型假设当作观测。详见[算法定义](https://github.com/Tdypositive/Cloud-OpsBench/blob/1e717629929faf7ffd06dfdd81851e8631508c4e/research/rca_evidence/ALGORITHM_DESIGN.md)。

**CDEA** 根据当前可见观测生成能验证或反驳候选的检查，从已知条件正向展开、由缺口反向追溯依赖。只执行当前参数已核实的动作。冲突消解、候选区分、关键核验、因果联系及依赖解除是待消融的价值维度。无实质增量时交还控制权。每次实际返回后重新判断。独立 CDEA 不拦截原生有效提交。

**ASRS** 只在提交边界介入。严格确认要求同范围内唯一匹配候选的对象绑定 B、机制 M、症状联系 L、竞争排除 X 均获支持，格式合法且无影响结论的未决冲突。已检查适用范围且无实质竞争者时记录依据，不能凭只生成了一个候选推断 X。区分继续调查、选择性语义复核、有限证据停止与证据不足。只复用候选、证据、范围、版本均匹配的复核结果。局部接受与严格确认分栏统计，未知不得改写为支持。

**预算** 由执行层统一约束，所有自动读、复核、修复均计量。剩余次数、费用、Token 和官方预算指标不参与 CDEA 动作准入、排序或停止充分性判断。执行上限退出单列。不同分支的账本、上限与授权独立，主分支特有的额度设置不适用于此处。

## 3. dot 分支的验证任务

1. **核对查询等价。** 参见[查询身份实现](runtime/cdea_query_identity.py)。保留原始工具与参数，限定同一诊断、采集批次、命名空间、工具模式及输出视图。比较键相同后仍需核对实际内容。空返回、失败、不同内容和冲突分别保留。先统计等价机会，再验证是否能安全减少读取。
2. **核对证据交付。** 对每次干预记录触发机会、实际执行、首次送达、可验证引用、B/M/L/X 变化、首选变化与最终提交。提示中出现选项、模型自主调用、自动读及明确引用为不同事件。无法解析时记为未知。
3. **隔离变量。** 先以固定回答重建原生请求。比较提示改动时固定取证逻辑、观测原文和引用，比较选查策略时固定输出协议与工具。旧回复只用于回放。模型是否改变选择需要新回答验证。
4. **保留异常和负例。** 按预登记数量、已启动、有效提交、官方可评分、双方齐全报告分母。分列暂缓、格式失败、中断、额度退出和未启动。不拼接不同版本的单臂结果。目录中的案例标识只服务于抽样和审计，不得进入在线选查与停止策略。

## 4. 现有实验基线

以下记录截至 [713bb1c3](https://github.com/Tdypositive/Cloud-OpsBench/commit/713bb1c3fefecba34aceed6d087542e33714dbb3)。仅作开发证据。最新程序包含独立 CDEA 专用开关，[运行入口](runtime/native_treatment.py)尚不支持将查询身份与可选源码入口直接叠加到 ASRS。后续联合实验先核对两个取证臂的实际配置。

| 历史批次 | 已知结果 | 保留边界 |
| --- | --- | --- |
| [连续开发](audits/continuous_development_scorecard_20261214.md) | 7 个完整配对均同对，记录 Token 下降约 29.6% | 不能证明 JRA 提高 |
| [整例四对起点](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51488605793) | 3 对同对，1 对同错。两组 Token 合计分别 330,749 与 208,223 | 约 90.3% 的节省来自同错案例 |
| [P1](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51516093577)、[P2](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51552470633)、[P3](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51569309622)、[P4](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51576133105) | 4 对中 3 对完整，双方均为 2/3，P1 基线中断 | 保留原分母和缺失。[P1 审计](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51550632400)未找到第 4 次结算回执 |
| M1 [关](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51559718199)与[开](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51562548328)、M2 [开](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51579628476) | M1 两侧均正确，M2 开启组正确，关闭组当时仅登记 | 属于 CDEA 内部机制对照，不能并入主配对 |

[观测修订](../../.github/rca-measurement/typed-source-v2/remaining-8419eccca/amendment.json)只适用于后续指定运行。P3、P4 和 M2 开启组的 23 次可判定请求中，该可选菜单展示 0 次。旧版观测的未知值不可回填。优先核对触发条件、已有读取与其他提示的优先关系，不能由开关状态推断模型采用。

## 5. 正式验证与交接

[既有四组协议](MAIN_EXPERIMENT_PROTOCOL.md)用于历史衔接。[v4.0 实验设计](https://github.com/Tdypositive/Cloud-OpsBench/blob/1e717629929faf7ffd06dfdd81851e8631508c4e/research/rca_evidence/EXPERIMENT_PROTOCOL.md)另设原始 A0 和共享同一知识的 K0、KC、KS、KCS，分别对应无控制器、仅取证、仅停止和联合。KC 与 A0 衡量整体取证方案，KC 与 K0 用于隔离 CDEA，KCS 与 KC 检验 ASRS，另报联合对 A0。等知识适配层尚待验收，旧组别不可直接更名。正式实验前冻结数据、代码、模型、知识、提示、分组、顺序、预算和分析方案。

依据[领域知识规范](https://github.com/Tdypositive/Cloud-OpsBench/blob/1e717629929faf7ffd06dfdd81851e8631508c4e/research/rca_evidence/DOMAIN_KNOWLEDGE.md)和[样本隔离协议](https://github.com/Tdypositive/Cloud-OpsBench/blob/1e717629929faf7ffd06dfdd81851e8631508c4e/research/rca_evidence/GENERALIZATION_PROTOCOL.md)，将本分支计划与历史暴露台账交叉核查。已知答案、注入参数、服务名、命名空间和案例特征不得用于定制策略。未查清的历史暴露保留为未知。按同源簇隔离样本，未经核实不得声称独立泛化。

按案例配对报告官方 JRA、CA、FA、ECR、EE、RAR、步数及固定预算表现，另列全计划有效正确提交率、外部读取与复核量。先在案例内汇总重复测量，再按来源簇计算区间。区分完整配对与缺失敏感性分析。若仅过程获益，结论限于相应过程指标。
