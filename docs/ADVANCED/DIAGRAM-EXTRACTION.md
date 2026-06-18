# Diagram-Aware Extraction

Diagram extraction is an optional enrichment stage for network and engineering diagrams, applied to **PDF files and standalone image files** (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.webp`, `.bmp`). Enable it with `DIAGRAM_EXTRACTION_ENABLED=true` and install the optional dependencies with `.[diagram]`.

The stage runs after document parsing and before chunking. It classifies sources (PDF pages via PyMuPDF text/image density; a standalone image is treated as one diagram page), renders diagram pages (PDF pages via PyMuPDF, image files via Pillow), splits high-DPI renders into overlapping tiles, calls Claude vision for structured assets and links, reconciles tile outputs, and injects typed entities/relations through LlamaIndex node metadata. The normal text pipeline still runs.

The set of image extensions routed through vision is configurable via `DIAGRAM_EXTRACTION_IMAGE_EXTENSIONS` (JSON list). Standalone images have no embedded text layer, so their item confidence relies on the ontology-type match and verification voting rather than the page-text cross-check.

Use `schemas/diagram_asset_ontology.ttl` with `USE_ONTOLOGY=true` when you want ontology-guided extraction for `NetworkSwitch`, `CoreSwitch`, `TLC`, `TSS`, `Site`, `Zone`, and the `connects_to`, `uplinks_to`, and `located_at` relations.

Relevant settings are documented in `flexible-graphrag/env-sample.txt` under "Diagram-aware PDF extraction". Keep `DIAGRAM_EXTRACTION_QUERY_MIN_CONFIDENCE=null` unless you want search results carrying diagram confidence metadata filtered by a minimum score.
