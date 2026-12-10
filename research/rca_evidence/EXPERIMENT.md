# 代表性真实模型开发实验：第十二轮困难案例四组对照

## 1. 实验来源与配置

本文件是精简研究分支唯一保留的历史实验记录，选择依据为原始 Agent 存在诊断错误、CDEA 获得正向准确率增益。保留全部四组和全部案例，包括联合算法的负向结果，不作为独立确认性实验。

- 日期：2026-12-09（UTC）。
- 实验冻结源码：[3760a813c1f06a46d46a65c85c058f88bc3c2980](https://github.com/Tdypositive/Cloud-OpsBench/tree/3760a813c1f06a46d46a65c85c058f88bc3c2980)。
- 授权提交：[bb277db](https://github.com/Tdypositive/Cloud-OpsBench/commit/bb277db001460d7df7d8bcf13515447c24960c1c)。
- [真实 LLM 工作流 48320520490](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48320520490)，成功完成。
- [完整评分产物 16294393954](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48320520490/artifacts/16294393954)：plan.json、cohort.json、analysis-contract.json、analysis.json、report.json、score.json、archive-report.json。
- 评分产物 ZIP SHA-256：dcbf7904f1649acc63552d68529e8d945c8f41d0aa3bcc58cd4a484613fb092d（重新下载后核对一致）。
- [加密原始轨迹产物 16294034375](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48320520490/artifacts/16294034375)，12/12 组次完整；archive-report.json 记录的归档 SHA-256：6567a1dcf83d406bc717619726defe677b499ca30f5436a09cb75a9d02c1188e。产物可用性受 GitHub 保留期限限制。
- plan ID：6d922dc77d9fbacdd360446a2709694630b2510e510d88552c8a13acd61f3087。
- 模型 qwen3.8-flash；temperature=0.6；工具与模型调用上限各 200；诊断与复核输出预算各 2048；provider timeout=60s；自动重试 0；实验顺序 seed=20261209。
- 3 个共同评分困难案例，4 组共 12 次诊断，全部完成并评分；原始评分器保持不变。四组采用相同案例、基础模型和原始工具。

**源码版本边界：** 当前精简分支的算法主体来自第十三轮冻结提交 [c5fd7e9](https://github.com/Tdypositive/Cloud-OpsBench/tree/c5fd7e93b89b493b8328535d45bf871266323368)，与本实验冻结版本 3760a81 不同。本文件记录第十二轮历史实验，不是当前精简源码重新运行的结果；复现历史实验应检出其冻结版本及对应数据快照。

## 2. 对照组定义

| 组别 | CDEA | ASRS |
|---|---|---|
| 原始 Agent（baseline） | 关闭 | 关闭 |
| 研究内容一（CDEA） | 开启 | 关闭 |
| ASRS 消融组 | 关闭 | 开启 |
| 研究内容二（combined） | 开启 | 开启 |

## 3. 全部逐例结果

JRA 为联合根因定位正确性（0/1）；工具为实际计费工具调用，模型为请求数，Token 为输入与输出总量，自动读取为实际补查次数。abstain 表示未接受诊断，不计为正确定位。数据来自 score.json 的 diagnostics.runs 和 per_case_metrics。

| 案例 | 组别 | JRA | 结束状态 | 工具 | 模型 | Token | 自动读取 |
|---|---|---:|---|---:|---:|---:|---:|
| boutique/codedefect/83 | baseline | 1 | accept | 8 | 9 | 68779 | 0 |
| boutique/codedefect/83 | CDEA | 1 | accept | 7 | 4 | 27590 | 4 |
| boutique/codedefect/83 | ASRS | 1 | accept | 10 | 17 | 184037 | 0 |
| boutique/codedefect/83 | combined | 1 | accept | 7 | 6 | 44434 | 4 |
| boutique/codedefect/91 | baseline | 1 | accept | 5 | 7 | 64412 | 0 |
| boutique/codedefect/91 | CDEA | 1 | accept | 9 | 6 | 55897 | 5 |
| boutique/codedefect/91 | ASRS | 1 | accept | 10 | 17 | 245680 | 0 |
| boutique/codedefect/91 | combined | 0 | abstain | 9 | 6 | 61454 | 6 |
| boutique/performance/11 | baseline | 0 | accept | 16 | 19 | 274514 | 0 |
| boutique/performance/11 | CDEA | 1 | accept | 11 | 8 | 96922 | 6 |
| boutique/performance/11 | ASRS | 1 | accept | 7 | 11 | 80079 | 0 |
| boutique/performance/11 | combined | 0 | abstain | 25 | 25 | 519283 | 8 |

## 4. 四组完整汇总

| 指标 | baseline | CDEA | ASRS | combined |
|---|---:|---:|---:|---:|
| 正确/全部 | 2/3 | 3/3 | 3/3 | 1/3 |
| JRA | 66.67% | 100% | 100% | 33.33% |
| CA | 66.67% | 100% | 100% | 33.33% |
| FA | 66.67% | 100% | 100% | 33.33% |
| 诊断接受覆盖率 | 100% | 100% | 100% | 33.33% |
| 错误接受/已接受 | 1/3 | 0/3 | 0/3 | 0/1 |
| 平均实际工具调用 | 9.67 | 9.00 | 9.00 | 13.67 |
| 平均模型调用 | 11.67 | 6.00 | 15.00 | 12.33 |
| 平均 Token | 135901.67 | 60136.33 | 169932.00 | 208390.33 |
| 自动读取总数 | 0 | 15 | 0 | 18 |

### 官方过程指标（原生轨迹）

| 指标 | baseline | CDEA | ASRS | combined |
|---|---:|---:|---:|---:|
| MC | 0.7222 | 0.7778 | 1.0000 | 0.3889 |
| EOC | 0.5000 | 0.7778 | 1.0000 | 0.3889 |
| ECR | 0.3333 | 0.3333 | 1.0000 | 0.0000 |
| EE | 0.3000 | 0.5222 | 0.2952 | 0.3007 |
| steps | 10.6667 | 5.0000 | 10.0000 | 8.0000 |
| RAR | 0.0000 | 0.0000 | 0.0000 | 0.1176 |
| invalid_actions | 0.3333 | 0.0000 | 0.0000 | 0.0000 |

### 补充全过程证据审计（analysis.json）

| 指标 | baseline | CDEA | ASRS | combined |
|---|---:|---:|---:|---:|
| MC | 0.7222 | 1.0000 | 1.0000 | 0.8333 |
| EOC | 0.5000 | 1.0000 | 1.0000 | 0.6111 |
| ECR | 0.3333 | 1.0000 | 1.0000 | 0.6667 |
| EE | 0.3000 | 0.3752 | 0.2952 | 0.3340 |

补充审计包含自动读取证据，不替代官方评分；官方 steps 与实际计费工具调用次数为不同统计口径。

## 5. 实验发现与局限

- CDEA 相对原始 Agent 的 JRA 提高 33.33 个百分点（2/3→3/3），平均 Token 下降约 55.75%，平均模型调用由 11.67 降至 6.00。
- performance/11 中原始 Agent 错误接受，CDEA 正确接受，Token 由 274514 降至 96922（约 64.69%）；实际执行了 6 次自动读取。该配对结果支持进一步研究 CDEA 的诊断质量和证据获取效率，但不能单凭一次轨迹证明因果机制。
- ASRS 单模块组 JRA 达到 100%，官方 MC、EOC、ECR 均为 1.0，但平均模型和 Token 开销高于原始 Agent。
- 联合组仅 1/3 正确接受，另两次 abstain；score.json 的 terminal_draft_counts 显示其中一次正确草稿被拒绝、一次错误草稿未被接受，不能把两次均描述为拒绝正确根因。联合组未取得相对原始 Agent 的正向准确率增益，仍需解决算法间负向交互。
- analysis.json 记录独立证据人工评分数为 0。全过程证据闭合率是补充计算指标，不代表已独立验证归因证据充分性。
- 3 个案例均属于已暴露的开发困难案例，样本小、存在选择偏差，不构成独立盲测、统计显著性或泛化优势证明。后续应固定算法版本和预注册案例，采用同模型同预算的独立配对实验验证两项研究内容。

本文件替换原代表性实验记录，仅保留一次历史实验；不迁入旧实验日志、加密轨迹或修补文件，不更改当前源码和历史评分。
