import { Component, computed, inject, OnInit, signal, effect } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { Router } from '@angular/router';
import { ResolutionDeskService } from './services/resolution-desk.service';
import { ExceptionsQueueComponent } from './components/exceptions-queue/exceptions-queue.component';
import { DiffEditorComponent } from './components/diff-editor/diff-editor.component';
import { CopilotPanelComponent } from './components/copilot-panel/copilot-panel.component';
import { DashboardService } from '../dashboard/dashboard.service';
import { environment } from '../../../environments/environment';

/** Actions that remove the item from the open queue; the rest (feedback/edit) revise it in place. */
const TERMINAL_ACTIONS = new Set([
  'mapping:approve', 'mapping:reject',
  'implied:accept', 'implied:reject',
  'join:accept_fix', 'join:keep_as_is', 'join:not_a_bug',
  'action:resolve', 'error:dismiss',
]);

@Component({
  selector: 'app-resolution-desk',
  standalone: true,
  imports: [CommonModule, ExceptionsQueueComponent, DiffEditorComponent, CopilotPanelComponent],
  template: `
    @if (schemaCleared()) {
      <div class="migration-ready-bar">
        <div class="bar-left">
          <i class="ph ph-check-circle"></i>
          <span class="bar-title">All schema mappings approved</span>
          @if (remainingCount() > 0) {
            <span class="bar-sub">{{ remainingCount() }} non-schema exception{{ remainingCount() === 1 ? '' : 's' }} remaining — these do not block migration</span>
          } @else {
            <span class="bar-sub">Queue is fully resolved</span>
          }
        </div>
        <div class="bar-actions" style="display: flex; align-items: center; gap: 1rem;">
          <label class="risk-report-toggle" style="display: flex; align-items: center; gap: 0.5rem; font-size: 0.875rem; color: var(--color-text-secondary); cursor: pointer;">
            <input type="checkbox" [checked]="skipRiskReport()" (change)="toggleSkipRiskReport($event)">
            Skip Pre-Migration Risk Report
          </label>
          <button
            class="btn-start-migration"
            [disabled]="migrating()"
            (click)="startMigration()"
          >
            @if (migrating()) {
              <i class="ph ph-circle-notch spin"></i> Starting…
            } @else {
              <i class="ph ph-play"></i> Start Migration
            }
          </button>
        </div>
      </div>
    }

    <div class="desk-layout">
      <div class="queue-pane">
        @if (loading() && exceptions().length === 0) {
          <div class="queue-skeleton">
            @for (i of [1,2,3,4,5]; track i) {
              <div class="skeleton-row"></div>
            }
          </div>
        } @else if (error()) {
          <div class="state-message error">
            <i class="ph ph-warning-circle"></i>
            <p>Couldn't load exceptions.</p>
            <button class="btn-retry" (click)="reload()">Retry</button>
          </div>
        } @else {
          <app-exceptions-queue
            [exceptions]="exceptions()"
            [selectedExceptionId]="selectedId()"
            (selectException)="selectException($event)"
            (approveMany)="approveMany($event)"
          ></app-exceptions-queue>
        }
      </div>
      <div class="editor-pane">
        @if (selectedException()) {
          <app-diff-editor
            [exception]="selectedException()!"
            (action)="onAction($event)"
          ></app-diff-editor>
        } @else {
          <div class="empty-editor">
            <i class="ph ph-magic-wand"></i>
            <p>Select an exception from the queue to review and resolve.</p>
          </div>
        }
      </div>
      <app-copilot-panel
        [exception]="selectedException()"
      ></app-copilot-panel>
    </div>
  `,
  styles: [`
    :host {
      display: flex;
      flex-direction: column;
      height: 100%;
      overflow: hidden;
    }

    /* ── Migration-ready banner ───────────────────────────────────────── */

    .migration-ready-bar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding: 0.75rem 1.25rem;
      background: var(--color-success-subtle, #d1fae5);
      border-bottom: 1px solid var(--color-success-border, #6ee7b7);
      flex-shrink: 0;
    }

    .bar-left {
      display: flex;
      align-items: center;
      gap: 0.625rem;
      min-width: 0;

      i {
        font-size: 1.25rem;
        color: var(--color-success, #065f46);
        flex-shrink: 0;
      }
    }

    .bar-title {
      font-size: 0.875rem;
      font-weight: 600;
      color: var(--color-success, #065f46);
      white-space: nowrap;
    }

    .bar-sub {
      font-size: 0.8125rem;
      color: var(--color-success, #047857);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .btn-start-migration {
      display: flex;
      align-items: center;
      gap: 0.375rem;
      padding: 0.5rem 1.125rem;
      border-radius: var(--radius-md, 8px);
      border: none;
      background: var(--color-success, #065f46);
      color: #fff;
      font-size: 0.875rem;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
      flex-shrink: 0;
      transition: filter 0.15s;

      &:hover:not(:disabled) { filter: brightness(1.15); }
      &:disabled { opacity: 0.6; cursor: not-allowed; }

      i { font-size: 1rem; }
    }

    @keyframes spin {
      to { transform: rotate(360deg); }
    }
    .spin { animation: spin 0.8s linear infinite; }

    /* ── Desk layout ─────────────────────────────────────────────────── */

    .desk-layout {
      display: flex;
      flex: 1;
      min-height: 0;
      background: var(--color-surface);
      overflow: hidden;
    }

    .queue-pane {
      width: 320px;
      flex-shrink: 0;
      overflow: hidden;
    }

    .editor-pane {
      flex: 1;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      background: var(--color-background);
    }

    .empty-editor {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      height: 100%;
      color: var(--color-text-muted);

      i {
        font-size: 3rem;
        margin-bottom: 1rem;
        opacity: 0.5;
      }
    }

    .queue-skeleton {
      padding: 1rem;
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
    }

    .skeleton-row {
      height: 56px;
      border-radius: var(--radius-md, 8px);
      background: linear-gradient(90deg, var(--color-surface) 25%, var(--color-background) 37%, var(--color-surface) 63%);
      background-size: 400% 100%;
      animation: skeleton-shimmer 1.4s ease infinite;
    }

    @keyframes skeleton-shimmer {
      0% { background-position: 100% 50%; }
      100% { background-position: 0 50%; }
    }

    .state-message {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      height: 100%;
      padding: 2rem;
      text-align: center;
      color: var(--color-text-muted);

      i { font-size: 2.5rem; margin-bottom: 0.75rem; opacity: 0.6; }
      &.error i { color: var(--color-danger); }
    }

    .btn-retry {
      margin-top: 0.75rem;
      padding: 0.5rem 1rem;
      border-radius: var(--radius-md, 8px);
      border: 1px solid var(--color-border-subtle);
      background: var(--color-surface);
      color: var(--color-text-primary);
      cursor: pointer;
      font-weight: 500;

      &:hover { filter: brightness(0.95); }
    }

    @media (prefers-reduced-motion: reduce) {
      .skeleton-row { animation: none; }
      .spin { animation: none; }
    }
  `]
})
export class ResolutionDeskComponent implements OnInit {
  private service = inject(ResolutionDeskService);
  private http = inject(HttpClient);
  private router = inject(Router);
  private dashboardSvc = inject(DashboardService);

  exceptions = this.service.exceptions;
  loading = this.service.loading;
  error = this.service.error;
  selectedId = signal<string | null>(null);
  migrating = signal(false);
  skipRiskReport = signal(true);

  constructor() {
    effect(() => {
      const exs = this.exceptions();
      if (exs.length > 0 && !this.selectedId()) {
        this.selectedId.set(exs[0].id);
      }
    });
  }

  /** True once the first load completes and there are no open SCHEMA exceptions. */
  readonly schemaCleared = computed(() => {
    if (this.loading()) return false;
    if (!this.dashboardSvc.sessionId()) return false;
    return !this.exceptions().some(e => e.type === 'SCHEMA');
  });

  /** Count of non-SCHEMA exceptions still open (CODE / VALIDATION). */
  readonly remainingCount = computed(() =>
    this.exceptions().filter(e => e.type !== 'SCHEMA').length,
  );

  selectedException = computed(() => {
    const id = this.selectedId();
    if (!id) return null;
    return this.exceptions().find(e => e.id === id) || null;
  });

  ngOnInit() {
    this.service.loadExceptions();
  }

  reload() {
    this.service.loadExceptions();
  }

  selectException(id: string) {
    this.selectedId.set(id);
  }

  approveMany(mappingIds: string[]) {
    if (mappingIds.length === 0) return;
    if (!confirm(`Approve ${mappingIds.length} mapping${mappingIds.length === 1 ? '' : 's'} as proposed?`)) return;
    this.service.approveMappings(mappingIds)?.subscribe({
      error: (err) => console.error('Bulk approve failed', err),
    });
  }

  startMigration() {
    const sessionId = this.dashboardSvc.sessionId();
    if (!sessionId || this.migrating()) return;

    this.migrating.set(true);
    this.http
      .post(`${environment.apiUrl}/api/migration/start`, { 
        session_id: sessionId,
        skip_risk_report: this.skipRiskReport()
      })
      .subscribe({
        next: () => this.router.navigate(['/dashboard']),
        error: (err) => {
          console.error('Failed to start migration', err);
          this.migrating.set(false);
        },
      });
  }

  toggleSkipRiskReport(event: Event) {
    const checked = (event.target as HTMLInputElement).checked;
    this.skipRiskReport.set(checked);
  }

  onAction(event: { actionKey: string, payload?: any }) {
    const current = this.selectedException();
    if (!current) return;

    const isTerminal = TERMINAL_ACTIONS.has(event.actionKey);
    const nextId = isTerminal ? this.nextSelectableId(current.id) : current.id;

    this.service.resolveException(current.id, event.actionKey, event.payload)?.subscribe({
      next: () => {
        if (isTerminal) {
          this.selectedId.set(nextId);
        }
      },
      error: (err) => {
        console.error('Action failed', err);
      }
    });
  }

  private nextSelectableId(currentId: string): string | null {
    const list = this.exceptions();
    const idx = list.findIndex(e => e.id === currentId);
    if (idx === -1) return null;
    const neighbour = list[idx + 1] ?? list[idx - 1];
    return neighbour ? neighbour.id : null;
  }
}
