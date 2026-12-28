# Read a project from Python or MCP

The [Python client](../sdk/python/ontovine/client.py) and optional [MCP server](../sdk/python/ontovine/mcp_server.py) read existing OntoVine projects over local HTTP. They install independently and require no database access or external knowledge platform. See the [platform integration proposal](platform-integration.md) for future connections.

## Start a local project service

Ask the local administrator to [create a project and grant a role](projects.md). From the repository root, start the backend with its own Python environment. This example assumes a project named `lab` and an account named `reader`.

```shell
python -B -X utf8 server.py --project lab --user reader --port 18762 --no-browser
```

Alternatively, connect to a [shared service](multiuser.md) running on local HTTP loopback with password authentication enabled. The client supports `--shared` and `--shared --sso` under these conditions. A remote TLS listener, `--sso-only` or an anonymous demo cannot serve this client.

Use the port printed by the server. **Verify that the intended process owns the port before providing credentials.** HTTP Basic over loopback cannot prove the identity of the process. The client connects to `127.0.0.1` only and does not use proxies or follow redirects. It checks the project, account and role through `GET /api/identity` before each query, then sends the session token and credentials with the request.

## Use Python

Install the client in your application environment from the repository root. The base package requires Python 3.10 or later and the standard library at runtime. Building it requires setuptools.

```shell
python -m pip install ./sdk/python
```

```python
from getpass import getpass
from ontovine import Client, OntoVineError

try:
    client = Client(port=18762, project="lab", user="reader", password=getpass("Project password: "))
    result = client.ask("How is the inlet velocity defined?", limit=6)
    print(result["status"], result["answer"])
    for citation in result["citations"]:
        print(citation)
except OntoVineError as error:
    print(error)
```

With a valid client and a `member` grant, follow an [approved calculation](calculations.md) to the original lines that define the velocity.

```python
page = client.calculations(limit=20)
for summary in page["records"]:
    if summary["kind"] == "run":
        run = client.calculation(summary["id"])
        speed = next((node for node in run["nodes"] if node["key"] == "speed"), None)
        if not speed or not speed["refs"]:
            continue
        ref = speed["refs"][0]
        excerpt = client.excerpt(ref["code"], ref["version"], ref["first"], ref["last"])
        print(speed["formula"], excerpt["lines"])
        break
```

| Python method and MCP tool | Result | Access and limits |
| --- | --- | --- |
| `ask(question, limit=6)` | Approved team memory, citations and answer status. Disables online selection, interpretation and feedback tracking | `member` and `newcomer`. Limit 1–20 |
| `calculations(limit=20)` | Approved, available runs, comparisons and saved numerical answers, newest first | `member`. Limit 1–100 |
| `calculation(record_id)` | Current result, dependencies and supporting sources. Rejects unapproved, paused or stale records | `member` |
| `excerpt(code, version, first, last)` | Lines from the specified source version and its SHA-256 digest | Subject to source and role permissions. One-based, inclusive, up to 100 consecutive lines |

A citation from `ask` can refer to a team discussion. Only registered file IDs work with `excerpt`. The local Python process reads the authorized source and selects the requested lines before returning the excerpt to the MCP host. The client exposes no methods to publish, approve, correct, upload files or configure a model. Read operations may still generate audit entries.

## Connect a trusted MCP host

Install the optional package extra. The server uses FastMCP from `mcp==1.30.0` over standard input and output. It opens no additional network port.

```shell
python -m pip install "./sdk/python[mcp]"
```

Have the host or a trusted credential manager supply the following variables to the MCP subprocess. Python callers can use `Client.from_env()` with the same variables.

| Variable | Value |
| --- | --- |
| `ONTOVINE_PORT` | Actual port of the trusted local service, for example `18762` |
| `ONTOVINE_PROJECT` | Fixed project ID, for example `lab` |
| `ONTOVINE_USER` | Authorized account, for example `reader` |
| `ONTOVINE_PASSWORD` | Password supplied by the credential manager |

Set the host's stdio command to `ontovine-mcp` from the installation environment. Alternatively, invoke that environment's Python interpreter with arguments `["-m", "ontovine.mcp_server"]`. The project, port and login are fixed by the trusted host. Keep credentials out of prompts, command-line arguments, code and shared configuration. Tool output may contain internal data. Only use a host authorized to receive it.

Clients using the same account on a shared listener share a Basic API session. Browser sessions are separate. If an authorization change interrupts a query, check the current grant and reconnect. A dedicated single-user server needs a restart after a grant change. Recheck saved results before citing them again.

## Verify locally

Run `python -B -X utf8 -m unittest tests.test_sdk` with the backend interpreter. The tests create temporary projects and accounts. With the optional dependencies installed, run `python -B -X utf8 -m tests.sdk_stdio` to test the handshake, all four tools and rejection of an unavailable source version. Append the full path of a separate MCP-enabled Python interpreter if needed.
