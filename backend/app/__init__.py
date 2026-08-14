"""CDC backend: Rossmann ingestion, synthetic SKU/pricing layer, and replay engine.

Scope of this package (per spec-data-ingestion-synthetic-replay.md):
- ingest.py    -- FR-1: Rossmann dataset ingestion and normalization
- synthesize.py -- FR-2: synthetic SKU catalog / price / cost / quantity-split layer
- replay.py    -- FR-3: timed replay of the combined real + synthetic dataset

FastAPI, agents, MCP servers, and the dashboard are explicitly out of scope
here and belong to later specs (PRD §4.2+).
"""
