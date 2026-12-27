# RQ1 离线入口与证据呈示对照（开发版 1）

仅开发验收；**不是新的诊断、资金、预检或模型入口**。相邻的冻结 `rq1_release`、原 Agent/Kubernetes 工具/评分器、Guard、知识包与任何 GitHub 工作流均不修改。两分支保留相同的原生 Agent；这里借鉴 [12-17 的原生入口](https://github.com/Tdypositive/Cloud-OpsBench/blob/686bedaed49f8b3319e98d3144014ac3242278c7/research/rca_evidence/runtime/native_baseline.py#L103-L114) 与[阶段 91 的实际请求引用核对](https://github.com/Tdypositive/Cloud-OpsBench/blob/686bedaed49f8b3319e98d3144014ac3242278c7/research/rca_evidence/PLACEMENT_NOTICE.md#L36-L53)，不复制其案例规则、排名、ASRS 或预算。

在仓库根目录、受信任的 Linux x86-64 环境，使用与原 `rq1_release/requirements.lock` 相同的 Python 3.11 与 17 个固定依赖。可以提供仅含对应不可变源码的稀疏根 `--repo PATH`。脚本仅复制该清单及其中 62 个文件，不扫描整个仓库；拒绝摘要或依赖版本不符。不需要网络、凭据、仓库全量 checkout、原实验登记、病例或答案。所有输入均由测试现场创建；脚本中使用生产工人所要求的公开协议绑定不代表读取了其对应真实案例。

```sh
python -I -B research/rca_evidence/rq1_offline_checks/startup.py
python -I -B research/rca_evidence/rq1_offline_checks/startup.py --reference-only
python -I -B research/rca_evidence/rq1_offline_checks/test_checks.py
```

- **严格入口**：在全新私有临时目录，以最小环境启动原样 `worker.py` 和真正的 `Mirror`。不放宽 Landlock、seccomp 或子进程握手。在两者的首帧逐字段一致后，使用实际 SDK 的本地 MockTransport 回一条虚构工具动作；父侧只物理执行一次，工人和镜像收到相同结果；第二包回复 Submit，并核对 ACK、工人退出/EOF 和镜像回收。两次完整 HTTP 请求字节必须和官方 `run_case` 在同一虚构输入的两包完全相同；不是只比第一条消息、平台日志或请求摘要。不会建立供应商连接，也不会核销 Token。
- **失败口径**：只报告最后完成的阶段，不输出异常内容、路径、文本或案情；失败非零退出。若最后是 HELLO_SENT，只能判断送出握手但没有获验 READY。独立运行的 `--reference-only` 即使通过也只是镜像/官方对照，不能冒充真实工人通过。开发机器上 Python 3.11/17 依赖匹配，真实工人拒在 READY 前并回收；独立能力测试发现该处运行环境的 Landlock 版本查询返回 ENOSYS。本机不能验证严格正例；不据此反推已结束的某次云端诊断失败原因。
- **被动观测**：`Delivery.returned` 只处理同一工人作用域、同一个原生 CaseState 的连续已返回 SDK 帧；需绑定实际 HTTP 请求和成功响应、完整原生步序、物理工具流与冻结驱动的返回投影。工具、参数（包括真假与数值类型）、错误及回执内容都要一致；不靠字符串出现或仅有调用意图。输出仅为匿名计数：首次送达的独特物理回执、重复显示次数、此前已原生读取以及首次显示后同查询同/异内容的读取。已匹配的下一次或较晚原生动作不等于因果采用；相同返回不等于诊断事实正确。空前缀/坏绑定/未观察保持未观察或未知；不是“零影响”。只支持 KC 自动呈示，不能将 A0/K0 记为大量未采纳。对象绑定由受信调用方在当前进程提供，并非新权限或账单凭据；此版不接任何真实发送链，不能反推既有线上轨迹。
- **测试**：同一虚构原生4回合，对比开启/关闭观察的4个 SDK 请求字节与3个原生/自动物理返回；另有跨案、重复ID/响应、错序、错误状态、错误参数类型、提前已读与后续返回变化等小对照。不增删工具动作、不做排序、不改提示。若以后上线测量或更改工人，须单独冻结和审查，不能修改本轮已经结束的实验。
