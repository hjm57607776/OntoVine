# Contributing to OntoVine

Set up an isolated Python environment using the [README](README.md). Run commands from the repository root. Reproduce an issue with synthetic inputs and add a failing test before changing the implementation. Test both allowed and denied operations whenever a change touches approvals, permissions, versions or withdrawals.

## Where to start

- For missing conditions or overly broad extraction, check the [analyzer](formation/analyzer.py) and its [prompt](formation/analyzer_extract.md).
- For concept reuse, deduplication and links between claims, see the [workflow](formation/lead_workflow.py), [ontology review](team_memory/memory_taxonomy.py) and [graph](team_memory/memory_graph.py).
- For retrieval, citations and applicability, see [recall](team_memory/memory_recall.py) and [answer generation](team_memory/memory_answer.py).
- For chat, follow a question from [source selection](docs/chat-evidence.md) to [private history](docs/chat-history.md). Check [file extraction and withdrawal](docs/chat-files.md) with synthetic uploads in separate accounts.
- For [calculation dependencies](docs/calculations.md), check how a pause affects older calculation tools, range searches, [chat history](docs/history.md), saved answers and [read-only clients](docs/sdk.md).
- For [project access](docs/projects.md), [shared sessions](docs/multiuser.md), model use and withdrawals, work with temporary projects. Run the [restore drill](docs/backup.md) and the [concurrency tests](docs/models.md).
- For UI changes, run the relevant [browser tests](#browser-tests).

## Before submitting

```bash
python -B -m tools.scorecard
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
git diff --check
git status --short
```

Report the environment, tests that passed and reasons for any skips. For evaluation results, include the question source, scope, model, sample count and examples of failures. Keep previous prompts, input digests and replay responses intact when testing a new prompt.

Review each file you intend to share. Keep real project data, credentials, model weights and private transcripts or logs out of the commit. Check the [license](LICENSE.md), [third-party notices](NOTICE.md) and [security guidance](SECURITY.md).

## Source packages

Run the following command with the [project dependencies](requirements.txt) installed.

```bash
python -B -X utf8 -m tools.package_source
```

The packager reads the current Git commit. Uncommitted changes stay outside the snapshot. It writes `dist/OntoVine-<commit>.zip` and a matching `.zip.sha256` file. Use `--out` to select a different directory.

The archive excludes Git history, local databases and downloaded models. The packager checks for required pages, scripts, documentation, test fixtures, common local files and credential formats. It extracts the archive into a temporary directory, verifies the scorecard and charts, then runs a subset of the tests, including the chat, attachment, citation and history suites.

After installing the [browser test dependencies](#browser-tests), use `python -B -X utf8 -m tools.package_source --browser` to run the chat browser test against the extracted snapshot before writing the ZIP. [CI](.github/workflows/ci.yml) checks packaging on Windows and Linux. The Linux job includes the browser test. Publishing a release remains a separate step.

## Extended validation

A skipped test needs a separate run with its prerequisites available. The default tests use fixed similarities in two workflow and budget checks to avoid changes in ranking. Their integration variants repeat the assertions with verified Chinese BGE weights. Historical claim and relation checks use [frozen fixtures](tests/fixtures/) and match earlier decisions by input and output digest.

| Area | How to verify |
| --- | --- |
| Project access and recovery | Run `python -B -m unittest tests.test_project_access tests.test_multiuser tests.test_backup` with local loopback ports available. |
| Chat, private files, citations and history | Run `python -B -m unittest tests.test_chat tests.test_chat_files tests.test_chat_evidence tests.test_chat_history`. |
| Calculations, historical corrections and SDK | Run `python -B -m unittest tests.test_calculations tests.test_calculation_history tests.test_dialogue_history tests.test_sdk`. |
| OpenID Connect | Install [optional dependencies](requirements-sso.txt) and run the [signed-token tests](#openid-connect). |
| MCP | Install `"./sdk/python[mcp]"` in a separate environment. Run `python -B -X utf8 -m tests.sdk_stdio <path-to-that-python>` from the project environment. |
| Semantic matching and workflow budgets | [Install Chinese BGE](#models-and-adapters) and repeat the full test suite. |
| Archived Lead workflow | Put Node.js on the system path. Run `python -B -m unittest tests.test_dream_bridge`. |
| Cookbook transcript compatibility | Set `TEAM_COOKBOOK_UTILS` to a trusted checkout's `managed_agents/memory_distill_utils.py` and run `python -B -m unittest tests.test_cookbook_session`. |
| Native Reflect tools | Run `python -B -m unittest tests.test_native_reflect16` using a separate interpreter with the Hindsight API installed. |
| Ontology and graph retrieval | Install the RDF dependencies and run `python -B -m unittest tests.test_subclass_rules tests.test_memory_recall`. |

### OpenID Connect

The core project runs without a single sign-on provider. To test [OpenID Connect](docs/identity.md), use a project environment with the core requirements installed.

```bash
python -m pip install -r requirements-sso.txt
python -B -X utf8 -m unittest tests.test_oidc -v
```

The tests start a temporary local HTTPS issuer, generate keys and use signed ID tokens. They exercise login, account mapping, expiry, unlinking and invalid credentials. No live identity account or provider secret is required. Manually dispatched CI runs include this check.

### Browser tests

Install Node.js and npm. Make sure `python` selects your project environment with the current [requirements](requirements.txt). To use an existing Chrome installation, set `CHROME_PATH` to its executable and skip the Chromium download. The chat test runs without BGE, a model endpoint or an API key.

```bash
npm install --no-save --package-lock=false --ignore-scripts playwright@1.62.1
npx playwright install chromium
node -e "require('fs').mkdirSync('artifacts/screenshots', {recursive:true})"
node tests/chat.cjs
```

Install [Chinese BGE](#models-and-adapters) before running the remaining browser tests.

```bash
node tests/desktop.cjs
node tests/evidence.cjs
node tests/knowledge_graph.cjs
node tests/research.cjs
node tests/team.cjs
node tests/calculations.cjs
node tests/shared.cjs
```

Each script starts an isolated service. Screenshots go to `artifacts/screenshots/`. The tests cover knowledge editing, access control, graph links, retrieval, research, team reviews, withdrawals during model calls, uploaded calculations and corrections. The shared-project script runs two browser contexts against the same project.

For the optional sign-in flow, install the [OpenID Connect dependencies](#openid-connect) and run `tests/shared.cjs` with `TEST_OIDC=1`. Set `SHARED_PYTHON` to the full path of another interpreter if that environment holds the project and SSO dependencies. Both the issuer and the project fixture use disposable local data.

### Chinese multi-hop retrieval and vector caching

Install Chinese BGE before running the following checks. Manually dispatched CI runs also execute the first command.

```bash
python -B -X utf8 -m benchmarks.retrieval_regression --check
python -B -X utf8 -m benchmarks.retrieval_regression --sizes 650 700 1000 --repeats 3
```

The benchmark uses synthetic material and fixed model responses. It records retrieval hits, the candidates sent to selection, citations at each step and the final display decision. It covers English and Chinese queries and distracting branches in Chinese. It does not measure the accuracy of a live model. Pass `--sizes` without values to check evidence paths only.

Timing starts after the model loads. Each group clears the document cache, runs a cold query, then repeats the query. The benchmark checks that the top six results keep their order and measures vector reuse by the number of encodings. Under the default budget, a repeated query against the 650- and 700-record fixtures should encode only the query. Omit `--check` to examine misses with a smaller cache or larger data set.

The cache budget covers document vector matrices. Model weights, Python objects and temporary arrays also use memory. Call `team_memory.retrieval.vector_cache_info()` in the same process to inspect capacity, hits, misses, evictions and bypasses. Use `clear_vector_cache()` to clear the matrices and counters.

### Models and adapters

- Install Chinese BGE with `python -B -m tools.models --download`. Add `--language en` for the English model or `--language all` for both.
- For an offline installation, run `python -B -m tools.models --language all --source "E:\model-backup"`. The source directory must contain `bge` and `bge-en` subdirectories, each with `model_quantized.onnx` and `tokenizer.json`. Verification failures stop installation for the affected language.
- Set `TEAM_HINDSIGHT_PYTHON` to a trusted interpreter running Hindsight API 1.3.3 to use the native adapter. The default is the current interpreter. The core installation excludes Hindsight and starts no third-party database or Reflect service.
