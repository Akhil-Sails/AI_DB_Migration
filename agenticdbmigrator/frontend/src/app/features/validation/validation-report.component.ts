import { ChangeDetectionStrategy, Component, DestroyRef, inject, signal } from '@angular/core';
import { DestinationService } from '../../core/services/destination.service';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { CdkAccordionModule } from '@angular/cdk/accordion';
import { DashboardService } from '../dashboard/dashboard.service';
import { SessionLogComponent } from '../../layout/session-log.component';
import {
  ValidationReportService,
  ValidationExportFormat,
  MigrationSummary,
} from './validation-report.service';
import { IndexValidationResult, ValidationReport } from '../../shared/models/validation-report.model';

function _exportTimestamp(generatedAt: string): string {
  const date = new Date(generatedAt);
  return date.toISOString().slice(0, 19).replace(/:/g, '-') + 'Z';
}

@Component({
  selector: 'app-validation-report',
  templateUrl: './validation-report.component.html',
  styleUrl: './validation-report.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [CdkAccordionModule, SessionLogComponent],
})
export class ValidationReportComponent {
  readonly dest = inject(DestinationService);
  private svc = inject(ValidationReportService);
  private dashboardSvc = inject(DashboardService);
  readonly sessionId = this.dashboardSvc.sessionId;
  private destroyRef = inject(DestroyRef);

  readonly report = signal<ValidationReport | null>(null);
  readonly migrationSummary = signal<MigrationSummary | null>(null);
  readonly loading = signal(false);
  readonly error = signal<string | null>(null);

  constructor() {
    const sessionId = this.dashboardSvc.sessionId();
    if (sessionId) {
      this.load(sessionId);
    } else {
      this.error.set('No active session.');
    }
  }

  private load(sessionId: string): void {
    this.loading.set(true);
    this.error.set(null);
    this.svc
      .getReport(sessionId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (report) => {
          this.report.set(report);
          this.loading.set(false);
        },
        error: () => {
          this.error.set('No validation report available yet.');
          this.loading.set(false);
        },
      });

    // Best-effort — the summary strip just stays blank if this fails, it's supplementary
    // context alongside the pass/fail report, not something to block the page on.
    this.svc
      .getMigrationSummary(sessionId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (summary) => this.migrationSummary.set(summary),
        error: () => {},
      });
  }

  onExport(format: ValidationExportFormat): void {
    const sessionId = this.dashboardSvc.sessionId();
    const report = this.report();
    if (!sessionId || !report) {
      return;
    }
    const filename = `validation-report-${_exportTimestamp(report.generatedAt)}.${format}`;
    this.svc
      .exportReport(sessionId, format)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe((blob) => this.svc.triggerDownload(blob, filename));
  }

  resultStatus(result: { countMatch: boolean; spotCheckFailed: number }): 'pass' | 'fail' {
    return result.countMatch && result.spotCheckFailed === 0 ? 'pass' : 'fail';
  }

  /**
   * Best-effort root-cause label for a failed index, derived from the pattern already in
   * the report rather than a guess — no backend change needed. The specific pattern this
   * exists to catch: a table with no unique primary key falls back to a non-unique column
   * for the Elasticsearch document id, so every row sharing that value overwrites the last
   * one — sqlRowCount stays high but esDocCount collapses toward 1, and every discrepancy
   * reports the same `pk` (real incident: dbo.HQDocumentTitlemapping, 11,165 rows -> 1 doc).
   */
  failureReason(result: IndexValidationResult): string | null {
    if (this.resultStatus(result) === 'pass') return null;

    if (!result.countMatch) {
      const distinctPks = new Set(result.discrepancies.map((d) => d.pk));
      if (result.discrepancies.length > 0 && distinctPks.size === 1) {
        return (
          'No unique primary key on this table — rows were overwriting each other in ' +
          this.dest.label() + ' (document ID collision). Fix requires a code change; after that, ' +
          'retry this table.'
        );
      }
      return `Row count mismatch: ${result.sqlRowCount} in SQL Server vs ${result.esDocCount} in ${this.dest.label()}.`;
    }

    return `Field values differ between SQL Server and ${this.dest.label()} for some rows — see the discrepancies below.`;
  }
}
