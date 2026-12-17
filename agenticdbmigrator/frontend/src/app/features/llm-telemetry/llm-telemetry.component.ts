import { Component, DestroyRef, OnInit, inject, signal, computed } from '@angular/core';
import { DatePipe, DecimalPipe, SlicePipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { HttpClient } from '@angular/common/http';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { SpinnerComponent } from '../../shared/components/spinner/spinner.component';
import { environment } from '../../../environments/environment';
import {
  LlmTelemetryService,
  type LlmCallLog,
  type LlmTelemetrySummary,
} from './llm-telemetry.service';

interface ProjectOption { id: string; name: string; }

@Component({
  selector: 'app-llm-telemetry',
  templateUrl: './llm-telemetry.component.html',
  styleUrl: './llm-telemetry.component.scss',
  imports: [SpinnerComponent, DatePipe, DecimalPipe, SlicePipe, FormsModule],
})
export class LlmTelemetryComponent implements OnInit {
  private svc = inject(LlmTelemetryService);
  private http = inject(HttpClient);
  private destroyRef = inject(DestroyRef);

  readonly loading = signal(true);
  readonly error = signal<string | null>(null);

  readonly summary = signal<LlmTelemetrySummary | null>(null);
  readonly calls = signal<LlmCallLog[]>([]);
  readonly total = signal(0);

  readonly offset = signal(0);
  readonly limit = 50;

  readonly projects = signal<ProjectOption[]>([]);
  selectedProjectId = '';

  readonly totalPages = computed(() => Math.ceil(this.total() / this.limit));
  readonly currentPage = computed(() => Math.floor(this.offset() / this.limit) + 1);

  ngOnInit(): void {
    this.http.get<{ data: ProjectOption[] }>(`${environment.apiUrl}/api/projects`)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ next: (res) => this.projects.set(res.data ?? []) });
    this.loadSummary();
    this.loadCalls();
  }

  onProjectChange(): void {
    this.offset.set(0);
    this.loadSummary();
    this.loadCalls();
  }

  private get pid(): string | undefined {
    return this.selectedProjectId || undefined;
  }

  private loadSummary(): void {
    this.svc
      .getSummary(this.pid)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (s) => this.summary.set(s),
        error: () => {},
      });
  }

  private loadCalls(): void {
    this.loading.set(true);
    this.error.set(null);
    this.svc
      .getCalls(this.limit, this.offset(), this.pid)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (res) => {
          this.calls.set(res.calls);
          this.total.set(res.total);
          this.loading.set(false);
        },
        error: (err) => {
          this.error.set(err?.error?.detail ?? 'Failed to load telemetry data.');
          this.loading.set(false);
        },
      });
  }

  refresh(): void {
    this.loadSummary();
    this.loadCalls();
  }

  prevPage(): void {
    if (this.offset() === 0) return;
    this.offset.set(Math.max(0, this.offset() - this.limit));
    this.loadCalls();
  }

  nextPage(): void {
    if (this.currentPage() >= this.totalPages()) return;
    this.offset.set(this.offset() + this.limit);
    this.loadCalls();
  }

  formatCost(cost: number): string {
    if (cost < 0.000001) return '$0.000000';
    if (cost < 0.01) return `$${cost.toFixed(6)}`;
    return `$${cost.toFixed(4)}`;
  }

  providerLabel(row: LlmCallLog): string {
    return row.model ? `${row.provider} / ${row.model}` : row.provider;
  }
}
