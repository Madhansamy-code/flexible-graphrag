# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository layout

Three deployable parts plus shared infra:

- `flexible-graphrag/` — Python FastAPI backend (the core): the ingestion/search pipeline, REST API, all DB adapters, LLM factories.
- `flexible-graphrag-mcp/` — MCP server (`main.py`) wrapping the backend REST API for Claude Desktop / MCP clients. Does **not** import the backend directly.
- `flexible-graphrag-ui/` — three independent TypeScript frontends: `frontend-angular`, `frontend-react`, `frontend-vue`. All talk to the backend REST API; they share no code.
- `docker/` — modular docker-compose (`docker-compose.yaml` + `includes/*.yaml`); comment/uncomment includes to pick databases. `tests/` — pytest suite. `schemas/` — OWL/RDFS ontologies (referenced from `.env` as `../schemas/...`). `scripts/` — cleanup/setup utilities.

## Commands

Backend (run from `flexible-graphrag/`, Python 3.12–3.14, uses `uv`):

```bash
uv pip install -e .                 # install (add extras, e.g. ".[langchain]"; see pyproject.toml)
cp env-sample.txt .env              # then set OPENAI_API_KEY etc.
flexible-graphrag                   # start API on :8000 (console entry = start:main)
python -m start                     # equivalent
```

Tests (run from repo root; `pytest.ini` sets `testpaths = tests`):

```bash
python -m pytest tests/ -v                                   # unit tests (mocked, no live services)
python tests/run_tests.py --bm25-only                        # convenience runner
python -m pytest tests/ -m bm25                              # by marker (bm25, unit, integration, slow, graph, rdf, vector, ai_qa, ...)
python -m pytest tests/test_bm25_integration.py::TestBM25Configuration::test_bm25_default_configuration   # single test
```

Integration/E2E tests (`tests/integration/`) hit a **live backend** at `http://localhost:8000` and most call the LLM (ingest does KG extraction, so they cost money). They are driven by `.env` override profiles in `env_profiles.py`:

```bash
python tests/integration/run_profile.py        # start backend w/ a profile, run, stop
python tests/integration/run_all_profiles.py   # iterate all backend combinations (CI)
```

Frontends (run inside each `flexible-graphrag-ui/frontend-*`): `npm run dev` (Vite for React/Vue, `ng serve` for Angular), `npm run build`. React lint: `npm run lint`.

MCP server (from `flexible-graphrag-mcp/`): `python main.py` — HTTP transport for debugging, stdio for production; requires the backend running.

## Architecture

**Hybrid GraphRAG pipeline.** Documents from 13 data sources are parsed (Docling default, or LlamaParse cloud), chunked, optionally KG-extracted into a property graph and/or RDF store, embedded into a vector store, and indexed for full-text search. Queries fuse results across vector + full-text + property-graph (GraphRAG) + RDF/SPARQL retrievers. The whole stack is **config-driven via environment variables** — there is no hardcoded database or provider choice.

**Backend entry points.** `main.py` is the FastAPI app (REST endpoints `/api/ingest`, `/api/upload`, `/api/search`, `/api/query`, sync endpoints; async background tasks with progress). `start.py` boots uvicorn. `backend.py` (`get_backend`) is the request-handling layer between the API and the search system.

**`HybridSearchSystem` facade** (`hybrid_system.py`) is the single public entry to the search system. It holds shared state (stores, indexes, retriever) and delegates to component packages — read these to understand a stage rather than the facade:
- `process/` — `document_processor.py`, `kg_extractor.py`, `node_pipeline.py` (parse, chunk, extract).
- `stores/` — `index_manager.py` (`setup_databases`, `initialize_indexes`, `persist_indexes`), `rdf_manager.py`.
- `ingest/` — `ingest_from_files.py`, `ingest_from_text.py`, `ingest_from_source.py`, plus per-target writers (`update_pg_graph.py`, `update_rdf_graph.py`, `update_vector.py`, `update_search.py`).
- `retriever_setup.py` — assembles the fusion retriever. `query_engine.py` — `search()` and `get_query_engine()`. `schema_manager.py` — KG extractor schema/ontology.

**Dual framework (LlamaIndex + LangChain) is the central design axis.** LlamaIndex is the default for every pipeline stage; LangChain can be selected **per stage** via env pickers (`GRAPH_BACKEND`, `VECTOR_BACKEND`, `SEARCH_BACKEND`, `CHUNKER_BACKEND`, `KG_EXTRACTOR_BACKEND`, `RETRIEVAL_FUSION`). Implementations are split accordingly into `llamaindex/` and `langchain/` sub-packages, unified behind the `adapters/` layer. Some stores force a framework (LangChain-only: ArangoDB, Apache AGE, HugeGraph, SurrealDB, TigerGraph, Cosmos Gremlin; LlamaIndex-only: Google Cloud Spanner). Data-source *reading* is LlamaIndex-only.

**Factories are a back-compat facade.** `factories.py` (`LLMFactory`, `DatabaseFactory`) re-exports thin wrappers; the real construction lives in `llamaindex/{llm,vector,search,graph}/*_factory.py` and the `adapters/` layer. Add new providers/stores there, not in `factories.py`.

**Configuration.** `config.py` (`Settings`, a pydantic-settings model, ~1300 lines) is the source of truth for all env vars, enums (`DataSourceType`, `LLMProvider`, `VectorDBType`, `PropertyGraphType`, `GraphDBType`, `SearchDBType`), and the per-DB `*_CONFIG` JSON blobs. Check `config.py` and `env-sample.txt` before adding any new setting.

**Data sources** live in `sources/` (one module per source: `filesystem.py`, `alfresco.py`, `s3.py`, `sharepoint.py`, `web.py`, `youtube.py`, …) over a common `base.py`.

**Incremental auto-sync** (`incremental_system.py` + `incremental_updates/`) tracks per-document state in PostgreSQL (`ENABLE_INCREMENTAL_UPDATES=true`, `POSTGRES_INCREMENTAL_URL`). Event-driven streams plus a polling fallback detect add/modify/delete and keep vector/search/graph stores synchronized. `post_ingestion_state.py` records ingest results.

**RDF/ontology path** (`rdf/`) is framework-independent: OWL/RDFS ontologies guide KG extraction into either property-graph or RDF stores; `unified_query_engine.py` and `sparql_property_graph_wrapper.py` fuse SPARQL retrieval with the other retrievers.

**Observability** (`observability/`) is optional OpenTelemetry instrumentation (`ENABLE_OBSERVABILITY`), with Prometheus/Jaeger/Grafana wiring.

## Conventions worth knowing

- **Python 3.14 caveats are handled in `main.py`**: `nest_asyncio.apply` is neutralised on 3.14+ (it breaks asyncio shutdown / `current_task()`), and the event-loop policy is set explicitly. Don't reintroduce an unconditional `nest_asyncio.apply()`.
- Switching embedding models requires deleting existing vector indexes (dimensions differ by provider) — see `docs/DATABASES/VECTOR-DATABASES/VECTOR-DIMENSIONS.md`.
- `factories.py` and `hybrid_system.py` are deliberately thin facades. New logic belongs in the component sub-packages they delegate to.
- Extensive docs live under `docs/` (DATABASES, DATA-SOURCES, LLM, ADVANCED/LANGCHAIN) and the full `README.md`; `CHANGELOG.md` is large and detailed.

<!-- gitnexus:start -->
# GitNexus — Code Intelligence

This project is indexed by GitNexus as **flexible-graphrag** (12745 symbols, 20593 relationships, 195 execution flows). Use the GitNexus MCP tools to understand code, assess impact, and navigate safely.

> If any GitNexus tool warns the index is stale, run `npx gitnexus analyze` in terminal first.

## Always Do

- **MUST run impact analysis before editing any symbol.** Before modifying a function, class, or method, run `gitnexus_impact({target: "symbolName", direction: "upstream"})` and report the blast radius (direct callers, affected processes, risk level) to the user.
- **MUST run `gitnexus_detect_changes()` before committing** to verify your changes only affect expected symbols and execution flows.
- **MUST warn the user** if impact analysis returns HIGH or CRITICAL risk before proceeding with edits.
- When exploring unfamiliar code, use `gitnexus_query({query: "concept"})` to find execution flows instead of grepping. It returns process-grouped results ranked by relevance.
- When you need full context on a specific symbol — callers, callees, which execution flows it participates in — use `gitnexus_context({name: "symbolName"})`.

## Never Do

- NEVER edit a function, class, or method without first running `gitnexus_impact` on it.
- NEVER ignore HIGH or CRITICAL risk warnings from impact analysis.
- NEVER rename symbols with find-and-replace — use `gitnexus_rename` which understands the call graph.
- NEVER commit changes without running `gitnexus_detect_changes()` to check affected scope.

## Resources

| Resource | Use for |
|----------|---------|
| `gitnexus://repo/flexible-graphrag/context` | Codebase overview, check index freshness |
| `gitnexus://repo/flexible-graphrag/clusters` | All functional areas |
| `gitnexus://repo/flexible-graphrag/processes` | All execution flows |
| `gitnexus://repo/flexible-graphrag/process/{name}` | Step-by-step execution trace |

## CLI

| Task | Read this skill file |
|------|---------------------|
| Understand architecture / "How does X work?" | `.claude/skills/gitnexus/gitnexus-exploring/SKILL.md` |
| Blast radius / "What breaks if I change X?" | `.claude/skills/gitnexus/gitnexus-impact-analysis/SKILL.md` |
| Trace bugs / "Why is X failing?" | `.claude/skills/gitnexus/gitnexus-debugging/SKILL.md` |
| Rename / extract / split / refactor | `.claude/skills/gitnexus/gitnexus-refactoring/SKILL.md` |
| Tools, resources, schema reference | `.claude/skills/gitnexus/gitnexus-guide/SKILL.md` |
| Index, status, clean, wiki CLI commands | `.claude/skills/gitnexus/gitnexus-cli/SKILL.md` |

<!-- gitnexus:end -->


<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:7510c1e2 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/SYNC_CONCEPTS.md for details and anti-patterns.

## Session Completion

**When ending a work session**, you MUST complete ALL steps below. Work is NOT complete until `git push` succeeds.

**MANDATORY WORKFLOW:**

1. **File issues for remaining work** - Create issues for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **PUSH TO REMOTE** - This is MANDATORY:
   ```bash
   git pull --rebase
   git push
   git status  # MUST show "up to date with origin"
   ```
5. **Clean up** - Clear stashes, prune remote branches
6. **Verify** - All changes committed AND pushed
7. **Hand off** - Provide context for next session

**CRITICAL RULES:**
- Work is NOT complete until `git push` succeeds
- NEVER stop before pushing - that leaves work stranded locally
- NEVER say "ready to push when you are" - YOU must push
- If push fails, resolve and retry until it succeeds
<!-- END BEADS INTEGRATION -->
