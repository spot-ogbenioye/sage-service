# Local Development

How to run the system on your machine. For how the code is organized, see [ARCHITECTURE.md](ARCHITECTURE.md).

There are two ways to run it:

| | Option 1: Full Docker | Option 2: Dev stack - Hybrid (debugging and hot reload) |
|---|---|---|
| Compose file | [`docker/docker-compose.yml`](../docker/docker-compose.yml), via `./start.sh` | [`docker/docker-compose.dev.yml`](../docker/docker-compose.dev.yml) |
| What runs in Docker | Everything | Infrastructure only (Postgres, Redis, Temporal, Vespa, Svix, Docling) |
| What runs on your machine | Nothing | API server, Temporal worker, frontend, from your IDE or terminal |
| Use it for | Running the whole system, demos, testing connectors | **Day-to-day development**: breakpoints, step debugging, hot reload |

**Option 2 is the recommended setup for local development.** Use Option 1 when you want to run the system as a whole without setting up Python and Node.

### What each option gives you while coding

| | Option 1: Full Docker | Option 2: Dev stack |
|---|---|---|
| Backend API code changes | Hot reload (`backend/` is mounted, uvicorn runs with `--reload`) | Hot reload |
| Worker / sync pipeline code changes | Not reloaded: run `docker restart sage-temporal-worker` | Hot reload (VS Code "Temporal Worker (hot reload)") |
| Breakpoints and step debugging | Not available without extra remote-debug setup | Yes, in VS Code, IntelliJ or PyCharm |
| Frontend changes | Rebuild the image: `./start.sh --build` | Instant reload with `npm run dev` |
| Setup | Docker only | Docker, Python 3.13, Poetry, Node.js |

**Run one option at a time.** Both use the same container names (`sage-db`, `sage-redis`, ...), the same ports and the same data volumes. See [Switching between options](#switching-between-options).

---

## 1. Prerequisites

### Always required

- **Docker** (Docker Desktop, OrbStack, or similar) with Compose v2 (`docker compose`) or `docker-compose`.
- **Docker memory: at least 8 GB.** Vespa, Temporal and the embeddings container are memory-hungry; with less, containers get killed or health checks time out.
- **An embedding provider.** Decide this before you index anything; see [section 4](#4-embeddings-choose-before-indexing-data).
- **An OCR backend.** The Temporal worker refuses to start without one. Either set `MISTRAL_API_KEY` (documents are sent to Mistral), or use the local Docling container (`DOCLING_BASE_URL`). `start.sh` enables Docling automatically when no Mistral key is set. The Docling image is several GB.
- **Free ports:**

  | Port | Service |
  |---|---|
  | 5432 | Postgres |
  | 6379 | Redis |
  | 8001 | Backend API |
  | 8080 | Frontend |
  | 8081, 19071 | Vespa (query API, config server) |
  | 7233 | Temporal |
  | 8088 | Temporal UI |
  | 8071 | Svix |
  | 9878 | Local embeddings (if enabled) |
  | 5001 | Docling OCR (if enabled) |

  Port 5432 clashes most often, if a local Postgres is already running.

### Additionally, for Option 2

- **Python 3.13** exactly (`pyproject.toml` requires `>=3.13,<3.14`). Using pyenv or asdf is the easiest way to get it.
- **Poetry** for Python dependencies.
- **Node.js 20+ and npm** for the frontend.
- **pre-commit** for the lint hooks: `pip install pre-commit && pre-commit install`.

---

## 2. Option 1: Full Docker

```bash
./start.sh
```

On first run, [`start.sh`](../start.sh):

1. Creates `.env` from `.env.example`.
2. Generates `ENCRYPTION_KEY`, `STATE_SECRET` and the first superuser's credentials if they are empty. The Postgres credentials come from `.env.example` and match the dev stack (see [Local credentials](#local-credentials)).
3. Prompts for `OPENAI_API_KEY` (only when using an OpenAI embedder).
4. Sets `DOCLING_BASE_URL` and starts the Docling OCR container if no `MISTRAL_API_KEY` is set (or if you pass `--enable-docling`).
5. Builds the `sage-backend:local`, `sage-frontend:local` and `sage-connect:local` images from source if they don't exist yet. The first build takes several minutes. You may see `authorization failed` lines for these images first; that is Compose checking the registry before it falls back to building, and is expected.
6. Starts [`docker/docker-compose.yml`](../docker/docker-compose.yml) and waits for the backend, Vespa and the frontend to pass their health checks.

When it finishes:

| URL | What |
|---|---|
| http://localhost:8080 | UI |
| http://localhost:8001/docs | API (Swagger UI) |
| http://localhost:8088 | Temporal UI: watch sync workflows run |

Login is off locally (`AUTH_ENABLED=false`); no Auth0 setup is needed.

### Picking up code changes

The backend and worker containers mount `backend/` as a volume, so Python changes reach them without rebuilding:

- **API code** reloads automatically.
- **Worker and sync pipeline code** needs `docker restart sage-temporal-worker`.

Rebuild the images with `./start.sh --build` after:

- changing backend dependencies (`pyproject.toml` / `poetry.lock`) or `backend/Dockerfile`
- changing frontend or Connect code (those images bundle the built app)

To run published images instead of building, set `BACKEND_IMAGE`, `FRONTEND_IMAGE` and `CONNECT_IMAGE` in `.env`.

For breakpoints and faster iteration, use [Option 2](#3-option-2-dev-stack---hybrid-debugging-and-hot-reload).

### Common commands

```bash
./start.sh --help                     # all options
./start.sh --skip-frontend            # backend services only
./start.sh --skip-connect             # don't start the Connect widget
./start.sh --skip-local-embeddings    # don't start the local embeddings container
./start.sh --build                    # rebuild app images from source, then start
./start.sh --restart                  # restart containers (keeps data)
./start.sh --recreate                 # remove containers AND volumes, then start fresh (deletes all data)
./start.sh --destroy                  # remove containers AND volumes and stop (deletes all data)
./start.sh --noninteractive           # no prompts (CI)

docker logs -f sage-backend          # API logs
docker logs -f sage-temporal-worker  # sync logs
```

### Pinned third-party images

The embeddings (`transformers-inference`) and Docling (`docling-serve`) images are pinned by digest (`image@sha256:...`) in the compose files, because their tags are republished without notice. A 2026-09 rebuild of the embeddings image removed `/health` and `wget` and broke startup. Everyone therefore runs the same image until someone upgrades it deliberately.

To upgrade one:

1. Pull the new build: `docker pull semitechnologies/transformers-inference:sentence-transformers-all-MiniLM-L6-v2` (or `docker pull ghcr.io/docling-project/docling-serve:latest`).
2. Get its digest: `docker image inspect <image> --format '{{index .RepoDigests 0}}'`.
3. Replace the digest everywhere it appears: `docker/docker-compose.yml`, `docker/docker-compose.dev.yml`, `docker/docker-compose.test.yml` and `.github/workflows/test-public-api.yml`.
4. Recreate the container, check it turns `healthy`, and run a sync (see [Verifying it works](#5-verifying-it-works)).

---

## 3. Option 2: Dev stack - Hybrid (debugging and hot reload)

The recommended setup for local development. Docker runs only the infrastructure from [`docker/docker-compose.dev.yml`](../docker/docker-compose.dev.yml); the API server, Temporal worker and frontend run on your machine, so you get breakpoints, step debugging and hot reload for all of them.

### Step 1: Create `.env`

If you haven't run `start.sh`, copy the template and fill in the required values:

```bash
cp .env.example .env
```

Set at least `ENCRYPTION_KEY`, `STATE_SECRET`, `FIRST_SUPERUSER`, `FIRST_SUPERUSER_PASSWORD` and your embedding settings (section 4). Running `./start.sh` once and then `docker compose -f docker/docker-compose.yml down` is the easiest way to get these generated.

The Postgres and Svix credentials in `.env.example` already match the dev stack. If you change them, see [Local credentials](#local-credentials).

Keep `POSTGRES_HOST=localhost`, `REDIS_HOST=localhost` and `TEMPORAL_HOST=localhost` (the defaults), because your code runs on the host.

For OCR, set `DOCLING_BASE_URL=http://localhost:5001` (the dev stack runs Docling) or set `MISTRAL_API_KEY`. Without one of them the worker exits at startup.

### Step 2: Start the infrastructure

```bash
docker compose -f docker/docker-compose.dev.yml up -d
```

This starts Postgres, Redis, Temporal (+ UI), Vespa (+ a one-off container that deploys the Vespa schema), Svix and Docling.

### Step 3: Install backend dependencies

```bash
cd backend
poetry install
cd ..
```

### Step 4: Run the API server and the Temporal worker

**Both processes are needed.** Without the worker, syncs stay queued and never run.

From the repository root, in two terminals:

```bash
# Terminal 1: API on :8001 with hot reload
set -a && source .env && set +a
PYTHONPATH=backend LOCAL_DEVELOPMENT=true \
  poetry -C backend run uvicorn airweave.main:app --reload --reload-dir backend/airweave --port 8001

# Terminal 2: Temporal worker
set -a && source .env && set +a
PYTHONPATH=backend poetry -C backend run python -m airweave.domains.temporal.worker
```

On first start the API runs all Alembic migrations, which takes a little while.

### Step 5 (optional): Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:8080
```

### IDE setup

**VS Code.** [`.vscode/launch.json`](../.vscode/launch.json) and [`.vscode/tasks.json`](../.vscode/tasks.json) automate steps 2–5:

| Launch configuration | What it does |
|---|---|
| **Full Dev Stack** | Starts the Docker infrastructure and the frontend dev server, then the API and the worker, both with hot reload and the debugger attached |
| **Stable Stack (no reload)** | Same without hot reload |
| **FastAPI** / **Temporal Worker** | One process each |
| **Python: Debug Test Method** / **Pytest: Custom** | Debug tests |

**IntelliJ IDEA / PyCharm.** Create two Python run configurations with the project's Poetry interpreter:

| | API | Worker |
|---|---|---|
| Type | Module | Module |
| Module | `uvicorn` | `airweave.domains.temporal.worker` |
| Parameters | `airweave.main:app --reload --reload-dir backend/airweave --port 8001` | — |
| Working directory | repository root | repository root |
| Environment | `PYTHONPATH=backend`, `LOCAL_DEVELOPMENT=true` | `PYTHONPATH=backend` |
| Env file | `.env` (EnvFile plugin or "Paths to .env files") | `.env` |

Run `docker compose -f docker/docker-compose.dev.yml up -d` before launching them.

### Stopping

```bash
docker compose -f docker/docker-compose.dev.yml down       # keeps data
docker compose -f docker/docker-compose.dev.yml down -v    # deletes data
```

### Local credentials

The dev stack hardcodes its local-only credentials in [`docker/docker-compose.dev.yml`](../docker/docker-compose.dev.yml), while your code and Option 1 read them from `.env`. Both must hold the same values:

| `.env` | Where it appears in `docker-compose.dev.yml` |
|---|---|
| `POSTGRES_USER` (`root`) | `postgres` service `POSTGRES_USER`, the `pg_isready -U` healthcheck, `temporal` `POSTGRES_USER`, `svix` `SVIX_DB_DSN` |
| `POSTGRES_PASSWORD` (`sagee1234!`) | `postgres` service `POSTGRES_PASSWORD`, `temporal` `POSTGRES_PWD`, `svix` `SVIX_DB_DSN` |
| `POSTGRES_DB` (`sage`) | `postgres` service `POSTGRES_DB` |
| `SVIX_JWT_SECRET` | `svix` service `SVIX_JWT_SECRET` |

To change one, change it in both files.

**Postgres only reads its user, password and database name when it first creates its data volume.** After that they are stored in the volume, and editing either file has no effect on the existing database. If you change them later:

- **Throwaway data:** delete the volume so Postgres recreates it with the new values: `docker compose -f docker/docker-compose.dev.yml down -v` (or `./start.sh --destroy`).
- **Data you want to keep:** change the password inside Postgres first, then update both files:
  ```bash
  docker exec -it sage-db psql -U root -d sage -c "ALTER USER root PASSWORD 'new-password';"
  ```

`SVIX_JWT_SECRET` is not stored anywhere; it only has to match in both files.

These credentials are for local development only. Real environments must use generated secrets.

### Switching between options

Option 1 and Option 2 use the same container names, ports and data volumes, so stop one before starting the other. Your data carries over.

```bash
# From Option 1 to Option 2
docker compose -f docker/docker-compose.yml down
docker compose -f docker/docker-compose.dev.yml up -d

# From Option 2 to Option 1
docker compose -f docker/docker-compose.dev.yml down
./start.sh
```

Don't use `down -v` when switching; it deletes the shared data.

---

## 4. Embeddings: choose before indexing data

Three variables in `.env` decide how content is embedded:

| `DENSE_EMBEDDER` | `EMBEDDING_DIMENSIONS` | Needs | Where document text is sent |
|---|---|---|---|
| `openai_text_embedding_3_small` (default) | up to 1536 | `OPENAI_API_KEY` | OpenAI |
| `openai_text_embedding_3_large` | up to 3072 | `OPENAI_API_KEY` | OpenAI |
| `mistral_embed` | 1024 | `MISTRAL_API_KEY`, optional `MISTRAL_BASE_URL` | Mistral, or your own Mistral-compatible endpoint |
| `local_minilm` | 384 | `TEXT2VEC_INFERENCE_URL` (local container) | Nowhere: runs locally |

`SPARSE_EMBEDDER=fastembed_bm25` runs locally and needs no key.

**Data residency.** With the OpenAI embedders, the content of every synced document is sent to OpenAI. If that is not acceptable for your data, use `local_minilm` or a self-hosted Mistral endpoint. Also check `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` usage for LLM features such as reranking and agentic search.

**The choice is effectively permanent.** At startup the backend checks the configured embedder and dimensions against what is recorded in the database ([`domains/embedders/config.py`](../backend/airweave/domains/embedders/config.py)). Changing them after data is indexed means resetting the data (`./start.sh --destroy`) and re-syncing.

**Local embeddings.** `local_minilm` needs the `text2vec-transformers` container. `start.sh` starts it unless you pass `--skip-local-embeddings`. It is not in the hybrid `docker-compose.dev.yml`; start it from the main compose file if you need it:

```bash
docker compose -f docker/docker-compose.yml --profile local-embeddings up -d text2vec-transformers
```

---

## 5. Verifying it works

1. Open http://localhost:8001/health (or the Swagger UI at http://localhost:8001/docs).
2. Check all containers are healthy: `docker ps -a --filter name=sage- --format '{{.Names}}\t{{.Status}}'`. The worker must be `Up`, not `Restarting`.
3. Run a sync with the built-in **stub** source, which generates test documents locally with no external accounts. Set `ENABLE_INTERNAL_SOURCES=true` in `.env` and recreate the backend and worker (`docker compose --env-file .env -f docker/docker-compose.yml up -d --no-deps backend temporal-worker`), then:

   ```bash
   API=http://localhost:8001
   RID=$(curl -s -X POST $API/collections -H 'Content-Type: application/json' \
     -d '{"name":"Smoke Test"}' | python3 -c "import json,sys;print(json.load(sys.stdin)['readable_id'])")
   SC=$(curl -s -X POST $API/source-connections -H 'Content-Type: application/json' \
     -d "{\"short_name\":\"stub\",\"readable_collection_id\":\"$RID\",\"authentication\":{\"credentials\":{\"stub_key\":\"x\"}},\"config\":{\"entity_count\":20},\"sync_immediately\":true}" \
     | python3 -c "import json,sys;print(json.load(sys.stdin)['id'])")
   curl -s $API/source-connections/$SC/jobs      # repeat until status is "completed"
   curl -s -X POST $API/collections/$RID/search/instant -H 'Content-Type: application/json' -d '{"query":"project update"}'
   ```

   A healthy stack completes the job with 20 entities inserted and returns search results.
4. For a real source, add a source connection in the UI (http://localhost:8080) and watch the sync in the Temporal UI (http://localhost:8088). In the hybrid setup it also appears in the worker's terminal.
5. Classic and agentic search (`/search/classic`, `/search/agentic`) need an LLM API key (for example `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`) and return 503 without one. Instant search works without a key.

---

## 6. Running tests and checks

From `backend/`:

```bash
poetry run pytest tests/unit                   # fast, no services needed
poetry run pytest tests/integration            # needs the dev infrastructure running
poetry run pytest tests/unit/test_foo.py::test_bar
poetry run pytest -m "not slow"

poetry run ruff check . && poetry run ruff format .
poetry run mypy airweave
lint-imports
```

See [`backend/tests/README.md`](../backend/tests/README.md) for test markers and fixtures.

---

## 7. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `start.sh` hangs waiting for Vespa | Docker is short on memory; raise it to 8 GB+. Check `docker logs sage-vespa` and `docker logs sage-vespa-init`. |
| Port already in use | Another local service on that port (often Postgres on 5432). Stop it or change the mapping. |
| `password authentication failed for user "root"` | `.env` password doesn't match the one in the Postgres volume. See the note in Step 1 of Option 2. |
| `sage-temporal-worker` keeps `Restarting` | Check `docker logs sage-temporal-worker`. `requires an OCR backend` means neither `MISTRAL_API_KEY` nor `DOCLING_BASE_URL` is set; set one and recreate the worker. |
| `sage-embeddings` shows `unhealthy` | The container is running with an old health check. Recreate it: `docker compose --env-file .env -f docker/docker-compose.yml --profile local-embeddings up -d --no-deps text2vec-transformers`. |
| Backend exits on startup about embedding config | `DENSE_EMBEDDER` / `EMBEDDING_DIMENSIONS` are missing, inconsistent, or differ from what the DB recorded. |
| Sync stuck in `PENDING` | Temporal worker not running, or the OAuth flow didn't finish with `POST /source-connections/{id}/verify-oauth`. |
| Sync starts but nothing is searchable | Check the worker logs and the Temporal UI for activity errors (credentials, rate limits, embedding API errors). |
| Hot reload restarts during file syncs | Set `STORAGE_PATH=/tmp/airweave_local_storage` so local file storage isn't under a watched directory. |
