# IEC 62443 Evidence Hub Foundations

Flexible GraphRAG includes a shallow IEC 62443 reference layer for OT cyber
evidence collection and assessment workflows. The reference ontology lives at
`schemas/iec62443_reference_ontology.ttl` and is loaded by default through the
existing RDF/ontology system.

## Reference Layer

The ontology models reusable reference concepts only:

- FR1 through FR7 as foundational requirement classes.
- IEC 62443-2-1 style governance concepts such as policy, risk management,
  asset management, incident response, change management, and recovery.
- Lightweight role classes: asset owner, operator/maintainer, integrator, and
  product supplier.
- IEC 62443-3-2 style risk-process concepts: zone, conduit, threat scenario,
  security level, and risk assessment.

This layer is engagement-agnostic. Customer documents, evidence artifacts, and
human confirmations should be stored as project data that links toward these
reference concepts.

The TTL stores taxonomy and our own paraphrased descriptions. Do not add
verbatim copyrighted IEC/ISA standard text to this repository.

## Configuration

```env
IEC62443_REFERENCE_ONTOLOGY_ENABLED=true
# IEC62443_REFERENCE_ONTOLOGY_PATH=../schemas/iec62443_reference_ontology.ttl

# Agentic evidence runtime is dark-launch by default.
EVIDENCE_HUB_AGENTIC_ENABLED=false
EVIDENCE_HUB_RUNTIME_STORE=data/evidence_hub_runtime.json
```

The built-in path is resolved from the backend package when no override is set.
You can still use `USE_ONTOLOGY`, `ONTOLOGY_PATH`, `ONTOLOGY_PATHS`, or
`ONTOLOGY_DIR` for other schemas; the 62443 reference file is appended to the
same `OntologyManager` instance.

## User Attribution

Mutating REST actions require an authenticated user by default. The React app
has a lightweight login flow that sends:

- `X-FGR-User-Id`
- `X-FGR-User-Role`

Supported v1 roles are `admin`, `analyst`, `sme_contributor`, and `reviewer`.
Ingest responses and processing records expose `submitted_by`,
`submitted_by_role`, and `submitted_at`; source documents also receive this
metadata so the provenance layer can create evidence records later.

## Fluid Semantic Layer

The project semantic layer is separate from the reusable 62443 reference layer.
It is encoded in `schemas/evidence_hub_semantic_ontology.ttl` and backed by the
`evidence_hub` Python package.

Core project concepts are `Evidence`, `Asset`, `Zone`, `Conduit`, and `Risk`.
They can link toward 62443 FR classes through `relatesToFR`, but the Python
layer also accepts sparse and customer-specific node/edge types. This is
intentional: customer terminology should be absorbed as proposed graph
structure, not rejected because a relational schema lacks a column.

Semantic items carry `semantic_state` values such as `proposed`, `accepted`,
`rejected`, or `not_assessed`. Agent-written nodes and edges should start as
proposed; human-confirmed or high-confidence policy-accepted items are
crystallised to accepted.

## Provenance And Crystallisation

Submitted documents, extracted entities, and extracted relations carry:

- `source`
- `submitted_by`
- `submitted_by_role`
- `received_at`
- `origin_ref`
- optional `confidence`
- optional `citation`

Accepted items additionally carry:

- `semantic_state=accepted`
- `accepted=true`
- `confirmed_by`
- `confirmed_at`

This is provenance, not audit-grade immutable lineage. Content hashing remains a
deduplication tool; the evidence hub does not create a version-history system in
v1.

## Agentic Evidence Runtime

The primary agentic path is the durable agentic evidence runtime. It is a
runtime, not a separate platform: normal ingestion can emit an
`EvidenceSourceEvent`, the runtime executes registered agent skills, and every
run, checkpoint, evidence assertion, source excerpt, review item, and review
packet is stored in the repository configured by `EVIDENCE_HUB_RUNTIME_STORE`.

Terminology:

- Agent skill: a deterministic or LLM-backed callable such as classifier,
  extractor, source verifier, governor, or review packager.
- Evidence assertion: a staged claim about a node or relationship.
- Source excerpt: the cited text span that supports an assertion.
- Review item: a human decision unit for one or more assertions.
- Review packet: the at-a-glance packet emitted for a run.
- Checkpoint: a persisted `AgentStep`.
- Run: a persisted `AgentRun` for one source event.

The runtime auto-accepts only low-risk verifier-backed bookkeeping assertions.
FR mappings, risk assertions, topology/conduit assertions, treatment claims,
and low-confidence assertions remain human-in-the-loop review items.

## Runtime API Examples

Disabled ingest keeps the existing response contract:

```bash
curl -X POST http://localhost:8000/api/ingest-text \
  -H 'X-FGR-User-Id: analyst1' \
  -H 'X-FGR-User-Role: analyst' \
  -H 'Content-Type: application/json' \
  -d '{"content":"Asset PLC-1 supports FR5.","source_name":"fixture.txt"}'
```

Enable dark-launch runtime creation:

```bash
EVIDENCE_HUB_AGENTIC_ENABLED=true
EVIDENCE_HUB_RUNTIME_STORE=data/evidence_hub_runtime.json
```

When enabled, `/api/ingest` and `/api/ingest-text` add an
`evidence_runtime` object with `run_id`, `review_packet_id`, and
`at_a_glance`. The original `processing_id` and status flow are preserved.

Inspect runtime state:

```bash
curl http://localhost:8000/api/evidence-hub/runtime/runs \
  -H 'X-FGR-User-Id: analyst1' \
  -H 'X-FGR-User-Role: analyst'

curl http://localhost:8000/api/evidence-hub/runtime/review-queue \
  -H 'X-FGR-User-Id: analyst1' \
  -H 'X-FGR-User-Role: analyst'

curl http://localhost:8000/api/evidence-hub/runtime/review-items/review-id \
  -H 'X-FGR-User-Id: analyst1' \
  -H 'X-FGR-User-Role: analyst'
```

Resolve a review item:

```bash
curl -X POST http://localhost:8000/api/evidence-hub/runtime/review-items/review-id/resolve \
  -H 'X-FGR-User-Id: reviewer1' \
  -H 'X-FGR-User-Role: reviewer' \
  -H 'Content-Type: application/json' \
  -d '{"action":"accept","reason":"source excerpt checked"}'
```

Retrieve a source excerpt:

```bash
curl http://localhost:8000/api/evidence-hub/runtime/source-excerpts/excerpt-id \
  -H 'X-FGR-User-Id: analyst1' \
  -H 'X-FGR-User-Role: analyst'
```

## Legacy Staging API

The earlier fluid semantic endpoints remain available as assist/fallback
surfaces:

- `POST /api/evidence-hub/normalise` stages proposed semantic items from text.
- `POST /api/evidence-hub/nodes` proposes a fluid semantic node.
- `POST /api/evidence-hub/edges` proposes a fluid semantic edge.
- `POST /api/evidence-hub/intake` accepts manual Evidence from the React
  Evidence tab and links it to FRs/assets.
- `POST /api/evidence-hub/accept/{item_id}` crystallises a proposed item.
- `POST /api/evidence-hub/governance/review` returns conflict-governance
  summary and details.
- `POST /api/evidence-hub/governance/resolve/{item_id}` stamps reviewer
  decisions (`accept`, `reject`, `edit`, or `not_assessed`) with provenance.
- `GET /api/evidence-hub/profiles` lists assessment profiles.
- `GET /api/evidence-hub/deliverables?profile_id=ibra_interim` generates the
  five IBRA artifacts from the semantic graph.
- `POST /api/evidence-hub/conversation` answers stage-aware NL requests.
- `GET /api/evidence-hub/fr-coverage/{fr_id}` returns FR coverage.
- `GET /api/evidence-hub/provenance` filters staged items by provenance.

Mutation and provenance-bearing read routes require authentication. Review
decisions require `reviewer` or `admin`; caller-supplied `confirmed_by` values
are ignored in favour of the authenticated user.

## Conflict Governance

Accepted facts are never silently overwritten. If a later upload, manual intake,
or agent proposal uses an existing node or edge ID, the semantic layer creates a
separate proposal item. The governance policy then:

- fills blank fields from high-confidence cited evidence,
- merges provenance for same-value assertions,
- flags conflicting values and relationship changes for review,
- keeps topology, FR mapping, risk-impacting, and low-confidence changes in the
  review queue,
- returns both summary counts for fast HIL and detailed old/new/citation data
  for drill-down.

## IBRA Deliverables

The IBRA generator emits structured artifacts from the graph:

- OT Cyber Risk Register
- Vulnerability Analysis Register
- Major Residual Risk Treatment Memo
- Interim Architecture Risk View
- Roadmap to Full IEC 62443

Entries include evidence references and provenance where the graph contains
supporting links. Under `ibra_interim`, generated artifacts automatically carry
the documentation-led, non-intrusive, no-VAPT caveat and avoid SR/RE or SL-T
claims.

For bearer-token deployments, configure users in environment variables and
disable local/trusted-header modes:

```env
AUTH_ENABLED=true
AUTH_ALLOW_LOCAL_LOGIN=false
AUTH_ALLOW_TRUSTED_HEADERS=false
AUTH_USERS_JSON=[{"token":"replace-with-secret-token","user_id":"reviewer1","role":"reviewer"}]
```

Never commit real tokens or `.env` files.
