# 离线分析和复算

[研究首页](../README.md) · [数据索引](../experiments/README.md) · [阶段记录](../archive/STAGES.md)

只看统计结果时，先用[七个汇总脚本](../experiments/README.md#本地复算)读取已保存的数据。需要核对某一步如何得出时，再查对应的轨迹分析程序。

| 目录 | 主要用途 |
| --- | --- |
| [stages_100_114](stages_100_114/) | 在线摘要、缺口、依赖、动作选择与来源追踪 |
| [stages_071_099](stages_071_099/) | 首稿、交付、补查前缀与静默对照 |
| [diagnosis](diagnosis/) | CDEA、ASRS、取证来源和提交行为分析 |
| [analysis](analysis/) | 轨迹读取、通用观测分析与对照工具 |
| [blind](blind/) | 盲评设计、批次记录和结果分析 |
| [pairs](pairs/) | 冻结版本的 CDEA 配对、排序消融与 ASRS 配对回放 |
| [rounds](rounds/) | 历史轮次的专项脚本，含旧批次执行器 |
| [verify](verify/) | 已有回放结果的逐文件比较脚本 |

## 运行时调用审计

[模块清单 CSV](../experiments/results/runtime_inventory.csv) · [函数统计 JSON](../experiments/results/runtime_usage.json) · [实测版本 70f6814](https://github.com/Tdypositive/Cloud-OpsBench/commit/70f68148bf5e0cf9ac163ba31ac84b4b9553261f) · [回放日志](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/52373792680/job/161996510811)

**阅读 v3 从 [cdea_integrated.py](../runtime/acquisition/cdea_integrated.py) 开始。** 三组 CDEA 独立回放都通过 `Context.build` 进入 `advance`，使用在线账本、缺口记录和 `decide` 生成建议。旧的 [cdea.py](../runtime/acquisition/cdea.py) 在首稿回放和旧版联合测试中仍有用途。单看文件名容易把这两条路径混在一起。

### 实际执行了什么

每格表示至少调用过一次该函数的轨迹数。同一条轨迹多次进入只计一次。各列的样本和开关如下，不可相加当作独立案例。

| 函数或指标 | v3 | 直接补查 | 选择性补查 | 首稿回放 | 旧版联合测试 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 样本数 | 136 | 136 | 136 | 107 | 1 |
| 至少一个函数执行过的模块数 | 56 | 59 | 58 | 33 | 83 |
| `OnlineLedger.append` | 136 | 136 | 136 | 0 | 1 |
| `OnlineGapHistory.observe` | 136 | 136 | 136 | 0 | 0 |
| `cdea_integrated.decide` | 136 | 136 | 136 | 0 | 0 |
| `cdea_actions.select_check` | 118 | 118 | 118 | 100 | 1 |
| `Supplements.plan` | 0 | 136 | 136 | 0 | 0 |
| `cdea_priority.score` | 0 | 73 | 73 | 0 | 0 |
| `NativeCDEA.advance` | 0 | 0 | 0 | 0 | 1 |
| `cdea.select` | 0 | 0 | 0 | 107 | 1 |
| `asrs_snapshot.evaluate_snapshot_candidates` | 136 | 136 | 136 | 107 | 1 |
| `asrs_decision.decide` | 0 | 0 | 0 | 107 | 1 |
| `asrs_stop.choose` | 0 | 0 | 0 | 0 | 1 |

**补查计划、打分和执行分属三个步骤。** 两种补查配置都在 136 条轨迹中进入计划函数，73 条进入评分。[choose](../runtime/acquisition/cdea_supplement.py) 遇到范围不明或多项可行检查时放弃选择，不按最高分打破歧义。选择性策略还要求能补齐对象和机制的联合证据或支持因果关联。按[执行记录](../experiments/results/FIXED107.json)，直接组在 73 条轨迹追加了 80 次读取，选择性组只在 1 条轨迹追加了 1 次。

**取证与停止共用了证据判定代码。** 三个独立组都评估候选，且均有 121 条轨迹读取 `Finding.verdict`，没有调用 `asrs_decision.decide` 或 `asrs_stop.choose`。按 `asrs_` 前缀移走所有文件会破坏 CDEA 的证据处理。

- [固定动作回放](stages_100_114/fixed107.py)从 139 条历史轨迹中保留 95 个案例的 136 条严格轨迹。三组各用相同的 620 个原生工具步骤。启用 v3、地址比较和缺口记录，关闭 ASRS。加入跟踪后，第 107 阶段结果与存档按 JSON 内容一致。固定模型输出只能验证执行路径，无法衡量诊断准确率变化。
- [首稿回放](diagnosis/score_frozen_gates.py)从 112 条历史记录中取得 107 份首稿。窗口包含提交前的动作重算、分级判定与严格判定对照，均为离线复算。
- [联合测试](../runtime/offline/native_qualified_feedback_smoke.py)只检查一条脚本化的有状态 CDEA 与 ASRS 反馈路径。[原生入口](../runtime/native_treatment.py)禁止同时开启 v3 的 `evidence_guidance` 与 ASRS，联合测试不能证明两者已接通。

### 运行目录与历史实验的边界

[迁移前清单](https://github.com/Tdypositive/Cloud-OpsBench/blob/378f3e5ef3502dd5117f9ef3e8c532d371aa4624/research/rca_evidence/experiments/results/runtime_inventory.csv)有 222 个模块。本次把 16 个独立脚本移出运行目录，排除路径配置和测试入口后剩 206 个模块。从 `native_main_experiment`、`native_treatment`、`native_baseline` 和 `run_agent` 出发，普通导入共覆盖 156 个模块。五组观测窗口合计覆盖 108 个不同模块，含两个测试辅助模块。

| CSV 中的 coverage | 数量 | 处理建议 |
| --- | ---: | --- |
| `both` | 106 | 入口可达且已执行，保留并区分不同实验开关 |
| `static_only` | 50 | 入口可达但窗口内未执行，先核对初始化、结果写入、恢复及复核分支 |
| `observed_only` | 2 | 隔离探针与模拟模型回复由测试注入，单独归类 |
| `neither` | 48 | 21 个在 offline，其余 27 个仍要核对独立入口、测试和历史工作流 |

1. **历史配对与轮次回放。** 7 个配对和消融入口在 [pairs](pairs/)，第七轮失败回放和第八轮的 8 个分析脚本在 [rounds](rounds/)。仍可按原模块名导入。按文件路径运行时，将原来的 `runtime/offline/` 改成对应的新目录，参数不变。原批次工作流仍使用各自的冻结提交。
2. **再区分历史分析和诊断模块。** `cdea_inheritance` 被第 109 阶段分析引用，`cdea_resource_contrast` 和 `cdea_static_contrast` 分别被性能配对和历史前缀分析引用。先保留复算入口。仅凭本次未执行，无法确认任何一个模块可以删除。
3. **保留跨目录依赖。** [independent_evidence](../runtime/offline/independent_evidence.py) 用于写出观测，[asrs_runtime_audit](../runtime/offline/asrs_runtime_audit.py) 依赖 [pre_submit_audit](../runtime/offline/pre_submit_audit.py)，[semantic_partial_evidence](../runtime/offline/semantic_partial_evidence.py) 由语义复核相关代码引用。整目录移走会遗漏这些调用。

### 配对脚本复现

[原生配对](pairs/cdea_native_pairs.py)要求相同前缀下的动作池和直接填补排序不变。[建议扩展配对](pairs/cdea_offer_pairs.py)允许动作池变化，单独记录机会数。二者共用[样本读取、工具回执、指纹和计划摘要](pairs/paired_replay_helpers.py)，分别保留冻结版本、运行循环和比较规则。

在本分支的提交消息中加入 `[replay-pairs]`，可由[离线验证任务](../../../.github/workflows/rca-evidence-tests.yml)对照迁移前后的两个脚本。各用独立进程加载三个冻结版本，逐字节核对每个版本的轨迹和每组汇总。中间文件只保留在临时目录。该验证仅涉及旧版 Advisor，不能据此推断当前 Agent 的准确率。

### 范围与复算

[静态分析](analysis/runtime_inventory.py)记录各入口的传递依赖及直接引用方，包含条件导入，无法穷尽动态加载和归档实现。`workflow_file_count` 只统计提到同名 Python 文件的工作流数量，可能包含旧路径。[函数跟踪](analysis/runtime_usage.py)只计当前线程执行的具名运行时函数。原生回放只看 `CloudOpsHarness.run_case`，不含外部初始化与结果落盘。首稿组单独跟踪离线 `replay`。

使用下节所列环境，从仓库根目录运行。设置模块路径后，用存档统计重建 CSV。最后一段可选，用于重新测量五组覆盖并与存档比对。没有真实模型请求。

```bash
(
  set -euo pipefail
  p=research/rca_evidence
  export PYTHONPATH="$(python -B "$p/runtime/rca_layout.py" --tests)"
  python -B -m unittest test_runtime_inventory
  python -B "$p/audits/analysis/runtime_inventory.py" | cmp - "$p/experiments/results/runtime_inventory.csv"

  for scope in gates combined acquisition; do
    PYTHONHASHSEED=99 python -B "$p/audits/analysis/runtime_usage.py" "$scope"
  done | python -c '
import json, sys
observed = {k: v for line in sys.stdin for k, v in json.loads(line).items()}
if observed != json.load(open(sys.argv[1])):
    raise SystemExit("Coverage changed")
' "$p/experiments/results/runtime_usage.json"
)
```


## 第 114 阶段复算

[动作来源审计](stages_100_114/generation114.py) 使用历史轨迹与冻结结果。需要完整仓库、Python 3.11、运行依赖、Pygments 2.19.2、tiktoken 0.9.0 和 cl100k_base 编码。该脚本禁用模型调用。下列命令从仓库根目录运行，在临时文件中比较输出。

```bash
(
  set -eu
  p=research/rca_evidence
  export PYTHONPATH="$(python -B "$p/runtime/rca_layout.py" --tests)"
  tmp=$(mktemp)
  trap 'rm -f "$tmp"' EXIT
  PYTHONHASHSEED=99 python -B "$p/audits/stages_100_114/generation114.py" > "$tmp"
  cmp "$p/experiments/results/GENERATION114.json" "$tmp"
)
```

详细结论见[验收记录](../archive/CDEA_VALIDATION.md)。其他历史脚本可能依赖独立工作区、原始批次授权或指定提交，不宜批量执行。
