# 第五十七阶段 · 同一批证据交付了什么，重复了什么

2026-12-25 · 独立 CDEA 开发回放 · [实验代码](https://github.com/Tdypositive/Cloud-OpsBench/commit/170668e8c55cc350284ae983a37bb17bec9cacb7) · [离线工作流](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/51640416087)

## 研究决定

保留原默认策略。精简两段固定说明仅减少全部请求字节的 0.44%。扩大查询等价范围也没有多识别一次重复读取。下一步重点检验**新增观测是否让模型区分了竞争解释**。单独统计证据送达、程序可核验变化、模型引用与首选变化。

[上一阶段](NODE_EVENT_NATIVE_RESULTS.md)三对完整真实诊断都答对，模型用量增加 47.0%。本轮没有调用真实模型，不具备估计这项开销会下降多少或 JRA 会如何变化的条件。未开启 ASRS、未使用候选验证集、未调整执行上限或评分器。

## 实验设计

以 [1e71762](https://github.com/Tdypositive/Cloud-OpsBench/commit/1e717629929faf7ffd06dfdd81851e8631508c4e) 的运行时为基准。复用原有归档筛选与完整性校验。154 份文件中 40 份没有首次编号复核事件，2 份日志不全，47 份未关联，4 份未对齐，留下 61 条已暴露开发轨迹，来自 45 个 Boutique 案例。14 个案例有多条轨迹。下列统计按轨迹或请求描述，不能视作 61 个独立样本。

同一段历史回答分别驱动原生执行器三次。A 关闭节点事件，B 开启节点事件，C 保留 B 的取证和事件交付，只改比较提示中两段固定说明的措辞。三组均开启有状态 CDEA。A 与 B 检查事件增量，B 与 C 检查措辞增量。每组 362 次模拟请求，均有 61 条轨迹提交。模拟输入输出用量为占位值，不用于计费或比较。

B 与 C 逐次核对请求差异只出现在渲染器生成的说明前缀。重新计算每次请求的哈希，排除计时和已单独验证的提示文本及哈希后，轨迹、观测、台账、干预记录、证据状态与最终输出一致。观测原文、缺失、冲突、引用和末尾自动观测 JSON 保持一致。固定回答保证可比性，同时也阻断了提示对模型后续选择的影响。未验证模型对两种措辞的理解是否相同。

**数据核对。** 本地初跑缺少一条轨迹所需的源码快照，自动读取计为 91 次。完整仓库工作流记录 99 次。补齐同版本快照、重跑该轨迹后，汇总的读取、交付和请求总字节与工作流一致。以下均按完整仓库结果报告。

## 查询等价

借鉴 [dot 的查询身份实现](https://github.com/Tdypositive/Cloud-OpsBench/blob/713bb1c3fefecba34aceed6d087542e33714dbb3/research/rca_evidence/runtime/cdea_query_identity.py)，分别核对原调用 W、同范围查询 Q、查询及成功返回内容 R。只在单条轨迹内比较。W 保留原参数值，比较时忽略 JSON 对象键顺序。Q 依原生注册模式核验参数、别名、默认值和输出视图，保留选择器拼写。R 还要求非空、无错误且返回原文字节的 SHA-256 相同。冲突后不再计为安全重复。此处只离线计数，未改写发出的参数或跳过调用。

| B 组的统计口径 | 次数 |
| --- | ---: |
| 实际读取 | 340，原生 241，CDEA 99 |
| 读取状态 | 已观测 325，未知 14，错误 1 |
| 审计范围 GetResources 与 DescribeResource | 235 |
| 参数或作用域未通过核验 / 通过核验但返回不可用 | 2 / 7 |
| 可比较读取 / 各轨迹内不同 Q 数之和 | 226 / 223 |
| 重复 R | 3，均由原生动作发起，其中 2 次此前仅由 CDEA 读取 |
| W 相同 / 写法不同 | 1 / 2 |
| 现有 action_key 能对应 / 扩展 Q 额外识别 | 3 / 0 |

3 次重复分布在 3 条轨迹。匹配键可对应不能保证在实际请求时具备复用资格。其他工具、失败重试、截断的可见内容及不同快照均不能据此跳过。

## 提示与交付

A 到 B 在 16 条轨迹各多一次调用，合计多 38,112 字节。B 到 C 改动 56 条轨迹的 181 次请求，其中机制说明 170 次，公共说明 11 次。以下为发送给模型的提示文本 UTF-8 字节，不含传输封装。

| 测量对象 | 字节 |
| --- | ---: |
| B 全部请求 | 12,779,117 |
| C 全部请求 | 12,722,873 |
| B 到 C 减少 | 56,244 |
| B 在线状态投影 | 363,935 |
| B 比较提示 | 666,725 |
| B 末尾自动观测区块 | 862,697 |
| B 节点事件区块 | 34,398 |

精简占比较提示的 8.44%。上表的四个区块是 B 的组成部分，不能当作相对原始 Agent 的额外开销。按每个自动返回的引用追踪，共有 83 份完整返回和 16 份事件摘录首次送达，无遗漏。只算序列化数据行，首次为 266,315 字节，197 次后续展示为 620,926 字节，占行字节的 69.98%。每次请求独立构造，删掉重复展示可能让模型看不到早先证据。该占比不能当成可直接节省的成本。

## 自动取证改变了什么

按[现有诊断变化分类器](../../../runtime/state/diagnostic_effect.py)为每次自动返回记录一个主要类别。判定变化包括支持或反驳，不保证判断正确。

| 主要变化 | 次数 |
| --- | ---: |
| 仅绑定对象的判定变化 | 52 |
| 机制、关联或竞争核验出现可归因变化 | 12 |
| 候选或关系变化 | 2 |
| 没有检测到所跟踪的变化 | 23 |
| 比较输入变化 | 10 |

把 B 组干预记录中 `scoped_node_history` 的回执编号与同轨迹动作的 `effect.outcome` 关联，16 次事件补查均落在 23 次未检测到变化之内。用[节点历史解析器](../../../runtime/acquisition/cdea_node_probe.py)独立核对，12 条轨迹（7 个案例）可确认节点从可调度转向不可调度的事件先后顺序，4 条（3 个案例）缺少成对事件。局部时序不能直接证明本次事故的起因。现有探针没有核验裁决权，这也解释了为何能读取新事实却未计入关键判定变化。不能凭此认定补查无用。

补齐源码后，10 次比较输入变化全部来自同一条开发轨迹。不能把这些变化解释为 10 个独立案例上的收益。

## 下一轮的可证伪问题

在同一诊断前缀固定候选、工具结果和输出协议，仅改变是否展示节点事件，按案例配对。保留无成对事件的负对照，同一案例的重复轨迹先在案例内汇总。预先区分事件是否送达、引用能否定位原文、模型是否正确解释先后顺序、首选是否改变以及最终错转对或对转错。保留未提交和失败的分母。若引用增加但净正确数无改善，结论止于过程变化。不得将事件顺序直接升级为 B/M/L/X 成立，不按案例或预算决定 CDEA 动作。

## 复现

本地另跑 7 项合成测试，覆盖别名与默认值、模式隔离、作用域、失败、冲突和说明文本误匹配。工作流的 1,350 项回归和 34 项专项测试与这 7 项分开计数。

在仓库根目录按上方工作流安装依赖，运行以下命令。回放使用归档回答和本地快照。汇总中的零计数字段可能省略。

```bash
export PYTHONPATH="$(python -B research/rca_evidence/runtime/rca_layout.py --tests)"
python -m unittest test_node_event_delivery_audit
python -u research/rca_evidence/audits/diagnosis/node_event_wire.py
```

[配对入口](../../../audits/diagnosis/node_event_wire.py) · [说明变体与逐请求断言](../../../audits/diagnosis/node_event_brief.py) · [查询与送达核对](../../../audits/diagnosis/node_event_receipts.py) · [合成反例](../../../tests/audits/test_node_event_delivery_audit.py)

<details>
<summary>复现节点事件与动作变化的交叉统计</summary>

以上述环境运行下列代码可替代最后一条回放命令。仅在回放进程内为离线审计添加统计，不改执行器。

```python
from collections import Counter, defaultdict
import node_event_wire as wire
import node_event_receipts as receipts

original = receipts.audit
counts, cases = Counter(), defaultdict(set)

def crosscheck(case, path):
    audit = original(case, path)
    effects = {a["ref"]: a["effect"]["outcome"]
               for a in wire.read(path / "result.json")["online_evidence"]["state"]["A"]}
    raw = {o["step"]: o["observation"] for o in wire.read(path / "observations.json")}
    for r in wire.read(path / "advice.json"):
        if r.get("trigger") != wire.TRIGGER:
            continue
        e = r["read"]["receipt"]
        status = wire.node_history(raw[e["step"]], e["args"]["name"])["status"]
        counts[status, effects[e["step"]]] += 1
        cases[status].add(case)
    return audit

receipts.audit = crosscheck
wire.main()
print(counts, {k: len(v) for k, v in cases.items()})
```

</details>
