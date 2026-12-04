# Removed AI Search Endpoints

Sage does not call AI models (LLMs) during search, to avoid paying for an AI call on
every request. The calling agent (Claude Code, OpenCode, etc.) does the reasoning; the engine only
retrieves.

To do that, the **endpoints** for the two AI-powered search types were removed. **The logic behind
them was not removed**, so they can be brought back later if needed.

## What was removed

All endpoints lived in `backend/airweave/api/v1/endpoints/search.py`.

| Endpoint | What it did |
|----------|-------------|
| `POST /collections/{readable_id}/search/classic` | An AI model plans the search, then it runs |
| `POST /collections/{readable_id}/search/agentic` | An AI agent runs several searches in a row and picks results |
| `POST /collections/{readable_id}/search/agentic/stream` | Same as agentic, streaming progress as it goes |
| `POST /admin/collections/{readable_id}/search/classic/as-user` | Admin: classic search as a given user |
| `POST /admin/collections/{readable_id}/search/agentic/as-user` | Admin: agentic search as a given user |
| `POST /admin/collections/{readable_id}/search/agentic/stream` | Admin: streaming agentic search |

Clients were updated to stop calling them:

- UI (`frontend/src/search/`): only the instant search type is offered.
- MCP server (`mcp/`): the search tool always uses instant search; its `tier` option was removed.

The smoke tests for these endpoints were removed or changed to expect `404`, and
`backend/tests/unit/search/test_ai_search_endpoints_removed.py` fails if they come back.

## What is still there

- `POST /collections/{readable_id}/search/instant`: the search Sage uses (no AI).
- Classic search logic: `backend/airweave/domains/search/classic/`
- Agentic search logic: `backend/airweave/domains/search/agentic/`
- Their services are still built and wired in `backend/airweave/core/container/` (`classic_search`,
  `agentic_search`), along with the AI model setup they use.

## How to restore them

The endpoint code is in git history. The last version of `dev` that still had them is commit
`ce329045`:

```bash
git show ce329045:backend/airweave/api/v1/endpoints/search.py
```

Copy the endpoint functions you need back into `search.py`. The services they call are still in the
container, so no other wiring is needed.
