# 开发与提交

按[安装说明](README.md#快速开始)建立独立环境。请用虚构材料复现问题，先写能暴露问题的测试，再调整实现。对审批、撤回、版本和权限的改动需要同时验证正常路径和拒绝路径。

## 修改前先定位代码

- 提取尺度或漏掉条件，查看 [Analyzer](formation/analyzer.py) 与 [提取提示词](formation/analyzer_extract.md)。
- 概念复用、去重、关系端点或知识关联，查看 [整理流程](formation/lead_workflow.py)、[本体审核](team_memory/memory_taxonomy.py) 与 [图谱](team_memory/memory_graph.py)。
- 检索、引用或适用性，查看 [记忆查阅](team_memory/memory_recall.py) 与 [回答](team_memory/memory_answer.py)。
- 改动桌面页面时，在临时数据库上执行相关 [Playwright 回归](#扩展验证)。

## 提交前

```bash
python -B -m tools.scorecard
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
git diff --check
git status --short
```

说明运行环境、通过项和跳过原因。评测结果请同时给出题目来源、范围、模型、有效样本数和失败例子。修改提示词时保留历史回放版本和输入摘要，不要用新响应覆盖原始记录。

只提交经过检查的源码、说明和可公开的合成样例。发现真实材料、凭据或包含这些信息的日志时，先移出待提交内容。

## 从提交生成源码包

在已安装项目依赖的环境中，从 Git 仓库根目录运行以下命令。打包只读取当前提交，未提交的修改不会进入压缩包。

```bash
python -B -X utf8 -m tools.package_source
```

默认输出为 `dist/OntoVine-<提交号>.zip` 和对应的 `.zip.sha256`。可用 `--out` 指定其他目录。压缩包只包含源码快照，不带 Git 历史、本机数据库和本地模型。构建时会检查常见的本地文件与凭据格式，再将压缩包解到临时目录，复算评测、核验 README 消融表和图表，运行工作台与本体相关测试。

提交前检查待发布内容和[许可范围](LICENSE.md)。[持续集成](.github/workflows/ci.yml)在 Windows 与 Linux 上检查打包流程，不会自动发布到 GitHub Releases。

## 扩展验证

| 检查 | 需要的额外资源 | 如何运行 |
| --- | --- | --- |
| 基础回归 | [依赖清单](requirements.txt) | 上方的 unittest discover 命令 |
| 中文语义改写、预算和并行工作流 | [已校验的中文 BGE](README.md#向量检索) | 安装模型后重跑回归 |
| 留档 Lead 桥 | Node.js 在 PATH 中 | `python -B -m unittest tests.test_dream_bridge` |
| 上游会话格式对照 | Anthropic Cookbook 独立副本 | 将 `TEAM_COOKBOOK_UTILS` 指向可信副本的 `managed_agents/memory_distill_utils.py`，运行[兼容性测试](tests/test_cookbook_session.py) |
| 原生 Reflect 工具 | 独立安装 Hindsight API 的环境 | 用该解释器执行 `python -B -m unittest tests.test_native_reflect16` |
| 本体与关联 | RDF 相关依赖和虚构材料 | `python -B -m unittest tests.test_subclass_rules tests.test_memory_recall` |

输出里的 `skipped` 表示对应资源缺失，不能算作通过。两项编排和预算单元测试注入固定相似度以隔离排序差异，同时保留了用真实 BGE 重跑同一断言的集成版本。核对历史原子和关系时使用 [冻结输入](tests/fixtures/)，旧检查器的判定按输入和输出摘要匹配。

**桌面浏览器**

安装 Node.js、npm 和中文 BGE，确保 `python` 指向项目环境。以下命令使用 Playwright。已有 Chrome 时可以设置 `CHROME_PATH` 指向可执行文件，并省略浏览器下载。

```bash
npm install --no-save --package-lock=false playwright
npx playwright install chromium
node -e "require('fs').mkdirSync('artifacts/screenshots', {recursive:true})"
node tests/desktop.cjs
node tests/evidence.cjs
node tests/knowledge_graph.cjs
node tests/research.cjs
node tests/team.cjs
```

脚本会启动隔离服务并写出 `artifacts/screenshots/`。它们分别覆盖知识库操作、访问权限、证据关联、检索和研究、团队纠错与本体操作。

### 模型与适配器

- 英文会话重排可用 `python -B -m tools.models --download --language en`。把 `en` 换为 `all` 可处理两种语言。
- 离线迁移可运行 `python -B -m tools.models --language all --source "E:\模型备份"`。该目录应有 `bge` 和 `bge-en` 子目录，分别包含 `model_quantized.onnx` 和 `tokenizer.json`。校验失败时停止安装该语种。
- 原生归纳适配器可通过 `TEAM_HINDSIGHT_PYTHON` 指向使用 Hindsight API 1.3.3 的可信独立解释器，未指定时使用当前解释器。基础安装不含 Hindsight，不启动第三方数据库，也不会自动开启 Reflect。
