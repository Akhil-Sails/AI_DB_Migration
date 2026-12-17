import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Observable, throwError } from 'rxjs';
import { catchError, tap } from 'rxjs/operators';
import { environment } from '../../../environments/environment';
import { SocketService } from '../../core/services/socket.service';
import { MappingFieldType, MappingProposal } from './review.model';

function _apiToModel(raw: any): MappingProposal {
  return {
    id: raw.id,
    mappingId: raw.mapping_id,
    sessionId: raw.session_id ?? null,
    versionNumber: raw.version_number,
    content: raw.content ?? {},
    previousContent: null,
    diffFromPrevious: raw.diff_from_previous ?? null,
    status: raw.status,
    feedback: raw.feedback ?? null,
    createdAt: raw.created_at,
  };
}

interface MappingVersionCreatedEvent {
  mapping_id: string;
  version: number;
  diff_summary: Record<string, unknown>;
}

@Injectable({ providedIn: 'root' })
export class ReviewService {
  private http = inject(HttpClient);
  private socket = inject(SocketService);

  readonly mappings = signal<MappingProposal[]>([]);
  readonly waitingMappingIds = signal<ReadonlySet<string>>(new Set());
  readonly openQuestionCount = signal<number>(0);

  readonly pendingCount = computed(
    () => this.mappings().filter((m) => m.status !== 'approved' && m.status !== 'rejected').length,
  );
  readonly approvedCount = computed(
    () => this.mappings().filter((m) => m.status === 'approved').length,
  );
  readonly rejectedCount = computed(
    () => this.mappings().filter((m) => m.status === 'rejected').length,
  );

  readonly allLowConfidenceAcknowledged = computed(
    () =>
      !this.mappings().some(
        (m) =>
          m.status !== 'approved' &&
          m.status !== 'rejected' &&
          (m.content.confidence ?? 'medium') === 'low',
      ),
  );

  readonly allQuestionsResolved = computed(() => this.openQuestionCount() === 0);

  readonly canApproveAll = computed(
    () =>
      this.pendingCount() > 0 &&
      this.allLowConfidenceAcknowledged() &&
      this.allQuestionsResolved(),
  );

  constructor() {
    this.socket
      .on<MappingVersionCreatedEvent>('mapping:version_created')
      .pipe(takeUntilDestroyed())
      .subscribe(({ mapping_id }) => {
        if (!this.mappings().some((m) => m.mappingId === mapping_id)) return;
        this._fetchLatestVersion(mapping_id);
      });
  }

  load(sessionId: string): void {
    this.http
      .get<{ data: any[] }>(`${environment.apiUrl}/api/mappings`, {
        params: { session_id: sessionId },
      })
      .subscribe((resp) => {
        const mappings = (resp.data ?? []).map(_apiToModel);
        this.mappings.set(mappings);
        for (const mapping of mappings) {
          if (mapping.versionNumber > 1) this._fetchPreviousContent(mapping.mappingId);
        }
      });

    this.http
      .get<{ data: { open: unknown[]; confirmed: unknown[] } }>(
        `${environment.apiUrl}/api/clarify/questions?session_id=${sessionId}`,
      )
      .subscribe((resp) => {
        this.openQuestionCount.set((resp.data?.open ?? []).length);
      });
  }

  updateFields(
    mappingId: string,
    sessionId: string,
    properties: Record<string, MappingFieldType>,
  ): Observable<unknown> {
    return this.http
      .put(`${environment.apiUrl}/api/mappings/${mappingId}/fields`, {
        session_id: sessionId,
        properties,
      })
      .pipe(tap(() => this._fetchLatestVersion(mappingId)));
  }

  approveMapping(mappingId: string, sessionId: string): Observable<unknown> {
    return this.http
      .post(`${environment.apiUrl}/api/mappings/${mappingId}/approve`, { session_id: sessionId })
      .pipe(
        tap(() => {
          this.mappings.update((rows) =>
            rows.map((m) => (m.mappingId === mappingId ? { ...m, status: 'approved' } : m)),
          );
        }),
      );
  }

  rejectMapping(mappingId: string, sessionId: string): Observable<unknown> {
    return this.http
      .post(`${environment.apiUrl}/api/mappings/${mappingId}/reject`, { session_id: sessionId })
      .pipe(
        tap(() => {
          this.mappings.update((rows) =>
            rows.map((m) => (m.mappingId === mappingId ? { ...m, status: 'rejected' } : m)),
          );
        }),
      );
  }

  submitFeedback(mappingId: string, sessionId: string, feedback: string): Observable<unknown> {
    // Set waiting state before the HTTP call so the socket event (which arrives before
    // the HTTP response) can clear it correctly. If the call fails, the catch block
    // removes it.
    this.waitingMappingIds.update((ids) => new Set(ids).add(mappingId));
    return this.http
      .post(`${environment.apiUrl}/api/mappings/${mappingId}/feedback`, {
        session_id: sessionId,
        feedback,
      })
      .pipe(
        catchError((err) => {
          this.waitingMappingIds.update((ids) => {
            const next = new Set(ids);
            next.delete(mappingId);
            return next;
          });
          return throwError(() => err);
        }),
      );
  }

  private _fetchLatestVersion(mappingId: string): void {
    this.http
      .get<{ data: any[] }>(`${environment.apiUrl}/api/mappings/${mappingId}/versions`)
      .subscribe((resp) => {
        const versions = (resp.data ?? []).map(_apiToModel);
        const latest = versions[versions.length - 1];
        if (!latest) return;

        latest.previousContent = versions[versions.length - 2]?.content ?? null;

        this.mappings.update((rows) => rows.map((m) => (m.mappingId === mappingId ? latest : m)));
        this.waitingMappingIds.update((ids) => {
          const next = new Set(ids);
          next.delete(mappingId);
          return next;
        });
      });
  }

  private _fetchPreviousContent(mappingId: string): void {
    this.http
      .get<{ data: any[] }>(`${environment.apiUrl}/api/mappings/${mappingId}/versions`)
      .subscribe((resp) => {
        const versions = resp.data ?? [];
        if (versions.length < 2) return;
        const previousContent = versions[versions.length - 2]?.content ?? null;

        this.mappings.update((rows) =>
          rows.map((m) => (m.mappingId === mappingId ? { ...m, previousContent } : m)),
        );
      });
  }
}
