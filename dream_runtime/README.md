# 本地执行 Anthropic 留档的 Lead 工作流

这里保留 [Anthropic 官方 Notebook](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/managed_agents/CMA_dreaming_with_a_dynamic_workflow.ipynb) 第 24 号单元输出中的工作流。原项目采用 [MIT 许可](LICENSE)。本地出处为[留档脚本](lead-workflow.js)和[本地执行桥](bridge.cjs)。

本目录的 `lead-workflow.js` 是原复现脚本的逐字节副本。启动时校验 SHA-256 为 `2e3d52ca2ff61559cb35a5400886b8606b74c804698bb02e4de5e7f35fd9431b`。只在运行时替换 `files`、`memDir`、`groupSize` 的初始值。官方脚本决定分组、阶段顺序、角色任务和汇总方式。桥负责本机文件交换，宿主负责权限、角色隔离、模型调用和记忆目录的读写。桥不执行回复中的代码。

宿主为每次运行创建独立目录，放入输入文件和 `manifest.json`，从该目录执行 `node <桥的绝对路径>/bridge.cjs`。例如

```json
{"files":["inputs/00.txt","inputs/01.txt"],"memDir":"memory","groupSize":3}
```

1. 宿主按 `threads/00.task.json` 等文件分发分析任务，先把完整的 `{"summary":"已核对"}` 写入临时文件，再在同目录改名为 `00.result.json`。角色失败时返回 `{"error":"简要原因"}`。
2. 组内所有任务都有返回后才发下一组。最后一次 `threads/organizer.task.json` 对应 `threads/organizer.result.json`，回复形如 `{"index_entries":2,"changes":["更新目录"]}`。分析摘要不会作为整理员的输入。
3. 查看 `events.jsonl` 和 `workflow-result.json`。单个角色报错时沿用原工作流的失败汇总，宿主还需核对 `failures`、`organized` 和 `organizer_error`。传输超时会中止运行，进程以非零状态退出。默认每个任务最多等 180 分钟，宿主可通过 `DREAM_BRIDGE_TIMEOUT_MS` 调整。

每次运行保留记录。遇到重复启动、已存在的任务或回复时拒绝覆盖。新运行使用另一个独立目录，允许宿主事先放入本轮记忆副本。离线测试使用临时目录和模拟回复，执行 `python -B -m unittest tests.test_dream_bridge`。
