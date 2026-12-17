---
epic: 17
title: Nested Mapping Field Editing — Schema-Constrained Structured Editor (Both Review Surfaces)
status: pending
depends_on: [epic-6, epic-14]
source: _bmad-output/problem-solution-2026-06-25.md
created: 2026-06-25
---

# Epic 17 — Nested Mapping Field Editing: Schema-Constrained Structured Editor

> **Motivation:** Editing a nested/object property on a mapping (the common case — `product_category`,
> `customer_address`, and similar embedded sub-entities, not an edge case) goes through an
> unconstrained surface today: a developer on the Resolution Desk types into a raw JSON `<textarea>`
> validated only as "parses to a JSON object"; a Tech Lead on their token-gated `/review` link uses a
> tree editor with a free-text field-name input. Neither is constrained to the sub-entity's real
> source columns, even though the backend (`migration_engine.py`) already computes the exact source
> table for every nested node and then discards it before the payload reaches either screen. A
> hand-typed typo becomes silent "ground truth" with no detection until a live migration fails later.
>
> This epic was produced from a BMAD problem-solving session
> (`_bmad-output/problem-solution-2026-06-25.md`) plus a pre-implementation architecture review that
> verified the session's technical claims against the live codebase. The review confirmed the backend
> root cause but found the original scoping incomplete: **the Tech Lead's actual screen (`/review`,
> built in Epic 6) was not in scope at all.** This epic folds in that correction. See the source
> document's "🏗️ ARCHITECTURE REVIEW ADDENDUM" for the full verification trail and file:line citations.

---

## Design Decisions

| Decision | Resolution | Rationale |
|---|---|---|
| **Where does provenance live?** | Add `source_table` to the mapping field payload at the one place it's computed and discarded — `props_for`/`plan_to_es_mapping` in `migration_engine.py:756-806` — excluded from the live ES index-creation payload (same guard pattern already used for `evidence`). | The backend already resolves the exact table for every nested node with no ambiguity; the data isn't missing, it's thrown away. Confirmed: no Pydantic `MappingFieldType` model exists today to "extend" — field dicts are built ad hoc in `_resolve_es_type()` and accepted back as untyped `dict[str, dict]` (`schemas.py:57-59`). This story introduces the first typed contract. |
| **Is a free-text escape hatch needed?** | No — reuse the existing `evidence.is_heuristic` flag as an explicit "no matching column" toggle instead of silent free text. | A hard ban on free text would strand legitimate derived/computed fields with no backing column. `is_heuristic` is already precedent for "flag uncertain provenance" — no new state to invent. |
| **Where does backend validation live, relative to the frontend dropdown?** | **Promoted to Core, not "Hardening."** Add an approval-time guard in the one shared write path, `update_mapping_fields()` (`mappings.py:230-271`), rejecting/warning on any non-heuristic field whose name doesn't resolve to its claimed table's real columns. | Verified that **two independent live frontends** call this exact function: Resolution Desk's `mapping:edit_fields` action (`exceptions.py:114-118`) and `/review`'s field editor (`review.service.ts:106-111`). It is the only choke point that protects both screens with one change — the frontend dropdowns alone protect only whichever screen they're built into. |
| **OPEN — does this epic also rebuild `/review`'s `FieldEditorComponent`, or does the Tech Lead's token flow move onto Resolution Desk?** | **Recommended default: rebuild `/review`'s editor too (Story 17.4), do not attempt a routing consolidation in this epic.** | The original problem-solving session scoped 100% of the frontend work onto Resolution Desk, which a Tech Lead (token-authenticated) never sees — `app-shell.component.html:5-79` hides the Resolution Desk nav entirely whenever `isTechLead()` is true, and `/review` is guarded separately in `app.routes.ts`. Consolidating the two screens into one is a larger, separate architectural decision (it would touch Epic 6's shareable-link design) and is explicitly **not** assumed by this epic — flagging it here so a reviewer can override the default before Story 17.4 starts. |
| **How does the inline editor avoid clobbering concurrent edits?** | Optimistic locking, not a merge: the client submits the `version_number` it loaded; `update_mapping_fields()` rejects with 409 if the latest version has moved on, and the client must refetch before retrying. No automatic field-level merge (whose edit wins on the same field is undefined and not worth solving here). | `update_mapping_fields` always does whole-tree replacement (`new_content = {**latest.content, "mapping": {"properties": body.properties}}`) — no per-node patch, no version check at all today. With two live editing surfaces (developer on Resolution Desk + Tech Lead on `/review`) against the same mapping, a stale client silently overwrites the other's edits with its own outdated full tree unless the write is conditioned on the version it started from. |
| **Where exactly does `source_table` get attached in `migration_engine.py`?** | On the **nested-group container dict** (`{"type": "object"\|"nested", "properties": {...}}`), at all three construction sites — not only inside `_resolve_es_type()`'s per-leaf-column dicts. | A nested group with zero or few existing leaf fields (the "add the first field to an empty group" / "all columns already mapped" cases, success criteria #3 and #7) has no leaf column to read `source_table` off if it's only attached per-leaf. The container itself must carry it. |
| **Assumed constraint, not real** | "Users need a free-text escape hatch" — dissolves once reframed as the `is_heuristic` toggle (see row 2). | Carried over from the source session; re-confirmed during review. |

---

## Story 17.1 — Backend: Persist `source_table` Provenance (Foundational Unlock)

**Status:** pending
**Deliverable:** Every nested mapping field carries the source table it was resolved from, all the
way to the review API, without ever reaching the live Elasticsearch index-creation payload.

### Tasks

- [ ] **Container-level, not just leaf-level** (see Design Decisions): add `source_table` to the three
      places `plan_to_es_mapping` constructs a nested-group dict —
      `lk_props[child.nested_field] = {...}` (`migration_engine.py:792-795`),
      `result[lk.embed_field] = {...}` (`migration_engine.py:796`), and
      `properties[child.nested_field] = {...}` (`migration_engine.py:801-805`) —
      gated behind the existing `include_evidence` flag (or a same-purpose flag) so it's never present
      on the index-creation call. Without this, an empty or sparsely-populated nested group has no leaf
      column to read a table name off, breaking the "add first field" / "all columns already mapped"
      cases (success criteria #3, #7).
- [ ] Also thread `table_name` into each leaf column's dict via `_resolve_es_type()`
      (`migration_engine.py:714-753`, same `include_evidence`-style gate) — redundant with the
      container value for populated groups, but cheap and keeps per-field provenance visible directly
      on each row in the flattened preview table.
- [ ] Introduce a typed shape for the field dict (there is currently none in Python — `_resolve_es_type()`
      returns ad hoc `dict[str, Any]`); decide whether this is a new Pydantic model or a documented
      `TypedDict`, and mirror it into `review.model.ts`'s `MappingFieldType` (`source_table?: string | null`)
- [ ] Confirm no backfill migration is needed — existing `MappingVersion` rows simply lack `source_table`,
      which both frontends treat as heuristic by default
- [ ] Unit tests: a multi-level nested mapping resolves `source_table` at every depth, **including on an
      empty nested group's container** (not just on its leaf columns); the ES-bound payload path never
      contains `source_table` (mirrors the existing `evidence` exclusion test if one exists)

### Files Created/Modified

```
backend/app/services/migration_engine.py        (props_for / lookup_props / plan_to_es_mapping)
backend/app/models/schemas.py                    (new typed field shape, if Pydantic)
frontend/src/app/features/review/review.model.ts (MappingFieldType.source_table)
backend/tests/services/test_migration_engine.py
```

### Acceptance Criteria

- `source_table` flows through to the review API for at least one real multi-level nested mapping
  (`SalesLT.ProductCategory` fixture)
- `source_table` never appears in the live ES index-creation payload (test asserts this explicitly,
  not just informally)

---

## Story 17.2 — Backend: Approval-Time Validation Guard (Core — protects both frontends)

**Status:** pending
**Deliverable:** A non-heuristic field whose name doesn't resolve to its claimed `source_table`'s
real columns is rejected (or flagged, per the override decision below) before a mapping can be
approved — enforced once, in the one function both live editors write through.

### Tasks

- [ ] Validation runs **at approval time**, not on every fields-update PUT (matches the original
      session's "approval-time validation" framing — blocking on every intermediate edit would stop a
      user mid-edit before they're done). Factor it into one shared helper,
      `_validate_mapping_fields(content) -> list[str]` (or similar), that returns the list of
      non-heuristic, non-matching field names against `SchemaGraphRepository` / `GET
      /api/schema/metadata` data — no new schema-introspection system needed
- [ ] **Call the shared helper from both `approve_mapping()` (`mappings.py:76-112`) AND
      `approve_all_mappings()` (`mappings.py:197-227`).** Verified: `approve_all_mappings()` does not
      call `approve_mapping()` — it calls `repo.update_status()` directly in a loop. A validation guard
      added only to `approve_mapping()` would be silently bypassed by the Tech Lead's "Approve All"
      button (`/review`'s `confirmApproveAll()`, `review.component.ts:95-103`) — exactly the bulk path a
      Tech Lead is likely to use, and exactly the persona this epic is about.
- [ ] Add `override_validation: bool = False` to `MappingActionRequest` (`schemas.py:48-49`); on a
      validation failure without override, return 409 with the offending field list instead of approving.
      Thread the override flag through both approve call sites: `exceptions.py:99-102`
      (`mapping:approve` action key) and `review.service.ts:114-124` (`approveMapping()`)
- [ ] Ship the 409 as **warning-with-override**: reuse the existing `LowConfidenceGateModalComponent`
      pattern on `/review` (already imported by `mapping-card.component.ts:43`); Resolution Desk has no
      equivalent modal today — see Story 17.3's new task to add one (or share this component)
- [ ] Add the optimistic-lock check here too: `update_mapping_fields()` rejects with 409 if the
      client's submitted `version_number` no longer matches `latest.version_number` (see Design
      Decisions, concurrency row) — applies independently of the approval-time check
- [ ] Unit tests: a field name with no match in `source_table`'s columns is flagged at `approve_mapping`
      **and** at `approve_all_mappings`; a heuristic-flagged field is exempt; a field with no
      `source_table` (legacy row) is treated as heuristic, not rejected; `override_validation=true`
      approves despite a flagged field

### Files Created/Modified

```
backend/app/api/routes/mappings.py
backend/app/models/schemas.py              (MappingActionRequest.override_validation, MappingFieldsUpdateRequest.version_number)
backend/app/repositories/schema_graph.py   (column-membership lookup, if not already exposed)
backend/tests/api/test_mappings.py
```

### Acceptance Criteria

- Approving a mapping with a non-heuristic, non-matching field name surfaces a warning-with-override
  on whichever frontend triggered it (Resolution Desk **or** `/review`)
- **`POST /api/mappings/approve-all` enforces the identical guard as single-mapping approve** — no
  bulk-approve bypass
- A pre-existing `MappingVersion` row with no `source_table` is never erroneously rejected
- A fields-update submitted against a stale `version_number` is rejected with 409, not silently applied

---

## Story 17.3 — Frontend: Resolution Desk Inline Structured Editor

**Status:** pending
**Deliverable:** The Resolution Desk's raw-JSON `<textarea>` (`action-header.component.ts:39-46`) is
retired to a read-only "View JSON" tab. The existing flattened preview
(`shared/components/mapping-diff/mapping-diff.component`) becomes the edit surface, scoped per
nested group, with a type-ahead combobox constrained to that node's real source columns.

### Tasks

- [ ] Add a schema-metadata service: fetch + session-cache `GET /api/schema/metadata` once, expose
      lookup by `table_name` → unused columns
- [ ] Wire `review.model.ts`'s typed `MappingFieldType` (with `source_table`) into
      `diff-editor.component.ts`, which today parses `exception.detail` as untyped `any`
      (`diff-editor.component.ts:90-96`) — this is a new dependency the original plan didn't list
- [ ] Make `MappingDiffComponent` (or a Resolution-Desk-scoped extension of it) the inline edit
      surface: add/remove/modify rows, scoped per nested group
- [ ] Per-node type-ahead combobox filtered to that node's `source_table`'s unused columns
- [ ] "Custom field (no source column)" toggle beside the combobox, wiring to `evidence.is_heuristic`
- [ ] Empty-state messaging when a node's candidate column list is exhausted
- [ ] Read-only "View JSON" tab, fully removing the editable textarea from `action-header.component.ts`
- [ ] Submit each scoped change with the `version_number` the editor loaded; on a 409 (stale version),
      refetch and ask the user to redo the edit against current state — do not auto-merge (Design
      Decisions, concurrency row)
- [ ] Resolution Desk has no equivalent of `LowConfidenceGateModalComponent` today — add it (or share
      the existing `/review` component) so the Story 17.2 warning-with-override 409 has somewhere to
      render on this screen

### Files Created/Modified

```
frontend/src/app/features/resolution-desk/components/diff-editor/action-header.component.ts
frontend/src/app/features/resolution-desk/components/diff-editor/diff-editor.component.ts
frontend/src/app/shared/components/mapping-diff/mapping-diff.component.{ts,html}
frontend/src/app/features/resolution-desk/services/schema-metadata.service.ts   (new)
```

### Acceptance Criteria

- Raw JSON is view-only on this screen — never the primary edit surface
- Adding a field inside a nested group offers only that sub-entity's valid, unused source columns
- The full mapping (parent + all nested groups) is reliably scrollable with no cutoff

---

## Story 17.4 — Frontend: `/review` Field Editor — Same Constraint, Tech Lead's Actual Screen

**Status:** pending (scope added by the architecture review — see Design Decisions, OPEN row)
**Deliverable:** `FieldEditorComponent` (`field-editor.component.ts`), the component the Tech Lead
actually uses via their token-gated `/review` link, gets the identical source-column constraint as
Resolution Desk — not just the developer-facing screen.

### Tasks

- [ ] Replace `updateName()`'s free-text input (`field-editor.component.ts:173`) and the generic
      `FIELD_TYPE_OPTIONS` type dropdown with the same source-column-constrained combobox built in
      Story 17.3, reusing the schema-metadata service rather than duplicating it
- [ ] Add the same "Custom field (no source column)" heuristic toggle
- [ ] Add the same empty-state handling
- [ ] **Extend** `mapping-card.component.ts`'s `flattenPropsForDisplay()` (`mapping-card.component.ts:7-21`)
      to carry `source_table` through per row — verified it currently captures only `evidence`, not
      `source_table`, so this is new code, not a confirmation
- [ ] Submit with `version_number` and handle 409 the same way as Story 17.3 (this screen and
      Resolution Desk can edit the same mapping concurrently — see Design Decisions)

### Files Created/Modified

```
frontend/src/app/features/review/components/field-editor/field-editor.component.{ts,html}
frontend/src/app/features/review/components/mapping-card/mapping-card.component.ts
```

### Acceptance Criteria

- A Tech Lead adding a field via `/review` sees the same source-column dropdown a developer sees on
  Resolution Desk — not the old free-text name input
- Both screens, independently, satisfy the original session's success criteria #1, #3, #5

---

## Story 17.5 — Tech Lead Trust Signal: Per-Group Source-Backed Badge (Both Surfaces)

**Status:** pending
**Deliverable:** Each nested group shows an at-a-glance "N/M source-backed" indicator, on both
Resolution Desk and `/review`, so the Tech Lead — wherever they're reviewing — has a real signal for
"can I trust this fix?" (Epic 14's own stated success metric).

### Tasks

- [ ] Pin down scope before building: the badge counts a group's **direct child fields only** (not the
      whole recursive subtree) — a sub-group nested inside gets its own independent badge, not rolled
      into the parent's count. Otherwise the two screens risk shipping inconsistent counting logic
      independently.
- [ ] Compute the badge from `source_table` + `evidence.is_heuristic` per nested group, shared logic
      (one function, imported by both `mapping-diff` and `field-editor`'s display layer — not
      reimplemented twice)
- [ ] Render on both Resolution Desk's mapping diff and `/review`'s mapping card

### Files Created/Modified

```
frontend/src/app/shared/components/mapping-diff/mapping-diff.component.{ts,html}
frontend/src/app/features/review/components/mapping-card/mapping-card.component.{ts,html}
```

### Acceptance Criteria

- The badge is correct and visible on both screens for the same mapping, computed by one shared
  function

---

## Story 17.6 — Process Guard: Contract Test for `needs:'fields'` / the Tech Lead Editor

**Status:** pending
**Deliverable:** A regression test that would have caught both this epic's original triggering bug
*and* the scoping gap the architecture review found — so a future exception type, or a future change
to either screen, can't silently regress to free text again.

### Tasks

- [ ] Resolution Desk: assert `needs:'fields'` actually renders the structured combobox editor, not
      merely that it emits a `{ properties: ... }` payload shape (the payload-shape check is exactly
      what let the original textarea slip through unnoticed)
- [ ] `/review`: assert `FieldEditorComponent` renders the constrained combobox, not the free-text
      name input, for any field with a resolvable `source_table`
- [ ] Backward-compatibility test: a pre-fix `MappingVersion` row with no `source_table` is treated as
      heuristic on both screens, not erroring

### Files Created/Modified

```
frontend/src/app/features/resolution-desk/components/diff-editor/*.spec.ts
frontend/src/app/features/review/components/field-editor/field-editor.component.spec.ts
```

### Acceptance Criteria

- Both contract tests fail on the pre-fix component tree and pass after Stories 17.3-17.4
- Epic 14's build spec (`epic-14-build-spec-resolution-desk.md`) is updated to name this structured
  editor as the actual deliverable for `needs:'fields'`, replacing the textarea reference. While
  editing that file, also correct its frontmatter `status: ready-for-dev` — the screen it specifies
  (`action-header.component.ts`, `diff-editor.component.ts`, `mapping-diff.component`) is already
  built and live, so the status is stale and would mislead a future reader into thinking Resolution
  Desk doesn't exist yet

---

## Recommended Execution Sequence

1. **17.1** (backend contract unlock) — blocks every other story; nothing else can be built without it.
2. **17.2** (approval-time guard) — can run parallel to frontend work once 17.1 lands; protects both
   screens immediately, even before either frontend ships.
3. **17.3** (Resolution Desk editor) and **17.4** (`/review` editor) — can proceed in parallel once
   17.1 lands; both depend on the same schema-metadata service, build it once.
4. **17.5** (trust badge) — depends on 17.1 + at least one of 17.3/17.4.
5. **17.6** (contract tests + spec update) — last, once 17.3-17.4 exist to assert against.

## Out of Scope (deferred, per the originating session)

- Confidence-ranked candidate ordering in the combobox (alphabetical/default order is sufficient for v1).
- Mapping-level summary banner aggregating all groups' status.
- Bulk multi-select "add columns" picker.
- Move-field-between-nested-groups action.
- AI Copilot conversational field-add, ER-diagram-as-picker, cross-mapping auto-suggest (speculative,
  not required for MVP).
- Consolidating `/review` and `/resolution-desk` into a single screen — a larger architectural change
  flagged as an open question in Design Decisions, not undertaken by this epic.
