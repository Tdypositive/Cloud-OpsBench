# 运行代码指南

[研究首页](../README.md) · [算法设计](../ALGORITHM_DESIGN.md) · [运行测试](../tests/README.md)

## 跟踪一次诊断

1. 打开 [native_main_experiment.py](native_main_experiment.py) 查看各实验组的开关。原始组由 [native_baseline.py](native_baseline.py) 接入，研究组由 [native_treatment.py](native_treatment.py) 的 `execute` 接入。
2. 工具返回后，沿 [EvidenceLedger](state/evidence_ledger.py) 查看观测，再看 [OnlineLedger](state/cdea_online_state.py) 和 [OnlineGapHistory](state/cdea_lifecycle.py) 如何更新候选与缺口。实验是否开启这些模块取决于冻结配置。
3. 查看 v3 独立组时，从 `Context.build` 进入 [cdea_integrated.advance](acquisition/cdea_integrated.py)，再看 [缺口建议](acquisition/cdea_gap_guidance.py) 和 [动作筛选](acquisition/cdea_actions.py)。开启补查后，沿 [Supplements.plan](acquisition/cdea_supplement.py) 跟踪准入和选择。[优先级计算](acquisition/cdea_priority.py) 可以为候选打分，多项检查同时可行时该补查策略会放弃选择。
4. 查看旧版有状态联合组时，再看 [NativeCDEA.advance](integration/native_cdea_acquisition.py)、[cdea.select](acquisition/cdea.py)、[ASRS 入口](stopping/asrs.py)、[候选判定](stopping/asrs_decision.py) 和 [停止动作](stopping/asrs_stop.py)。v3 的 `evidence_guidance` 开关与 ASRS 互斥。

[实际调用与依赖](../audits/README.md#运行时调用审计)列出每组走过的路径和未覆盖的情况。[模块清单](../experiments/results/runtime_inventory.csv)可按目录、入口和实验组筛选。

## 文件分工

| 目录 | 查找内容 |
| --- | --- |
| [acquisition](acquisition/) | CDEA 的动作、依赖、筛选、排序和补查 |
| [stopping](stopping/) | ASRS 的判定、停止条件与复核触发 |
| [state](state/) | 观测、候选、缺口、进度与状态摘要 |
| [integration](integration/) | 原生调用、回执交付、模型适配与恢复 |
| [evidence](evidence/) | 对象范围、证据来源、候选比较 |
| [review](review/) | 语义复核、响应解析与证据核验 |
| [experiments](experiments/) | 实验执行、预检和费用管理 |
| [offline](offline/) | 观测写出、提交前审计、语义证据和冒烟检查 |

历史 [CDEA 与 ASRS 配对脚本](../audits/pairs/) 和[第七、八轮分析](../audits/rounds/)已移到运行目录之外。用原模块名导入时，先按下节设置 `PYTHONPATH`。按路径运行时，参见[配对复现说明](../audits/README.md#配对脚本复现)。

## 导入与复现

[run_agent.py](run_agent.py) 是旧版统一入口。[adapters.py](adapters.py) 在临时目录中恢复历史实现。两者与当前实验入口共用原来的 Python 模块名，以便复用历史代码。

从仓库根目录执行下列命令可查看入口参数。单独导入子目录模块或运行离线脚本时，请先在当前终端设置模块路径。

```bash
p=research/rca_evidence
python -B "$p/runtime/run_agent.py" --help
python -B "$p/runtime/native_main_experiment.py" --help
export PYTHONPATH="$(python -B "$p/runtime/rca_layout.py")"
```

[rca_layout.py](rca_layout.py) 明确列出各组的搜索路径。保留唯一的模块文件名，新增分组时同步登记路径。历史工作流的固定路径和源文件指纹对应各自冻结的提交。重跑旧批次需使用该批次的原始提交。新目录下应重新生成执行计划。
