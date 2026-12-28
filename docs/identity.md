# Organization sign-in with OpenID Connect

The [shared project service](multiuser.md) can use an OpenID Connect (OIDC) identity provider. OntoVine also runs independently with local accounts. The demo and local password modes do not require the OIDC dependencies.

The provider verifies identity. An OntoVine administrator links each verified issuer and subject pair (`iss`, `sub`) to one local account and assigns project roles. A matching email address, display name, token role or browser-supplied username does not grant access.

## Configure the provider

1. Register a web application with the organization's provider. Enable the authorization code flow with PKCE S256, the `openid` scope and a GET callback. The provider must issue RS256 ID tokens with a `kid`, a single application audience and integer timestamps. OntoVine supports `client_secret_basic` or a public client without a secret.
2. Register the exact callback URL, including the service's fixed hostname, port and `/auth/oidc/callback`. For a local test use `http://127.0.0.1:18762/auth/oidc/callback` if the provider permits loopback callbacks. For other computers use the [HTTPS listener](multiuser.md), for example `https://knowledge.example.org:18762/auth/oidc/callback`. The issuer, discovery, authorization, token and public key endpoints all require HTTPS.
3. Install the optional dependencies in the server's Python environment. Replace the issuer and client ID below with the registered values.

```powershell
python -m pip install -r requirements-sso.txt
$env:ONTOVINE_OIDC_ISSUER = 'https://login.example.org/realms/research'
$env:ONTOVINE_OIDC_CLIENT_ID = 'ontovine'
```

Have a trusted service manager inject `ONTOVINE_OIDC_CLIENT_SECRET` for a confidential client. Leave it unset for a public client. To trust an internal certificate authority, point `ONTOVINE_OIDC_CA_FILE` at the PEM CA bundle for the identity service.

Keep secrets, authorization codes and identity tokens out of source files, screenshots and logs. Configure a trusted provider. The server connects directly to the discovery, token and public key endpoints without using environment proxies or following redirects.

## Link an account and start the service

First [create the project and grant a role](projects.md) to a local account. The example uses project `flow` and account `lin`. Obtain the application's exact subject identifier from the identity administrator. Replace the fictional `employee-187` below. Do not infer it from an email address.

```powershell
python -B -X utf8 -m tools.identity link employee-187 lin
python -B -X utf8 -m tools.identity list
python -B -X utf8 server.py --project flow --shared --memory --port 18762 --sso
```

Open the service address and select organization sign-in. The browser redirects to the provider and returns to the project after authentication. Choose the login policy for this listener.

| Flag | Accepted authentication |
| --- | --- |
| `--shared` | Local accounts |
| `--shared --sso` | Local accounts and organization sign-in |
| `--shared --sso-only` | Organization sign-in only. Local password clients, including the current SDK and MCP server, cannot use this listener |

Enforcing organization sign-in also requires restricting who may launch a separate service or run administrative commands on the host.

An account can have one subject per issuer, and each subject can map to only one account for that issuer. Bindings apply across projects under the same OntoVine home. If using a custom directory, specify the same `--home` for the CLI and server. The host registry `access.sqlite3` records bindings and administrative actions. [Project backups](backup.md) exclude them. Review the destination accounts, grants and bindings before allowing access to a restored project.

## Revoke access or end a session

To remove the binding for this issuer, run the following in the configured environment.

```powershell
python -B -X utf8 -m tools.identity unlink employee-187
```

The next authorization check invalidates sessions associated with the previous binding. Linking the same subject again cannot restore those sessions. Unlinking preserves the local account and password. To remove access to just one project, run `python -m tools.projects revoke flow lin`.

- The authorization request expires after five minutes. The callback needs the same browser's temporary cookie, matching state and an unused code. Restart from the project sign-in page after a failure.
- Before looking up the local binding, OntoVine checks the signature, issuer, application, timestamps and nonce. It does not retain access or refresh tokens.
- The earlier of the project session deadline and ID token expiry ends the session. Signing out of OntoVine leaves the provider session intact. Provider-side account changes do not immediately propagate to OntoVine. For urgent revocation, also remove the local binding or project grant.

## Verify the integration

Run `python -B -X utf8 -m unittest tests.test_oidc -v` from the repository root. Base tests cover administrative mappings and configuration errors. With the optional dependencies, the suite starts temporary HTTPS services and checks discovery, code exchange, browser binding, token validation, replay rejection and unlinking using disposable signing keys. It uses no real organization account.

Protocol references include [OpenID Connect ID token validation](https://openid.net/specs/openid-connect-core-1_0.html#IDTokenValidation), [PKCE S256](https://www.rfc-editor.org/rfc/rfc7636#section-4.2) and the [PyJWT verification API](https://pyjwt.readthedocs.io/en/stable/api.html#jwt.decode).
