import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { environment } from '../../../environments/environment';
import { ErrorActionableFor, ErrorResponse } from '../../shared/models/error.model';
import { SocketService } from './socket.service';

interface MigrationErrorEvent {
  error: Record<string, unknown>;
  table_name: string;
  stage: string;
}

// A real stack trace contains a "File ..., line N" frame — strip it so raw
// tracebacks never reach the UI, even if a future backend change forgets to.
const STACK_TRACE_PATTERN = /\n\s*File "/;

function _sanitizeTechnicalDetails(details: unknown): string | undefined {
  if (typeof details !== 'string' || !details) return undefined;
  return STACK_TRACE_PATTERN.test(details) ? undefined : details;
}

function _fromSocketEvent(event: MigrationErrorEvent): ErrorResponse {
  const e = event.error;
  return {
    id: (e['id'] as string) ?? crypto.randomUUID(),
    code: e['code'] as string,
    message: e['message'] as string,
    tableName: (e['table_name'] as string) ?? event.table_name ?? undefined,
    stage: (e['stage'] as string) ?? event.stage,
    actionableFor: e['actionable_for'] as ErrorActionableFor | undefined,
    retryable: (e['retryable'] as boolean) ?? false,
    blocking: (e['blocking'] as boolean) ?? false,
    technicalDetails: _sanitizeTechnicalDetails(e['technical_details']),
    timestamp: (e['timestamp'] as string) ?? new Date().toISOString(),
  };
}

function _apiToModel(raw: any): ErrorResponse {
  return {
    id: raw.id,
    code: raw.code,
    message: raw.message,
    tableName: raw.table_name ?? undefined,
    stage: raw.stage,
    actionableFor: raw.actionable_for,
    retryable: raw.retryable ?? false,
    blocking: raw.blocking ?? false,
    technicalDetails: _sanitizeTechnicalDetails(raw.technical_details),
    timestamp: raw.created_at,
  };
}

@Injectable({ providedIn: 'root' })
export class ErrorService {
  private http = inject(HttpClient);
  private socket = inject(SocketService);

  readonly errors = signal<ErrorResponse[]>([]);

  readonly blockingError = computed(
    () => this.errors().find((e) => e.blocking) ?? null,
  );

  constructor() {
    this.socket
      .on<MigrationErrorEvent>('migration:error')
      .pipe(takeUntilDestroyed())
      .subscribe((event) => this.handleError(_fromSocketEvent(event)));
  }

  handleError(error: ErrorResponse): void {
    this.errors.update((current) => [...current, error]);
  }

  load(sessionId: string, role: ErrorActionableFor = 'developer'): void {
    const url = `${environment.apiUrl}/api/errors?session_id=${sessionId}&role=${role}`;
    this.http.get<{ data: any[] }>(url).subscribe({
      next: (resp) => this.errors.set((resp.data ?? []).map(_apiToModel)),
    });
  }

  dismissError(id: string): void {
    this.http
      .patch(`${environment.apiUrl}/api/errors/${id}/dismiss`, {})
      .subscribe({
        next: () => this.errors.update((current) => current.filter((e) => e.id !== id)),
        error: () => this.errors.update((current) => current.filter((e) => e.id !== id)),
      });
  }

  clearTableErrors(tableName: string): void {
    this.errors.update((current) =>
      current.filter((e) => e.tableName !== tableName),
    );
  }
}
