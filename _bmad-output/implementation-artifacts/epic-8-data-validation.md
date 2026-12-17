---
epic: 8
title: Data Validation (F-6)
status: pending
stories: 2
depends_on: [epic-7]
frs: [FR-6.1, FR-6.2, FR-6.3, FR-6.4, FR-6.5]
---

# Epic 8 — Data Validation (F-6)

> Implements the VALIDATE → COMPLETE pipeline stages. Post-migration parity validation (row counts + spot-check sampling). Validation report generation (JSON + PDF). `/validation` route. ER diagram export (SVG, PNG, interactive HTML).

---

## Story 8.1 — Validator Service + VALIDATE Node + Report Generator

**Status:** pending
**Deliverable:** After migration completes, VALIDATE stage runs automatically. `validator.py` checks row count parity and spot-checks 50 samples per index. Report generated as JSON and PDF, downloadable.

### Validation Checks

**Row Count Parity (FR-6.1)**
```
For each migrated Elasticsearch index:
  SQL Server: SELECT COUNT(*) FROM {source_tables_for_index}
  Elasticsearch: GET /{index_name}/_count
  
  PASS: counts match (± 0)
  FAIL: counts differ → discrepancy recorded with delta
```

**Spot-Check Sampling (FR-6.2)**
```
For each index:
  1. Randomly sample N records from SQL Server (default N=50, configurable)
  2. For each sampled record:
     a. Look up document in Elasticsearch by _id ({table}_{pk})
     b. Compare field values: SQL Server → ES field mapping
  
  PASS: all field values match
  FAIL: record missing or field values differ → detail logged
```

### ValidationReport Structure

```python
class IndexValidationResult(BaseModel):
    index_name: str
    source_tables: list[str]
    sql_row_count: int
    es_doc_count: int
    count_match: bool
    spot_check_total: int
    spot_check_passed: int
    spot_check_failed: int
    discrepancies: list[dict]   # [{pk, field, sql_value, es_value}]

class ValidationReport(BaseModel):
    session_id: str
    generated_at: datetime        # ISO 8601 UTC
    overall_pass: bool
    total_indexes: int
    indexes_passed: int
    indexes_failed: int
    total_rows_validated: int
    spot_check_sample_size: int
    results: list[IndexValidationResult]
```

### Tasks

- [ ] Write `services/validator.py`:
  - `validate_all(session_id, approved_mappings, es_client, sql_session) -> ValidationReport`
  - Per-index row count comparison: SQL COUNT vs ES `_count` API
  - Spot-check: random sample from SQL Server (`ORDER BY NEWID()`); lookup in ES by `_id`; compare fields per approved mapping
  - Configurable spot-check sample size (default 50 per index, from `Settings.SPOT_CHECK_SAMPLE_SIZE`)
  - `discrepancies` list: records all mismatches with `pk`, `field`, `sql_value`, `es_value`
- [ ] Write `services/report_generator.py`:
  - `generate_json(report: ValidationReport) -> str`: serialize to JSON (ISO 8601 UTC dates)
  - `generate_pdf(report: ValidationReport) -> bytes`: PDF via `reportlab` — summary table, per-index accordion, discrepancy table
  - Filename format: `validation-report-{ISO_TIMESTAMP}.json` / `.pdf`
- [ ] Implement `agents/nodes/validate.py` — replace stub:
  - Emit `pipeline:stage_changed("VALIDATE")`
  - Call `validator.validate_all()` in background
  - On completion: store report; emit `pipeline:stage_changed("COMPLETE")` if `overall_pass=True`
  - If failures found: emit `migration:error` per discrepancy; stage stays at VALIDATE pending Developer review
- [ ] Implement `agents/nodes/complete.py` — replace stub:
  - Emit `pipeline:stage_changed("COMPLETE")` (if not already emitted by validate_node)
  - Mark session as complete in `app.db`
  - Remove active review token (Tech Lead link expires)
- [ ] Wire `GET /api/validation/report`: return cached `ValidationReport` JSON
- [ ] Wire `GET /api/validation/report/export?format=json|pdf`:
  - `format=json`: return JSON file download; `Content-Disposition: attachment; filename="validation-report-...json"`
  - `format=pdf`: return PDF binary; `Content-Type: application/pdf`
- [ ] Write `tests/services/test_validator.py`:
  - Mock SQL Server + Elasticsearch
  - Test count parity pass (matching counts)
  - Test count parity fail (mismatched counts → discrepancy recorded)
  - Test spot-check pass (all samples found and matching)
  - Test spot-check fail (missing document → discrepancy recorded)

### Files Created

```
backend/app/services/validator.py
backend/app/services/report_generator.py
backend/app/agents/nodes/validate.py   (stub → full)
backend/app/agents/nodes/complete.py   (stub → full)
backend/tests/services/test_validator.py
```

### Acceptance Criteria

- Validator catches count mismatches between SQL Server and Elasticsearch
- Spot-check samples 50 records per index (default); verifies field values
- Discrepancies recorded with field-level detail (pk, field, sql_value, es_value)
- Report exports as valid JSON and PDF
- PDF contains summary table, per-index results, discrepancy table
- All validator tests pass
- COMPLETE node removes active review token

---

## Story 8.2 — Validation Report Page + ER Diagram Export

**Status:** pending
**Deliverable:** `/validation` route displays the full validation report with per-index accordion, discrepancy highlighting, and export buttons. ER diagram export (SVG, PNG, interactive HTML) from ER diagram panel.

### Validation Report Page Layout

```
┌────────────────────────────────────────────────────────────┐
│  [✓ All Passed | ✗ N Failed]  38 indexes · 12.4M rows    │
│  Spot-check: 1,900 of 1,900 passed  [Export JSON] [Export PDF] │
├────────────────────────────────────────────────────────────┤
│  ▶ orders          [✓ Passed]                              │
│  ▶ order_items     [✓ Passed]                              │
│  ▼ customer_orders [✗ Failed]   ← expanded                │
│    │ SQL rows: 48,291  ·  ES docs: 48,289  ·  Delta: -2   │
│    │ Spot-check: 49/50 passed                             │
│    │ Discrepancy: pk=12847  field=email  …                │
│  ▶ products        [✓ Passed]                             │
└────────────────────────────────────────────────────────────┘
```

### Accordion Behavior

- All accordions collapsed by default
- Each row shows: index name + pass/fail badge
- Expanded: SQL row count | ES doc count | delta | spot-check summary | discrepancy list
- Discrepancy rows: `--color-danger` left border; field-level detail expandable
- **Read-only** — no editing

### Export Buttons

- "Export JSON" and "Export PDF": always visible in page header
- Immediate browser download on click; no confirmation needed (non-destructive)
- Filename includes ISO timestamp: `validation-report-2026-06-08T14-30-00Z.json`

### ER Diagram Export (FR-6.5)

Wired in Epic 3 backend (`/api/schema/er-diagram/export`). This story verifies the frontend export buttons in the ER diagram panel header trigger correct downloads:
- SVG → `er-diagram.svg`
- PNG → `er-diagram.png`
- Interactive HTML → `er-diagram.html` (standalone; no server required to view)

### Tasks

- [ ] Create `features/validation/` feature folder
- [ ] Write `features/validation/validation-report.component.ts`:
  - Load report from `GET /api/validation/report` on mount
  - Overall summary bar: pass/fail badge, total counts
  - Per-index accordion: Angular CDK Accordion; collapsed default
  - Discrepancy rows: `--color-danger` left border; detail expandable
  - Read-only (no inputs, no buttons except export)
- [ ] "Export JSON" button: `GET /api/validation/report/export?format=json` → browser download
- [ ] "Export PDF" button: `GET /api/validation/report/export?format=pdf` → browser download
- [ ] Add route: `{ path: 'validation', component: ValidationReportComponent }` in `app.routes.ts`
- [ ] Add "View Validation Report →" link in dashboard that appears after COMPLETE stage (driven by `PipelineService.currentStage === 'COMPLETE'`)
- [ ] Verify ER diagram export buttons (already wired in Story 3.4) correctly trigger backend export endpoints:
  - Test SVG download: correct `Content-Type: image/svg+xml`
  - Test PNG download: correct `Content-Type: image/png`
  - Test HTML download: standalone file (open without server; D3 runs correctly)
- [ ] Write `validation-report.component.spec.ts`

### Files Created

```
frontend/src/app/features/validation/
├── validation-report.component.ts
├── validation-report.component.html
├── validation-report.component.scss
└── validation-report.component.spec.ts
```

### Acceptance Criteria

- Validation report renders after VALIDATE stage completes
- Discrepancy rows highlighted with danger left border
- Both export formats download with correct filename and Content-Type
- ER diagram exports produce correct file types; HTML export standalone (no server needed)
- Per-index accordion: collapsed default; expands to show full detail
- "View Validation Report →" link appears in dashboard after COMPLETE stage
