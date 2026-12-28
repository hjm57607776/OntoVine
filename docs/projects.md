# Projects and local accounts

Use a project when you need separate source files, a review history and named users. Each project starts empty. It opens the team workspace without importing sample cards, topics or source files. OntoVine can run with its own accounts and storage, independent of any external platform.

## Create a project

Run the following from the repository root in a Python 3.13 environment with the [base dependencies](../requirements.txt) installed.

```shell
python -B -X utf8 -m tools.projects create flow
python -B -X utf8 -m tools.projects add-user lin
python -B -X utf8 -m tools.projects grant flow lin member
```

Use 1 to 48 lowercase ASCII letters, digits, underscores or hyphens for account and project IDs. Start with a letter or digit. The CLI rejects reserved Windows filenames. Enter the password twice at the hidden terminal prompts. Passwords must contain 12 to 256 characters. Keep them out of URLs, command lines and logs.

Choose **one** way to start `flow`. The server holds an exclusive lock on the project for its lifetime. Other projects can run on different ports.

| Use case | Command |
| --- | --- |
| One local user, browser HTTP Basic login as `lin` | `python -B -X utf8 server.py --project flow --user lin` |
| Concurrent users with independent browser sessions | `python -B -X utf8 server.py --project flow --shared` |
| Local demonstration with sample data and no account login | `python -B -X utf8 server.py` |

Open the address printed by the server. Full members start in [chat](chat-evidence.md). The sidebar opens cards at `/library`, the memory workbench at `/memory`, and the calculation desk at `/calculations`. By default it listens on `127.0.0.1`. Use `--no-browser` to suppress automatic browser launch, or `--port 0` for an available port. A registered single sign-on callback needs a fixed address. See [shared access and HTTPS](multiuser.md) and [OpenID Connect](identity.md).

In single-user mode, the server accepts only the named account. The browser sends Basic credentials with every request. To change users, stop the service, close the private window or use a separate browser profile, and restart with the next account. In shared mode each user signs in separately. To try the project, import a source file approved for retention or authorize a discussion for review. Check what may leave the server before enabling a [model connection](models.md).

## Manage access

A project grant sets the role. Project services reject `--role` and `--profile`. New projects have an empty source manifest, and uploads to the source catalog are visible only to members. [Chat files](chat-files.md), personal suggestions and [history](chat-history.md) are scoped to the owning account.

| Role | Access |
| --- | --- |
| `member` | Project sources, cards, approved and pending memory, calculations, reviews, corrections and model settings |
| `newcomer` | Approved team memory, feedback and permitted sources. Cannot approve memory, manage calculations or configure models |
| `visitor` | Only sources marked public in the manifest. No team memory or member uploads |

The commands below are independent administrative examples. Running `revoke` removes access until an administrator grants it again.

```shell
python -B -X utf8 -m tools.projects grant flow lin newcomer
python -B -X utf8 -m tools.projects revoke flow lin
python -B -X utf8 -m tools.projects reset-password lin
python -B -X utf8 -m tools.projects audit flow --limit 30
```

Changing a grant invalidates earlier sessions for that user and project. Regranting the same role cannot revive them. A password reset invalidates the account's sessions in all projects under the same home. Shared users sign in again. A single-user service must restart with a current grant. Authorization checks also run during model work. Revocation cannot recall a delivered answer, unsend a request or undo a committed change.

## Read the audit trail

The `administration` list contains project-specific administrative actions. The `actions` list covers selected application operations, including writes, reviews and questions. Shared mode also records sign-in and explicit sign-out. Each entry contains a UTC timestamp, operation ID, actor, role, action, outcome and, where available, a review decision. The target field stores a SHA-256 digest of the UTF-8 identifier when supplied.

For a given `operation`, look for `started` followed by `ok` or `failed`. An isolated `started` entry requires checking the business record. The audit trail and the business operation use separate databases.

## Storage and recovery

The default home is `local/ontovine/` under the repository. To choose a different directory, give every administrative command and server the same `--home`. For example, use `python -m tools.projects --home "D:\TeamData" create flow` and `python server.py --home "D:\TeamData" --project flow --shared`.

| Path relative to the home | Contents |
| --- | --- |
| `access.sqlite3` | Accounts, salted password verifiers, grants, optional OIDC bindings and administration logs |
| `projects/flow/project.json` | Project ID and format version |
| `projects/flow/data/` | Project databases, session records and application audit trail |
| `projects/flow/originals/` and `projects/flow/source_manifest.json` | Source files and registration data |
| `locks/flow.lock` | OS lock used by the server and offline tools. The file may remain after the lock is released |

Restrict filesystem access to trusted administrators. Anyone who can edit these files or run management commands can bypass the browser controls. See [security and data handling](../SECURITY.md).

Stop the service before [backing up or restoring](backup.md). A restore requires an unused project ID and directory in the target home. It registers the original project ID without importing account credentials or grants. Review the destination accounts before granting access.

Run `python -B -X utf8 -m unittest tests.test_project_access tests.test_multiuser` to check permissions and session isolation with disposable projects.
