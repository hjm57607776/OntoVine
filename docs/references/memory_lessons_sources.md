# Reviewing lessons from previous work

The section on Riverty's Lessons Learned Agent in [Atlassian's case study](https://www.atlassian.com/blog/confluence/how-confluence-agents-transform-your-business) describes how to find earlier analyses for a current problem. The review shows what the team tried, what happened, which limits apply and where to find the original material. Atlassian published configuration advice and sample prompts but did not describe the internal implementation. OntoVine adopts the review method and supplies its own Chinese prompts, data structures and validation code.

## What a review shows

When a member requests a review during a search, the host selects matching approved claims the member can access. It passes those claims in full, together with the current question, to `memory_lessons.build_lessons`. The same approach works for simulation trials, theoretical research and general questions.

Each claim appears separately. The main statement, limits and explanations each retain the exact wording, source ID, version, location and any recorded excerpt offsets. The current query supplies the question. Fields for unreported conditions and experimental outcomes stay blank.

A single claim may describe several trials. For example, one passage may say oscillations continued after the time step was halved. A second may report convergence after switching to double precision. Presenting the passages separately prevents a reader from attributing convergence to the smaller time step. If a single sentence mixes outcomes from several trials, the prompt asks the model to leave the outcome unclassified. The complete quotation remains available for review.

## Model and host responsibilities

1. By default, the review shows approved quotations with the original limits in the conditions column. If a member enables the model, it receives the current question, local IDs, approved claims and each quotation with its role. The host excludes the original questions, internal review comments, unreviewed tags, complete source documents and the rest of the knowledge base.
2. The model can assign only whole quotations to predefined columns. The host checks each claim ID, quotation ID, exact passage and destination against the current review. Changes to negation, numbers or units invalidate the assignment. Limits and explanations can describe only conditions or scope. They cannot serve as evidence of an action or outcome. The same quotation cannot count as both success and failure. A separate quotation may document a conflicting outcome.
3. If the response is malformed, cites an unknown ID, edits or shortens a quotation, or assigns conflicting labels, the host discards all model assignments for that review and displays the original passages. A change in permissions ends the operation. The host must recheck access and versions before calling the model and again before returning the page.
4. Code can verify the exact text. The model may still misclassify an outcome as effective or ineffective. These columns only help readers inspect the evidence. They add no evidence to answers, leave approved claims, the ontology, composite memories and topic pages unchanged, and never create tickets or publish material automatically.

`tests/test_memory_lessons.py` uses local test doubles to check column assignments, multiple outcomes, access denial, tampered input, fallback behavior and verbatim matching. These tests do not measure the classification accuracy of a live model.
