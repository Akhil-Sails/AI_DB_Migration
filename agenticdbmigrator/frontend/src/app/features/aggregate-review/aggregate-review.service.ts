import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../environments/environment';
import { SocketService } from '../../core/services/socket.service';
import type { ProposedAggregate, AggregateApproveRequest } from './aggregate-review.model';

@Injectable({ providedIn: 'root' })
export class AggregateReviewService {
  private http = inject(HttpClient);
  private socket = inject(SocketService);

  readonly proposedAggregates = signal<ProposedAggregate[]>([]);
  readonly orphanedAggregates = signal<ProposedAggregate[]>([]);
  readonly loading = signal(false);
  readonly approving = signal(false);
  readonly error = signal<string | null>(null);

  loadAggregates(sessionId: string): void {
    this.loading.set(true);
    this.error.set(null);
    this.http
      .get<{ data: { proposed_aggregates: ProposedAggregate[], orphaned_aggregates?: ProposedAggregate[] } }>(
        `${environment.apiUrl}/api/aggregate-review/aggregates`,
        { params: { session_id: sessionId } },
      )
      .subscribe({
        next: (res) => {
          const fromHttp = res.data.proposed_aggregates ?? [];
          const orphansHttp = res.data.orphaned_aggregates ?? [];
          // Only replace signal when HTTP has data — avoids wiping socket-accumulated
          // items when the snapshot isn't ready yet (AGGREGATE_DISCOVERY LLM still running).
          if (fromHttp.length > 0) {
            this.proposedAggregates.set(fromHttp);
          }
          this.orphanedAggregates.set(orphansHttp);
          this.loading.set(false);
        },
        error: () => {
          this.error.set('Failed to load proposed aggregates. Refresh to retry.');
          this.loading.set(false);
        },
      });
  }

  /** Clear the aggregate list — called when a new session starts. */
  clear(): void {
    this.proposedAggregates.set([]);
    this.orphanedAggregates.set([]);
    this.error.set(null);
  }

  /** Called when a `aggregate:proposed` Socket.IO event arrives. */
  onAggregateProposed(agg: ProposedAggregate): void {
    this.proposedAggregates.update((current) => {
      const idx = current.findIndex((a) => a.id === agg.id);
      if (idx >= 0) {
        const next = [...current];
        next[idx] = agg;
        return next;
      }
      return [...current, agg];
    });
  }

  decideOrphan(sessionId: string, aggregateId: string, decision: 'include' | 'skip', indexName?: string): Promise<void> {
    return this.http
      .post<{ data: any }>(
        `${environment.apiUrl}/api/aggregate-review/${sessionId}/orphan/${aggregateId}/decide`,
        { decision, index_name: indexName }
      )
      .toPromise()
      .then(() => {
        // Optimistically reload
        this.loadAggregates(sessionId);
      });
  }

  /** Decide many orphaned tables in one call; "include" makes them standalone indexes with their default names. */
  decideOrphans(sessionId: string, decision: 'include' | 'skip', aggregateIds: string[]): Promise<void> {
    return this.http
      .post(`${environment.apiUrl}/api/aggregate-review/${sessionId}/orphans/decide`, {
        decision,
        aggregate_ids: aggregateIds,
      })
      .toPromise()
      .then(() => this.loadAggregates(sessionId));
  }

  approve(request: AggregateApproveRequest): Promise<void> {
    this.approving.set(true);
    this.error.set(null);
    return this.http
      .post<{ data: { status: string } }>(
        `${environment.apiUrl}/api/aggregate-review/approve`,
        request,
      )
      .toPromise()
      .then(() => { this.approving.set(false); })
      .catch((err) => {
        this.approving.set(false);
        const msg = err?.error?.detail ?? 'Approval failed. Check the Errors panel for details.';
        this.error.set(msg);
        throw err;
      });
  }
}
