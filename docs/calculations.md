# Recalculate a result and trace corrections

Suppose a colleague reports a Strouhal number of 0.30 for run A. You later discover a possible error in the timestamps. Which conclusions need another look?

Open **Recalculation and corrections** (`复算与纠错`, `/calculations`) as a full member. Select `用例子看一遍`, then `模拟时间列出错` to try the example without changing your records. The workbench traces a number back to its inputs, shows what depends on it and lets you pause affected results while you investigate.

The current calculator supports the [P1 teaching template](../examples/首轮样例/01%20公开依据/圆柱绕流基准.txt) for two-dimensional flow around a cylinder. It runs post-processing on synthetic signals. It runs no CFD solver, and a value close to the benchmark cannot establish convergence or validate a physical conclusion.

## Try the bundled example

1. In the local demo, select `新建复算` and create records for A and B. Check the integration time step and the interval between exported lift samples separately. For A, the analysis window spans lines 12–212 of the CSV. Seven peaks give six complete periods over two seconds, so the frequency is 3 Hz.
2. Check the source versions, formulas and peak positions, then approve each record with `核准记录`. With mean speed **U** = 1 m/s and diameter **D** = 0.1 m, the calculation for A gives **St = f D / U = 0.30**. B gives approximately 0.294118.
3. If the conditions are comparable, select A as the current run and B as the reference. Generate and review the difference `St(A) − St(B)`. The comparison keeps both record IDs.
4. On the approved comparison, select `保存带出处的数值答复` to save an answer citing the difference. OntoVine states the selected value, unit where applicable and record ID. This action uses no online model and does not verify assumptions in the question.
5. In A, expand `采样时间列` (sample timestamps), select `提出更正`, enter the concern and preview the impact. Confirm only after reviewing the affected and unaffected items.

| After the timestamp pause | Why |
| --- | --- |
| A's period count, frequency, St, comparison and answers citing those results are paused. | Each depends on the timestamps, directly or through another result. |
| A's diameter, mean velocity and Reynolds number (Re) remain available. | They come from the case card and reference definitions. |
| B's independent results remain available. | This correction concerns A's time series. |

Open `看纠错记录` to revisit the records affected when a pause began. You can still follow these links after the pause ends. If a separate concern affects A's diameter, resolving the timestamp issue restores the frequency while St and the comparison remain paused. Each result becomes available once all its dependencies are valid and all relevant pauses have ended.

For older answers in knowledge-base chat, see [Tracing chat references](history.md).

## Use your own run

A new [project](projects.md) starts with no teaching files. In `原件管理` (source files), register three authorized UTF-8 files. Select them when creating the calculation. The run ID must start with an uppercase letter and contain up to 64 uppercase letters or digits. The parser expects the Chinese template text shown in the linked examples. Display filenames can differ.

| Source | Required content |
| --- | --- |
| [Reference TXT](../examples/首轮样例/01%20公开依据/圆柱绕流基准.txt) | Lines 9 and 10 define the P1 mean velocity profile, Re and St. |
| [Case card TXT](../examples/首轮样例/02%20仿真复核/A工况卡.txt) | Line 1 names the run. Lines 3–7 give the diameter, kinematic viscosity, peak inlet speed, integration time step, sample interval, analysis window and reference to the P1 speed definition. |
| [Lift time series CSV](../examples/首轮样例/02%20仿真复核/A升力时序.csv) | Use the literal header `算例,时间_s,升力系数_CL_合成`. Every row must have the same run ID, a timestamp at the specified interval and a valid lift coefficient. Keep samples on both sides of the window so the endpoint peaks can be identified. |

To make a practice copy called Q29, replace `教学算例 A` with `教学算例 Q29` on the first line of the case card, change `A升力时序.csv` to `Q29升力时序.csv` in the window definition, and set the first column of each CSV data row to `Q29`. The window must begin and end on peaks and contain at least two complete periods. The [input checks](../team_memory/evidence.py#L185) also check peak spacing and peak-to-trough variation. A failed check prevents draft creation.

Register corrected data as a new source. Direct edits to a registered file break its digest check. Using a revised series with the same case card creates a separate draft. Select `同批其他输入` to compare records and review previous approvals and corrections. If two runs use the same field from the same source version, a pause on that field affects both. Earlier calculation and range-search tools also honor pauses. The range search can still return unaffected quantities.

## Storage and API

[CalculationDesk](../team_memory/calculations.py) saves calculated values, source digests, approvals and correction history in `*.calculations.sqlite3` beside the materials database. The raw time series stays in the source directory. Include the databases, sources and manifest in a single [project backup](backup.md). Reading, approving, correcting and restoring records all trigger source checks. An invalid node's old value is withheld.

The workbench posts JSON to `/api/calculations/<action>`. The host determines the actor. A record ID (`id`) identifies a calculation, comparison or saved answer. A correction target (`target`) identifies an individual node in the record details.

| Action | Request and effect |
| --- | --- |
| `state`, `detail` | Send `{}` for the list and summary, or `id` for one record. |
| `run` | Send `batch`. For custom inputs include `card_code`, `series_code` and `reference_code`. An omitted reference defaults to P1. |
| `approve` | Send `id` and `checked=true`. |
| `compare` | Send `left` and `right`, identifying two distinct approved calculations. |
| `cite` | Send `id`, `key`, `question` and `checked=true`. The server constructs the answer from an approved numerical node. |
| `preview` | Send `target` and `reason` to obtain dependency paths and a preview token. |
| `apply` | Resend `target` and `reason` with `token` and `checked=true`. Refresh the preview if inputs, approvals or dependencies have changed. |
| `restore` | Send `event` and `checked=true` to lift the selected pause. |
| `history` | Send `{}` to inspect your own matching chat turns and candidate links. |
| `history_decide` | Send the link's `id`, `decision` (`confirm`, `dismiss` or `reset`) and `checked=true`. |

Run `python -B -X utf8 -m unittest tests.test_calculations` from the repository root. The tests use temporary databases and cover custom inputs, synthetic signals, missing evidence, concurrent approvals, comparisons, saved answers, stale sources and overlapping pauses.
