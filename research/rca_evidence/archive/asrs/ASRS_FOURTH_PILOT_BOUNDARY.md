# 第四轮真实开发试点前冻结与剩余证据限制

## 变更范围
从第三轮真实试点 f674de2 后新增的分级算法修改包括：工作负载身份发现、两类 Liveness 配置判别、CPU/内存全节点绝对容量不可行性、CPU/内存/Pod 数量配额与账户状态判别。核心代码截至 822d4ea 已通过 313 项回归及原生固定响应回放（48044390841）；第三轮结果保持不变。严格全局 X、原始 Agent、CDEA、Benchmark 与官方评分器不改。14种有界机制是可用证书类型，不是覆盖率或准确率。

## 剩余源能力审计
在已暴露的 startup/55 原生工具缓存（只检查观测，未读取 metadata 标签）中，绑定 Pending 容器的当前镜像、401 anonymous authorization rejection、明确的 imagePullSecret 检索警告和 Deployment template 引用均可见；命名空间 Secret 清单三种显示方式都返回空字符串。空字符串无法区分真正无对象、不可用与缓存缺失，401 不能证明缺失 Secret 是唯一原因。现有 image_failure 对 DNS 和镜像引用的匹配事件可建立 B/M/L，但没有独立仓库/DNS 观测供有界竞争反证。不新增接受证书、不请求 Secret 数据内容、不把 Secret 的名字当作根因证据。
performance/1 的 GetAlerts 仅有 Service CPU throttling、CPU rate、latency 与 Node CPU utilization 聚合告警；检查的缓存没有独立 Pod 时间序列、受控网络测量或 request-path 对照工具。该案例不能证明整个 Benchmark 所有性能观测都不可用；当前验证器没有合格的路径与时间窗绑定能力。不因服务级聚合告警而建立 Pod 或节点根因正式确认。
新增安全审计 lead_source：固定 validator family、已知 link limit/coverage limit、scope 是否绑定、读建议数量及少量固定布尔值，不输出候选身份、Secret 名称、模型文本、原始观测或参数。此字段仅事后计算，不改变诊断。
 
## 第四轮计划
沿用相同八个已暴露案例、四组、Qwen3.8-flash、20 tool/30 model、550 completion tokens/调用、temperature 0.6、相同组序 seed；新版本只作为开发阶段重复。32次诊断最大960次模型请求、640次工具调用（另一次连通性探测）；实际 token 输入不受此上限控制，成本未知。对比正式 JRA、正确/错误确认、暂定归因、成本、域覆盖与具体拒绝的来源类型。不得把四次相同案例重复作为独立测试集或证明统计显著性。若未取得完整矩阵，不当作完整试点。原始提示/响应不上传公共产物；该限制意味着无法复原每个 LLM 自主决策的完整文本。独立正式评估尚未建立。
