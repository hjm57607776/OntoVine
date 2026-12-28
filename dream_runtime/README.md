# Running the archived Anthropic Lead workflow locally

This directory contains the workflow emitted by cell 24 of [Anthropic's dynamic workflow notebook](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/managed_agents/CMA_dreaming_with_a_dynamic_workflow.ipynb). See the [MIT license](LICENSE), [archived script](lead-workflow.js) and [local bridge](bridge.cjs).

The bridge verifies the original bytes of `lead-workflow.js` at startup. The expected SHA-256 digest is `2e3d52ca2ff61559cb35a5400886b8606b74c804698bb02e4de5e7f35fd9431b`. The bridge supplies the initial values of `files`, `memDir` and `groupSize` at runtime. The archived script controls grouping, phase order, role assignments and aggregation.

The bridge exchanges local files and treats replies as data. The host controls permissions, isolates the roles, invokes the model and manages the memory directory.

## Run protocol

Create a fresh directory for each run. Place the input files under `inputs/` and provide a `manifest.json` file like this one.

```json
{"files":["inputs/00.txt","inputs/01.txt"],"memDir":"memory","groupSize":3}
```

The host may place a copy of the current memory in `memory/` before launch. From the run directory, start the bridge with `node /absolute/path/to/dream_runtime/bridge.cjs`.

1. The host dispatches analysis tasks from files such as `threads/00.task.json`. Write the complete response, such as `{"summary":"Checked"}`, to a temporary file in the same directory, then rename it to `00.result.json`. A failed role returns `{"error":"Brief explanation"}`.
2. The workflow waits for every result in a group before dispatching the next group. The final task, `threads/organizer.task.json`, expects `threads/organizer.result.json`. One valid response is `{"index_entries":2,"changes":["Updated the index"]}`. The organizer receives no analyst summaries.
3. Inspect `events.jsonl` and `workflow-result.json`. The original workflow aggregates individual role failures. The host should check `failures`, `organized` and `organizer_error`. A transport timeout aborts the run with a nonzero exit status. Each task has a default timeout of 180 minutes. Set `DREAM_BRIDGE_TIMEOUT_MS` to change it.

The bridge preserves run records and refuses to overwrite existing tasks or responses. To check the protocol offline, run `python -B -m unittest tests.test_dream_bridge` from the repository root. The test uses temporary directories and simulated replies.
