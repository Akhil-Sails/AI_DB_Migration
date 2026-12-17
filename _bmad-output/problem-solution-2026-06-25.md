# Problem Solving Session: Nested Mapping Field Editing Needs a Schema-Constrained, Inline Editor

**Date:** 2026-06-25
**Problem Solver:** ram
**Problem Category:** Frontend UX / Data-Integrity Gap — Resolution Desk mapping review

---

## 🎯 PROBLEM DEFINITION

### Initial Problem Statement

On the mapping review screen, when a property's type is `nested` (indicating a sub-object or array of sub-objects), there is no way to expand it and see what sub-properties live inside, or to add/remove fields within that sub-object. The "Edit Fields" action that exists today opens a raw JSON textarea — the user can type anything, including misspelled or non-existent field names — with no scroll to view the complete mapping reasoning/preview.

### Refined Problem Statement

Today, editing any mapping that contains nested/object properties (the common case, not an edge case — most real schemas embed sub-entities like `product_category`, `product_model`, `customer_address`) routes through a raw JSON `<textarea>` with zero structure and zero validation. A user can type any field name, misspell it, or graft a column that doesn't belong to that sub-entity's actual source table, and the system accepts it as long as it parses as valid JSON. There is also no reliable scroll affordance to see the complete mapping (reasoning + full nested field list) once it grows long.

**Desired state:** the existing flattened mapping preview *becomes* the edit surface (no separate raw-JSON edit panel). Add/remove/modify operations are scoped per nested group. Adding a field inside a nested group offers a dropdown constrained to that specific sub-entity's real source columns — never free text. The panel scrolls properly so the full mapping, including all nested groups, is always reachable.

### Problem Context

- Part of Epic 14 "Resolution Desk" reimagination (`docs/epics/pending/epic-14-build-spec-resolution-desk.md`).
- Spec line 158 calls for `needs:'fields'` to open "the E6 field editor" (the older `features/review/components/field-editor` tree UI). The shipped implementation (`action-header.component.ts:39-46`) instead opens a raw JSON textarea, validated only as "parses to a JSON object."
- Sharper finding: **even the originally-specified E6 field editor would not fully close this gap.** Its field-name input is free text (`updateName`) and its type dropdown (`FIELD_TYPE_OPTIONS`) is generic — neither is constrained to the real columns of the sub-entity's actual source table (e.g., `SalesLT.ProductCategory`). This is a gap in both the shipped code and the originally-specified reuse target.
- The system already tracks field-to-source lineage per field (`evidence.details` — "used in N queries"), proving the data needed to constrain a dropdown already exists in the pipeline; it is just not surfaced as a selection constraint during editing.
- **Verified (advanced elicitation, Assumption Audit):** the dropdown's data source already exists server-side and does not need to be built. `backend/app/models/schemas.py:171-195` defines `PipelineMetadata { tables: list[TableMetadata] }`, each `TableMetadata` carrying `columns: list[ColumnMetadata]`, served live via `GET /api/schema/metadata?session_id=`. This is the same data already powering the ER diagram — it just needs to be consumed by the field editor, keyed to the source table named in each nested group's reasoning text (e.g., `SalesLT.ProductCategory` → `product_category`).
- Nested objects are the normal case for this migration's schemas, not a rare edge case (confirmed by user).
- **Risk surfaced (Second-Order Thinking):** a hard ban on free text would strand legitimate non-source-backed fields (e.g., a derived/computed field with no single backing column). The clean resolution reuses an already-existing model field — `MappingFieldType.evidence.is_heuristic` — as an explicit, visually-flagged escape hatch, rather than silently reintroducing free text.
- **Gap surfaced (Stakeholder Lens Rotation):** the Tech Lead adjudicator currently has no at-a-glance signal for whether a nested group is fully source-backed vs. contains heuristic fields — only a per-field expandable. The Resolution Desk's AI Copilot pane must also read whatever new structured edit state replaces the raw JSON, or it will describe stale data mid-edit.
- **Critical finding (Boundary & Edge Case Sweep):** `migration_engine.py:756-806` (`plan_to_es_mapping` / `props_for` / `lookup_props`) already resolves the exact source `table_name` for every nested node at every depth, recursively, with no ambiguity — one node always maps to exactly one table (never a blend/join). **But that `table_name` is discarded before the function returns** (`props_for`, line ~776-784) — the output `MappingFieldType` only ever carries `{"type", "properties", "evidence"}`, never the table identity. The only surviving trace of "which table backs this node" is prose inside the freeform `reasoning` paragraph, which is unparseable reliably and breaks if a group is renamed. **This means the real Task 0 of any fix is backend, not frontend:** thread `table_name` through into a persisted `source_table` field on `MappingFieldType` inside `plan_to_es_mapping`, before any dropdown can be built on the frontend. Also ruled out by this sweep: nested (`array`) vs `object` (`single`) types don't need different edit-semantics handling, since both just carry a `properties` schema.
- **Remaining edge case to design for:** when a nested node's source table has zero remaining unused columns (all already mapped), the "add field" dropdown must show an explicit empty state, not a blank/disabled control.

### Success Criteria

1. Raw JSON becomes view-only — never the primary edit surface.
2. The existing flattened preview table itself gains inline add/remove/modify, scoped per nested group.
3. Adding a field inside a nested group offers a dropdown of only that sub-entity's valid source columns (sourced from `GET /api/schema/metadata`, resolved via a new persisted `source_table` per node — see backend finding above) — never free-text entry by default.
4. The full mapping (parent + all nested groups) is reliably scrollable/visible, with no cutoff.
5. An explicit "no matching column — mark as heuristic" escape hatch exists for legitimate derived/computed fields, reusing `evidence.is_heuristic` rather than reverting to silent free text.
6. Each nested group shows an at-a-glance indicator (for the Tech Lead) of whether it is fully source-backed or contains heuristic fields.
7. The "add field" dropdown handles the zero-remaining-columns case with an explicit empty state.

---

## 🔍 DIAGNOSIS AND ROOT CAUSE ANALYSIS

### Problem Boundaries (Is/Is Not)

| Dimension | IS | IS NOT |
|---|---|---|
| **Where** | The Resolution Desk's "Edit Fields" panel for `mapping`-type exceptions containing `nested`/`object` properties | Flat (non-nested) mappings, which already display/edit fine without table-resolution complexity. The read-only diff/full-field-table view, which already renders nested children correctly. The older `features/review` route's `field-editor`, unused on this screen. |
| **When** | Every pre-approval review pass where a developer/Tech Lead needs to correct or extend a nested group — the common case | During LLM proposal generation (the propose/`migration_engine.py` table resolution is already correct internally). After approval (editing is closed off entirely once approved — purely a pre-approval-loop problem). |
| **Who** | Migration developers and Tech Leads inside the Resolution Desk | End users of the eventual ES-backed application — they never see this screen; their exposure is indirect (a bad edit here eventually corrupts migrated data), not direct screen exposure. |
| **What** | The *edit* surface is unstructured free text with no schema-derived guardrails; no reliable scroll affordance on the reasoning/preview panel | A correctness problem in the LLM's mapping logic, or a performance/scale problem — the upstream computation is already correct and structured. |

**Pattern:** this is a *lossy pipe*, not a missing capability. `migration_engine.py`'s `plan_to_es_mapping` computes the exact right `table_name` for every node, then discards it before returning (see Boundary Sweep finding, Problem Context). The `reasoning` paragraph re-states it as prose. The frontend, left with only prose plus an untyped JSON blob, has no structured anchor — so it falls back to the most unstructured input possible (a raw textarea) to make up for information that existed two hops upstream and was thrown away at each hop. Structure degrades monotonically across pipeline boundaries until the UI ends up asking the *user* to manually supply what the *system* already knew.

### Root Cause Analysis

**Method: Five Whys**

1. Why does Edit Fields open a raw JSON textarea? → `action-header.component.ts` implements one generic `needs:'fields'` handler that opens a textarea, validated only as "parses to a JSON object."
2. Why a generic textarea instead of the spec's "E6 field editor"? → Epic-14's Resolution Desk needed one universal handler across many exception types (mapping/code/validation); raw JSON is the simplest contract satisfying `POST /api/exceptions/{id}/resolve` without bespoke UI per type.
3. Why did that ship despite the spec explicitly naming the E6 editor? → Nothing enforces it — the action contract only checks that a `properties` object is sent; no test ties `needs:'fields'` to a required component, so a textarea silently satisfies the letter of the contract while violating its intent.
4. Why wouldn't the *correctly-wired* E6 editor have solved this anyway? → It only ever had `type` (generic dropdown) and `name` (free text) — never `table_name`. It was built for a flat display model, before there was data to constrain against.
5. Why was `table_name` never available to any frontend component? → `migration_engine.py`'s `plan_to_es_mapping()` treats `table_name` as a disposable local variable used only to look up columns for Elasticsearch's benefit. The wire contract (`MappingFieldType`) was scoped to "what ES needs" plus one later bolt-on (`evidence`) — never re-scoped for "what an editable review UI needs."

**Root cause:** `MappingFieldType` was designed around Elasticsearch's and the review-*display's* needs, never the needs of an *editable* UI. Every downstream symptom — the textarea, the unconstrained E6 editor, the impossible dropdown — is a direct consequence of that one contract never being asked to carry provenance, even though the backend computes it for free already.

### Contributing Factors

**Method: Fishbone Diagram**

- **People:** no single owner verifying epic-14 PRs against the written build-spec line items (7 stories; "reuse X" instructions are easy to silently drop under velocity pressure).
- **Process:** the epic's own "NEW vs RESKIN" honesty table scoped the mapping *diff* view as "REUSE," but never separately scoped the mapping *edit* path as its own deliverable — it fell through epic-level planning, not just dev execution.
- **Tooling:** the `MappingFieldType` contract has no schema-evolution discipline. `evidence` was successfully bolted on once before for UI purposes — precedent existed to extend it again for `source_table`, but it wasn't applied.
- **Data/Environment:** the LLM's proposed mappings are routinely multi-level nested (confirmed common, not rare) — a complexity the original textarea/free-text design never had to survive when first built for simpler cases.

Converges with Five Whys: this is a **contract and process gap**, not an individual mistake.

### System Dynamics

**Method: Systems Thinking**

**Flow:** SQL Server schema → `migration_engine.py` (computes `table_name`, then drops it) → `MappingVersion` JSON → REST → Angular UI (no structure left) → human manually supplies structure → approved mapping → live ES index.

**Hidden feedback loop:** when a reviewer hand-types a wrong field name into the JSON box, today's only validation is "is this parseable JSON" — so the typo becomes the *next* ground truth, persisted as a new `MappingVersion` with no automatic check against the real schema. The error doesn't surface again until the live migration fails against real data — a long **delay** between cause and visible effect, the systems-thinking signature that lets bad loops persist unnoticed.

**Reinforcing loop:** because the textarea "works" (passes its only check), it manufactures false confidence that the current design is adequate — suppressing pressure to fix it until a real production mismatch forces the issue.

**Leverage point:** not the frontend dropdown — that treats the symptom. The highest-leverage fix is restoring `source_table` at the one place it's already computed and discarded (`props_for` in `migration_engine.py`). That single change simultaneously unlocks the frontend dropdown, a future backend-side "does every field still resolve to a real column" guard before approval, and the Tech Lead's at-a-glance source-backed indicator — three currently-separate "we have no way to know X" problems collapse into one already-answered question.

---

## 📊 ANALYSIS

### Force Field Analysis

**Driving Forces (Supporting Solution):**

- Confirmed frequency, not edge case — nested mappings are the common case for the people who, per epic-14's own design brief, "live in the Resolution Desk for hours."
- Concrete, costly failure mode — a hand-typed typo becomes silent "ground truth" with no detection until a live migration fails later.
- The core enabler already exists — `table_name` is computed in `migration_engine.py` today; this is "stop discarding a value," not a research problem.
- Reusable infrastructure is already live — `GET /api/schema/metadata` already powers the ER diagram; no new schema-introspection system needed.
- A design pattern already exists for the escape hatch — `evidence.is_heuristic` is precedent for "flag uncertain provenance."
- The epic is still "planned," not shipped — open window to course-correct before other exception types copy the same generic-textarea pattern.
- Direct alignment with epic-14's own stated success metric ("can I trust the fix?" for the Tech Lead).

**Restraining Forces (Blocking Solution):**

- Scope now spans backend + frontend — bigger than the original framing of "let me expand a nested field."
- Backward compatibility — existing persisted `MappingVersion` rows won't retroactively have `source_table`.
- Shared infrastructure risk — the generic `needs:'text'`/`needs:'fields'` action-header pattern is used by multiple exception types (mapping, code, validation); special-casing mapping edits risks inconsistency.
- No regression guard for the systemic issue — fixing this one instance doesn't prevent the next epic-14 story from shipping another spec-vs-code drift.
- ES payload safety — `plan_to_es_mapping`'s docstring already warns `evidence` must never leak into the live index-creation path; `source_table` needs the identical exclusion guard.

### Constraint Identification

- **Primary bottleneck (real):** the `MappingFieldType` wire-contract change. Nothing else — dropdown, backend validation guard, Tech Lead indicator — can be built until `source_table` exists on that contract. Confirms the Root Cause Analysis leverage point.
- **Real technical constraint:** non-ES-recognized keys must never reach the live index-creation payload (already enforced for `evidence`; `source_table` needs the same guard).
- **Assumed constraint, not real:** "users need a free-text escape hatch." Second-Order Thinking already showed this can be a structured "mark as heuristic" toggle instead — the constraint dissolves once reframed.
- **Soft constraint:** no time estimates (workflow rule) — plan in dependency-ordered phases, not calendar time.

### Key Insights

1. The fix is smaller than it looks once you find the leverage point — "stop discarding one field" plus "build one structured editor," not a sprawling rebuild.
2. The bigger risk is process recurrence, not engineering effort — without a contract test tying `needs:'fields'` to its required component, the next exception type added to the Resolution Desk can repeat this exact drift.
3. Backward compatibility isn't a blocker — a node with no `source_table` simply *is* heuristic, identical to today's LLM-uncertain fields. No new state to invent.

---

## 💡 SOLUTION GENERATION

### Methods Used

TRIZ Contradiction Matrix, Morphological Analysis, Lateral Thinking Techniques.

### Generated Solutions

1. Backend: add `source_table` to `MappingFieldType` / `plan_to_es_mapping`, excluded from the live ES-bound payload (the foundational unlock — everything else depends on it).
2. Replace the separate "Edit Fields" textarea panel with inline editing directly in the existing flattened preview table.
3. Per-nested-group "+" type-ahead combobox scoped to that node's valid, unused source columns.
4. Pre-fetch and cache `GET /api/schema/metadata` once per session, sliced by `table_name` per node.
5. Confidence-ranked candidate ordering in the combobox rather than alphabetical.
6. Inline "Custom field (no source column)" toggle per row as the heuristic escape hatch, setting `evidence.is_heuristic = true`.
7. Auto-flag heuristic-added fields for mandatory Tech Lead attention before approval.
8. Per-nested-group badge ("4/4 source-backed" / "1 heuristic field").
9. Optional mapping-level summary banner aggregating all groups' status.
10. Raw JSON becomes a read-only "View JSON" tab (debugging/export only, never an edit surface).
11. Explicit empty state in the combobox when a table's columns are all already mapped.
12. Backend validation guard at approval time — reject/warn if a non-heuristic field's name doesn't match its claimed `source_table`'s real columns (defense-in-depth beyond the UI).
13. Contract/integration test asserting `needs:'fields'` actions render the required structured editor — closes the process gap identified in the Fishbone analysis so this can't silently recur for the next exception type.
14. Bulk multi-select "add columns" picker for adding several fields from one table at once (fast-follow).
15. Move-field-between-nested-groups action (delete + add in one guided step) for the "LLM nested it under the wrong group" case.

**Methods applied:**
- *TRIZ:* Segmentation/Local Quality (#2/#6 split), Intermediary (#3 combobox vs. closed list), Prior Action (#4 pre-fetch), Parameter Changeization (#5 ranking), Blessing in Disguise (#7 auto-flag).
- *Morphological Analysis:* systematically varied where-editing-happens / how-fields-are-added / escape-hatch-mechanism / fetch-timing / JSON's-fate / Tech-Lead-indicator across 6 parameters; #1-#13 are the coherent, lowest-new-surface-area combination across those parameters.

### Creative Alternatives

16. AI Copilot conversational field-add ("add discontinued date to product_category"), constrained under the hood to the same source-column matcher used by the combobox — speculative, not required for MVP.
17. ER-diagram-as-picker: click a table node in the existing D3 ER diagram to inject its columns into the open nested group — reuses an existing visualization; speculative.
18. Cross-mapping auto-suggest: detect a previously-approved identical nested group elsewhere in the session and offer to copy its field set — speculative, reduces repetitive manual work across indexes sharing common embedded sub-entities.

---

## ⚖️ SOLUTION EVALUATION

### Evaluation Criteria

- **Effectiveness** — does it directly close one of the 7 success criteria, or directly address the Root Cause (discarded `source_table`)?
- **Feasibility** — does it build on infrastructure already confirmed to exist, or does it require new systems?
- **Risk-if-omitted** — if shipped without this, does the original problem (or a new one) resurface?

### Solution Analysis

Decision Matrix (1-5 scale; weighted: Effectiveness ×3, Feasibility ×2, Risk-if-omitted ×2; max 35):

| # | Solution | Effectiveness | Feasibility | Risk-if-omitted | Score | Tier |
|---|---|---|---|---|---|---|
| 1 | `source_table` on `MappingFieldType` | 5 | 5 | 5 | 35 | Core — blocking |
| 2 | Inline editing in preview table | 5 | 4 | 4 | 31 | Core |
| 3 | Type-ahead combobox scoped per group | 5 | 4 | 4 | 31 | Core |
| 4 | Pre-fetch/cache schema metadata | 3 | 5 | 3 | 25 | Core (enabler for #3) |
| 6 | Heuristic escape-hatch toggle | 4 | 5 | 4 | 28 | Core |
| 10 | Raw JSON → read-only "View JSON" tab | 4 | 5 | 3 | 26 | Core |
| 8 | Per-group source-backed badge | 3 | 4 | 3 | 23 | Core |
| 11 | Empty-state for fully-mapped table | 2 | 5 | 2 | 20 | Core (small, cheap) |
| 12 | Backend approval-time validation guard | 4 | 4 | 5 | 30 | Hardening — high priority |
| 13 | Contract test for `needs:'fields'` | 3 | 4 | 5 | 27 | Hardening — high priority |
| 7 | Auto-flag heuristic fields for Tech Lead | 3 | 4 | 3 | 23 | Hardening |
| 5 | Confidence-ranked candidate ordering | 2 | 3 | 2 | 16 | Fast-follow |
| 9 | Mapping-level summary banner | 1 | 4 | 1 | 13 | Fast-follow |
| 14 | Bulk multi-select add | 2 | 3 | 1 | 14 | Fast-follow |
| 15 | Move-field-between-groups | 2 | 3 | 2 | 16 | Fast-follow |
| 16-18 | Copilot / ER-picker / cross-mapping suggest | 1-2 | 1-2 | 1 | <12 | Deferred / speculative |

### Recommended Solution

Ship as one coherent fix, in dependency order:

1. **Backend (#1, #12):** add `source_table` to the mapping wire contract inside `plan_to_es_mapping` (excluded from the live ES payload, same guard pattern as `evidence`); add an approval-time validation guard rejecting/warning on any non-heuristic field whose name doesn't resolve to its claimed table's real columns.
2. **Frontend core (#2, #3, #4, #6, #10, #11):** retire the raw-JSON edit panel to a read-only "View JSON" tab; make the existing flattened preview table the edit surface; add a per-nested-group type-ahead combobox fed by a session-cached `GET /api/schema/metadata`, scoped to each node's `source_table`; add the inline "custom field, no source column" heuristic toggle; handle the zero-remaining-columns empty state.
3. **Tech Lead trust signal (#8):** per-nested-group "N/M source-backed" badge.
4. **Process guard (#13):** a contract/integration test asserting `needs:'fields'` actually renders this structured editor, not just "sends a properties object" — prevents silent recurrence on the next exception type.

**Deferred, explicitly out of scope:** confidence ranking (#5), summary banner (#9), bulk add (#14), move-between-groups (#15), and all three Lateral Thinking ideas (#16-18).

### Rationale

This bundle is the smallest set that closes every one of the 7 success criteria from Step 1 while directly addressing the Root Cause (Step 3) rather than a symptom of it. Items #1 and #13 are the two that prevent recurrence — #1 closes the technical gap, #13 closes the process gap that let the spec-vs-code drift happen silently (per the Fishbone analysis). Confidence is high because nearly every Feasibility score above 4 rests on infrastructure already confirmed to exist in code (`GET /api/schema/metadata`, `evidence.is_heuristic`, the table-name computation already inside `migration_engine.py`) — not a bet on unbuilt capability. Main residual concern: scope spans backend and frontend together, bigger than the original "let me expand a nested field" framing — but Step 4 already showed a frontend-only cut cannot satisfy success criterion #3, since the dropdown has nothing to be constrained by without the backend change.

---

## 🚀 IMPLEMENTATION PLAN

### Implementation Approach

Phased, not big-bang — Step 6 showed a hard dependency: nothing frontend-facing can be built until the backend contract carries `source_table`. Five phases, gated by dependency (PDCA — each phase's output is checked before the next starts), not calendar time:

- **Phase 0 — Backend contract unlock** (blocking everything else)
- **Phase 1 — Backend hardening** (validation guard) — can run parallel to Phase 2 once Phase 0 lands
- **Phase 2 — Frontend edit-surface replacement** (JSON → read-only, inline table becomes editable)
- **Phase 3 — Frontend guardrail UI** (combobox, heuristic toggle, empty state) — depends on Phase 0 + 2
- **Phase 4 — Trust signal + regression guard** (Tech Lead badge, contract test) — depends on Phase 0 + 3

### Action Steps

| # | Step | Depends on |
|---|---|---|
| 1 | Extend `MappingFieldType` (Pydantic + TS) with optional `source_table: str \| null` | — |
| 2 | In `migration_engine.py`'s `props_for`/`lookup_props`, thread `table_name` into the constructed dict as `source_table`, guarded identically to `evidence` (review path only — never the live ES index-creation payload) | 1 |
| 3 | Confirm no backfill migration is needed — existing persisted `MappingVersion` rows simply lack `source_table`, which the frontend treats as heuristic by default (Key Insight #3, Step 4) | 2 |
| 4 | Add approval-time validation: for each non-heuristic field, check its claimed `source_table`'s columns (via existing `SchemaGraphRepository`/metadata) and confirm membership before allowing approval | 2 |
| 5 | Add a read-only "View JSON" tab, fully removing the editable textarea from `action-header.component.ts` | 1 |
| 6 | Make the existing flattened preview table (`mapping-diff`/full-field-table) the inline edit surface — add/remove/modify rows, scoped per nested group | 1 |
| 7 | Add a schema-metadata service: fetch + session-cache `GET /api/schema/metadata` once, expose lookup by `table_name` → columns | — |
| 8 | Build the per-node type-ahead combobox, filtered to that node's `source_table`'s unused columns | 6, 7 |
| 9 | Add the "Custom field (no source column)" toggle beside the combobox, wiring to `evidence.is_heuristic` | 8 |
| 10 | Add empty-state messaging when a node's candidate column list is empty | 8 |
| 11 | Add the per-nested-group "N/M source-backed" badge | 2, 9 |
| 12 | Write the contract/integration test asserting `needs:'fields'` renders this structured editor, not a textarea | 5, 6, 8 |
| 13 | Update `epic-14-build-spec-resolution-desk.md` to explicitly name this structured editor as the deliverable | — |

### Timeline and Milestones

*(Dependency-ordered milestones, not calendar estimates, per workflow convention)*

- **M1 — Contract unlocked:** Steps 1-3 done; `source_table` flows through to the review API for at least one real nested mapping.
- **M2 — Edit surface replaced:** Steps 5-6 done; raw JSON textarea is gone from the Edit Fields path.
- **M3 — Guardrails live:** Steps 4, 7-10 done; adding a nested field is impossible without going through either the combobox or the explicit heuristic toggle.
- **M4 — Trust signal + regression-proofed:** Steps 11-13 done; Tech Lead sees the source-backed indicator, and the contract test exists so this can't silently regress.

### Resource Requirements

- A backend implementer familiar with `migration_engine.py` / the LangGraph propose pipeline / Pydantic schemas.
- A frontend implementer familiar with this codebase's Angular 22 zoneless-signals patterns (`mapping-card`, `mapping-diff`, `action-header`).
- A test schema with genuinely multi-level nested entities — the existing `SalesLT.*` (AdventureWorks) fixture already covers this.
- No new third-party libraries or infrastructure — every dependency (`GET /api/schema/metadata`, `evidence.is_heuristic`, Angular signals/FormsModule) already exists in the codebase.

### Responsible Parties

No team roster was given for this project, so framed by role:
- **Backend implementer** — Steps 1-4.
- **Frontend implementer** — Steps 5-11.
- **Reviewer/owner of epic-14** — Step 13 (doc) and sign-off on Step 12 (the regression test) before this story is called done — the role the Fishbone analysis (Step 3) flagged as currently missing.

---

## 📈 MONITORING AND VALIDATION

### Success Metrics

- 100% of approved mappings have every non-heuristic field resolving to a real source column — enforced by the approval-time guard (#4/#12). The metric that most directly closes the Root Cause.
- Heuristic-flagged-field rate per session — a visibility signal, not a hard target; watched for sudden spikes rather than minimized at all costs.
- Zero post-launch incidents of "migration failed at index time due to a malformed mapping field name" — the lagging indicator for the delayed-failure feedback loop identified in Systems Thinking (Step 3).
- Tech Lead engagement with the per-group badge — qualitative trust signal tied to epic-14's own stated success metric ("can I trust the fix?").

### Validation Plan

1. Automated: the contract test (#12) must assert the rendered component type for a `needs:'fields'` action, not merely the emitted payload shape — the payload-shape check is exactly what let today's textarea slip through unnoticed.
2. Manual walkthrough against the existing `SalesLT`/AdventureWorks fixture's real multi-level nesting (`customer_address` → `address`; `product` → `product_category`/`product_model` → `product_model_product_description`): add a real column via combobox, hit the empty state once a table's columns are exhausted, add a heuristic/custom field, confirm the Tech Lead badge updates, confirm the read-only "View JSON" tab still reflects true state.
3. Backward-compatibility check: load an existing pre-fix `MappingVersion` row with no `source_table` and confirm the UI gracefully treats it as heuristic rather than erroring.
4. One dogfooding pass by a real reviewer before wider rollout.

### Risk Mitigation

- Risk: the approval-time guard is too strict and blocks a legitimate edge case. Mitigation: ship as warning-with-override, reusing the existing `LowConfidenceGateModalComponent` pattern rather than inventing a new one.
- Risk: schema-metadata fetch is slow or fails for a wide schema. Mitigation: session-level caching (#7) plus graceful degradation to the heuristic toggle path if the fetch fails.
- Risk: scope creep across 13 steps spanning two stacks. Mitigation: the M1-M4 milestone ladder is a deliberate safe-stopping structure — M1+M2 alone already removes the worst symptom before M3's guardrails land.
- Risk: the contract test is written loosely and doesn't catch a future regression. Mitigation: assert on rendered component type, not payload shape.

### Adjustment Triggers

- If Tech Leads report the approval-time guard blocks legitimate workflows often → downgrade to warning-with-override and revisit.
- If the heuristic-flagged-field rate climbs unexpectedly after launch → investigate whether the LLM's PROPOSE stage is systematically missing legitimate columns (upstream problem) before assuming escape-hatch abuse.
- If the empty-state combobox triggers constantly because most columns are already mapped at initial proposal time → promote the deferred bulk-add (#14) from fast-follow to core sooner than planned.

---

## 🏗️ ARCHITECTURE REVIEW ADDENDUM (Winston, System Architect — 2026-06-25)

A pre-implementation code review verified every concrete technical claim above against the live
repository. Seven of eight spot-checked claims held exactly (table_name discarding in
`migration_engine.py`, the `GET /api/schema/metadata` shape, `evidence.is_heuristic`,
`LowConfidenceGateModalComponent`, `SchemaGraphRepository`, the textarea-only validation in
`action-header.component.ts`). One did not, and it changes the scope of the fix.

### Finding A — The Tech Lead does not use the Resolution Desk (scope-invalidating)

The document frames the Tech Lead as the at-risk persona and scopes every action step (5-12) onto
the Resolution Desk frontend. Tracing the actual routing shows the Tech Lead never reaches that
screen:

- `app.routes.ts` defines two independent routes: `/resolution-desk` (no guard) and `/review`
  (guarded by `reviewTokenGuard`). A valid review token is the *only* way to obtain the
  `tech_lead` role (`exceptions.py:30-47`).
- `app-shell.component.html:5-79` branches the entire shell on `isTechLead()`. When true, the
  sidebar — and the `/resolution-desk` nav link with it — disappears, replaced by a top-bar layout
  titled "Mapping Review."
- `/review` routes to `ReviewComponent` → `MappingCardComponent` (`mapping-card.component.ts:42`)
  → `FieldEditorComponent` — **the E6 editor this document treats only as a hypothetical**
  ("even the originally-specified E6 field editor would not fully close this gap"). It is not
  hypothetical or dead: it is the Tech Lead's live screen today (free-text `updateName()` at
  `field-editor.component.ts:173`, generic `FIELD_TYPE_OPTIONS`, zero source-column constraint),
  built by Epic 6 and unchanged since.
- The Resolution Desk's raw-JSON textarea (`action-header.component.ts:39-46`) is what a
  **developer** sees in their own (non-token) session — not the Tech Lead.

**Consequence:** shipping the plan exactly as scoped leaves the Tech Lead — the named primary
persona — on the unconstrained free-text tree editor, untouched, indefinitely.

### Finding B — Both screens already write through one unvalidated endpoint (de-risks the fix)

- Resolution Desk's `mapping:edit_fields` action → `exceptions.py:114-118` → `update_mapping_fields()`
- `/review`'s field editor → `review.service.ts:106-111` (`PUT /api/mappings/{id}/fields`) → the
  **same** `update_mapping_fields()` in `mappings.py:230-271`

There is exactly one server-side write path for mapping field edits, and it performs zero schema
validation today (`MappingFieldsUpdateRequest.properties: dict[str, dict]`, `schemas.py:57-59`).
This means **Solution #12 / Action Step 4 (the backend approval-time validation guard) is the only
proposed change that protects both screens**, since it is the one shared choke point. The original
Decision Matrix tiers it "Hardening — high priority," not "Core" — this addendum promotes it to
Core, alongside #1.

### Finding C — No `MappingFieldType` Pydantic model exists to extend

Action Step 1 ("Extend `MappingFieldType` (Pydantic + TS) with optional `source_table`") assumes a
typed Python model. None exists: field dicts are built ad hoc in `_resolve_es_type()`
(`migration_engine.py:714-753`) and accepted back as the untyped `dict[str, dict]` shown above. The
TS interface does exist (`review.model.ts:10-14`) but is only imported by the `/review` module —
Resolution Desk parses `exception.detail` as untyped `any` via raw `JSON.parse`
(`diff-editor.component.ts:90-96`). Closing the gap for both screens means introducing a real typed
contract where today there is only convention, and sharing it into Resolution Desk, which isn't
currently wired to import `review.model.ts` at all.

### Finding D — Whole-tree replacement, not a patch (concurrency/data-loss risk introduced by the fix itself)

`update_mapping_fields` always does `new_content = {**latest.content, "mapping": {"properties":
body.properties}}` — full replacement, no per-node patch, no optimistic-lock check against the
version it read. Success criterion #2 ("scoped per nested group") implies incremental edits, but the
endpoint only supports whole-tree replacement. If the new inline editor resubmits the *entire* tree
from client-side memory on every scoped add/remove, a stale client — including the realistic case of
a developer (Resolution Desk) and a Tech Lead (`/review`) editing the same mapping concurrently on
the two different live screens — can silently clobber the other's edits.

### Revised Recommendation

The root-cause analysis and the `source_table` backend fix (Solution #1) remain correct and don't
need rework. Before implementation, resolve one product-scope decision that the original document
assumed away: **does this fix also rebuild `/review`'s `FieldEditorComponent`, or does the Tech
Lead's token flow move onto Resolution Desk instead?** Captured as Epic 17
(`docs/epics/pending/epic-17-nested-mapping-schema-constrained-editor.md`), which folds in Findings
A-D, promotes the backend validation guard to Core, and adds a third frontend track (the `/review`
surface) alongside the two the original document scoped.

---

## 📝 LESSONS LEARNED

### Key Learnings

- The single highest-leverage move in this session was verifying which component was actually live before diagnosing anything. The first deep code read (`features/review/field-editor`) was a real, well-built component — just not the one rendering on screen. A screenshot falsified that assumption in one shot.
- Tracing data lineage to its true source beats inferring it from UI behavior. The root cause — `migration_engine.py` computing `table_name` and discarding it — was found by reading the backend mapping-construction code directly, not by reasoning about the frontend symptom.
- "Reuse the existing component" isn't automatically the right fix even when the spec says so. The originally-specified E6 field editor would also have failed to solve this, since it never had provenance data either.

### What Worked

- Reading actual files instead of trusting a single research pass at face value — each re-check materially changed the diagnosis.
- Treating the user's screenshot as ground truth that overrides prior code-reading conclusions, rather than rationalizing the discrepancy away.
- Letting the Boundary & Edge Case Sweep (Step 1 elicitation) double as informal root-cause work — it surfaced the `source_table`-discarded finding before Step 3's formal root-cause analysis even began, speeding up convergence.

### What to Avoid

- Don't treat a general-purpose research pass's "here's where the screen lives" summary as final — it was accurate about a real component, just not the one in use. Cross-check against a live screenshot or direct user description before building a diagnosis on top of it.

---

_Generated using BMAD Creative Intelligence Suite - Problem Solving Workflow_
