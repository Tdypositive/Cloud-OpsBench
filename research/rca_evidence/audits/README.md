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
| [rounds](rounds/) | 历史轮次的专项脚本，含旧批次执行器 |
| [verify](verify/) | 已有回放结果的逐文件比较脚本 |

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
