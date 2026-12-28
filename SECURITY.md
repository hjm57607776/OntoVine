# Security and data handling

OntoVine is a research application intended for controlled environments. Use the default demo for synthetic material, a registered project for named access, and a shared HTTPS listener for a trusted team network. Keep the development server off the public internet.

## Choose the access boundary

| Mode | Identity and access |
| --- | --- |
| Demo | Local loopback, no login. Command-line roles and progress profiles simulate access. Anyone with access to the service can use the configured role |
| [Single-user project](docs/projects.md) | One named local account on loopback. HTTP Basic credentials accompany each request. Stop and restart the service to change accounts or refresh a changed grant |
| [Shared project](docs/multiuser.md) | Separate browser sessions for concurrent users. Local accounts work by default. Non-loopback access requires an explicit IPv4 bind address, public hostname, TLS certificate and private key |
| [Organization login](docs/identity.md) | `--shared --sso` accepts organizational and local logins. `--shared --sso-only` requires OpenID Connect on that listener. The administrator still maps identities and grants project roles locally |

The server checks the Host header on every request. Authenticated API POST requests also require the expected Origin and a current request token. Shared browser login uses an HttpOnly cookie. HTTPS adds the Secure attribute and a `__Host-` cookie name. Browsers send host cookies across ports, so avoid running untrusted services on the same hostname. Restrict network access with host and firewall rules. Do not forward a plaintext loopback listener to other computers.

In shared mode, sign out before leaving a shared device. Signing out of OntoVine does not end the identity provider's session. For urgent access changes, revoke the project grant or remove the identity binding locally. Grant changes invalidate previous sessions. A role or account change in an external directory may take time to reach the application.

The [Python SDK and MCP server](docs/sdk.md) use Basic authentication over local HTTP. Verify the process listening on the intended port before supplying a password. Only authorize trusted clients to receive project data. The local client cannot authenticate against an SSO-only listener.

## Protect the host and project data

- Restrict access to project directories, the account registry, private keys, logs and backups using operating system permissions. Anyone who can read or rewrite these files, run the administrative CLI or start a different listener can bypass application controls. The project audit trail helps reconstruct events but provides no tamper-proof guarantee.
- A standalone demo has a single local identity. Project [chat history](docs/chat-history.md), file excerpts and suggestions are account-scoped. Submitting a suggestion releases the selected words and topic to team review. [Removing an attachment](docs/chat-files.md) invalidates dependent answers upon recheck. Archived messages, earlier backups and data sent to a model may still contain those words.
- Treat source files, SQLite databases, conversation history, tool inputs and outputs as potentially sensitive. Apply the team's access and retention policies to all copies. Git ignore rules only control which files are tracked.
- [Project backups](docs/backup.md) contain conversation records and application audit history. They are neither encrypted nor signed. Restore only trusted archives, review destination identities and grant access again. Host account verifiers, authorization grants and OIDC bindings stay outside project archives.
- Verify the configured [model destination](docs/models.md) before enabling it. Model keys are held in process memory, scoped to the active login in a shared project. Use the connection controls for keys. Never paste credentials into conversations or project documents. Send only authorized questions, excerpts, prior claims and ontology definitions. Withdrawal can prevent affected work from being committed but cannot recall already transmitted data.
- Keep secrets, identity tokens, callback codes, private keys and credentials out of repositories, screenshots, public issues and logs. Revoke and replace exposed credentials promptly.
- Set `TEAM_HINDSIGHT_PYTHON` only to a trusted interpreter and `TEAM_COOKBOOK_UTILS` only to a verified upstream file.

## Report a security concern

Contact the project maintainers privately about credential exposure, authorization failures or access to internal material. Include the version, affected mode, impact and reproduction steps using synthetic inputs. Do not publish original transcripts, databases, credentials or identity tokens.
