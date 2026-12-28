# CDEA 动作选择与参数依赖回放

2026-12-21 · 开发验证 · [首次回放](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/50657168045) · [脚本](../../audits/diagnosis/selection_feedback_replay.py)

## 选择器变化

[候选排序](../../runtime/evidence/candidate_action_value.py)保留现有的动作准入、名义可达性、局部关联优先级、联合核验和多候选区分策略。仅当没有已声明的多候选区分机会，且原动作与替代动作质量同分时，才检查最新一次工具返回是否为某个候选补足了前提。

- 最新观测必须真实可用，能追溯到该候选当前仍成立的对象或机制判定。重复、失败、冲突、证据丢失和无法独立核实来源的连接结果均不触发。
- 必须有完整可执行的检查组，检查目标仍未知。只有唯一一项同分动作以这条观测为唯一依据并推进同一候选的后续核验时，才获得优先权。其他情形保留原排序，仍可能存在名称顺序偏差。
- 反馈不增加可执行动作，不改变证据状态或停止标准。剩余次数与费用不参与选择。

## 参数的来源与用途

[Service 参数解析](../../runtime/acquisition/cdea_service_parameters.py)先核实应用身份。在已有探针核验器提出同一后端连接测试时，缺少服务映射则先从已观测身份生成 Service 详情查询。重新规划时必须确认同名同命名空间、单条数值 TCP 路由、唯一后端 IP 及目标端口。若路由冲突或不可核实，停止该自动检查。原生 Agent 仍能自己选择工具。

[提交前规划](../../runtime/integration/advisor_plan.py)与[提交后 CDEA 规划](../../runtime/evidence/snapshot_read_plan.py)共享解析函数。参数映射的前置检查及转换端口后的 TCP 测试都只补充背景，没有机制、关联或竞争排除优先权。未转换且路由匹配时沿用原验证器条件。ASRS 的判定逻辑没有改动。

## 验证口径

回放历史观测前缀，重建 OnlineLedger，调用 NativeCDEA 的规划入口、机制过滤与排序。每个前缀分别关闭新增反馈、再关闭参数解析，比较同一前缀的选择。仅比较可提出的动作，未重放模型反应、语义候选更新及完整的介入触发时序。另从此前固定草稿及所有权补查轨迹中重建既有连接检查，比较真实快照工具返回。没有重新请求模型或使用标签选择动作。

## 结果

[最终配对回放](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/50657588956) · [代码提交](https://github.com/Tdypositive/Cloud-OpsBench/commit/ed802cc26f40180a6084a737c44571b8e88bd06e)

| 观测单位 | 结果 |
| --- | --- |
| 历史原始工具前缀 | 576 |
| 可提出检查的前缀 | 296 |
| 新增反馈改变选择 | 0 |
| 提交前参数校正改变选择 | 0 |
| 联合补查中可比较的连接检查 | 1 |
| 改查对外端口后取得明确成功返回 | 1 |
| 额外 Service 详情读取 | 1 |
| 该草稿获得接受 | 0 |

联合补查从未获得新 Service 详情的同一账本分别执行旧路径和新路径。旧路径使用探针端口，得到未知结果。新路径多一次查询，解析服务对外端口后得到可核实的成功响应。四项判定保持不变。两条路径未重复计算为两个案例。

[合成测试](../../tests/runtime/test_receipt_continuation.py)验证同分时的选择可以随新证据改变，并覆盖改名、候选不一致、冲突、重复和两条规划路径。历史前缀无动作变化，尚无反馈策略带来实际收益的证据。下一步应先统计触发条件分布，并估计仅靠上下文检查能否改变后续决策。不可用单次连通成功推断准确率提升。

### 复现

```bash
export PYTHONPATH="$(python -B research/rca_evidence/runtime/rca_layout.py --tests)"
python -m unittest discover -s research/rca_evidence/runtime
python -m unittest test_source_reachability
python research/rca_evidence/audits/diagnosis/selection_feedback_replay.py
```

后续[触发条件与同分对照](../stages/001-050/SELECTION_FUNNEL_RESULTS.md)覆盖 51 对备选动作。直接判定变化与同分反馈调用未在同一原始前缀出现。
