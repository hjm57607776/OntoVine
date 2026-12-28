# Attribution and licensing

The [MIT license](LICENSE.md) covers OntoVine's original code. Third-party components retain their respective licenses and notices.

| Component | Source and scope |
| --- | --- |
| [Transcript utilities](cookbook_transcript/) | Selected helpers from Anthropic's [Claude Cookbooks](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/managed_agents/memory_distill_utils.py). See the [included MIT license](cookbook_transcript/LICENSE). |
| [Dream runtime](dream_runtime/) | Archived workflow from Anthropic's [dynamic workflow notebook](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/managed_agents/CMA_dreaming_with_a_dynamic_workflow.ipynb) and a local execution bridge. See the [included MIT license](dream_runtime/LICENSE) and [reproduction notes](dream_runtime/README.md). |
| [Memory graph](team_memory/memory_graph.py) and [graph retrieval](team_memory/memory_graph_recall.py) | Adaptations from Graphiti 0.32.1, copyright 2024 Zep Software, Inc., under the Apache License 2.0. See the [license text and endpoint matching changes](docs/references/memory_graph_sources.md) and [rank fusion attribution](docs/references/memory_graph_recall_sources.md). |
| [Benchmark results](benchmarks/README.md) | Based on the synthetic FactConsolidation 6k material from [MemoryAgentBench](https://huggingface.co/datasets/ai-hyz/MemoryAgentBench). The repository includes OntoVine's per-question scores, reviews and ablation records. Obtain the original data separately. |
| BGE weights and tokenizers | Optional Xenova conversions for [Chinese](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781) and [English](https://huggingface.co/Xenova/bge-small-en-v1.5/tree/ea104dacec62c0de699686887e3f920caeb4f3e3). Weights are downloaded separately. |
| Runtime dependencies | The [core requirements](requirements.txt), [optional SSO requirements](requirements-sso.txt) and [optional MCP dependency](sdk/python/pyproject.toml) retain their respective licenses. |
| Examples and replays | Teaching materials, paraphrases of public sources and archived model responses support software verification. The examples identify their sources. Synthetic calculation inputs provide no evidence of a physical simulation. |

The [project overview](README.md) describes the system design. Third-party names identify sources and integration targets.
