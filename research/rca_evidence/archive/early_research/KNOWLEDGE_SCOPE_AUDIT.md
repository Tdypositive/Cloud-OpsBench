# 57 条领域知识与快照验证器对照

2026-12-21 · [返回知识规范](../../DOMAIN_KNOWLEDGE.md) · [离线审计](../../audits/knowledge_scope_audit.py) · [完整日志](https://github.com/Tdypositive/Cloud-OpsBench/actions/runs/50649651257)

**主要发现**　同一故障名称在知识库与快照验证器中可能对应不同范围的命题。应保留观测能够支持的局部判断，并单独检验它能否解释本次请求失败。

## 1. 覆盖范围

为每个条目生成相应类型的虚构对象，在空账本上调用当前可观测模式的快照验证器。57 条中有 39 条进入专门路径，18 条返回 uncovered。39 条分为调度 7、容器运行 6、启动 3、服务 3、配额 3、账户 1、节点组件 4、性能 4 和代码 8。分派成功仅说明实现识别此候选。性能可能只有聚合指标，代码可能只有静态源码，不能据此认定机制可确认。

[工具清单](../../configs/tool_capabilities.json)中有 12 个不同工具名、13 条声明，其中 GetResources 分 v1 和 v2。29 项检查的潜在输出加上可推导字段，在词汇层面覆盖全部条目的支持、反驳和归因需求。该检查不保证参数可绑定、证据存在或适用于同一对象与时点。举例而言，日志可能包含监听信息，并不能保证每次都能找到实际监听端口。

JSON 的 competitors 是排查提示，Python 的 known_rival_causes 是给定范围内的候选集合。两者不能按集合差直接判为漏洞。尤其是节点身份未绑定时，空账本无法建立节点竞争范围。日志中每条 MAP 记录均含两组名称及初始范围。

## 2. 同一草稿的两种判定

延续[上一轮输入筛选](../../DOMAIN_KNOWLEDGE.md)，112 条历史开发轨迹包含 107 份草稿。共享相同已观测证据、候选、拟执行检查和格式有效假设，比较严格门与可观测分级门。未调用模型、未读取正确答案、未新增诊断工具观测。

| 首位候选 | 草稿数 | 严格接受 | 可观测局部接受 |
| --- | ---: | ---: | ---: |
| 缺少 ServiceAccount | 8 | 0 | 6 |
| CPU 配额超限 | 4 | 0 | 3 |
| 其余 | 95 | 0 | 0 |
| 合计 | 107 | 0 | 9 |

分级门另有 91 份需要更多证据、7 份停滞。9 份差异均为 resolved_observable_local，X 均未知。严格确认、有限范围内的局部接受、最终正式提交及官方判对是不同事件。不能把 9 份当作正确诊断、错误放行或准确率增益。

- **账户缺失**。JSON 要求核实创建尝试时同命名空间内的账户情况。[快照实现](../../runtime/stopping/asrs_snapshot.py)使用控制器链、创建拒绝记录与副本不足判断局部影响。采集时账户存在会限制当前关联，不能倒推出拒绝时也存在。
- **CPU 配额**。JSON 要求核对同次准入的使用量、请求量和硬上限。快照实现从已记录拒绝及约束维度判断，并区分近期拒绝和历史记录。未逐条复核同次准入完整材料前，不得将局部接受升级为穷尽性归因。
- 对每份局部接受，下一步独立审查对象链、拒绝时点、当前副本缺口、竞争机制和可用反证。优先检查遗漏反证和客观不可达之间的区别。

## 3. 受控反例

使用[已有合成夹具](../../tests/runtime/test_asrs_workload.py)与[服务验证器](../../runtime/stopping/asrs_workload.py)，每个候选分别测试缺少所有者、配置匹配、配置失配，共 9 次。每次单独给出一个候选，没有客户端失败记录。前两类共 6 次均未接受。失配时的结果如下。

| 失配类型 | M | L | 分级门 | 解释边界 |
| --- | --- | --- | --- | --- |
| 选择器排除已绑定就绪后端，端点为空 | 支持 | 支持 | 有界局部接受 | 可解释本地路由缺少后端，未验证失败请求实际经过此路由 |
| 数值目标端口与就绪探测不一致 | 支持 | 未知 | 暂缓 | 发现配置差异，未证实其他端口无监听。JSON 的机制命题要求更强证据 |
| 传输协议与已绑定后端声明不一致 | 支持 | 支持 | 有界局部接受 | 配置不一致不能证明实际客户端传输方式 |

三组失配的 X 均未知，严格门均未接受。此处是 resolved_bounded_local 合成对照，与历史回放的 resolved_observable_local 分开计数。不能按本结果一律放宽或收紧停止条件。

## 4. 逐条索引

由 [JSON 原文](../../configs/evidence_rules.json)和本次 MAP 输出生成。验证器省略 snapshot_ 前缀。加号表示同组必需字段。“同列字段”表示与支持列需要相同字段，判定方向及条件不同。最后一列统计历史首位候选草稿数 / 分级接受数。106 份在表中，另 1 份首位名称不在 JSON 中，已计入总分母。零出现不表示无用。表中 18 个 uncovered 项有 4 份首位草稿。未逐项证明所有语义条件等价。

| 机制 | 对象 | 验证器 | 支持所需 | 反驳所需 | 归因所需 | 草稿 / 接受 |
| --- | --- | --- | --- | --- | --- | ---: |
| `namespace_cpu_quota_exceeded` | namespace | quota | quota + request + creation_event | 同列字段 | creation_event + workload_status + event_link | 4 / 3 |
| `namespace_memory_quota_exceeded` | namespace | quota | quota + request + creation_event | 同列字段 | creation_event + workload_status + event_link | 1 / 0 |
| `namespace_pod_quota_exceeded` | namespace | quota | quota + request + creation_event | 同列字段 | creation_event + workload_status + event_link | 1 / 0 |
| `namespace_service_quota_exceeded` | namespace | uncovered | quota + request + creation_event | 同列字段 | creation_event + service_inventory + client_failure + event_link | 0 / 0 |
| `namespace_storage_quota_exceeded` | namespace | uncovered | quota + request + creation_event | 同列字段 | creation_event + pvc_state + workload_status + event_link | 0 / 0 |
| `missing_service_account` | app | account | workload_config + account_inventory | 同列字段 | creation_event + workload_status + event_link | 8 / 6 |
| `node_cordon_mismatch` | app | scheduling | pod_spec + node_inventory + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 2 / 0 |
| `node_affinity_mismatch` | app | scheduling | pod_spec + node_inventory + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 6 / 0 |
| `node_selector_mismatch` | app | scheduling | pod_spec + node_inventory + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 10 / 0 |
| `pod_anti_affinity_conflict` | app | scheduling | pod_spec + pod_inventory + node_inventory + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 4 / 0 |
| `taint_toleration_mismatch` | app | scheduling | pod_spec + node_inventory + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 12 / 0 |
| `cpu_capacity_mismatch` | app | scheduling | pod_spec + node_resources + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 3 / 0 |
| `memory_capacity_mismatch` | app | scheduling | pod_spec + node_resources + scheduler_event | 同列字段 | scheduler_event + workload_status + event_link | 9 / 0 |
| `node_network_delay` | node | performance_context | node_placement + network_measurement | 同列字段 | client_failure + dependency + node_placement + event_link | 0 / 0 |
| `node_network_packet_loss` | node | performance_context | node_placement + network_measurement | 同列字段 | client_failure + dependency + node_placement + event_link | 0 / 0 |
| `containerd_unavailable` | node | component | node_component + node_placement | 同列字段 | pod_state + creation_event + node_placement + event_link | 0 / 0 |
| `kubelet_unavailable` | node | component | node_component + node_placement | 同列字段 | pod_state + node_inventory + node_placement + event_link | 3 / 0 |
| `kube_proxy_unavailable` | node | component | node_component + node_placement | 同列字段 | client_failure + endpoint_state + node_placement + event_link | 0 / 0 |
| `kube_scheduler_unavailable` | node | component | node_component | 同列字段 | pod_state + scheduler_event + event_link | 0 / 0 |
| `image_registry_dns_failure` | app | startup | pod_spec + image_event | 同列字段 | image_event + pod_state + event_link | 2 / 0 |
| `incorrect_image_reference` | app | startup | pod_spec + image_event | 同列字段 | image_event + pod_state + event_link | 5 / 0 |
| `missing_image_pull_secret` | app | startup | pod_spec + secret_inventory + image_event | 同列字段 | image_event + pod_state + event_link | 2 / 0 |
| `pvc_selector_mismatch` | app | uncovered | pvc_state + pv_inventory | 同列字段 | storage_event + workload_status + event_link | 0 / 0 |
| `pvc_storage_class_mismatch` | app | uncovered | pvc_state + pv_inventory + storage_class | 同列字段 | storage_event + workload_status + event_link | 0 / 0 |
| `pvc_access_mode_mismatch` | app | uncovered | pvc_state + pv_inventory | 同列字段 | storage_event + workload_status + event_link | 0 / 0 |
| `pvc_capacity_mismatch` | app | uncovered | pvc_state + pv_inventory | 同列字段 | storage_event + workload_status + event_link | 0 / 0 |
| `pv_binding_occupied` | app | uncovered | pvc_state + pv_inventory | 同列字段 | storage_event + workload_status + event_link | 0 / 0 |
| `volume_mount_permission_denied` | app | uncovered | pod_spec + storage_event + logs | 同列字段 | pod_state + storage_event + event_link | 0 / 0 |
| `container_memory_limit_too_low` | app | runtime | workload_config + pod_state + resource_measurement | 同列字段 | pod_state + workload_status + event_link | 3 / 0 |
| `liveness_probe_incorrect_protocol` | app | runtime | probe_config + listener + probe_event | 同列字段 | probe_event + pod_state + event_link | 5 / 0 |
| `liveness_probe_incorrect_port` | app | runtime | probe_config + listener + probe_event | 同列字段 | probe_event + pod_state + event_link | 2 / 0 |
| `liveness_probe_incorrect_timing` | app | runtime | probe_config + probe_event + startup_timing | 同列字段 | probe_event + pod_state + event_link | 0 / 0 |
| `readiness_probe_incorrect_protocol` | app | runtime | probe_config + listener + probe_event | 同列字段 | probe_event + endpoint_state + client_failure + event_link | 2 / 0 |
| `readiness_probe_incorrect_port` | app | runtime | probe_config + listener + probe_event | 同列字段 | probe_event + endpoint_state + client_failure + event_link | 2 / 0 |
| `service_selector_mismatch` | app | service | service_config + pod_inventory + backend_binding | 同列字段 | endpoint_state + client_failure + dependency + event_link | 5 / 0 |
| `service_port_mapping_mismatch` | app | service | service_config + backend_binding + listener | 同列字段 | endpoint_state + client_failure + dependency + event_link | 1 / 0 |
| `service_protocol_mismatch` | app | service | service_config + backend_binding + listener + client_config | 同列字段 | endpoint_state + client_failure + dependency + event_link | 1 / 0 |
| `service_env_var_address_mismatch` | app | uncovered | workload_config + service_inventory + client_config | 同列字段 | client_failure + dependency + event_link | 2 / 0 |
| `pod_cpu_overload` | app | performance_context | pod_state + resource_measurement | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `pod_network_delay` | app | performance_context | pod_state + node_placement + network_measurement | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `service_sidecar_port_conflict` | app | uncovered | pod_spec + listener + logs | 同列字段 | pod_state + client_failure + event_link | 0 / 0 |
| `service_dns_resolution_failure` | app | uncovered | client_config + service_inventory + dns_measurement | 同列字段 | client_failure + dependency + event_link | 1 / 0 |
| `mysql_invalid_credentials` | app | uncovered | client_config + db_error + db_config | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `mysql_invalid_port` | app | uncovered | client_config + listener + db_config | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `missing_secret_binding` | app | uncovered | workload_config + secret_inventory + creation_event | 同列字段 | creation_event + pod_state + event_link | 0 / 0 |
| `db_connection_exhaustion` | app | uncovered | db_error + db_capacity | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `db_readonly_mode` | app | uncovered | db_config + db_error | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `gateway_misrouted` | app | uncovered | gateway_config + client_config + service_inventory | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `deployment_zero_replicas` | app | uncovered | workload_config + workload_status | 同列字段 | endpoint_state + client_failure + dependency + event_link | 1 / 0 |
| `code_busy_loop` | app | code_defect_context | code + execution_link + resource_measurement | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `code_memory_leak` | app | code_defect_context | code + execution_link + resource_measurement | 同列字段 | pod_state + client_failure + event_link | 0 / 0 |
| `code_artificial_delay` | app | code_defect_context | code + execution_link + startup_timing | 同列字段 | client_failure + dependency + event_link | 5 / 0 |
| `code_excessive_file_reads` | app | code_defect_context | code + execution_link + io_measurement | 同列字段 | client_failure + dependency + event_link | 1 / 0 |
| `code_excessive_file_writes` | app | code_defect_context | code + execution_link + io_measurement | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `code_wrong_return` | app | code_defect_context | code + execution_link + api_contract | 同列字段 | client_failure + dependency + event_link | 0 / 0 |
| `code_missing_parameter` | app | code_defect_context | code + execution_link + api_contract | 同列字段 | client_failure + dependency + event_link | 3 / 0 |
| `code_wrong_argument_order` | app | code_defect_context | code + execution_link + api_contract | 同列字段 | client_failure + dependency + event_link | 0 / 0 |

## 5. 复现

在完整仓库根目录安装运行依赖后执行以下命令。

```bash
PYTHONPATH="$(python -B research/rca_evidence/runtime/rca_layout.py --tests)" python research/rca_evidence/audits/knowledge_scope_audit.py
```

本结果固定在 [05f9234](https://github.com/Tdypositive/Cloud-OpsBench/commit/05f92341fcbd679bb40efa6cb736ff26e1d0fe18)。复现时使用该版本的归档、规则与依赖。新版本应重新核对样本分母与判定范围。

后续结果见[固定草稿官方评分与单次补查对照](../asrs/FROZEN_GATE_RESULTS.md)。
