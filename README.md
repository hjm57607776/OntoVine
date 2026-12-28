<div align="center">

# OntoVine

**Trace a team’s answers back to their sources, assumptions and calculations.**

English · [简体中文](README.zh-CN.md) · [MIT license](LICENSE.md) · [Download source](https://github.com/hjm57607776/OntoVine/archive/refs/heads/main.zip) · [Report an issue](https://github.com/hjm57607776/OntoVine/issues)

[Quick start](#quick-start) · [Chat](#chat) · [Workbench](#memory-workbench) · [Corrections](#recalculate-and-correct) · [Team projects](#team-projects) · [Results](#evaluation) · [Architecture](#architecture) · [Tests](#local-validation)

</div>

OntoVine is a local-first memory system for engineering and research teams. It keeps each reviewed claim with the conditions under which it holds, the exact passage that supports it and the version of the source. A shared vocabulary and reviewed links help find evidence across documents.

Suppose a team discovers that the time column in a simulation export used the wrong unit. Which frequency estimates, comparisons and past answers should be put on hold? Which results can colleagues still use? OntoVine follows the calculation steps back to that column and lets a member preview the impact before confirming a change.

| Use case | What the team can keep | What a colleague can check later |
| --- | --- | --- |
| Fluid simulations | Run conditions, parameter choices and trial outcomes | Which inputs were used and how to reproduce the result |
| Research | Hypotheses, observations, counterexamples and limitations | Where sources agree, disagree or leave gaps |
| Knowledge base | Definitions, manual excerpts, exceptions and revisions | Which version applies and where the rule appears |

## Quick start

The included practice cases run locally with **no API key or model download**. Installing packages requires network access. The application interface and sample conversations are currently in Simplified Chinese. The illustrations and instructions below include English translations.

```bash
git clone https://github.com/hjm57607776/OntoVine.git
cd OntoVine
```

Use Python 3.13 with SQLite FTS5. In PowerShell, run the following from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 server.py
```

On macOS or Linux, use the virtual environment’s Python executable.

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -X utf8 server.py
```

The browser opens automatically. Use the address printed in the terminal if the default port (`18762`) is busy. For later commands activate the virtual environment first or substitute its Python executable for `python`.

## Chat

![English translation of the standalone chat home with history, evidence tools and a local question box.](docs/chat.png)

1. In the standalone demo, select **Find a result** (查一条结论) and send the example about inlet velocity. Open a citation or an underlined value to check the original passage. Project accounts use their own evidence and have no sample fallback.
2. Try **Attach files** (添加文件). A question with files searches only the selected files. Choose them again for a follow-up. Text PDFs, DOCX, XLSX, CSV, TXT and Markdown are supported. Scans need text extraction first.
3. Use the sidebar to search, rename, star and resume conversations. The bell shows which replies need another look when a source changes. Check **Knowledge graph** (知识图谱) to follow reviewed relationships, read original statements and compare versions.
4. Write a verified observation in a single sentence. For example, try `星航试验已核实的目标温度为 55 °C。` in the demo. A local rule can flag your own words in **My tasks** (待我处理). Review the wording and topic before sharing. A submitted passage becomes visible to the team for review. Only approved claims can support team answers.

Chat runs locally by default. **Use model** (模型解读) authorizes a single question after you connect a model. Generation and checking can incur multiple charges. The standalone demo has a single local identity. Use a [team project](#team-projects) for separate accounts. Chat is at `/`, cards at `/library`, and the workbench at `/memory`.

[Answer checks](docs/chat-evidence.md) · [History and alerts](docs/chat-history.md) · [Private files and limits](docs/chat-files.md)

To practice the review process, select **Team memory** (团队记忆) in the sidebar.

1. Open **Practice** (用示例练习). Choose a case and read the source excerpts.
2. Click **Draft from example** (从示例生成草稿). This replays an [archived response](samples/formation_flash.json) in a separate practice area.
3. Compare the claim, numbers, units and limits with the quoted passages. Approve a claim that the passages support.
4. Bring back the question (带入原问题), then search approved claims (查已核结论). Expand a citation to check the source.

## Memory workbench

![English walkthrough of the practice area, showing guidance, search, a battery experiment, draft review and the approval controls.](docs/memory-workbench.png)

*Translated view of the built-in practice case. The running application uses Chinese labels.*

Start with a question. Reading an approved claim needs no new approval. To share something from a discussion, check what will be sent to the selected model and review its draft. Feedback can flag a missing source or an incorrect claim for the team.

| When you want to… | Open | What to do |
| --- | --- | --- |
| Find an earlier answer or save a new one | Ask and organize (提问与整理) | Search, open the quotations, approve or return a draft |
| Check whether two terms mean the same thing | Review terminology (审核术语和分类) | Compare definitions, relationship direction and inherited rules |
| Understand why two claims are connected | Explore links (查结论之间的联系) | Follow the path and check each source |
| Flag a questionable claim | Find errors and pause use (找错与暂停) | Preview affected answers, decide whether to pause, then review the fix |
| Find a duplicate or outdated statement | Check freshness (查过期和重复) | Compare versions, check for withdrawals and review proposed merges |
| Try a correction safely | Correction exercise (纠错练习) | Follow the fictional batches without changing team records |

<details>
<summary>Example of checking a velocity ratio against its source</summary>

![English translation of the links view with the citation for an ideal parabolic pipe inlet expanded.](docs/knowledge-graph.png)

</details>

## Recalculate and correct

From the workbench, open **Recalculate and correct** (复算与纠错) and select **Walk through an example** (用例子看一遍). Simulating a bad time column leaves your records unchanged.

![A bad time column affects frequency, Strouhal number and a linked answer. Reynolds number remains usable.](docs/correction-path.svg)

| Step | OntoVine handles | A person decides |
| --- | --- | --- |
| Recalculate | Run the template formulas and record which inputs each output uses | Select matching files, verify units and approve the result |
| Check past chats | Look for batch names, quantities, values and units in saved project conversations | Confirm or dismiss uncertain matches under **Chat references** (查聊天引用) |
| Correct an input | Preview affected results, comparisons and answers, keeping independent results available | Give a reason, confirm the pause and decide when the issue is resolved |

For a hands-on example, approve the two built-in cylinder runs A and B, compare their Strouhal numbers (`St`), and save an answer with a source. Propose a correction to A’s sampling times. The frequency, `St`, the difference between runs and replies using those values depend on the suspect column. The Reynolds number (`Re`) and run B are independent of it. Releasing a hold checks the other dependencies again.

The current template processes two-dimensional cylinder-flow data. It does not run a CFD solver or establish convergence. Chat matching uses rules. A matching value suggests a connection but cannot prove which source a model actually used. Project members see their own chat text and anonymous impact for other members. Historic sessions without a recorded owner require administrator verification before assignment.

[Files and formulas](docs/calculations.md) · [Chat matching, privacy and corrections](docs/history.md)

## Team projects

For a separate data directory and named reviews, create a project and a local account. Run these commands in an interactive terminal. The account command prompts for a password.

```sh
python -B -X utf8 -m tools.projects create flow
python -B -X utf8 -m tools.projects add-user lin
python -B -X utf8 -m tools.projects grant flow lin member
python -B -X utf8 server.py --project flow --user lin
```

To let several people sign in at once, stop that server, add a second account and start the shared server. Use separate browser profiles to try two accounts on one machine.

```sh
python -B -X utf8 -m tools.projects add-user kai
python -B -X utf8 -m tools.projects grant flow kai member
python -B -X utf8 server.py --project flow --shared
```

One service owns a project at a time. Each signed-in user has a separate session and model connection. Refresh to see another member’s edits. Local accounts work independently of any platform. Optional OpenID Connect requires additional packages, explicit account mappings and project grants. For access from other machines, follow the HTTPS setup in the shared server guide.

| Task | Guide |
| --- | --- |
| Manage accounts, roles and audit records | [Projects](docs/projects.md) |
| Share a project over a controlled network | [Concurrent sessions and HTTPS](docs/multiuser.md) |
| Connect an organization’s identity provider | [OpenID Connect](docs/identity.md) |
| Back up a stopped project and rehearse recovery | [Backup and restore](docs/backup.md) |
| Configure a local or remote model and check usage | [Model connections](docs/models.md) |
| Read approved results and citations from an agent | [Python SDK and MCP](docs/sdk.md) |

## Evaluation

These are archived MemoryAgentBench runs. The protocols use different retrieval budgets and scoring rules. The [benchmark guide](benchmarks/README.md) describes their inputs and limitations.

### Knowledge-link ablation

With the corpus, questions, model and retrieval budget fixed, following reviewed links yielded 57 more correct answers on 100 multi-hop questions.

| Final answer accuracy | Links off | Links on | Change |
| --- | ---: | ---: | ---: |
| **Multi-hop · 100 questions** | **21%** | **78%** | **+57 pp** |
| Single-hop · 100 questions | 100% | 100% | No change |
| All · 200 questions | 60.5% | 89% | +28.5 pp |

![Round 16 multi-hop results for four systems and the effect of following links in OntoVine.](docs/multihop.svg)

[Experiment design and ontology checks](benchmarks/README.md#knowledge-link-ablation)

### Four-system comparison

![Archived single-retrieval answer accuracy for OntoVine (89%), Mem0 (59%), Graphiti (57.5%) and Hindsight Recall (44%).](docs/answer-ranking.svg)

In a separate multi-round evaluation, an answer had to be correct and both reviewers had to accept its citations. OntoVine passed **163/200 (81.5%)** and Hindsight Reflect passed **162/200 (81%)**, a difference of one question. [Single-retrieval runs](benchmarks/README.md#single-retrieval-comparison) · [Independent citation review](benchmarks/README.md#independent-citation-review)

### Evidence and final answers

![How often retrieval surfaced reference text and how often the workbench answered correctly.](docs/retrieval-coverage.svg)

The workbench scored **100/100 single-hop and 60/100 multi-hop** after checking evidence. Unanswered questions counted in the denominator. Finding a passage alone does not establish that the answer is supported. [Workbench results](benchmarks/README.md#workbench-results-by-question-type)

## Architecture

Chat, the workbench, knowledge base and research tools share a memory core. An answer can be traced from a grouped conclusion through its individual claims to a specific passage.

![Three layers of memory, a dynamic ontology, reviewed links, source archives and access controls.](docs/memory-architecture.svg)

| Layer | What it stores | What can be checked |
| --- | --- | --- |
| Raw memory | Authorized source files, conversations and tool results | Context, version and exact location |
| Atomic memory | A claim that can be assessed on its own | Statement, necessary conditions, qualifications, explanation and citations |
| Composite memory | Claims grouped around a question | Scope of each conclusion and its links to other evidence |

One claim may need several sentences. If removing a condition changes the conclusion, keep the two together. A group can contain different answers for different conditions. For example, results from two inlet profiles may require different formulas.

**The ontology defines vocabulary and rules.** It records concepts, aliases, class hierarchies and the types a relationship can connect. Members can approve inherited rules and retain properties specific to a subclass. A single observation about an object cannot justify a rule for its whole class.

**Knowledge links connect specific claims.** A shared term helps locate evidence. A claim that explains, qualifies or contradicts another needs supporting passages, the correct direction and a compatible scope. The graph used for retrieval is built from approved records eligible for the current reader. Withdrawing a source or changing access can remove a previously visible path.

## Workflow

![How agents prepare a draft, members review it and the system checks evidence for later questions.](docs/memory-workflow.svg)

The same model can play each role. The host checks access, versions, source locations and approved relation types. Team members decide which claims and ontology changes to publish.

| Role | Responsibility | Output |
| --- | --- | --- |
| Lead | Assign permitted material and prioritize reviews within budget | Task batches and review plan |
| Analyzer | Read the source and check for missing conditions, numbers, units or negation | Candidate claims with versioned quotations |
| Organizer | Compare past claims, distinguish different conditions and identify missing terms | Proposed links, definitions and grouped drafts |
| Reviewer | Check wording, direction, inheritance and support for past answers | Findings and proposed corrections |

### Turning a discussion into memory

1. A member selects material for capture. The host determines access and call limits. The lead groups tasks that can run independently.
2. The analyzer extracts claims directly from the source and checks for omissions. Previous records are supplied separately to the organizer.
3. The organizer compares versions and conditions. A new observation can add evidence, contradict an older result or apply to a different case.
4. The organizer reuses existing definitions where possible and proposes new terms or relations when needed. Links help locate missed comparisons.
5. Members review claims and ontology proposals separately. If access or source versions change, the affected material must be checked again.

### Checking a new answer

Search combines words and embeddings when available. Reviewed links can bring in evidence from other sources. A member can inspect the results directly or enable model interpretation. The latter checks whether the cited passages actually justify the answer.

| Situation | Workbench behavior |
| --- | --- |
| A necessary condition is missing | Ask for clarification |
| Existing citations may suffice but an inference is uncertain | Recheck the reasoning from the source forward and from the conclusion back to its premises. Both checks must support the original answer |
| Evidence is missing | Search once more for the gap. A revised answer must cite new evidence and pass verification |
| Evidence or access checks still fail | Withhold the unsupported conclusion |

## Maintenance and review

![Routine maintenance, independent review and the path from a reported problem to a checked correction.](docs/memory-maintenance.svg)

**Routine maintenance** checks new claims against older ones, tracks withdrawals and expiry, and refreshes topics when their sources change. Members can run a single pass or enable background work while the service is running. Pending proposals await review. A new version can prompt a check before it replaces an existing claim.

**Independent review** is called “dream” in the source. A member starts it on demand. The reviewer checks claims against quotations, looks for reversed links or misplaced limits, challenges inherited rules and revisits past interpretations. Routine review prioritizes flagged records and schedules up to three batches by default. Full review covers eligible records, with sampling for some large cross-batch comparisons and counterexample searches.

**Corrections** start with a preview. A member can pause affected claims and answers while preserving originals and reasons. A shared topic alone does not invalidate a claim. When a member releases a hold, remaining dependencies, permissions and source versions still apply.

## Running and protecting the service

Practice mode uses simulated roles. Project mode supports named local accounts, shared sign-in and optional organization authentication. The default listener is `127.0.0.1`. Use a controlled network and explicit HTTPS configuration for remote clients. Do not expose the port directly to the public internet. See [Security and data handling](SECURITY.md).

<details>
<summary>Launch options, local retrieval and backup</summary>

| Task | Command |
| --- | --- |
| Memory workbench | `python -B -X utf8 server.py --memory` |
| Chat, cards, originals and calculations | `python -B -X utf8 server.py` |
| Manual evaluation | `python -B -X utf8 -m tests.human_review` |
| Read-only practice | `python -B -X utf8 server.py --role newcomer --memory` |
| Visitor view | `python -B -X utf8 server.py --role visitor` |

Pass `--no-browser --port 0` to choose an available port without opening a browser. The [archived Anthropic workflow](dream_runtime/README.md) requires Node.js 22 or later.

```sh
python -B -m tools.models --download
python -B -m tools.models
```

The first command downloads Chinese BGE weights. The second checks local files. Use `--language all` for Chinese and English models. Restart after installation. Hybrid retrieval falls back to text when weights are missing.

Retrieval and ontology selection share a process-local embedding cache. `ONTOVINE_VECTOR_CACHE_MIB` defaults to 64 MiB for matrices. Set it to `0` to disable caching. Queries score only currently visible material. Older vectors can stay in memory until eviction, explicit clearing or shutdown. See [retrieval and cache validation](CONTRIBUTING.md#chinese-multi-hop-retrieval-and-vector-caching).

Stop project services before using the [backup command](docs/backup.md). To preserve practice data, stop the service and keep `data/`, original files, manifests, prompts and the corresponding source revision together. `TEAM_MEMORY_PROJECT` can override the default originals root in `examples/`. The root should contain `首轮样例` and `项目原件`. Local databases, imported files, weights and experimental output are excluded from source releases.

</details>

## Local validation

```bash
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
python -B -X utf8 -m tools.scorecard
```

The tests use temporary databases, synthetic material and archived responses. [Extended validation](CONTRIBUTING.md#extended-validation) covers optional environments, signed sign-in callbacks and browser tests. [The scorecard](tools/scorecard.py) checks archived per-question results, README tables and localized charts without a model call. Repeating the original experiments requires their data, models and system environments.

## Development and sources

OntoVine runs independently. The proposed [external knowledge platform adapter](docs/platform-integration.md) separates retrieval, retention and publication permissions. It remains a design proposal.

| Location | Contents |
| --- | --- |
| [server.py](server.py) and [web/](web/) | Local and shared services, workbench, source viewer and calculations |
| [formation/](formation/) | Role prompts, orchestration, extraction and ontology modeling |
| [team_memory/](team_memory/) | Storage, access, retrieval, answer checks and corrections |
| [examples/](examples/) and [samples/](samples/) | Teaching cases and recorded model responses |
| [benchmarks/](benchmarks/) and [tools/](tools/) | Evaluation records, charts, model installation and packaging |
| [tests/](tests/) and [.github/](.github/) | Regression and browser tests, automation and contribution templates |
| [docs/](docs/) | Operator guides, diagrams and source notes |

Design and implementation credits include [Anthropic transcript handling](cookbook_transcript/) and [dynamic workflows](dream_runtime/README.md), [EDC and AutoSchemaKG](formation/ontology_sources.md), [Graphiti graph construction](docs/references/memory_graph_sources.md) and [retrieval](docs/references/memory_graph_recall_sources.md), [Hindsight](reflect_bridge/) and [lessons learned](docs/references/memory_lessons_sources.md).

[Contributing](CONTRIBUTING.md) · [Source packages](CONTRIBUTING.md#source-packages) · [Security](SECURITY.md) · [Third-party notices](NOTICE.md) · [简体中文](README.zh-CN.md)
