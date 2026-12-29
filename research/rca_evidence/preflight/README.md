# 实验预检与历史执行器

[研究首页](../README.md) · [记账程序](../accounting/) · [预检测试](../tests/preflight/)

| 位置 | 用途 |
| --- | --- |
| [stages](stages/) | 阶段实验的独立入口，包括 [94 阶段](stages/integrated94.py) 和[在线状态对照](stages/state_online.py) |
| [historical](historical/) | 旧版成对实验、连续实验、夜间实验及相互依赖的执行保护代码 |
| [旧授权记录](../archive/authorizations/) | 查阅当时的授权范围与版本 |

[第 117 阶段演练](stages/tracking117.py)用存档回复和内存账本运行原始组与 CDEA 组。见[复算命令和适用边界](../archive/CDEA_VALIDATION.md#第-117-阶段-原生实验入口与回执校验)。

这里保留了可能发送真实请求或操作实验账本的程序，部分入口在导入时执行。检查目录时只做静态检查。使用[离线测试](../tests/README.md)验证保护逻辑。历史脚本需要对应冻结版本和原执行条件，目录迁移不会授予新的实验权限。
