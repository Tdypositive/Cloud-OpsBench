# ASRS 工作负载绑定恢复与 Liveness 探针有界确认

## 基线与边界
第三轮真实开发试点（f674de2）中分级两组均为 2/8 正式 JRA，合计4次正确正式确认、4次正确暂定归因、8次 stalled。新分支不改原始 Agent、Benchmark、官方评分器或全局 X。第三轮的历史结果不回填。

## 身份发现
在缺少 Pod 详情时，允许从同命名空间已观测 Deployment 清单或同名 Service 开始读取 Deployment，按明确的活跃 ReplicaSet 标识过滤真实 Pod 清单，只有唯一候选时提供读取动作。名称前缀仅用于发现，不构成 B 的证据。最终仍要求标签、真实 Pod/ReplicaSet/Deployment 归属与活跃控制器绑定；多候选、未知、跨命名空间、错误归属不获绑定资格。新增动作仅由分级停止补查规划使用，不改变自主组 Advisor。

实际 CI [48041797288](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48041797288) 302/302；[48041936619](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48041936619) 原生工具固定响应回放正式 accept，3次自动补查，1次复核。

## 探针有限判别域
新增 captured_liveness_peer_configuration_predicates，有限域仅含同一绑定容器的 Liveness 端口与协议谓词。先保持 B/M/L 独立证据资格，再要求单容器配置、当前容器及 Pod Ready、同一端口的 gRPC readiness peer、明确 liveness killing 和 restart 证据。协议错误要求实际 HTTP 响应异常、同端口协议不同；端口错误要求目标端口不同、协议相同、明确失败和独立同 IP 正向连接。证书检查引用与绑定及关联一致、明确域外原因。任何其他实质竞争解释仍阻止确认。Readiness 失败、OOM、配置/观测冲突不能通过；域外时序、内存和 readiness 机制未被排除。不能证明完整监听器清单、历史同次尝试或请求级根因。安全审计记录证书域及域外原因数量。

[48042497329](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48042497329) 306/306，通用性专项审计及冻结回放通过。新增使用已暴露 runtime/10 的原生工具回放（不读取标准答案），只在测试夹具中使用实际观测到的身份；验证器没有案例 ID、服务名或标准答案规则。该回放已提交 03575be，CI [48042674560](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/48042674560) 截至本文创建尚待最终结果。合成和固定响应回放均不是新真实 LLM 试点。

## 未完成
Readiness、启动、资源容量、创建、性能故障尚需独立机制和观测能力核验。没有新增付费 LLM 请求。需在冻结版本后验证真实模型的正确确认率、错误确认率和成本，且已暴露案例仅用于开发。
