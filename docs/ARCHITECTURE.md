# Architecture Guide

A map of the codebase for engineers new to it. It explains how the pieces fit together and where to look; the per-layer detail lives in [`.claude/rules/`](../.claude/rules/) and [`.claude/skills/`](../.claude/skills/).

> Upstream name: this service is a fork of the open-source [Airweave](https://github.com/airweave-ai/airweave) project, so package names, env vars and docs say "Airweave".

To run the system locally, see [LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md).

---

## 1. What the system does

It is a **context engine**: it connects to SaaS tools and databases (Notion, Slack, Jira, Google Drive, SharePoint, Postgres, ~65 connectors), continuously syncs their content, embeds it, and indexes it so that AI agents and people can search across all of it in one query.

```
Source APIs ──► Sync pipeline ──► Chunk + embed ──► Vespa index ──► Search API / MCP ──► Agents
 (connectors)   (Temporal worker)                    (vector + BM25)
```

Core concepts:

| Concept | Meaning |
|---|---|
| **Organization** | Tenant. Almost every table carries `organization_id`. |
| **Collection** | A searchable group of data from one or more sources. Identified by `readable_id` (e.g. `finance-data-ab123`). |
| **Source** | A connector type, identified by a globally unique `short_name` (`notion`, `slack`). |
| **Source connection** | An authenticated instance of a source inside a collection. |
| **Sync / Sync job** | The definition of how a source connection is synced, and one execution of it. |
| **Entity** | One extracted item (page, message, file, ticket) with a typed schema per source. |

---

## 2. Repository layout

| Directory | What it is |
|---|---|
| `backend/` | Main service: Python 3.13, FastAPI, async SQLAlchemy, Postgres |
| `backend/alembic/` | Database migrations (run automatically at startup) |
| `frontend/` | Admin/dashboard UI: React 18, TypeScript, Vite, ShadCN, Tailwind |
| `connect/` | Embeddable "connect your account" widget |
| `mcp/` | Node.js MCP server that exposes search to AI assistants |
| `monke/` | E2E test framework that creates real data in external systems and verifies it syncs |
| `fern/` | Public API docs and SDK generation |
| `vespa/` | Vespa search-engine application package (schemas, ranking) |
| `docker/` | Compose files: full stack, infra-only dev stack, test stack |
| `start.sh` | One-command local startup |

Running processes:

| Process | Entry point | Role |
|---|---|---|
| API server | `backend/airweave/main.py` | HTTP API, auth, CRUD, search |
| Temporal worker | `backend/airweave/domains/temporal/worker/` | Runs sync workflows in the background |
| Postgres | — | Metadata (orgs, collections, connections, jobs) |
| Redis | — | Pub/sub (live sync progress) and caching |
| Temporal | — | Durable workflow orchestration and schedules |
| Vespa | — | Vector + keyword index that search queries hit |
| Svix | — | Outbound webhooks |

---

## 3. Backend layering

The backend lives in `backend/airweave/`. A request flows top to bottom:

```
api/v1/endpoints/<x>.py      HTTP route handlers
        │  injects ApiContext, DB session, services
        ▼
domains/<x>/service.py       Business logic
        ▼
domains/<x>/repository.py    Data access for the domain
        ▼
crud/crud_<x>.py             Generic, tenant-scoped DB operations (older layer)
        ▼
models/<x>.py                SQLAlchemy ORM entities

schemas/<x>.py               Pydantic request/response models (used at every layer)
```

### Package reference

| Package | Contents |
|---|---|
| `api/` | Routers, middleware, `ApiContext`, dependency helpers (`deps.py`, `inject.py`) |
| `domains/` | ~25 bounded contexts (`collections`, `source_connections`, `syncs`, `sync_pipeline`, `search`, `billing`, `oauth`, `temporal`, ...). Each has `protocols.py`, `service.py`, `repository.py`, `exceptions.py`, `fakes/`, `tests/` |
| `models/` | ORM entities. `_base.py` gives every table a UUID `id`, `created_at`, `modified_at`; `OrganizationBase` adds `organization_id` |
| `schemas/` | Pydantic DTOs, usually `XBase` / `XCreate` / `XUpdate` / `X` (response) |
| `crud/` | Generic data-access objects. `_base_organization.py` scopes queries to the caller's org |
| `core/` | Settings (`core/config/settings.py`), exception hierarchy, logging, shared protocols (`core/protocols/`), DI container (`core/container/`) |
| `adapters/` | Implementations of infrastructure protocols: Redis, Stripe, email, LLMs, storage, webhooks |
| `platform/sources/` | One module per connector, registered with the `@source(...)` decorator |
| `platform/entities/` | Entity schemas per connector |
| `search/` | Search orchestration |
| `db/` | Engine and session (`session.py`), `UnitOfWork` for multi-step transactions |

### Example: creating a collection

1. **Route** — [`api/v1/endpoints/collections.py`](../backend/airweave/api/v1/endpoints/collections.py)
   ```python
   @router.post("/", response_model=schemas.Collection)
   async def create(
       collection: schemas.CollectionCreate,                                 # validated request body
       db: AsyncSession = Depends(deps.get_db),                              # request-scoped DB session
       ctx: ApiContext = Depends(deps.get_context),                          # user, org, logger, limits
       service: CollectionServiceProtocol = Inject(CollectionServiceProtocol),
   ):
       return await service.create(db, collection_in=collection, ctx=ctx)
   ```
2. **Service interface** — [`domains/collections/protocols.py`](../backend/airweave/domains/collections/protocols.py)
3. **Service** — [`domains/collections/service.py`](../backend/airweave/domains/collections/service.py): business rules, emits a lifecycle event.
4. **Repository** — [`domains/collections/repository.py`](../backend/airweave/domains/collections/repository.py): delegates to `crud.collection`, computes derived status.
5. **Entity** — [`models/collection.py`](../backend/airweave/models/collection.py); **DTOs** — [`schemas/collection.py`](../backend/airweave/schemas/collection.py).

---

## 4. Dependency injection

There is no annotation scanning; wiring is explicit.

| Piece | Location | Role |
|---|---|---|
| Protocols | `domains/<x>/protocols.py`, `core/protocols/` | Interfaces (Python `typing.Protocol`) |
| `Container` | [`core/container/container.py`](../backend/airweave/core/container/container.py) | Immutable dataclass with one field per protocol |
| `create_container()` | [`core/container/factory.py`](../backend/airweave/core/container/factory.py) | Builds every implementation and passes dependencies through constructors. **The single place where wiring happens.** |
| `initialize_container()` | called from `main.py` `lifespan()` and the worker startup | Builds the container once at startup; fails fast if wiring is broken |
| `Inject(Protocol)` | [`api/inject.py`](../backend/airweave/api/inject.py) | Used in route signatures; resolves the container field by protocol type |

To add a service: define its protocol, implement it with constructor injection, construct it in `factory.py`, add a field to `Container`, then `Inject()` it in routes.

In tests, build a `Container` directly with the fakes from each domain's `fakes/` folder instead of mocking.

Some older code still calls `crud.*` directly instead of going through a repository. [`architecture-refactor.md`](../backend/airweave/architecture-refactor.md) describes the target design.

---

## 5. Request pipeline

Configured in [`main.py`](../backend/airweave/main.py):

- **Startup (`lifespan`)**: build DI container → run Alembic migrations (`RUN_ALEMBIC_MIGRATIONS`) → `init_db` → validate embedding config against the DB → ensure Temporal system schedules → start metrics.
- **Middleware** (outermost first): request ID → HTTP metrics → body-size limit → timeout → rate-limit headers → request logging → analytics → exception logging.
- **Exception handlers**: domain exceptions (`NotFoundException`, `PermissionException`, `InvalidInputError`, `RateLimitExceededException`, ...) map to HTTP responses centrally.
- **`ApiContext`**: resolved per request from the API key or JWT. It carries the user, organization, logger, cache and rate limiter, and is passed explicitly into services.
- **Transactions**: the DB session is passed explicitly (`db: AsyncSession`). Single CRUD calls commit on their own; group multiple writes with `async with UnitOfWork(db) as uow:`.
- **Docs**: OpenAPI is generated from type hints; Swagger UI is at `/docs`.

---

## 6. Sync pipeline

Syncs run in the **Temporal worker**, not in the API process.

1. A sync is triggered manually, by an API call, or by a Temporal schedule.
2. The API starts a `run_source_connection` workflow ([`domains/temporal/workflows/`](../backend/airweave/domains/temporal/workflows/)).
3. The worker's activity builds a sync context and runs the orchestrator in [`domains/sync_pipeline/`](../backend/airweave/domains/sync_pipeline/).
4. The source connector (`platform/sources/<short_name>.py`) yields entities through an async generator.
5. Entities are hashed; unchanged ones are skipped (incremental sync). Cursors (`domains/syncs/cursors/`) let connectors fetch only changes since the last run.
6. Files are converted to text (`domains/converters/`, with OCR where needed), chunked, and embedded: dense via the configured `DENSE_EMBEDDER`, sparse via BM25.
7. Results are written to Vespa; progress is published over Redis pub/sub to the UI.

Deep dives: [`.claude/rules/sync-architecture.md`](../.claude/rules/sync-architecture.md), [`.claude/rules/connector-cursors.md`](../.claude/rules/connector-cursors.md), [`domains/temporal/README.md`](../backend/airweave/domains/temporal/README.md).

---

## 7. Source connectors

Each connector is one class plus its entity schemas:

```python
@source(
    name="Notion",
    short_name="notion",
    auth_methods=[AuthenticationMethod.OAUTH_BROWSER, ...],
    config_class=NotionConfig,
    labels=["Knowledge Base", "Productivity"],
)
class NotionSource(BaseSource):
    async def generate_entities(self) -> AsyncGenerator[BaseEntity, None]:
        ...
```

- Implementation: `platform/sources/<short_name>.py`
- Entity schemas: `platform/entities/<short_name>.py`
- Config/auth classes: `platform/configs/`
- OAuth settings: `platform/auth/yaml/*.integrations.yaml`
- E2E tests: `monke/bongos/<short_name>.py`, `monke/configs/<short_name>.yaml`

The decorator registers the class when the module is imported. Full guide: the `/airweave-source-connector` and `/airweave-connector-e2e` skills.

---

## 8. Search

Queries go through [`domains/search/`](../backend/airweave/domains/search/) and [`search/`](../backend/airweave/search/) to Vespa. Search combines dense vectors and BM25, with optional query expansion, LLM reranking and an agentic mode. Federated-search sources (`federated_search=True`) query the source API at search time instead of syncing data. Details: [`.claude/rules/search-module.md`](../.claude/rules/search-module.md).

---

## 9. Conventions

- **Async everywhere.** Never make blocking I/O calls (`requests`, `time.sleep`) inside `async def`; use `httpx` and `asyncio.sleep`.
- **Explicit loading.** Most relationships use `lazy="noload"` because lazy loading does not work with async SQLAlchemy; load what you need in the query.
- **Typing.** Type hints are enforced by `mypy` in pre-commit, not at runtime (except Pydantic at the API boundary).
- **Logging.** Use `ctx.logger` in the API and the sync context's logger in the pipeline.
- **Security.** Use `secrets`, never `random`, for security-sensitive values (ruff rule S311).
- **Architecture checks.** `lint-imports` enforces import boundaries between packages.
- **Style.** Ruff, 100-char lines, Google-style docstrings.

---

## 10. For engineers coming from Java / Spring

| Here | Java / Spring equivalent |
|---|---|
| `pyproject.toml` + `poetry.lock`, `poetry install` | `pom.xml` / `build.gradle`, `mvn install` |
| `uvicorn airweave.main:app --reload` | `mvn spring-boot:run` with devtools |
| FastAPI `APIRouter` + `@router.post` | `@RestController` + `@PostMapping` |
| `Depends(...)` in a route signature | Request-scoped injection / `@RequestParam`-style resolution |
| `Inject(SomeProtocol)` | `@Autowired` by type |
| `typing.Protocol` | `interface` (structural: matching methods are enough) |
| `Container` + `create_container()` | `ApplicationContext` + hand-written `@Configuration` / `@Bean` methods |
| `main.py` `lifespan()` | `SpringApplication.run()` + `@PostConstruct` |
| SQLAlchemy model, `relationship(...)` | JPA `@Entity`, `@OneToMany` |
| `models/_base.py` | `@MappedSuperclass` |
| Pydantic schema, `Field(min_length=4)`, `@field_validator` | DTO + Bean Validation (`@Size`, custom `ConstraintValidator`) |
| `crud/` | Spring Data `CrudRepository` |
| `UnitOfWork` | Programmatic transaction (no `@Transactional`; the session is passed explicitly) |
| Middleware / `app.exception_handler` | Servlet `Filter` / `@ControllerAdvice` |
| Alembic | Flyway / Liquibase |
| `pydantic-settings` `Settings` | `@ConfigurationProperties` bound from env vars |
| `async def` / `await` | Reactive (WebFlux) style: blocking the event loop stalls every request |
| Decorators like `@source(...)` | Annotations, except they run code at import time |
| Temporal workflows | Spring Batch plus a durable job scheduler |
| `pytest`, `ruff`, `mypy`, `lint-imports` | JUnit, Checkstyle/Spotless, the compiler's type checks, ArchUnit |

---

## 11. Where to go next

| Topic | Read |
|---|---|
| API layer | [`.claude/rules/api-layer.md`](../.claude/rules/api-layer.md) |
| CRUD layer and tenancy | [`.claude/rules/crud-layer.md`](../.claude/rules/crud-layer.md) |
| Backend coding rules | [`.claude/rules/backend-rules.md`](../.claude/rules/backend-rules.md) |
| Sync pipeline | [`.claude/rules/sync-architecture.md`](../.claude/rules/sync-architecture.md) |
| Search | [`.claude/rules/search-module.md`](../.claude/rules/search-module.md) |
| Building a connector | [`.claude/skills/airweave-source-connector/SKILL.md`](../.claude/skills/airweave-source-connector/SKILL.md) |
| Auth providers / token errors | [`.claude/rules/auth-providers.md`](../.claude/rules/auth-providers.md), [`.claude/rules/token-provider-exceptions.md`](../.claude/rules/token-provider-exceptions.md) |
| Frontend | [`.claude/rules/frontend-rules.md`](../.claude/rules/frontend-rules.md), [`frontend/README.md`](../frontend/README.md) |
| MCP server | [`.claude/rules/mcp-server.md`](../.claude/rules/mcp-server.md), [`mcp/README.md`](../mcp/README.md) |
| Testing | [`backend/tests/README.md`](../backend/tests/README.md), [`.claude/rules/monke.md`](../.claude/rules/monke.md) |
| Target architecture | [`backend/airweave/architecture-refactor.md`](../backend/airweave/architecture-refactor.md) |
