# Sage MCP Server

Lets AI agents (Claude Code, OpenCode, Cursor and others) search Sage over MCP.
The server makes no AI model calls. It forwards each search to the Sage backend's
instant search, and the agent does the reasoning.

## Tools

| Tool | What it does |
|------|--------------|
| `search` | Searches the collection (GitHub code, pull requests, Jira tickets). Each result comes back with its id, type, source, dates and link. |
| `get-config` | Shows which collection and backend the server is connected to. |

`search` parameters:

- `query` (required): a question, topic, file name, function name or ticket ID
- `retrieval_strategy`: `hybrid` (default), `semantic` or `keyword` (best for exact IDs like `SPOT-481`)
- `limit`: max results, default 10, max 100
- `offset`: skip results, for paging
- `filter`: optional filter groups, for example `airweave_system_metadata.source_name` equals `github`

## Configuration

| Variable | Required | Description |
|----------|----------|-------------|
| `AIRWEAVE_BASE_URL` | yes | Sage backend, e.g. `http://localhost:8001`. There is no default, so keys and queries never go anywhere else. |
| `AIRWEAVE_API_KEY` | stdio mode | API key for the backend. In HTTP mode each request sends its own key. |
| `AIRWEAVE_COLLECTION` | stdio mode | Collection readable ID. In HTTP mode it is the fallback when no header is sent. |
| `PORT` | no | HTTP mode port, default `8080`. |

## Running

```bash
npm install
npm run build

# stdio (agent starts the server itself)
AIRWEAVE_BASE_URL=http://localhost:8001 AIRWEAVE_API_KEY=<key> AIRWEAVE_COLLECTION=<collection> npm start

# HTTP (shared server agents connect to over the network)
AIRWEAVE_BASE_URL=http://localhost:8001 npm run start:http
```

The HTTP server is stateless and exposes `POST /mcp`, `GET /health` and `GET /metrics` (Prometheus).
Requests authenticate with `X-API-Key: <key>` (or `Authorization: Bearer <key>`) and pick a
collection with `X-Collection-Readable-ID: <collection>`.

## Connecting an agent

Claude Code, HTTP server:

```bash
claude mcp add --transport http sage http://<host>:8080/mcp \
  --header "X-API-Key: <key>" \
  --header "X-Collection-Readable-ID: <collection>"
```

Claude Code, stdio:

```bash
claude mcp add sage \
  -e AIRWEAVE_BASE_URL=http://localhost:8001 \
  -e AIRWEAVE_API_KEY=<key> \
  -e AIRWEAVE_COLLECTION=<collection> \
  -- node /path/to/mcp/build/index.js
```

OpenCode (`opencode.json`):

```json
{
  "mcp": {
    "sage": {
      "type": "remote",
      "url": "http://<host>:8080/mcp",
      "headers": {
        "X-API-Key": "<key>",
        "X-Collection-Readable-ID": "<collection>"
      }
    }
  }
}
```

## Development

```bash
npx tsc --noEmit   # type check
npm test           # run tests
```
