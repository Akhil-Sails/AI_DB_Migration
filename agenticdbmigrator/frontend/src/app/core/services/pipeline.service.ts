import { HttpClient, HttpContext, HttpErrorResponse } from '@angular/common/http';
import { Injectable, inject, signal, effect } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { catchError, of } from 'rxjs';
import { environment } from '../../../environments/environment';
import { PipelineStage, PipelineState } from '../../shared/models/pipeline-state.model';
import { SocketService } from './socket.service';
import { SILENT_ERROR } from '../interceptors/http-error.interceptor';
import { DashboardService } from '../../features/dashboard/dashboard.service';

interface StageChangedEvent {
  stage: PipelineStage;
  previous_stage: PipelineStage;
  timestamp: string;
}

@Injectable({ providedIn: 'root' })
export class PipelineService {
  private socket = inject(SocketService);
  private http = inject(HttpClient);
  private dashboardSvc = inject(DashboardService);

  private analyzeRetry?: ReturnType<typeof setTimeout>;
  readonly currentStage = signal<PipelineStage>('CONNECT');
  readonly pipelineState = signal<PipelineState | null>(null);
  /** A click on a stepper step: the PostgreSQL panel opens on that tab. `n` makes repeat clicks on the same tab count. */
  readonly pgTabRequest = signal<{ tab: 'connection' | 'compare' | 'mapping' | 'load' | 'validate'; n: number } | null>(null);

  constructor() {
    // Update stage from Socket.IO events (live push while the page stays open).
    this.socket
      .on<StageChangedEvent>('pipeline:stage_changed')
      .pipe(takeUntilDestroyed())
      .subscribe((event) => this.setStage(event.stage));

    // Re-fetch the true stage whenever the active session id changes — covers initial
    // load, a query-param override (?session_id=...), and starting a new analysis, all
    // through one reactive dependency instead of three separate call sites. Previously
    // this only happened via the socket's resync$ Subject firing on 'connect', which has
    // no replay: a service constructed after the socket's first connect (a real race with
    // lazy-loaded route components) would miss that signal entirely and sit at the
    // hardcoded 'CONNECT' default forever, regardless of what session was actually active.
    effect(() => {
      this._fetchState(this.dashboardSvc.sessionId());
    });

    // Also resync on every socket reconnect even when the session id itself hasn't
    // changed — e.g. the backend restarted and pushed stage-change events were missed
    // while it was down.
    this.socket.resync$
      .pipe(takeUntilDestroyed())
      .subscribe(() => this._fetchState(this.dashboardSvc.sessionId()));
  }

  /** Re-read the stage from the backend (it is derived from the PostgreSQL panel's progress). */
  refresh(): void {
    this._fetchState(this.dashboardSvc.sessionId());
  }

  private _fetchState(sessionId: string | null): void {
    if (!sessionId) return;
    this.http
      .get<PipelineState>(`${environment.apiUrl}/api/pipeline/state`, {
        params: { session_id: sessionId },
        context: new HttpContext().set(SILENT_ERROR, true),
      })
      .pipe(
        catchError((err: unknown) => {
          // Session no longer exists in the backend — clear it so the app doesn't
          // keep showing a stale spinner/stage for a session that's gone.
          if (err instanceof HttpErrorResponse && err.status === 404) {
            this.dashboardSvc.resetSession();
          }
          return of(null);
        }),
      )
      .subscribe((state) => {
        if (state) {
          this.pipelineState.set(state);
          this.setStage(state.currentStage);
          // The analysis finishes within seconds, often before this page has joined the session's socket room, so
          // its stage-change event is lost and the page would sit on "Analyzing" until reloaded: ask again.
          clearTimeout(this.analyzeRetry);
          if (state.currentStage === 'ANALYZE' || state.currentStage === 'CONNECT') this.analyzeRetry = setTimeout(() => this.refresh(), 3000);
        }
      });
  }

  setStage(stage: PipelineStage): void {
    this.currentStage.set(stage);
  }

  getConfidenceScore(sessionId: string) {
    return this.http.get<{ sessionId: string, confidenceScore: number }>(
      `${environment.apiUrl}/api/pipeline/confidence`, 
      { params: { session_id: sessionId } }
    );
  }
}
