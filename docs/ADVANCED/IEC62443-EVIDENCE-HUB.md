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

## REST Surface

The backend exposes a lightweight staging API:

- `POST /api/evidence-hub/normalise` is the primary agentic path. It accepts
  arbitrary text/data, stages Evidence/Asset/Zone/Risk/FR normalisations with
  confidence and citation, auto-accepts low-risk high-confidence evidence
  records, and returns an at-a-glance review packet for consequential mappings.
- `POST /api/evidence-hub/nodes` proposes a fluid semantic node.
- `POST /api/evidence-hub/edges` proposes a fluid semantic edge.
- `POST /api/evidence-hub/intake` accepts a manual Evidence item from the
  React Evidence tab and links it to FRs/assets. This is a fallback/assist path,
  not the main product workflow.
- `POST /api/evidence-hub/accept/{item_id}` crystallises a proposed node or
  edge as accepted.
- `POST /api/evidence-hub/governance/review` applies the conflict-governance
  policy and returns both an at-a-glance summary and detailed decisions.
- `POST /api/evidence-hub/governance/resolve/{item_id}` stamps reviewer
  decisions (`accept`, `reject`, `edit`, or `not_assessed`) with provenance.
- `GET /api/evidence-hub/profiles` lists assessment profiles; `ibra_interim`
  is the v1 default and does not force SR/RE or SL-T.
- `GET /api/evidence-hub/deliverables?profile_id=ibra_interim` generates the
  five IBRA artifacts from the semantic graph.
- `POST /api/evidence-hub/conversation` answers stage-aware NL requests for
  ingestion review, mapping, conflict, gap, and Q&A surfaces.
- `GET /api/evidence-hub/fr-coverage/{fr_id}` returns evidence/risk coverage
  for an FR such as `FR5`.
- `GET /api/evidence-hub/provenance` filters staged items by source,
  submitted user, or semantic state.

Mutation routes require the same authenticated user dependency as ingestion.
Read routes are intended for analyst review and conversational retrieval.

The agentic normaliser has an injectable LLM path for deployments that attach
the configured LangChain chat model. Offline and test runs keep a deterministic
extractor so the server can still stage reviewable proposals without a live
provider key.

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
