import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  ViewChild,
  computed,
  inject,
  signal,
} from '@angular/core';
import { ScrollingModule } from '@angular/cdk/scrolling';
import { DecimalPipe, DatePipe } from '@angular/common';
import { StatusBadgeComponent } from '../../../../shared/components/status-badge/status-badge.component';
import { SpinnerComponent } from '../../../../shared/components/spinner/spinner.component';
import { PipelineService } from '../../../../core/services/pipeline.service';
import { ErrorService } from '../../../../core/services/error.service';
import { DashboardService, TableStatus } from '../../dashboard.service';

type SortKey = 'tableName' | 'rowCount' | 'status' | 'lastUpdated';

@Component({
  selector: 'app-table-status-grid',
  templateUrl: './table-status-grid.component.html',
  styleUrl: './table-status-grid.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [ScrollingModule, DecimalPipe, DatePipe, StatusBadgeComponent, SpinnerComponent],
})
export class TableStatusGridComponent {
  private dashboardSvc = inject(DashboardService);
  private pipelineSvc = inject(PipelineService);
  private errorSvc = inject(ErrorService);

  @ViewChild('sheetClose') private set sheetCloseRef(ref: ElementRef<HTMLElement> | undefined) {
    ref?.nativeElement.focus();
  }

  private lastFocusedTrigger: HTMLElement | null = null;

  readonly sortKey = signal<SortKey>('status');
  readonly sortAsc = signal(true);

  readonly selectedRow = signal<TableStatus | null>(null);
  readonly detailSheetOpen = signal(false);

  readonly pulsing = signal<Set<string>>(new Set());

  readonly rows = computed(() => {
    const key = this.sortKey();
    const asc = this.sortAsc();
    const data = key === 'status'
      ? this.dashboardSvc.sortedTableStatuses()
      : [...this.dashboardSvc.tableStatuses()].sort((a, b) => {
          const av = a[key], bv = b[key];
          if (av == null && bv == null) return 0;
          if (av == null) return 1;
          if (bv == null) return -1;
          const cmp = String(av).localeCompare(String(bv), undefined, { numeric: true });
          return asc ? cmp : -cmp;
        });
    return data;
  });

  // Show "extracting…" empty state while backend runs schema extraction.
  // Gate on !blockingError() so the spinner stops immediately when analysis fails
  // (stage stays CONNECT on the error path — no stage_changed event is emitted).
  readonly isAnalyzing = computed(
    () =>
      !!this.dashboardSvc.sessionId() &&
      this.pipelineSvc.currentStage() === 'CONNECT' &&
      !this.errorSvc.blockingError(),
  );

  sort(key: SortKey): void {
    if (this.sortKey() === key) {
      this.sortAsc.update((v) => !v);
    } else {
      this.sortKey.set(key);
      this.sortAsc.set(true);
    }
  }

  onRowClick(row: TableStatus, event?: Event): void {
    this.lastFocusedTrigger = (event?.currentTarget as HTMLElement) ?? null;
    this.selectedRow.set(row);
    this.detailSheetOpen.set(true);
  }

  closeDetailSheet(): void {
    this.detailSheetOpen.set(false);
    this.selectedRow.set(null);
    this.lastFocusedTrigger?.focus();
    this.lastFocusedTrigger = null;
  }

  trackByTable(_: number, row: TableStatus): string {
    return row.tableName;
  }

  isError(row: TableStatus): boolean {
    return row.status === 'error';
  }

  isMigrating(row: TableStatus): boolean {
    return row.status === 'migrating';
  }

  isPulsing(tableName: string): boolean {
    return this.pulsing().has(tableName);
  }
}
