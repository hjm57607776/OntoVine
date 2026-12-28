# Answers with checkable evidence

In chat, ask about a specific object, batch or document. Open a numbered citation to check the original passage or the approved calculation behind it. You can do this with no model connection.

For a local demonstration, ask **入口平均速度怎样计算？** to find the teaching card on mean inlet velocity. For a numerical answer, run and approve batch A in [Recalculation and correction](calculations.md), then ask **A 批的 St 是多少？**. Follow up with **那频率呢？** in the same conversation. Without a current approval, chat explains which evidence is missing.

## What the server can cite

| Source | Selection and checks | Citation |
| --- | --- | --- |
| Selected [private documents](chat-files.md) | A file selection limits this turn to the owner's selected uploads. Select files again for follow-ups. The search returns up to eight excerpts. | The file name, location, excerpt, upload ID and reference |
| [Approved calculations](calculations.md) | Chat identifies the requested batch and quantity or an explicit record ID. Ambiguous versions require clarification. A difference needs its own approved comparison in the recorded direction. | The record, field, dependency node, value, unit and formula |
| Team memory | The workbench searches current, accepted judgments with readable sources. Chat checks the revision state, date limits and review flags. Conditions and restrictions remain attached to the claim. | A versioned judgment and its original excerpts with locations |
| Teaching cards | The standalone demo can fall back to the original K001, K002 and K003 cards. The server checks all fields, version 1 and the P1 or P2 source before use. Shared projects have no such fallback. | The card, scope, limitations, source and line range |

A mathematical definition in a teaching card cannot establish a value for a particular run. Chat reads approved values from the ledger. It cannot approve a result, run a simulation or publish a memory. A pause propagates along the field's dependencies. For example, a disputed time series can block frequency and St while leaving a separately supported Reynolds number available.

## Model use for one question

Enabling the [model connection](models.md) gives the server a destination. Chat still defaults to local retrieval. Explicit model use for a question allows the server to send the current question and selected evidence to that destination. A separate check can send the proposed answer and cited evidence again. The adapter may retry malformed replies. Consider the sensitivity of the text itself, including any identifiers or names inside quotations.

- The host assigns temporary citation numbers. It omits file names, internal source locators, account metadata and the previous transcript from model input. For an explicit follow-up, the previous available question can guide a **local** search. That search can select relevant evidence for the new question.
- A draft consists of short claims with references. The host checks the shape of each claim, its citation numbers, quantities, units, polarity and condition markers. For calculations, only a narrow set of restatements of the exact batch, quantity and value can pass.
- A separate request to the same model checks each sentence against its cited evidence. Every sentence needs an affirmative verdict. The host generates the visible reference markers and retains the recorded restrictions. A selection-only reply can show source statements directly without a second request.
- If the draft fails validation or review, chat falls back to locally assembled evidence. If the model reports insufficient support, chat withholds the conclusion. Checks reduce errors but cannot prove semantic correctness. Verify important conclusions against the cited records.

## History and withdrawal

The project stores each completed question, answer, citations and model status in its local session archive. Chat reloads prior turns for the current account on resume, including after a restart. It rechecks access and sources before using the model, after each reply and before saving the answer. A change during a request can stop that turn.

When history is reopened, the server rechecks each citation against its source. Pauses, withdrawal, replacement, expiry and attachment removal can hide an earlier answer and exclude it from later context. Resolving a pause can make an unchanged source usable again. A new file upload or new calculation revision cannot silently replace the cited one. Withdrawal cannot recall data already displayed or sent. Protect local archives and [backups](backup.md).

## HTTP contract

Members use `POST /api/chat/ask` with the normal [session and request token](multiuser.md). The minimal JSON request is `{"message":"A 批的 St 是多少？"}`. Optional fields are `session` for continuation, `attachments` for up to five selected file IDs and boolean `use_model` for this turn. The server determines the project, identity, role and provider.

The response includes `session`, `turn_id`, `answer`, `note`, `citations`, `status`, `model_status`, `model` and `usage`. Each citation has a one-based `number`, a `kind`, an `id`, a `title`, a `statement`, a `quote` and a `location`. A marker such as `[1]` refers to that turn only. Fetch `/api/chat/detail` again before opening old references. A blocked answer can have a null `assistant` and no visible citations.

| Field | Values |
| --- | --- |
| `status` | `answered` for a supported response, `clarify` for material requiring a condition check, `insufficient` for a gap or `discussion` for a greeting or conversation prompt |
| `model_status` | `off` for local retrieval, `skipped` when the model was requested but unavailable or unnecessary, `applied` for an accepted model result or `fallback` for local evidence after an unsuccessful model attempt |

The older `/api/talk` endpoint retains its model-backed candidate workflow. Use `/api/chat/ask` to request the evidence checks described here.

Run `python -B -X utf8 -m unittest tests.test_chat_evidence -v` from the repository root. The tests use temporary workspaces and a loopback HTTP fixture with scripted responses. They check request boundaries and citation behavior without measuring the quality of a production model.
