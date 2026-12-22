import { Injectable, inject, signal, computed, effect, Injector } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { HttpClient, HttpContext, HttpErrorResponse } from '@angular/common/http';
import { catchError, forkJoin, of, switchMap } from 'rxjs';
import { DestinationService } from '../../core/services/destination.service';
import { SILENT_ERROR } from '../../core/interceptors/http-error.interceptor';
import { ErGraph } from '../er-diagram/er-diagram.service';
import { SocketService } from '../../core/services/socket.service';
import { PipelineService } from '../../core/services/pipeline.service';
import { environment } from '../../../environments/environment';
import { MappedTable, tableIssues } from '../../shared/pg-table-issues';

export const SESSION_ID_STORAGE_KEY = 'agenticdb_session_id';

export interface TableStatus {
  tableName: string;
  rowCount: number;
  status: string;
  lastUpdated: string;
  progress?: number;
  /** Why this table is likely to fail loading (PostgreSQL mapping); absent when it looks fine. */
  warning?: string;
}

const STATUS_ORDER: Record<string, number> = {
  error: 0,
  flagged: 1,
  migrating: 2,
  under_review: 3,
  analyzing: 4,
  proposed: 5,
  approved: 6,
  validated: 7,
  migrated: 8,
  eligible: 9,
  unanalyzed: 10,
  excluded: 11,
};

@Injectable({ providedIn: 'root' })
export class DashboardService {
  private socket = inject(SocketService);
  private http = inject(HttpClient);
  private injector = inject(Injector);
  private dest = inject(DestinationService);

  get pipelineSvc() {
    return this.injector.get(PipelineService);
  }

  readonly erGraph = signal<ErGraph | null>(null);
  // Initialised from localStorage so the session survives a page refresh.
  readonly sessionId = signal<string | null>(
    typeof localStorage !== 'undefined' ? localStorage.getItem(SESSION_ID_STORAGE_KEY) : null,
  );
  readonly tableStatuses = signal<TableStatus[]>([]);
  readonly riskReport = signal<any[] | null>(null);
  /** Set by the progress panel once every table has loaded and nothing is running or paused. */
  readonly migrationDone = signal<{ done: number; total: number } | null>(null);

  // Prevents multiple concurrent loadErGraph calls triggered by rapid
  // er_diagram:node_status_changed events firing before the HTTP response returns.
  private _erGraphLoading = false;

  readonly sortedTableStatuses = computed(() => {
    return [...this.tableStatuses()].sort((a, b) => {
      const orderA = STATUS_ORDER[a.status] ?? 99;
      const orderB = STATUS_ORDER[b.status] ?? 99;
      if (orderA !== orderB) return orderA - orderB;
      return a.tableName.localeCompare(b.tableName);
    });
  });

  constructor() {
    // Keep localStorage in sync whenever sessionId changes so it survives refresh.
    effect(() => {
      const sid = this.sessionId();
      if (sid) {
        localStorage.setItem(SESSION_ID_STORAGE_KEY, sid);
      } else {
        localStorage.removeItem(SESSION_ID_STORAGE_KEY);
      }
    });

    // Join the Socket.IO session room whenever the session ID changes.
    // Covers: (a) page refresh with a stored session, (b) new analysis start.
    // socket.io buffers the 'join' emit until connected, so order doesn't matter.
    effect(() => {
      const sid = this.sessionId();
      if (sid) {
        this.socket.joinRoom(`session:${sid}`);
      }
    });

    // The destination follows this session's project, even before any schema exists to load.
    effect(() => {
      const sid = this.sessionId();
      if (sid) this.syncDestination(sid);
    });

    // Proactively load the ER graph / table list whenever the session changes, not just
    // reactively from the first er_diagram:node_status_changed event. Reaching MIGRATE (or
    // any later stage) via a direct ?session_id= query-param jump — rather than by walking
    // through the pipeline live in this tab — means that event may never fire here, leaving
    // the table grid empty and rowsTotal (summed from tableStatuses) stuck at 0 even though
    // the migration itself has real data server-side.
    effect(() => {
      const sid = this.sessionId();
      if (sid && !this.erGraph() && !this._erGraphLoading) {
        this._erGraphLoading = true;
        this.loadErGraph(sid);
      }
    });

    // On each socket connect, rejoin the session room and validate the stored session
    // against the backend. socket.io does not remember server-side room membership
    // across a reconnect — it's tied to the old, now-dead connection — so without
    // re-emitting 'join' here, live updates (migration progress, stage changes) silently
    // stop after any disconnect/reconnect (e.g. a backend restart) even though the
    // session itself is still perfectly valid and still progressing server-side.
    // If the backend no longer knows the session (404), reset all in-memory state
    // so the "analyzing" spinner stops and the user can start a new analysis.
    this.socket.resync$
      .pipe(
        switchMap(() => {
          const sid = this.sessionId();
          if (!sid) return of(null);
          this.socket.joinRoom(`session:${sid}`);
          return this.http
            .get<{ sessionId: string; currentStage: string }>(
              `${environment.apiUrl}/api/pipeline/state`,
              { params: { session_id: sid }, context: new HttpContext().set(SILENT_ERROR, true) },
            )
            .pipe(
              catchError((err: unknown) => {
                if (err instanceof HttpErrorResponse && err.status === 404) {
                  this.resetSession();
                }
                return of(null);
              }),
            );
        }),
        takeUntilDestroyed(),
      )
      .subscribe();

    this.socket.on<any[]>('risk_report_generated')
      .pipe(takeUntilDestroyed())
      .subscribe((reportData) => {
        this.riskReport.set(reportData);
      });

    effect(() => {
      const sid = this.sessionId();
      const stage = this.pipelineSvc.currentStage();
      if (sid && stage === 'MIGRATE') {
        this.http.get<{ data: any[] }>(`${environment.apiUrl}/api/migration/risk-report`, {
          params: { session_id: sid },
          context: new HttpContext().set(SILENT_ERROR, true),
        }).subscribe({
          next: (res) => this.riskReport.set(res.data),
          error: () => {} // ignore
        });
      }
    });

    // Upsert on every node-status event: add the row if not yet present (analysis
    // phase), update if already there (later stages).  Previously the handler was
    // update-only — a no-op on an empty array — so all events fired during
    // extraction were silently discarded.
    this.socket.on<{ table_name: string; status: string; color: string }>(
      'er_diagram:node_status_changed',
    )
      .pipe(takeUntilDestroyed())
      .subscribe(({ table_name, status }) => {
        this.tableStatuses.update((rows) => {
          const exists = rows.some((r) => r.tableName === table_name);
          if (exists) {
            return rows.map((r) =>
              r.tableName === table_name
                ? { ...r, status, lastUpdated: new Date().toISOString() }
                : r,
            );
          }
          return [...rows, { tableName: table_name, rowCount: 0, status, lastUpdated: new Date().toISOString() }];
        });

        // The first node_status_changed event means extraction + Neo4j write are
        // done — fetch authoritative row counts now rather than waiting for the
        // pipeline:stage_changed event (which fires right after but may race
        // with the effect in DashboardComponent on slower connections).
        const sid = this.sessionId();
        if (sid && !this.erGraph() && !this._erGraphLoading) {
          this._erGraphLoading = true;
          this.loadErGraph(sid);
        }
      });

    this.socket.on<{ table_name: string; rows_migrated: number; rows_total: number }>(
      'migration:progress_updated',
    )
      .pipe(takeUntilDestroyed())
      .subscribe(({ table_name, rows_migrated, rows_total }) => {
        const progress = rows_total > 0 ? Math.round((rows_migrated / rows_total) * 100) : 0;
        this.tableStatuses.update((rows) =>
          rows.map((r) =>
            r.tableName === table_name
              ? { ...r, progress, lastUpdated: new Date().toISOString() }
              : r,
          ),
        );
      });

    this.socket.on<{ table_name: string }>(
      'migration:table_completed',
    )
      .pipe(takeUntilDestroyed())
      .subscribe(({ table_name }) => {
        this.tableStatuses.update((rows) =>
          rows.map((r) =>
            r.tableName === table_name
              ? { ...r, status: 'migrated', progress: undefined, lastUpdated: new Date().toISOString() }
              : r,
          ),
        );
      });
  }

  loadErGraph(sid: string): void {
    this.sessionId.set(sid);
    this.http
      .get<{ data: ErGraph }>(`${environment.apiUrl}/api/schema/er-diagram`, {
        params: { session_id: sid },
        // Silent: this runs as soon as a session id exists, which on a new analysis is BEFORE the schema is
        // extracted, so a 404 ("Schema not analyzed") is expected. The first node_status_changed event retries.
        context: new HttpContext().set(SILENT_ERROR, true),
      })
      .subscribe({
        next: (r) => {
          this._erGraphLoading = false;
          this.erGraph.set(r.data);
          // Overwrite with authoritative data from Neo4j (includes real row counts).
          this.tableStatuses.set(
            r.data.nodes.map((n) => ({
              tableName: n.label,
              rowCount: n.row_count,
              status: n.status,
              lastUpdated: new Date().toISOString(),
            })),
          );
          this.applyDestinationStatuses(sid);
        },
        error: () => {
          // Allow retry from the next trigger (DashboardComponent effect or next event).
          this._erGraphLoading = false;
        },
      });
  }

  /**
   * The graph's table status is Elasticsearch-era ("eligible" for everything). A PostgreSQL migration is
   * decided per table in the PG mapping (approved / excluded) and loaded table by table, so show that instead.
   * Also sets the destination from this migration's own project, not the browser-wide Settings choice.
   */
  private syncDestination(sid: string): void {
    this.http
      .get<{ data: { target_engine: string; active_session_id: string | null }[] }>(`${environment.apiUrl}/api/projects`, { context: new HttpContext().set(SILENT_ERROR, true) })
      .subscribe({
        next: (res) => {
          const project = res.data.find((p) => p.active_session_id === sid);
          if (project) this.dest.set(project.target_engine.toLowerCase() === 'postgresql' ? 'postgresql' : 'elasticsearch');
        },
        error: () => undefined,
      });
  }

  private applyDestinationStatuses(sid: string): void {
    const quiet = { context: new HttpContext().set(SILENT_ERROR, true) };
    const api = environment.apiUrl;
    this.http
      .get<{ data: { target_engine: string; active_session_id: string | null }[] }>(`${api}/api/projects`, quiet)
      .pipe(
        switchMap((res) => {
          const project = res.data.find((p) => p.active_session_id === sid);
          if (!project) return of(null);
          const pg = project.target_engine.toLowerCase() === 'postgresql';
          this.dest.set(pg ? 'postgresql' : 'elasticsearch');
          if (!pg) return of(null);
          return forkJoin({
            mapping: this.http.get<{ data: { tables: ({ source: string } & MappedTable)[] } }>(`${api}/api/pg/mapping`, quiet),
            progress: this.http.get<{ data: { tables: { table_name: string; completed_at: string | null }[] } }>(
              `${api}/api/migration/progress`, { ...quiet, params: { session_id: sid } }),
          });
        }),
        catchError(() => of(null)),
      )
      .subscribe((r) => {
        if (!r) return;
        const decision = new Map(r.mapping.data.tables.map((t) => [t.source, t.status]));
        const issues = new Map(r.mapping.data.tables.map((t) => [t.source, tableIssues(t)]));
        const loaded = new Set(r.progress.data.tables.filter((t) => t.completed_at).map((t) => t.table_name));
        this.tableStatuses.update((rows) =>
          rows.map((row) => {
            const d = decision.get(row.tableName);
            const status = loaded.has(row.tableName) ? 'migrated' : d === 'approved' || d === 'excluded' ? d : row.status;
            // A table that already loaded has nothing left to warn about.
            const warning = loaded.has(row.tableName) ? '' : (issues.get(row.tableName) ?? []).join('. ');
            return { ...row, status, warning: warning || undefined };
          }),
        );
      });
  }

  /** Clear all session-scoped state. Call before starting a new analysis run. */
  resetSession(): void {
    this.sessionId.set(null); // effect() above will remove the localStorage entry
    this.erGraph.set(null);
    this.tableStatuses.set([]);
    this._erGraphLoading = false;
  }
}
