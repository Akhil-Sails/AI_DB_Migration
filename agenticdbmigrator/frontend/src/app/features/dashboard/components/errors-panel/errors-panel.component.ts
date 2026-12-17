import { HttpClient } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { environment } from '../../../../../environments/environment';
import { ErrorActionableFor, ErrorResponse } from '../../../../shared/models/error.model';
import { PipelineStage } from '../../../../shared/models/pipeline-state.model';
import { SpinnerComponent } from '../../../../shared/components/spinner/spinner.component';
import { ErrorService } from '../../../../core/services/error.service';
import { DashboardService } from '../../dashboard.service';

const STAGE_ORDER: PipelineStage[] = [
  'CONNECT', 'ANALYZE', 'CLARIFY', 'PROPOSE', 'REVIEW', 'APPROVE', 'MIGRATE', 'VALIDATE', 'COMPLETE',
];

function _stageIndex(stage?: string): number {
  const i = STAGE_ORDER.indexOf((stage ?? '') as PipelineStage);
  return i === -1 ? -1 : i;
}

@Component({
  selector: 'app-errors-panel',
  templateUrl: './errors-panel.component.html',
  styleUrl: './errors-panel.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [SpinnerComponent],
})
export class ErrorsPanelComponent {
  private http = inject(HttpClient);
  private errorSvc = inject(ErrorService);
  private dashboardSvc = inject(DashboardService);

  readonly role = signal<ErrorActionableFor>('developer');
  readonly retryingIds = signal<ReadonlySet<string>>(new Set());

  readonly sortedErrors = computed(() =>
    [...this.errorSvc.errors()].sort((a, b) => {
      const stageDiff = _stageIndex(b.stage) - _stageIndex(a.stage);
      if (stageDiff !== 0) return stageDiff;
      return (a.tableName ?? '').localeCompare(b.tableName ?? '');
    }),
  );

  constructor() {
    effect(() => {
      const sessionId = this.dashboardSvc.sessionId();
      if (sessionId) this.errorSvc.load(sessionId, this.role());
    });
  }

  setRole(role: ErrorActionableFor): void {
    this.role.set(role);
  }

  isRetrying(id: string): boolean {
    return this.retryingIds().has(id);
  }

  showTechnicalDetails(error: ErrorResponse): boolean {
    return this.role() === 'developer' && !!error.technicalDetails;
  }

  canRetry(error: ErrorResponse): boolean {
    return !!error.retryable && this._retryEndpoint(error) !== null;
  }

  retry(error: ErrorResponse): void {
    const endpoint = this._retryEndpoint(error);
    const sessionId = this.dashboardSvc.sessionId();
    if (!endpoint || !sessionId) return;

    this.retryingIds.update((ids) => new Set(ids).add(error.id));
    this.http.post(`${environment.apiUrl}${endpoint}`, { session_id: sessionId }).subscribe({
      next: () => this._stopRetrying(error.id),
      error: () => this._stopRetrying(error.id),
    });
  }

  dismiss(id: string): void {
    this.errorSvc.dismissError(id);
  }

  private _stopRetrying(id: string): void {
    this.retryingIds.update((ids) => {
      const next = new Set(ids);
      next.delete(id);
      return next;
    });
  }

  private _retryEndpoint(error: ErrorResponse): string | null {
    if (error.stage === 'PROPOSE' || error.code === 'PROPOSE_FAILED') {
      return '/api/schema/propose/retry';
    }
    if (error.code === 'ANALYZE_FAILED') {
      return null; // must re-configure in Settings, not retryable inline
    }
    if (error.stage === 'MIGRATE') {
      return error.tableName
        ? `/api/migration/tables/${error.tableName}/retry`
        : '/api/migration/resume';
    }
    return null;
  }
}
