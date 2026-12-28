# Tracing chat references

A colleague once asked for the Strouhal number (St) of run A. The answer was 0.30. Your team later discovers a possible error in the time units. Does that old answer still hold?

OntoVine can trace the timestamps through the period count, frequency and St to a saved chat reply. Confirming a pause on the timestamps hides the affected reply. A separate answer about the Reynolds number (Re) of run A remains available because its calculation uses independent inputs.

## Try it

1. Approve run A in the [calculation workbench](calculations.md). The local demo includes the teaching sources. New projects start empty.
2. Use a saved knowledge-base conversation containing a reply such as `Batch A St = 0.3`. Matching existing transcripts runs locally without a model. To create a new conversation, check which material you can send before enabling a [model connection](models.md) and opening `知识库对话`.
3. In `复算与纠错`, select `查聊天引用` (chat references). Inspect the quantity and reason for each link, open the calculation, and confirm a candidate or dismiss a false match. You can reset a manual decision.
4. In run A, expand `采样时间列` (sample timestamps), select `提出更正` and preview the affected items. The pause starts only after confirmation. In the chat references view, filter by `已暂停或失效` to see the reason.
5. Check the source before lifting the pause. Another active correction or a stale source can keep the reply unavailable. You can review past corrections after resolving them.

## How matching works

The matcher reads question and answer pairs from the primary thread of knowledge-base chat in the same project. It checks stored text against approved [calculation records](../team_memory/calculation_graph.py) when you open the workbench, preview a correction or review a link. A conversation can predate the calculation you later approve.

| Example | What OntoVine does |
| --- | --- |
| `Batch A frequency = 3 Hz` | Looks for a unique approved match on run, quantity, value and unit. |
| Question `Batch A St?` and answer `0.3000` | Takes the run and quantity from the question and the number from the answer. |
| Immediate follow-up `那频率呢？` (“What about the frequency?”) and answer `3 Hz` | Reuses a single unambiguous subject from the preceding turn in the same account and conversation. |
| Full record ID starting with R, D or Q | Checks the quantity against a calculation, comparison or saved numerical answer, respectively. This can distinguish different versions of a run. |
| `Batch A D = 100 mm` | Converts the diameter to 0.1 m before comparing it. |
| `Batch B St ≈ 0.2941` | Allows a rounded decimal with at least three significant digits. The error must fit both half a unit in the last displayed place and 0.5% of the reference value. |
| Multiple matching versions, or a missing unit in `Batch A frequency = 3` | Requests review. A candidate alone cannot trigger a pause. Confirm a version, or reset your choice to inspect the alternatives. |
| A bare 0.3 with no context, conflicting units, mismatched values, recognized negations or hypotheses, or an unknown record ID | Leaves the answer unlinked when the evidence is insufficient or contradictory. |

The [matching rules](../team_memory/calculation_match.py) cover St, Re, frequency, mean and peak velocity, diameter, kinematic viscosity, integration step, sample interval, period count, window duration and differences in St. If an answer references multiple quantities, pausing any linked quantity hides the whole reply.

**An automatic link identifies agreement with an approved value.** It cannot establish which source the model actually consulted or verify other claims in the reply. The matcher recognizes a limited set of phrases and units, mostly from the Chinese teaching template. It can miss derivations, tables, paraphrases and omitted context. Verify important claims against formulas and sources. For a direct reference, use `保存带出处的数值答复` to save a numerical answer from the calculation itself.

## Ownership and permissions

- In [project mode](projects.md), full members can inspect their own matching answers. A correction preview can show anonymous IDs and counts for other members' replies. It withholds their names, conversation IDs, questions and answers.
- The host records the account for each new turn. Older project chats with no owner contribute only to anonymous impact analysis until an administrator verifies their ownership. In the local demo, the `local` identity owns earlier unmarked conversations.
- The chat reference view withholds paused and stale replies. Later knowledge-base requests exclude those replies and replies pending review from the context sent to the model. A pause cannot recall copies or requests that have already left the workbench.
- [History processing](../team_memory/calculation_history.py) reads the original questions and answers without editing the archive. The calculation database records link fingerprints, human decisions, actors, times and correction effects. Matching a reply does not publish it as shared knowledge.
- The scope is the local knowledge-base chat archive. External messaging apps, exported text, model request bodies, tool output and subthreads are outside the scan.

## Assign older conversations

Stop the project service before changing ownership. Use the following commands only for project conversations with no original owner. Replace `flow`, `session-id` and `lin` with a verified project, conversation and full member. For a custom working directory, insert `--home PATH` before the subcommand.

List conversation IDs, creation times, reply counts and existing assignments without exporting the messages.

```shell
python -B -X utf8 -m tools.history list flow
```

After verifying the owner, assign the conversation.

```shell
python -B -X utf8 -m tools.history assign flow session-id lin
```

To remove an incorrect assignment, run the following command. Verify ownership again before assigning the conversation to another account.

```shell
python -B -X utf8 -m tools.history unassign flow session-id
```

Keep the archive intact and follow the [project backup and restore procedure](backup.md).

## Local verification

```shell
python -B -X utf8 -m unittest tests.test_calculation_history tests.test_dialogue_history tests.test_calculations
```

These tests use temporary databases, synthetic input and controlled model responses. They cover older archives, identical values across versions, account isolation, anonymous previews, overlapping pauses, filtering of model context and cancellation of a follow-up when its evidence changes during a model call.
