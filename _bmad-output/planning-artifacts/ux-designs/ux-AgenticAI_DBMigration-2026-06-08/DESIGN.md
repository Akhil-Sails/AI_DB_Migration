---
name: AgenticDBMigrator
description: Local developer tool for AI-assisted SQL Server → Elasticsearch schema migration with human-in-the-loop approval.
status: final
created: 2026-06-08
updated: 2026-06-18
colors:
  # Surface stack — depth through luminance, not shadow
  background: '#0D1117'
  surface: '#161B22'
  surface-elevated: '#1C2128'
  # Borders
  border: '#30363D'
  border-subtle: '#21262D'
  # Text — three roles, no exceptions
  text-primary: '#E6EDF3'
  text-secondary: '#8B949E'
  text-muted: '#484F58'
  # Accent — Electric Indigo: interaction and active state only
  accent: '#6366F1'
  accent-hover: '#818CF8'
  accent-subtle: '#1E1B4B'
  accent-text: '#A5B4FC'
  # Status semantics — four colors, four meanings
  success: '#3FB950'
  success-subtle: '#0D2119'
  success-border: 'rgba(63,185,80,0.2)'
  warning: '#D29922'
  warning-subtle: '#2D1F00'
  warning-border: 'rgba(210,153,34,0.2)'
  danger: '#F85149'
  danger-subtle: '#2D0F0E'
  danger-border: 'rgba(248,81,73,0.2)'
  info: '#58A6FF'
  info-subtle: '#051D3B'
  info-border: 'rgba(88,166,255,0.2)'
  # Convenience aliases for confidence badges
  confidence-high: '#3FB950'
  confidence-medium: '#D29922'
  confidence-low: '#F85149'
  confidence-conflict: '#F0883E'
  # Implied FK conflict tier — cardinality disagreement between code sources
  conflict: '#F0883E'
  conflict-subtle: '#2D1800'
  conflict-border: 'rgba(240,136,62,0.2)'
  # Premium tokens — glass, gradients, refined shadows
  # Gradient: used on primary CTA hover state and active pipeline pill
  gradient-accent: 'linear-gradient(135deg, #6366F1 0%, #8B5CF6 100%)'
  gradient-accent-subtle: 'linear-gradient(135deg, rgba(99,102,241,0.12) 0%, rgba(139,92,246,0.08) 100%)'
  # Glass morphism: overlays, sidebar, sticky bars (80% opacity + backdrop-blur)
  glass-bg: 'rgba(22, 27, 34, 0.85)'
  glass-border: 'rgba(48, 54, 61, 0.6)'
  # Shadow system — multi-layer for natural depth
  shadow-sm: '0 1px 2px rgba(0,0,0,0.4)'
  shadow-card: '0 1px 3px rgba(0,0,0,0.4), 0 4px 12px rgba(0,0,0,0.25)'
  shadow-overlay: '0 8px 32px rgba(0,0,0,0.65), 0 0 0 1px rgba(48,54,61,0.5)'
  shadow-glow-accent: '0 0 0 3px rgba(99,102,241,0.20), 0 4px 16px rgba(99,102,241,0.15)'
  shadow-glow-success: '0 0 0 3px rgba(63,185,80,0.20)'
  shadow-glow-danger: '0 0 0 3px rgba(248,81,73,0.20)'
  # Transition presets
  transition-base: '150ms cubic-bezier(0.4, 0, 0.2, 1)'
  transition-smooth: '300ms cubic-bezier(0.4, 0, 0.2, 1)'
  transition-enter: '200ms cubic-bezier(0, 0, 0.2, 1)'
typography:
  ui:
    fontFamily: "'Inter', system-ui, -apple-system, BlinkMacSystemFont, sans-serif"
    fontSize: '14px'
    fontWeight: '400'
    lineHeight: '1.6'
  ui-sm:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '12px'
    lineHeight: '1.5'
  ui-xs:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '11px'
    lineHeight: '1.4'
  ui-md:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '15px'
    lineHeight: '1.6'
  ui-lg:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '16px'
    fontWeight: '500'
    lineHeight: '1.5'
  heading-sm:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '11px'
    fontWeight: '600'
    lineHeight: '1.4'
    letterSpacing: '0.08em'
    textTransform: 'uppercase'
  heading:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '16px'
    fontWeight: '600'
    lineHeight: '1.4'
  heading-lg:
    fontFamily: "'Inter', system-ui, sans-serif"
    fontSize: '20px'
    fontWeight: '600'
    lineHeight: '1.3'
  mono:
    fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', 'Consolas', monospace"
    fontSize: '13px'
    fontWeight: '400'
    lineHeight: '1.6'
  mono-sm:
    fontFamily: "'JetBrains Mono', 'Fira Code', monospace"
    fontSize: '11px'
    lineHeight: '1.5'
rounded:
  sm: '4px'
  md: '6px'
  lg: '8px'
  xl: '12px'
  full: '9999px'
spacing:
  '1': '4px'
  '2': '8px'
  '3': '12px'
  '4': '16px'
  '5': '20px'
  '6': '24px'
  '8': '32px'
  '10': '40px'
  '12': '48px'
  '16': '64px'
  panel-padding: '20px'
  card-padding: '16px'
  section-gap: '24px'
  sidebar-width-collapsed: '56px'
  sidebar-width-expanded: '200px'
  pipeline-bar-height: '52px'
  progress-bar-height: '48px'
components:
  button-primary:
    background: '{colors.accent}'
    color: '#FFFFFF'
    border-radius: '{rounded.md}'
    padding: '6px 14px'
    font-size: '{typography.ui.fontSize}'
    font-weight: '500'
    hover-background: '{colors.accent-hover}'
    disabled-opacity: '0.4'
    disabled-cursor: 'not-allowed'
  button-secondary:
    background: 'transparent'
    color: '{colors.text-primary}'
    border: '1px solid {colors.border}'
    border-radius: '{rounded.md}'
    padding: '6px 14px'
    font-size: '{typography.ui.fontSize}'
    font-weight: '500'
    hover-background: '{colors.surface-elevated}'
  button-danger:
    background: 'transparent'
    color: '{colors.danger}'
    border: '1px solid {colors.danger-border}'
    border-radius: '{rounded.md}'
    padding: '6px 14px'
    hover-background: '{colors.danger-subtle}'
  button-ghost:
    background: 'transparent'
    color: '{colors.text-secondary}'
    border-radius: '{rounded.md}'
    padding: '6px 10px'
    hover-background: '{colors.surface-elevated}'
    hover-color: '{colors.text-primary}'
  input:
    background: '{colors.surface}'
    border: '1px solid {colors.border}'
    border-radius: '{rounded.md}'
    color: '{colors.text-primary}'
    padding: '7px 12px'
    font-size: '{typography.ui.fontSize}'
    focus-border: '{colors.accent}'
    focus-ring: '0 0 0 3px rgba(99,102,241,0.15)'
    placeholder-color: '{colors.text-muted}'
  textarea:
    background: '{colors.surface}'
    border: '1px solid {colors.border}'
    border-radius: '{rounded.md}'
    color: '{colors.text-primary}'
    padding: '10px 12px'
    font-size: '{typography.ui.fontSize}'
    line-height: '1.6'
    resize: 'vertical'
    focus-border: '{colors.accent}'
    min-height: '80px'
  card:
    background: '{colors.surface}'
    border: '1px solid {colors.border}'
    border-radius: '{rounded.lg}'
    padding: '{spacing.panel-padding}'
  card-elevated:
    background: '{colors.surface-elevated}'
    border: '1px solid {colors.border}'
    border-radius: '{rounded.lg}'
    padding: '{spacing.card-padding}'
  badge-success:
    background: '{colors.success-subtle}'
    color: '{colors.success}'
    border: '1px solid {colors.success-border}'
    border-radius: '{rounded.full}'
    padding: '2px 8px'
    font-size: '{typography.ui-sm.fontSize}'
    font-weight: '500'
  badge-warning:
    background: '{colors.warning-subtle}'
    color: '{colors.warning}'
    border: '1px solid {colors.warning-border}'
    border-radius: '{rounded.full}'
    padding: '2px 8px'
    font-size: '{typography.ui-sm.fontSize}'
    font-weight: '500'
  badge-danger:
    background: '{colors.danger-subtle}'
    color: '{colors.danger}'
    border: '1px solid {colors.danger-border}'
    border-radius: '{rounded.full}'
    padding: '2px 8px'
    font-size: '{typography.ui-sm.fontSize}'
    font-weight: '500'
  badge-accent:
    background: '{colors.accent-subtle}'
    color: '{colors.accent-text}'
    border: '1px solid rgba(99,102,241,0.2)'
    border-radius: '{rounded.full}'
    padding: '2px 8px'
    font-size: '{typography.ui-sm.fontSize}'
    font-weight: '500'
  badge-muted:
    background: 'rgba(48,54,61,0.6)'
    color: '{colors.text-secondary}'
    border: '1px solid {colors.border-subtle}'
    border-radius: '{rounded.full}'
    padding: '2px 8px'
    font-size: '{typography.ui-sm.fontSize}'
  pipeline-stage-complete:
    background: '{colors.accent-subtle}'
    color: '{colors.accent-text}'
    border: '1px solid rgba(99,102,241,0.25)'
    border-radius: '{rounded.full}'
    padding: '3px 12px'
  pipeline-stage-active:
    background: '{colors.accent}'
    color: '#FFFFFF'
    border-radius: '{rounded.full}'
    padding: '3px 12px'
  pipeline-stage-pending:
    background: 'transparent'
    color: '{colors.text-muted}'
    border: '1px solid {colors.border-subtle}'
    border-radius: '{rounded.full}'
    padding: '3px 12px'
  diff-added:
    background: 'rgba(63,185,80,0.07)'
    border-left: '3px solid {colors.success}'
    color: '{colors.text-primary}'
    padding: '4px 12px'
  diff-removed:
    background: 'rgba(248,81,73,0.07)'
    border-left: '3px solid {colors.danger}'
    color: '{colors.text-secondary}'
    text-decoration: 'line-through'
    padding: '4px 12px'
  diff-unchanged:
    background: 'transparent'
    border-left: '3px solid transparent'
    padding: '4px 12px'
  agent-content-marker:
    border-left: '3px solid {colors.info}'
    background: '{colors.info-subtle}'
    padding: '12px 16px'
    border-radius: '0 {rounded.md} {rounded.md} 0'
  low-confidence-gate:
    background: '{colors.surface}'
    border: '1px solid {colors.danger-border}'
    border-radius: '{rounded.xl}'
    padding: '{spacing.8}'
    box-shadow: '{colors.shadow-overlay}'
  # Aggregate card — used in AGGREGATE_DISCOVERY / AGGREGATE_REVIEW stage panels
  aggregate-card:
    background: '{colors.surface}'
    border: '1px solid {colors.border}'
    border-radius: '{rounded.lg}'
    padding: '{spacing.card-padding}'
    box-shadow: '{colors.shadow-card}'
    hover-border: '{colors.accent}'
    hover-box-shadow: '{colors.shadow-glow-accent}'
    transition: '{colors.transition-smooth}'
  aggregate-card-skip:
    background: '{colors.surface}'
    border: '1px solid {colors.border-subtle}'
    border-radius: '{rounded.lg}'
    padding: '{spacing.card-padding}'
    opacity: '0.5'
  aggregate-discovery-banner:
    background: '{colors.glass-bg}'
    backdrop-filter: 'blur(12px)'
    border: '1px solid {colors.glass-border}'
    border-bottom: '2px solid {colors.accent}'
    padding: '12px 20px'
    box-shadow: '{colors.shadow-sm}'
  # ── Epic 10: Code Insight components ──────────────────────────────────────
  # Implied FK edge types — SVG stroke properties for ER diagram overlay
  implied-fk-edge-high:
    stroke: '{colors.success}'
    stroke-width: '2px'
    stroke-dasharray: 'none'
    opacity: '1.0'
  implied-fk-edge-medium:
    stroke: '{colors.warning}'
    stroke-width: '1.5px'
    stroke-dasharray: '6 3'
    opacity: '1.0'
  implied-fk-edge-low:
    stroke: '{colors.text-muted}'
    stroke-width: '1px'
    stroke-dasharray: '3 4'
    opacity: '0.6'
  implied-fk-edge-conflict:
    stroke: '{colors.conflict}'
    stroke-width: '2.5px'
    stroke-dasharray: 'none'
    opacity: '1.0'
  # Badge for CONFLICT confidence tier (orange)
  badge-conflict:
    background: '{colors.conflict-subtle}'
    color: '{colors.conflict}'
    border: '1px solid {colors.conflict-border}'
    border-radius: '{rounded.full}'
    padding: '2px 8px'
    font-size: '{typography.ui-sm.fontSize}'
    font-weight: '500'
  # Retrieval evidence sub-row inside MAPPING_REVIEW field table
  retrieval-evidence-row:
    background: '{colors.info-subtle}'
    border-left: '2px solid {colors.info}'
    padding: '3px 12px'
    font-size: '{typography.ui-sm.fontSize}'
    color: '{colors.text-secondary}'
    border-radius: '0 {rounded.sm} {rounded.sm} 0'
  # CONFLICT resolution sticky banner
  conflict-banner:
    background: '{colors.conflict-subtle}'
    border: '1px solid {colors.conflict-border}'
    border-left: '3px solid {colors.conflict}'
    border-radius: '{rounded.md}'
    padding: '10px 16px'
    color: '{colors.conflict}'
  # Bulk accept confirmation tray — slides up from bottom of viewport
  code-insight-bulk-tray:
    background: '{colors.surface-elevated}'
    border: '1px solid {colors.border}'
    border-top: '2px solid {colors.accent}'
    border-radius: '{rounded.lg} {rounded.lg} 0 0'
    padding: '{spacing.6}'
    box-shadow: '0 -4px 16px rgba(0,0,0,0.4)'
---

## Brand & Style

AgenticDBMigrator is a precision instrument. Developers trust it with production schemas; tech leads stake their approval on it. The visual identity follows a single rule: every pixel earns its place by increasing trust or reducing friction. Nothing decorates.

The aesthetic is **GitHub dark meets Linear precision** — deep slate surfaces, electric indigo as the sole brand color (reserved strictly for "interact here"), and two typography roles that make data feel as structured as it is. The tool has an opinion (the AI agent) and a contract (the human approval gate). The UI embodies that contract: agent-generated content is visually distinct and always explained; human actions are explicit, decisive, and reversible where possible.

Three principles driving every visual decision:

1. **Accuracy before aesthetics.** Information density is a feature. Tables and grids are first-class citizens. Never sacrifice a data column for visual breathing room.
2. **Color earns meaning.** Green = approved/success. Amber = pending/uncertain. Red = error/risk. Indigo = interaction/active. Nothing is colored for decoration.
3. **The agent is visible, not dominant.** AI content is marked with a blue left border and ⚡ label — always transparent about origin, never anonymous, never imitating human output.

Alignment references: **GitHub** (trusted, code-adjacent dark), **Linear** (precise, confident typography, clean density), **VS Code** (dark, data-dense, professional). Explicitly not: consumer SaaS dashboards with gradients, hero illustrations, and congratulatory animations.

## Colors

**Surface stack** — three depth levels expressed through background luminance:
- `{colors.background}` (`#0D1117`) — page background, sidebar chrome. Near-black slate, matches GitHub dark. Familiar to developers; immediately communicates "this is a developer tool."
- `{colors.surface}` (`#161B22`) — cards, panels, table content. Reads as raised without heavy borders.
- `{colors.surface-elevated}` (`#1C2128`) — dropdowns, hover rows, the CLARIFY overlay, modal interiors. The topmost readable layer.

**Borders:** `{colors.border}` for explicit separators (panel edges, card outlines); `{colors.border-subtle}` for delineation within surfaces (grid rows, section breaks inside cards).

**Text** — three roles, no exceptions:
- `{colors.text-primary}` — all active, readable text
- `{colors.text-secondary}` — metadata, timestamps, descriptions
- `{colors.text-muted}` — placeholders, disabled state, empty labels. If it's muted, it cannot be interacted with.

**Accent (Electric Indigo `{colors.accent}`)** — one brand color, one meaning: interaction. Primary buttons, active pipeline stage, selected rows, focus rings, progress fills. `{colors.accent-hover}` on hover. `{colors.accent-subtle}` as tinted background for selected/completed state. If indigo is showing, the user can act there. Never use indigo for status.

**Status semantics — hard rules:**
- `{colors.success}` (green): Approved, Migrated, Validated, Connected, High Confidence, test-passed
- `{colors.warning}` (amber): Pending Review, Changes Requested, Medium Confidence, in-progress, warnings
- `{colors.danger}` (red): Error, Failed, Low Confidence, connection failure, destructive
- `{colors.info}` (blue): Agent-generated content markers, informational callouts, CLARIFY stage

Each status color has a matching `-subtle` tinted surface background and `-border` 20% opacity variant for badge and callout backgrounds. Status colors are **always paired with an icon** — never color alone.

## Typography

Two font families. The boundary between them is semantically meaningful — not a stylistic choice.

**Inter** — all UI text: navigation labels, panel headings, descriptions, reasoning paragraphs, error messages, action buttons, form labels, microcopy. When reading Inter, the user is reading human communication.

**JetBrains Mono** — all data: table names, column names, Elasticsearch field names and types (`keyword`, `text`, `nested`, `object`), JSON content, connection strings, config keys, index names. When reading JetBrains Mono, the user is reading data or code. The font switch is a semantic signal built into every render.

**Scale discipline:**
- `{typography.ui-xs}` (11px) — badge labels, timestamps in dense grids, sub-labels
- `{typography.ui-sm}` (12px) — table cell values, metadata, secondary descriptions
- `{typography.mono-sm}` (11px mono) — compact data values in badges or inline
- `{typography.mono}` (13px mono) — all standalone data fields, JSON blocks, field tables
- `{typography.ui}` (14px) — base: descriptions, form content, body text
- `{typography.ui-md}` (15px) — agent reasoning paragraphs, section introductions
- `{typography.ui-lg}` (16px) — section headings, panel headers
- `{typography.heading}` (16px semibold) — card titles, major panel labels
- `{typography.heading-lg}` (20px semibold) — page-level titles (Settings, Tech Lead Review header)
- `{typography.heading-sm}` (11px, uppercase, 0.08em tracking) — section labels inside panels ("TABLE STATUS", "AGENT QUESTIONS", "ERRORS")

Dashboard ceiling is 20px. This is a data instrument, not a page.

## Layout & Spacing

**Developer dashboard shell:**
- Left sidebar: fixed, `{spacing.sidebar-width-collapsed}` (56px) default — icon-only nav. Clicking the expand handle reveals `{spacing.sidebar-width-expanded}` (200px) with labels. Never auto-expands.
- Top of main content: Pipeline stages tracker, fixed `{spacing.pipeline-bar-height}` (52px), sticky.
- Main content body: ER Diagram panel fills top ~40vh. Below it: three equal-width panels — Table Status Grid | Agent Questions (or Action Items during non-CLARIFY stages) | Errors.
- Bottom: Progress Summary Bar during MIGRATE, fixed `{spacing.progress-bar-height}` (48px), sticky, appears only during active migration and disappears after VALIDATE.
- No footer, no secondary nav.

**Tech Lead review shell:**
- No sidebar. Single-column, `max-width: 760px`, horizontally centered.
- Sticky summary bar: 56px, fixed at top.
- Mapping cards stacked vertically with `{spacing.section-gap}` between them.
- Review page has no dashboard panels — sole purpose is mapping review.

**Spacing system:** 4px base unit. All internal component padding at `{spacing.card-padding}` (16px) or `{spacing.panel-padding}` (20px). Section separators at `{spacing.section-gap}` (24px). Major layout gaps at `{spacing.8}` (32px).

**Minimum supported viewport:** 1280 × 768px. Below 1280px, ER diagram panel scrolls horizontally; bottom three panels reflow to 2+1 column. No mobile layout — this is a desktop developer tool.

## Elevation & Depth

Three levels expressed through background luminance. Shadows appear only on overlapping floating layers.

1. **Background** (`{colors.background}`) — page shell, sidebar. No shadow.
2. **Content** (`{colors.surface}`) — cards, panels, rows. No shadow; border alone is sufficient to define edges on this dark surface.
3. **Overlay** (`{colors.surface-elevated}`) — dropdowns, tooltip panels, CLARIFY question overlay, the Low Confidence modal — `box-shadow: 0 8px 24px rgba(0,0,0,0.5), 0 0 0 1px {colors.border}`. Deep, dark shadow; reads as clearly above the content layer.

No colored drop-shadows. No glow effects. No gradient backgrounds on any surface.

## Shapes

- `{rounded.sm}` (4px) — small interactive items where sharpness matters: table cell badges, tiny chips
- `{rounded.md}` (6px) — buttons, input fields, small cards within panels, pipeline stage pills
- `{rounded.lg}` (8px) — main cards, panels, mapping cards, modals, panels
- `{rounded.xl}` (12px) — Low Confidence Gate modal only; larger radius signals greater visual weight/gravity
- `{rounded.full}` (pill) — all status badges (confidence, table status, action item status, nav notification counts)

No circles. No decorative rounded blobs. Corner radius is consistent across identical component types.

## Components

### Pipeline Stages Tracker
Twelve pills in a horizontal row connected by `1px` gradient lines. Stage label below each pill in `{typography.ui-xs}` (reduced from sm to accommodate 12 stages at 1280px minimum viewport).

> **Update (2026-06-18, Epic 10):** Pipeline now has 12 stages — CONNECT → ANALYZE → **CODE_INSIGHT** → CLARIFY → **AGGREGATE_DISCOVERY** → **AGGREGATE_REVIEW** → PROPOSE → REVIEW → APPROVE → MIGRATE → VALIDATE → COMPLETE. CODE_INSIGHT sits between ANALYZE and CLARIFY; it reads stored procedures and application code to discover implied FK relationships before CLARIFY questions are generated. If `code_insight.repo_path` is not configured in Settings, CODE_INSIGHT advances automatically in under 1 second (silent skip).

Stage pill dimensions: `min-width: 24px`, `padding: 3px 6px` (tightened from 3px 8px to fit 12 stages). Labels abbreviated at ≤1440px: "C.Insight" / "Agg. Disc." / "Agg. Rev." At ≤1280px, all labels show icon only and appear in a tooltip on hover.

States:
- **Complete** — `{components.pipeline-stage-complete}`: indigo-tinted pill, `✓` icon left of label, connector line to its right fills `{colors.accent}` at 40% opacity with gradient fade from accent toward transparent
- **Active** — `{components.pipeline-stage-active}`: gradient `{colors.gradient-accent}` background, white label, `box-shadow: {colors.shadow-glow-accent}`, pulse animation (opacity 1 → 0.85 → 1, 2s infinite ease-in-out). Subtle — not a strobe.
- **Pending** — `{components.pipeline-stage-pending}`: outline pill, muted label, no icon

The connector line between **CLARIFY** and **AGGREGATE_DISCOVERY** and between **AGGREGATE_REVIEW** and **PROPOSE** uses `{colors.info}` at 30% opacity when AGGREGATE_DISCOVERY is active, signaling the AI inference sub-pipeline.

Clicking a completed stage opens a read-only summary sheet (slides in from right, 300ms `{colors.transition-smooth}`). No click action on pending stages.

### Confidence Badge
Three variants using `{components.badge-success}` (High), `{components.badge-warning}` (Medium), `{components.badge-danger}` (Low).

Low badge always paired with `⚠` icon. Every confidence badge — regardless of level — has an `aria-describedby` tooltip on hover/focus showing the agent's uncertainty reasoning in plain text.

### Mapping Card (Tech Lead Review)
Structure — order is intentional: reasoning before data:
1. **Header row:** Index name in `{typography.heading}` with `{typography.mono}` applied to the index name string itself; confidence badge; status badge. Flex row, space-between.
2. **Reasoning block** (`{components.agent-content-marker}`): ⚡ label ("Agent reasoning") in `{typography.heading-sm}` info-blue; then the reasoning paragraph in `{typography.ui-md}` Inter. Blue left border marks this as AI-generated.
3. **Divider:** `1px {colors.border-subtle}`
4. **Field table:** Header row (`{typography.heading-sm}`) → data rows in `{typography.mono}`. Three columns: Field name | Elasticsearch type | Source SQL column. Full-width table, fixed-layout, no horizontal scroll for ≤8 columns.
5. **Git-diff view** (revision only): replaces field table. `{components.diff-added}`, `{components.diff-removed}`, `{components.diff-unchanged}` row variants. Added rows show green left border; removed rows show red left border + strikethrough. A "Viewing revision N vs. N-1" label appears at top.
6. **Action row:** NL feedback textarea (always visible, `{components.textarea}`, placeholder: "Tell the agent what to change — e.g. 'Move address fields into a nested object'") + "Edit Fields" secondary button + confidence-aware Approve button.

**Confidence-aware Approve button behavior:**
- High/Medium: `{components.button-primary}` "Approve Mapping" — active immediately
- Low: `{components.button-primary}` replaced by `{components.button-danger}` "Acknowledge Risk" — clicking opens Low Confidence Gate modal; Approve unlocks only after acknowledgment

### Low Confidence Gate Modal
Full-viewport overlay (`rgba(0,0,0,0.8)` backdrop). Centered content block, `max-width: 480px`, `{components.low-confidence-gate}`:
1. Danger icon + "Low Confidence Mapping" heading (`{typography.heading-lg}`, `{colors.danger}`)
2. Index name in `{typography.mono}`
3. Agent uncertainty reason in `{components.agent-content-marker}`
4. Affected row count: "~N,NNN,NNN rows in [N] source tables"
5. Text confirmation input: `{components.input}`, placeholder "Type APPROVE to confirm"
6. Button row: "Confirm Approval" primary (disabled until text matches `APPROVE` case-insensitively) + "Cancel" ghost

**Not dismissable** by Escape or backdrop click. Only Cancel or Confirm. This is intentional — the friction is the feature.

### Agent Question Card (CLARIFY Panel)
`{components.agent-content-marker}` outer container. Internal structure:
1. `⚡` icon + "Agent infers:" in `{typography.heading-sm}` `{colors.info}`
2. Question text in `{typography.ui-md}`
3. Proposed answer: pre-filled editable input `{components.input}` with a relationship type selector (dropdown)
4. **Downstream impact preview** — `{components.card-elevated}` block: "If confirmed: `[tableA]` + `[tableB]` → index `[index_name]` (embedded). Affects N proposed mappings." All table/index names in mono. This block is the critical visibility the architecture requires — never omit it.
5. Button row: "Confirm" (`{components.button-primary}`) / "Edit & Confirm" (`{components.button-secondary}`) / "Define Manually" (`{components.button-ghost}`)

Answered cards collapse to a single compact row showing: question summary + confirmed answer badge. Expandable via chevron.

Panel header: "N of M relationships confirmed · Auto-saved 2 min ago" in `{typography.ui-sm}` `{colors.text-secondary}`.

### Status Badge
All table and action-item statuses rendered as pills using badge components:

| Status | Component | Icon |
|---|---|---|
| Analyzing | `badge-accent` | animated dots |
| Proposed | `badge-accent` | — |
| Under Review | `badge-warning` | — |
| Approved | `badge-success` | ✓ |
| Migrating N% | `badge-accent` | progress inline |
| Migrated | `badge-success` | ✓ |
| Validated | `badge-success` | ✓ |
| Flagged | `badge-warning` | ⚠ |
| Error | `badge-danger` | ✕ |
| Changes Requested | `badge-danger` | ← |

### Errors Panel Card
`{colors.surface}` background, `3px solid {colors.danger}` left border. Internal layout:
- Row 1: Stage tag (`{components.badge-muted}`, mono text) + Table name (`{typography.heading-sm}` mono, `{colors.text-primary}`)
- Row 2: Plain-language error message (`{typography.ui}`) — never a raw stack trace
- Row 3: Suggested action + Retry button (when applicable)
- Collapsed "Technical details" chevron (developer view only; shows sanitized non-PII detail)

### ER Diagram Node
D3-rendered SVG `<rect>` with rounded corners (`rx="6"`). Fill maps to status color: `{colors.surface}` (unanalyzed) → `{colors.accent-subtle}` (eligible) → `{colors.warning-subtle}` (flagged) → `{colors.info-subtle}` (analyzing) → `{colors.success-subtle}` (migrated). Label: table name in `{typography.mono-sm}` `{colors.text-primary}`. Stroke: matching status border color.

On hover: tooltip `{components.card-elevated}` showing table name (mono), row count, current status badge. On click: detail slide-over.

Color transitions animate at 300ms ease — real-time status changes are visually smooth.

### Aggregate Card (AGGREGATE_DISCOVERY / AGGREGATE_REVIEW)

Rendered in the centre-bottom panel slot on the Developer dashboard during AGGREGATE_DISCOVERY and AGGREGATE_REVIEW stages.

Structure per card — order is intentional: proposed boundary first, then ownership evidence, then skip toggle:

1. **Header row:** Aggregate root table name in `{typography.heading}` with `{typography.mono}` applied to the name string itself; a `badge-accent` "Aggregate Root" chip; optional `badge-muted` skip chip if `skip=true`. Flex row, space-between.
2. **Owned tables row:** `{typography.heading-sm}` label "OWNS" (uppercase, muted); then `{typography.mono-sm}` chips for each owned child table in `{components.badge-muted}`. If no owned tables: "No child tables (standalone index)."
3. **Agent reasoning block** (`{components.agent-content-marker}`): ⚡ label in `{typography.heading-sm}` info-blue; reasoning text in `{typography.ui}`. Only shown when reasoning is non-empty.
4. **Proposed index name row:** `{typography.heading-sm}` label "INDEX NAME"; editable `{components.input}` pre-filled with `index_name` from LLM output. Tech Lead/Developer can rename inline before approving.
5. **Skip toggle row:** Checkbox + "Skip this aggregate — exclude from Elasticsearch migration". When checked: card dims to `{components.aggregate-card-skip}`, index name field grays out.
6. **Action:** No per-card action button in AGGREGATE_DISCOVERY (cards are read-only pending review). In AGGREGATE_REVIEW: card body becomes editable; "Save Changes" ghost button appears when any field is modified.

Panel footer during AGGREGATE_REVIEW: "Approve All Aggregates" primary button (full-width). Disabled until all non-skipped aggregates have a valid index name. Clicking sends `POST /api/aggregate-review/approve` with the edited list.

`{components.aggregate-card}` on hover: border transitions to `{colors.accent}` with `{colors.shadow-glow-accent}` — communicates "you can edit this".

### Code Insight Components (Epic 10)

> **Added (2026-06-18):** The CODE_INSIGHT stage surfaces a new review workflow for implied FK relationships discovered from stored procedures and application code. Four new SVG edge types overlay the existing ER diagram. A hybrid list+graph review panel handles large schemas (200+ tables) without visual overload.

#### Implied FK Edge Types (ER Diagram Overlay)

Four edge variants layered on top of existing schema FK edges. Applied to D3 `<line>` / `<path>` elements. Existing schema FK edges remain unchanged (grey solid 1px) and are never styled by these tokens.

| Tier | Component | Visual treatment |
|---|---|---|
| HIGH | `{components.implied-fk-edge-high}` | Solid green 2px, directional arrowhead |
| MEDIUM | `{components.implied-fk-edge-medium}` | Amber dashed 1.5px (6 3 pattern), arrowhead |
| LOW | `{components.implied-fk-edge-low}` | Grey dotted 1px (3 4 pattern), arrowhead, 60% opacity |
| CONFLICT | `{components.implied-fk-edge-conflict}` | Orange solid 2.5px, `⚠` SVG icon centered on edge path |

Unaccepted implied edges render at 0.6 opacity. Accepted edges render at 1.0 opacity. When a tier filter chip is toggled OFF, that tier's edges render at 0.15 opacity (still present spatially, effectively invisible).

#### Implied FK List Row

Each row: `FromTable → ToTable` pair in `{typography.mono-sm}` | confidence badge | source evidence indicator (filled dots: ●●● = 3+ sources, ●●○ = 2, ●○○ = 1) | `[✓]` `[✗]` action pair.

- Accepted rows: `{components.diff-added}` tint (green left border, success-subtle background)
- Rejected rows: `{components.diff-removed}` tint (red left border, strikethrough on table names)
- CONFLICT rows: `3px solid {colors.conflict}` left border, `{colors.conflict-subtle}` at 30% opacity background; action pair replaced by `[Resolve →]` button

#### CONFLICT Resolution Sticky Banner

`{components.conflict-banner}` — appears below the pipeline tracker during CODE_INSIGHT review when any CONFLICT exists. Contains two clauses (hard gate + soft gate) and two ghost action buttons: `[Jump to next conflict →]` and `[Defer N with agent recommendation →]`. The `[Defer N]` button is hidden when all remaining CONFLICTs are on aggregate root tables (hard gate — no deferral available).

#### Bulk Accept Confirmation Tray

`{components.code-insight-bulk-tray}` — slides up from the bottom of the viewport (`300ms {colors.transition-smooth}`). Not a modal — does not trap focus and does not dim the background. The Implied FK List behind it remains interactive. Tray content: count + source breakdown + coverage summary + micro-list (max 8 visible rows, scrollable) + "Confirm" primary + "Review individually" secondary. Dismissed by Confirm, "Review individually", or Escape.

#### Retrieval Evidence Sub-row (MAPPING_REVIEW)

`{components.retrieval-evidence-row}` — a collapsible sub-row below individual field rows in the MAPPING_REVIEW field table. Triggered by a `▼` chevron at the row's right edge. Collapsed by default (table layout unchanged). Content: plain-language evidence string in `{typography.ui-sm}`. Examples:
- "keyword — used in 14 WHERE = clauses (SP_GetPatient ×8, PatientRepo.cs ×6)"
- "text — LIKE search pattern in 3 stored procedures"
- "date — BETWEEN range in 5 queries across 2 files"

Fields with annotation-driven type: `{components.badge-accent}` "code insight" label next to the ES type in the row.
Fields with no retrieval evidence: `{components.badge-muted}` "heuristic" label. No chevron, no empty sub-row.

### Premium UI Refinements

> **Update (2026-06-18):** The following refinements bring the UI from "functional and correct" to "premium and modern" while preserving all DESIGN.md principles. No gradients on data surfaces; gradients are reserved for interactive chrome only.

**Glass sidebar & sticky bars:** Sidebar and pipeline tracker use `{colors.glass-bg}` + `backdrop-filter: blur(12px)` so the ER diagram content shows through subtly. Border becomes `{colors.glass-border}`. This eliminates the hard wall between sidebar chrome and content — premium apps (Vercel, Raycast, Linear) all use this pattern.

**Gradient CTAs:** Primary buttons on hover switch from flat `{colors.accent}` to `{colors.gradient-accent}`. The gradient is always on hover/active state — never on default — so the design still communicates "this is interactive" via indigo; the gradient signals "you're about to act."

**Shadow depth:** Cards and panels use `{colors.shadow-card}`. Overlays (modals, dropdowns, the Low Confidence Gate) use `{colors.shadow-overlay}`. These are the only two shadow values used — no per-component custom shadows.

**Focus glow:** Focus rings upgraded from plain outline to `{colors.shadow-glow-accent}` (2px indigo ring + 4px diffuse glow). Same semantic, significantly more premium feel.

**Micro-interactions:**
- Sidebar items: `transform: translateX(1px)` on hover (subtle rightward nudge)
- Stage pills: `transform: scale(1.04)` on active state (very subtle — just enough to feel "selected")
- Card hover: border color transition + shadow transition, both at `{colors.transition-smooth}`
- Badge count increment: `transform: scale(1.15)` → `scale(1)` at `{colors.transition-base}`
- Approval actions: button transitions to success color (200ms) before re-render

**Typography refinement:** Agent reasoning paragraphs use `{typography.ui-md}` (15px) with `line-height: 1.7` (up from 1.6) — readability improvement for multi-sentence reasoning blocks.

## Do's and Don'ts

| Do | Don't |
|---|---|
| Use `{typography.mono}` for ALL table names, column names, field names, and types — in every context | Mix Inter and mono for the same data values depending on context |
| Mark every agent-generated block with `{components.agent-content-marker}` (blue border + ⚡ label) | Let AI output appear without a visible origin marker |
| Place reasoning before the field table in every mapping card | Lead with JSON/technical output before explaining the reasoning |
| Use the Low Confidence Gate modal (full viewport, type-to-confirm) for all Low Confidence approvals | Use a checkbox, tooltip, or inline acknowledgment for Low Confidence |
| Reserve `{colors.accent}` (indigo) for interaction/active state only | Use indigo for success states, status badges, or decoration |
| Pair every status color with an icon | Rely on color alone to convey status (fails accessibility) |
| Show the downstream impact preview in every CLARIFY question card | Omit the consequence preview to save space |
| Animate only on state change (progress fill, node color, badge count increment) | Add decorative animations, celebration sequences, or loading spinners for fast operations |
| Keep sidebar collapsed (56px icons) by default | Auto-expand the sidebar on any state change |
| Sanitize all errors through plain-language messages | Show raw stack traces, exception class names, or PII in any error surface |
