# 微服务 RCA 研究 · v3.1 开发预实验

这里提供[当前研究方案](RESEARCH_PLAN.md)、[统一 Agent 入口](runtime/run_agent.py)和[预实验索引](pilots/README.md)。研究关注何时补查关键证据，以及何时已有证据足以提交。当前里程碑为开发预实验。

| 入口 | 内容 |
| --- | --- |
| [RESEARCH_PLAN.md](RESEARCH_PLAN.md) | 当前方案、研究问题、CDEA、ASRS、双诊断范围和未来正式实验条件 |
| [runtime/](runtime/) | 启动入口、CDEA 选查实现、ASRS 路由、证据账本和模型适配 |
| [pilots/](pilots/) | 实验协议和结果、历史来源索引、可恢复的完整归档 |
| [故障知识](evidence_rules.json) · [工具能力](tool_capabilities.json) | 既有规则草案和工具元数据。实际程序核验覆盖随各实验登记 |

## 运行与复现

命令从 Cloud-OpsBench 仓库根目录运行。发布包装在 Python 3.10.10 上进行了验证。

```bash
python -m pip install -r research/rca_evidence/runtime/requirements.txt
python research/rca_evidence/runtime/run_agent.py check
python research/rca_evidence/runtime/smoke_test.py
```

`smoke_test.py` 复现归档中的快照、报障及证据身份复用轨迹，逐轮核对原提示哈希且不发出模型请求。开发版运行时从去重归档里加载实际实验依赖，只在临时目录内解析路径。CDEA 选择器可直接阅读，ASRS、账本以及完整的冻结源代码均有索引和校验值。

真实模型运行通过环境变量配置 `RCA_API_KEY` 和 `RCA_API_BASE`。`RCA_MODEL` 或 `--model` 指定兼容模型，Qwen 环境可以加 `--qwen`。提交和重审与其他模型调用共享预算。

```bash
python research/rca_evidence/runtime/run_agent.py snapshot \
  --case boutique/admission/41 --model YOUR_MODEL_ID --output results/rca-v31-case
```

`snapshot` 接收本仓库 Boutique 快照，诊断当前可核实的对象和机制。通过全局 `--data-root` 可定位另一个具有同一工具接口的 Cloud-OpsBench 检出。`incident` 接受独立来源已封存且归一化的报障、后端及审计收据。当前接通的是 Pod 配额请求归因，要求同一请求编号及时间窗口。可从归档复取一次真实采集的示例。

```bash
python research/rca_evidence/runtime/run_agent.py restore results/rca-archive \
  --prefix '预实验_v2.2_2026-11-30/双轨冻结与基线预实验/v3.1配额报障在线验收/results/quota-incident-directional-20261207/tool_views.json'
python research/rca_evidence/runtime/run_agent.py incident --model YOUR_MODEL_ID \
  --receipts 'results/rca-archive/预实验_v2.2_2026-11-30/双轨冻结与基线预实验/v3.1配额报障在线验收/results/quota-incident-directional-20261207/tool_views.json' \
  --window r01 --output results/rca-v31-incident
```

`incident` 包含配额命名空间规范化和准入审计身份复用。记录身份包括采集批次、命名空间和审计编号，归因仍核验时点及工作负载身份。同编号的冲突内容保持未决，缺少可匹配的关键记录时保留暂缓。[新采集的真实 Qwen 预实验](pilots/experiments/receipt-identity-reuse/README.md)提供运行轨迹和本地边界回放。调度接替的实验专用采集适配器仍按其自身范围记录。

`pilots/manifest.csv` 中的 `sha256` 指发布内容。`source_sha256` 为空时原始内容与发布内容相同。本机路径已泛化的文件会标记为 `paths_generalized`。归档恢复命令可按路径前缀定位并校验原结果，旧运行的预算、评分、失败和暂缓记录同样可以查到。

## 当前开发与历史复现

当前开发优先使用 Cloud-OpsBench 原始快照与诊断工具；在线报障轨道保留为补充研究。唯一当前研究运行入口为 `runtime/run_agent.py`。旧版 v0.2 原型、配套测试及真实集群准入微实验不再保留在当前工作树，可在[删除前冻结提交 bc60b17](https://github.com/Tdypositive/Cloud-OpsBench/tree/bc60b17b8c32456e808cbc04c3bf4ace60e9fa1a/research/rca_evidence)复现。

```bash
python -m unittest discover -s research/rca_evidence/runtime -p 'test_*.py' -v
python research/rca_evidence/runtime/audit_runtime_imports.py
```

参见 [CLEANUP.md](CLEANUP.md)。当前运行仍依赖历史归档，正式评估入口与算法闭环仍待统一；不应将单元测试或冻结回放通过视作正式 RCA 实验结果。原始 Agent、数据、共享知识及历史评估协议保持不变。
