# Find and resume a conversation

Open `/` as a full member. In **History** (历史对话), search for words from a title, a question or a currently available answer. Select a conversation to reopen it, including after a restart. Use the pencil to rename it and the star to keep it above unstarred conversations. **Starred only** (仅收藏) narrows the list. Within each group, conversations with newer replies appear first.

A follow-up can use up to the six most recent usable turns. The server checks ownership and current evidence each time it builds context. Selecting a previous conversation does not select its [private files](chat-files.md) for the next question. Select those files again when you want to ask about them.

## What a correction changes

Suppose you asked about the frequency of run A. A teammate later pauses the timestamps used to compute it. Your correction bell (纠错提醒) shows which answer needs attention. The teammate can see the anonymous impact of a calculation change without seeing your question, title or reply.

| Current state | What you can do |
| --- | --- |
| Paused | Check the underlying calculation or reviewed team claim. The answer remains hidden while any related pause applies. |
| Source unavailable or changed | Check the source version, withdrawal or attachment. Ask again with current evidence if necessary. |
| Match needs review | Open [Chat references](history.md) in the calculation workbench to inspect your original wording. Confirm or dismiss the proposed match. |
| Restored | Open the conversation and check the answer again. Resolving one issue can leave another issue in place. |

The question remains visible to its author. The main chat view hides affected answers, notes and citations. Search and resumed context also exclude those answers. The dedicated calculation review view can show a candidate match to its owner so they can decide whether the link is correct. A pause or invalid source takes precedence over this exception.

The bell keeps the latest notification for each affected turn. Marking it as read changes only your inbox. A later status change gets a fresh unread notification. The server checks for changes on requests from the chat page. A recorded [calculation correction](calculations.md) can produce a restored notification even if the whole pause occurred while you were away. For other sources, notifications reflect changes seen at a check. The inbox is a current status view. Consult the underlying records for the full correction history.

## Personal suggestions

The server checks new user messages locally for single-line observations, procedures and corrections. The rules can miss a useful statement or misinterpret a qualifier. A shortlisted item is a pointer to the original message in the owner's archive. Repeated identical messages produce at most one suggestion for that account.

Open **My tasks** (待我处理) to review the complete passage. Dismiss it or confirm the exact wording and submit a topic. The team can see that passage and topic during review. An accepted claim can then appear in answers. No other messages or file contents are released with the passage. Information you typed from a file can still appear in that sentence. Check sensitive details before submitting. Use the workbench's source controls to withdraw a shared passage.

The visible chat tab checks for changed replies on return and every 30 seconds. Notifications are local to the app. A short pause on a non-calculation source can end between checks.

## Ownership and storage

- The standalone demo uses a single `local` identity. Everyone using that demo shares its history. Use a [shared project](multiuser.md) for individual accounts.
- In a project, only the owner can open, rename, star or resume a conversation. The server checks the signed-in account on each turn. The conversation ID grants no access by itself. A user with the same account name in another project has a separate archive.
- Older project turns without ownership stay hidden until an administrator [assigns the old conversation](history.md#assign-older-conversations). Later turns keep their own recorded owners. Removing or changing the legacy assignment affects only the unmarked turns.
- History uses complete question and answer pairs from the primary dialogue thread. It skips failed turns, ambiguous ownership, subthreads, tool calls and prompts. Older answers without stored citations can still be checked against recognized calculation references. The system cannot reconstruct missing source citations.
- The project keeps the original events in `data/materials.sessions.sqlite3`. It creates `chat_preferences` and `chat_alerts` in that database as needed. These tables hold per-account preferences and notification state. Renaming a conversation leaves the recorded events and original export unchanged.
- Withdrawing evidence hides dependent answers on recheck. It cannot erase earlier exports, [backups](backup.md), requests already sent to a [model](models.md) or the original archived events. Protect local files and backups, and verify who owns each account before granting access after a restore.

## API and offline tests

The chat page sends authenticated POST requests to `/api/chat/` followed by the action below. The host supplies the project and account. Callers cannot set them in the request body.

| Action | Request fields | Result |
| --- | --- | --- |
| `list` | Optional `q` (up to 200 characters), `starred`, `offset` and `limit` (1–200, default 50) | Matching summaries, total matches and unread count |
| `detail` | `session` | Summary and chronological turns with current citation status |
| `rename` | `session`, `title` (up to 80 characters) | Updated summary |
| `star` | `session`, boolean `starred` | Updated summary |
| `ask` | `message`, optional `session`, `attachments`, `use_model` | New turn in an existing or new conversation |
| `suggestions` | Empty object | Pending private suggestions from the current account |
| `dismiss` | Suggestion `id` | Remove a suggestion from the queue |
| `share` | Suggestion `id`, optional `topic` and `confirmed: true` | Release the stored words for team review |
| `alerts` | Empty object | Latest notifications with unread entries first |
| `read` | One notification `id` or `{"all": true}` | Updated notifications and unread count |

Run the following checks in a disposable environment from the repository root. The tests create temporary projects and require no model credentials.

```shell
python -B -X utf8 -m unittest tests.test_chat_history tests.test_dialogue_history tests.test_calculation_history tests.test_session_records tests.test_backup
```
