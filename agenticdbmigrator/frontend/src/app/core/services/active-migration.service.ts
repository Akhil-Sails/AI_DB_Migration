import { HttpClient, HttpContext } from '@angular/common/http';
import { Injectable, effect, inject, signal } from '@angular/core';
import { environment } from '../../../environments/environment';
import { DashboardService } from '../../features/dashboard/dashboard.service';
import { SILENT_ERROR } from '../interceptors/http-error.interceptor';

/** Name of the migration the open session belongs to, so every screen can say which migration it shows. */
@Injectable({ providedIn: 'root' })
export class ActiveMigrationService {
  private http = inject(HttpClient);
  private dashboard = inject(DashboardService);
  readonly name = signal('');

  constructor() {
    effect(() => {
      const sid = this.dashboard.sessionId();
      this.name.set('');
      if (!sid) return;
      this.http
        .get<{ data: { name: string; active_session_id: string | null }[] }>(
          `${environment.apiUrl}/api/projects`,
          { context: new HttpContext().set(SILENT_ERROR, true) },
        )
        .subscribe({
          next: (r) => this.name.set(r.data.find((p) => p.active_session_id === sid)?.name ?? ''),
          error: () => { /* the name is a label only */ },
        });
    });
  }
}
