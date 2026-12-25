# 来源与许可范围

本项目的自研部分采用 [MIT 许可证](LICENSE.md)。以下第三方内容保留各自的许可和来源说明。

| 内容 | 来源和范围 |
| --- | --- |
| [会话整理辅助代码](cookbook_transcript/) | Anthropic [Claude Cookbooks](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/managed_agents/memory_distill_utils.py) 的部分辅助函数，见[随附 MIT 许可](cookbook_transcript/LICENSE) |
| [梦境运行目录](dream_runtime/) | Anthropic [动态工作流示例](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/managed_agents/CMA_dreaming_with_a_dynamic_workflow.ipynb) 的留档脚本与本机执行桥，见[随附 MIT 许可](dream_runtime/LICENSE)及[复现说明](dream_runtime/README.md) |
| [图谱](team_memory/memory_graph.py)和[关联检索](team_memory/memory_graph_recall.py) | Graphiti 0.32.1，Zep Software, Inc.，[Apache License 2.0](docs/references/memory_graph_sources.md#graphiti-许可证原文)。见[端点匹配修改说明](docs/references/memory_graph_sources.md)及[排名融合函数来源](docs/references/memory_graph_recall_sources.md) |
| [评测统计](benchmarks/README.md) | 使用 [MemoryAgentBench](https://huggingface.co/datasets/ai-hyz/MemoryAgentBench) 的 FactConsolidation 6k 合成材料。仓库随附本项目的逐题计分、复核与消融记录，原始数据集需单独获取 |
| BGE 权重与分词器 | 按需取得 Xenova 转换的[中文版本](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)和[英文版本](https://huggingface.co/Xenova/bge-small-en-v1.5/tree/ea104dacec62c0de699686887e3f920caeb4f3e3)，权重未随仓库分发 |
| 运行依赖 | 通过 [requirements.txt](requirements.txt) 安装，适用各自的许可 |
| 回放和示例 | 教学材料、公开文献要点转述与历史模型响应，用于软件验证。文献出处随样例给出，合成计算数据不能作为真实仿真证据 |

设计参考见[架构文档](README.md#系统架构)。第三方产品名用于标识来源或适配对象。
