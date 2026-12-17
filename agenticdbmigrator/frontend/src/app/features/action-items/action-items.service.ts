import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import { ActionItem, ActionItemRole, ActionItemStatus } from '../../shared/models/action-item.model';
import { SocketService } from '../../core/services/socket.service';

function _apiToModel(raw: any): ActionItem {
  return {
    id: raw.id,
    sessionId: raw.session_id,
    status: raw.status as ActionItemStatus,
    role: raw.role as ActionItemRole,
    description: raw.description,
    tableName: raw.table_name ?? undefined,
    stage: raw.stage,
    createdAt: raw.created_at,
    updatedAt: raw.updated_at,
  };
}

@Injectable({ providedIn: 'root' })
export class ActionItemsService {
  private http = inject(HttpClient);
  private socket = inject(SocketService);

  readonly role = signal<ActionItemRole>('developer');
  readonly actionItems = signal<ActionItem[]>([]);
  readonly lastCreatedDescription = signal<string | null>(null);

  readonly pendingCount = computed(
    () =>
      this.actionItems().filter(
        (i) => i.status === 'pending_approval' || i.status === 'changes_requested',
      ).length,
  );

  readonly sortedItems = computed(() => {
    const priority: Record<ActionItemStatus, number> = {
      pending_approval: 0,
      changes_requested: 1,
      approved: 2,
      confirmed: 3,
      resolved: 4,
    };
    return [...this.actionItems()].sort(
      (a, b) => (priority[a.status] ?? 9) - (priority[b.status] ?? 9),
    );
  });

  constructor() {
    this.socket
      .on<any>('action_items:created')
      .pipe(takeUntilDestroyed())
      .subscribe((raw) => {
        const item = _apiToModel(raw);
        if (item.role === this.role()) {
          this.actionItems.update((items) => [item, ...items]);
          this.lastCreatedDescription.set(item.description);
        }
      });

    this.socket
      .on<{ action_item_id: string; old_status: ActionItemStatus; new_status: ActionItemStatus }>(
        'action_items:status_changed',
      )
      .pipe(takeUntilDestroyed())
      .subscribe(({ action_item_id: id, new_status: status }) => {
        this.actionItems.update((items) =>
          items.map((i) => (i.id === id ? { ...i, status } : i)),
        );
      });
  }

  load(role: ActionItemRole, sessionId?: string): void {
    let url = `${environment.apiUrl}/api/action-items?role=${role}`;
    if (sessionId) url += `&session_id=${sessionId}`;
    this.http.get<{ data: any[] }>(url).subscribe({
      next: (resp) => this.actionItems.set((resp.data ?? []).map(_apiToModel)),
    });
  }

  updateStatus(id: string, status: ActionItemStatus): Observable<void> {
    return this.http.patch<void>(`${environment.apiUrl}/api/action-items/${id}/status`, {
      status,
    });
  }
}
