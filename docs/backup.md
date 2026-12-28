# Back up and restore a project

Use these tools for [registered projects](projects.md), including [shared projects](multiuser.md). Stop the entire service for the project and suspend manual file changes. In shared mode the administrator must stop the process with `Ctrl+C`. Signing out of one browser leaves the server running. Backup and restore hold the project lock. Other projects may stay online.

## Create and verify an archive

Open PowerShell in the repository root. This example uses an existing project named `flow` in the default OntoVine home. It places the archive and recovery directory in the current user's home. Choose locations with restricted access and enough free space.

```powershell
$archive = Join-Path $HOME 'flow-drill.zip'
$recovery = Join-Path $HOME 'OntoVine-drill'
python -B -X utf8 -m tools.backup create flow "$archive"
python -B -X utf8 -m tools.backup verify "$archive"
```

If the source uses a custom home, supply `--home` before `create`. The destination ZIP must be outside the projects directory. Its parent directory must exist and support hard links, as on local NTFS. Use a new filename for each backup. Allow extra space for temporary databases and a verification copy. The archive limit is 50,000 entries and 8 GiB of uncompressed data.

The tool uses SQLite's backup interface to copy committed data. It includes the project marker, source manifest, original files and project databases. The `backup.json` index records the project ID, UTC creation time and per-file SHA-256 digests. Before publishing the final filename, the tool extracts a temporary copy and checks the manifest, digests, SQLite integrity, registered sources and calculation references. If checks fail, preserve the files and investigate the cause before retrying.

**The ZIP contains sensitive project data and has no encryption or digital signature.** Checksums detect corruption but cannot establish who created the archive. Restore only trusted backups. Keep the matching OntoVine source version and runtime configuration separately.

| Included | Kept outside the project archive |
| --- | --- |
| Project data, source files, conversation records, application audit trail, approvals and corrections | Host account verifiers, grants, identity bindings, administration logs, model weights and configured credentials |

## Rehearse recovery in another home

Restore uses the original project ID. The destination must have neither a registered project with that ID nor an existing directory for it. Do not pre-create `flow`. The command verifies the archive before installation and leaves the source project in place.

```powershell
python -B -X utf8 -m tools.backup --home "$recovery" restore flow "$archive"
python -B -X utf8 -m tools.projects --home "$recovery" audit flow --limit 20
python -B -X utf8 -m tools.projects --home "$recovery" add-user checker
python -B -X utf8 -m tools.projects --home "$recovery" grant flow checker member
python -B -X utf8 server.py --home "$recovery" --project flow --user checker --memory --port 0
```

1. Compare the project name, file count, database count and original file count reported by `create`, `verify` and `restore`.
2. Check reviewer IDs and timestamps in the application audit trail. The destination administration log should record a restore. The old grants must not provide access.
3. Sign in as the newly authorized reviewer. Compare the version, line numbers and digest of a source with the original project. Confirm that approved results and paused citation records retained their status.
4. On the recovery copy only, review and release one hold. Verify that any other active reasons for suspension still apply. Keep the source project until its owner accepts the result.

Before reopening shared access, confirm who should control each destination account. Historical records can refer to the original local account IDs. Grant access deliberately and review [organization identity bindings](identity.md).

Run `python -B -X utf8 -m unittest tests.test_backup` for automated drills covering service locks, committed and uncommitted WAL data, damaged files, access after recovery and citations with active holds.

## Default demo data

A service started without `--project` uses separate storage. For that mode, stop the service and keep the entire `data/` directory, the source root, matching manifests, prompts and code together. The default source root is `examples/` unless `TEAM_MEMORY_PROJECT` overrides it. Project mode does not migrate an existing demo library automatically.
