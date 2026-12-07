# 开发预实验

- [v3.1统一诊断入口](experiments/unified-runtime/README.md)
- [v3.1控制器路由在线验收](experiments/controller-discovery/README.md)
- [v3.1资源配额在线验收](experiments/quota-verification/README.md)
- [v3.1配额接入验收](experiments/quota-gate/README.md)
- [v3.1具名工作负载在线验收](experiments/named-workload-discovery/README.md)
- [v3.1工作负载清单在线验收](experiments/deployment-inventory/README.md)
- [v3.1自动补查开关对照](experiments/automatic-followup-comparison/README.md)
- [v3.1组件可用性核验](experiments/component-availability/README.md)
- [v3.1调度接替真实证据](experiments/scheduler-handoff/README.md)
- [v3.1调度停机恢复真实证据](experiments/scheduler-outage-recovery/README.md)
- [v3.1调度判断端到端预实验](experiments/scheduler-end-to-end/README.md)
- [v3.1调度缺证据在线对照](experiments/missing-scheduling-evidence/README.md)
- [v3.1调度缺口补查闭环](experiments/scheduler-gap-followup/README.md)
- [v3.1补查闭环跨机制预实验](experiments/cross-mechanism-followup/README.md)
- [v3.1配额报障在线验收](experiments/quota-request-attribution/README.md)
- [v3.1配额独立采集对照](experiments/quota-independent-comparison/README.md)
- [v3.1证据身份复用在线预实验](experiments/receipt-identity-reuse/README.md)

[完整产物清单](manifest.csv)列出原路径、核验哈希和归档位置。原 SHA-256 为空时与发布 SHA-256 相同。归档按内容哈希保存一份，使用 `runtime/run_agent.py restore` 恢复目录。已验证的失败、暂缓和纠正均保存在原实验轨迹。

分类统计见 [库存](inventory.json)。本地保留项目可按原路径和校验值定位。
