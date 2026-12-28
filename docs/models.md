# Model connections, usage and withdrawal

The [chat home](chat-evidence.md), legacy card discussion and memory workbench use the same server-configured model destination. A member must enable the connection in the UI before use. Offline demos and retrieval without model interpretation can run without a chat model.

On the chat home, users opt in to model interpretation for each question. Relevant evidence may include excerpts from the files selected for that turn. The separate discussion tool on the cards page follows its original model and conversation settings.

In a [shared project](multiuser.md), each browser login has its own connection, API key and active chat context. Usage totals cover the project within the server process. In single-user and demo modes, pages connected to the same running service share its connection.

## Choose a provider

Set environment variables in the terminal that starts OntoVine. The server controls the model, destination and optional prices. Browser requests cannot change them. To switch providers, stop the service and restart it in a clean environment with the new settings.

| `ONTOVINE_MODEL_PROVIDER` | Server configuration | Member action |
| --- | --- | --- |
| `deepseek` (default) | Fixed `https://api.deepseek.com/chat/completions` and `deepseek-flash` | Check the destination and enter the API key |
| `compatible` | Full HTTPS Chat Completions URL and model name | Enter the provider's API key. Other prefixes besides `sk-` are accepted |
| `local` | HTTP or HTTPS on numeric loopback `127.0.0.1` or `[::1]` | Enable the local model explicitly. This mode rejects API keys and bypasses proxies |

### Local model

Start a compatible inference service on the same machine as the OntoVine server. Replace the port and model name below as needed.

```powershell
$env:ONTOVINE_MODEL_PROVIDER = 'local'
$env:ONTOVINE_MODEL_URL = 'http://127.0.0.1:8000/v1/chat/completions'
$env:ONTOVINE_MODEL_NAME = 'my-local-model'
python -B -X utf8 server.py --memory
```

In a shared deployment, loopback refers to the server machine. Check whether the local inference service itself forwards data elsewhere.

### Compatible HTTPS provider

Replace the placeholder with a team-approved endpoint and model. Verify the hostname and model displayed in connection settings before supplying a key.

```powershell
$env:ONTOVINE_MODEL_PROVIDER = 'compatible'
$env:ONTOVINE_MODEL_URL = 'https://models.example.invalid/v1/chat/completions'
$env:ONTOVINE_MODEL_NAME = 'approved-model'
python -B -X utf8 server.py --memory
```

For a registered project, replace the final command with a [project launch command](projects.md), such as `python -B -X utf8 server.py --project flow --shared --memory`.

The endpoint must end in `/chat/completions`. The adapter rejects embedded credentials, query strings, fragments and redirects. A failed call does not trigger automatic forwarding to another provider. OntoVine does not load other applications' model credentials.

## Request and response format

- OntoVine sends non-streaming `messages` at temperature 0. The `max_tokens` limits are 850 for knowledge base chat and 6,000 for workbench calls. DeepSeek requests disable thinking. Remote requests ask for a JSON object. Local requests rely on the prompt to specify JSON.
- The adapter expects the configured `model`, a nonempty `choices[0].message.content` and normal completion. The built-in DeepSeek adapter also accepts the aliases listed in the [implementation](../team_memory/model_service.py).
- OntoVine records usage when `usage.prompt_tokens`, `usage.completion_tokens` and `usage.total_tokens` are all valid nonnegative integers. Missing or invalid usage remains unknown. The transport does not automatically repeat a timed out or uncertain network request.
- Disconnecting clears the active chat context and stops maintenance for that connection. Existing audit records, stored conversations, pending drafts and project counters have separate lifetimes. See [data handling](../SECURITY.md).

## Interpret the counters

Members can view usage in the workbench. The endpoint `POST /api/memory/model_status` accepts `{"space":"team"}` under the same authentication and request checks as other workbench calls. It returns the provider, host, model, connection state, whether a key is required and current counters. The counters exclude prompts, answers, quotations, request headers and URL paths. The separate session archive may contain conversation content.

| Field | Meaning |
| --- | --- |
| `metrics.total` and `metrics.stages` | Overall and per-stage totals. Stages include `dialogue`, `form.01`, `select`, `interpret`, `audit`, `scan` and `remodel` |
| `calls`, `attempts`, `retries` | Completed logical calls, transport attempts and retries. Chat can retry a malformed response once. Follow-up searches and review steps count as separate calls |
| `failures` and `metrics.errors` | Failed calls and individual error events, such as timeouts, rate limits, HTTP errors, unexpected model names, malformed responses and changes to authorization. A successful retry can leave an earlier error event. The application handles insufficient evidence separately |
| `elapsed_ms` | Accumulated time across completed calls, including response processing and authorization checks. Overlapping calls can exceed wall-clock time |
| `usage_count` and token totals | Number of valid usage reports and their token sums. Missing reports do not imply free use |
| `estimated_cost` | Estimate in the configured currency. Returns `null` unless both prices are configured and all attempts in that group reported valid usage |

For cost estimates, set `ONTOVINE_INPUT_PRICE_PER_MILLION` and `ONTOVINE_OUTPUT_PRICE_PER_MILLION` before startup. Use the same currency for both prices. The estimate multiplies each token count by its price, adds the results and divides by one million. Invoices can differ due to caching, tiers, taxes or other adjustments.

## Withdraw material during a call

Draft formation, ontology updates and model-assisted review take an authorized snapshot and release the project write lock while waiting for the provider. Use the workbench's source authorization panel to withdraw material. A second tab in the same project also works. Confirming withdrawal on a busy page reloads the page and clears unsaved input.

The workflow rechecks the connection, authorization, sources, active claims and ontology before sending or committing results. Changing the connection invalidates old work even if the same key is entered again. Withdrawing material or disconnecting cannot recall requests already sent or cancel charges already incurred.

## Test locally

```shell
python -B -X utf8 -m unittest tests.test_model_service tests.test_concurrent_review tests.test_dialogue_records tests.test_memory_mainline tests.test_multiuser
```

These tests use loopback HTTP, simulated model responses, temporary databases and archived examples. They do not measure the output quality of a deployed model.
