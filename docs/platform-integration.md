# Proposed integration with an external knowledge platform

**Status** — OntoVine runs independently. The external knowledge connector and cross-library search described here are proposed work. The current service supports [local project accounts](projects.md), [shared access over HTTPS](multiuser.md), optional [OpenID Connect](identity.md) and a [read-only SDK and MCP server](sdk.md) for trusted local clients.

An organization login authenticates an OntoVine user. Access to a separate platform's libraries still requires that platform's own authorization decision. See [security and data handling](../SECURITY.md).

## Start with read-only evidence checks

The external platform would control access to its sources and versions. OntoVine would maintain reviewed claims, ontology definitions, corrections and answer provenance. An optional adapter running on a trusted host would pass only excerpts authorized for the current request. Platform credentials would stay on that host. The core application would need neither a platform client library nor a connection to its database.

The initial adapter could support two operations.

| Operation | Inputs | Response and checks |
| --- | --- | --- |
| Find candidate passages | Trusted identity context, selected libraries, question and result budget | Request ID, actual search scope, completion status per library and candidate excerpts. Match the ID and scope across pages. Treat discovery results as leads until verified |
| Verify a citation | Current identity, library, document, passage, expected version and digest | Recheck access and validate the source text, location, version and digest. Use historical versions only to inspect past answers |

Candidate passages should remain in a temporary verification step. Keep them separate from the approved claims passed to [retrieval](../team_memory/memory_recall.py). An existing [team conversation grant](../team_memory/memory_hub.py) cannot authorize publication of external material. Check permission separately for retention, model processing, draft creation and approval. Leave platform writes outside this first stage.

## Preserve scope throughout a query

1. Ask the platform which sources the user may read in each selected library. Filter, rank and expand links within each library. When combining results, preserve the provenance and conditions at each step. Identical names alone cannot establish identity.
2. Check that the path is complete before selecting evidence. Track missing intermediate conditions and citations. Distinguish a truncated search, an unavailable library and a completed search with no evidence.
3. Follow the snapshot checks used by [MemoryHub](../team_memory/memory_hub.py). Recheck access and versions before sending material to a model, delivering an answer or reopening a citation. Discard affected results after a version or permission change. If the platform is unavailable, leave authorization unresolved.
4. Reuse vectors only when the model version, encoding settings, passage version and digest match. Score only currently visible passages. A cache hit must never grant access.

## Acceptance checks before connecting a live platform

Use synthetic documents and a local test provider.

- Install OntoVine without the adapter and run the [isolated demo](../tests/test_project.py) and existing regression suite.
- Give two libraries objects with the same name. Revoke access to one library. Check ordinary retrieval, graph expansion, follow-up searches, warm caches and historical citations for leaks.
- Replace the intermediate evidence during a three-step Chinese query. Reject the old path and require complete conditions and citations before using a replacement.
- Simulate a change of scope between pages, conflicting copies of the same passage and a timeout in one library. Identify incomplete searches while preserving independent access to the local project.
- Compare encoding counts and latency for cold starts, repeat queries and single-passage updates. Limit operational telemetry to request IDs, counts, stage timings and failure categories. Exclude source text and credentials.
