import { ChangeDetectionStrategy, Component, computed, effect, inject, signal } from '@angular/core';
import { DatePipe } from '@angular/common';
import { ActionItemRole, ActionItemStatus } from '../../shared/models/action-item.model';
import { ActionItemsService } from './action-items.service';
import { DashboardService } from '../dashboard/dashboard.service';

@Component({
  selector: 'app-action-items',
  templateUrl: './action-items.component.html',
  styleUrl: './action-items.component.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  standalone: true,
  imports: [DatePipe],
})
export class ActionItemsComponent {
  private svc = inject(ActionItemsService);
  private dashboardSvc = inject(DashboardService);

  readonly role = this.svc.role;
  readonly sortedItems = this.svc.sortedItems;
  readonly pendingCount = this.svc.pendingCount;

  readonly newItemAnnouncement = computed(() => {
    const description = this.svc.lastCreatedDescription();
    return description ? `New action item: ${description}.` : '';
  });

  readonly showResolved = signal(false);

  readonly activeItems = computed(() =>
    this.sortedItems().filter((i) => i.status !== 'resolved'),
  );
  readonly resolvedItems = computed(() =>
    this.sortedItems().filter((i) => i.status === 'resolved'),
  );

  constructor() {
    effect(() => {
      const sessionId = this.dashboardSvc.sessionId() ?? undefined;
      this.svc.load(this.role(), sessionId);
    });
  }

  setRole(role: ActionItemRole): void {
    this.svc.role.set(role);
    this.svc.load(role, this.dashboardSvc.sessionId() ?? undefined);
  }

  statusLabel(status: ActionItemStatus): string {
    const labels: Record<ActionItemStatus, string> = {
      pending_approval: 'Pending',
      approved: 'Approved',
      changes_requested: 'Changes Requested',
      confirmed: 'Confirmed',
      resolved: 'Resolved',
    };
    return labels[status] ?? status;
  }

  statusClass(status: ActionItemStatus): string {
    const map: Record<ActionItemStatus, string> = {
      pending_approval: 'ai__badge--pending',
      approved: 'ai__badge--approved',
      changes_requested: 'ai__badge--changes',
      confirmed: 'ai__badge--confirmed',
      resolved: 'ai__badge--resolved',
    };
    return map[status] ?? '';
  }
}
