# 微服务 RCA Agent：CDEA + ASRS

本目录是面向论文研究的精简源码版本。原始 Cloud-OpsBench Agent、工具、数据及评分器保留在仓库原有位置；研究代码独立于原始 Agent。算法主体来自第十三轮真实模型开发试点的冻结提交 [c5fd7e9](https://github.com/Tdypositive/Cloud-OpsBench/tree/c5fd7e93b89b493b8328535d45bf871266323368)，不是最新尚待真实模型验证的离线改动。

## 结构与入口

| 文件 | 职责 |
|---|---|
| runtime/run_agent.py | 单案例统一入口，四种算法开关 |
| runtime/native_baseline.py | 原始 Agent 对照 |
| runtime/native_treatment.py | 原始 Agent 与研究算法的运行时集成 |
| runtime/cdea.py、native_cdea_acquisition.py、advisor_plan.py | CDEA 证据需求、检查依赖、动作选择及执行 |
| runtime/asrs.py、asrs_decision.py、asrs_stop.py、asrs_semantic_stop.py | ASRS 候选核验、复核、接受与继续/未决控制 |
| runtime/asrs_state.py、evidence_ledger.py | 诊断状态及证据记录 |
| runtime/model_runtime.py | 模型调用及运行时控制 |
| runtime/native_main_experiment.py | 四组配对实验、报告和评分入口 |
| runtime/support/ | 运行所需的冻结源码与规则；layout.json 记录原路径和 SHA-256 |
| runtime/tests/ | 核心机制单元测试 |
| evidence_rules.json、information_items.json、object_relations.json、observation_policy.json、tool_capabilities.json | 领域规则、信息项、对象关系和工具能力 |

原有实验归档、临时修补记录、审计输出和历史实验日志不纳入本目录。原归档中仍被运行时加载的源码已经按文件提取，校验原 SHA-256，并保留必要的兼容层。不是对全部底层依赖的重写。新包装尚需独立运行回归。

## 运行

在仓库根目录执行：

```bash
python -m pip install -r research/rca_evidence/runtime/requirements.txt
python research/rca_evidence/runtime/run_agent.py check
PYTHONPATH=research/rca_evidence/runtime python -m unittest discover -s research/rca_evidence/runtime/tests -p 'test_*.py'
for mode in baseline cdea asrs combined; do
  python research/rca_evidence/runtime/native_treatment_smoke.py "$mode"
done
```

这些是待执行的检查命令，不是已经通过的测试记录。真实模型调用需自行配置 RCA_MODEL、RCA_API_BASE、RCA_API_KEY；禁止将凭据写入 Git。

```bash
python research/rca_evidence/runtime/run_agent.py run --case boutique/codedefect/83 --output /tmp/rca-demo --arm native_cdea_asrs --model qwen3.8-flash --qwen --ceiling 200 --diagnostic-tokens 2048 --review-tokens 2048 --authorize-live
```

可选 arm：native_baseline、native_cdea、native_asrs、native_cdea_asrs。只有明确授权才执行真实模型请求。

## 实验与边界

四组实验共用原始案例、工具、模型及预算，诊断时不得读取标准根因或参考轨迹，官方评分单独执行。官方原生轨迹过程指标不应与包含自动补查的补充过程审计混为一谈。完整真实轨迹及凭据保存在受控环境，不提交公共仓库。

本版的 ASRS 包含确定性及语义比较核验；受 Benchmark 观测范围限制，某些接受路径依赖有界语义证据，不等同于严格 B/M/L/X 全部独立成立。具体局限见 [代表性实验](EXPERIMENT.md)。该实验记录来自历史冻结源码及其对应数据快照，不能视为本次整理后重新运行的结果。新分支保留当前 main 原始标签与数据。
