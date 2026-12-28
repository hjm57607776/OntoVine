# Benchmarks, ablations and review records

[Project overview](../README.md) · [Knowledge links](#knowledge-link-ablation) · [Workbench results](#workbench-results-by-question-type) · [Four systems](#single-retrieval-comparison) · [Citation review](#independent-citation-review) · [Retrieval](#retrieval-coverage-and-answer-accuracy) · [Runs](#archived-runs) · [CSV fields](#csv-field-guide)

The main experiments use 455 synthetic records, 100 single-hop questions and 100 multi-hop questions from FactConsolidation 6k in the [Conflict Resolution split of MemoryAgentBench](https://huggingface.co/datasets/ai-hyz/MemoryAgentBench/blob/7ea066982b140a19337e17e60d45d4076e042faf/data/Conflict_Resolution-00000-of-00001.parquet). The team used the questions during development. Treat the results as regression baselines for the versions and settings described below. Performance on unseen production data remains unmeasured.

Three measures answer different questions.

| Measure | What counts as a success |
| --- | --- |
| Answer accuracy | A definite answer matches at least one reference after normalization. Clarifications, withheld answers and unanswered questions stay in the denominator. |
| Citation support | A reviewer can infer the conclusion from the passages the answer actually cited. The strict score requires both reviewers to agree and the answer to match a reference. |
| Reference text coverage | At least one retrieved passage contains a full reference string. This can include a namesake or an unrelated mention. A text match alone leaves the reasoning chain unverified. |

## Knowledge-link ablation

### Does following links improve the final answer?

In [round 16](results/main.csv), both OntoVine configurations used the same indexed knowledge base, ontology groups, questions, answer model and retrieval budget. Each question had one retrieval with up to six passages totaling at most 4,000 characters. Only the use of existing links during retrieval changed. The table counts **final answers matching a reference**.

| Questions | Links off (`nojoin`) | Links on (`full`) | Gained | Lost | Change in accuracy |
| --- | ---: | ---: | ---: | ---: | ---: |
| Multi-hop | 21/100 | 78/100 | 58 | 1 | +57 percentage points |
| Single-hop | 100/100 | 100/100 | 0 | 0 | No change |
| All | 121/200 | 178/200 | 58 | 1 | +28.5 percentage points |

All 59 questions whose outcomes changed were multi-hop questions. Keeping the index fixed isolates the effect of following existing links on answer accuracy. The experiment leaves automatic ontology construction, inheritance and grouping in place, so it cannot tell us how much each of them contributed. The experiment did not include paired citation reviews of every answer in both configurations.

### Can the ontology recover links the organizer missed?

We removed four known candidate pairs from the organizer's comparison list across three offline practice cases. We held the atomic claims and concept definitions fixed and checked which pairs the ontology search could send back for review. This test does not call an answer model.

| Case | Pairs removed | Recovered with search off | Recovered with search on |
| --- | ---: | ---: | ---: |
| Fluid simulation | 1 | 0 | 1 |
| Theoretical research | 2 | 0 | 1 |
| Knowledge base Q&A | 1 | 0 | 1 |
| Total | 4 | 0 | 3 |

All three recovered pairs still needed review. This small test shows that the ontology can surface additional candidates after an artificial omission. It gives no estimate of link precision on a real workload.

Run these commands from the repository root. The first checks the archived scores and charts. The second executes the [three-case ontology test](../tests/test_ontology_pairs.py).

```bash
python -B -m tools.scorecard
python -B -X utf8 -m unittest tests.test_ontology_pairs.OntologyPairs.test_three_archived_scenarios_withhold_original_model_suggestions
```

## Workbench results by question type

The latest complete results for each question type use the same knowledge base snapshot. The two sets of question IDs are disjoint.

| Questions | Source | Matches | Accuracy |
| --- | --- | ---: | ---: |
| Single-hop | [Round 24, S00–S99](results/round24.csv) | 100/100 | 100% |
| Multi-hop | [Round 25, M00–M99](results/round25.csv) | 60/100 | 60% |
| **Combined** | **200 distinct questions across two runs** | **160/200** | **80%** |

The most recent single run to rebuild the knowledge base and answer all 200 questions was round 24, with **158/200** matches. Round 25 reran only the multi-hop questions. The [four-system comparison](#single-retrieval-comparison) keeps the original responses from all four systems.

## Independent citation review

The [round 22 review records](results/round22.csv) compare OntoVine with Hindsight's native multi-step Reflect workflow. For the strict score, the answer must match a reference and both reviewers must judge the original citations sufficient.

| Configuration | Single-hop passed | Multi-hop passed | Both criteria met | Share of all questions |
| --- | ---: | ---: | ---: | ---: |
| OntoVine workbench, round 22 | 100/100 | 63/100 | 163/200 | 81.5% |
| Hindsight 1.3.3, native Reflect | 100/100 | 62/100 | 162/200 | 81% |

The difference is one question. The systems used different query budgets, and the two reviewers were separate instances of the same model, so they may share biases. The results give little evidence of a consistent advantage.

- Of 165 matching OntoVine answers, the reviewers disagreed on two.
- Of 186 matching Hindsight answers, both reviewers found insufficient support for 18 and disagreed on six.

In round 25, OntoVine gave **62 definite answers**, of which 60 matched. Hindsight's **62 multi-hop passes** in the table above count answers that also passed both citation reviews.

## Retrieval coverage and answer accuracy

The retrieval experiment covers all 100 multi-hop questions, M00–M99, in FactConsolidation 6k.

![Reference text coverage rises from 25% to 91% when hybrid retrieval follows links. Round 25 produced 60 matching answers out of 100 questions.](../docs/retrieval-coverage.svg)

| Retrieval method | Questions with reference text in the top six passages |
| --- | ---: |
| Lexical | 15/100 |
| Vector | 22/100 |
| Hybrid | 25/100 |
| Hybrid with knowledge links | 91/100 |

**Retrieval.** The [offline script](retrieval_coverage.py) ran 400 queries against the same frozen snapshot of 294 current claims and their ontology groups. Each method received the question alone and could return up to six passages. The script read the references only after completing all queries. The last two methods differ only in the `expand_graph` setting. Following links added coverage on 68 questions and lost it on two, a net gain of 66. This comparison leaves the independent contributions of modeling and topic grouping unresolved.

The [coverage CSV](results/retrieval-coverage.csv) uses `lexical`, `vector`, `hybrid` and `linked` in the order shown. The script normalizes Unicode with NFKC, folds case, collapses whitespace and checks word boundaries. It scores each passage separately. A question scores one if a single passage contains the complete text of any reference.

**Answers.** The [round 25 answer records](results/round25.csv) come from a GPT-6.1 Terra workbench run on that same snapshot. All 62 definite answers included citations. Sixty matched, giving **60% accuracy over all 100 questions**. Of the other 38 questions, 21 lacked usable evidence or stopped before selection, 16 failed verification and one prompted a clarification. The offline retrieval rerun reused archived answer outcomes. It did not generate answers or run third-party systems.

<details>
<summary>Check the charts or rerun retrieval</summary>

Run `python -B -m tools.scorecard` from the repository root to check archived results and both language versions of the README tables and charts. The [scoring script](../tools/scorecard.py) checks IDs, status flags, paired comparisons, grouped results and the generated SVG files. It needs no model or source texts. Add `--write-chart` to regenerate the English figures in `docs/` and the Chinese figures in `docs/zh-CN/`.

To rerun retrieval, supply the original Parquet file, the frozen snapshot's `rows.json` and `graph.json`, the Chinese BGE model and DuckDB. The script verifies the input digests and writes to a new output file. The repository does not distribute the snapshot. Replace the example paths with your local paths.

```bash
python -B -m benchmarks.retrieval_coverage --dataset path/to/cr.parquet --snapshot path/to/snapshot --output coverage.csv
```

</details>

## Workbench evaluation

| Run | Procedure | Definite answers | Matches |
| --- | --- | ---: | ---: |
| [Round 25](results/round25.csv) | Repeated retrieval, selection, answering and verification on the round 24 index | 62/100 | 60/100 |
| [Round 24](results/round24.csv) | Rebuilt the index from source records, modeled and grouped claims, reviewed them and answered all questions | 161/200 | 158/200 |

Both runs used GPT-6.1 Terra with high reasoning effort. Model instances processed the prototype's requests in batches. The program checked the fingerprints of each request and reply. The round 24 build excluded questions and references. The first retrieval could return up to six groups of claims, with one follow-up search allowed. The system froze the answers before scoring them against the references.

### Reconsidering withheld answers

A [fixed-draft regression](results/round25-regression.csv) took 17 drafts withheld in round 24 and kept their original citations. The program checked each ontology path against its source passages. Reinstatement required two independent approvals.

| Round 24 blind review | Drafts | Reinstated by version 1 | Reinstated by version 2 |
| --- | ---: | ---: | ---: |
| Both reviewers supported the answer | 4 | 1 | 2 |
| Reviewers disagreed | 2 | 0 | 0 |
| Both found insufficient evidence | 11 | 0 | 0 |

Version 1 reinstated M41. Version 2 also checked the relationship expressed at each step against the question and citations, allowing M03 through. M27 conflated a spouse with a performer. In M89, an association did not establish containment. Both stayed on hold.

The fresh answer run reconsidered 17 questions, 14 of which also appeared in the fixed-draft test. The first review yielded 57 matches. Reconsideration restored M03, and follow-up retrieval added two more. A retrospective review covered the 62 definite answers and one clarification. It flagged the clarification on M43.

- **Changes since round 24.** The two runs shared 57 matches and 39 misses. Round 25 gained M03, M41 and M97 and lost M81. The fixed-draft check and fresh run differed on how a performer's style related to a work in M97. For M81, the known employer was a university while the question asked for a company.
- **Controlled comparison on M03.** We fixed the selected evidence, draft and first review. With reconsideration off, the follow-up retrieved four new passages but selected only the same three as before, leaving no basis for a new answer. With reconsideration on, both checks supported the original citations and the workbench displayed the original answer.

### Building and reviewing the index

Round 24 processed the 455 source statements in order over 23 batches. After moving 161 superseded values into history, the active graph held 294 claims, 41 concepts, 39 relation types and 295 links. Reviewers checked every current claim and link, plus 15 batches of claims grouped around the same organizing question. They flagged two potential link issues. Large groups spanned multiple batches, so the 15 batches do not represent 15 independent topics.

- **[Classes and inheritance](results/round24-hierarchy.csv).** The batch build produced three inheritance links. Comparing 389 class pairs across the index yielded seven new suggestions, six of which reached the review queue. Simulated approval in an isolated copy expanded the allowed relation combinations from 50 to 68. One risk was that the graph could place a country in the role of a capital city. Reviewers recommended revising three role-related links. Rolling back the simulation restored the original graph. The answering index never used the six pending suggestions.
- **[Answer history and blind review](results/round24-review.csv).** Round 24 matched 100 single-hop and 58 multi-hop questions. The retrospective review covered 161 definite answers and one clarification. A separate blind review shuffled 17 withheld drafts together with ten randomly selected correct multi-hop answers, hiding the references and original decisions. Fifteen withheld drafts matched the reference text, but only four received support from both reviewers. Both reviewers supported all ten controls. The review left the recorded scores unchanged.

## Single-retrieval comparison

![Four-system ranking by final answer accuracy after one retrieval per question in round 16.](../docs/answer-ranking.svg)

The [round 16 archive](results/main.csv) ranks four specific configurations by final answer matches across 200 questions. The ranking does not require two citation reviews per answer. See the [independent citation review](#independent-citation-review) for the separate multi-step evaluation.

Each system indexed the same material independently. Every question had one retrieval, with at most six passages and 4,000 characters in total. GPT-6.1 Terra answered from anonymized evidence. Some recurring sentence patterns used model-checked batch processing. When systems returned the same passages in the same order for the same question, they shared the generated answer. Indexing, retrieval implementations and information density still differed.

| System and configuration | Single-hop / 100 | Multi-hop / 100 | Total / 200 |
| --- | ---: | ---: | ---: |
| OntoVine, direct answering in round 16 | 100 | 78 | 178 |
| Mem0 2.2.1, inference on write, hybrid search and reranking | 100 | 18 | 118 |
| Graphiti 0.32.1, entity and conflict handling, hybrid search | 100 | 15 | 115 |
| Hindsight 1.3.3, automatic consolidation and Recall | 82 | 6 | 88 |

![Multi-hop answers in round 16. Following links increased OntoVine's score from 21 to 78 out of 100.](../docs/multihop.svg)

### Other ablations and version control

| Configuration | Matches / 200 | Change from full | Questions retrieving superseded text |
| --- | ---: | ---: | ---: |
| Full round 16 configuration | 178 | — | 0 |
| Link traversal off | 121 | −57 | 0 |
| Cross-batch review skipped | 134 | −44 | 198 |
| Same-topic expansion off | 178 | 0 | 0 |
| Memory updated, superseded passages still retrievable | 182 | +4 | 146 |

- Link traversal gained 58 correct answers and lost one. This measures the effect of following existing links. Formal ontology reasoning was not isolated.
- Each of the 294 current claims occupied its own topic. Disabling topic expansion left every ordered evidence set unchanged. This dataset cannot measure the independent value of grouping claims across sources.
- Cross-batch review gained 46 correct answers and lost two. The comparison used complete index versions before and after review, with no individual reviewer disabled.

### Multi-step queries and evidence quality

Native Reflect used its MID budget with up to three rounds. Reflect matched 193/200 when querying OntoVine and 186/200 on Hindsight's native index. The tools returned different evidence volumes. The single-retrieval ranking above used a different budget. Mem0 and Graphiti did not take part in this experiment.

- Reflect added 15 matches over direct answers on OntoVine. Both reviewers found insufficient evidence for 14, and they disagreed on the remaining one.
- Of Hindsight's 186 matches, both reviewers supported 162, both found insufficient evidence for 18 and they disagreed on six. The [review records](results/round18.csv) keep match scores and citation judgments separate.

## Archived runs

| Record | Purpose and limits |
| --- | --- |
| [36-question pilot](results/pilot.csv) | Shares 27 questions with the main set. Keep the scores separate. |
| [Round 16](results/main.csv) | Single retrieval across four systems, native Reflect and ablations. |
| [Round 17](results/round17.csv) | Template extraction and retrieval experiment. Of 88 multi-hop matches, both reviewers supported 67. This was a partial workbench workflow. |
| [Round 18](results/round18.csv) | Examined selection and clarification limits. The workbench gave no definite answers. A control read the same materials directly. |
| [Rounds 19–21](results/round21.csv) | Three separate workbench versions. The last matched 162/200. |
| [Round 22](results/round22.csv) | Rebuilt index and follow-up search. Of 165/200 matches, both reviewers supported 163. |
| [Round 23](results/round23.csv) | Classification only. Of 49 candidate pairs, ten led to proposed inheritance links and six reached review. No question-answering scores. |
| [Round 24](results/round24.csv) | Unified retrospective review and all 200 questions. Includes a [hierarchy simulation](results/round24-hierarchy.csv) and [blind review](results/round24-review.csv). |
| [Round 25](results/round25.csv) | Reran 100 multi-hop questions and separately [tested 17 fixed drafts](results/round25-regression.csv). |

## CSV field guide

The public CSV files contain identifiers, labels, outcomes, counts and review flags. Reassessing citation meaning or rerunning the four systems requires the source data, isolated environments, historical scripts and model call records.

### Shared fields and configurations

- Question IDs start with `S` for single-hop, `M` for multi-hop and `P` for paper questions in the pilot. Binary columns use `1` for a match or a satisfied condition and `0` otherwise.
- `full` is the complete prototype with direct answers. `mem0`, `graphiti` and `hindsight` store the other three single-retrieval results. `team` and `href` store native Reflect outcomes on the OntoVine and Hindsight indexes respectively.
- `raw` retrieves source text, `atom` adds atomic claims and `graph` adds links. `nodream` keeps links and topics but skips cross-batch review. `nojoin` disables link traversal, `nocomposite` disables same-topic expansion and `oldsource` allows superseded source values.
- `*_stale` flags any superseded passage in the results. `composite_changed` flags a change in the ordered evidence after disabling same-topic expansion. `*_observations` and `*_records` count the observations and source records returned by native Reflect.
- `review_a` and `review_b` record model judgments on selected follow-up answers in round 16 and matching multi-hop answers with links enabled in round 17. `Y` means supported, `N` means insufficient evidence and `U` means ambiguous. Blank cells indicate no review. The `r15_` prefix preserves historical comparisons from round 15.

### Workbench and review fields by round

- **Round 25.** `prior24` and `exact` are the previous and current match flags. `first` marks a match after initial verification. `appeal` and `reviews` give the reconsideration decision and call count. `followup` records the search outcome and `history` the retrospective review of displayed responses. In the fixed-draft file, `prior_support` counts prior supporting reviewers, `draft_matches` flags a text match, `pass1` and `pass2` record reinstatement by each version, and `step` and `gap` locate a failed check and classify its cause.
- **Round 24.** `prior22` and `exact` compare matches with round 22. `shown` includes displayed clarifications. `history_check` distinguishes a flag, no flag and no interpretation to review. In the question table `first` is an initial match. In the hierarchy table it is the first decision, `simulation` records the isolated test and `refs` cites original material line numbers. `vote_a` and `vote_b` record two model instances' judgments in the blind review.
- **Round 23.** Each row is a class pair. `shared` counts instances with matching names, `decision` records the organizer's assessment, `blocked` marks a programmatic hold, `dream` records independent review, `pending` marks submission for approval and `simulation_review` records review after simulated approval.
- **Rounds 18, 21 and 22.** `workstation` identifies the workbench under test. `href` preserves native Hindsight Reflect from round 16. `_cited` counts citations in a definite answer. `_a` and `_b` store review judgments, with `X` for no definite answer. Round 18's `reader` is the direct-reading control. Round 21's `trial19` and `trial20` preserve the intermediate versions' matches. `_status` distinguishes an answer, insufficient evidence, a clarification and a failed verification.
- **Round 22.** `first` marks an initial match, `followup` records the follow-up outcome, `added` counts additional candidates and `held_votes` gives both blind reviews of a withheld draft. `path_active` checks whether the original comparison's citations remain current. `path_off` and `path_on` check whether the first retrieval recovered them all with traversal disabled or enabled. `path_after` checks the final candidates after follow-up. These four fields apply only to historical Hindsight matches that both reviewers supported.
- **Round 17.** `prior_` columns preserve round 16 scores on the same questions. `unknown` flags insufficient evidence, `cited` counts citations, `nojoin_` records results without link traversal and `retriever_shared` marks identical ordered passages in both configurations.

## Offline inputs and regression tests

The repository includes components for recall, raw session processing, ontology constraints and scoring. Starting the service requires none of the early multi-round experiment scripts, external datasets or historical model calls.

- [ontology_case.py](ontology_case.py) and [terra66_ontology_lab.py](terra66_ontology_lab.py) supply fixtures and helpers for workbench and ontology tests.
- `raw_*.py`, `terra66_*.py` and [fixed10_bank.py](fixed10_bank.py) contain segmentation, retrieval and independent evaluation logic. Import them as Python modules from the project root.
- Extended experiments need additional datasets and intermediate artifacts. Put LongMemEval under `local/datasets/LongMemEval/` and LoCoMo at `local/datasets/LoCoMo/locomo10.json`. Experiment outputs go to `_build/`. The basic tests require neither dataset.
- Historical paid model runs cannot be reproduced from this directory alone. For a fresh comparison, align the questions, corpus version, model, runtime budget and scoring method. Report offline regression checks separately from new model inference.

```bash
python -B -X utf8 -m unittest tests.test_cross_case_knowledge tests.test_terra_independent tests.test_dialogue_completion
```
