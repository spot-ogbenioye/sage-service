---
paths:
  - "**/mcp/**"
---

# Sage MCP Server Architecture

## Overview

The MCP server (`mcp/`) lets AI agents (Claude Code, OpenCode, Cursor and others) search the
Sage through the Model Context Protocol (MCP). It makes no AI model calls: every search
goes to the backend's instant search (`POST /collections/{readable_id}/search/instant`), and the
agent does the reasoning. Authentication is by API key only.

## Deployment Modes

### 1. Local Mode (stdio)
- **Entry Point**: `src/index.ts`
- **Target**: an agent starts the server itself as a subprocess
- **Config**: `AIRWEAVE_API_KEY`, `AIRWEAVE_COLLECTION`, `AIRWEAVE_BASE_URL` env vars (all required)
- **Logging**: always to stderr; stdout carries the MCP protocol

### 2. HTTP Mode (Streamable HTTP, MCP 2025-03-26)
- **Entry Point**: `src/index-http.ts`
- **Target**: a shared server agents connect to over the network
- **Architecture**: fully stateless; a fresh McpServer + transport is created per request
- **Auth**: per request, `X-API-Key: <key>` or `Authorization: Bearer <key>`; no key → 401
- **Collection**: `X-Collection-Readable-ID` header, falling back to `AIRWEAVE_COLLECTION`. If neither
  is set, the response lists the caller's collections instead of searching.
- **Endpoints**: `POST /mcp`, `DELETE /mcp` (no-op), `GET /health`, `GET /metrics`, `GET /`

## Architecture Components

### Core Server (`src/server.ts`)
- `createMcpServer(config)` returns an isolated server named `sage`
- Registers the `search` and `get-config` tools
- `validateEnvironment()` requires the API key, collection and base URL (stdio mode)

### API Client (`src/api/airweave-client.ts`)
- Instant search via direct HTTP; collection listing via `@airweave/sdk`
- Sends `X-Client-Name: sage-mcp`

### Tools (`src/tools/`)
- **`search`**: `query` (required), `retrieval_strategy` (hybrid | semantic | keyword), `limit`
  (default 10, max 100), `offset`, `filter`. The description tells agents what the collection holds
  and when to use keyword search.
- **`get-config`**: shows the collection and backend the server uses

### Result Formatting (`src/utils/error-handling.ts`)
- `formatSearchResponse(response, collection)`: one block per result with its id
  (`original_entity_id`), type, source, location, created/updated dates, link, score and text.
  When the backend returns `suggestions` (an ID or word that matched nothing), a **Did you mean**
  section comes first

### Metrics (`src/metrics/prometheus.ts`)
- HTTP request duration and count (labelled with `auth_type`), search duration and count

## Configuration

| Variable | Description |
|----------|-------------|
| `AIRWEAVE_BASE_URL` | Sage backend URL. Required, with no default, so keys and queries never go anywhere else |
| `AIRWEAVE_API_KEY` | API key (stdio mode) |
| `AIRWEAVE_COLLECTION` | Collection readable ID (required in stdio mode, fallback in HTTP mode) |
| `PORT` | HTTP mode port (default 8080) |

## Testing

### Test Files
- `tests/mcp-server.test.ts`: tools, parameters, result formatting, client headers
- `tests/http-transport.test.ts`: stateless HTTP transport, API key parsing, collection headers
- `tests/collection-guidance.test.ts`: response when no collection is given
- `tests/metrics/prometheus.test.ts`: metrics endpoint and labels

### Test Commands
- `npm test`: run everything
- `npm run test:mcp`: core MCP tests only
- `npm run test:http`: HTTP transport tests only
- `npx tsc --noEmit`: type check

### Test Patterns
- External calls are mocked (`vi.mock`, mocked `fetch`)
- HTTP tests replicate the Express app with `supertest`

## Development Guidelines
- TypeScript with strict typing; async/await for all I/O
- No sessions: every request is independent
- No AI model calls and no analytics: the server only forwards searches to the backend
