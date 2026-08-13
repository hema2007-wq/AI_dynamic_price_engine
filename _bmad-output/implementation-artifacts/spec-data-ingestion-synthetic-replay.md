---
title: 'Data Ingestion, Synthetic SKU/Pricing Layer, & Live Replay Engine'
type: 'feature'
created: '2026-08-13'
status: 'ready-for-dev'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md', '{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The project has no data layer yet — no ingested demand signal, no SKU/price/cost to price against, and no way to simulate a live feed. Nothing downstream (forecasting, agents, guardrails, dashboard) can be built or demoed without it.

**Approach:** Ingest the real Rossmann Store Sales dataset into a canonical Location × time schema, generate a disclosed synthetic SKU/price/cost layer on top per the addendum's documented algorithm, and build a timed Replay Engine that emits the combined dataset as if arriving live. Implements PRD FR-1, FR-2, FR-3.

## Boundaries & Constraints

**Always:**
- Every ingested/generated field is tagged `source: real | synthetic` (PRD §5).
- Per-SKU quantity split sums to that Location's real daily `Sales` within ±2% (FR-2).
- Injected per-SKU price variation is statistically independent of that SKU's demand-shock noise term, by construction (FR-2, addendum step 4).
- Closed-store days (`Open=0`) and rows missing `Sales`/`Customers` are excluded from training with a reported count, never silently dropped (FR-1).

**Ask First:** Any deviation from the addendum's documented synthesis algorithm (category list, weighting, price-variation formula) that would change its output shape.

**Never:** Do not fabricate demand unlinked to real `Sales`. Do not ingest any dataset other than Rossmann `train.csv`/`store.csv`. Do not build the FastAPI/agents/dashboard layers here — later specs (PRD §4.2+).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Normal ingestion | Valid train.csv + store.csv rows | Rows land in Location × time schema, `source=real` | N/A |
| Closed store day | Row with `Open=0` | Excluded from training set | Excluded-row count logged, not silently dropped |
| Missing critical field | Row with null `Sales` or `Customers` | Excluded | Excluded-row count logged |
| SKU synthesis for a Location | Location with real daily `Sales = X` | 8–12 SKUs generated; per-SKU quantities sum to X within ±2% | Raise if split diverges beyond tolerance |
| Replay control | Configured speed N; pause/resume/reset called | Rows emit in original date order at speed N; pause/resume/reset all work | N/A |

</frozen-after-approval>

## Code Map

- `_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md` -- FR-1/FR-2/FR-3 source of truth (read-only)
- `_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md` -- exact synthesis algorithm + Rossmann field list (read-only)
- `backend/app/models.py` -- NEW: `Location`, `SKU`, `DailyRecord` ORM models, `source` column on every real/synthetic field
- `backend/app/db.py` -- NEW: SQLAlchemy engine/session, `create_all`
- `backend/app/config.py` -- NEW: settings (DB URL, raw-data dir, replay speed)
- `backend/app/ingest.py` -- NEW: FR-1
- `backend/app/synthesize.py` -- NEW: FR-2
- `backend/app/replay.py` -- NEW: FR-3
- `backend/data/raw/` -- user-provided Kaggle CSVs live here (gitignored, not committed)

## Tasks & Acceptance

**Execution:**
- [ ] `backend/pyproject.toml` -- add deps (sqlalchemy, pandas, numpy, python-dotenv, pytest) -- establishes the Python project
- [ ] `backend/app/config.py` -- DB_URL (default sqlite file), RAW_DATA_DIR, REPLAY_SPEED settings -- centralizes config, Postgres-swappable via env var
- [ ] `backend/app/db.py` -- engine/session setup, `create_all` -- DB access layer
- [ ] `backend/app/models.py` -- `Location`, `SKU`, `DailyRecord` tables with `source` column -- canonical schema per PRD Glossary
- [ ] `backend/app/ingest.py` -- parse train.csv+store.csv, normalize, exclude+count closed/missing rows -- FR-1
- [ ] `backend/app/synthesize.py` -- SKU catalog, price/cost, quantity split (±2%), independent price-variation injection -- FR-2, per addendum algorithm
- [ ] `backend/app/replay.py` -- emit rows in date order at configurable speed; pause/resume/reset -- FR-3
- [ ] `backend/tests/fixtures/mini_train.csv`, `mini_store.csv` -- NEW ~10-row fixture, 2-3 stores -- enables testing without the full Kaggle download
- [ ] `backend/tests/test_ingest.py`, `test_synthesize.py`, `test_replay.py` -- unit tests covering the I/O matrix -- verifies FR-1/2/3 consequences
- [ ] `.gitignore` -- exclude `backend/data/raw/*.csv`, venv, `__pycache__` -- keeps the large real dataset out of git

**Acceptance Criteria:**
- Given the mini fixture CSVs, when `ingest.py` runs, then every row is queryable by Location and date, and closed/missing rows are excluded with a reported count.
- Given ingested fixture data, when `synthesize.py` runs for a Location, then its SKUs' quantities sum to that Location's real daily `Sales` within ±2%, and every field carries `source: real|synthetic`.
- Given synthesized data, when `replay.py` runs at a configured speed, then rows emit in original date order, and pause/resume/reset each work as called.

## Design Notes

Use SQLAlchemy with SQLite for local dev/testing (file-based, zero setup); `DB_URL` is env-configurable so swapping to the addendum's recommended Postgres for deployment is a config change, not a rewrite. Real Kaggle CSVs are not committed (size + license) — the user downloads and places them under `backend/data/raw/`; the test suite runs against a small hand-written fixture instead so it never depends on that download. The synthesis algorithm (category list, weighting, price-variation formula) follows `addendum.md`'s "Synthetic SKU / price / cost layer" section exactly — implement it as documented there, don't reinvent it.

## Verification

**Commands:**
- `cd backend && pip install -e .` -- expected: installs cleanly
- `pytest backend/tests -v` -- expected: all tests pass, covering the I/O matrix scenarios above

**Manual checks (if no CLI):**
- Place the real Rossmann `train.csv`/`store.csv` under `backend/data/raw/`, run ingestion then synthesis, and confirm the resulting row counts are in the expected range (store-days × SKU-catalog size).
