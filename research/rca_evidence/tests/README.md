# 离线测试

[研究首页](../README.md) · [运行代码](../runtime/README.md) · [复算说明](../audits/README.md)

从仓库根目录运行。使用完整仓库、Python 3.11 和 GnuPG，按当前分支 CI 安装依赖。运行时回归仍支持原来的 `unittest discover -s research/rca_evidence/runtime` 命令。

```bash
p=research/rca_evidence
python -m pip install -r "$p/runtime/requirements.txt" Pygments==2.19.2 tiktoken==0.9.0
export PYTHONPATH="$(python -B "$p/runtime/rca_layout.py" --tests)"
python -B "$p/tests/check_layout.py"
python -B -m unittest discover -s "$p/tests/runtime"
python -B -m unittest test_paired_replay_helpers test_cdea_native_pairs test_cdea_ranking_ablation
python -B -m unittest test_intent114 test_node_scope113 test_ranking111 test_gap101
python -B -m unittest test_branch_budget test_continuous_cas_wire test_provider_reply_escrow
```

| 目录 | 对应范围 |
| --- | --- |
| [runtime](runtime/) | 算法、原生接入、证据处理和停止行为 |
| [audits](audits/) | 离线分析、阶段对照与历史读取 |
| [preflight](preflight/) | 预检保护和模拟收据 |

测试文件保留原模块名。完整分支回归清单见 [research-layout 作业](../../../.github/workflows/rca-evidence-tests.yml)。提交消息包含 `[replay-114]` 时，该作业额外复算第 114 阶段。`[replay-pairs]` 单独触发[历史配对脚本对照](../audits/README.md#配对脚本复现)。
