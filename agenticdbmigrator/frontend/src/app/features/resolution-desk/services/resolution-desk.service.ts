import { Injectable, inject, signal } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Subject } from 'rxjs';
import { debounceTime, tap } from 'rxjs/operators';
import { environment } from '../../../../environments/environment';
import { SocketService } from '../../../core/services/socket.service';
import { ReviewSessionService } from '../../review/review-session.service';
import { SESSION_ID_STORAGE_KEY } from '../../dashboard/dashboard.service';
import { ExceptionResponse } from '../exception.model';

@Injectable({
  providedIn: 'root'
})
export class ResolutionDeskService {
  private http = inject(HttpClient);
  private socketService = inject(SocketService);
  private reviewSession = inject(ReviewSessionService);

  private exceptionsSignal = signal<ExceptionResponse[]>([]);
  public readonly exceptions = this.exceptionsSignal.asReadonly();
  public readonly loading = signal<boolean>(false);
  public readonly error = signal<boolean>(false);

  private joinedRoom: string | null = null;
  private reload$ = new Subject<void>();

  constructor() {
    // Coalesce bursts of realtime events into a single refetch.
    this.reload$.pipe(debounceTime(250)).subscribe(() => this.loadExceptions());
    this.setupSocketListeners();
  }

  /** Tech Lead's validated-token session takes precedence; otherwise the developer's local session. */
  private activeSessionId(): string | null {
    const techLeadSession = this.reviewSession.sessionId();
    if (techLeadSession) return techLeadSession;
    if (typeof localStorage !== 'undefined') {
      return localStorage.getItem(SESSION_ID_STORAGE_KEY);
    }
    return null;
  }

  private setupSocketListeners() {
    // Targeted removal — drop exactly the resolved item with no refetch.
    this.socketService.on<{ id: string }>('exception:resolved').subscribe((data) => {
      this.exceptionsSignal.update(exs => exs.filter(e => e.id !== data.id));
    });

    // Any granular create/resolve event from a native endpoint → coalesced refetch.
    // (These are emitted to the `session:{id}` room, which we join in loadExceptions.)
    const reloadEvents = [
      'code_insight:relationship_created',
      'code_insight:relationship_accepted',
      'code_insight:relationship_rejected',
      'error:created',
      'error:dismissed',
      'action_items:created',
      'action_items:status_changed',
      'join_validation:decided',
      'mapping:version_created',
      // coarse fallback for any source without a granular event yet
      'code_insight:warning',
    ];
    reloadEvents.forEach(evt => {
      this.socketService.on(evt).subscribe(() => this.reload$.next());
    });
  }

  loadExceptions() {
    const sessionId = this.activeSessionId();
    if (!sessionId) {
      this.exceptionsSignal.set([]);
      return;
    }

    // Join the session room so room-targeted realtime events actually arrive.
    const room = `session:${sessionId}`;
    if (this.joinedRoom !== room) {
      this.socketService.joinRoom(room);
      this.joinedRoom = room;
    }

    this.loading.set(true);
    this.error.set(false);

    const token = this.reviewSession.token();
    const params: Record<string, string> = { session_id: sessionId };
    if (token) params['review_token'] = token;

    this.http.get<{ data: ExceptionResponse[] }>(`${environment.apiUrl}/api/exceptions`, {
      params
    }).subscribe({
      next: (res) => {
        this.exceptionsSignal.set(res.data);
        this.loading.set(false);
      },
      error: (err) => {
        console.error('Failed to load exceptions', err);
        this.loading.set(false);
        this.error.set(true);
      }
    });
  }

  /** Approve many mappings in one call (the same effect as clicking Approve on each), then refresh the queue. */
  approveMappings(mappingIds: string[]) {
    const sessionId = this.activeSessionId();
    if (!sessionId) return undefined;
    return this.http
      .post(`${environment.apiUrl}/api/mappings/approve-all`, { session_id: sessionId, mapping_ids: mappingIds })
      .pipe(tap(() => this.loadExceptions()));
  }

  resolveException(exceptionId: string, actionKey: string, payload: any = {}) {
    const sessionId = this.activeSessionId();
    if (!sessionId) return undefined;

    const url = `${environment.apiUrl}/api/exceptions/${exceptionId}/resolve`;
    const body = {
      action_key: actionKey,
      ...payload
    };

    // Role is derived server-side from the review token (Tech Lead) — never trusted from the client.
    const token = this.reviewSession.token();
    const params: Record<string, string> = { session_id: sessionId };
    if (token) params['review_token'] = token;

    return this.http.post(url, body, { params });
  }
}
