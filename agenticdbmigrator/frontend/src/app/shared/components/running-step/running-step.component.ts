import { HttpClient } from '@angular/common/http';
import { Component, computed, inject, input, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { PipelineService } from '../../../core/services/pipeline.service';
import { DestinationService } from '../../../core/services/destination.service';
import { SocketService } from '../../../core/services/socket.service';
import { ActiveMigrationService } from '../../../core/services/active-migration.service';
import { DashboardService } from '../../../features/dashboard/dashboard.service';
import { PipelineStage } from '../../models/pipeline-state.model';
import { environment } from '../../../../environments/environment';

const ORDER: PipelineStage[] = [
  'CONNECT', 'ANALYZE', 'CODE_INSIGHT', 'CODE_INSIGHT_REVIEW', 'CODE_INSIGHT_REVIEWED', 'CLARIFY',
  'AGGREGATE_DISCOVERY', 'AGGREGATE_REVIEW', 'AGGREGATE_REVIEWED', 'PROPOSE', 'REVIEW', 'APPROVE',
  'MIGRATE', 'VALIDATE', 'COMPLETE',
];
const PG_ORDER: PipelineStage[] = ['CONNECT', 'ANALYZE', 'COMPARE', 'MAP', 'REVIEW', 'APPROVE', 'MIGRATE', 'VALIDATE', 'COMPLETE'];
const LABEL: Record<string, string> = {
  COMPARE: 'Compare schemas', MAP: 'Map tables',
  CONNECT: 'Connecting', ANALYZE: 'Analyzing schema', CODE_INSIGHT: 'Scanning code', CODE_INSIGHT_REVIEW: 'Code insight review',
  CODE_INSIGHT_REVIEWED: 'Code insight reviewed', CLARIFY: 'Clarifying questions', AGGREGATE_DISCOVERY: 'Discovering aggregates',
  AGGREGATE_REVIEW: 'Aggregate review', AGGREGATE_REVIEWED: 'Aggregates reviewed', PROPOSE: 'Proposing mappings',
  REVIEW: 'Mapping review', APPROVE: 'Approval', MIGRATE: 'Migrating data', VALIDATE: 'Validating', COMPLETE: 'Complete',
};
// Stages that wait on a person; every other stage is the system working.
// What the person does at each PostgreSQL step (PostgreSQL panel on the dashboard).
const PG_TASK: Record<string, string> = {
  COMPARE: 'Run the schema comparison',
  MAP: 'Build the table mapping',
  REVIEW: 'Review the table mapping',
  APPROVE: 'Approve the mapping to enable the migration',
};
const WAITING = new Set<string>(['CODE_INSIGHT_REVIEW', 'CLARIFY', 'AGGREGATE_REVIEW', 'COMPARE', 'MAP', 'REVIEW', 'APPROVE']);

@Component({
  selector: 'app-running-step',
  standalone: true,
  template: `
    @if (visible()) {
      <div class="rs" [class.rs--compact]="compact()" role="status" aria-live="polite">
        <div class="rs__top">
          <span class="rs__dot" [class.rs__dot--run]="running()" [class.rs__dot--wait]="waiting()"></span>
          @if (migration.name()) { <span class="rs__name" title="Migration">{{ migration.name() }}</span> }
          <strong>{{ label() }}</strong>
          <span class="rs__sub">{{ detail() }}</span>
          <span class="rs__step">Step {{ index() + 1 }} of {{ total() }}</span>
        </div>
        <div class="rs__bar" [attr.aria-valuenow]="percent()" role="progressbar" aria-valuemin="0" aria-valuemax="100" [attr.aria-label]="label() + ' progress'">
          <div class="rs__fill" [class.rs__fill--indet]="running() && stepPercent() === null" [style.width.%]="running() && stepPercent() === null ? 100 : percent()"></div>
        </div>
      </div>
    }
  `,
  styles: [`
    .rs { padding: 10px 16px; background: #fff; border: 1px solid #d0d7de; border-radius: 8px; margin: 8px 0; font-size: 13px; }
    .rs--compact { padding: 4px 12px; margin: 0; border-radius: 0; border-width: 0 0 1px 0; font-size: 12px; }
    .rs__top { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
    .rs--compact .rs__top { margin-bottom: 3px; }
    .rs__name { font-weight: 600; padding: 1px 8px; border-radius: 10px; background: #ddf4ff; color: #0550ae; }
    .rs__sub { color: #57606a; flex: 1; }
    .rs__step { color: #57606a; font-variant-numeric: tabular-nums; }
    .rs__dot { width: 8px; height: 8px; border-radius: 50%; background: #1a7f37; }
    .rs__dot--run { background: #0969da; animation: rs-pulse 1.2s infinite; }
    .rs__dot--wait { background: #bf8700; }
    .rs__bar { height: 6px; background: #eaeef2; border-radius: 3px; overflow: hidden; }
    .rs__fill { height: 100%; background: #0969da; transition: width .4s; }
    .rs__fill--indet { background: linear-gradient(90deg, #0969da 0, #54aeff 50%, #0969da 100%); background-size: 200% 100%; animation: rs-slide 1.4s linear infinite; }
    @keyframes rs-pulse { 50% { opacity: .35; } }
    @keyframes rs-slide { to { background-position: -200% 0; } }
    @media (prefers-reduced-motion: reduce) { .rs__dot--run, .rs__fill--indet { animation: none; } }
  `],
})
export class RunningStepComponent {
  readonly compact = input(false);
  readonly migration = inject(ActiveMigrationService);
  private pipeline = inject(PipelineService);
  private dashboard = inject(DashboardService);
  private socket = inject(SocketService);
  private destination = inject(DestinationService);

  private http = inject(HttpClient);
  // PostgreSQL has the Code Insight step only when the settings name a repository (same rule as the stepper).
  private readonly codeInsightOn = signal(false);
  private readonly order = computed(() => {
    if (this.destination.engine() !== 'postgresql') return ORDER;
    return this.codeInsightOn() ? PG_ORDER.flatMap((s) => (s === 'ANALYZE' ? [s, 'CODE_INSIGHT' as PipelineStage] : [s])) : PG_ORDER;
  });
  readonly total = computed(() => this.order().length);
  private files = signal<{ done: number; total: number } | null>(null);

  readonly stage = this.pipeline.currentStage;
  readonly index = computed(() => Math.max(0, this.order().indexOf(this.stage())));
  // Approved, but no table has started yet: the person still has to press Start Migration.
  // Excluded tables (PostgreSQL mapping) are never loaded, so they don't count towards the migration.
  private readonly tables = computed(() => this.dashboard.tableStatuses().filter((r) => r.status !== 'excluded'));
  private readonly readyToStart = computed(() => {
    const rows = this.tables();
    return this.stage() === 'MIGRATE' && !this.dashboard.migrationDone() && rows.length > 0 && rows.every((r) => r.status === 'eligible' || r.status === 'approved');
  });
  readonly waiting = computed(() => WAITING.has(this.stage()) || this.readyToStart());
  private readonly finished = computed(() => this.stage() === 'MIGRATE' && !!this.dashboard.migrationDone());
  readonly running = computed(() => !this.waiting() && !this.finished() && this.stage() !== 'COMPLETE');
  readonly label = computed(() => (this.finished() ? 'Migration complete' : this.readyToStart() ? 'Ready to migrate' : LABEL[this.stage()] ?? this.stage()));
  // Hide until there is a session to talk about.
  readonly visible = computed(() => !!this.dashboard.sessionId() && this.stage() !== 'CONNECT' && (!this.compact() || this.stage() !== 'COMPLETE'));

  /** Progress inside the current step when the backend reports it; null = unknown (indeterminate). */
  readonly stepPercent = computed<number | null>(() => {
    const s = this.stage();
    if (s === 'CODE_INSIGHT') {
      const f = this.files();
      return f && f.total > 0 ? Math.round((f.done / f.total) * 100) : null;
    }
    if (s === 'MIGRATE') {
      if (this.finished()) return 100;
      const rows = this.tables();
      if (!rows.length) return null;
      const done = rows.filter((r) => r.status === 'migrated').length;
      const partial = rows.reduce((a, r) => a + (r.status === 'migrated' ? 0 : (r.progress ?? 0) / 100), 0);
      return Math.round(((done + partial) / rows.length) * 100);
    }
    return null;
  });

  /** Whole-pipeline percent: finished steps plus the share of the current one. */
  readonly percent = computed(() => {
    const base = this.index() / (this.total() - 1);
    const within = (this.stepPercent() ?? 0) / 100 / (this.total() - 1);
    return this.stage() === 'COMPLETE' ? 100 : Math.min(99, Math.round((base + within) * 100));
  });

  readonly detail = computed(() => {
    const s = this.stage(), sp = this.stepPercent();
    if (s === 'COMPLETE') return 'All steps finished';
    const md = this.dashboard.migrationDone();
    if (s === 'MIGRATE' && md) return `${md.done} of ${md.total} tables loaded`;
    const pgTask = this.destination.engine() === 'postgresql' ? PG_TASK[s] : undefined;
    if (pgTask) return pgTask;
    if (s === 'APPROVE' || this.readyToStart()) return 'Approved — ready to start the migration';
    if (this.waiting()) return 'Waiting for your review';
    if (s === 'CODE_INSIGHT' && this.files()) return `${this.files()!.done} of ${this.files()!.total} files`;
    if (s === 'MIGRATE' && sp !== null) {
      const rows = this.tables();
      return `${rows.filter((r) => r.status === 'migrated').length} of ${rows.length} tables`;
    }
    return 'Running…';
  });

  constructor() {
    this.http.get<{ data: { repo_path: string; enabled: boolean } }>(`${environment.apiUrl}/api/settings/code-insight`).subscribe({
      next: (r) => this.codeInsightOn.set(!!r.data?.enabled && !!r.data?.repo_path?.trim()),
      error: () => this.codeInsightOn.set(false),
    });
    this.socket.on<{ files_processed: number; total: number }>('code_insight:progress')
      .pipe(takeUntilDestroyed())
      .subscribe((e) => this.files.set({ done: e.files_processed, total: e.total }));
  }
}
