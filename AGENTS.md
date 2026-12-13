# AGENTS.md

Context for AI coding agents working with this repository.

## What this is

A **template** for a self-hosted Agent Protocol server: FastAPI + LangGraph + PostgreSQL
(+ optional Redis), structured with clean-architecture layering. It is a restructuring of
the [aegra](https://github.com/aegra/aegra) feature set into a go-clean-template-style layout.
There is no CLI and no code generation — the Makefile and `docker compose` drive everything,
and all wiring is explicit Python in `src/agent_server/app/main.py`.

## Commands — drive everything through the Makefile

| Task | Use this | Not this |
| --- | --- | --- |
| Install dependencies | `make install` | `pip install` |
| Start deps only (Postgres + Redis) | `make deps` | `docker compose up` |
| Dev stack in Docker (no Redis, hot reload) | `make dev` | hand-rolled compose flags |
| Full stack in Docker (Redis workers) | `make up` | — |
| Server locally with hot reload | `make run` (after `make deps`) | bare `uvicorn` |
| Unit + integration tests | `make test` | `pytest tests/` — e2e tests need a running server |
| Lint / format / types | `make lint` / `make format` / `make type-check` | direct tool runs |
| CodeQL (same engine + suites as CI) | `make codeql` → `.codeql/codeql-report.md` | pushing to GitHub and reading the Security tab |
| Regenerate OpenAPI spec (after adding endpoints) | `make openapi` → commit the result | letting the CI bot open a drift PR |
| One command before committing | `make pre-commit` (format + lint + types + arch + security + spec drift + tests) | running each gate by hand |
| New migration | `make migrate-create MSG="..."` | `alembic revision` — env.py wires the DB URL from settings |
| Apply migrations | `make migrate-up` | `alembic upgrade` |
| E2E (dev / prod / auth) | `make e2e-dev` / `make e2e-prod` / `make e2e-auth` | running pytest against a hand-started server |

Notes:

- `make test` covers `tests/unit` + `tests/integration` + `tests/graphs` + `tests/shop`. One integration test
  (`test_assistant_large_config_db.py`) needs a real Postgres with migrations applied —
  it **self-skips** when the `assistant` table is missing, so `make test` is safe without
  `make deps`.
- `ty` IS blocking and the codebase passes with ZERO config overrides: boundary
  code is typed honestly (sse_starlette's own `Content` union; `dict` internally,
  `RunnableConfig` casts only at langgraph's boundary; one annotated
  `# ty: ignore[unknown-argument]` for deliberate LangGraph version tolerance).
  The extra warn-level rules from ty's "coming from mypy/pyright" guide are on;
  warnings stay visible but non-blocking (`--exit-zero-on-warning`).
  `bandit` is non-blocking. `ruff` IS blocking.
- Never claim a change is done without `make pre-commit` passing (it runs format,
  lint, type-check, arch-check, security, openapi drift check and the full test suite).

## Layering

```
app ──→ controller/http ──→ usecase ──→ repo ──→ domain
                  │            │
                  └──→ auth ───┘       infra ← any layer may use it; it knows no domain
```

Inner layers never import outer ones. Wiring happens once, in `app/main.py` (`create_app` +
`lifespan`): middleware stack, routers, exception handlers, DB/broker/executor lifecycle.

| The code knows about… | It belongs in | Examples |
| --- | --- | --- |
| nothing but the Agent Protocol domain | `domain/` | `Assistant`, `Thread`, `Run`, `User`, enums, `AgentProtocolError` |
| SQL, tables, pools, alembic, graph module loading | `repo/` | `database.py` (dual pools), `orm.py`, `graphs/langgraph_service.py` |
| a business rule or run/streaming orchestration | `usecase/` | `assistant_service.py`, `execution/`, `streaming/`, `cron/` |
| an HTTP status, request/response shape, ASGI middleware | `controller/http/` | `routers/*.py`, `middleware/` |
| authentication/authorization policy | `auth/` | `handlers.py` (`@auth.on` registry), `middleware.py`, `enforcement.py`, `rate_limit.py` |
| infrastructure with no domain knowledge | `infra/` | `redis.py`, `sse.py`, `observability/`, `logging.py` |
| env vars and `langgraph.json` parsing | `config/` | `settings.py`, `graph_config.py` |
| lifespan, router registration, app assembly | `app/` | `main.py`, `route_merger.py`, `app_loader.py` |

Layout rules:

- One file per concern per layer, named after it (`assistant_service.py`, not `services.py`).
- Database access goes through `repo/database.py` (`db_manager`): SQLAlchemy pool (asyncpg)
  for metadata tables, LangGraph pool (psycopg) for checkpoints/store. Never cross the
  drivers — `settings.db.database_url` is SQLAlchemy-only, `database_url_sync` is psycopg-only.
- Schema changes go through alembic migrations, never raw DDL from app code.
  Framework migrations live in `src/agent_server/migrations/` (framework schema,
  versioned with the framework); business-table migrations live with their
  domain package — never mix the two chains.
- `infra/` must not import from `domain/`, `usecase/`, `repo/` or `controller/`.

## The two config files

- `.env` — every runtime knob, parsed by typed groups in `config/settings.py`
  (`settings.app`, `settings.db`, `settings.redis`, …). A new setting needs the field
  there, an entry in `.env.example`, and — if a container needs it — the compose files.
- `langgraph.json` — graph registry (`graphs`), graph import paths (`dependencies`),
  custom app (`http.app`), auth handler (`auth.path`), store scoping (`store.scopes`),
  thread TTL (`checkpointer.ttl`). Resolved via `GRAPHS_CONFIG` env → `./langgraph.json`.
  Two siblings exist for testing: `langgraph.e2e.json` (adds the carrier graphs from
  `tests/e2e/graphs/`, used by every `make e2e-*` target via `docker-compose.e2e.yml`)
  and `langgraph.auth.json` (JWT mock auth stack).

## Adding things

### A new graph

Read `src/graphs/README.md` first — it defines the two authoring paradigms
(explicit topology vs composed agent), the canonical package layout
(`shopping_agent/` / `research_agent/`), and the growth rules.

1. Create `src/graphs/<name>/` following the canonical layout.
2. Register in `langgraph.json` under `graphs`, pointing at `<name>/graph.py`,
   and add `"src/graphs/<name>"` to the hatch `packages` list in pyproject.toml.
3. Restart. A default assistant with a deterministic UUID (`uuid5(namespace, graph_id)`)
   is created automatically.
4. Unit tests go in `tests/graphs/<name>/` and run with `make test`.

### A new API endpoint

1. Router in `controller/http/routers/<name>.py` (thin: decode → authorize → call use case →
   map errors → encode). Models in `domain/`, logic in `usecase/`.
2. Register in `app/main.py` `_include_core_routers` and add an OpenAPI tag.
3. Tests at all applicable levels (unit + integration; e2e if it touches a running server).

For endpoints that belong to *your product* rather than the protocol server, prefer
`http.app` in `langgraph.json` pointing at your own FastAPI app (see
`src/shop/api.py`) — it is merged in without touching `src/agent_server/`.

### A new domain (assistant-like entity)

Work outward, mirroring how `threads` does it: `domain/<name>.py` → ORM table in
`repo/orm.py` → framework schema: `make migrate-create` → service in `usecase/` → router in
`controller/http/routers/` → wiring in `app/main.py` → tests.

## The hub (`src/hub/`: skills + MCP connections + OAuth)

An **application-layer** domain package (same tier as `src/shop`/`src/ml`), not part
of the protocol server: routes register through `http_app.py`, tables migrate through
its own alembic chain (`src/hub/migrations`, `alembic_version_hub` — never the
framework chain), and graphs import its loaders directly. Three trust tiers, user
overriding registry overriding builtin — `src/hub/` is the source of truth (the
code and its docstrings carry the design; there is no separate design document).
Rules that keep it safe:

- **The framework keeps only ports.** `auth/policy.py` (policy engine, typed
  vocabulary — `ResourceType` is a value object, families declared by consumers),
  `infra/crypto.py` (Fernet), and `mcp_loader`'s injected `connection_provider`.
  `with_mcp_tools(user_scoped=True)` without a provider fails at graph-authoring time.
- **stdio MCP is a deployment privilege.** User-tier connections are `streamable_http`
  only; never accept a `command` field from a user-facing API.
- **Credentials are write-only and encrypted at rest.** `EncryptedJson` (Fernet)
  at the column type boundary; responses return header key names only.
- **User skill scripts are inert by default.** They land in the run's ephemeral state
  filesystem (or the sandbox FS when `SANDBOX_PROVIDER` is set), not the pod disk.
  The execution bridge is `graphs/shared/sandbox.py`: `monty` runs Python-only in
  capability-locked subprocess workers (preferred lightweight tier), `local` is
  dev-only (no isolation), `daytona`/`e2b` run off-pod — never execute user
  scripts with the server's identity in production.
- **OAuth rides the MCP SDK** (`OAuthClientProvider`), never a hand-rolled flow:
  hub implements only TokenStorage (memory dev / Redis prod; DCR in Postgres) and
  the browser-interrupt UX (LangGraph interrupt with connect_url).
- **Authorization funnels through the policy engine port (async)**, constructor-injected;
  `CompositePolicyEngine` AND-composes additive rules. Externalizing is a deployment
  choice: set `OPA_URL` for the OPA sidecar (`deployments/opa/`), or implement the
  same port for OpenFGA/SpiceDB.
- **MCP reliability/UX building blocks**: vendored circuit breakers per server
  (`infra/circuit_breaker.py`, Redis-shared when the broker is on), stringified-JSON
  args repair, MCP Apps
  (SEP-1865) capability advertisement + app-only tool filtering + host proxy routes
  (`/hub/mcp/{name}/...`).

## Testing

- pytest, async-aware (`asyncio_mode = auto`). Arrange-Act-Assert; names describe behavior
  (`test_returns_404_when_assistant_not_found`).
- `tests/unit/` — mocked deps, mirrors the src layers (`test_usecase/`, `test_repo/`,
  `test_controller/`, `test_auth/`, `test_infra/`, `test_config/`, `test_app/`, `test_domain/`).
- `tests/integration/` — FastAPI TestClient with `DummySessionBase` session overrides
  (see `tests/fixtures/`).
- `tests/e2e/` — real server + real DB via docker compose; run through `make e2e-*`, never
  against a hand-started server. `prod_only` marks Redis-worker tests, `auth_only` the
  JWT-mock suite. `e2e/multi_instance/` is manual-only.
- Mock at the driver layer, not SQLAlchemy, when bypassing SQLAlchemy.

## API compatibility (STRICT)

This server speaks the Agent Protocol so the LangGraph SDK, Agent Chat UI and LangGraph
Studio work against it unchanged. A request field that is accepted and quietly ignored is
the compatibility bug that hurts most: the client sees success and the behaviour it asked
for never happens.

- **Every field the SDK can send either changes behaviour or returns 422.** Never accept a
  field and ignore it. Not implemented yet? Declare the field and reject any value that
  differs from current behaviour with a clear error.
- **One exception: fields that configure a system outside this server.** A field whose only
  effect is on a LangSmith-side service (e.g. `langsmith_tracer`, `feedback_keys`) may be
  inert, but it must be declared and listed in `DOCUMENTED_NOOP_KEYS` in
  `tests/unit/test_usecase/test_event_streaming/test_spec_params.py`. `stream_resumable` is
  also accepted without effect: replay is always on, so both values already behave the same.
  Nothing else may be inert.
- **Declare accepted keys.** Request models list every SDK field; the run and cron models log
  undeclared keys at warning level (`warn_unknown_keys` in `domain/runs.py`). Agent Protocol
  v2 handlers keep an explicit key set (`RUN_START_KEYS`, `INPUT_RESPOND_KEYS` in
  `usecase/streaming/v2/commands.py`) and log unknown keys at warning level. Do not use
  `extra="forbid"` on request models: the Python SDK always sends default-valued booleans, so
  a new SDK field would break every client.
- **Pin the contract with a drift test.** `test_spec_params.py` vendors the protocol param
  shapes and asserts the handler key sets cover them;
  `tests/unit/test_domain/test_run_cron_sdk_drift.py` calls the installed SDK with every
  argument set and asserts each body key it sends for a run or a cron is a declared model
  field; `_SPEC_TUPLES` in `tests/unit/test_auth/test_registry.py` does the same for route
  authorization. A new SDK field must fail CI, not reach a user.
- **Match public names and defaults.** Config keys, env vars and enum values follow the
  public LangGraph Platform docs where one exists, so users can move between deployments
  without changing payloads.

## Conventions inherited from upstream (keep them)

- **Type annotations on everything** — every parameter and return type, `X | None` syntax.
- Absolute imports (`agent_server.*`), always at the top of the file.
- Guard clauses and early returns; specific exceptions only; never swallow.
- No mutable default arguments; 5+ parameters → keyword-only.
- Tenant-scoped DB access must filter `user_id == user.identity` in the WHERE clause —
  `@auth.on` handlers are default-allow.
- Secrets only in `.env`; never log tokens/passwords.
