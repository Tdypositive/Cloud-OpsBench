# 代表性真实模型开发实验：第十三轮 Hard-only

## 来源与配置

- 实验日期：2026-12-09（UTC）。
- 冻结源码：[c5fd7e93b89b493b8328535d45bf871266323368](https://github.com/Tdypositive/Cloud-OpsBench/tree/c5fd7e93b89b493b8328535d45bf871266323368)。
- 原始运行：[48351502991](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48351502991)，发生中断，未完成全部计划。
- 单一未启动任务续跑：[48360886423](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48360886423)，仅补齐 boutique/codedefect/91 的 CDEA 组，4 次模型请求、8 次工具调用。
- 最终完整审计：[48362164652](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48362164652)，12 次完整诊断、3 个共同评分案例；审计未增加模型调用。
- 完整评分产物：[16311643607](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48360886423/artifacts/16311643607)；机制审计产物：[16312796590](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48362164652/artifacts/16312796590)。产物可用性受 GitHub 保留期限限制。
- plan ID：66514e06c45917d9b56290200353abb9541c60cf6d0ae2d5e33e5ee8a16127ff。
- 父归档 SHA-256：9dedd817bd4192dc98cb980142a0365fc4c68e5d721e32a17d1797b4bd91d96c；子归档 SHA-256：ad76420b858ac46a6a85d885f42a8f8640916142e8a4273fba33f33741e8398a。
- 模型 qwen3.8-flash，temperature=0.6，Qwen thinking 关闭，工具及模型调用上限各 200，诊断/复核输出预算各 2048，seed=20261209 用于实验顺序。四组采用相同案例、基础模型及原始工具，保留历史评分口径。

这是经过开发过程暴露的少量困难案例的代表性结果，不是独立盲测或论文主实验。当前精简分支没有重新执行这些实验，保留的算法来自上述冻结提交；新包装和当前 main 标签快照不应冒充历史实验环境。

## 完整逐例结果

JRA 为联合根因定位正确性（0/1），工具为实际计费调用，模型为模型请求数；Token 为总量。

| 案例 | 组别 | JRA | 结束状态 | 工具 | 模型 | Token |
|---|---|---:|---|---:|---:|---:|
| boutique/codedefect/83 | baseline | 1 | accept | 6 | 8 | 65095 |
| boutique/codedefect/83 | CDEA | 1 | accept | 8 | 5 | 33986 |
| boutique/codedefect/83 | ASRS | 1 | accept | 9 | 15 | 140596 |
| boutique/codedefect/83 | combined | 1 | accept | 8 | 7 | 51030 |
| boutique/codedefect/91 | baseline | 1 | accept | 6 | 8 | 74227 |
| boutique/codedefect/91 | CDEA | 0 | accept | 8 | 4 | 36988 |
| boutique/codedefect/91 | ASRS | 1 | accept | 9 | 14 | 180138 |
| boutique/codedefect/91 | combined | 1 | accept | 9 | 8 | 76661 |
| boutique/performance/11 | baseline | 1 | accept | 13 | 15 | 216900 |
| boutique/performance/11 | CDEA | 0 | accept | 25 | 34 | 1280317 |
| boutique/performance/11 | ASRS | 0 | format_incomplete | 7 | 12 | 86375 |
| boutique/performance/11 | combined | 1 | accept | 28 | 25 | 444703 |

## 四组汇总（按上述逐例结果计算）

| 组别 | 正确/全部 | JRA | 接受/全部 | 错误接受/已接受 | 平均工具 | 平均模型 | 平均 Token |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | 3/3 | 100% | 3/3 | 0/3 | 8.33 | 10.33 | 118740.67 |
| CDEA | 1/3 | 33.33% | 3/3 | 2/3 | 13.67 | 14.33 | 450430.33 |
| ASRS | 2/3 | 66.67% | 2/3 | 0/2 | 8.33 | 13.67 | 135703.00 |
| combined | 3/3 | 100% | 3/3 | 0/3 | 15.00 | 13.33 | 190798.00 |

### 证据过程指标

| 组别 | 官方 MC | 官方 EOC | 官方 ECR | 补充全过程 MC | 补充全过程 EOC | 补充全过程 ECR |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| CDEA | 0.5556 | 0.5556 | 0.3333 | 1.0000 | 0.7778 | 1.0000 |
| ASRS | 0.6667 | 0.6667 | 0.6667 | 0.6667 | 0.6667 | 0.6667 |
| combined | 0.5556 | 0.5556 | 0.3333 | 1.0000 | 0.7778 | 1.0000 |

官方指标按原生轨迹计算；补充审计包含自动读取的证据，不替代官方结果。

## 分析

联合算法在三个案例全部正确，优于本轮两个单模块组，但与原始 Agent 准确率持平，且平均工具、模型、Token 开销更高。codedefect/91 的联合组审计记录了 7 次自动读取及一次有针对性的语义区分检查，新的材料进入核验；该案例说明复核机制确实执行，不证明反事实因果效应。performance/11 联合组仍有较高诊断开销。ASRS 单模块组有一次格式不完整；不能将其计作正确接受。

确定性核验层在部分语义接受路径中仍存在未知条件，接受依据为有界比较性语义证据，而非严格 B/M/L/X 全部独立成立。本轮盲审材料导出 12 份，但独立人工评分为 0，不能以此宣称归因证据质量已获独立验证。三例结果不足以支持统计显著性、泛化优势或成本优势。

本文件仅保留一次真实开发实验的完整数字、来源和局限。原始加密轨迹仍由原运行保管，不复制到精简分支。
