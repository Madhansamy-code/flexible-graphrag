# Diagram-Aware Extraction

Diagram extraction is an optional PDF enrichment stage for network and engineering diagrams. Enable it with `DIAGRAM_EXTRACTION_ENABLED=true` and install the optional dependencies with `.[diagram]`.

The stage runs after document parsing and before chunking. It classifies PDF pages, renders diagram pages, splits high-DPI renders into overlapping tiles, calls Claude vision for structured assets and links, reconciles tile outputs, and injects typed entities/relations through LlamaIndex node metadata. The normal text pipeline still runs.

Use `schemas/diagram_asset_ontology.ttl` with `USE_ONTOLOGY=true` when you want ontology-guided extraction for `NetworkSwitch`, `CoreSwitch`, `TLC`, `TSS`, `Site`, `Zone`, and the `connects_to`, `uplinks_to`, and `located_at` relations.

Relevant settings are documented in `flexible-graphrag/env-sample.txt` under "Diagram-aware PDF extraction". Keep `DIAGRAM_EXTRACTION_QUERY_MIN_CONFIDENCE=null` unless you want search results carrying diagram confidence metadata filtered by a minimum score.
