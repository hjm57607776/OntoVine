# Ask questions about private files

Open the chat page at `/` as a [project member](projects.md). Use the paperclip to add a file, or choose a previously uploaded file from your file list. Select up to five files for a question. Start with a distinctive phrase, a measured variable or a sample ID. Open a citation to check the extracted text against the original document.

The server extracts and searches text locally. File questions use the selected attachments as evidence. An upload does not grant the team access, register a project source or turn its contents into reviewed knowledge. You can search without a model connection. If you enable model interpretation for a question, relevant excerpts, the question and a proposed answer may reach the configured [model service](models.md). Only upload material you are permitted to retain and process.

## What a location means

| Input | Citation | Extraction details |
| --- | --- | --- |
| PDF | Page number, starting at 1 | Extractable text in page order. Printed page labels may differ. No OCR. Image-only pages may have no excerpts |
| Word `.docx` | Body paragraph number or table and row numbers | Top-level paragraphs and tables in the document body. Headers, footers, comments, drawing layout and pagination are outside the supported scope |
| Excel `.xlsx` | Worksheet name and row number | Visible sheets and rows. Column letters identify cells. The parser skips explicitly hidden columns. Values use stored forms, so dates may appear as numbers. Formulas appear as text or a placeholder. No recalculation or link resolution |
| CSV | Physical line or inclusive line range | UTF-8 with an optional BOM, comma-separated fields and double-quoted values. A quoted field can span lines |
| Plain text `.txt` and Markdown `.md` | Physical line number | UTF-8 with an optional BOM. Markdown stays plain text |

The parser omits blank records. Long records split into excerpts of at most 640 characters. Character ranges refer to the extracted, trimmed record. A document's reading order, formatting, hidden content and layout may differ from its text representation. Review the preview before using it, especially for multi-column PDFs or workbooks. Export unsupported formats or image scans to a supported text format first.

Search uses local Chinese character pairs, Latin and numeric terms and exact phrase matches. A table header match can bring nearby rows into the result. Summary questions can include the first passage of a file. Chat considers up to eight excerpts, so a summary can miss important material. Narrow the selection or ask about a specific section to check it.

## Ownership, persistence and withdrawal

- Files belong to the account in the current project. A new login for the same account can reopen them. Other accounts cannot retrieve them by guessing or copying a file ID. Demo users share one local identity. Use a [shared project](multiuser.md) for separate accounts.
- The attachment database, `materials.chatfiles.sqlite3` beside the library, stores file metadata, a SHA-256 digest of the uploaded bytes, and extracted excerpts. The original binary is discarded after parsing. Keep your own originals. Excerpt references also bind the upload ID, name, digest, position, location and text.
- Deselect a file to omit it from a question. Remove it from the file list to withdraw it across logins. Removal deletes its stored excerpts and invalidates earlier references. Affected chat answers are hidden on recheck and excluded from resumed context. Uploading the same bytes again creates a new ID.
- Withdrawal cannot recall data already sent to a model or displayed to a reader. It does not erase archived chat events, old [backups](backup.md) or separately shared material. Protect the storage, accounts and backups under the project's [data handling policy](../SECURITY.md). Check account ownership before restoring access to a backup.

## Limits and local setup

Install `requirements.txt` in the environment that runs the server. PDF uses `pypdf`. Office XML uses `defusedxml`. Extraction needs no desktop office suite, external conversion service or chat credentials.

| Resource | Limit |
| --- | --- |
| One upload | 8 MiB before Base64 encoding, 12 MiB HTTP request body |
| Per account and project | 50 files, 64 MiB total original sizes |
| Extracted text | 1,200,000 characters and 20,000 excerpts per file |
| PDF | 300 pages |
| Office archive | 2,048 entries, 32 MiB total expanded size, 16 MiB per parsed XML part |
| Excel | 100 sheets |
| Parsing | Two concurrent uploads per server process. PDF and Office parsing run in a child process with a 15-second timeout |

Encrypted PDFs, unsupported Office packages, common credential patterns and unreadable input can be rejected. Credential detection is best effort. Remove secrets and sensitive hidden content before uploading. If a document fails to parse, split it or export only the relevant passages.

## HTTP operations

All operations use POST with the member's [login and request token](multiuser.md). An attachment ID is an opaque string. Do not send an owner or project override.

| Endpoint | JSON body | Result |
| --- | --- | --- |
| `/api/chat/files/upload` | `name` and `content`, with standard Base64 only | `file` with `id`, `name`, `size`, `sha256`, `created` and excerpt `count` |
| `/api/chat/files/list` | `{}` | `files`, newest first |
| `/api/chat/files/preview` | `id` and optional zero-based `offset` and `limit`, or `id` and citation `ref` | `file`, `excerpts`, `offset` and `total`. The page size defaults to 6 and is capped at 20 |
| `/api/chat/files/search` | `ids` array and `question` | Ranked `excerpts` with `id`, `ref`, `location`, `text` and file digest |
| `/api/chat/ask` | `message`, selected `attachments` ID array and optional `session` and `use_model` | A chat answer with citations where evidence is available |
| `/api/chat/files/remove` | `id` | `{"ok":true}` on withdrawal |

Run `python -B -X utf8 -m unittest tests.test_chat_files -v` from the repository root. Tests use temporary databases, generated documents and local model-free chat.
