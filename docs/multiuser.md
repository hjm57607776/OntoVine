# Share a project with a team

Start one service with `--shared` to let multiple users work in the same project at once. Each user signs in through the browser. Local accounts work independently of any external platform. [Organization sign-in](identity.md) is optional.

## Try two users on one computer

Run these commands from the repository root. Skip any accounts or projects you have already created. For a custom storage directory, pass the same `--home` to the administrative commands and the server. See [projects and roles](projects.md).

```powershell
python -B -X utf8 -m tools.projects create flow
python -B -X utf8 -m tools.projects add-user lin
python -B -X utf8 -m tools.projects add-user lu
python -B -X utf8 -m tools.projects grant flow lin member
python -B -X utf8 -m tools.projects grant flow lu member
python -B -X utf8 server.py --project flow --shared --port 18762
```

1. Open `http://127.0.0.1:18762` and sign in as `lin`. Use a separate browser profile or private window for `lu`. Ordinary tabs in one profile share a login for the same project and port. Reload old tabs after switching users.
2. As `lin`, open **Knowledge cards** from the chat sidebar and save a test knowledge card. As `lu`, refresh the pending list and review it. If both users approve the same version concurrently, one submission succeeds and the other user must reload the current version. Refresh a page to see changes from another user.
3. Sign out of one window. The other user can continue. An administrator can inspect the sign-ins, reviews and sign-out with `python -B -X utf8 -m tools.projects audit flow --limit 30`.
4. To stop the whole service, press `Ctrl+C` in the server terminal. Allow pending operations to finish and the project lock to release before starting an [offline backup](backup.md). A user signing out or becoming idle leaves the shared service running.

## Connect from other computers over HTTPS

The default listener is local. To share on a trusted network, specify an IPv4 interface address, the hostname that clients will use, a TLS certificate chain and its private key. Replace all example values with those for your server. Use a certificate that matches the hostname and that clients trust. Supply `--public-host` without a scheme, port or path.

```powershell
python -B -X utf8 server.py --project flow --shared --no-browser `
  --bind 192.0.2.17 --public-host knowledge.example.org --port 18762 `
  --tls-cert C:\certs\fullchain.pem --tls-key C:\certs\private.pem
```

In this example, users enter `https://knowledge.example.org:18762`. Requests addressed to an alias or the bare IP will fail the Host check. Authenticated browser writes require a matching Origin and session token. The server ignores forwarded identity headers. An occupied port causes startup to fail in shared mode, so the advertised address and sign-in callback stay consistent.

This service is intended for controlled team trials. Restrict network access with host and firewall rules. Protect the private key, storage and backups with OS permissions. Keep the development server off the public internet. Browsers send host cookies across ports. OntoVine names its cookies by project and port, but unrelated services on the same hostname can still receive them. Use a trusted hostname and avoid untrusted services on it.

## What users share

| Scope | Data and behavior |
| --- | --- |
| Project | Cards, source files, team memory and calculations subject to role and source access. Model usage totals cover the project within the server process |
| Account | [Conversations and alerts](chat-history.md), [chat files](chat-files.md), personal suggestions, project role, saved review progress and access to the user's own [calculation-related chat history](history.md). Another user's transcript does not appear in this list |
| Browser session | A random session ID, request token, model connection, active chat context and maintenance worker. Disconnecting the model or signing out affects that session |
| Administrator | Local commands to manage accounts and grants, inspect audit records and back up the stopped project |

The browser receives an HttpOnly cookie with `SameSite=Lax`. HTTPS also sets `Secure` and uses the `__Host-` prefix. Sessions have a fixed lifetime of eight hours by default. Use `--session-ttl 3600` for one hour. The permitted range is 1 to 86,400 seconds.

The service checks grants on each request. A role change, revocation or password reset invalidates affected sessions. Removing an organization binding invalidates sessions established through that binding. Background work checks its connection and authorization, and the service periodically retires expired sessions. Committed writes remain, and the service cannot recall model requests already sent.

## Login options and clients

- Use `--sso` to offer both local passwords and [OpenID Connect](identity.md). Use `--sso-only` to require organization sign-in on this listener. The ID token's expiry also limits that session.
- The [Python SDK and MCP server](sdk.md) support local HTTP loopback services that permit password login. They use Basic credentials with `GET /api/identity` and send the returned token with subsequent POST requests. Basic clients using the same account share one API session, separate from browser logins. Requests mixing a browser session and Basic credentials are rejected.
- For one dedicated account on one computer, stop the shared service and start `server.py --project flow --user lin` with the same Python environment.

## Verify

Run `python -B -X utf8 -m unittest tests.test_multiuser tests.test_project_access`. These tests use disposable databases and loopback ports to check concurrent approvals, identity changes, logout, session expiry, worker shutdown, project locks and cookie selection across ports. With the optional sign-in dependencies installed, run `python -B -X utf8 -m unittest tests.test_oidc` to exercise HTTPS and the signed login callback with temporary certificates.
