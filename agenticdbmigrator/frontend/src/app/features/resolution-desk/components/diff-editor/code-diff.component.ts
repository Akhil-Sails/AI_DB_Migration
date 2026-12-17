import { Component, computed, input } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { ExceptionResponse } from '../../exception.model';

interface ImpliedSignal {
  from_table: string;
  to_table: string;
  cardinality: string;
  source_name: string;
  source_type: string;
  frequency: number;
  source_age_years: number;
  obsolete: boolean;
  has_dynamic_sql: boolean;
}

const CARDINALITY_LABELS: Record<string, string> = {
  one_to_one:  '1 : 1',
  one_to_many: '1 : N',
  many_to_one: 'N : 1',
  many_to_many: 'N : N',
};

function fmtCardinality(raw: string): string {
  return CARDINALITY_LABELS[raw] ?? raw;
}

@Component({
  selector: 'app-code-diff',
  standalone: true,
  imports: [DecimalPipe],
  template: `
    @if (exception().source === 'implied_relationship' && signals().length) {
      <div class="implied-container">

        <div class="implied-header">
          <i class="ph ph-graph"></i>
          <span class="header-label">Implied Relationship Signals</span>
          @if (hasConflict()) {
            <span class="conflict-badge">
              <i class="ph ph-warning"></i> Cardinality conflict — review before accepting
            </span>
          }
        </div>

        <div class="cardinality-summary">
          <span class="summary-label">Cardinalities found:</span>
          @for (c of uniqueCardinalities(); track c) {
            <span class="cardinality-pill" [class.pill-conflict]="hasConflict()">
              {{ fmtCardinality(c) }}
            </span>
          }
          @if (hasConflict()) {
            <span class="summary-hint">
              {{ dominantCardinality() ? fmtCardinality(dominantCardinality()!) + ' appears most often' : '' }}
            </span>
          }
        </div>

        <table class="signals-table">
          <thead>
            <tr>
              <th>Source name</th>
              <th>Type</th>
              <th>Cardinality</th>
              <th>Dynamic SQL</th>
              <th>Obsolete</th>
              <th>Age (yrs)</th>
            </tr>
          </thead>
          <tbody>
            @for (s of signals(); track s.source_name) {
              <tr [class.row-outlier]="hasConflict() && s.cardinality !== dominantCardinality()"
                  [class.row-obsolete]="s.obsolete">
                <td class="col-source" [title]="s.source_name">{{ s.source_name }}</td>
                <td class="col-type">{{ s.source_type === 'stored_proc' ? 'Stored Proc' : s.source_type }}</td>
                <td class="col-cardinality">
                  <span class="cardinality-tag"
                        [class.tag-conflict]="hasConflict() && s.cardinality !== dominantCardinality()"
                        [class.tag-ok]="!hasConflict() || s.cardinality === dominantCardinality()">
                    {{ fmtCardinality(s.cardinality) }}
                  </span>
                </td>
                <td class="col-flag" [class.flag-warn]="s.has_dynamic_sql">
                  {{ s.has_dynamic_sql ? 'Yes' : '—' }}
                </td>
                <td class="col-flag" [class.flag-warn]="s.obsolete">
                  {{ s.obsolete ? 'Yes' : '—' }}
                </td>
                <td class="col-age">{{ s.source_age_years | number:'1.1-1' }}</td>
              </tr>
            }
          </tbody>
        </table>

        @if (hasDynamicSql()) {
          <div class="notice notice-warn">
            <i class="ph ph-info"></i>
            One or more sources use dynamic SQL — the join pattern may be runtime-generated, not a guaranteed schema constraint.
          </div>
        }

      </div>
    } @else {
      <div class="code-diff-container">
        <div class="diff-header">
          <i class="ph ph-file-code"></i> Detail
        </div>
        <div class="diff-content">
          <pre><code>{{ exception().detail }}</code></pre>
        </div>
      </div>
    }
  `,
  styles: [`
    /* ── Implied relationship renderer ─────────────────────────────────── */

    .implied-container {
      background: var(--color-surface);
      border: 1px solid var(--color-border-subtle);
      border-radius: 8px;
      overflow: hidden;
    }

    .implied-header {
      display: flex;
      align-items: center;
      gap: 0.625rem;
      padding: 0.75rem 1rem;
      background: var(--color-surface-hover);
      border-bottom: 1px solid var(--color-border-subtle);
      font-size: 0.875rem;
      font-weight: 600;

      .header-label { flex: 1; }
    }

    .conflict-badge {
      display: flex;
      align-items: center;
      gap: 0.375rem;
      font-size: 0.75rem;
      font-weight: 600;
      color: var(--color-warning, #b45309);
      background: var(--color-warning-subtle, #fef3c7);
      padding: 0.25rem 0.625rem;
      border-radius: 4px;
    }

    .cardinality-summary {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      padding: 0.625rem 1rem;
      border-bottom: 1px solid var(--color-border-subtle);
      font-size: 0.8125rem;
      flex-wrap: wrap;

      .summary-label {
        color: var(--color-text-secondary);
        font-weight: 500;
      }

      .summary-hint {
        color: var(--color-text-muted);
        font-size: 0.75rem;
        margin-left: 0.25rem;
      }
    }

    .cardinality-pill {
      font-family: var(--font-mono, monospace);
      font-size: 0.75rem;
      font-weight: 700;
      padding: 0.2rem 0.6rem;
      border-radius: 4px;
      background: var(--color-background);
      border: 1px solid var(--color-border-subtle);
      color: var(--color-text-primary);

      &.pill-conflict {
        background: var(--color-warning-subtle, #fef3c7);
        border-color: var(--color-warning, #b45309);
        color: var(--color-warning, #b45309);
      }
    }

    /* ── Signals table ──────────────────────────────────────────────── */

    .signals-table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.8125rem;

      thead tr {
        background: var(--color-surface-hover);
      }

      th {
        padding: 0.5rem 0.875rem;
        text-align: left;
        font-weight: 600;
        font-size: 0.75rem;
        color: var(--color-text-secondary);
        border-bottom: 1px solid var(--color-border-subtle);
        white-space: nowrap;
      }

      td {
        padding: 0.625rem 0.875rem;
        border-bottom: 1px solid var(--color-border-subtle);
        vertical-align: middle;
      }

      tr:last-child td { border-bottom: none; }

      tr.row-outlier {
        background: color-mix(in srgb, var(--color-warning-subtle, #fef3c7) 40%, transparent);
      }

      tr.row-obsolete {
        opacity: 0.55;
      }
    }

    .col-source {
      font-family: var(--font-mono, monospace);
      font-size: 0.75rem;
      max-width: 260px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .col-type {
      color: var(--color-text-secondary);
      white-space: nowrap;
    }

    .cardinality-tag {
      font-family: var(--font-mono, monospace);
      font-size: 0.75rem;
      font-weight: 700;
      padding: 0.175rem 0.5rem;
      border-radius: 4px;

      &.tag-ok {
        background: var(--color-success-subtle, #d1fae5);
        color: var(--color-success, #065f46);
      }

      &.tag-conflict {
        background: var(--color-warning-subtle, #fef3c7);
        color: var(--color-warning, #b45309);
      }
    }

    .col-flag {
      color: var(--color-text-secondary);
      text-align: center;

      &.flag-warn {
        color: var(--color-warning, #b45309);
        font-weight: 600;
      }
    }

    .col-age {
      color: var(--color-text-muted);
      text-align: right;
      font-variant-numeric: tabular-nums;
    }

    /* ── Notice bar ─────────────────────────────────────────────────── */

    .notice {
      display: flex;
      align-items: flex-start;
      gap: 0.5rem;
      padding: 0.75rem 1rem;
      font-size: 0.8125rem;
      border-top: 1px solid var(--color-border-subtle);

      &.notice-warn {
        background: var(--color-warning-subtle, #fef3c7);
        color: var(--color-warning, #92400e);
      }

      i { margin-top: 1px; flex-shrink: 0; }
    }

    /* ── Fallback (join_validation / plain text) ─────────────────── */

    .code-diff-container {
      background: var(--color-surface);
      border: 1px solid var(--color-border-subtle);
      border-radius: 8px;
      overflow: hidden;
    }

    .diff-header {
      padding: 0.75rem 1rem;
      background: var(--color-surface-hover);
      border-bottom: 1px solid var(--color-border-subtle);
      font-family: var(--font-mono, monospace);
      font-size: 0.875rem;
      display: flex;
      align-items: center;
      gap: 0.5rem;
    }

    .diff-content {
      padding: 1rem;
      background: var(--color-background);
      font-family: var(--font-mono, monospace);
      font-size: 0.875rem;
      overflow-x: auto;

      pre { margin: 0; }
    }
  `]
})
export class CodeDiffComponent {
  exception = input.required<ExceptionResponse>();

  readonly signals = computed<ImpliedSignal[]>(() => {
    if (this.exception().source !== 'implied_relationship') return [];
    try {
      const parsed = JSON.parse(this.exception().detail);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  });

  readonly uniqueCardinalities = computed(() => [
    ...new Set(this.signals().map((s) => s.cardinality)),
  ]);

  readonly hasConflict = computed(() => this.uniqueCardinalities().length > 1);

  readonly dominantCardinality = computed<string | null>(() => {
    const signals = this.signals();
    if (!signals.length) return null;
    const freq: Record<string, number> = {};
    for (const s of signals) freq[s.cardinality] = (freq[s.cardinality] ?? 0) + 1;
    return Object.entries(freq).sort((a, b) => b[1] - a[1])[0][0];
  });

  readonly hasDynamicSql = computed(() => this.signals().some((s) => s.has_dynamic_sql));

  readonly fmtCardinality = fmtCardinality;
}
