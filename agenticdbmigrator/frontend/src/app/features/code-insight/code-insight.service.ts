import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import { ImpliedRelationship } from '../er-diagram/er-diagram.service';

export interface JoinMismatch {
  id: string;
  session_id: string;
  source_object: string;
  line_no: number | null;
  raw_clause: string;
  from_table: string;
  left_column: string;
  to_table: string;
  right_column: string;
  category: string;
  severity: 'critical' | 'warning' | 'info';
  /** Story 15.3: backend-derived. 'actionable' = show by default; 'unverified' = collapse. */
  display_class: 'actionable' | 'unverified';
  fk_backing: string | null;
  suggestion: string | null;
  detail: string;
  status: 'unreviewed' | 'accepted_fix' | 'kept_as_is' | 'not_a_bug';
  not_a_bug_reason: string | null;
  created_at: string;
}


@Injectable({ providedIn: 'root' })
export class CodeInsightService {
  private http = inject(HttpClient);
  private base = environment.apiUrl;

  getRelationships(sessionId: string): Observable<{ data: ImpliedRelationship[] }> {
    return this.http.get<{ data: ImpliedRelationship[] }>(
      `${this.base}/api/code-insight/${sessionId}/relationships`
    );
  }

  /**
   * Accept an implied relationship. For CONFLICT edges, pass `cardinality` to
   * override the decay-weighted recommendation with the Tech Lead's choice.
   */
  acceptRelationship(
    sessionId: string,
    id: string,
    cardinality?: 'one_to_one' | 'one_to_many',
  ): Observable<void> {
    return this.http.post<void>(
      `${this.base}/api/code-insight/${sessionId}/relationships/${id}/accept`,
      cardinality ? { cardinality } : {}
    );
  }

  rejectRelationship(sessionId: string, id: string): Observable<void> {
    return this.http.post<void>(
      `${this.base}/api/code-insight/${sessionId}/relationships/${id}/reject`,
      {}
    );
  }

  /** Bulk-accept every pending relationship at a confidence tier. */
  acceptTier(sessionId: string, tier: 'HIGH' | 'MEDIUM' | 'LOW'): Observable<{ data: { tier: string; accepted_count: number } }> {
    return this.http.post<{ data: { tier: string; accepted_count: number } }>(
      `${this.base}/api/code-insight/${sessionId}/accept-tier`,
      { tier }
    );
  }

  /**
   * Finalize the Tech Lead review: merges accepted relationships into
   * schema_metadata.synthetic_fks and resumes the pipeline (CODE_INSIGHT_REVIEW
   * → CLARIFY). Without this call the LangGraph interrupt never resumes and the
   * pipeline stalls.
   */
  continueReview(sessionId: string): Observable<{ data: { status: string; accepted_count: number } }> {
    return this.http.post<{ data: { status: string; accepted_count: number } }>(
      `${this.base}/api/code-insight/${sessionId}/continue`,
      {}
    );
  }

  getJoinValidations(sessionId: string): Observable<{ data: JoinMismatch[] }> {
    return this.http.get<{ data: JoinMismatch[] }>(
      `${this.base}/api/code-insight/${sessionId}/join-validations`
    );
  }

  decideJoinValidation(
    sessionId: string,
    findingId: string,
    decision: 'accept_fix' | 'keep_as_is' | 'not_a_bug',
    reason?: string
  ): Observable<{ data: { status: string } }> {
    return this.http.post<{ data: { status: string } }>(
      `${this.base}/api/code-insight/${sessionId}/join-validation/${findingId}/decide`,
      { decision, reason }
    );
  }
}
