import { DecimalPipe } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  OnDestroy,
  ViewChild,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { DestinationService } from '../../../../core/services/destination.service';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { environment } from '../../../../../environments/environment';
import { PipelineService } from '../../../../core/services/pipeline.service';
import { SocketService } from '../../../../core/services/socket.service';
import { DashboardService } from '../../dashboard.service';

const FOCUSABLE_SELECTOR =
  'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';
const ANIMATION_MS = 2000;
const ETA_INTERVAL_MS = 30000;
const ETA_WARMUP_SECONDS = 30;

interface MigrationProgress {
  is_running: boolean;
  is_paused: boolean;
  tables_total: number;
  tables_complete: number;
  rows_migrated: number;
  tables: { table_name: string; rows_completed: number }[];
}

interface RiskReportItem {
  title: string;
  message: string;
  severity: string;
}

@Component({
  selector: 'app-progress-summary',
  templateUrl: './progress-summary.component.html',
  styleUrl: './progress-summary.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [DecimalPipe],
})
export class ProgressSummaryComponent implements OnDestroy {
  readonly dest = inject(DestinationService);
  private http = inject(HttpClient);
  private socket = inject(SocketService);
  private pipelineSvc = inject(PipelineService);
  private dashboardSvc = inject(DashboardService);

  @ViewChild('stopDialog') private stopDialogRef?: ElementRef<HTMLElement>;

  readonly visible = computed(() => {
    const stage = this.pipelineSvc.currentStage();
    return stage === 'MIGRATE' || stage === 'VALIDATE';
  });

  readonly tablesComplete = signal(0);
  readonly tablesTotal = signal(0);
  readonly rowsMigrated = signal(0);
  readonly displayedRows = signal(0);
  readonly isPaused = signal(false);
  readonly isRunning = signal(false);
  readonly eta = signal<string>('--');

  // Tracks whether any checkpoint records exist in the DB (tables with started/completed rows).
  // tables_total reflects plan count (always >0 after approval); this tracks actual work started.
  private readonly hasCheckpoints = signal(false);

  // True on fresh arrival at MIGRATE stage — no checkpoints yet, not running, not paused.
  readonly migrationNeverStarted = computed(
    () => !this.isRunning() && !this.isPaused() && !this.hasCheckpoints(),
  );

  // Every table loaded and nothing running or paused: the pre-migration report and Pause/Stop no longer apply.
  readonly migrationComplete = computed(
    () => !this.isRunning() && !this.isPaused() && this.tablesTotal() > 0 && this.tablesComplete() >= this.tablesTotal(),
  );

  readonly riskReport = signal<RiskReportItem[] | null>(null);
  readonly loadingRiskReport = signal(false);

  readonly pausePopoverOpen = signal(false);
  readonly stopModalOpen = signal(false);
  readonly actionError = signal('');

  readonly rowsTotal = computed(() =>
    this.dashboardSvc.tableStatuses().reduce((sum, t) => sum + (t.rowCount ?? 0), 0),
  );

  private startedAt: number | null = null;
  private animationFrame: number | null = null;
  private etaTimer: ReturnType<typeof setInterval> | null = null;
  private rowsByTable = new Map<string, number>();

  constructor() {
    effect(() => {
      const sessionId = this.dashboardSvc.sessionId();
      if (sessionId && this.visible()) {
        this.loadProgress(sessionId);
      }
    });

    effect(() => {
      const report = this.dashboardSvc.riskReport();
      if (report) {
        this.riskReport.set(report);
      }
    }, { allowSignalWrites: true });

    this.socket
      .on<{ table_name: string; rows_migrated: number }>('migration:progress_updated')
      .pipe(takeUntilDestroyed())
      .subscribe(({ table_name, rows_migrated }) => {
        this.rowsByTable.set(table_name, rows_migrated);
        this.recomputeRowsMigrated();
      });

    this.socket
      .on<{ table_name: string }>('migration:table_completed')
      .pipe(takeUntilDestroyed())
      .subscribe(() => {
        this.tablesComplete.update((v) => Math.min(v + 1, this.tablesTotal() || v + 1));
      });

    this.etaTimer = setInterval(() => this.updateEta(), ETA_INTERVAL_MS);
  }

  ngOnDestroy(): void {
    if (this.animationFrame !== null) cancelAnimationFrame(this.animationFrame);
    if (this.etaTimer !== null) clearInterval(this.etaTimer);
  }

  private startEtaTimer(): void {
    if (this.etaTimer !== null) clearInterval(this.etaTimer);
    this.etaTimer = setInterval(() => this.updateEta(), ETA_INTERVAL_MS);
  }

  private loadProgress(sessionId: string): void {
    this.http
      .get<{ data: MigrationProgress }>(`${environment.apiUrl}/api/migration/progress`, {
        params: { session_id: sessionId },
      })
      .subscribe((res) => {
        const p = res.data;
        this.isRunning.set(p.is_running);
        this.isPaused.set(p.is_paused);
        this.tablesTotal.set(p.tables_total);
        this.tablesComplete.set(p.tables_complete);
        this.dashboardSvc.migrationDone.set(this.migrationComplete() ? { done: p.tables_complete, total: p.tables_total } : null);

        // If it's not running, not paused, and no tables have started migrating rows,
        // it's considered "never started".
        this.hasCheckpoints.set(p.tables.length > 0);

        if (this.migrationNeverStarted()) {
          this.loadRiskReport(sessionId);
        }

        this.rowsByTable.clear();
        for (const t of p.tables) {
          this.rowsByTable.set(t.table_name, t.rows_completed);
        }
        this.recomputeRowsMigrated();

        if (p.is_running) {
          this.startEtaTimer();
        }
        
        if (p.is_running && !this.startedAt) {
          this.startedAt = Date.now();
        } else if (!p.is_running) {
          this.startedAt = null;
        }
      });
  }

  private loadRiskReport(sessionId: string): void {
    if (this.riskReport() || this.dest.engine() === 'postgresql') return; // Already loaded; the report covers Elasticsearch plans only

    this.loadingRiskReport.set(true);
    this.http
      .get<{ data: RiskReportItem[] }>(`${environment.apiUrl}/api/migration/risk-report`, {
        params: { session_id: sessionId },
      })
      .subscribe({
        next: (res) => {
          this.riskReport.set(res.data);
          this.loadingRiskReport.set(false);
        },
        error: () => {
          this.loadingRiskReport.set(false);
        },
      });
  }

  private recomputeRowsMigrated(): void {
    let total = 0;
    for (const value of this.rowsByTable.values()) total += value;
    this.rowsMigrated.set(total);
    this.animateTo(total);
  }

  private animateTo(target: number): void {
    if (this.animationFrame !== null) cancelAnimationFrame(this.animationFrame);
    const start = this.displayedRows();
    const startTime = performance.now();

    const step = (now: number) => {
      const progress = Math.min(1, (now - startTime) / ANIMATION_MS);
      this.displayedRows.set(Math.round(start + (target - start) * progress));
      if (progress < 1) {
        this.animationFrame = requestAnimationFrame(step);
      } else {
        this.animationFrame = null;
      }
    };
    this.animationFrame = requestAnimationFrame(step);
  }

  private updateEta(): void {
    if (this.startedAt === null) {
      this.eta.set('--');
      return;
    }
    const elapsedSeconds = (Date.now() - this.startedAt) / 1000;
    const rowsMigrated = this.rowsMigrated();
    const rowsTotal = this.rowsTotal();
    if (elapsedSeconds < ETA_WARMUP_SECONDS || rowsMigrated <= 0 || rowsTotal <= rowsMigrated) {
      this.eta.set('--');
      return;
    }
    const rate = rowsMigrated / elapsedSeconds;
    this.eta.set(this.formatDuration((rowsTotal - rowsMigrated) / rate));
  }

  private formatDuration(seconds: number): string {
    const minutes = Math.round(seconds / 60);
    if (minutes < 1) return '< 1 min';
    if (minutes < 60) return `~${minutes} min`;
    return `~${Math.floor(minutes / 60)}h ${minutes % 60}m`;
  }

  startMigration(): void {
    const sessionId = this.dashboardSvc.sessionId();
    if (!sessionId) return;
    this.http
      .post(`${environment.apiUrl}/api/migration/start`, { session_id: sessionId })
      .subscribe(() => {
        this.isRunning.set(true);
        this.hasCheckpoints.set(true);
        this.startedAt = Date.now();
      });
  }

  togglePausePopover(): void {
    this.pausePopoverOpen.update((v) => !v);
  }

  closePausePopover(): void {
    this.pausePopoverOpen.set(false);
  }

  confirmPause(): void {
    this.requestPause(() => this.pausePopoverOpen.set(false));
  }

  private requestPause(close: () => void): void {
    const sessionId = this.dashboardSvc.sessionId();
    if (!sessionId) return;
    this.actionError.set('');
    this.http
      .post(`${environment.apiUrl}/api/migration/pause`, { session_id: sessionId })
      .subscribe({
        next: () => { this.isPaused.set(true); close(); },
        error: (err) => {
          close();
          // 409: the server has nothing running for this session (finished, failed, or the backend restarted).
          // Resync so the panel shows the real state instead of silently doing nothing.
          this.actionError.set(err?.status === 409
            ? 'Nothing is running on the server for this session (it may have finished, failed or been restarted). Use Resume Migration to continue.'
            : 'Could not pause the migration. Please try again.');
          this.loadProgress(sessionId);
        },
      });
  }

  resume(): void {
    const sessionId = this.dashboardSvc.sessionId();
    if (!sessionId) return;
    this.http
      .post(`${environment.apiUrl}/api/migration/resume`, { session_id: sessionId })
      .subscribe(() => {
        this.actionError.set('');
        this.isPaused.set(false);
        this.isRunning.set(true);
        this.startedAt = Date.now();
      });
  }

  openStopModal(): void {
    this.stopModalOpen.set(true);
  }

  keepRunning(): void {
    this.stopModalOpen.set(false);
  }

  confirmStop(): void {
    this.requestPause(() => this.stopModalOpen.set(false));
  }

  onStopDialogKeydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault();
      this.keepRunning();
      return;
    }
    if (event.key !== 'Tab' || !this.stopDialogRef) return;

    const focusable = Array.from(
      this.stopDialogRef.nativeElement.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
    ).filter((el) => !el.hasAttribute('disabled'));
    if (focusable.length === 0) return;

    const first = focusable[0];
    const last = focusable[focusable.length - 1];

    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
}
